"""Schema, roles and privileges (SPEC section 9), against a throwaway local Postgres.

The fixture runs its own cluster (initdb + pg_ctl) in a temp directory on a unix socket only, with
no TCP, so nothing touches any Postgres already on the machine. Skipped if initdb is missing.
"""

from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import errors

from fairrent.migrate import (
    LOCK_KEY,
    MIGRATIONS_DIR,
    MigrationError,
    apply_migrations,
    role_passwords,
)
from fairrent.redact import SECRET_ENV_VARS
from pgsupport import DBNAME, ENV, connect

ROLES = ("fairrent_loader", "fairrent_tools", "fairrent_api")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


NSW = (
    "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, bedrooms, "
    "weekly_rent_aud, source, licence, source_period, row_hash, dup_seq, dwelling_code_raw) "
    "VALUES (%s, %s, %s, %s, %s, 'nsw', 'CC BY 4.0', '2026-06', %s, %s, %s)"
)
VIC = (
    "INSERT INTO rent.vic_rent_medians (state, area_name, area_kind, period_end, dwelling_type, "
    "bedrooms_key, median_weekly_aud, suppressed, source, licence, source_period) "
    "VALUES ('VIC', %s, 'suburb', '2026-06-30', 'house', %s, %s, %s, 'vic', 'CC BY 4.0', '2026-Q2')"
)


def nsw_row(**over: Any) -> tuple[Any, ...]:
    row = {
        "month": "2026-06-01", "postcode": "2300", "dwelling": "house", "bedrooms": 3,
        "rent": 550, "hash": digest("a"), "seq": 1, "code": None,
    }  # fmt: skip
    row.update(over)
    if row["code"] is None:  # the matching raw code, unless a test sets one on purpose
        row["code"] = {"house": "H", "unit": "F", "other": "O"}.get(row["dwelling"], "H")
    return tuple(row.values())


# ---- migrations ------------------------------------------------------------------------------


def test_migrations_apply_once_and_are_idempotent(socket_dir: Path, migrated: Path) -> None:
    with connect(socket_dir, "admin") as admin:
        assert apply_migrations(admin, ENV) == []
        versions = [
            r[0] for r in admin.execute("SELECT version FROM migrations.applied ORDER BY 1")
        ]
    assert versions == [
        "001_roles_and_schemas",
        "002_rent_tables",
        "003_nsw_dwelling_code_raw",
        "004_geography_tables",
        "005_geography_tolerances",
        "006_checkpoint_runs",
        "007_api_spend",
        "008_expired_status",
        "009_spend_row_id",
    ]


def test_a_changed_applied_migration_is_refused_and_new_onesapply_files(
    migrated: Path, tmp_path: Path
) -> None:
    copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, copy)
    with connect(migrated, "admin") as admin:
        assert apply_migrations(admin, ENV, copy) == []
        (copy / "099_note.sql").write_text("COMMENT ON SCHEMA rent IS 'rent data';\n")
        assert apply_migrations(admin, ENV, copy) == ["099_note"]
        assert apply_migrations(admin, ENV, copy) == []
        (copy / "001_roles_and_schemas.sql").write_text("SELECT 1;\n")
        with pytest.raises(MigrationError, match="001_roles_and_schemas.sql.*changed"):
            apply_migrations(admin, ENV, copy)
        admin.execute("DELETE FROM migrations.applied WHERE version = '099_note'")


def test_failed_migration_rolls_back_and_is_not_recorded(migrated: Path, tmp_path: Path) -> None:
    copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, copy)
    (copy / "010_bad.sql").write_text("CREATE TABLE rent.half (a int); SELECT 1/0;\n")
    with connect(migrated, "admin") as admin:
        with pytest.raises(errors.DivisionByZero):
            apply_migrations(admin, ENV, copy)
        assert admin.execute("SELECT to_regclass('rent.half')").fetchone() == (None,)
        assert admin.execute(
            "SELECT count(*) FROM migrations.applied WHERE version = '010_bad'"
        ).fetchone() == (0,)


