"""The hosted schema and its roles (SPEC 15, AC-135, ADR-0026). Throwaway Postgres."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from psycopg import errors

from fairrent import checkpoints, cli, envfile, hosted, migrate
from hostedsupport import HOSTED_ADMIN, HOSTED_ENV, host_env, hosted_cluster
from pgsupport import connect

PUBLIC_ONLY_COLUMNS = {
    ("checkpoints", "runs", "owner_hash"),
    ("checkpoints", "runs", "address_hash"),
}
PUBLIC_ONLY_TABLES = {("checkpoints", "rate_hits")}
COLUMNS = (
    "SELECT table_schema, table_name, column_name, data_type, is_nullable "
    "FROM information_schema.columns WHERE table_schema IN ('rent', 'checkpoints')"
)


@pytest.fixture(scope="module")
def cluster() -> Iterator[Path]:
    with hosted_cluster() as base:
        yield base


def one(base: Path, user: str, sql: str) -> Any:
    with connect(base, user) as conn:
        row = conn.execute(sql).fetchone()
    return row[0] if row else None


def test_the_admin_is_not_a_superuser_and_owns_every_table(cluster: Path) -> None:
    assert one(cluster, HOSTED_ADMIN, "SHOW is_superuser") == "off"
    owners = one(
        cluster,
        "admin",
        "SELECT array_agg(DISTINCT tableowner::text) FROM pg_tables "
        "WHERE schemaname IN ('rent', 'checkpoints')",
    )
    assert owners == [HOSTED_ADMIN]


def test_running_it_again_changes_nothing(cluster: Path) -> None:
    with connect(cluster, HOSTED_ADMIN) as admin:
        assert hosted.apply_hosted(admin, HOSTED_ENV) == []


@pytest.mark.parametrize(
    ("role", "sql"),
    [
        ("fairrent_api", "CREATE TABLE checkpoints.probe (x int)"),
        ("fairrent_api", "DELETE FROM checkpoints.runs"),
        ("fairrent_api", "DELETE FROM checkpoints.checkpoints"),
        ("fairrent_api", "SELECT * FROM rent.nsw_bond_lodgements"),
        (
            "fairrent_api",
            "INSERT INTO checkpoints.runs (thread_id, created_at) VALUES ('a', now())",
        ),
        ("fairrent_api", "UPDATE checkpoints.runs SET owner_hash = NULL"),
        ("fairrent_purge", "INSERT INTO checkpoints.runs (thread_id) VALUES ('a')"),
        ("fairrent_purge", "SELECT * FROM rent.nsw_bond_lodgements"),
        ("fairrent_purge", "CREATE TABLE checkpoints.probe (x int)"),
        ("fairrent_tools", "SELECT * FROM checkpoints.runs"),
    ],
)
def test_a_runtime_role_cannot_do_more_than_its_job(cluster: Path, role: str, sql: str) -> None:
    with connect(cluster, role) as conn, pytest.raises(errors.InsufficientPrivilege):
        conn.execute(sql)


@pytest.mark.parametrize("role", ["fairrent_api", "fairrent_tools", "fairrent_purge"])
def test_every_runtime_role_has_time_limits(cluster: Path, role: str) -> None:
    for name in ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout"):
        assert one(cluster, role, f"SHOW {name}") != "0"


def test_the_checkpoint_library_works_with_the_api_roles_rights(cluster: Path) -> None:
    store = checkpoints.PostgresStore.from_env(host_env(cluster))
    with store.saver() as saver:
        assert list(saver.list({"configurable": {"thread_id": "none"}})) == []


def test_the_tables_match_the_local_ones(cluster: Path, migrated: Path) -> None:
    """Two places define them (ADR-0026); this is what stops them drifting."""
    checkpoints.PostgresStore.from_env(host_env(migrated)).setup()

    def shape(base: Path) -> set[tuple[Any, ...]]:
        with connect(base, "admin") as conn:
            return {tuple(row) for row in conn.execute(COLUMNS).fetchall()}

    extra = {
        row for row in shape(cluster)
        if row[:3] not in PUBLIC_ONLY_COLUMNS and row[:2] not in PUBLIC_ONLY_TABLES
    }  # fmt: skip
    local = {row for row in shape(migrated) if row[1] != "probe"}
    assert extra == local


CONSTRAINTS = (
    "SELECT n.nspname, c.relname, pg_get_constraintdef(k.oid) FROM pg_constraint k "
    "JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname IN ('rent', 'checkpoints') AND c.relname <> 'probe'"
)
INDEXES = (
    "SELECT schemaname, tablename, indexdef FROM pg_indexes "
    "WHERE schemaname IN ('rent', 'checkpoints') AND tablename <> 'probe'"
)


@pytest.mark.parametrize("query", [CONSTRAINTS, INDEXES], ids=["constraints", "indexes"])
def test_the_rules_on_the_tables_match_the_local_ones(
    cluster: Path, migrated: Path, query: str
) -> None:
    checkpoints.PostgresStore.from_env(host_env(migrated)).setup()

    def shape(base: Path) -> set[tuple[Any, ...]]:
        with connect(base, "admin") as conn:
            return {tuple(row) for row in conn.execute(query).fetchall()}

    hosted_only = ("owner_hash", "address_hash", "rate_hits")
    extra = {row for row in shape(cluster) if not any(name in str(row) for name in hosted_only)}
    assert extra == shape(migrated)


# ---- the command ------------------------------------------------------------------------------


def setup_command(env: dict[str, str]) -> tuple[int, list[str], list[dict[str, Any]]]:
    said: list[str] = []
    tried: list[dict[str, Any]] = []

    def refuse(**args: Any) -> Any:
        tried.append(args)
        raise psycopg.OperationalError("connection refused to secret-host")

    status = hosted.run_hosted_setup(
        env, admin_user="owner", say=said.append, prompt=lambda _p: "typed-pw", connect=refuse
    )
    return status, said, tried


REMOTE = {
    **HOSTED_ENV,
    "FAIRRENT_DB_HOST": "db.example.net",
    "FAIRRENT_DB_SSLROOTCERT": "system",
}


def test_a_remote_host_is_reached_over_verified_tls_only() -> None:
    status, said, tried = setup_command(REMOTE)
    assert status == 1 and "secret-host" not in " ".join(said)
    assert (tried[0]["sslmode"], tried[0]["sslrootcert"]) == ("verify-full", "system")


@pytest.mark.parametrize(
    ("over", "named"),
    [
        ({"FAIRRENT_DB_SSLROOTCERT": " "}, "FAIRRENT_DB_SSLROOTCERT"),
        ({"FAIRRENT_DB_HOST": "ep-x-pooler.example.net"}, "pooler"),
        ({"FAIRRENT_DB_SSLMODE": "require"}, "verify-full"),
        ({"PGOPTIONS": "-c x=1"}, "PGOPTIONS"),
        ({"FAIRRENT_PURGE_PASSWORD": ""}, "FAIRRENT_PURGE_PASSWORD"),
    ],
)
def test_the_command_refuses_before_connecting(over: dict[str, str], named: str) -> None:
    status, said, tried = setup_command({**REMOTE, **over})
    assert status == 2 and tried == [] and named in " ".join(said)


def test_the_command_reads_no_password_from_the_settings_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A local database's passwords must not become the hosted roles' by accident."""
    path = tmp_path / envfile.FILE_NAME
    path.write_text("".join(f"{name}={value}\n" for name, value in HOSTED_ENV.items()
                            if name != "FAIRRENT_PURGE_PASSWORD"))  # fmt: skip
    path.chmod(0o600)
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    for name in HOSTED_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAIRRENT_DB_HOST", "db.example.net")
    assert cli.main(["hosted-setup", "--admin-user", "owner"]) == 2
    printed = "".join(capsys.readouterr())
    assert "FAIRRENT_API_PASSWORD must be set" in printed


