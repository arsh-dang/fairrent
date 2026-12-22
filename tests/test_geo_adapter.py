"""Suburb names, pooling and nearby areas from the geography tables (AC-55, AC-75). No network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from fairrent import db
from fairrent.adapters import nsw_bond as adapter
from fairrent.mcp import server as mcp_server
from pgsupport import connect
from test_mcp_tools import add, call, env_for, error_code

EDITION = "2021-07"


def suburb(
    socket_dir: Path,
    code: str,
    name: str,
    parts: list[tuple[str, float]],
    state: str = "NSW",
    key: str | None = None,
    area: float | None = None,
) -> None:
    """`area` is the overlap with each postcode, m2; by default it follows the share."""
    from fairrent.areanames import name_key

    best = max(parts, key=lambda p: p[1])[0]
    with connect(socket_dir, "fairrent_loader") as conn:
        for postcode, share in parts:
            conn.execute(
                "INSERT INTO rent.suburb_postcode (state, suburb_code, suburb_name, name_key, "
                "postcode, area_m2, share, is_primary, source_edition) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (state, code, name, key or name_key(name), postcode, area or 1e6 * share, share,
                 postcode == best, EDITION),
            )  # fmt: skip


def border(socket_dir: Path, a: str, b: str, metres: float) -> None:
    with connect(socket_dir, "fairrent_loader") as conn:
        for left, right in ((a, b), (b, a)):
            conn.execute(
                "INSERT INTO rent.postcode_adjacency (state, postcode, neighbour, shared_border_m, "
                "source_edition) VALUES ('NSW', %s, %s, %s, %s)",
                (left, right, metres, EDITION),
            )


@pytest.fixture
def server(clean: Path) -> Any:
    return mcp_server.build_server(db.tools_connector(env_for(clean)))


# ---- suburb names ----------------------------------------------------------------------------


def test_a_suburb_name_resolves_to_its_primary_postcode(clean: Path, server: Any) -> None:
    suburb(clean, "10001", "Newcastle", [("2300", 1.0)])
    add(clean, [500] * 10, postcode="2300")
    r = call(server, "rent_stats", area="  NEWCASTLE ", bedrooms=3, dwelling_type="house")
    assert r["area"]["name"] == "Newcastle" and r["area"]["kind"] == "suburb"
    assert r["area"]["postcode"] == "2300" and r["area"]["granularity"] == "postcode"
    assert r["n"] == 10 and r["basis"] == "record"
    assert not any("spans" in n for n in r.get("notes", []))


def test_a_suburb_in_several_postcodes_uses_the_largest_and_names_the_rest(
    clean: Path, server: Any
) -> None:
    suburb(clean, "10002", "Wallsend", [("2287", 0.62), ("2298", 0.35), ("2299", 0.003)])
    add(clean, [500] * 10, postcode="2287")
    add(clean, [900] * 10, postcode="2298")
    r = call(server, "compare_rent", asking=500, area="wallsend", bedrooms=3, dwelling_type="house")
    assert r["area"]["postcode"] == "2287" and r["median_weekly_aud"] == 500
    note = next(n for n in r["notes"] if "Wallsend" in n)
    assert "2287" in note and "62%" in note and "2298" in note and "35%" in note
    assert "2299" in note and "under 1%" in note
    assert "$" not in note and "n<" not in note


def test_the_state_suffix_is_ignored_and_a_victorian_namesake_is_noted(
    clean: Path, server: Any
) -> None:
    suburb(clean, "10003", "Hamilton (NSW)", [("2303", 1.0)])
    suburb(clean, "20003", "Hamilton (Vic.)", [("3300", 1.0)], state="VIC")
    add(clean, [500] * 10, postcode="2303")
    r = call(server, "rent_stats", area="Hamilton", bedrooms=3, dwelling_type="house")
    assert r["area"]["postcode"] == "2303"
    assert any("Victoria" in n and "not covered" in n for n in r["notes"])
    same = call(server, "rent_stats", area="hamilton (nsw)", bedrooms=3, dwelling_type="house")
    assert same["area"]["postcode"] == "2303"


def test_a_victorian_only_name_is_out_of_coverage(clean: Path, server: Any) -> None:
    suburb(clean, "20004", "Geelong", [("3220", 1.0)], state="VIC")
    add(clean, [500] * 10)
    r = call(server, "rent_stats", area="Geelong", bedrooms=3, dwelling_type="house")
    assert error_code(r) == "OUT_OF_COVERAGE" and "Victoria" in r["error"]["message"]
    vic = call(server, "rent_stats", area="Geelong", state="VIC", bedrooms=3, dwelling_type="house")
    assert error_code(vic) == "OUT_OF_COVERAGE"


def test_an_unknown_name_is_out_of_coverage_without_echoing_it(clean: Path, server: Any) -> None:
    add(clean, [500] * 10)
    r = call(server, "rent_stats", area="Atlantis", bedrooms=3, dwelling_type="house")
    assert error_code(r) == "OUT_OF_COVERAGE" and "Atlantis" not in str(r)


def test_two_nsw_suburbs_with_one_name_are_ambiguous(clean: Path, server: Any) -> None:
    suburb(clean, "10005", "Bellevue (North)", [("2300", 1.0)], key="bellevue")
    suburb(clean, "10006", "Bellevue (South)", [("2304", 1.0)], key="bellevue")
    add(clean, [500] * 10)
    r = call(server, "rent_stats", area="Bellevue", bedrooms=3, dwelling_type="house")
    assert error_code(r) == "AMBIGUOUS_AREA"
    assert sorted(r["error"]["candidates"]) == ["Bellevue (North)", "Bellevue (South)"]


def test_a_suburb_whose_postcode_has_no_data_is_out_of_coverage(clean: Path, server: Any) -> None:
    suburb(clean, "10007", "Nodata", [("2999", 1.0)])
    add(clean, [500] * 10, postcode="2300")
    r = call(server, "rent_stats", area="Nodata", bedrooms=3, dwelling_type="house")
    assert error_code(r) == "OUT_OF_COVERAGE"


def test_a_postcode_still_works_and_a_wrong_input_is_refused(clean: Path, server: Any) -> None:
    add(clean, [500] * 10)
    assert call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")["n"] == 10
    for bad in ("", "x" * 101, "bad\x07name", "' OR 1=1 --"):
        r = call(server, "rent_stats", area=bad, bedrooms=3, dwelling_type="house")
        assert "error" in r and error_code(r) in {"INVALID_INPUT", "OUT_OF_COVERAGE"}


# ---- nearby ----------------------------------------------------------------------------------


def test_nearby_lists_adjacent_postcodes_with_data_longest_border_first(
    clean: Path, server: Any
) -> None:
    for a, b, m in (("2300", "2302", 2000), ("2300", "2291", 1600), ("2300", "2293", 100),
                    ("2300", "2290", 900), ("2300", "2999", 5000)):  # fmt: skip
        border(clean, a, b, m)
    for pc in ("2300", "2302", "2291", "2293", "2290"):
        add(clean, [500] * 3, postcode=pc)  # 2999 has no data: left out
    r = call(server, "nearby_areas", area="2300", max_results=3)
    assert [n["area"] for n in r["nearby"]] == ["2302", "2291", "2290"]
    assert all(n["relation"] == "adjacent" and n["basis"] == "record" for n in r["nearby"])
    assert "reason" not in r
    assert [n["area"] for n in call(server, "nearby_areas", area="2300")["nearby"]][:2] == [
        "2302",
        "2291",
    ]


def test_nearby_accepts_a_suburb_name(clean: Path, server: Any) -> None:
    suburb(clean, "10001", "Newcastle", [("2300", 1.0)])
    border(clean, "2300", "2302", 2000)
    add(clean, [500] * 3, postcode="2300")
    add(clean, [500] * 3, postcode="2302")
    r = call(server, "nearby_areas", area="Newcastle")
    assert [n["area"] for n in r["nearby"]] == ["2302"]
    assert r["area"]["name"] == "Newcastle"


def test_nearby_with_no_adjacent_data_says_why(clean: Path, server: Any) -> None:
    border(clean, "2300", "2999", 2000)
    add(clean, [500] * 3, postcode="2300")
    r = call(server, "nearby_areas", area="2300")
    assert r["nearby"] == [] and r["reason"] == "no_adjacency_data"


# ---- pooling ---------------------------------------------------------------------------------


def pooled_world(clean: Path) -> None:
    for a, b, m in (("2300", "2302", 2000), ("2300", "2291", 1600), ("2300", "2290", 900),
                    ("2300", "2293", 100)):  # fmt: skip
        border(clean, a, b, m)
    add(clean, [500] * 6, postcode="2300")  # home: 6
    add(clean, [600] * 3, postcode="2302")
    add(clean, [700] * 3, postcode="2291")
    add(clean, [800] * 3, postcode="2290")  # fourth neighbour (2293) is not used: up to 3
    add(clean, [900] * 3, postcode="2293")


def test_pooling_adds_up_to_three_neighbours_and_reports_the_group(
    clean: Path, server: Any
) -> None:
    pooled_world(clean)
    r = call(
        server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", pool_adjacent=True
    )
    assert r["n"] == 15  # 6 home + 3 + 3 + 3
    assert r["matched"]["pooled"] is True
    assert r["matched"]["pooled_members"] == ["2302", "2291", "2290"]
    assert r["matched"]["home_share_pct"] == 40
    assert r["area"]["granularity"] == "suburb_group"
    assert r["area"]["members"] == ["2300", "2302", "2291", "2290"]
    assert not any("could not be pooled" in n for n in r.get("notes", []))
    unpooled = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert unpooled["n"] == 6 and unpooled["matched"]["pooled"] is False


def test_pooling_matches_independent_maths_and_keeps_the_basis_rules(
    clean: Path, server: Any
) -> None:
    pooled_world(clean)
    r = call(
        server,
        "compare_rent",
        asking=650,
        area="2300",
        bedrooms=3,
        dwelling_type="house",
        pool_adjacent=True,
    )
    values = sorted([500] * 6 + [600] * 3 + [700] * 3 + [800] * 3)
    assert r["median_weekly_aud"] == 600 and r["n"] == len(values) and r["basis"] == "record"
    assert r["low_sample"] is True and r["band"] is None  # 15 < 20: no verdict from a pool either


def test_pooled_data_never_mixes_bedrooms_or_types(clean: Path, server: Any) -> None:
    pooled_world(clean)
    add(clean, [999] * 4, postcode="2302", bedrooms=2)
    add(clean, [999] * 4, postcode="2302", dwelling="unit")
    r = call(
        server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", pool_adjacent=True
    )
    assert r["n"] == 15 and r["max"] == 800


def test_a_neighbour_with_no_matching_leases_is_not_a_member(clean: Path, server: Any) -> None:
    pooled_world(clean)
    border(clean, "2300", "2305", 5000)  # longest border, but only 2-bedroom data
    add(clean, [700] * 5, postcode="2305", bedrooms=2)
    r = call(
        server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", pool_adjacent=True
    )
    assert "2305" not in r["matched"]["pooled_members"]


def test_pooling_with_no_neighbour_data_stays_unpooled_and_says_so(
    clean: Path, server: Any
) -> None:
    border(clean, "2300", "2999", 2000)
    add(clean, [500] * 5, postcode="2300")
    r = call(
        server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", pool_adjacent=True
    )
    assert r["n"] == 5 and r["matched"]["pooled"] is False
    assert any("could not be pooled" in n and "no neighbouring" in n for n in r["notes"])
    assert "pooled_members" not in r["matched"]


def test_the_adapter_has_no_adjacency_argument_or_file() -> None:
    assert not hasattr(adapter, "ADJACENCY_FILE") and not hasattr(adapter, "_load_adjacency")
    assert not (Path(adapter.__file__).parent / "data" / "nsw_postcode_adjacency.json").exists()


def test_nearby_names_the_suburbs_that_cover_most_of_each_postcode(
    clean: Path, server: Any
) -> None:
    border(clean, "2300", "2291", 1600)
    add(clean, [500] * 3, postcode="2300")
    add(clean, [500] * 3, postcode="2291")
    # ranked by the area each covers in the postcode, not by how much of the suburb that is:
    # share is of the suburb's own area, area_m2 is the overlap itself
    suburb(clean, "20001", "Small Corner", [("2291", 1.0)], area=2_000)
    suburb(clean, "20002", "Merewether (NSW)", [("2291", 0.2)], area=900_000)
    suburb(clean, "20003", "The Junction", [("2291", 0.9)], area=500_000)
    suburb(clean, "20004", "<b>Odd</b>", [("2291", 0.8)], area=800_000)  # not a name: left out
    (item,) = call(server, "nearby_areas", area="2300")["nearby"]
    assert item["suburbs"] == ["Merewether", "The Junction"] and item["more_suburbs"] is True


def test_a_postcode_with_no_suburb_keeps_just_its_number(clean: Path, server: Any) -> None:
    border(clean, "2300", "2291", 1600)
    add(clean, [500] * 3, postcode="2300")
    add(clean, [500] * 3, postcode="2291")
    (item,) = call(server, "nearby_areas", area="2300")["nearby"]
    assert "suburbs" not in item and "more_suburbs" not in item
