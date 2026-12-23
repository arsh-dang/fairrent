"""The container's entry point (ADR-0025): the API and the web server, kept together.

Neither is restarted on its own. If one ends, the other is stopped and this process fails, so the
platform restarts the machine into a known state.
"""

from __future__ import annotations

import signal
import subprocess
import sys
import time
from types import FrameType

from fairrent import hardening

API_PORT, WEB_PORT = 8000, 8080
GRACE_S = 10.0


def servers() -> list[list[str]]:
    fairrent = [sys.executable, "-m", "fairrent.cli"]
    return [
        [*fairrent, "serve", "--port", str(API_PORT)],
        [*fairrent, "web", "--port", str(WEB_PORT), "--api-port", str(API_PORT)],
    ]


def run(commands: list[list[str]], grace: float = GRACE_S) -> int:
    """0 when told to stop; 1 when a server ended by itself."""
    asked: list[int] = []

    def stop(number: int, _frame: FrameType | None) -> None:
        asked.append(number)

    before = {n: signal.signal(n, stop) for n in (signal.SIGTERM, signal.SIGINT)}
    running: list[subprocess.Popen[bytes]] = []
    try:
        for command in commands:
            running.append(subprocess.Popen(command))  # noqa: S603  fixed commands
        while not asked and all(program.poll() is None for program in running):
            time.sleep(0.2)
        return 0 if asked else 1
    finally:
        for program in running:
            program.terminate()
        end = time.monotonic() + grace
        for program in running:
            try:
                program.wait(timeout=max(end - time.monotonic(), 0))
            except subprocess.TimeoutExpired:
                program.kill()
                program.wait()
        for number, handler in before.items():
            signal.signal(number, handler)


if __name__ == "__main__":
    hardening.make_undumpable()
    raise SystemExit(run(servers()))