# ---- passwords sent as plain text (AC-135, ADR-0026) -------------------------------------------


class Link:
    """What the command looks at to decide how a password may travel."""

    def __init__(self, host: str, ssl: bool, **parameters: str) -> None:
        self.info = SimpleNamespace(host=host, get_parameters=lambda: parameters)
        self.pgconn = SimpleNamespace(ssl_in_use=ssl)


VERIFIED = {"sslmode": "verify-full", "sslrootcert": "system"}


def test_plain_text_only_over_verified_tls_with_a_root_certificate() -> None:
    assert hosted.plain_text_allowed(Link("db.example.net", True, **VERIFIED)) is True
    # a local server keeps the hash: nothing needs the password itself there
    assert hosted.plain_text_allowed(Link("/var/run/postgresql", False)) is False
    assert hosted.plain_text_allowed(Link("127.0.0.1", False)) is False


@pytest.mark.parametrize(
    "link",
    [
        Link("db.example.net", False, **VERIFIED),
        Link("db.example.net", True, sslmode="require", sslrootcert="system"),
        Link("db.example.net", True, sslmode="verify-ca", sslrootcert="system"),
        Link("db.example.net", True, sslmode="verify-full"),
    ],
)
def test_a_remote_server_without_that_gets_no_password(link: Link) -> None:
    with pytest.raises(migrate.MigrationError, match="verify-full"):
        hosted.plain_text_allowed(link)


