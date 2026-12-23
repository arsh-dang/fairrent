"""A throwaway hosted database (ADR-0026): its own cluster, set up by a non-superuser admin."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fairrent import hosted
from pgsupport import DBNAME, connect, throwaway_cluster

HOSTED_ADMIN = "hosted_admin"
HOSTED_ENV = {  # for a throwaway local cluster only
    f"FAIRRENT_{role.upper()}_PASSWORD": f"{role}-{'abcdefgh' * 2}"
    for role in ("api", "tools", "purge")
}


def host_env(socket_dir: Path) -> dict[str, str]:
    return {**HOSTED_ENV, "FAIRRENT_DB_HOST": str(socket_dir), "FAIRRENT_DB_NAME": DBNAME}


@contextmanager
def hosted_cluster() -> Iterator[Path]:
    """The database is owned by an admin with CREATEROLE only, as a hosted service gives one."""
    with throwaway_cluster("frph") as base:
        with connect(base, "admin") as superuser:
            superuser.execute(f"CREATE ROLE {HOSTED_ADMIN} LOGIN CREATEROLE NOSUPERUSER")
            superuser.execute(f"ALTER DATABASE {DBNAME} OWNER TO {HOSTED_ADMIN}")
        with connect(base, HOSTED_ADMIN) as admin:
            hosted.apply_hosted(admin, HOSTED_ENV)
        yield base
