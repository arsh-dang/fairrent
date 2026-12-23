"""What the container does to keep the passwords in one process from another (ADR-0025)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

from fairrent import hardening

ROOT = Path(__file__).resolve().parent.parent


class Libc:
    def __init__(self, answer: int = 0) -> None:
        self.answer, self.calls = answer, []  # type: int, list[tuple[Any, ...]]

    def prctl(self, *args: Any) -> int:
        self.calls.append(args)
        return self.answer


def test_on_linux_the_process_is_made_unreadable_to_others_of_its_user() -> None:
    libc = Libc()
    hardening.make_undumpable("linux", libc)
    assert libc.calls == [(4, 0, 0, 0, 0)]  # PR_SET_DUMPABLE, 0


def test_elsewhere_it_does_nothing() -> None:
    libc = Libc()
    hardening.make_undumpable("darwin", libc)
    assert libc.calls == []


def test_a_refusal_stops_the_start() -> None:
    with pytest.raises(OSError, match="dumpable"):
        hardening.make_undumpable("linux", Libc(-1))


@pytest.mark.parametrize("name", ["supervise.py", "public_api.py", "mcp/server.py"])
def test_every_process_that_holds_a_password_does_it(name: str) -> None:
    assert "hardening.make_undumpable()" in (ROOT / "src/fairrent" / name).read_text()


def test_every_base_image_is_pinned_by_digest() -> None:
    lines = (ROOT / "Dockerfile").read_text().splitlines()
    images = [line.split()[1] for line in lines if line.startswith("FROM ")]
    assert len(images) == 4
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images)
    script = (ROOT / "scripts/load_test.py").read_text()
    assert re.search(r'"postgres:18@sha256:[0-9a-f]{64}"', script)


def test_the_build_backend_comes_from_the_lock_file() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert any(d.startswith("hatchling==") for d in project["dependency-groups"]["build"])
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "--no-editable --group build --no-build-isolation" in dockerfile


def test_the_image_names_a_root_certificate_file_that_libpq_can_read() -> None:
    # psycopg's bundled OpenSSL does not read Debian's store, so `system` fails in this image
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "FAIRRENT_DB_SSLROOTCERT=/etc/ssl/certs/ca-certificates.crt" in dockerfile


def test_the_data_tools_protect_themselves_before_the_slow_imports() -> None:
    # they start afresh for each run; until the call, the web server's user could read them
    source = (ROOT / "src/fairrent/mcp/server.py").read_text()
    assert source.index("hardening.make_undumpable()") < source.index("from fastmcp")
