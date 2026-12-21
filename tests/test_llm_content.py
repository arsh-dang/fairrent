"""Reply content, usage and the Gemini constructor (DECISION K11 step 1, AC-68). No network."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from fairrent.agent import llm
from fairrent.agent.llm import UNMETERED, LangChainBackend, LLMClient, Usage
from fairrent.agent.replay import RecordingBackend, ReplayBackend
from fairrent.redact import Redactor

PARSED = {
    "is_rent_check": True,
    "legal_advice": False,
    "area_text": "2300",
    "state": "NSW",
    "bedrooms": 2,
    "dwelling_type": "unit",
    "asking_weekly_rent_aud": 520,
}
SIGNATURE = "EqQBCqEBAVjVB3t10ICIgl9J4D4KtdV93uORqbICBrcGIpi7Z8oIpV7I99k"
# the shape the live Gemini model really returned on 2026-12-22
REAL_SHAPE = [{"type": "text", "text": json.dumps(PARSED), "extras": {"signature": SIGNATURE}}]
USAGE = {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150}


class FakeChat:
    def __init__(self, content: Any, usage: Any = USAGE, fail: bool = False) -> None:
        self.reply = SimpleNamespace(content=content, usage_metadata=usage)
        self.fail = fail

    def invoke(self, prompt: str) -> Any:
        if self.fail:
            raise RuntimeError("boom")
        return self.reply


def test_a_string_reply_is_unchanged() -> None:
    assert llm.normalise_content('{"a": 1}') == '{"a": 1}'


def test_the_recorded_gemini_shape_gives_the_json_and_no_signature() -> None:
    text = llm.normalise_content(REAL_SHAPE)
    assert json.loads(text) == PARSED
    assert "signature" not in text and "extras" not in text and SIGNATURE not in text


def test_only_text_parts_are_kept_and_joined_in_order() -> None:
    parts = [
        {"type": "thinking", "thinking": "private reasoning"},
        {"type": "text", "text": "ab"},
        "cd",
        {"type": "text", "text": 5},
        {"type": "image_url", "url": "x"},
        {"type": "text", "text": "ef", "extras": {"signature": SIGNATURE}},
        7,
        None,
    ]
    assert llm.normalise_content(parts) == "abcdef"


@pytest.mark.parametrize("content", [None, 5, {"type": "text", "text": "x"}, [], [{"type": "x"}]])
def test_anything_else_is_empty_text(content: Any) -> None:
    assert llm.normalise_content(content) == ""


def test_the_backend_returns_clean_text_and_reads_usage() -> None:
    backend = LangChainBackend(FakeChat(REAL_SHAPE))
    assert json.loads(backend("p")) == PARSED
    assert backend.last_usage == Usage(120, 30, 150)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        "x",
        {"input_tokens": 1, "output_tokens": 2},
        {"input_tokens": -1, "output_tokens": 2, "total_tokens": 1},
        {"input_tokens": True, "output_tokens": 2, "total_tokens": 3},
        {"input_tokens": 1.5, "output_tokens": 2, "total_tokens": 3},
        {"input_tokens": "1", "output_tokens": 2, "total_tokens": 3},
        {"input_tokens": 10**9 + 1, "output_tokens": 2, "total_tokens": 3},
        {"input_tokens": 10**5000, "output_tokens": 2, "total_tokens": 3},
    ],
)
def test_invalid_usage_is_ignored_not_guessed(bad: Any) -> None:
    backend = LangChainBackend(FakeChat("{}", usage=bad))
    backend("p")
    assert backend.last_usage is None


def test_usage_does_not_survive_a_failed_call() -> None:
    chat = FakeChat("{}")
    backend = LangChainBackend(chat)
    backend("p")
    chat.fail = True
    with pytest.raises(RuntimeError):
        backend("p")
    assert backend.last_usage is None


def test_the_client_adds_up_tokens_and_says_when_a_call_reported_none() -> None:
    chat = FakeChat(REAL_SHAPE)
    client = LLMClient(LangChainBackend(chat), "m", Redactor(), UNMETERED)
    client.complete("a")
    client.complete("b")
    chat.reply.usage_metadata = None
    client.complete("c")
    assert (client.tokens_in, client.tokens_out, client.tokens_total) == (240, 60, 300)
    assert client.calls == 3 and client.calls_with_usage == 2


def test_a_plain_string_backend_adds_no_tokens() -> None:
    client = LLMClient(lambda prompt: "x", "m", Redactor(), UNMETERED)
    client.complete("a")
    assert client.tokens_total == 0 and client.calls_with_usage == 0


def test_a_recording_keeps_the_clean_text_only_and_forwards_usage(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    inner = LangChainBackend(FakeChat(REAL_SHAPE))
    recorder = RecordingBackend(inner, path, "gemini", "m", Redactor())
    client = LLMClient(recorder, "m", Redactor(), UNMETERED)
    client.complete("prompt")
    saved = path.read_text()
    assert "signature" not in saved and "extras" not in saved and SIGNATURE not in saved
    assert json.loads(json.loads(saved)["response"]) == PARSED
    assert client.tokens_total == 150
    replay = LLMClient(ReplayBackend(path, "gemini", "m"), "m", Redactor(), UNMETERED)
    assert json.loads(replay.complete("prompt")) == PARSED
    assert replay.tokens_total == 0 and replay.calls_with_usage == 0


@pytest.mark.parametrize(
    ("provider", "package", "cls", "key", "has_temperature"),
    [
        ("gemini", "langchain_google_genai", "ChatGoogleGenerativeAI", "GEMINI_API_KEY", False),
        ("anthropic", "langchain_anthropic", "ChatAnthropic", "ANTHROPIC_API_KEY", True),
    ],
)
def test_temperature_is_only_sent_where_it_is_honoured(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    package: str,
    cls: str,
    key: str,
    has_temperature: bool,
) -> None:
    seen: dict[str, Any] = {}

    class Chat:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

    module = SimpleNamespace(**{cls: Chat})
    real = importlib.import_module
    monkeypatch.setattr(
        importlib, "import_module", lambda name: module if name == package else real(name)
    )
    llm.make_langchain_backend(provider, "m", {key: "k" * 24}, Redactor())
    assert ("temperature" in seen) is has_temperature
    assert seen["max_retries"] == 0


def test_no_log_line_carries_the_signature(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    client = LLMClient(LangChainBackend(FakeChat(REAL_SHAPE)), "m", Redactor(), UNMETERED)
    client.complete("prompt")
    assert SIGNATURE not in caplog.text and "extras" not in caplog.text
