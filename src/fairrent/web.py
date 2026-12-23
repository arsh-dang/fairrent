"""`fairrent web`: start the frontend as a loopback proxy that holds the API token (ADR-0019).

The browser never sees the token: the Next server adds it to the requests it forwards. Anyone who
can reach that server can therefore approve a report, so it listens on 127.0.0.1 only and there is
no host option. The child gets a short allowlist of variables, never the database or model keys.
Public mode (SPEC 15) is the exception: the platform's proxy must reach the server, so it listens on
all interfaces, and the frontend answers one configured host name only.
This process is replaced by the server, so stopping it stops the holder of the token. The binary
installed in web/ is run directly, so no package manager or global `next` ever sees the token.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path

from fairrent import public
from fairrent.apitoken import ApiConfigError, check_token
from fairrent.config import ConfigError

HOST = "127.0.0.1"
EXIT_CONFIG = 2
PASSED_THROUGH = ("PATH", "HOME")
PUBLIC_HOST_VAR = "FAIRRENT_PUBLIC_HOST"
ALL_INTERFACES = "0.0.0.0"  # noqa: S104  public mode only, behind the platform's proxy
# one exact host name, optionally with a port: no scheme, path or wildcard
_HOST_NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?(?::[0-9]{1,5})?")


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
    from_file: Mapping[str, str] | None = None,
) -> int:
    try:
        in_public = public.mode(env) == "public"
        token = check_token(env)
    except (ApiConfigError, ConfigError) as exc:
        say(f"config error: {exc}")
        return EXIT_CONFIG
    public_env: dict[str, str] = {}
    host = HOST
    if in_public:
        if refused := public.refused_names(env, from_file or {}):
            say(f"config error: {', '.join(refused)} set; public mode refuses it")
            return EXIT_CONFIG
        name = env.get(PUBLIC_HOST_VAR, "")
        if not _HOST_NAME.fullmatch(name):
            say(f"config error: {PUBLIC_HOST_VAR} must be the one host name visitors use")
            return EXIT_CONFIG
        public_env = {public.MODE_VAR: "public", PUBLIC_HOST_VAR: name}
        host = ALL_INTERFACES
    folder = root / "web"
    binary = folder / "node_modules" / ".bin" / "next"
    if not binary.is_file():
        say("config error: the frontend is not installed; run: pnpm install --dir web")
        return EXIT_CONFIG
    child = {name: env[name] for name in PASSED_THROUGH if name in env}
    child |= public_env | {
        "FAIRRENT_API_TOKEN": token,
        "FAIRRENT_API_PORT": str(api_port),
        "FAIRRENT_WEB_PORT": str(port),
        "NEXT_TELEMETRY_DISABLED": "1",
    }
    # never "dev": that server answers some paths before the frontend's Host check (ADR-0019)
    argv = [str(binary.resolve()), "start", "-H", host, "-p", str(port)]
    say(f"starting the frontend on http://{host}:{port} (the API must be on port {api_port})")
    try:
        return execute(argv, child, folder)
    except OSError as exc:
        say(f"config error: the frontend could not be started ({type(exc).__name__})")
        return EXIT_CONFIG
