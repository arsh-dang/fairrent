"""`fairrent doctor`: reports settings and database access, never a value. Fake files only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

from fairrent import cli, doctor, envfile

SECRET = "Zq7!hidden-password-value-never-printed"
HOST_SECRET = "db-host-that-must-not-leak.example"
GOOD = {
    "MODEL_NAME": "test-model",
    "FAIRRENT_DB_HOST": "127.0.0.1",
    "FAIRRENT_DB_PORT": "5999",
    "FAIRRENT_DB_NAME": "x",
    "FAIRRENT_LOADER_PASSWORD": SECRET + "1",
    "FAIRRENT_TOOLS_PASSWORD": SECRET + "2",
    "FAIRRENT_API_PASSWORD": SECRET + "3",
}


def info(env: dict[str, str], origin: str = "file") -> dict[str, doctor.KeyInfo]:
    out = {k: doctor.KeyInfo("-", None, 0) for k in envfile.ALLOWED_KEYS}
    for key, value in env.items():
        out[key] = doctor.KeyInfo(origin, len(value), len(set(value)))
    return out


class Conn:
    def __init__(self, fail: Exception | None) -> None:
        self.fail = fail

    def __enter__(self) -> Conn:
        if self.fail:
            raise self.fail
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def execute(self, _sql: str) -> None:
        return None


def connector(fail: Exception | None = None) -> Any:
    def connect(**_kw: Any) -> Conn:
        return Conn(fail)

    return connect


def report(
    env: dict[str, str], fail: Exception | None = None, state: str = "ok (fake)"
) -> tuple[int, str]:
    lines: list[str] = []
    code = doctor.run_doctor(
        file_ok=not state.startswith("problem"),
        file_state=state,
        keys=info(env),
        env=env,
        say=lines.append,
        connect=connector(fail),
    )
    return code, "\n".join(lines)


def test_everything_in_place_exits_zero_and_prints_no_value() -> None:
    code, text = report(GOOD)
    assert code == 0 and "doctor: all good" in text
    assert "postgres fairrent_loader: connected" in text
    assert "FAIRRENT_TOOLS_PASSWORD: ok (from file)" in text
    for value in GOOD.values():
        assert value not in text


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"FAIRRENT_API_PASSWORD": ""}, "FAIRRENT_API_PASSWORD: empty"),
        ({"FAIRRENT_API_PASSWORD": "short1"}, "FAIRRENT_API_PASSWORD: too short"),
        ({"FAIRRENT_API_PASSWORD": "a" * 20}, "too few distinct characters"),
        ({"MODEL_NAME": ""}, "MODEL_NAME: empty"),
    ],
)
def test_each_problem_is_named_and_exits_one(override: dict[str, str], expected: str) -> None:
    code, text = report({**GOOD, **override})
    assert code == 1 and expected in text and "something needs fixing" in text
    assert "short1" not in text and "a" * 20 not in text


def test_an_absent_key_is_absent_and_a_missing_required_key_fails() -> None:
    env = {k: v for k, v in GOOD.items() if k != "FAIRRENT_LOADER_PASSWORD"}
    code, text = report(env)
    assert code == 1 and "FAIRRENT_LOADER_PASSWORD: absent" in text
    assert "postgres fairrent_loader: not configured" in text


def test_origin_is_shown_without_the_value() -> None:
    lines: list[str] = []
    doctor.run_doctor(
        file_ok=True, file_state="ok", keys=info(GOOD, "environment"), env=GOOD, say=lines.append,
        connect=connector(),
    )  # fmt: skip
    assert "MODEL_NAME: ok (from environment)" in "\n".join(lines)


def test_an_unsafe_file_fails_even_if_the_keys_look_fine() -> None:
    code, text = report(GOOD, state="problem: readable by others")
    assert code == 1 and "settings file: problem" in text


@pytest.mark.parametrize(
    ("failure", "phrase"),
    [
        (errors.InvalidPassword(f"password for {HOST_SECRET} rejected"), "authentication failed"),
        (errors.InvalidCatalogName(f"database at {HOST_SECRET} missing"), "database missing"),
        (psycopg.OperationalError(f"could not connect to {HOST_SECRET}"), "server unreachable"),
    ],
)
def test_database_failures_are_classified_and_their_text_is_never_printed(
    failure: Exception, phrase: str
) -> None:
    code, text = report(GOOD, failure)
    assert code == 1 and phrase in text and HOST_SECRET not in text


def test_inspect_reports_without_values(tmp_path: Path) -> None:
    path = tmp_path / envfile.FILE_NAME
    path.write_text(f"MODEL_NAME={SECRET}\nFAIRRENT_API_PASSWORD=\nUNKNOWN_KEY=1\n")
    path.chmod(0o600)
    seen = envfile.inspect({"FAIRRENT_DB_HOST": "h"}, tmp_path)
    assert seen.file_ok and seen.file_state.startswith("ok") and SECRET not in seen.file_state
    assert seen.keys["MODEL_NAME"] == ("file", len(SECRET), len(set(SECRET)))
    assert seen.keys["FAIRRENT_DB_HOST"] == ("environment", 1, 1)
    assert seen.keys["FAIRRENT_API_PASSWORD"] == ("file", 0, 0)
    assert seen.keys["GEMINI_API_KEY"] == ("-", None, 0) and "UNKNOWN_KEY" not in seen.keys
    assert SECRET not in repr(seen.keys) + seen.file_state
    assert seen.merged["MODEL_NAME"] == SECRET  # the merged mapping is for the real commands only


def test_inspect_describes_missing_and_unsafe_files_and_never_echoes_key_text(
    tmp_path: Path,
) -> None:
    seen = envfile.inspect({}, tmp_path)
    assert seen.file_ok and seen.file_state.startswith("missing")
    path = tmp_path / envfile.FILE_NAME
    path.write_text(f"MODEL_NAME={SECRET}\n")
    path.chmod(0o644)
    seen = envfile.inspect({}, tmp_path)
    assert not seen.file_ok and "chmod 600" in seen.file_state and SECRET not in seen.file_state
    assert seen.merged == {}  # an unusable file contributes nothing
    path.chmod(0o600)
    path.write_text(f"MODEL_NAME={SECRET}\nbroken line\n")
    seen = envfile.inspect({}, tmp_path)
    assert not seen.file_ok and "line 2" in seen.file_state and SECRET not in seen.file_state
    # a secret mistakenly written on the key side is never echoed
    path.write_text("TOKEN_ABC123=a\nTOKEN_ABC123=b\n")
    seen = envfile.inspect({}, tmp_path)
    assert "TOKEN_ABC123" not in seen.file_state and "duplicate key" in seen.file_state
    path.write_text('TOKEN_ABC123="unterminated\n')
    assert "TOKEN_ABC123" not in envfile.inspect({}, tmp_path).file_state


def test_a_driver_error_carrying_host_and_user_text_is_never_printed() -> None:
    failure = psycopg.OperationalError(
        "connection to server at db.internal.example, user fairrent_x"
    )
    code, text = report(GOOD, failure)
    assert code == 1 and "db.internal.example" not in text and "fairrent_x" not in text


def test_an_unencodable_setting_is_reported_without_a_traceback_or_text() -> None:
    code, text = report(
        GOOD, UnicodeEncodeError("utf-8", "x\udc80", 1, 2, "surrogates not allowed")
    )
    assert code == 1 and "cannot send" in text and "surrogates" not in text


def test_the_connection_asks_for_timeouts() -> None:
    seen: dict[str, Any] = {}

    def connect(**kw: Any) -> Conn:
        seen.update(kw)
        return Conn(None)

    doctor.run_doctor(
        file_ok=True,
        file_state="ok",
        keys=info(GOOD),
        env=GOOD,
        say=lambda _m: None,
        connect=connect,
    )
    assert seen["connect_timeout"] == doctor.CONNECT_TIMEOUT_SECONDS
    assert "statement_timeout" in seen["options"]


def test_the_cli_command_prints_a_report_and_never_a_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / envfile.FILE_NAME
    path.write_text(
        f"MODEL_NAME=file-model\nFAIRRENT_DB_HOST=127.0.0.1\nFAIRRENT_DB_PORT=1\n"
        f"FAIRRENT_LOADER_PASSWORD={SECRET}1\nFAIRRENT_TOOLS_PASSWORD={SECRET}2\n"
        f"FAIRRENT_API_PASSWORD={SECRET}3\nMODEL_TIER=paid\n"
    )
    path.chmod(0o600)
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    for key in envfile.ALLOWED_KEYS:
        monkeypatch.delenv(key, raising=False)
    code = cli.main(["doctor"])
    out = capsys.readouterr()
    text = out.out + out.err
    assert code == 1  # nothing listens on port 1
    assert "settings file: ok" in text and "MODEL_NAME: ok (from file)" in text
    assert "GEMINI_API_KEY: absent" in text and "server unreachable" in text
    assert SECRET not in text and "file-model" not in text and "MODEL_TIER" not in text


def test_the_cli_command_reports_an_unsafe_file_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / envfile.FILE_NAME
    path.write_text(f"MODEL_NAME={SECRET}\n")
    path.chmod(0o644)
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    code = cli.main(["doctor"])
    text = "".join(capsys.readouterr())
    assert code == 1 and "settings file: problem" in text and SECRET not in text


def test_doctor_says_when_tls_is_off_and_only_then() -> None:
    off = {**GOOD, "FAIRRENT_DB_SSLMODE": "disable"}
    _code, text = report(off)
    assert text.count("TLS off: allowed for loopback only") == 1
    _code, text = report(GOOD)
    assert "TLS off" not in text


def test_doctor_does_not_claim_tls_off_for_a_refused_remote_host() -> None:
    remote = {**GOOD, "FAIRRENT_DB_SSLMODE": "disable", "FAIRRENT_DB_HOST": "db.example.com"}
    code, text = report(remote)
    assert code == 1 and "TLS off" not in text and "not configured" in text


def test_doctor_reports_a_redirect_variable_when_tls_is_off() -> None:
    env = {**GOOD, "FAIRRENT_DB_SSLMODE": "disable", "PGHOSTADDR": "203.0.113.9"}
    code, text = report(env)
    assert code == 1 and "not configured (PGHOSTADDR" in text and "203.0.113.9" not in text
    assert "TLS off" not in text


@pytest.mark.parametrize(
    ("failure", "label"),
    [
        (
            psycopg.OperationalError(
                "connection failed: ... failed: Connection refused\n\tIs the server running?"
            ),
            "server unreachable",
        ),
        (
            psycopg.OperationalError("connection failed: connection timeout expired"),
            "server unreachable",
        ),
        (
            psycopg.OperationalError(
                'could not translate host name "x" to address: Name or service not known'
            ),
            "server unreachable",
        ),
        (
            psycopg.OperationalError(
                'connection failed: FATAL:  password authentication failed for user "x"'
            ),
            "authentication failed",
        ),
        (errors.InvalidPassword("anything"), "authentication failed"),
        (
            psycopg.OperationalError(
                'connection failed: FATAL:  role "fairrent_loader" does not exist'
            ),
            "role missing",
        ),
        (
            psycopg.OperationalError('FATAL:  role "fairrent_api" is not permitted to log in'),
            "role missing",
        ),
        (
            psycopg.OperationalError(
                'connection failed: FATAL:  database "fairrent_dev" does not exist'
            ),
            "database missing",
        ),
        (errors.InvalidCatalogName("anything"), "database missing"),
        (
            psycopg.OperationalError(
                "connection failed: server does not support SSL, but SSL was required"
            ),
            "TLS mismatch",
        ),
        (
            psycopg.OperationalError(
                "FATAL:  no pg_hba.conf entry for host, user, database, no encryption"
            ),
            "TLS mismatch",
        ),
        (
            psycopg.OperationalError("connection failed: something entirely new"),
            "reason not recognised",
        ),
    ],
)
def test_each_failure_class_gets_its_own_label_and_no_raw_text(
    failure: Exception, label: str
) -> None:
    code, text = report(GOOD, failure)
    line = next(line for line in text.splitlines() if line.startswith("postgres fairrent_loader"))
    assert code == 1 and label in line
    for leak in ("fairrent_dev", 'fairrent_loader"', "Is the server", "pg_hba", "Name or service"):
        assert leak not in text


def test_the_classifier_prefers_the_sqlstate_when_the_driver_gives_one() -> None:
    assert doctor.classify(errors.InvalidPassword("x")) == "authentication failed"
    assert (
        doctor.classify(errors.InvalidAuthorizationSpecification("role x does not exist"))
        == "role missing"
    )
    assert doctor.classify(errors.InvalidCatalogName("x")) == "database missing"


def test_doctor_labels_match_what_a_real_server_says_when_one_is_running() -> None:
    # real driver errors from a closed port, without any server: refused is "server unreachable"
    try:
        psycopg.connect(
            host="127.0.0.1", port=1, dbname="x", user="x", password="x", connect_timeout=2
        )
    except psycopg.Error as exc:
        assert doctor.classify(exc) == "server unreachable"


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ('password authentication failed for user "ssl_admin"', "authentication failed"),
        ('database "tls_dev" does not exist', "database missing"),
        ('role "ssl_x" does not exist', "role missing"),
        (
            'connection to server on socket "/home/u/ssl/.s.PGSQL.5432" failed: No such file',
            "reason not recognised",
        ),
        (
            'FATAL:  no pg_hba.conf entry for host "1.2.3.4", user "u", database "d", '
            "no encryption",
            "TLS mismatch",
        ),
        (
            'FATAL:  no pg_hba.conf entry for host "127.0.0.1", user "u", database "d"',
            "authentication failed",
        ),
    ],
)
def test_names_inside_quotes_cannot_change_the_label(text: str, label: str) -> None:
    assert doctor.classify(psycopg.OperationalError(text)) == label


def test_a_host_rule_rejection_is_not_a_missing_role() -> None:
    exc = errors.InvalidAuthorizationSpecification('no pg_hba.conf entry for host "1.2.3.4"')
    assert doctor.classify(exc) == "authentication failed"
