"""`fairrent migrate` (DECISION K10, ADR-0013, SPEC AC-67): admin connection and what it refuses."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

from fairrent import cli, dbconfig
from fairrent.migrate import LOCK_KEY, MIGRATIONS_DIR, run_migrate
from pgsupport import ENV, ROLES, connect

TYPED = "typed-admin-secret-0123456789"


def settings(socket_dir: Path, dbname: str, **extra: str) -> dict[str, str]:
    return {**ENV, "FAIRRENT_DB_HOST": str(socket_dir), "FAIRRENT_DB_NAME": dbname, **extra}


def never_connect(**_: Any) -> Any:
    raise AssertionError("must be refused before connecting")


def migrate(env: dict[str, str], **kw: Any) -> tuple[int, str]:
    lines: list[str] = []
    code = run_migrate(env, admin_user=kw.pop("admin_user", "admin"), say=lines.append, **kw)
    return code, "\n".join(lines)


@pytest.fixture
def fresh(socket_dir: Path) -> Any:
    name = f"fresh_{len(list(socket_dir.glob('*'))) % 1000}_{id(object()) % 100000}"
    with connect(socket_dir, "admin", dbname="postgres") as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    yield socket_dir, name
    with connect(socket_dir, "admin", dbname="postgres") as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_first_run_applies_everything_and_a_second_run_says_so(fresh: Any) -> None:
    socket_dir, name = fresh
    code, text = migrate(settings(socket_dir, name))
    assert code == 0
    versions = sorted(p.stem for p in MIGRATIONS_DIR.glob("*.sql"))
    assert "applied: " + ", ".join(versions) in text
    assert "passwords set: " + ", ".join(ROLES) in text
    code, text = migrate(settings(socket_dir, name))
    assert code == 0 and "already up to date" in text and "applied:" not in text
    assert "passwords set: " + ", ".join(ROLES) in text


def test_output_never_carries_a_password_or_a_verifier(fresh: Any) -> None:
    socket_dir, name = fresh
    _code, text = migrate(settings(socket_dir, name))
    for secret in ENV.values():
        assert secret not in text
    assert "SCRAM" not in text
    with connect(socket_dir, "admin", dbname=name) as admin:
        rows = admin.execute(
            "SELECT rolname, rolpassword, rolcanlogin FROM pg_authid WHERE rolname = ANY(%s)",
            (list(ROLES),),
        ).fetchall()
    assert len(rows) == 3 and all(r[1].startswith("SCRAM-SHA-256$") and r[2] for r in rows)


@pytest.mark.parametrize(
    "bad",
    [
        {"FAIRRENT_LOADER_PASSWORD": ""},
        {"FAIRRENT_TOOLS_PASSWORD": "short"},
        {"FAIRRENT_API_PASSWORD": "a" * 20},
        {"FAIRRENT_API_PASSWORD": ENV["FAIRRENT_LOADER_PASSWORD"]},
    ],
)
def test_weak_missing_or_equal_passwords_are_refused_before_connecting(
    bad: dict[str, str], tmp_path: Path
) -> None:
    code, text = migrate(settings(tmp_path, "x", **bad), connect=never_connect)
    assert code == 2 and ("FAIRRENT_" in text or "differ" in text) and "a" * 20 not in text


@pytest.mark.parametrize(
    "host", ["db.example.com", "10.0.0.5", "localtest.me", "LOCALHOST", "127.0.0.2", "[::1]"]
)
def test_a_remote_or_odd_host_is_refused_outright(host: str) -> None:
    for mode in ("", "disable", "verify-full", "require"):
        env = {**ENV, "FAIRRENT_DB_HOST": host, "FAIRRENT_DB_SSLMODE": mode}
        code, text = migrate(env, connect=never_connect)
        assert code == 2 and "loopback" in text and host not in text


@pytest.mark.parametrize("variable", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"])
@pytest.mark.parametrize("mode", ["", "disable", "require"])
def test_each_redirect_variable_is_refused_in_every_tls_mode(variable: str, mode: str) -> None:
    env = {**ENV, "FAIRRENT_DB_HOST": "127.0.0.1", variable: "203.0.113.9"}
    if mode:
        env["FAIRRENT_DB_SSLMODE"] = mode
    code, text = migrate(env, connect=never_connect)
    assert code == 2 and variable in text and "203.0.113.9" not in text


@pytest.mark.parametrize("user", ["", "   ", "x" * 70])
def test_the_admin_user_must_be_named(user: str) -> None:
    code, text = migrate(
        {**ENV, "FAIRRENT_DB_HOST": "127.0.0.1"}, admin_user=user, connect=never_connect
    )
    assert code == 2 and "admin" in text


def test_the_parser_requires_admin_user() -> None:
    with pytest.raises(SystemExit):
        cli._parser().parse_args(["migrate"])
    assert (
        cli._parser().parse_args(["migrate", "--admin-user", "postgres"]).admin_user == "postgres"
    )
    assert (
        cli._parser()
        .parse_args(["migrate", "--admin-user", "p", "--ask-admin-password"])
        .ask_admin_password
    )


def test_a_non_superuser_admin_is_refused_before_anything_changes(fresh: Any) -> None:
    socket_dir, name = fresh
    with connect(socket_dir, "admin", dbname=name) as admin:
        admin.execute("DROP ROLE IF EXISTS plainadmin")
        admin.execute("CREATE ROLE plainadmin LOGIN")
    code, text = migrate(settings(socket_dir, name), admin_user="plainadmin")
    assert code == 2 and "superuser" in text
    with connect(socket_dir, "admin", dbname=name) as admin:
        assert admin.execute("SELECT to_regclass('migrations.applied')").fetchone() == (None,)


def test_a_held_lock_gives_a_clear_error_and_does_not_wait(fresh: Any) -> None:
    socket_dir, name = fresh
    with connect(socket_dir, "admin", dbname=name) as holder:
        holder.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        code, text = migrate(settings(socket_dir, name))
        holder.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    assert code == 1 and "another migrate is running" in text
    assert migrate(settings(socket_dir, name))[0] == 0


def test_the_prompt_is_used_only_when_asked_and_its_value_is_scrubbed() -> None:
    seen: dict[str, Any] = {}

    def failing(**kw: Any) -> Any:
        seen.update(kw)
        raise psycopg.OperationalError(f"connection failed: password authentication failed {TYPED}")

    env = {**ENV, "FAIRRENT_DB_HOST": "127.0.0.1"}
    code, text = migrate(env, connect=failing, ask_password=True, prompt=lambda _: TYPED)
    assert code == 1 and "authentication failed" in text and TYPED not in text
    assert seen["password"] == TYPED and seen["user"] == "admin"
    seen.clear()

    def no_prompt(_: str) -> str:
        raise AssertionError("must not prompt")

    migrate(env, connect=failing, prompt=no_prompt)
    assert "password" not in seen


@pytest.mark.parametrize(
    ("failure", "label"),
    [
        (psycopg.OperationalError("connection failed: Connection refused"), "server unreachable"),
        (psycopg.OperationalError('FATAL:  role "admin" does not exist'), "role missing"),
        (psycopg.OperationalError('FATAL:  database "x" does not exist'), "database missing"),
        (errors.InvalidPassword("anything"), "authentication failed"),
    ],
)
def test_connection_failures_print_one_label_and_no_driver_text(
    failure: Exception, label: str
) -> None:
    def failing(**_: Any) -> Any:
        raise failure

    code, text = migrate({**ENV, "FAIRRENT_DB_HOST": "localhost"}, connect=failing)
    assert code == 1 and label in text and "FATAL" not in text and "Connection refused" not in text


def test_the_connection_is_pinned_and_never_carries_the_settings_file_credentials() -> None:
    seen: dict[str, Any] = {}

    def spy(**kw: Any) -> Any:
        seen.update(kw)
        raise psycopg.OperationalError("Connection refused")

    migrate({**ENV, "FAIRRENT_DB_HOST": "localhost"}, connect=spy)
    assert seen["hostaddr"] == "127.0.0.1" and seen["sslmode"] == "prefer"
    assert "password" not in seen
    assert "options" not in seen
    assert seen["require_auth"] == "!password,!md5"
    assert ENV["FAIRRENT_LOADER_PASSWORD"] not in repr(seen)


def test_admin_args_follow_the_shared_rule() -> None:
    base = {"FAIRRENT_DB_HOST": "::1", "FAIRRENT_DB_SSLMODE": "disable"}
    args = dbconfig.admin_args(base, user="postgres")
    assert args["hostaddr"] == "::1" and args["sslmode"] == "disable" and "password" not in args
    with pytest.raises(dbconfig.DbConfigError, match="FAIRRENT_DB_HOST"):
        dbconfig.admin_args({}, user="postgres")
    with pytest.raises(dbconfig.DbConfigError, match="FAIRRENT_DB_PORT"):
        dbconfig.admin_args({**base, "FAIRRENT_DB_PORT": "x"}, user="postgres")


def test_the_environment_cannot_change_the_arguments_that_are_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def spy(**kw: Any) -> Any:
        seen.update(kw)
        raise psycopg.OperationalError("Connection refused")

    monkeypatch.setenv("PGSSLMODE", "disable")
    monkeypatch.setenv("PGHOST", "203.0.113.9")
    migrate({**ENV, "FAIRRENT_DB_HOST": "127.0.0.1"}, connect=spy)
    assert seen["sslmode"] == "prefer" and seen["host"] == "127.0.0.1"


def test_no_prompt_answer_exits_2_without_connecting() -> None:
    def eof(_: str) -> str:
        raise EOFError

    code, _text = migrate(
        {**ENV, "FAIRRENT_DB_HOST": "127.0.0.1"},
        connect=never_connect,
        ask_password=True,
        prompt=eof,
    )
    assert code == 2


def test_a_comma_in_the_host_and_a_mid_run_driver_error_print_nothing_sensitive(fresh: Any) -> None:
    code, text = migrate(
        {**ENV, "FAIRRENT_DB_HOST": "127.0.0.1,db.example.com"}, connect=never_connect
    )
    assert code == 2 and "db.example.com" not in text
    socket_dir, name = fresh
    with connect(socket_dir, "admin", dbname=name) as holder:
        holder.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        code, text = migrate(settings(socket_dir, name))
    assert code == 1 and "SCRAM" not in text
    # the failed run released nothing it did not take: the lock is free once the holder is gone
    assert migrate(settings(socket_dir, name))[0] == 0