NEW = {role: f"{role}-new-{'abcdefgh' * 3}" for role in hosted.ROLE_PASSWORD_VARS}


def test_the_server_is_given_the_password_and_keeps_only_a_hash(cluster: Path) -> None:
    with connect(cluster, HOSTED_ADMIN) as admin:
        hosted.set_plain_passwords(admin, NEW)
    kept = one(cluster, "admin", "SELECT rolpassword FROM pg_authid WHERE rolname='fairrent_api'")
    assert kept.startswith("SCRAM-SHA-256$")
    assert NEW["fairrent_api"] not in (cluster / "log").read_text()


@pytest.mark.parametrize(
    "setting",
    [
        "log_statement = 'ddl'",
        "log_min_duration_statement = 0",
        "log_min_duration_sample = 0",
        "log_transaction_sample_rate = 1",
    ],
)
def test_a_server_that_would_log_the_statement_gets_no_password(
    cluster: Path, setting: str
) -> None:
    with connect(cluster, "admin") as superuser:
        superuser.execute(f"ALTER ROLE {HOSTED_ADMIN} SET {setting}")
    try:
        with (
            connect(cluster, HOSTED_ADMIN) as admin,
            pytest.raises(migrate.MigrationError, match=setting.split()[0]) as refused,
        ):
            hosted.set_plain_passwords(admin, NEW)
    finally:
        with connect(cluster, "admin") as superuser:
            superuser.execute(f"ALTER ROLE {HOSTED_ADMIN} RESET ALL")
    assert "abcdefgh" not in str(refused.value)
    assert "abcdefgh" not in (cluster / "log").read_text()


def test_a_failed_statement_is_not_in_the_error(cluster: Path) -> None:
    with (
        connect(cluster, HOSTED_ADMIN) as admin,
        pytest.raises(migrate.MigrationError) as failed,
    ):
        hosted.set_plain_passwords(admin, {"no_such_role": "secret-" + "abcdefgh" * 3})
    assert "abcdefgh" not in str(failed.value)
    assert failed.value.__cause__ is None and failed.value.__context__ is None


def test_a_remote_server_is_given_the_passwords_this_way(
    cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[dict[str, str]] = []

    def spy(conn: object, passwords: dict[str, str]) -> None:
        given.append(passwords)
        hosted_set(conn, passwords)

    hosted_set = hosted.set_plain_passwords
    monkeypatch.setattr(hosted, "set_plain_passwords", spy)
    monkeypatch.setattr(hosted, "plain_text_allowed", lambda _conn: True)
    with connect(cluster, HOSTED_ADMIN) as admin:
        hosted.apply_hosted(admin, HOSTED_ENV)
    assert [sorted(passwords) for passwords in given] == [sorted(hosted.ROLE_PASSWORD_VARS)]


def test_an_unverified_remote_server_gets_nothing_at_all(
    cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    applied: list[object] = []
    monkeypatch.setattr(hosted.dbconfig, "is_local", lambda _host: False)
    monkeypatch.setattr(hosted.migrate, "apply_files", lambda *args: applied.append(args))
    with (
        connect(cluster, HOSTED_ADMIN) as admin,
        pytest.raises(migrate.MigrationError, match="verify-full"),
    ):
        hosted.apply_hosted(admin, HOSTED_ENV)
    assert applied == []
