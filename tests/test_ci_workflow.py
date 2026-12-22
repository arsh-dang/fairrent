"""The CI workflow: every go-public check, pinned, read-only and without a secret."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
PATH = REPO / ".github" / "workflows" / "ci.yml"


def load() -> tuple[str, dict[Any, Any]]:
    text = PATH.read_text()
    return text, yaml.safe_load(text)


def steps() -> list[dict[str, Any]]:
    return [step for job in load()[1]["jobs"].values() for step in job["steps"]]


def test_it_can_only_read_and_holds_no_secret() -> None:
    text, workflow = load()
    assert workflow["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in workflow["jobs"].values())
    for word in ("secrets.", "pull_request_target", "_API_KEY", "--live", "--load"):
        assert word not in text


def test_every_action_and_image_is_pinned() -> None:
    used = [step["uses"] for step in steps() if "uses" in step]
    assert used
    for action in used:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", action), action
    for job in load()[1]["jobs"].values():
        for service in job.get("services", {}).values():
            assert re.search(r"@sha256:[0-9a-f]{64}$", service["image"])
    checkouts = [s for s in steps() if s.get("uses", "").startswith("actions/checkout@")]
    assert all(s["with"]["persist-credentials"] is False for s in checkouts)


def test_it_runs_every_check() -> None:
    run = "\n".join(step.get("run", "") for step in steps())
    for command in (
        "ruff format --check",
        "ruff check",
        "mypy src",
        "pytest -q",
        "tests/test_recordings_clean.py",
        "evals/run_evals.py",
        "pnpm --dir web check",
        "pnpm --dir web e2e",
        "pip-audit",
        "pnpm --dir web audit --audit-level high",
    ):
        assert command in run, command
    assert "REQUIRE_PG" in load()[0] and "REQUIRE_POSTGIS" in load()[0]


def test_the_readme_shows_the_badge() -> None:
    assert "actions/workflows/ci.yml/badge.svg" in (REPO / "README.md").read_text()
