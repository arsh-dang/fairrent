"""Call budget, LLMClient gate, replay/record, eval runner and list_models (offline, fake keys)."""

import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from fairrent.agent.budget import (
    PACIFIC,
    BudgetStateError,
    CallBudget,
    DailyQuotaExceeded,
    Limits,
    RateLimitTimeout,
)
from fairrent.agent.llm import (
    UNMETERED,
    LLMClient,
    LLMError,
    MissingRecording,
    make_langchain_backend,
)
from fairrent.agent.replay import (
    RecordingBackend,
    RecordingFormatError,
    ReplayBackend,
    recording_key,
    recordings_path,
)
from fairrent.redact import Redactor

ROOT = Path(__file__).resolve().parent.parent
KEY = "AIza" + "FakeGeminiKey0123456789abcdefghijk"
MODEL = "fake-flash-lite-model"  # a placeholder, not a real model ID


def load_script(name: str, relative: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class FakeTime:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.now = start
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_budget(
    tmp_path: Path, ft: FakeTime, rpm: int = 12, cap: int = 480, wait: float = 60.0
) -> CallBudget:
    return CallBudget(
        tmp_path / "budget.json", Limits(rpm, cap), clock=ft.clock, sleep=ft.sleep, max_wait_s=wait
    )


# ---- budget ----------------------------------------------------------------------------------


def test_defaults_are_12_rpm_and_below_500_per_day() -> None:
    assert Limits().rpm == 12 and Limits().daily_cap < 500


def test_rpm_limit_waits_for_the_window(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=3)
    for _ in range(3):
        budget.acquire(MODEL)
    assert ft.slept == []
    budget.acquire(MODEL)  # fourth call inside a minute must wait about 60 s
    assert ft.slept and 59 <= sum(ft.slept) <= 61


def test_wait_longer_than_allowed_fails_clearly(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=1, wait=5.0)
    budget.acquire(MODEL)
    with pytest.raises(RateLimitTimeout, match="RPM"):
        budget.acquire(MODEL)


def test_daily_cap_stops_cleanly_with_a_clear_message(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=100, cap=3)
    for _ in range(3):
        budget.acquire(MODEL)
    with pytest.raises(DailyQuotaExceeded) as info:
        budget.acquire(MODEL)
    message = str(info.value)
    assert "midnight Pacific" in message and "per project" in message and "3 of 3" in message
    assert budget.used_today(MODEL) == (3, 3)


def test_counter_resets_on_the_next_pacific_day(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=100, cap=2)
    budget.acquire(MODEL)
    budget.acquire(MODEL)
    ft.now += 24 * 3600
    budget.acquire(MODEL)  # new Pacific date: allowed again
    assert budget.used_today(MODEL)[0] == 1


def test_reset_happens_at_midnight_pacific_not_utc(tmp_path: Path) -> None:
    pacific_evening = datetime(2026, 12, 21, 23, 30, tzinfo=PACIFIC).timestamp()
    ft = FakeTime(pacific_evening)
    budget = make_budget(tmp_path, ft, rpm=100, cap=1)
    budget.acquire(MODEL)
    ft.now += 40 * 60  # 00:10 Pacific next day, still the same UTC-evening of a later UTC date
    budget.acquire(MODEL)  # the Pacific date has changed
    assert budget.used_today(MODEL)[0] == 1


def test_models_are_counted_separately(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=100, cap=1)
    budget.acquire("model-a")
    budget.acquire("model-b")
    with pytest.raises(DailyQuotaExceeded):
        budget.acquire("model-a")


def test_two_processes_share_one_budget_file(tmp_path: Path) -> None:
    ft = FakeTime()
    first = make_budget(tmp_path, ft, rpm=100, cap=2)
    second = make_budget(tmp_path, ft, rpm=100, cap=2)
    first.acquire(MODEL)
    second.acquire(MODEL)
    with pytest.raises(DailyQuotaExceeded):
        first.acquire(MODEL)


def test_corrupt_budget_file_fails_closed(tmp_path: Path) -> None:
    ft = FakeTime()
    (tmp_path / "budget.json").write_text("{not json")
    with pytest.raises(BudgetStateError, match="Delete it"):
        make_budget(tmp_path, ft).acquire(MODEL)


def test_invalid_limits_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        CallBudget(tmp_path / "b.json", Limits(0, 10))


# ---- LLMClient gate --------------------------------------------------------------------------


def test_client_gate_counts_and_meters(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=100, cap=2)
    client = LLMClient(lambda p: f"echo {p}", MODEL, Redactor(), budget)
    assert client.complete("a") == "echo a"
    client.complete("b")
    assert client.calls == 2
    with pytest.raises(DailyQuotaExceeded):
        client.complete("c")
    assert client.calls == 2  # the backend was not called once the cap was hit


def test_backend_failure_is_scrubbed_and_unchained(tmp_path: Path) -> None:
    def failing(_: str) -> str:
        raise RuntimeError(f"401 for https://h.invalid/v1?key={KEY}")

    redactor = Redactor([KEY])
    client = LLMClient(failing, MODEL, redactor, UNMETERED)
    with pytest.raises(LLMError) as info:
        client.complete("x")
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert KEY not in redactor.safe_exception(info.value)


# ---- replay and record -----------------------------------------------------------------------


def test_record_then_replay_costs_no_calls(tmp_path: Path) -> None:
    redactor = Redactor([KEY])
    path = recordings_path(tmp_path, "gemini", MODEL)
    live_calls: list[str] = []

    def inner(prompt: str) -> str:
        live_calls.append(prompt)
        return f"canned answer {KEY}"

    recorder = RecordingBackend(inner, path, "gemini", MODEL, redactor)
    assert KEY in recorder("synthetic prompt")  # the caller gets the real response...
    stored = path.read_text()
    assert KEY not in stored and "synthetic prompt" not in stored  # ...the file does not
    replay = ReplayBackend(path, "gemini", MODEL)
    assert "canned answer" in replay("synthetic prompt")
    assert len(live_calls) == 1


def test_recording_a_prompt_again_replaces_its_row(tmp_path: Path) -> None:
    path = recordings_path(tmp_path, "gemini", MODEL)
    replies = iter(["first", "other", "second"])
    recorder = RecordingBackend(lambda _p: next(replies), path, "gemini", MODEL, Redactor())
    recorder("prompt-1")
    recorder("prompt-2")
    recorder("prompt-1")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [row["response"] for row in rows] == ["other", "second"]
    assert len({row["key"] for row in rows}) == 2
    assert ReplayBackend(path, "gemini", MODEL)("prompt-1") == "second"
    assert [p.name for p in path.parent.iterdir()] == [path.name]  # no temp file left


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_reply_with_a_line_separator_survives_a_rewrite(tmp_path: Path, separator: str) -> None:
    path = recordings_path(tmp_path, "gemini", MODEL)
    replies = iter([f"a{separator}b", "other"])
    recorder = RecordingBackend(lambda _p: next(replies), path, "gemini", MODEL, Redactor())
    recorder("prompt-1")
    recorder("prompt-2")
    assert ReplayBackend(path, "gemini", MODEL)("prompt-1") == f"a{separator}b"


def test_replay_never_falls_back_to_a_live_call(tmp_path: Path) -> None:
    replay = ReplayBackend(tmp_path / "none.jsonl", "gemini", MODEL)
    with pytest.raises(MissingRecording, match="--live"):
        replay("never recorded")


def test_recording_key_depends_on_provider_model_and_prompt() -> None:
    base = recording_key("gemini", "m1", "p")
    assert base != recording_key("anthropic", "m1", "p")
    assert base != recording_key("gemini", "m2", "p")
    assert base != recording_key("gemini", "m1", "q")


def patch_runner(runner: ModuleType, stub: Any) -> None:
    """Replace the graph run and the judge so these tests exercise only the runner's own logic."""
    runner.run_task = stub
    runner.judge = lambda _task, _rec: []


# ---- eval runner -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def runner() -> ModuleType:
    return load_script("run_evals_under_test", "evals/run_evals.py")


def test_tasks_file_matches_the_spec_split(runner: ModuleType) -> None:
    tasks = runner.load_tasks(ROOT / "evals" / "tasks.json")
    assert [t["id"] for t in tasks] == [f"E{i}" for i in range(1, 50)]
    groups: dict[str, int] = {}
    for t in tasks:
        groups[t["group"]] = groups.get(t["group"], 0) + 1
    assert groups == {
        "nsw_record": 17,
        "vic_median": 12,
        "thin_record": 4,
        "ambiguous": 4,
        "adversarial": 8,
        "scope_guard": 4,
    }


def test_replay_is_the_default_and_live_is_explicit(runner: ModuleType) -> None:
    assert not runner.parse_args(["--model", "m"]).live
    assert runner.parse_args(["--model", "m", "--live"]).live
    with pytest.raises(SystemExit):
        runner.parse_args(["--replay", "--live"])


def test_no_model_default(runner: ModuleType, tmp_path: Path) -> None:
    args = runner.parse_args(["--recordings", str(tmp_path)])
    with pytest.raises(SystemExit, match="--model"):
        runner.client_factory(args, {}, Redactor())


def test_live_needs_the_provider_key(runner: ModuleType, tmp_path: Path) -> None:
    args = runner.parse_args(["--model", MODEL, "--live", "--recordings", str(tmp_path)])
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        runner.client_factory(args, {}, Redactor())


def test_replay_run_makes_zero_live_calls(runner: ModuleType, tmp_path: Path) -> None:
    path = recordings_path(tmp_path, "gemini", MODEL)
    RecordingBackend(lambda p: "ok", path, "gemini", MODEL, Redactor())("prompt-1")
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1,E2"])

    def run_task(
        task: dict[str, Any], client: LLMClient, _fx: Any = None, _as_of: Any = None
    ) -> dict[str, Any]:
        return {"status": "ok", "text": client.complete("prompt-1")}

    patch_runner(runner, run_task)
    assert runner.run(args, {}) == 0


def test_replay_run_reports_missing_recordings(
    runner: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1"])

    def run_task(
        task: dict[str, Any], client: LLMClient, _fx: Any = None, _as_of: Any = None
    ) -> dict[str, Any]:
        return {"status": "ok", "text": client.complete("unrecorded")}

    patch_runner(runner, run_task)
    assert runner.run(args, {}) == 5
    assert "no_recording" in capsys.readouterr().out


def test_quota_stop_is_incomplete_not_a_pass(
    runner: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1,E2"])

    def run_task(
        task: dict[str, Any], client: LLMClient, _fx: Any = None, _as_of: Any = None
    ) -> dict[str, Any]:
        raise DailyQuotaExceeded("daily limit")

    patch_runner(runner, run_task)
    assert runner.run(args, {}) == 4
    out = json.loads(capsys.readouterr().out.split("History row")[0])
    assert [r["outcome"] for r in out["results"]] == ["incomplete", "not_run"]


# ---- scripts/list_models.py ------------------------------------------------------------------


@pytest.fixture(scope="module")
def lister() -> ModuleType:
    return load_script("list_models_under_test", "scripts/list_models.py")


def test_list_models_paginates_strips_prefix_and_filters(lister: ModuleType) -> None:
    pages = {
        None: {
            "models": [{"name": "models/alpha-flash-lite-x"}, {"name": "models/other"}],
            "nextPageToken": "t2",
        },
        "t2": {"models": [{"name": "models/beta-FLASH-LITE-y"}]},
    }
    ids = lister.list_model_ids(KEY, fetch=lambda key, token: pages[token])
    assert ids == ["alpha-flash-lite-x", "beta-FLASH-LITE-y", "other"]
    assert lister.select(ids, "flash-lite") == ["alpha-flash-lite-x", "beta-FLASH-LITE-y"]
    assert lister.select(ids, None) == ids


def test_list_models_sends_the_key_as_a_header_not_in_the_url(
    lister: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self, *a: object) -> bytes:
            return b'{"models": []}'

    def fake_urlopen(request: Any, timeout: float) -> Response:
        seen["url"], seen["headers"] = request.full_url, dict(request.header_items())
        return Response()

    monkeypatch.setattr(lister.OPENER, "open", fake_urlopen)
    lister.fetch_page(KEY, None)
    assert KEY not in seen["url"]
    assert seen["headers"].get("X-goog-api-key") == KEY


def test_list_models_errors_never_show_the_key(
    lister: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(key: str, token: str | None) -> dict[str, Any]:
        raise RuntimeError(f"failed calling ?key={KEY}")

    monkeypatch.setattr(lister, "fetch_page", boom)
    monkeypatch.setattr(lister, "list_model_ids", lambda key: lister_fail(key))

    def lister_fail(key: str) -> list[str]:
        raise RuntimeError(f"failed calling ?key={key}")

    assert lister.main([], {"GEMINI_API_KEY": KEY}) == 1
    captured = capsys.readouterr()
    assert KEY not in captured.out + captured.err


def test_list_models_requires_the_key(
    lister: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert lister.main([], {}) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


# ---- review follow-ups -----------------------------------------------------------------------


def test_budget_file_with_bad_types_fails_closed(tmp_path: Path) -> None:
    ft = FakeTime()
    for bad in (
        '{"models": {"m": {"count": "x"}}}',
        '{"models": {"m": {"count": -5}}}',
        '{"models": {"m": {"recent": [NaN]}}}',
        '{"models": {"m": "oops"}}',
        '{"models": []}',
    ):
        (tmp_path / "budget.json").write_text(bad)
        with pytest.raises(BudgetStateError):
            make_budget(tmp_path, ft).acquire("m")


def test_model_ids_are_normalised_for_the_counter(tmp_path: Path) -> None:
    ft = FakeTime()
    budget = make_budget(tmp_path, ft, rpm=100, cap=1)
    budget.acquire("models/Some-Model")
    with pytest.raises(DailyQuotaExceeded):
        budget.acquire("some-model")


def test_unmetered_client_counts_completions_but_no_live_calls(tmp_path: Path) -> None:
    unmetered = LLMClient(lambda p: "x", MODEL, Redactor(), UNMETERED)
    unmetered.complete("a")
    assert (unmetered.calls, unmetered.live_calls) == (1, 0)
    metered = LLMClient(lambda p: "x", MODEL, Redactor(), make_budget(tmp_path, FakeTime()))
    metered.complete("a")
    assert (metered.calls, metered.live_calls) == (1, 1)


def test_malformed_recording_line_is_a_clear_error(tmp_path: Path) -> None:
    path = recordings_path(tmp_path, "gemini", MODEL)
    path.parent.mkdir(parents=True)
    path.write_text('{"key": "k", "response": "r"}\n{broken\n')
    with pytest.raises(RecordingFormatError, match="line 2"):
        ReplayBackend(path, "gemini", MODEL)


def test_recordings_path_rejects_unknown_provider(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        recordings_path(tmp_path, "../evil", MODEL)
    safe = recordings_path(tmp_path, "gemini", "../../etc/passwd")
    assert safe.parent == tmp_path / "gemini" and "/" not in safe.name


class FakeChat:
    def __init__(self, **kwargs: Any) -> None:
        FakeChat.kwargs = kwargs
        if kwargs.get("model") == "explode":
            raise ValueError(f"1 validation error input_value={KEY}")

    kwargs: dict[str, Any] = {}

    def invoke(self, prompt: str) -> Any:
        return type("Reply", (), {"content": f"re: {prompt}"})()


def test_langchain_backend_disables_library_retries_and_sets_a_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = type("M", (), {"ChatGoogleGenerativeAI": FakeChat, "ChatAnthropic": FakeChat})
    monkeypatch.setattr("fairrent.agent.llm.importlib.import_module", lambda name: module)
    for provider, key_name in (("gemini", "GEMINI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY")):
        backend = make_langchain_backend(provider, MODEL, {key_name: f' "{KEY}" '}, Redactor())
        assert FakeChat.kwargs["max_retries"] == 0
        assert FakeChat.kwargs["timeout"] > 0
        assert KEY in json.dumps(FakeChat.kwargs)  # key passed, normalised (quotes stripped)
        assert '"' not in [v for v in FakeChat.kwargs.values() if isinstance(v, str)][1]
        assert backend("hi") == "re: hi"


def test_langchain_construction_errors_are_scrubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    module = type("M", (), {"ChatGoogleGenerativeAI": FakeChat})
    monkeypatch.setattr("fairrent.agent.llm.importlib.import_module", lambda name: module)
    with pytest.raises(LLMError) as info:
        make_langchain_backend("gemini", "explode", {"GEMINI_API_KEY": KEY}, Redactor([KEY]))
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_langchain_backend_requires_a_model() -> None:
    with pytest.raises(ValueError, match="MODEL_NAME"):
        make_langchain_backend("gemini", "", {}, Redactor())


def test_replay_never_builds_a_live_backend(
    runner: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*a: Any, **k: Any) -> None:
        raise AssertionError("replay must not build a live backend")

    monkeypatch.setattr(runner, "make_langchain_backend", forbidden)
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1"])
    patch_runner(runner, lambda t, c, f=None, a=None: {"status": "ok"})
    assert runner.run(args, {"GEMINI_API_KEY": KEY}) == 0


def test_live_refuses_debug_and_tracing_settings(runner: ModuleType, tmp_path: Path) -> None:
    args = runner.parse_args(["--model", MODEL, "--live", "--recordings", str(tmp_path)])
    env = {"GEMINI_API_KEY": KEY, "LANGCHAIN_TRACING_V2": "true"}
    with pytest.raises(SystemExit, match="LANGCHAIN_TRACING_V2"):
        runner.client_factory(args, env, Redactor.from_env(env))


def test_live_only_accepts_task_files_under_evals(runner: ModuleType, tmp_path: Path) -> None:
    outside = tmp_path / "real_user_text.json"
    outside.write_text('{"tasks": []}')
    args = runner.parse_args(
        ["--model", MODEL, "--live", "--tasks", str(outside), "--recordings", str(tmp_path)]
    )
    env = {"GEMINI_API_KEY": KEY}
    with pytest.raises(SystemExit, match="under evals"):
        runner.client_factory(args, env, Redactor.from_env(env))


def test_eval_output_is_scrubbed(
    runner: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1"])
    env = {"GEMINI_API_KEY": KEY}

    def run_task(
        task: dict[str, Any], client: LLMClient, _fx: Any = None, _as_of: Any = None
    ) -> dict[str, Any]:
        raise LLMError("LLM_CALL_FAILED", f"the model echoed {KEY}")

    patch_runner(runner, run_task)
    assert runner.run(args, env) == 1
    out = capsys.readouterr().out
    assert KEY not in out and "[REDACTED]" in out


def test_llm_error_in_a_task_is_reported_not_fatal(
    runner: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = runner.parse_args(["--model", MODEL, "--recordings", str(tmp_path), "--only", "E1,E2"])

    def run_task(
        task: dict[str, Any], client: LLMClient, _fx: Any = None, _as_of: Any = None
    ) -> dict[str, Any]:
        raise LLMError("LLM_CALL_FAILED", "boom")

    patch_runner(runner, run_task)
    assert runner.run(args, {}) == 1
    out = json.loads(capsys.readouterr().out.split("History row")[0])
    assert len(out["results"]) == 2 and out["results"][0]["outcome"] == "error"


def test_list_models_http_error_branch_is_scrubbed(
    lister: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(key: str) -> list[str]:
        raise lister.urllib.error.HTTPError("https://h.invalid", 403, f"bad key {KEY}", None, None)  # type: ignore[arg-type]

    monkeypatch.setattr(lister, "list_model_ids", fail)
    assert lister.main([], {"GEMINI_API_KEY": KEY}) == 1
    captured = capsys.readouterr()
    assert "403" in captured.err and KEY not in captured.out + captured.err


def test_list_models_escapes_the_page_token_and_refuses_redirects(
    lister: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, str] = {}

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *a: object) -> None:
            return None

        def read(self, *a: object) -> bytes:
            return b'{"models": []}'

    def fake_open(request: Any, timeout: float) -> Response:
        seen["url"] = request.full_url
        return Response()

    monkeypatch.setattr(lister.OPENER, "open", fake_open)
    lister.fetch_page(KEY, "a&b=c")
    assert "pageToken=a%26b%3Dc" in seen["url"] and "&b=c" not in seen["url"]
    handler = lister._NoRedirect()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://other.invalid") is None


def test_list_models_drops_ids_with_control_characters(lister: ModuleType) -> None:
    page = {"models": [{"name": "models/ok-flash-lite"}, {"name": "models/bad\x1b[31m-flash-lite"}]}
    assert lister.list_model_ids(KEY, fetch=lambda k, t: page) == ["ok-flash-lite"]
