"""The platform's settings (SPEC AC-138, ADR-0025). Nothing here deploys anything."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_machine_stops_when_idle_and_starts_on_a_request() -> None:
    fly = tomllib.loads((ROOT / "fly.toml").read_text())
    service = fly["http_service"]
    assert fly["primary_region"] == "sin"
    assert service["auto_stop_machines"] == "stop" and service["auto_start_machines"] is True
    assert service["min_machines_running"] == 0
    assert service["internal_port"] == 8080 and service["force_https"] is True
    assert [check["path"] for check in service["checks"]] == ["/healthz"]
    assert fly["vm"] == [{"size": "shared-cpu-1x", "memory": "1gb"}]


def test_requests_in_flight_have_a_hard_limit() -> None:
    service = tomllib.loads((ROOT / "fly.toml").read_text())["http_service"]
    assert service["concurrency"] == {"type": "requests", "soft_limit": 80, "hard_limit": 100}


def test_no_setting_or_secret_is_written_there() -> None:
    assert "env" not in tomllib.loads((ROOT / "fly.toml").read_text())
