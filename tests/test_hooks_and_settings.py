"""The Bash guard for secrets files and the hardening rules in .claude/settings.json."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "block_env.py"
SETTINGS = json.loads((ROOT / ".claude" / "settings.json").read_text())


def run_hook(stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-I", str(HOOK)], input=stdin, text=True, capture_output=True, check=False
    )


def run_command(command: str) -> int:
    return run_hook(json.dumps({"tool_input": {"command": command}})).returncode


@pytest.mark.parametrize(
    "command",
    [
        "cat .env",
        "cat ./.env",
        "grep KEY .env.local",
        "head -1 .env.production",
        "source .envrc",
        "cat .envrc",
        "python -c \"print(open('.env').read())\"",
        "cat .env.example .env",
    ],
)
def test_commands_touching_secrets_files_are_blocked(command: str) -> None:
    assert run_command(command) == 2


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "git status",
        "cat .env.example",
        "ls .venv/bin",
        "uv run pytest -q",
        "echo environment",
    ],
)
def test_ordinary_commands_pass(command: str) -> None:
    assert run_command(command) == 0


@pytest.mark.parametrize(
    "stdin",
    ["", "not json", "[]", "{}", '{"tool_input": {}}', '{"tool_input": {"command": 5}}', "null"],
)
def test_hook_fails_closed_on_bad_input(stdin: str) -> None:
    result = run_hook(stdin)
    assert result.returncode == 2
    assert "failing closed" in result.stderr


def hook_commands(event: str) -> list[str]:
    entries: list[dict[str, Any]] = SETTINGS["hooks"][event]
    return [h["command"] for entry in entries for h in entry["hooks"]]


def test_force_push_and_destructive_psql_are_denied() -> None:
    deny = SETTINGS["permissions"]["deny"]
    for pattern in (
        "Bash(git push --force*)",
        "Bash(git push -f*)",
        "Bash(psql *DROP *)",
        "Bash(psql *TRUNCATE*)",
        "Bash(psql *DELETE FROM*)",
        "Bash(dropdb*)",
        "Read(./.env)",
        "Read(./.env.*)",
    ):
        assert pattern in deny
    assert "Bash(git push *)" in SETTINGS["permissions"]["ask"]


def test_ruff_hook_no_longer_swallows_failures() -> None:
    (command,) = hook_commands("PostToolUse")
    assert "; true" not in command
    assert "exit 2" in command


def test_stop_hook_treats_no_tests_as_failure() -> None:
    (command,) = hook_commands("Stop")
    assert "-ne 5" not in command
    assert "exit 2" in command


def test_env_guard_is_registered_for_bash_with_an_absolute_path() -> None:
    (entry,) = SETTINGS["hooks"]["PreToolUse"]
    assert entry["matcher"] == "Bash"
    assert "$CLAUDE_PROJECT_DIR" in entry["hooks"][0]["command"]
