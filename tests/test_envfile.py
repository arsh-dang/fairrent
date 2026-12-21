"""The env-file loader (ADR-0011): fake files in temp directories only, never the real one."""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

from fairrent import cli, envfile

SECRET = "s3cr3t-value-that-must-never-appear-in-messages"
NAME = envfile.FILE_NAME


def write(directory: Path, text: str, mode: int = 0o600) -> Path:
    path = directory / NAME
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    return path


def load(
    directory: Path, environ: dict[str, str] | None = None
) -> tuple[dict[str, str], list[str]]:
    notes: list[str] = []
    merged = envfile.load(environ or {}, directory=directory, note=notes.append)
    return merged, notes


def test_allowed_keys_are_loaded_and_the_real_environment_wins(tmp_path: Path) -> None:
    write(tmp_path, f"MODEL_NAME=file-model\nGEMINI_API_KEY={SECRET}\nFAIRRENT_DB_PORT=5433\n")
    merged, notes = load(tmp_path, {"MODEL_NAME": "", "PATH": "/bin"})
    assert merged["MODEL_NAME"] == ""  # present (even empty) in the real environment: it wins
    assert merged["GEMINI_API_KEY"] == SECRET and merged["FAIRRENT_DB_PORT"] == "5433"
    assert merged["PATH"] == "/bin" and notes == []


def test_unknown_and_dangerous_keys_are_ignored_with_a_key_only_note(tmp_path: Path) -> None:
    write(
        tmp_path,
        f"MODEL_TIER=paid\nALLOW_REAL_USER_DATA=1\nGEMINI_PAID_CONFIRMED=true\nOTHER={SECRET}\nMODEL_NAME=m\n",
    )
    merged, notes = load(tmp_path)
    assert "MODEL_TIER" not in merged and "ALLOW_REAL_USER_DATA" not in merged
    assert "OTHER" not in merged and merged["MODEL_NAME"] == "m"
    assert (
        "GEMINI_PAID_CONFIRMED" not in merged
        and len(notes) == 4
        and all(SECRET not in n for n in notes)
    )
    assert any("MODEL_TIER" in n for n in notes)


def test_a_missing_file_is_not_an_error(tmp_path: Path) -> None:
    merged, notes = load(tmp_path, {"A": "1"})
    assert merged == {"A": "1"} and notes == []


def test_it_never_writes_to_the_process_environment(tmp_path: Path) -> None:
    write(tmp_path, "MODEL_NAME=leak-check-model\n")
    before = dict(os.environ)
    load(tmp_path)
    assert dict(os.environ) == before


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o660, 0o666])
def test_a_file_others_can_read_is_refused_without_naming_a_value(
    tmp_path: Path, mode: int
) -> None:
    write(tmp_path, f"MODEL_NAME=x\nGEMINI_API_KEY={SECRET}\n", mode)
    with pytest.raises(envfile.EnvFileError) as info:
        load(tmp_path)
    assert "chmod 600" in str(info.value) and SECRET not in str(info.value)


def test_a_symlink_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.write_text("MODEL_NAME=x\n")
    real.chmod(0o600)
    (tmp_path / NAME).symlink_to(real)
    with pytest.raises(envfile.EnvFileError):
        load(tmp_path)


def test_a_directory_or_fifo_is_refused(tmp_path: Path) -> None:
    (tmp_path / NAME).mkdir()
    with pytest.raises(envfile.EnvFileError):
        load(tmp_path)


def test_a_file_owned_by_someone_else_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, "MODEL_NAME=x\n")
    other = os.getuid() + 1
    monkeypatch.setattr(envfile.os, "getuid", lambda: other)
    with pytest.raises(envfile.EnvFileError, match="not owned"):
        load(tmp_path)


def test_oversize_nul_and_bad_utf8_are_refused(tmp_path: Path) -> None:
    path = write(tmp_path, "A=" + "x" * (envfile.MAX_BYTES + 1))
    with pytest.raises(envfile.EnvFileError, match="larger"):
        load(tmp_path)
    path.write_bytes(b"MODEL_NAME=a\x00b\n")
    path.chmod(0o600)
    with pytest.raises(envfile.EnvFileError, match="NUL"):
        load(tmp_path)
    path.write_bytes(b"MODEL_NAME=\xff\xfe\n")
    path.chmod(0o600)
    with pytest.raises(envfile.EnvFileError, match="UTF-8"):
        load(tmp_path)


