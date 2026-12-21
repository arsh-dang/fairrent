"""ABS boundary zips: exact URL, per-source size cap, pinned hash, zip allowlist (AC-73)."""

from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from fairrent.fetch import geozip, run
from fairrent.fetch.errors import FetchBlocked, FetchNetworkError, SourceConfigError
from fairrent.fetch.http import SafeClient
from fairrent.fetch.sources import MAX_SOURCE_BYTES, Source, load_sources
from fairrent.fetch.store import Store

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "https://www.abs.gov.au/statistics/standards/asgs/files/"
URL = PREFIX + "POA_2021_AUST_GDA2020_SHP.zip"
LICENCE_URL = "https://www.abs.gov.au/copyright"
MARKER = "provided under a Creative Commons Attribution 4.0 International licence"
STEM = "POA_2021_AUST_GDA2020"


def zip_bytes(names: tuple[str, ...] = (f"{STEM}.shp", f"{STEM}.dbf", f"{STEM}.shx")) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            archive.writestr(name, b"x" * 100)
    return buffer.getvalue()


def geo_source(**over: Any) -> Source:
    base: dict[str, Any] = {
        "name": "abs_poa_2021",
        "title": "POA",
        "page_url": PREFIX,
        "discovery": "fixed_url",
        "allowed_hosts": ("www.abs.gov.au",),
        "file_type": "shapefile_zip",
        "content_types": ("application/zip",),
        "update_frequency": "five-yearly",
        "licence": "CC BY 4.0",
        "attribution": "Source: Australian Bureau of Statistics",
        "licence_url": LICENCE_URL,
        "licence_marker": MARKER,
        "file_url": URL,
        "url_prefix": PREFIX,
        "edition": "2021-07",
        "expected_bytes": 1000,
        "max_bytes": 1500,
        "zip_stem": STEM,
        "verified_by_user": "2026-12-21",
    }
    base.update(over)
    return Source(**base)


def world(router: respx.MockRouter, body: bytes, licence: str = f"It is {MARKER}.") -> None:
    router.get(LICENCE_URL).respond(200, text=licence, headers={"content-type": "text/html"})
    router.get(URL).respond(200, content=body, headers={"content-type": "application/zip"})


def fetch(source: Source, store: Store) -> run.Result:
    (result,) = run.fetch_sources({source.name: source}, store, today=date(2026, 12, 22))
    return result


# ---- config ----------------------------------------------------------------------------------


def test_the_entries_the_real_abs_zips_contain_are_allowed() -> None:
    names = ["dbf", "prj", "CPG", "sbn", "sbx", "shp", "shp.xml", "shx", "xml"]
    assert all(geozip.ENTRY_RE.fullmatch(f"POA_2021_AUST_GDA2020.{n}") for n in names)
    assert not geozip.ENTRY_RE.fullmatch("POA_2021_AUST_GDA2020.exe")


def test_the_real_abs_sources_are_exact_capped_and_under_the_ceiling() -> None:
    sources = load_sources(ROOT / "config" / "sources.toml")
    for name, size in (("abs_poa_2021", 55_939_167), ("abs_sal_2021", 104_064_114)):
        source = sources[name]
        assert source.discovery == "fixed_url" and source.allowed_hosts == ("www.abs.gov.au",)
        assert source.expected_bytes == size and source.max_bytes == size * 3 // 2
        assert source.max_bytes <= MAX_SOURCE_BYTES
        assert source.file_url.startswith(source.url_prefix)
    assert sources["nsw_bonds"].max_bytes == 0  # NSW keeps the default 50 MB cap


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "sources.toml"
    path.write_text(body, encoding="utf-8")
    return path


def source_toml(**over: str) -> str:
    real = (ROOT / "config" / "sources.toml").read_text(encoding="utf-8")
    block = real[real.index("[abs_poa_2021]") : real.index("[abs_sal_2021]")]
    for key, value in over.items():
        lines = [
            f"{key} = {value}" if line.startswith(f"{key} =") else line
            for line in block.splitlines()
        ]
        block = "\n".join(lines) + "\n"
    return block


