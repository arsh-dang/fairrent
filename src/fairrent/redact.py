"""Single scrubber for API keys (ADR-0007, SPEC section 12, AC-26).

Every sink that can carry text from an SDK or an exception (logs, error results,
checkpoints, Langfuse payloads, API error bodies) goes through a Redactor.
Scrubbing is by registered secret value (raw, URL-quoted, JSON-escaped, base64,
and a 12-character prefix) and by key-shaped pattern, so an unregistered key of a
known shape is still caught.

Not covered here: print(), warnings and raw stderr from SDKs; keep them out of the
code base. Wired into config, the CLI, the API and checkpoints; Langfuse tracing is future work.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import logging
import re
import traceback
from collections.abc import Callable, Iterable, Mapping
from typing import Any
from urllib.parse import quote

REDACTED = "[REDACTED]"
MIN_SECRET_LENGTH = 8  # a configured secret shorter than this is a startup error
PREFIX_LENGTH = 12  # prefixes of long secrets are scrubbed too (truncated log lines)
PREFIX_MIN_SECRET = 24

# Environment variables whose values are secrets.
SECRET_ENV_VARS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",  # alternate name some Google SDKs read
    "ANTHROPIC_API_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
    "FAIRRENT_LOADER_PASSWORD",
    "FAIRRENT_TOOLS_PASSWORD",
    "FAIRRENT_API_PASSWORD",
    "FAIRRENT_API_TOKEN",
    "FAIRRENT_PURGE_PASSWORD",
    "FAIRRENT_ADDRESS_SECRET",
)

# Settings that must not be on (SPEC section 12). config.py calls forbidden_debug_settings().
FORBIDDEN_ENV_VARS = (
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_API_KEY",
    "LANGSMITH_TRACING",
    "LANGSMITH_API_KEY",
    "LANGFUSE_DEBUG",
)
FORBIDDEN_ENV_VALUES = {"ANTHROPIC_LOG": {"debug"}, "OLLAMA_DEBUG": {"1", "true", "debug"}}

_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),  # Google API key shape
    re.compile(r"sk-ant-[0-9A-Za-z_\-]{10,}"),  # Anthropic key shape
    re.compile(r"[sp]k-lf-[0-9A-Za-z_\-]{8,}"),  # Langfuse key shape
)
_QUERY_KEY = re.compile(
    r"((?:^|[?&\s,;\"']|%3[Ff]|%26)(?:key|api_key|apikey|access_token|token|client_secret)(?:=|%3[Dd]))"
    r"[^&\s\"']+",
    re.IGNORECASE,
)
# Header name, then an optional auth scheme word (Bearer, Basic, Token, ...), then the credential.
# Handles bytes reprs (b'...') and JSON quoting.
_HEADER_KEY = re.compile(
    r"((?:x-goog-api-key|x-api-key|api-key|authorization)[\"']?\s*[:=]\s*b?[\"']?)"
    r"(?:[A-Za-z][\w-]*\s+)?[^\s,;\"'}]+",
    re.IGNORECASE,
)

_STANDARD_RECORD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys() | {"message", "asctime"}
)


def normalise_secret(value: str) -> str:
    """Strip whitespace and surrounding quotes, as .env files often add them."""
    return value.strip().strip("'\"").strip()


_normalise = normalise_secret


class Redactor:
    """Scrubs registered secret values and key-shaped strings from text and objects."""

    def __init__(self, secrets: Iterable[Any] = ()) -> None:
        self._variants: list[str] = []
        self._plain: list[str] = []
        for secret in secrets:
            self.register(secret)

    @classmethod
    def from_env(cls, env: Mapping[str, str], extra: Iterable[str] = ()) -> Redactor:
        redactor = cls()
        for name in SECRET_ENV_VARS:
            value = _normalise(env.get(name, ""))
            if value and len(value) < MIN_SECRET_LENGTH:
                raise ValueError(f"{name} is set but too short to be a real key; fix it in .env")
            redactor.register(value)
        for value in extra:
            redactor.register(value)
        # Langfuse authenticates with Basic auth over "public:secret".
        pub = _normalise(env.get("LANGFUSE_PUBLIC_KEY", ""))
        sec = _normalise(env.get("LANGFUSE_SECRET_KEY", ""))
        if pub and sec:
            redactor.register(f"{pub}:{sec}")
        return redactor

    def register(self, secret: Any) -> None:
        """Register a secret (str or pydantic SecretStr). Empty or short values are ignored."""
        raw = secret.get_secret_value() if hasattr(secret, "get_secret_value") else secret
        if not isinstance(raw, str):
            return
        candidates = {raw, _normalise(raw)}
        for value in candidates:
            if len(value) < MIN_SECRET_LENGTH:
                continue
            forms = {value, quote(value, safe=""), json.dumps(value)[1:-1]}
            data = value.encode()
            for pad in range(
                3
            ):  # base64 at all three alignments of the secret inside a larger blob
                blob = b"\0" * pad + data
                encoded = base64.b64encode(blob).decode().rstrip("=")
                urlsafe = base64.urlsafe_b64encode(blob).decode().rstrip("=")
                # drop characters affected by the padding offset at the start and the end
                core = encoded[4:-4] if len(encoded) > 12 else encoded
                core_url = urlsafe[4:-4] if len(urlsafe) > 12 else urlsafe
                forms.update({core, core_url})
            forms.add(base64.b64encode(data).decode())
            if len(value) >= PREFIX_MIN_SECRET:
                forms.add(value[:PREFIX_LENGTH])
            for form in forms:
                if len(form) >= MIN_SECRET_LENGTH and form not in self._variants:
                    self._variants.append(form)
        self._variants.sort(key=len, reverse=True)  # longest first

    def scrub(self, text: str) -> str:
        for variant in self._variants:
            text = text.replace(variant, REDACTED)
        for pattern in _PATTERNS:
            text = pattern.sub(REDACTED, text)
        text = _QUERY_KEY.sub(rf"\1{REDACTED}", text)
        return _HEADER_KEY.sub(rf"\1{REDACTED}", text)

    def scrub_obj(self, obj: Any, _seen: set[int] | None = None, _depth: int = 0) -> Any:
        """Recursively scrub to JSON-friendly data. Fails closed on depth, cycles and bad reprs."""
        seen = _seen if _seen is not None else set()
        if _depth > 20:
            return REDACTED
        if isinstance(obj, str):
            return self.scrub(obj)
        if obj is None or isinstance(obj, bool | int | float):
            return obj
        if isinstance(obj, bytes | bytearray):
            return self.scrub(bytes(obj).decode("utf-8", errors="replace"))
        if isinstance(obj, BaseException):
            return self.safe_exception(obj)
        if id(obj) in seen:
            return REDACTED
        seen = seen | {id(obj)}
        try:
            if hasattr(obj, "model_dump"):  # pydantic models
                return self.scrub_obj(obj.model_dump(mode="json"), seen, _depth + 1)
            if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
                return self.scrub_obj(dataclasses.asdict(obj), seen, _depth + 1)
            if isinstance(obj, Mapping):
                out: dict[str, Any] = {}
                for key, value in obj.items():
                    name = self.scrub(key if isinstance(key, str) else str(key))
                    while name in out:  # scrubbed keys can collide; never drop entries
                        name += "#"
                    out[name] = self.scrub_obj(value, seen, _depth + 1)
                return out
            if isinstance(obj, list | tuple | set | frozenset):
                return [self.scrub_obj(v, seen, _depth + 1) for v in obj]
            return self.scrub(str(obj))  # datetime, UUID, Enum, Path, Decimal, unknown objects
        except Exception:  # noqa: BLE001  (a broken __repr__ or model_dump must not leak or crash)
            return REDACTED

    def safe_exception(self, exc: BaseException) -> str:
        """Formatted exception, with chained causes, notes and traceback, fully scrubbed."""
        try:
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        except Exception:  # noqa: BLE001
            return REDACTED
        return self.scrub(text)

    def error_body(self, code: str, exc: BaseException) -> dict[str, str]:
        """Safe structured error for tool results, checkpoints and API responses."""
        try:
            message = str(exc)
        except Exception:  # noqa: BLE001
            message = REDACTED
        return {"code": code, "message": self.scrub(message)}

    def checkpoint_state(self, state: Mapping[str, Any]) -> dict[str, Any]:
        """Scrubbed, JSON-friendly copy of run state for the checkpoint store.

        Typed values become JSON data (models via model_dump, others via str), so the
        checkpoint layer must rebuild types on load (decide when the store is built).
        """
        scrubbed = self.scrub_obj(dict(state))
        return scrubbed if isinstance(scrubbed, dict) else {"state": scrubbed}

    def langfuse_mask(self) -> Callable[..., Any]:
        """A mask callable for trace inputs, outputs and metadata (Langfuse `mask` hook).

        UNVERIFIED: assumes mask(data=...). Verify against the pinned Langfuse version with the
        real client, and scrub span status messages, names, tags and ids at the source.
        """

        def mask(*, data: Any = None, **_: Any) -> Any:
            return self.scrub_obj(data)

        return mask


def forbidden_debug_settings(env: Mapping[str, str]) -> list[str]:
    """Names of environment settings that must refuse startup (SPEC section 12).

    config.py must also check langchain.globals debug/verbose flags once LangChain is imported.
    """
    found = [name for name in FORBIDDEN_ENV_VARS if env.get(name, "").strip()]
    for name, bad in FORBIDDEN_ENV_VALUES.items():
        if env.get(name, "").strip().lower() in bad:
            found.append(name)
    return found


class RedactingFilter(logging.Filter):
    """Scrubs a record's message, args, exception text and extra attributes."""

    def __init__(self, redactor: Redactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        redact_record(self._redactor, record)
        return True


def redact_record(redactor: Redactor, record: logging.LogRecord) -> None:
    try:
        message = record.getMessage()
    except Exception:  # noqa: BLE001  (bad format args must not break the caller)
        message = str(record.msg)
    record.msg = redactor.scrub(message)
    record.args = None
    if record.exc_info and record.exc_info[1] is not None:
        record.exc_text = redactor.safe_exception(record.exc_info[1])
        record.exc_info = None
    elif record.exc_text:
        record.exc_text = redactor.scrub(record.exc_text)
    if record.stack_info:
        record.stack_info = redactor.scrub(record.stack_info)
    for name in [n for n in record.__dict__ if n not in _STANDARD_RECORD_ATTRS]:
        record.__dict__[name] = redactor.scrub_obj(record.__dict__[name])


# Names of SDK loggers pinned to WARNING or higher (children inherit).
NOISY_LOGGERS = (
    "httpx",
    "httpcore",
    "urllib3",
    "google",
    "google_genai",
    "grpc",
    "langchain",
    "langchain_core",
    "langchain_community",
    "langchain_google_genai",
    "langchain_anthropic",
    "langchain_ollama",
    "anthropic",
    "ollama",
    "langfuse",
    "opentelemetry",
)


def install_logging_redaction(
    redactor: Redactor, root: logging.Logger | None = None
) -> Callable[[], None]:
    """Scrub every log record at creation, filter existing handlers, quiet SDK loggers.

    The record factory covers handlers added later and non-propagating loggers (for example
    uvicorn.access), because the record is scrubbed before any handler sees it. Returns a
    function that restores the previous record factory (used by tests).

    `Logger.makeRecord` is also wrapped so `extra=` attributes are scrubbed before any handler,
    including handlers added later, sees them. Records built outside Logger (LogRecord(...)
    directly) still rely on the factory and handler filters. Still: never pass secrets in `extra`.
    """
    previous = logging.getLogRecordFactory()
    previous_make_record = logging.Logger.makeRecord

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        redact_record(redactor, record)
        return record

    def make_record(self: logging.Logger, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = previous_make_record(self, *args, **kwargs)  # `extra=` is merged in here
        redact_record(redactor, record)
        return record

    logging.setLogRecordFactory(factory)
    logging.Logger.makeRecord = make_record  # type: ignore[method-assign]
    target = root or logging.getLogger()
    for handler in target.handlers:
        handler.addFilter(RedactingFilter(redactor))
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    def restore() -> None:
        logging.setLogRecordFactory(previous)
        logging.Logger.makeRecord = previous_make_record  # type: ignore[method-assign]

    return restore
