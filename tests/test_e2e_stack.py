"""The browser tests' launcher: what must hold even when it fails (SPEC AC-105). No network."""

from __future__ import annotations

import signal
import socket
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import e2e_stack
import pgsupport

REPO = Path(__file__).resolve().parents[1]


def test_the_cluster_is_stopped_and_removed_when_start_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def run(command: list[str], **_kw: Any) -> None:
        commands.append(command)
        if "start" in command:
            raise SystemExit(0)  # a signal arriving while the server comes up

    monkeypatch.setattr(pgsupport.subprocess, "run", run)
    monkeypatch.setattr(pgsupport, "find_binary", lambda name: name)
    with pytest.raises(SystemExit), pgsupport.throwaway_cluster("frtest"):
        pass
    assert commands[-1][0] == "pg_ctl" and commands[-1][-1] == "stop"
    assert not Path(commands[0][2]).parent.exists()


def test_the_state_file_is_new_and_private_and_follows_no_link(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.write_text("keep")
    state = tmp_path / "state.json"
    state.symlink_to(other)
    e2e_stack.write_state(state, {"token": "t"})
    assert other.read_text() == "keep" and not state.is_symlink()
    assert stat.S_IMODE(state.stat().st_mode) == 0o600
    state.chmod(0o666)  # someone else's file in the way is replaced, not written into
    e2e_stack.write_state(state, {"token": "u"})
    assert stat.S_IMODE(state.stat().st_mode) == 0o600


def test_a_file_put_in_the_way_after_the_unlink_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state = tmp_path / "state.json"
    state.write_text("planted")
    monkeypatch.setattr(Path, "unlink", lambda *_a, **_kw: None)
    with pytest.raises(FileExistsError):
        e2e_stack.write_state(state, {"token": "t"})
    assert state.read_text() == "planted"


def test_a_missing_program_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(e2e_stack, "find_binary", lambda name: None if name == "psql" else name)
    with pytest.raises(SystemExit, match="psql"):
        e2e_stack.required_programs()


def test_closing_the_terminal_also_cleans_up() -> None:
    before = {s: signal.getsignal(s) for s in e2e_stack.STOP_SIGNALS}
    try:
        assert signal.SIGHUP in before
        e2e_stack.handle_stops()
        for number in e2e_stack.STOP_SIGNALS:
            assert signal.getsignal(number) is e2e_stack._stop
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def test_it_waits_until_the_api_listens() -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) as running:
            try:
                e2e_stack.wait_for_port(server.getsockname()[1], running, seconds=5)
            finally:
                running.kill()


def test_it_gives_up_when_the_api_has_stopped() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))  # bound but not listening
        with subprocess.Popen([sys.executable, "-c", "pass"]) as stopped:
            stopped.wait()
            with pytest.raises(SystemExit, match="API"):
                e2e_stack.wait_for_port(taken.getsockname()[1], stopped, seconds=5)


def test_review_commit_runs_the_browser_tests_for_server_changes() -> None:
    skill = (REPO / ".claude/skills/review-commit/SKILL.md").read_text()
    step = next(line for line in skill.splitlines() if line.startswith("2a."))
    for path in ("src/", "migrations/", "tests/e2e_stack.py", "web/"):
        assert path in step
    assert "pnpm --dir web e2e" in step