@pytest.mark.parametrize(
    "over",
    [
        {"expected_bytes": "800000000"},  # 1.5x is over 1 GiB
        {"expected_bytes": "0"},
        {"expected_bytes": "true"},
        {"expected_sha256": '"XYZ"'},
        {"edition": '"21-07"'},
        {"file_url": '"https://www.abs.gov.au/elsewhere/POA.zip"'},  # not under the prefix
        {"file_url": '"http://www.abs.gov.au/x.zip"'},
        {"allowed_hosts": '["example.org"]'},
        {"file_type": '"xlsx"'},
    ],
)
def test_bad_fixed_url_config_is_refused(tmp_path: Path, over: dict[str, str]) -> None:
    with pytest.raises(SourceConfigError):
        load_sources(write(tmp_path, source_toml(**over)))


def test_a_size_cap_is_refused_on_a_page_link_source(tmp_path: Path) -> None:
    real = (ROOT / "config" / "sources.toml").read_text(encoding="utf-8")
    block = real[real.index("[nsw_bonds]") : real.index("[vic_moving_annual]")]
    with pytest.raises(SourceConfigError):
        load_sources(write(tmp_path, block + "expected_bytes = 100\n"))


# ---- size probe ------------------------------------------------------------------------------


def test_head_gives_the_size_without_a_download() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.head(URL).respond(200, headers={"content-length": "1234"})
        assert SafeClient(("www.abs.gov.au",)).head_size(URL) == 1234
        assert [c.request.method for c in router.calls] == ["HEAD"]


def test_a_missing_length_falls_back_to_a_one_byte_range_read() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.head(URL).respond(200, headers={"accept-ranges": "bytes"})
        router.get(URL).respond(206, content=b"P", headers={"content-range": "bytes 0-0/987654"})
        assert SafeClient(("www.abs.gov.au",)).head_size(URL) == 987654
        get = [c for c in router.calls if c.request.method == "GET"][0]
        assert get.request.headers["range"] == "bytes=0-0"


def test_no_length_and_no_ranges_is_none_and_hostile_values_are_ignored() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.head(URL).respond(200, headers={"content-length": "12 34"})
        assert SafeClient(("www.abs.gov.au",)).head_size(URL) is None


def test_the_size_probe_obeys_the_host_allowlist_and_errors() -> None:
    client = SafeClient(("www.abs.gov.au",))
    with pytest.raises(FetchBlocked):
        client.head_size("https://evil.example/x.zip")
    with respx.mock(assert_all_called=False) as router:
        router.head(URL).mock(side_effect=httpx.ConnectError("x"))
        with pytest.raises(FetchNetworkError):
            client.head_size(URL)


# ---- zip rules -------------------------------------------------------------------------------


def write_zip(tmp_path: Path, body: bytes) -> Path:
    path = tmp_path / "f.zip"
    path.write_bytes(body)
    return path


def kinds(path: Path, source: Source, sha: str = "") -> list[str]:
    return [f.kind for f in geozip.findings(path, source, sha)]


def test_a_pinned_matching_file_with_expected_entries_has_no_findings(tmp_path: Path) -> None:
    body = zip_bytes()
    sha = hashlib.sha256(body).hexdigest()
    assert kinds(write_zip(tmp_path, body), geo_source(expected_sha256=sha), sha) == []


def test_an_unpinned_file_is_held_in_learning_mode(tmp_path: Path) -> None:
    body = zip_bytes()
    assert kinds(write_zip(tmp_path, body), geo_source(), "a" * 64) == ["learning"]


def test_a_different_hash_is_held_for_review(tmp_path: Path) -> None:
    body = zip_bytes()
    found = kinds(write_zip(tmp_path, body), geo_source(expected_sha256="b" * 64), "a" * 64)
    assert found == ["sha256"]


@pytest.mark.parametrize(
    "names",
    [
        (f"{STEM}.shp", f"{STEM}.dbf", "../evil.shp"),
        (f"{STEM}.shp", f"{STEM}.dbf", "sub/other.dbf"),
        (f"{STEM}.shp", f"{STEM}.dbf", "run.sh"),
        (f"{STEM}.shp", f"{STEM}.dbf", "readme.exe"),
        (f"{STEM}.shp", f"{STEM}.dbf", "/abs.shp"),
        ("OTHER_STEM.shp", "OTHER_STEM.dbf"),  # not this source's stem
        (f"{STEM}.shp",),  # no dbf
        (f"{STEM}.shp", f"{STEM}.dbf", f"{STEM}.dbf"),  # duplicate
    ],
)
def test_unexpected_entries_hold_the_file(tmp_path: Path, names: tuple[str, ...]) -> None:
    sha = "a" * 64
    path = write_zip(tmp_path, zip_bytes(names))
    assert kinds(path, geo_source(expected_sha256=sha), sha) != []