@pytest.mark.parametrize(
    "env",
    [
        {},
        {**ENV, "FAIRRENT_TOOLS_PASSWORD": "short"},
        {**ENV, "FAIRRENT_API_PASSWORD": ENV["FAIRRENT_LOADER_PASSWORD"]},
    ],
)
def test_badrole_passwords_are_refused_before_touching_the_database(
    migrated: Path, env: dict[str, str]
) -> None:
    with connect(migrated, "admin") as admin, pytest.raises(MigrationError) as info:
        apply_migrations(admin, env)
    assert not any(v in str(info.value) for v in ENV.values())


def testrole_passwords_are_stored_as_scram_verifiers_not_plaintext(migrated: Path) -> None:
    with connect(migrated, "admin") as admin:
        rows = admin.execute(
            "SELECT rolname, rolpassword FROM pg_authid WHERE rolname = ANY(%s)", (list(ROLES),)
        ).fetchall()
    assert len(rows) == 3
    for _, stored in rows:
        assert stored.startswith("SCRAM-SHA-256$")
        assert not any(v in stored for v in ENV.values())


# ---- roles -----------------------------------------------------------------------------------


def test_roles_have_no_dangerous_attributes(migrated: Path) -> None:
    with connect(migrated, "admin") as admin:
        rows = admin.execute(
            "SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, "
            "rolbypassrls FROM pg_roles WHERE rolname = ANY(%s)",
            (list(ROLES),),
        ).fetchall()
    assert {r[0] for r in rows} == set(ROLES)
    for name, login, *dangerous in rows:
        assert login is True, name
        assert dangerous == [False] * 5, name


def test_search_paths_are_fixed(migrated: Path) -> None:
    expected = {
        "fairrent_loader": "pg_catalog, rent",
        "fairrent_tools": "pg_catalog, rent",
        "fairrent_api": "checkpoints, pg_catalog",
    }
    for role, path in expected.items():
        with connect(migrated, role) as conn:
            assert conn.execute("SHOW search_path").fetchone() == (path,)


def test_roles_cannot_reach_public_or_make_temp_tables(migrated: Path) -> None:
    for role in ROLES:
        with connect(migrated, role) as conn:
            conn.execute("SET default_transaction_read_only = off")  # test the privilege itself
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute("CREATE TABLE public.sneaky (a int)")
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute("CREATE TEMP TABLE t (a int)")


def test_a_role_not_granted_connect_cannot_connect(migrated: Path) -> None:
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        connect(migrated, "outsider")


# ---- privileges ------------------------------------------------------------------------------


