"""AC-26: planted fake keys never appear in any sink. All keys here are fake."""

import base64
import dataclasses
import datetime as dt
import io
import json
import logging
import uuid
from collections.abc import Iterator
from urllib.parse import quote

import pytest
from pydantic import BaseModel, SecretStr

from fairrent.redact import (
    NOISY_LOGGERS,
    REDACTED,
    Redactor,
    forbidden_debug_settings,
    install_logging_redaction,
)

GEMINI = "AIza" + "FakeGeminiKey0123456789abcdefghijk"
ANTHROPIC = "sk-ant-api03-FakeAnthropicKey_0123456789-abcdef"
LF_SECRET = "sk-lf-fake-langfuse-secret-0123456789"
LF_PUBLIC = "pk-lf-fake-langfuse-public-0123456789"
ODD = "custom-format-secret-value-98765"  # no known shape: only caught by registered value
ALL_KEYS = [GEMINI, ANTHROPIC, LF_SECRET, LF_PUBLIC, ODD]

ENV = {
    "GEMINI_API_KEY": GEMINI,
    "ANTHROPIC_API_KEY": ANTHROPIC,
    "LANGFUSE_SECRET_KEY": LF_SECRET,
    "LANGFUSE_PUBLIC_KEY": LF_PUBLIC,
    "GOOGLE_API_KEY": ODD,
}


@pytest.fixture
def redactor() -> Redactor:
    return Redactor.from_env(ENV)


@pytest.fixture
def restore_logging() -> Iterator[None]:
    factory = logging.getLogRecordFactory()
    yield
    logging.setLogRecordFactory(factory)


def assert_clean(text: str) -> None:
    for key in ALL_KEYS:
        assert key not in text, "a planted key leaked"
        for i in range(0, len(key) - 11):  # no 12-character piece of a key may survive
            assert key[i : i + 12] not in text, "part of a planted key leaked"


def leaky_error() -> RuntimeError:
    """An SDK-style failure: key in the message, in a URL, in a chained cause."""
    try:
        try:
            raise ValueError(f"upstream refused key {ANTHROPIC}")
        except ValueError as cause:
            url = f"https://example.invalid/v1/models?key={GEMINI}&alt=json"
            raise RuntimeError(f"request to {url} failed; x-goog-api-key: {GEMINI}") from cause
    except RuntimeError as exc:
        return exc


# ---- scrubbing rules -------------------------------------------------------------------------


def test_scrubs_by_value_pattern_url_and_header(redactor: Redactor) -> None:
    text = (
        f"a {GEMINI} b {ANTHROPIC} c {LF_SECRET} d {LF_PUBLIC} e {ODD} "
        f"f ?key={GEMINI} g Authorization: Bearer {ANTHROPIC}"
    )
    out = redactor.scrub(text)
    assert_clean(out)
    assert REDACTED in out


def test_unregistered_key_of_known_shape_is_caught_by_pattern() -> None:
    assert_clean(Redactor().scrub(f"oops {GEMINI} and {ANTHROPIC} and {LF_SECRET}"))


def test_odd_format_key_needs_registration() -> None:
    assert ODD in Redactor().scrub(f"x {ODD}")  # documents the limit of pattern-only scrubbing
    assert ODD not in Redactor([ODD]).scrub(f"x {ODD}")


@pytest.mark.parametrize(
    "text",
    [
        f"https://h.invalid/v1?key={ODD}&alt=json",  # query param, odd key
        f"https://h.invalid/v1?api_key={ODD}",
        f"x-goog-api-key: {ODD}",  # header, odd key
        f'{{"Authorization": "Basic {ODD}"}}',  # JSON-quoted, non-Bearer scheme
        f"Authorization: Token {ODD}",
        f"{{b'Authorization': b'Bearer {ODD}'}}",  # bytes repr
        f"body client_secret={ODD}",
        f"url%3Fkey%3D{ODD}",
    ],
)
def test_regexes_alone_catch_unregistered_odd_keys(text: str) -> None:
    out = Redactor().scrub(text)  # nothing registered: only the regexes can help
    assert ODD not in out
    assert REDACTED in out


def test_langfuse_basic_auth_base64_forms(redactor: Redactor) -> None:
    pair = base64.b64encode(f"{LF_PUBLIC}:{LF_SECRET}".encode()).decode()
    assert pair not in redactor.scrub(f"Authorization: Basic {pair}")
    assert pair not in redactor.scrub(f"dump {{'auth': '{pair}'}}")
    assert pair not in redactor.scrub(f"x={pair}")
    for prefix in (b"u:", b"us:", b"user:"):  # the pair at other base64 alignments
        blob = base64.b64encode(prefix + f"{LF_PUBLIC}:{LF_SECRET}".encode()).decode()
        out = redactor.scrub(f"blob {blob}")
        for i in range(8, len(blob) - 20):  # ignore the few edge characters at each end
            assert blob[i : i + 12] not in out, "an inner piece of the base64 secret survived"