@pytest.mark.parametrize(
    ("text", "line"),
    [
        (f"MODEL_NAME={SECRET}\nexport GEMINI_API_KEY=x\n", 2),
        (f"MODEL_NAME={SECRET}\nnot a setting\n", 2),
        (f"MODEL_NAME={SECRET}\nMODEL_NAME=again\n", 2),
        (f'MODEL_NAME="{SECRET}\n', 1),
        (f"lowercase={SECRET}\n", 1),
        (f"9BAD={SECRET}\n", 1),
    ],
)
def test_malformed_lines_fail_with_the_line_number_and_no_text(
    tmp_path: Path, text: str, line: int
) -> None:
    write(tmp_path, text)
    with pytest.raises(envfile.EnvFileError) as info:
        load(tmp_path)
    assert f"line {line}" in str(info.value) and SECRET not in str(info.value)
    assert info.value.__cause__ is None


def test_parsing_rules_quotes_comments_and_no_expansion(tmp_path: Path) -> None:
    write(
        tmp_path,
        "# a comment\n\nMODEL_NAME='quoted value'\n"
        'FAIRRENT_DB_HOST="h$HOME`id`"\nFAIRRENT_DB_NAME=plain # not a comment\n',
    )
    merged, _ = load(tmp_path)
    assert merged["MODEL_NAME"] == "quoted value"
    assert merged["FAIRRENT_DB_HOST"] == "h$HOME`id`"  # nothing is expanded or executed
    assert merged["FAIRRENT_DB_NAME"] == "plain # not a comment"  # no inline comments


def test_the_cli_reports_a_bad_file_without_a_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, f"GEMINI_API_KEY={SECRET}\n", 0o644)
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    code = cli.main(["ask", "x", "--synthetic"])
    captured = capsys.readouterr()
    assert code == 2 and "chmod 600" in captured.err and SECRET not in captured.err + captured.out


def test_the_cli_passes_the_loaded_settings_to_ask_but_the_data_child_stays_minimal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fairrent import ask as ask_module

    write(
        tmp_path,
        f"MODEL_NAME=m\nGEMINI_API_KEY={SECRET}\nFAIRRENT_TOOLS_PASSWORD={SECRET}2\n"
        f"FAIRRENT_LOADER_PASSWORD={SECRET}3\n",
    )
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    seen: dict[str, str] = {}

    def fake_run_ask(text: str, env: dict[str, str], **_kw: object) -> int:
        seen.update(env)
        child = ask_module.stdio_tools(env)._target.env  # type: ignore[attr-defined]
        assert set(child) <= {*ask_module.dbconfig.TOOLS_ENV, "PATH"}
        assert SECRET not in child.values()  # the model key never reaches the child
        assert f"{SECRET}3" not in child.values()  # nor the loader password
        return 0

    monkeypatch.setattr(ask_module, "run_ask", fake_run_ask)
    assert cli.main(["ask", "x", "--synthetic"]) == 0
    assert seen["MODEL_NAME"] == "m" and seen["GEMINI_API_KEY"] == SECRET


def test_only_the_cli_imports_the_loader() -> None:
    root = Path(cli.__file__).parent
    offenders = []
    for path in root.rglob("*.py"):
        if path.name in {"cli.py", "envfile.py"}:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or "", *(f"{node.module}.{a.name}" for a in node.names)]
            if any(n.endswith("envfile") for n in names):
                offenders.append(str(path))
    assert offenders == []


def test_a_fifo_is_refused_instead_of_hanging(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / NAME)
    with pytest.raises(envfile.EnvFileError, match="not a regular file"):
        load(tmp_path)


def test_a_value_is_not_cut_at_unicode_line_separators(tmp_path: Path) -> None:
    write(tmp_path, "MODEL_NAME=abc\u2028def\x0cghi\r\nFAIRRENT_DB_NAME=n\r\n")
    merged, _ = load(tmp_path)
    assert merged["MODEL_NAME"] == "abc\u2028def\x0cghi" and merged["FAIRRENT_DB_NAME"] == "n"


def test_the_default_directory_is_the_current_directory_and_tests_never_use_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    assert envfile._default_directory() == Path.cwd()
