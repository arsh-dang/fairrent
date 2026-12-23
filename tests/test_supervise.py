"""The container's two servers, kept together (ADR-0025): if one ends, the machine restarts both."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from fairrent import supervise


def program(code: str) -> list[str]:
    return [sys.executable, "-c", code]


SLEEP = "import time; time.sleep(60)"


def test_when_one_server_ends_the_other_is_stopped_and_it_reports_failure(tmp_path: Path) -> None:
    marker = tmp_path / "stopped"
    other = (
        "import signal,sys,time\n"
        f"signal.signal(signal.SIGTERM, lambda *a: (open({str(marker)!r},'w'), sys.exit(0)))\n"
        "time.sleep(60)"
    )
    ends = "import time; time.sleep(1)"  # a clean exit is still a server gone
    started = time.monotonic()
    assert supervise.run([program(other), program(ends)]) == 1
    assert marker.exists() and time.monotonic() - started < 15


def test_one_that_will_not_stop_is_killed() -> None:
    stubborn = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    started = time.monotonic()
    assert supervise.run([program(stubborn), program("import time; time.sleep(1)")], grace=1) == 1
    assert time.monotonic() - started < 15


def test_a_stop_signal_stops_both_and_is_not_a_failure(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    child = f"import os,time; open({str(pids)!r},'a').write(f'{{os.getpid()}} '); time.sleep(60)"
    parent = (
        "import sys; from fairrent import supervise; "
        f"c=[sys.executable,'-c',{child!r}]; sys.exit(supervise.run([c, c]))"
    )
    running = subprocess.Popen([sys.executable, "-c", parent])  # noqa: S603
    try:
        end = time.monotonic() + 20
        while time.monotonic() < end and len(pids.read_text().split() if pids.exists() else []) < 2:
            time.sleep(0.05)
        running.send_signal(signal.SIGTERM)
        assert running.wait(timeout=20) == 0
    finally:
        running.kill()
    for pid in pids.read_text().split():
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"child {pid} is still running")


def test_the_container_runs_the_api_on_loopback_and_the_web_server() -> None:
    api, web = supervise.servers()
    assert api[1:] == ["-m", "fairrent.cli", "serve", "--port", "8000"]
    assert web[1:] == ["-m", "fairrent.cli", "web", "--port", "8080", "--api-port", "8000"]