def test_url_quoted_and_json_escaped_forms() -> None:
    weird = 'sec/ret+value"with=chars-12345'
    redactor = Redactor([weird])
    assert weird not in redactor.scrub(f"v={weird}")
    assert quote(weird, safe="") not in redactor.scrub(f"v={quote(weird, safe='')}")
    assert "with=chars" not in redactor.scrub(json.dumps({"k": weird}))


def test_normal_text_unchanged_and_short_values_ignored() -> None:
    redactor = Redactor(["", "abc", "short"])
    text = "Median rent in Merewether is $520 per week; the key insight: data is by postcode."
    assert redactor.scrub(text) == text


def test_env_values_are_normalised() -> None:
    redactor = Redactor.from_env({"GEMINI_API_KEY": f'  "{ODD}"\n'})
    assert ODD not in redactor.scrub(f"x {ODD}")


def test_configured_short_secret_is_a_startup_error() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        Redactor.from_env({"GEMINI_API_KEY": "short"})


def test_truncated_long_key_is_still_scrubbed(redactor: Redactor) -> None:
    out = redactor.scrub(f"log line cut off: {ANTHROPIC[:20]}")
    assert ANTHROPIC[:14] not in out


def test_pydantic_secretstr_can_be_registered() -> None:
    redactor = Redactor()
    redactor.register(SecretStr(ODD))
    assert ODD not in redactor.scrub(f"x {ODD}")


def test_forbidden_debug_and_tracing_settings() -> None:
    assert forbidden_debug_settings({}) == []
    bad = forbidden_debug_settings(
        {"LANGCHAIN_TRACING_V2": "true", "LANGSMITH_API_KEY": "x", "ANTHROPIC_LOG": "debug"}
    )
    assert set(bad) == {"LANGCHAIN_TRACING_V2", "LANGSMITH_API_KEY", "ANTHROPIC_LOG"}
    assert forbidden_debug_settings({"ANTHROPIC_LOG": "info"}) == []


# ---- object scrubbing ------------------------------------------------------------------------


class Req(BaseModel):
    area: str
    note: str


@dataclasses.dataclass
class Box:
    value: str


def test_scrub_obj_handles_typed_values_and_odd_keys(redactor: Redactor) -> None:
    class Leaky:
        def __repr__(self) -> str:
            return f"Leaky({GEMINI})"

    class Broken:
        def __repr__(self) -> str:
            raise RuntimeError("no repr")

        __str__ = __repr__

    cyclic: list[object] = [GEMINI]
    cyclic.append(cyclic)
    data = {
        ("tuple", "key"): ANTHROPIC,  # unhashable after conversion if mishandled
        GEMINI: "key is the dict key",
        "model": Req(area="Merewether", note=f"n {LF_SECRET}"),
        "box": Box(f"v {ODD}"),
        "when": dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
        "id": uuid.UUID(int=1),
        "raw": f"bytes {GEMINI}".encode(),
        "leaky": Leaky(),
        "broken": Broken(),
        "cyclic": cyclic,
        "set": {LF_PUBLIC},
    }
    out = redactor.scrub_obj(data)
    text = json.dumps(out)  # must be JSON serialisable
    assert_clean(text)
    assert "Merewether" in text and REDACTED in text


def test_scrubbed_key_collisions_keep_both_entries(redactor: Redactor) -> None:
    out = redactor.scrub_obj({GEMINI: 1, ANTHROPIC: 2})
    assert len(out) == 2


# ---- sinks -----------------------------------------------------------------------------------


def test_exception_message_and_chain(redactor: Redactor) -> None:
    text = redactor.safe_exception(leaky_error())
    assert_clean(text)
    assert "RuntimeError" in text and "ValueError" in text  # structure kept


def make_logger(
    name: str, stream: io.StringIO, *, propagate: bool
) -> tuple[logging.Logger, logging.Handler]:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    logger.propagate = propagate
    logger.addHandler(handler)
    return logger, handler


def test_log_sinks_incl_late_handler_and_non_propagating_logger(
    redactor: Redactor, restore_logging: None
) -> None:
    install_logging_redaction(redactor, logging.Logger("stand-in-root"))
    stream = io.StringIO()
    # handler attached AFTER install, on a non-propagating logger (uvicorn.access style)
    logger, handler = make_logger("fairrent.test.late", stream, propagate=False)
    try:
        logger.info("plain %s", GEMINI)
        logger.warning(f"fstring {ANTHROPIC}")
        logger.error("args %s %s", ODD, {"k": LF_SECRET})
        logger.info("extra", extra={"api_key": GEMINI, "payload": {"k": ODD}})
        logger.info("bad format %s %s", "only-one-arg")  # must not raise out of logging
        try:
            raise leaky_error()
        except RuntimeError:
            logger.exception("call failed")
    finally:
        logger.removeHandler(handler)
    output = stream.getvalue()
    assert "call failed" in output
    assert_clean(output)


