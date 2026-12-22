"""`fairrent web`: the frontend is started on loopback holding the only token copy (AC-96)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from fairrent import web

TOKEN = "t0ken-" + "abcdefgh" * 4


class Ran:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, str], Path]] = []

    def __call__(self, argv: list[str], env: dict[str, str], folder: Path) -> int:
        self.calls.append((argv, env, folder))
        return 0


def installed(root: Path, script: str = "#!/bin/sh\n") -> Path:
    binary = root / "web" / "node_modules" / ".bin" / "next"
    binary.parent.mkdir(parents=True)
    binary.write_text(script)
    binary.chmod(0o755)
    return binary.resolve()


def start(root: Path, env: dict[str, str], **kw: Any) -> tuple[int, Ran, list[str]]:
    ran, said = Ran(), []
    code = web.run_web(env, root=root, execute=ran, say=said.append, **kw)
    return code, ran, said


ENV = {
    "FAIRRENT_API_TOKEN": TOKEN,
    "PATH": "/usr/bin",
    "HOME": "/home/x",
    "GEMINI_API_KEY": "AIza" + "x" * 35,
    "FAIRRENT_API_PASSWORD": "a-database-password",
    "NODE_OPTIONS": "--require /tmp/evil.js",
}


def test_the_child_gets_only_what_it_needs_and_binds_loopback(tmp_path: Path) -> None:
    binary = installed(tmp_path)
    code, ran, said = start(tmp_path, ENV, port=3000, api_port=8000)
    assert code == 0
    argv, env, folder = ran.calls[0]
    assert argv == [str(binary), "start", "-H", "127.0.0.1", "-p", "3000"]
    assert folder == tmp_path / "web"
    assert env == {
        "PATH": "/usr/bin",
        "HOME": "/home/x",
        "FAIRRENT_API_TOKEN": TOKEN,
        "FAIRRENT_API_PORT": "8000",
        "FAIRRENT_WEB_PORT": "3000",
        "NEXT_TELEMETRY_DISABLED": "1",
    }
    assert TOKEN not in " ".join(argv) + " ".join(said)


def test_the_token_holder_can_never_start_the_development_server(tmp_path: Path) -> None:
    """Next's dev server answers some paths before our Host check (ADR-0019, K36)."""
    import inspect

    from fairrent import cli

    installed(tmp_path)
    _, ran, _ = start(tmp_path, ENV, port=4000, api_port=8000)
    assert ran.calls[0][0][1] == "start"
    assert "dev" not in inspect.signature(web.run_web).parameters
    with pytest.raises(SystemExit):
        cli.main(["web", "--dev"])


def test_the_process_is_replaced_so_stopping_it_stops_the_server(tmp_path: Path) -> None:
    installed(tmp_path, '#!/bin/sh\necho "pid=$$ cwd=$(pwd -P)"\n')
    program = (
        "import os,sys; from pathlib import Path; from fairrent import web; "
        "print(os.getpid(), flush=True); "
        "web.run_web(dict(os.environ), root=Path(sys.argv[1]), port=1, api_port=2, "
        "say=lambda s: None)"
    )
    ran = subprocess.run(  # noqa: S603
        [sys.executable, "-c", program, str(tmp_path)],
        env={"FAIRRENT_API_TOKEN": TOKEN, "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    parent, child = ran.stdout.split("\n")[:2]
    assert child == f"pid={parent} cwd={(tmp_path / 'web').resolve()}"


@pytest.mark.parametrize("token", ["", "short"])
def test_a_missing_or_short_token_starts_nothing(tmp_path: Path, token: str) -> None:
    installed(tmp_path)
    code, ran, said = start(tmp_path, {**ENV, "FAIRRENT_API_TOKEN": token}, port=1, api_port=2)
    assert code == 2 and ran.calls == [] and "FAIRRENT_API_TOKEN" in said[0]


@pytest.mark.parametrize("folder", [False, True])
def test_without_an_installed_frontend_it_says_so(tmp_path: Path, folder: bool) -> None:
    if folder:
        (tmp_path / "web").mkdir()
    code, ran, said = start(tmp_path, ENV, port=3000, api_port=8000)
    assert code == 2 and ran.calls == [] and "pnpm install" in said[0]


def test_the_launcher_does_not_load_the_api_server() -> None:
    program = (
        "import sys; from fairrent import web; "
        "web.run_web({'FAIRRENT_API_TOKEN': 'x'*40}, port=1, api_port=2, say=lambda s: None); "
        "sys.exit('fastapi' in sys.modules or 'fairrent.api' in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", program], check=True, cwd="/")  # noqa: S603


def test_the_command_line_flags_reach_the_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    from fairrent import cli

    seen: dict[str, Any] = {}
    monkeypatch.setattr(web, "run_web", lambda env, **kw: seen.update(kw) or 0)
    assert cli.main(["web", "--port", "3111", "--api-port", "8111"]) == 0
    assert seen == {"port": 3111, "api_port": 8111}


def test_there_is_no_host_option() -> None:
    from fairrent import cli

    with pytest.raises(SystemExit):
        cli.main(["web", "--host", "0.0.0.0"])  # noqa: S104
