"""The only place that talks to the network. Exact-host allowlist, https/443, manual redirects.

Never retries, never changes headers to get past a block: any 4xx/5xx (including 403) is a clear
failure. TLS verification is httpx's default and there is no switch to turn it off.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterable
from contextlib import closing
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from fairrent.fetch.errors import FetchBlocked, FetchNetworkError

DEFAULT_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_TIMEOUT = 30.0
DEFAULT_DEADLINE = 300.0  # whole transfer; the 30 s timeout is per read
MAX_REDIRECTS = 3
USER_AGENT = "fairrent-fetch/0.1 (open-data research client; honours robots and licences)"
WEB_PAGE_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_FILENAME = re.compile(r"""filename\*?=(?:[\w-]+'')?"?([^";]+)"?""", re.I)
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_BAD_URL_CHARS = re.compile(r"[\x00-\x20\x7f\\]")
_SAFE_HOST = re.compile(r"^[a-z0-9.-]{1,253}$")


def _media_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _plain_int(value: str) -> int | None:
    """A plain non-negative whole number of at most 12 digits, else None."""
    text = value.strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 12 else None


class SafeClient:
    def __init__(
        self,
        allowed_hosts: Iterable[str],
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        timeout: float = DEFAULT_TIMEOUT,
        deadline: float = DEFAULT_DEADLINE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self.max_bytes = max_bytes
        self.timeout = timeout
        self.deadline = deadline
        self.clock = clock
        self.user_agent = USER_AGENT

    def _check_deadline(self, started: float) -> None:
        if self.clock() - started > self.deadline:
            raise FetchBlocked("transfer exceeded the time limit")

    def check_url(self, url: str) -> str:
        """Return the validated URL or raise FetchBlocked. Exact host match only."""
        if _BAD_URL_CHARS.search(url):
            raise FetchBlocked("URL contains forbidden characters")
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise FetchBlocked("URL is malformed") from None
        host = (parts.hostname or "").lower()
        label = host if _SAFE_HOST.fullmatch(host) else "(invalid host)"
        if parts.scheme != "https":
            raise FetchBlocked(f"only https is allowed (host {label})")
        if parts.username is not None or parts.password is not None:
            raise FetchBlocked(f"URL credentials are not allowed (host {label})")
        if port not in (None, 443):
            raise FetchBlocked(f"only port 443 is allowed (host {label})")
        if host not in self.allowed_hosts:
            raise FetchBlocked(f"host {label} is not on the allowlist")
        return url

    def _open(
        self,
        client: httpx.Client,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        ok: tuple[int, ...] = (200,),
    ) -> tuple[httpx.Response, str]:
        """Follow redirects by hand, re-checking every hop. Returns an open streamed response."""
        current = self.check_url(url)
        for _ in range(MAX_REDIRECTS + 1):
            request = client.build_request(method, current, headers=headers)
            response = client.send(request, stream=True)
            if response.status_code in REDIRECT_STATUSES:
                location = response.headers.get("location")
                response.close()
                if not location:
                    raise FetchBlocked(f"HTTP {response.status_code} redirect without a location")
                current = self.check_url(urljoin(current, location))
                continue
            host = urlsplit(current).hostname or ""
            if response.status_code not in ok:
                response.close()
                label = host if _SAFE_HOST.fullmatch(host) else "(invalid host)"
                raise FetchBlocked(f"HTTP {response.status_code} from {label}; not retrying")
            return response, current
        raise FetchBlocked("too many redirects")

    def _check_response(
        self,
        response: httpx.Response,
        content_types: Iterable[str] | None,
        extension: str | None = None,
    ) -> None:
        if content_types is not None:
            allowed = {c.lower() for c in content_types}
            media = _media_type(response.headers.get("content-type"))
            if media not in allowed:
                response.close()
                if media in WEB_PAGE_TYPES:
                    raise FetchBlocked(
                        "content type is not allowed for this source: the response is a web "
                        "page, not a file (not scraping it)"
                    )
                raise FetchBlocked("content type is not allowed for this source")
        disposition = response.headers.get("content-disposition", "")
        if extension is not None and disposition:
            match = _FILENAME.search(disposition)
            if match is not None and not match.group(1).strip().lower().endswith(extension):
                response.close()
                raise FetchBlocked(f"attachment name is not a {extension} file")
        declared = response.headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and len(declared) <= 12:
            too_big = int(declared) > self.max_bytes
        else:
            too_big = False  # absent or hostile header: the streaming cap still applies
        if too_big:
            response.close()
            raise FetchBlocked("declared size exceeds the size limit")

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=self.timeout,
            follow_redirects=False,
            headers={"User-Agent": self.user_agent, "Accept": "*/*"},
        )

    def head_size(self, url: str) -> int | None:
        """The size of a file without downloading it.

        A HEAD request's Content-Length; if the server sends none, a one-byte range request
        and the total in its Content-Range. Same host rules, manual redirects and status
        handling as a download. None when neither gives a plain number (the streaming cap
        still applies to any later download).
        """
        try:
            with self._client() as client:
                response, final = self._open(client, url, "HEAD")
                declared = response.headers.get("content-length", "")
                ranges = response.headers.get("accept-ranges", "").lower() == "bytes"
                response.close()
                size = _plain_int(declared)
                if size is None and ranges:
                    part, _ = self._open(
                        client, final, "GET", {"Range": "bytes=0-0"}, ok=(200, 206)
                    )
                    try:
                        if part.status_code == 206:
                            size = _plain_int(
                                part.headers.get("content-range", "").rpartition("/")[2]
                            )
                    finally:
                        part.close()
                return size
        except httpx.TimeoutException:
            raise FetchNetworkError("the request timed out") from None
        except httpx.HTTPError:
            raise FetchNetworkError("network error") from None

    def get_text(self, url: str, *, content_types: Iterable[str] | None) -> str:
        failure = False
        try:
            with self._client() as client:
                response, _ = self._open(client, url)
                with closing(response):
                    self._check_response(response, content_types)
                    body = bytearray()
                    started = self.clock()
                    for chunk in response.iter_bytes():
                        self._check_deadline(started)
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            raise FetchBlocked("response exceeds the size limit")
        except httpx.HTTPError:
            failure = True
        if failure:
            raise FetchNetworkError("network error while fetching a page")
        return body.decode("utf-8", errors="replace")

    def download(
        self,
        url: str,
        dest: Path,
        *,
        content_types: Iterable[str] | None,
        signature: bytes | None = None,
        extension: str | None = None,
    ) -> int:
        """Stream to `dest` (mode 0600), enforcing the size cap while reading. Returns bytes.

        The file is identified by the response, never by the URL: content type, the attachment
        name (if the server sends one) and the leading magic bytes (`signature`) must all agree.
        """
        failure = False
        total = 0
        try:
            with self._client() as client:
                response, _ = self._open(client, url)
                with closing(response):
                    self._check_response(response, content_types, extension)
                    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                    fd = os.open(dest, flags, 0o600)
                    try:
                        with os.fdopen(fd, "wb") as handle:
                            started = self.clock()
                            head = bytearray()
                            for chunk in response.iter_bytes():
                                self._check_deadline(started)
                                total += len(chunk)
                                if total > self.max_bytes:
                                    raise FetchBlocked("download exceeds the size limit")
                                if signature is not None and len(head) < len(signature):
                                    head.extend(chunk[: len(signature) - len(head)])
                                    if len(head) >= len(signature) and bytes(head) != signature:
                                        raise FetchBlocked(
                                            "response does not have the expected file signature"
                                        )
                                handle.write(chunk)
                            if signature is not None and bytes(head) != signature:
                                raise FetchBlocked("response is shorter than the file signature")
                    except BaseException:
                        dest.unlink(missing_ok=True)
                        raise
        except httpx.HTTPError:
            dest.unlink(missing_ok=True)
            failure = True
        if failure:
            raise FetchNetworkError("network error while downloading a file")
        return total