def test_extra_attributes_scrubbed_for_structured_handlers(
    redactor: Redactor, restore_logging: None
) -> None:
    seen: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            seen.append(record)

    logger = logging.getLogger("fairrent.test.extra")
    logger.propagate = False
    logger.addHandler(Capture())  # present at install time, so it receives the filter
    install_logging_redaction(redactor, logger)
    logger.warning("x", extra={"api_key": GEMINI})
    assert seen and GEMINI not in json.dumps(seen[0].__dict__, default=str)


def test_sdk_loggers_pinned_to_warning(redactor: Redactor, restore_logging: None) -> None:
    saved = {name: logging.getLogger(name).level for name in NOISY_LOGGERS}
    try:
        for name in NOISY_LOGGERS:
            logging.getLogger(name).setLevel(logging.DEBUG)
        install_logging_redaction(redactor, logging.Logger("stand-in"))
        for name in NOISY_LOGGERS:
            assert logging.getLogger(name).level >= logging.WARNING
    finally:
        for name, level in saved.items():
            logging.getLogger(name).setLevel(level)
    for name in ("langchain_google_genai", "anthropic", "urllib3", "opentelemetry"):
        assert name in NOISY_LOGGERS


def test_langfuse_payload_masking(redactor: Redactor) -> None:
    mask = redactor.langfuse_mask()
    payload = {
        "input": f"prompt with {GEMINI}",
        "output": [{"text": ANTHROPIC}],
        "metadata": {"headers": {"x-goog-api-key": GEMINI, "x-note": LF_PUBLIC}},
        "error": leaky_error(),
        "model_kwargs": ("a", LF_SECRET),
    }
    assert_clean(json.dumps(mask(data=payload), default=str))


def test_checkpoint_state_and_api_error_body(redactor: Redactor) -> None:
    exc = leaky_error()
    state = {
        "run_id": "r1",
        "tool_errors": [redactor.error_body("INTERNAL", exc), {"message": str(exc)}],
        "draft": f"draft mentioning {ODD}",
        "nested": {"deep": [{"deeper": GEMINI}]},
        "request": Req(area="Hamilton", note=GEMINI),
    }
    saved = redactor.checkpoint_state(state)
    assert_clean(json.dumps(saved))
    assert saved["run_id"] == "r1"
    assert_clean(json.dumps(redactor.error_body("INTERNAL", exc)))


def test_planted_keys_never_appear_in_any_sink_end_to_end(restore_logging: None) -> None:
    """The AC-26 scenario: keys come from the environment; a call fails; every sink is read."""
    redactor = Redactor.from_env(ENV)
    install_logging_redaction(redactor, logging.Logger("e2e-root"))
    stream = io.StringIO()
    log, handler = make_logger("fairrent.e2e", stream, propagate=False)

    exc = leaky_error()
    log.exception("LLM call failed", exc_info=exc)
    log.info("config: %s", {"gemini": GEMINI})
    log.removeHandler(handler)

    sinks = [
        stream.getvalue(),
        redactor.safe_exception(exc),
        json.dumps(redactor.langfuse_mask()(data={"error": exc, "in": f"x {GEMINI}"}), default=str),
        json.dumps(redactor.checkpoint_state({"tool_errors": [str(exc)], "k": ANTHROPIC})),
        json.dumps(redactor.error_body("INTERNAL", exc)),
    ]
    assert all(sinks)
    assert_clean("\n".join(sinks))


def test_extra_attributes_scrubbed_for_handlers_added_after_install(
    redactor: Redactor, restore_logging: None
) -> None:
    install_logging_redaction(redactor, logging.Logger("stand-in-root"))
    stream = io.StringIO()

    class DictHandler(logging.StreamHandler):  # type: ignore[type-arg]
        def emit(self, record: logging.LogRecord) -> None:
            self.stream.write(json.dumps(record.__dict__, default=str))

    logger = logging.getLogger("fairrent.test.late_extra")
    logger.propagate = False
    handler = DictHandler(stream)  # added AFTER install, prints every attribute
    logger.addHandler(handler)
    try:
        logger.warning("x", extra={"api_key": GEMINI, "payload": {"k": ODD}})
    finally:
        logger.removeHandler(handler)
    assert stream.getvalue()
    assert_clean(stream.getvalue())
