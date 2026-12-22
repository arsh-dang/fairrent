"""`fairrent web`: start the frontend as a loopback proxy that holds the API token (ADR-0019).

The browser never sees the token: the Next server adds it to the requests it forwards. Anyone who
can reach that server can therefore approve a report, so it listens on 127.0.0.1 only and there is
no host option. The child gets a short allowlist of variables, never the database or model keys.
This process is replaced by the server, so stopping it stops the holder of the token. The binary
installed in web/ is run directly, so no package manager or global `next` ever sees the token.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from fairrent.apitoken import ApiConfigError, check_token

HOST = "127.0.0.1"
EXIT_CONFIG = 2
PASSED_THROUGH = ("PATH", "HOME")


def _replace_process(argv: list[str], env: dict[str, str], folder: Path) -> int:
    os.chdir(folder)
    os.execve(argv[0], argv, env)  # noqa: S606


def run_web(
    env: Mapping[str, str],
    *,
    port: int,
    api_port: int,
    root: Path = Path(),
    execute: Callable[[list[str], dict[str, str], Path], int] = _replace_process,
    say: Callable[[str], None] = print,
) -> int:
    try:
        token = check_token(env)
    except ApiConfigError as exc:
        say(f"config error: {exc}")
        return EXIT_CONFIG
    folder = root / "web"
    binary = folder / "node_modules" / ".bin" / "next"
    if not binary.is_file():
        say("config error: the frontend is not installed; run: pnpm install --dir web")
        return EXIT_CONFIG
    child = {name: env[name] for name in PASSED_THROUGH if name in env}
    child |= {
        "FAIRRENT_API_TOKEN": token,
        "FAIRRENT_API_PORT": str(api_port),
        "FAIRRENT_WEB_PORT": str(port),
        "NEXT_TELEMETRY_DISABLED": "1",
    }
    # never "dev": that server answers some paths before the frontend's Host check (ADR-0019)
    argv = [str(binary.resolve()), "start", "-H", HOST, "-p", str(port)]
    say(f"starting the frontend on http://{HOST}:{port} (the API must be on port {api_port})")
    try:
        return execute(argv, child, folder)
    except OSError as exc:
        say(f"config error: the frontend could not be started ({type(exc).__name__})")
        return EXIT_CONFIG