def test_tools_role_is_select_only_even_if_it_turns_read_only_off(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(NSW, nsw_row())
    with connect(clean, "fairrent_tools") as tools:
        assert tools.execute("SELECT count(*) FROM nsw_bond_lodgements").fetchone() == (1,)
        assert tools.execute("SHOW default_transaction_read_only").fetchone() == ("on",)
        tools.execute("SET default_transaction_read_only = off")  # the role can do this...
        for statement in (
            NSW,
            "UPDATE rent.nsw_bond_lodgements SET bedrooms = 1",
            "DELETE FROM rent.nsw_bond_lodgements",
            "TRUNCATE rent.nsw_bond_lodgements",
            "CREATE TABLE rent.x (a int)",
        ):
            params = nsw_row(hash=digest("t")) if statement is NSW else None
            with pytest.raises(errors.InsufficientPrivilege):  # ...but has no privilege
                tools.execute(statement, params)  # type: ignore[arg-type]


def test_loader_can_write_rent_tables_but_not_change_the_schema(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(NSW, nsw_row())
        loader.execute("UPDATE nsw_bond_lodgements SET bedrooms = 2")
        loader.execute(VIC, ("Highton", -1, 450, False))
        loader.execute("DELETE FROM nsw_bond_lodgements WHERE source_period = '2026-06'")
        for statement in (
            "CREATE TABLE rent.x (a int)",
            "DROP TABLE rent.nsw_bond_lodgements",
            "ALTER TABLE rent.nsw_bond_lodgements ADD COLUMN x int",
            "TRUNCATE rent.vic_rent_medians",
        ):
            with pytest.raises((errors.InsufficientPrivilege, errors.UndefinedTable)):
                loader.execute(statement)  # type: ignore[arg-type]


def test_checkpoints_schema_is_private_to_the_api_role(clean: Path) -> None:
    with connect(clean, "fairrent_api") as api:
        api.execute("CREATE TABLE probe (id int, state text)")  # lands in checkpoints
        api.execute("INSERT INTO probe VALUES (1, 'x')")
        assert api.execute("SELECT count(*) FROM checkpoints.probe").fetchone() == (1,)
        for statement in (
            "SELECT * FROM rent.nsw_bond_lodgements",
            "INSERT INTO rent.vic_rent_medians (state) VALUES ('VIC')",
            "CREATE TABLE rent.x (a int)",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                api.execute(statement)  # type: ignore[arg-type]
    for role in ("fairrent_tools", "fairrent_loader"):
        with connect(clean, role) as conn, pytest.raises(errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM checkpoints.probe")


def test_only_admin_can_see_the_migration_log(migrated: Path) -> None:
    for role in ROLES:
        with connect(migrated, role) as conn, pytest.raises(errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM migrations.applied")


# ---- constraints -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"rent": 49.99}, {"rent": 5000.01}, {"postcode": "230"}, {"postcode": "23a0"},
        {"dwelling": "castle"}, {"month": "2026-06-15"}, {"bedrooms": -1}, {"bedrooms": 11},
        {"hash": "abc"}, {"hash": "G" * 64}, {"seq": 0},
    ],
)  # fmt: skip
def test_nsw_rejects_bad_rows(clean: Path, bad: dict[str, Any]) -> None:
    with connect(clean, "fairrent_loader") as loader, pytest.raises(errors.CheckViolation):
        loader.execute(NSW, nsw_row(**bad))


def test_nsw_accepts_edges_and_keeps_genuine_duplicates(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(NSW, nsw_row(rent=50, bedrooms=0, seq=1))
        loader.execute(NSW, nsw_row(rent=5000, seq=2))  # same hash, next dup_seq: a real duplicate
        with pytest.raises(errors.UniqueViolation):
            loader.execute(NSW, nsw_row(seq=2))
        assert loader.execute("SELECT count(*) FROM nsw_bond_lodgements").fetchone() == (2,)


def test_vic_suppression_is_consistent_with_the_median(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(VIC, ("Corio", 3, 430, False))
        loader.execute(VIC, ("Norlane", 1, None, True))
        for args in (("A", 3, 430, True), ("B", 3, None, False)):
            with pytest.raises(errors.CheckViolation):
                loader.execute(VIC, args)


def test_vic_key_range_and_uniqueness(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(VIC, ("Corio", -1, 430, False))
        with pytest.raises(errors.UniqueViolation):
            loader.execute(VIC, ("Corio", -1, 440, False))
        for args in (("Corio", -2, 430, False), ("Corio", 11, 430, False), ("Corio", 3, 49, False)):
            with pytest.raises(errors.CheckViolation):
                loader.execute(VIC, args)


def test_schema_level_privileges_are_exactly_as_designed(migrated: Path) -> None:
    expected = {
        ("fairrent_loader", "rent", "USAGE"): True,
        ("fairrent_tools", "rent", "USAGE"): True,
        ("fairrent_api", "rent", "USAGE"): False,
        ("fairrent_loader", "checkpoints", "USAGE"): False,
        ("fairrent_tools", "checkpoints", "USAGE"): False,
        ("fairrent_api", "checkpoints", "USAGE"): True,
        ("fairrent_api", "checkpoints", "CREATE"): True,
        ("fairrent_loader", "rent", "CREATE"): False,
        ("fairrent_tools", "rent", "CREATE"): False,
        ("fairrent_api", "rent", "CREATE"): False,
    }
    with connect(migrated, "admin") as admin:
        for (role, schema, privilege), want in expected.items():
            got = admin.execute(
                "SELECT has_schema_privilege(%s, %s, %s)", (role, schema, privilege)
            ).fetchone()
            assert got == (want,), (role, schema, privilege)
        for schema in ("rent", "checkpoints", "migrations", "public"):
            assert admin.execute(
                "SELECT has_schema_privilege('outsider', %s, 'USAGE')", (schema,)
            ).fetchone() == (False,), schema


# ---- review follow-ups: runner rules, hardening, auth ----------------------------------------


def make_database(socket_dir: Path, name: str) -> None:
    with connect(socket_dir, "admin", "postgres") as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name}")
        admin.execute(f"CREATE DATABASE {name}")


def drop_database(socket_dir: Path, name: str) -> None:
    with connect(socket_dir, "admin", "postgres") as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name}")


def copy_migrations(tmp_path: Path) -> Path:
    copy = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, copy)
    return copy


def test_pre_existing_dangerous_role_is_hardened(socket_dir: Path, migrated: Path) -> None:
    make_database(socket_dir, "hostile1")
    try:
        with connect(socket_dir, "admin") as admin:
            admin.execute("ALTER ROLE fairrent_tools SUPERUSER CREATEDB CREATEROLE BYPASSRLS")
        with connect(socket_dir, "admin", "hostile1") as admin:
            apply_migrations(admin, ENV)
            row = admin.execute(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolcanlogin "
                "FROM pg_roles WHERE rolname = 'fairrent_tools'"
            ).fetchone()
        assert row == (False, False, False, False, True)
    finally:
        drop_database(socket_dir, "hostile1")


def test_a_role_with_memberships_is_refused(socket_dir: Path, migrated: Path) -> None:
    make_database(socket_dir, "hostile2")
    try:
        with connect(socket_dir, "admin") as admin:
            admin.execute("GRANT pg_write_all_data TO fairrent_tools")
        with (
            connect(socket_dir, "admin", "hostile2") as admin,
            pytest.raises(errors.RaiseException, match="member of other roles"),
        ):
            apply_migrations(admin, ENV)
    finally:
        with connect(socket_dir, "admin") as admin:
            admin.execute("REVOKE pg_write_all_data FROM fairrent_tools")
        drop_database(socket_dir, "hostile2")


def test_roles_cannot_log_in_between_creation_and_password(
    socket_dir: Path, migrated: Path
) -> None:
    make_database(socket_dir, "partial")
    try:
        copy = socket_dir / "partial_migrations"
        shutil.copytree(MIGRATIONS_DIR, copy)
        (copy / "002_rent_tables.sql").write_text("SELECT 1/0;\n")  # fails after 001 commits
        with connect(socket_dir, "admin") as admin:
            admin.execute("ALTER ROLE fairrent_tools NOLOGIN")
        with connect(socket_dir, "admin", "partial") as admin, pytest.raises(errors.DivisionByZero):
            apply_migrations(admin, ENV, copy)
        with connect(socket_dir, "admin") as admin:
            row = admin.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'fairrent_tools'")
            assert row.fetchone() == (False,)  # still NOLOGIN: the password step never ran
    finally:
        drop_database(socket_dir, "partial")
        with connect(socket_dir, "admin") as admin:
            admin.execute("ALTER ROLE fairrent_tools LOGIN")


def test_runner_rules_on_migrationmigration_files(migrated: Path, tmp_path: Path) -> None:
    def run(mutate: Any) -> str:
        copy = copy_migrations(tmp_path / str(time.monotonic_ns()))
        mutate(copy)
        with connect(migrated, "admin") as admin, pytest.raises(MigrationError) as info:
            apply_migrations(admin, ENV, copy)
        return str(info.value)

    assert "missing" in run(lambda d: (d / "002_rent_tables.sql").unlink())
    assert "sorts before" in run(lambda d: (d / "000_early.sql").write_text("SELECT 1;\n"))
    assert "duplicate number" in run(lambda d: (d / "002_other.sql").write_text("SELECT 1;\n"))
    assert "NNN_name" in run(lambda d: (d / "notes.sql").write_text("SELECT 1;\n"))
    assert "NNN_name" in run(lambda d: (d / "099_Bad-Name.sql").write_text("SELECT 1;\n"))
    for text in ("COMMIT;", "begin;", "SET ROLE admin;", "  rollback ;", "RESET ROLE;"):
        assert "transactions or switch roles" in run(
            lambda d, t=text: (d / "099_x.sql").write_text(f"SELECT 1;\n{t}\n")  # type: ignore[misc]
        )

    def make_link(d: Path) -> None:
        target = d / "real.txt"
        target.write_text("SELECT 1;\n")
        (d / "003_link.sql").symlink_to(target)

    assert "regular file" in run(make_link)


def test_checksum_uses_file_bytes(migrated: Path, tmp_path: Path) -> None:
    copy = copy_migrations(tmp_path)
    path = copy / "001_roles_and_schemas.sql"
    path.write_bytes(path.read_bytes() + b"\n")  # even whitespace counts as a change
    with connect(migrated, "admin") as admin, pytest.raises(MigrationError, match="changed"):
        apply_migrations(admin, ENV, copy)


def test_concurrent_runs_are_serialised_by_an_advisory_lock(migrated: Path) -> None:
    with connect(migrated, "admin") as holder, connect(migrated, "admin") as second:
        holder.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        with pytest.raises(MigrationError, match="another migrate is running"):
            apply_migrations(second, ENV)
        holder.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        assert apply_migrations(second, ENV) == []


def test_runner_needs_an_autocommit_connection(migrated: Path) -> None:
    with psycopg.connect(host=str(migrated), dbname=DBNAME, user="admin") as plain:
        with pytest.raises(MigrationError, match="autocommit"):
            apply_migrations(plain, ENV)


def test_password_values_are_normalised_and_quality_checked() -> None:
    quoted = {k: f'"{v}"  ' for k, v in ENV.items()}
    assert role_passwords(quoted) == {
        "fairrent_loader": ENV["FAIRRENT_LOADER_PASSWORD"],
        "fairrent_tools": ENV["FAIRRENT_TOOLS_PASSWORD"],
        "fairrent_api": ENV["FAIRRENT_API_PASSWORD"],
    }
    for bad in ("a" * 20, "ab" * 10, "x" * 8 + "\x00" + "yzwvuts12345"):
        with pytest.raises(MigrationError, match="repetitive or contains a NUL"):
            role_passwords({**ENV, "FAIRRENT_API_PASSWORD": bad})


def test_db_password_variables_are_registered_with_the_redactor() -> None:
    for name in ENV:
        assert name in SECRET_ENV_VARS


def test_a_failed_password_step_never_shows_the_statement(
    migrated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeSql:
        @staticmethod
        def Identifier(name: str) -> str:  # noqa: N802
            return name

        @staticmethod
        def Literal(value: str) -> str:  # noqa: N802
            return value

        @staticmethod
        def SQL(text: str) -> Any:  # noqa: N802
            class Statement:
                @staticmethod
                def format(*parts: Any) -> Any:
                    raise psycopg.OperationalError(f"bad: {ENV['FAIRRENT_API_PASSWORD']}")

            return Statement

    monkeypatch.setattr("fairrent.migrate.sql", FakeSql)
    with connect(migrated, "admin") as admin, pytest.raises(MigrationError) as info:
        apply_migrations(admin, ENV)
    assert ENV["FAIRRENT_LOADER_PASSWORD"] not in str(info.value)
    assert ENV["FAIRRENT_API_PASSWORD"] not in str(info.value)
    assert "OperationalError" in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_scram_login_works_with_the_right_password_and_fails_with_a_wrong_one(
    migrated: Path,
) -> None:
    hba = migrated / "data" / "pg_hba.conf"
    original = hba.read_text()
    with connect(migrated, "admin") as admin:
        try:
            hba.write_text("local all admin trust\nlocal all all scram-sha-256\n")
            admin.execute("SELECT pg_reload_conf()")
            for role, var in (
                ("fairrent_loader", "FAIRRENT_LOADER_PASSWORD"),
                ("fairrent_tools", "FAIRRENT_TOOLS_PASSWORD"),
                ("fairrent_api", "FAIRRENT_API_PASSWORD"),
            ):
                for _ in range(50):  # the reload is asynchronous
                    try:
                        with connect(migrated, role, password="wrong-password-xyz"):
                            time.sleep(0.1)
                    except psycopg.OperationalError:
                        break
                else:
                    pytest.fail("pg_hba reload did not take effect")
                with connect(migrated, role, password=ENV[var]) as ok:
                    assert ok.execute("SELECT current_user").fetchone() == (role,)
                with pytest.raises(psycopg.OperationalError):
                    connect(migrated, role, password="wrong-password-xyz")
                with pytest.raises(psycopg.OperationalError):
                    connect(migrated, role)  # no password at all
        finally:
            hba.write_text(original)
            admin.execute("SELECT pg_reload_conf()")
    for _ in range(50):
        try:
            with connect(migrated, "fairrent_tools"):
                break
        except psycopg.OperationalError:
            time.sleep(0.1)


@pytest.mark.parametrize("role", ["fairrent_tools", "fairrent_loader", "fairrent_api"])
def test_no_role_has_side_routes_to_write_or_escalate(migrated: Path, role: str) -> None:
    attempts = [
        "SELECT lo_create(0)",
        "SELECT lo_creat(-1)",
        "SELECT lowrite(0, 'x'::bytea)",
        "SET ROLE admin",
        *(f"SET ROLE {other}" for other in ROLES if other != role),
        "CREATE SCHEMA sneaky",
        "CREATE FUNCTION rent.f() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "COPY (SELECT 1) TO PROGRAM 'true'",
        "COPY (SELECT 1) TO '/tmp/fairrent_should_not_exist'",
        "SELECT pg_reload_conf()",
        "SELECT pg_terminate_backend({admin_pid})",
        "ALTER ROLE admin PASSWORD 'x'",
        "INSERT INTO migrations.applied VALUES ('x', 'y')",
        "SELECT * FROM migrations.applied",
        "CREATE EXTENSION IF NOT EXISTS pgcrypto",
        "SET session_replication_role = replica",
    ]
    with (
        connect(migrated, "admin") as admin_session,
        connect(migrated, role) as conn,
    ):
        admin_pid = admin_session.info.backend_pid
        attempts = [a.replace("{admin_pid}", str(admin_pid)) for a in attempts]
        conn.execute("SET default_transaction_read_only = off")
        allowed = []
        for statement in attempts:
            try:
                conn.execute(statement)  # type: ignore[arg-type]
                allowed.append(statement)
            except errors.InsufficientPrivilege:
                pass
            except psycopg.Error as exc:  # blocked for another reason: report it, do not hide it
                allowed.append(f"{statement} -> {type(exc).__name__}")
        assert allowed == []
        # A non-owner GRANT is refused or a no-op; check that it changed nothing.
        owned = (
            "checkpoints" if role == "fairrent_api" else ""
        )  # an owner may grant on its own schema
        for schema in ("rent", "checkpoints", "migrations"):
            if schema == owned:
                continue
            try:
                conn.execute(f"GRANT ALL ON SCHEMA {schema} TO PUBLIC")
            except errors.InsufficientPrivilege:
                pass  # refused outright, or a no-op warning: both are fine, the effect is checked
    with connect(migrated, "admin") as admin:
        for schema in ("rent", "checkpoints", "migrations"):
            got = admin.execute(
                "SELECT has_schema_privilege('outsider', %s, 'USAGE')", (schema,)
            ).fetchone()
            assert got == (False,), schema


def test_tools_role_has_time_and_connection_limits(migrated: Path) -> None:
    with connect(migrated, "fairrent_tools") as conn:
        got = [
            conn.execute(f"SHOW {name}").fetchone()
            for name in ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout")
        ]
    assert got == [("5s",), ("2s",), ("10s",)]
    with connect(migrated, "admin") as admin:
        limits = dict(
            admin.execute(
                "SELECT rolname, rolconnlimit FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),)
            ).fetchall()
        )
    assert limits == {"fairrent_tools": 10, "fairrent_loader": 5, "fairrent_api": 20}


# derived geography tables are only ever deleted and re-inserted (ADR-0014): no UPDATE for anyone
REPLACE_ONLY = {"suburb_postcode", "postcode_adjacency"}


def test_every_rent_table_has_exactly_the_designed_table_privileges(migrated: Path) -> None:
    with connect(migrated, "admin") as admin:
        tables = [
            r[0] for r in admin.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'rent'")
        ]
        assert tables
        for table in tables:
            name = f"rent.{table}"
            for privilege, loader, tools, api in (
                ("SELECT", True, True, False),
                ("INSERT", True, False, False),
                ("UPDATE", table not in REPLACE_ONLY, False, False),
                ("DELETE", True, False, False),
                ("TRUNCATE", False, False, False),
            ):
                for role, want in (
                    ("fairrent_loader", loader),
                    ("fairrent_tools", tools),
                    ("fairrent_api", api),
                ):
                    got = admin.execute(
                        "SELECT has_table_privilege(%s, %s, %s)", (role, name, privilege)
                    ).fetchone()
                    assert got == (want,), (role, name, privilege)


def test_text_columns_have_sane_limits(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        for name in ("x" * 101, "bad\x07name"):
            with pytest.raises(errors.CheckViolation):
                loader.execute(VIC, (name, 3, 430, False))
        loader.execute(VIC, ("O'Connor-St Kilda", 3, 430, False))


def test_raw_dwelling_code_must_agree_with_the_mapping(clean: Path) -> None:
    with connect(clean, "fairrent_loader") as loader:
        loader.execute(NSW, nsw_row(dwelling="house", code="T", hash=digest("t")))  # T -> house
        for bad in (
            {"dwelling": "unit", "code": "H"},  # wrong pair
            {"dwelling": "house", "code": "F"},
            {"code": "U"},  # not a stored code
            {"code": "h"},
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                loader.execute(NSW, nsw_row(hash=digest("x"), **bad))


def test_migration_003_refuses_a_table_that_already_has_rows(
    socket_dir: Path, tmp_path: Path
) -> None:
    """The raw code cannot be recovered from the mapped value, so existing rows block it."""
    name = "fairrent_t003"
    with connect(socket_dir, "admin", "postgres") as admin:
        admin.execute(f'CREATE DATABASE "{name}"')  # noqa: S608
    try:
        upto = tmp_path / "migrations"
        shutil.copytree(MIGRATIONS_DIR, upto)
        (upto / "003_nsw_dwelling_code_raw.sql").rename(tmp_path / "held.sql")
        (upto / "004_geography_tables.sql").rename(tmp_path / "held4.sql")
        (upto / "005_geography_tolerances.sql").rename(tmp_path / "held5.sql")
        (upto / "006_checkpoint_runs.sql").rename(tmp_path / "held6.sql")
        (upto / "007_api_spend.sql").rename(tmp_path / "held7.sql")
        (upto / "008_expired_status.sql").rename(tmp_path / "held8.sql")
        (upto / "009_spend_row_id.sql").rename(tmp_path / "held9.sql")
        with connect(socket_dir, "admin", name) as admin:
            apply_migrations(admin, ENV, upto)
            admin.execute(
                "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
                "bedrooms, weekly_rent_aud, source, licence, source_period, row_hash, dup_seq) "
                "VALUES ('2026-06-01', '2300', 'house', 3, 550, 'nsw', 'x', '2026-06', %s, 1)",
                (digest("old"),),
            )
            shutil.copy(MIGRATIONS_DIR / "003_nsw_dwelling_code_raw.sql", upto)
            with pytest.raises(psycopg.errors.RaiseException, match="not empty"):
                apply_migrations(admin, ENV, upto)
            admin.execute("DELETE FROM rent.nsw_bond_lodgements")
            assert apply_migrations(admin, ENV, upto) == ["003_nsw_dwelling_code_raw"]
    finally:
        with connect(socket_dir, "admin", "postgres") as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}"')  # noqa: S608
