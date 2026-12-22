"""`fairrent ask`: config guards, replay, and the terminal approval loop. No network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from fairrent import ask as ask_module
from fairrent.agent import graph as agent_graph
from fairrent.agent.llm import UNMETERED, LLMClient, Usage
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
        kw.setdefault("log_file", recordings / "fairrent.log")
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
    assert "© State of New South Wales. For current information go to www.nsw.gov.au." in text


def test_the_approver_is_asked_for_when_not_given(recorded: Path) -> None:
    term = Terminal("approve", "Alex")
    assert term.run(recorded) == 0 and "Approved by Alex" in "\n".join(term.said)
    assert "Approver name: " in term.asked


def test_reject_exits_ten_and_prints_no_approved_report(recorded: Path) -> None:
    term = Terminal("reject")
    assert term.run(recorded) == 10
    assert not any("Approved by" in line for line in term.said)


def test_a_decision_after_the_ttl_exits_eleven_and_is_not_a_rejection(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def too_late(_graph: Any, run_id: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        return {"run_id": run_id, "status": "expired", "reason": "expired", "awaiting": False}

    monkeypatch.setattr(agent_graph, "resume_run", too_late)
    term = Terminal("approve")
    assert term.run(recorded, approver="Sam") == ask_module.EXIT_NO_REPORT
    assert any(line.startswith("expired:") for line in term.errors)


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


def test_a_run_summary_names_calls_and_says_tokens_were_not_reported_on_replay(
    recorded: Path,
) -> None:
    term = Terminal("approve")
    term.run(recorded, approver="Sam")
    summary = [line for line in term.errors if line.startswith("run:")]
    assert len(summary) == 1
    assert "LLM calls" in summary[0] and "tokens: not reported" in summary[0]
    assert "KEY" not in summary[0]


def _summaries(term: Terminal) -> list[str]:
    return [line for line in term.errors if line.startswith("run:")]


def test_the_summary_prints_once_on_every_exit_path(recorded: Path, tmp_path: Path) -> None:
    for answers in (["reject"], ["approve", "Sam"]):  # rejected by the person, approved
        term = Terminal(*answers)
        term.run(recorded)
        assert len(_summaries(term)) == 1 and term.errors[-1].startswith("run:")
    term = Terminal()
    term.run(tmp_path / "empty")  # missing recording
    assert len(_summaries(term)) == 1 and term.errors[-1].startswith("run:")
    term = Terminal()  # input ends at the approval question
    term.ask = lambda _p: (_ for _ in ()).throw(EOFError())  # type: ignore[method-assign]
    term.run(recorded, approver="Sam")
    assert len(_summaries(term)) == 1 and term.errors[-1].startswith("run:")


def test_the_summary_prints_even_when_something_unexpected_fails(recorded: Path) -> None:
    class Broken(FakeTools):
        def call(
            self, name: str, args: dict[str, Any], timeout: float | None = None
        ) -> dict[str, Any]:
            raise RuntimeError("boom")

    term = Terminal("approve")  # inside a node: the run ends `error` (AC-85), nothing propagates
    assert term.run(recorded, approver="Sam", tools=Broken({})) == ask_module.EXIT_ERROR
    assert len(_summaries(term)) == 1


def test_the_summary_prints_when_an_exception_escapes(
    recorded: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(ask_module.agent_graph, "start_run", broken)
    term = Terminal("approve")
    with pytest.raises(RuntimeError):
        term.run(recorded, approver="Sam")
    assert len(_summaries(term)) == 1


def test_the_summary_shows_reported_tokens_and_partial_reports() -> None:
    class Backend:
        last_usage: Usage | None = Usage(10, 4, 14)

        def __call__(self, prompt: str) -> str:
            return "x"

    backend = Backend()
    client = LLMClient(backend, "m", Redactor(), UNMETERED)
    client.complete("a")
    assert "tokens: in 10, out 4, total 14, " in ask_module.run_summary(client, 1.0)
    backend.last_usage = None
    client.complete("b")
    line = ask_module.run_summary(client, 1.25)
    assert "(1 of 2 calls reported)" in line and "took 1.2s" in line or "took 1.3s" in line


def test_the_report_prints_once_with_a_facts_line_and_approval_adds_only_the_stamp(
    recorded: Path,
) -> None:
    term = Terminal("approve")
    assert term.run(recorded, approver="Sam Reviewer") == 0
    text = "\n".join(term.said)
    assert text.count("## Subject") == 1 and text.count("## Caveats") == 1
    assert "Checked against the data:" in text
    assert text.rstrip().splitlines()[-1].startswith("*Approved by Sam Reviewer on 20")


def test_a_model_failure_shows_the_code_and_the_log_path_not_the_provider_text(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def echo(prompt: str) -> str:
        raise RuntimeError("400 bad request, you sent: PROVIDERMARKER")

    monkeypatch.setattr(
        ask_module,
        "build_client",
        lambda *a, **k: LLMClient(echo, "m", Redactor(), UNMETERED),
    )
    log_file = tmp_path / "logs" / "fairrent.log"
    term = Terminal()
    assert term.run(recorded, log_file=log_file) == ask_module.EXIT_ERROR
    shown = "\n".join(term.errors + term.said)
    assert "LLM_CALL_FAILED" in shown and f"details in the log: {log_file}" in shown
    assert "PROVIDERMARKER" not in shown
    assert "PROVIDERMARKER" in log_file.read_text()
    assert log_file.stat().st_mode & 0o777 == 0o600


def _failing_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def echo(prompt: str) -> str:
        raise RuntimeError("400 bad request, you sent: PROVIDERMARKER")

    monkeypatch.setattr(
        ask_module, "build_client", lambda *a, **k: LLMClient(echo, "m", Redactor(), UNMETERED)
    )


def test_a_log_that_cannot_be_written_never_puts_the_detail_on_the_terminal(
    recorded: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _failing_model(monkeypatch)
    term = Terminal()
    assert term.run(recorded, log_file=tmp_path) == ask_module.EXIT_ERROR  # a directory
    shown = capsys.readouterr()
    everything = shown.out + shown.err + "".join(term.errors + term.said)
    assert "could not write the error log" in shown.err and "PROVIDERMARKER" not in everything


def test_an_existing_log_is_made_private_and_a_link_is_not_followed(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing_model(monkeypatch)
    loose = tmp_path / "loose.log"
    loose.touch(mode=0o644)
    loose.chmod(0o644)
    Terminal().run(recorded, log_file=loose)
    assert loose.stat().st_mode & 0o777 == 0o600

    target, link = tmp_path / "target", tmp_path / "link.log"
    target.write_text("untouched")
    link.symlink_to(target)
    Terminal().run(recorded, log_file=link)
    assert target.read_text() == "untouched"


def test_the_terminal_says_when_the_draft_is_the_one_from_before() -> None:
    said: list[str] = []
    ask_module._decide(
        {"draft": "Old draft.", "redraft_error": "DRAFT_FAILED"},
        "Ada",
        lambda _question: "reject",
        said.append,
    )
    assert any("DRAFT_FAILED" in line and "unchanged" in line for line in said)


def test_a_providers_limit_still_shows_its_code_and_the_log_path(
    recorded: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def limited(prompt: str) -> str:
        error = Exception("429 GenerateRequestsPerDay exceeded")
        error.status_code = 429  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(
        ask_module,
        "build_client",
        lambda *a, **k: LLMClient(limited, "m", Redactor(), UNMETERED),
    )
    log_file = tmp_path / "logs" / "fairrent.log"
    term = Terminal()
    assert term.run(recorded, log_file=log_file) == ask_module.EXIT_ERROR
    shown = "\n".join(term.errors + term.said)
    assert "DAILY_QUOTA" in shown and f"details in the log: {log_file}" in shown
