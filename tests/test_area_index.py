"""The list of areas public mode matches against (SPEC 15, AC-129). Throwaway Postgres."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from fairrent import db
from fairrent.adapters import nsw_bond as adapter
from fairrent.adapters.errors import AdapterError
from fairrent.areanames import name_key
from pgsupport import connect
from test_mcp_tools import add, env_for


def suburb(
    socket_dir: Path, code: str, name: str, postcode: str, *, share: float = 1.0, main: bool = True
) -> None:
    with connect(socket_dir, "fairrent_loader") as conn:
        conn.execute(
            "INSERT INTO rent.suburb_postcode (state, suburb_code, suburb_name, name_key, "
            "postcode, area_m2, share, is_primary, source_edition) "
            "VALUES ('NSW', %s, %s, %s, %s, 5000, %s, %s, '2021')",
            (code, name, name_key(name), postcode, share, main),
        )


@pytest.fixture
def index(clean: Path) -> Iterator[adapter.AreaIndex]:
    add(clean, [500], postcode="2300")
    add(clean, [600], postcode="2060")
    suburb(clean, "10001", "Newcastle (NSW)", "2300")
    suburb(clean, "10002", "Nowhere Flat", "2999")  # a known suburb with no leases
    suburb(clean, "10003", "Twin", "2300")
    suburb(clean, "10004", "Twin", "2060")
    with closing(db.tools_connector(env_for(clean))()) as conn:
        yield adapter.load_area_index(conn)


@pytest.mark.parametrize(
    ("typed", "kept"),
    [("2300", "2300"), (" 2060 ", "2060"), ("newcastle", "Newcastle"), ("NEWCASTLE", "Newcastle")],
)
def test_a_covered_area_is_kept_as_the_list_spells_it(
    index: adapter.AreaIndex, typed: str, kept: str
) -> None:
    assert index.match(typed) == kept


@pytest.mark.parametrize(
    ("typed", "code"),
    [
        ("2999", "OUT_OF_COVERAGE"),  # an NSW postcode with no leases
        ("3000", "OUT_OF_COVERAGE"),
        ("Nowhere Flat", "OUT_OF_COVERAGE"),
        ("Atlantis", "OUT_OF_COVERAGE"),
        ("call me on 0400 000 000", "OUT_OF_COVERAGE"),
        ("Twin", "AMBIGUOUS_AREA"),
    ],
)
def test_anything_else_is_refused_without_echoing_it(
    index: adapter.AreaIndex, typed: str, code: str
) -> None:
    with pytest.raises(AdapterError) as caught:
        index.match(typed)
    assert caught.value.code == code and typed not in caught.value.message


def test_the_data_tool_resolves_what_was_kept_the_same_way(
    index: adapter.AreaIndex, clean: Path
) -> None:
    kept = index.match("newcastle")
    with closing(db.tools_connector(env_for(clean))()) as conn:
        target: Any = adapter.resolve_target(conn, kept, None)
    assert target.postcode == "2300"
