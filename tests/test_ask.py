"""`fairrent ask`: config guards, replay, and the terminal approval loop. No network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from fairrent import ask as ask_module
from fairrent.agent import graph as agent_graph
from fairrent.agent.llm import UNMETERED, LLMClient
from fairrent.agent.replay import RecordingBackend, recordings_path
from fairrent.redact import Redactor
from test_graph import AS_OF, ASK, FakeTools, Model, comparison

SETTINGS = {"MODEL_PROVIDER": "gemini", "MODEL_NAME": "test-model", "GEMINI_API_KEY": "k" * 24}


def tools() -> FakeTools:
    return FakeTools(
        {"compare_rent": comparison(), "nearby_areas": {"nearby": []}, "rent_stats": {}}
    )


def record(directory: Path, model: Model, text: str) -> None:
    """Record the scripted model once (what `--live` would do), so ask can replay it."""
    path = recordings_path(directory, "gemini", "test-model")
    backend = RecordingBackend(model, path, "gemini", "test-model", Redactor())
    llm = LLMClient(backend, "test-model", Redactor(), UNMETERED)
    graph = agent_graph.build_graph(llm, tools(), checkpointer=InMemorySaver())
    agent_graph.start_run(graph, text, as_of=AS_OF)


@pytest.fixture
def recorded(tmp_path: Path) -> Path:
    record(tmp_path, Model(), ASK)
    return tmp_path


class Terminal:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.said: list[str] = []
        self.errors: list[str] = []
        self.asked: list[str] = []

    def ask(self, prompt: str) -> str:
        self.asked.append(prompt)
        return self.answers.pop(0)

    def run(
        self, recordings: Path, settings: dict[str, str] | None = None, text: str = ASK, **kw: Any
    ) -> int:
        kw.setdefault("synthetic", True)
        kw.setdefault("tools", tools())
        return ask_module.run_ask(
            text,
            SETTINGS if settings is None else settings,
            recordings=recordings,
            as_of=AS_OF,
            ask=self.ask,
            say=self.said.append,
            err=self.errors.append,
            **kw,
        )


def test_approve_prints_the_final_report_and_exits_zero(recorded: Path) -> None:
    term = Terminal("approve")
    assert term.run(recorded, approver="Sam Reviewer") == 0
    text = "\n".join(term.said)
    assert "## Caveats" in text and "Approved by Sam Reviewer" in text


def test_the_approver_is_asked_for_when_not_given(recorded: Path) -> None:
    term = Terminal("approve", "Alex")
    assert term.run(recorded) == 0 and "Approved by Alex" in "\n".join(term.said)
    assert "Approver name: " in term.asked


def test_reject_exits_ten_and_prints_no_approved_report(recorded: Path) -> None:
    term = Terminal("reject")
    assert term.run(recorded) == 10
    assert not any("Approved by" in line for line in term.said)


def test_an_unclear_answer_asks_again_and_nothing_is_approved_by_default(recorded: Path) -> None:
    term = Terminal("", "maybe", "approve")
    assert term.run(recorded, approver="Sam") == 0
    assert len(term.asked) == 3


def test_endless_unclear_answers_do_not_loop_forever_or_approve(recorded: Path) -> None:
    term = Terminal(*["?"] * ask_module.MAX_ANSWERS)
    code = term.run(recorded)
    assert code != 0 and not any("Approved by" in line for line in term.said)


def test_free_tier_needs_the_synthetic_flag(recorded: Path) -> None:
    term = Terminal()
    assert term.run(recorded, synthetic=False) == 2 and "synthetic" in term.errors[0]


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {**SETTINGS, "MODEL_NAME": ""},
        {**SETTINGS, "GEMINI_API_KEY": ""},
        {**SETTINGS, "LANGCHAIN_TRACING_V2": "true"},
    ],
)
def test_config_errors_exit_two_and_name_no_secret(
    recorded: Path, settings: dict[str, str]
) -> None:
    term = Terminal()
    assert term.run(recorded, settings=settings) == 2
    assert "k" * 24 not in "".join(term.errors)


def test_a_missing_recording_is_a_clear_error_not_a_crash(tmp_path: Path) -> None:
    term = Terminal()
    assert term.run(tmp_path) == 12
    assert "No recording" in term.errors[0] and "--live" in term.errors[0]


def test_a_non_rent_message_exits_eleven(tmp_path: Path) -> None:
    model = Model()
    model.parse = lambda _p: '{"is_rent_check": false}'
    record(tmp_path, model, "write me a poem")
    term = Terminal()
    assert term.run(tmp_path, text="write me a poem") == 11
    assert "rejected_request" in term.errors[0]


def test_the_data_server_child_sees_only_its_own_settings() -> None:
    settings = {
        **SETTINGS,
        "FAIRRENT_DB_HOST": "/sock",
        "FAIRRENT_TOOLS_PASSWORD": "p" * 20,
        "FAIRRENT_LOADER_PASSWORD": "l" * 20,
        "FAIRRENT_API_PASSWORD": "a" * 20,
    }
    transport = ask_module.stdio_tools(settings)._target  # type: ignore[attr-defined]
    child = getattr(transport, "env")  # noqa: B009 - the attribute is named like the env file
    assert set(child) <= {*ask_module.dbconfig.TOOLS_ENV, "PATH"}
    assert "GEMINI_API_KEY" not in child and "FAIRRENT_LOADER_PASSWORD" not in child