def test_too_many_entries_and_a_zip_bomb_are_held(tmp_path: Path) -> None:
    sha = "a" * 64
    many = tuple(f"{STEM}{i}.shx" for i in range(20))
    assert "zip_entries" in kinds(
        write_zip(tmp_path, zip_bytes((f"{STEM}.shp", f"{STEM}.dbf", *many))),
        geo_source(expected_sha256=sha),
        sha,
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{STEM}.shp", b"\0" * 5_000_000)
        archive.writestr(f"{STEM}.dbf", b"x")
    assert "zip_ratio" in kinds(
        write_zip(tmp_path, buffer.getvalue()), geo_source(expected_sha256=sha), sha
    )


def test_a_non_zip_is_a_clean_error(tmp_path: Path) -> None:
    with pytest.raises(Exception) as caught:
        geozip.summarise(write_zip(tmp_path, b"not a zip"))
    assert "zip" in str(caught.value)


# ---- the pipeline ----------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


def test_the_first_download_is_held_with_its_hash_and_a_pinned_one_is_accepted(
    store: Store,
) -> None:
    body = zip_bytes()
    sha = hashlib.sha256(body).hexdigest()
    with respx.mock(assert_all_called=False) as router:
        world(router, body)
        held = fetch(geo_source(), store)
    assert held.status == "quarantined" and held.exit_code == run.EXIT_QUARANTINED
    report = store.drift_path("abs_poa_2021", date(2026, 12, 22)).read_text()
    assert sha in report
    assert store.quarantine_file("abs_poa_2021", "2021-07").suffix == ".zip"
    with respx.mock(assert_all_called=False) as router:
        world(router, body)
        done = fetch(geo_source(expected_sha256=sha), store)
    assert done.status == "fetched" and done.exit_code == 0
    assert store.raw_file("abs_poa_2021", "2021-07").read_bytes() == body


def test_a_changed_file_is_held_not_loaded(store: Store) -> None:
    body = zip_bytes()
    sha = hashlib.sha256(body).hexdigest()
    with respx.mock(assert_all_called=False) as router:
        world(router, body)
        assert fetch(geo_source(expected_sha256=sha), store).status == "fetched"
    with respx.mock(assert_all_called=False) as router:
        world(router, zip_bytes((f"{STEM}.shp", f"{STEM}.dbf", f"{STEM}.prj")))
        changed = fetch(geo_source(expected_sha256=sha), store)
    assert changed.status == "quarantined"


def test_the_per_source_cap_is_enforced_while_streaming(store: Store) -> None:
    big = zip_bytes() + b"\0" * 5000  # over max_bytes 1500
    with respx.mock(assert_all_called=False) as router:
        world(router, big)
        result = fetch(geo_source(), store)
    assert result.status == "error" and result.exit_code == 4
    assert not store.raw_file("abs_poa_2021", "2021-07").exists()


def test_a_missing_licence_marker_refuses_the_source(store: Store) -> None:
    with respx.mock(assert_all_called=False) as router:
        world(router, zip_bytes(), licence="All rights reserved.")
        result = fetch(geo_source(), store)
    assert result.status == "error" and result.exit_code == 6


def test_a_redirect_off_the_allowlist_is_refused(store: Store) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(LICENCE_URL).respond(200, text=MARKER, headers={"content-type": "text/html"})
        router.get(URL).respond(302, headers={"location": "https://evil.example/x.zip"})
        result = fetch(geo_source(), store)
    assert result.status == "error" and result.exit_code == 4


# ---- reload (AC-76) ---------------------------------------------------------------------------


def reload_once(source: Source, store: Store, loaders: dict[str, Any]) -> list[run.Result]:
    return run.fetch_sources(
        {source.name: source},
        store,
        today=date(2026, 12, 23),
        load=True,
        loaders=loaders,
        reload=True,
    )


def accepted_world(store: Store) -> tuple[Source, bytes]:
    body = zip_bytes()
    source = geo_source(expected_sha256=hashlib.sha256(body).hexdigest())
    with respx.mock(assert_all_called=False) as router:
        world(router, body)
        assert fetch(source, store).status == "fetched"
    return source, body


def test_reload_runs_the_loader_again_with_no_network_and_marks_the_manifest(store: Store) -> None:
    source, _ = accepted_world(store)
    calls: list[Path] = []

    def loader(src: Source, path: Path) -> dict[str, int]:
        calls.append(path)
        return {"features": 1}

    with respx.mock(assert_all_called=False) as router:  # any request would fail the test
        first = reload_once(source, store, {source.name: loader})
        second = reload_once(source, store, {source.name: loader})  # safe to repeat
        assert router.calls.call_count == 0
    assert [r.status for r in first + second] == ["loaded", "loaded"]
    assert calls == [store.raw_file(source.name, "2021-07")] * 2
    loaded = [e for e in store.read_manifest() if e["status"] == "loaded"]
    assert len(loaded) == 2 and all(e["reload"] is True for e in loaded)


def test_reload_refuses_a_changed_or_missing_file_and_loads_nothing(store: Store) -> None:
    source, _ = accepted_world(store)
    raw = store.raw_file(source.name, "2021-07")
    called: list[int] = []
    loaders = {source.name: lambda s, p: called.append(1)}
    raw.chmod(0o600)
    raw.write_bytes(raw.read_bytes() + b"x")
    (bad,) = reload_once(source, store, loaders)
    assert bad.status == "error" and "manifest" in bad.message
    raw.unlink()
    (gone,) = reload_once(source, store, loaders)
    assert gone.status == "error" and called == []


def test_reload_with_no_loader_or_nothing_accepted_is_reported(store: Store) -> None:
    source = geo_source()
    assert reload_once(source, store, {})[0].message == "nothing to reload"
    source, _ = accepted_world(store)
    (result,) = reload_once(source, store, {})
    assert result.exit_code == run.EXIT_NO_ADAPTER


def test_reload_failure_stops_and_does_not_mark_loaded(store: Store) -> None:
    source, _ = accepted_world(store)

    def boom(src: Source, path: Path) -> None:
        raise RuntimeError("x")

    (result,) = reload_once(source, store, {source.name: boom})
    assert result.exit_code == run.EXIT_LOADER_FAILED
    assert not [e for e in store.read_manifest() if e["status"] == "loaded"]


def test_reload_goes_oldest_first_stops_at_the_first_failure_and_skips_held_periods(
    store: Store,
) -> None:
    source, body = accepted_world(store)
    now = "2026-12-23T00:00:00+00:00"
    sha = hashlib.sha256(body).hexdigest()
    for period in ("2021-09", "2021-08"):  # added out of order
        raw = store.raw_file(source.name, period)
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(body)
        store.append_manifest(
            {"source": source.name, "period": period, "sha256": sha, "status": "fetched",
             "fetched_at": now, "url": URL, "bytes": len(body), "rows": 0, "licence": "CC BY 4.0"}
        )  # fmt: skip
    store.append_manifest(
        {"source": source.name, "period": "2021-10", "sha256": sha, "status": "quarantined",
         "fetched_at": now, "url": URL, "bytes": len(body), "rows": 0, "licence": "CC BY 4.0"}
    )  # fmt: skip
    seen: list[str] = []

    def loader(src: Source, path: Path) -> dict[str, int]:
        seen.append(path.parent.name)
        return {"features": 1}

    results = reload_once(source, store, {source.name: loader})
    assert seen == ["2021-07", "2021-08", "2021-09"]  # oldest first; the quarantined one is left
    assert all(r.status == "loaded" for r in results)
    for entry in store.read_manifest():
        if entry.get("reload"):
            assert "load" in entry and entry["load"] == {"features": 1}

    def boom(src: Source, path: Path) -> None:
        seen.append(path.parent.name)
        raise RuntimeError("x")

    seen.clear()
    failed = reload_once(source, store, {source.name: boom})
    assert seen == ["2021-07"] and len(failed) == 1  # stopped at the first failure


def test_reload_skips_a_disabled_or_manual_source(store: Store) -> None:
    for over in ({"enabled": False}, {"mode": "manual"}):
        (result,) = reload_once(geo_source(**over), store, {})
        assert result.status == "skipped" and result.exit_code == 0


def test_reload_flag_rules_on_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from fairrent import cli

    base = ["fetch", "--config", str(ROOT / "config" / "sources.toml"), "--data-dir", str(tmp_path)]
    assert cli.main([*base, "--reload"]) == run.EXIT_USAGE  # needs --source
    assert cli.main([*base, "--source", "abs_poa_2021", "--reload", "--backfill", "2"]) == (
        run.EXIT_USAGE
    )
    assert cli.main([*base, "--source", "nope", "--reload"]) == 2  # unknown source
    assert "--reload" in capsys.readouterr().err
