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


# ---- public mode (SPEC 15, AC-133) -------------------------------------------------------------

PUBLIC = {
    "FAIRRENT_MODE": "public",
    "FAIRRENT_API_TOKEN": TOKEN,
    "FAIRRENT_PUBLIC_HOST": "fairrent.example.dev",
    "FAIRRENT_API_PASSWORD": "a-database-password",
    "FAIRRENT_ADDRESS_SECRET": "s" * 40,
    "PATH": "/usr/bin",
    "NODE_OPTIONS": "--require /tmp/evil.js",
}


def test_the_public_frontend_listens_for_the_platform_and_gets_no_secret(tmp_path: Path) -> None:
    binary = installed(tmp_path)
    code, ran, said = start(tmp_path, PUBLIC, port=8080, api_port=8000)
    assert code == 0, said
    argv, env, _ = ran.calls[0]
    assert argv == [str(binary), "start", "-H", "0.0.0.0", "-p", "8080"]  # noqa: S104
    assert env == {
        "PATH": "/usr/bin",
        "FAIRRENT_MODE": "public",
        "FAIRRENT_PUBLIC_HOST": "fairrent.example.dev",
        "FAIRRENT_API_TOKEN": TOKEN,
        "FAIRRENT_API_PORT": "8000",
        "FAIRRENT_WEB_PORT": "8080",
        "NEXT_TELEMETRY_DISABLED": "1",
    }


@pytest.mark.parametrize(
    "host", ["", "https://fairrent.example.dev", "a.dev/path", "a.dev b.dev", "*.dev", "-a.dev"]
)
def test_the_public_frontend_needs_one_exact_host(tmp_path: Path, host: str) -> None:
    installed(tmp_path)
    code, ran, said = start(
        tmp_path, {**PUBLIC, "FAIRRENT_PUBLIC_HOST": host}, port=8080, api_port=8000
    )
    assert code == 2 and ran.calls == [] and "FAIRRENT_PUBLIC_HOST" in said[0]


@pytest.mark.parametrize("name", ["GEMINI_API_KEY", "LANGSMITH_TRACING", "PGPASSWORD"])
def test_the_public_frontend_refuses_what_public_mode_refuses(tmp_path: Path, name: str) -> None:
    installed(tmp_path)
    code, ran, said = start(tmp_path, {**PUBLIC, name: "1"}, port=8080, api_port=8000)
    assert code == 2 and ran.calls == [] and name in said[0]


def test_the_public_frontend_looks_in_the_settings_file_too(tmp_path: Path) -> None:
    installed(tmp_path)
    code, ran, said = start(
        tmp_path, PUBLIC, port=8080, api_port=8000, from_file={"MODEL_NAME": "x"}
    )
    assert code == 2 and ran.calls == [] and "MODEL_NAME" in said[0]


def test_the_command_line_hands_the_settings_file_over_to_be_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from fairrent import cli, envfile

    installed(tmp_path)
    monkeypatch.chdir(tmp_path)
    # the real launcher replaces this process: it must never get that far here
    monkeypatch.setattr(os, "execve", lambda *_a: pytest.fail("a server would have started"))
    path = tmp_path / envfile.FILE_NAME
    path.write_text("MODEL_NAME=x\n")
    path.chmod(0o600)
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    for name, value in PUBLIC.items():
        if name not in ("PATH", "NODE_OPTIONS"):
            monkeypatch.setenv(name, value)
    assert cli.main(["web"]) == 2
    assert "MODEL_NAME" in "".join(capsys.readouterr())
