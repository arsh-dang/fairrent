"""The deploy workflow (SPEC AC-140). It is read here, never run."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / ".github/workflows/deploy.yml").read_text()


def workflow() -> dict[Any, Any]:
    loaded: dict[Any, Any] = yaml.safe_load(TEXT)
    return loaded


def step(name: str) -> dict[str, Any]:
    found = [s for s in workflow()["jobs"]["deploy"]["steps"] if s.get("name") == name]
    assert len(found) == 1, name
    return dict(found[0])


def test_it_starts_only_by_hand() -> None:
    assert list(workflow()[True]) == ["workflow_dispatch"]  # YAML reads `on` as true


def test_it_waits_for_approval_and_only_that_job_sees_the_token() -> None:
    jobs = workflow()["jobs"]
    assert jobs["deploy"]["environment"] == "production"
    assert jobs["deploy"]["needs"] == "checks"
    assert jobs["checks"]["if"] == "github.ref == 'refs/heads/master'"
    assert "secrets." not in str(jobs["checks"])
    holders = [s for s in jobs["deploy"]["steps"] if "secrets.FLY_API_TOKEN" in str(s)]
    assert [s["name"] for s in holders] == ["Deploy", "Exactly one machine"]


def test_it_has_no_more_rights_than_it_needs() -> None:
    assert workflow()["permissions"] == {"contents": "read"}
    assert workflow()["jobs"]["checks"]["permissions"] == {"actions": "read"}
    assert "permissions" not in workflow()["jobs"]["deploy"]
    assert workflow()["concurrency"]["cancel-in-progress"] is False


def test_every_tool_is_pinned() -> None:
    used = re.findall(r"uses: (\S+)", TEXT)
    assert used and all(re.search(r"@[0-9a-f]{40}$", action) for action in used)
    setup = [s for s in workflow()["jobs"]["deploy"]["steps"] if "flyctl" in s.get("uses", "")]
    assert re.fullmatch(r"\d+\.\d+\.\d+", setup[0]["with"]["version"])


def test_it_needs_a_passing_ci_run_for_the_commit() -> None:
    run = str(workflow()["jobs"]["checks"]["steps"])
    for part in ("--workflow ci.yml", '--commit "$GITHUB_SHA"', "--event push", "--status success"):
        assert part in run


def test_it_keeps_to_one_machine() -> None:
    assert step("Deploy")["run"].count("--ha=false") == 2
    assert '= "1"' in step("Exactly one machine")["run"]


def test_no_input_is_pasted_into_a_script() -> None:
    for job in workflow()["jobs"].values():
        for each in job["steps"]:
            assert "${{" not in each.get("run", "")


@pytest.mark.parametrize(
    ("image", "accepted"),
    [
        ("", True),
        ("registry.fly.io/fairrent-x:deployment-01HXYZ", True),
        ("registry.fly.io/fairrent-x@sha256:" + "a" * 64, True),
        ("registry.fly.io/someone-else:deployment-01HXYZ", False),
        ("docker.io/library/alpine:latest", False),
        ("registry.fly.io/fairrent-x:tag --strategy immediate", False),
        ("registry.fly.io/fairrent-x:a\nb", False),
    ],
)
def test_a_rollback_takes_only_this_apps_own_images(image: str, accepted: bool) -> None:
    script = step("Check the inputs")["run"]
    done = subprocess.run(  # noqa: S603  the workflow's own check, on test values
        ["/bin/bash", "-eo", "pipefail", "-c", script],
        env={"APP": "fairrent-x", "IMAGE": image, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        check=False,
    )
    assert (done.returncode == 0) is accepted


def test_a_rollback_does_not_wait_for_masters_own_ci() -> None:
    # an earlier image already passed; a broken master must not block going back to it
    (check,) = workflow()["jobs"]["checks"]["steps"]
    assert check["if"] == "inputs.image == ''"


def test_it_checks_health_and_a_rollback_uses_the_named_image() -> None:
    assert '"https://$APP.fly.dev/healthz"' in step("Health")["run"]
    assert '--image "$IMAGE" --rollback' in step("Deploy")["run"]


DENIED = (
    "fly",
    "fly *",
    "flyctl",
    "flyctl *",
    "*/bin/fly *",
    "*/bin/flyctl *",
    "gh workflow run*",
    "gh secret*",
    "gh variable*",
    "gh api *environments*",
    "gh api *pending_deployments*",
    "gh api*",
    "gh run rerun*",
)


@pytest.mark.parametrize("command", DENIED)
def test_agents_in_this_project_are_denied_the_deploy_commands(command: str) -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    assert f"Bash({command})" in settings["permissions"]["deny"]
