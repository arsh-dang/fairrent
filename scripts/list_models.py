"""List Gemini model IDs that contain a substring (default "flash-lite").

Calls the Gemini API `models.list` endpoint with the key from GEMINI_API_KEY and prints one
model ID per line. Nothing is guessed: the IDs printed come from the API. The key is sent as a
request header (never in the URL) and is never printed; errors are scrubbed before display.

Usage (load your .env into the environment yourself, then):
    uv run python scripts/list_models.py [--contains flash-lite] [--all]

The endpoint and response shape (`models[].name`, `nextPageToken`) are from memory of the public
API and have not been run by the assistant; if the output looks wrong, say so.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from fairrent.redact import Redactor  # noqa: E402

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT_S = 20
MAX_PAGES = 20


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so the key header is never re-sent to another host."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def fetch_page(key: str, page_token: str | None) -> dict[str, Any]:
    params = {"pageSize": "100"}
    if page_token:
        params["pageToken"] = page_token
    url = f"{ENDPOINT}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"x-goog-api-key": key})  # noqa: S310
    with OPENER.open(request, timeout=TIMEOUT_S) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError("unexpected response shape")
    return data


def list_model_ids(key: str, fetch: Any = fetch_page) -> list[str]:
    """All model IDs (the 'models/' prefix removed), following pagination."""
    ids: list[str] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        page = fetch(key, token)
        for model in page.get("models", []):
            name = str(model.get("name", ""))
            if name and name.isprintable():  # drop IDs with control characters
                ids.append(name.removeprefix("models/"))
        token = page.get("nextPageToken")
        if not token:
            break
    return sorted(set(ids))


def select(ids: list[str], contains: str | None) -> list[str]:
    if contains is None:
        return ids
    needle = contains.lower()
    return [i for i in ids if needle in i.lower()]


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contains", default="flash-lite", help="substring to match")
    parser.add_argument("--all", action="store_true", help="print every model ID")
    args = parser.parse_args(argv)
    environment = os.environ if env is None else env

    key = environment.get("GEMINI_API_KEY", "").strip().strip("'\"")
    if not key:
        print("GEMINI_API_KEY is not set in the environment.", file=sys.stderr)
        return 2
    redactor = Redactor([key])
    try:
        ids = list_model_ids(key)
    except urllib.error.HTTPError as exc:
        print(
            f"HTTP {exc.code} from the models.list endpoint: {redactor.scrub(str(exc.reason))}",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:  # noqa: BLE001  (network, TLS, JSON: show a scrubbed message)
        print(
            f"models.list failed: {redactor.scrub(f'{type(exc).__name__}: {exc}')}", file=sys.stderr
        )
        return 1

    matches = select(ids, None if args.all else args.contains)
    if not matches:
        print(
            f"No model IDs contain {args.contains!r} ({len(ids)} models listed). Try --all.",
            file=sys.stderr,
        )
        return 3
    print("\n".join(matches))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
