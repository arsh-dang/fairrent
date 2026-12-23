"""Public mode's switch and startup checks (SPEC 15, AC-125, AC-126)."""

from __future__ import annotations

from pathlib import Path

import pytest

from fairrent import cli, dbconfig, envfile, public
from fairrent.config import ConfigError
from fairrent.redact import Redactor

SECRET = "not-a-real-value-" + "abcdefgh" * 4
GOOD = {
    "FAIRRENT_MODE": "public",
    "FAIRRENT_API_TOKEN": "t0ken-" + "abcdefgh" * 4,
    "FAIRRENT_API_PASSWORD": "api-password-123456",
    "FAIRRENT_TOOLS_PASSWORD": "tools-password-123456",
    "FAIRRENT_PURGE_PASSWORD": "purge-password-123456",
    "FAIRRENT_ADDRESS_SECRET": "address-secret-" + "0123456789abcdef" * 2,
}
FORBIDDEN = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "MODEL_PROVIDER",
    "MODEL_NAME",
    "FAIRRENT_LOADER_PASSWORD",
    "PGPASSWORD",
    "LANGSMITH_TRACING",
    "LANGCHAIN_API_KEY",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_PUBLIC_KEY",
    "LANGSMITH_TRACING_V2",
    "LANGSMITH_ENDPOINT",
    "LANGCHAIN_RUNS_ENDPOINTS",
    "LANGSMITH_OTEL_ENABLED",
)


# ---- AC-125 ----------------------------------------------------------------------------------


def test_unset_means_local() -> None:
    assert public.mode({}) == "local"
    assert public.mode({"FAIRRENT_MODE": "local"}) == "local"
    assert public.mode({"FAIRRENT_MODE": "public"}) == "public"


@pytest.mark.parametrize("value", ["", "Public", "PUBLIC", "prod", "public ", SECRET])
def test_any_other_mode_refuses_without_echoing_it(value: str) -> None:
    with pytest.raises(ConfigError) as caught:
        public.mode({"FAIRRENT_MODE": value})
    assert "FAIRRENT_MODE" in str(caught.value)
    assert SECRET not in str(caught.value)


# ---- AC-126 ----------------------------------------------------------------------------------


def test_good_settings_load_with_no_model() -> None:
    loaded = public.load_public(GOOD)
    assert loaded.config.key_env_var is None and loaded.config.provider == "none"
    assert loaded.config.timezone == "Australia/Sydney"
    assert loaded.token == GOOD["FAIRRENT_API_TOKEN"]
    assert GOOD["FAIRRENT_API_TOKEN"] not in repr(loaded)
    assert GOOD["FAIRRENT_ADDRESS_SECRET"] not in repr(loaded)


@pytest.mark.parametrize("name", FORBIDDEN)
def test_a_forbidden_setting_in_the_environment_refuses(name: str) -> None:
    with pytest.raises(ConfigError) as caught:
        public.load_public({**GOOD, name: SECRET})
    assert name in str(caught.value) and SECRET not in str(caught.value)


@pytest.mark.parametrize("name", FORBIDDEN)
def test_a_forbidden_setting_in_the_file_refuses(name: str) -> None:
    """Also the names the settings allowlist would silently drop."""
    with pytest.raises(ConfigError) as caught:
        public.load_public(GOOD, from_file={name: SECRET})
    assert name in str(caught.value) and SECRET not in str(caught.value)


def test_an_empty_key_still_refuses() -> None:
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        public.load_public({**GOOD, "GEMINI_API_KEY": ""})


def test_settings_are_never_taken_from_the_file() -> None:
    given = {k: v for k, v in GOOD.items() if k != "FAIRRENT_API_PASSWORD"}
    with pytest.raises(ConfigError, match="FAIRRENT_API_PASSWORD"):
        public.load_public(given, from_file={"FAIRRENT_API_PASSWORD": SECRET})


@pytest.mark.parametrize(
    "name",
    [
        "FAIRRENT_API_TOKEN",
        "FAIRRENT_API_PASSWORD",
        "FAIRRENT_TOOLS_PASSWORD",
        "FAIRRENT_PURGE_PASSWORD",
        "FAIRRENT_ADDRESS_SECRET",
    ],
)
def test_each_required_setting_is_named_when_missing(name: str) -> None:
    with pytest.raises(ConfigError, match=name):
        public.load_public({k: v for k, v in GOOD.items() if k != name})


def test_a_short_address_secret_refuses() -> None:
    with pytest.raises(ConfigError, match="FAIRRENT_ADDRESS_SECRET"):
        public.load_public({**GOOD, "FAIRRENT_ADDRESS_SECRET": "short"})


def written(directory: Path, text: str) -> None:
    path = directory / envfile.FILE_NAME
    path.write_text(text)
    path.chmod(0o600)


def test_the_file_contents_include_keys_the_allowlist_drops(tmp_path: Path) -> None:
    assert envfile.contents(tmp_path) == {}
    written(tmp_path, "GOOGLE_API_KEY=a\nANTHROPIC_API_KEY=b\n")
    assert set(envfile.contents(tmp_path)) == {"GOOGLE_API_KEY", "ANTHROPIC_API_KEY"}


# ---- the command ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("extra", "flags", "named"),
    [
        ({"GEMINI_API_KEY": SECRET}, [], "GEMINI_API_KEY"),
        ({}, ["--live"], "--live"),
        ({"FAIRRENT_MODE": "demo"}, [], "FAIRRENT_MODE"),
    ],
    ids=["model key", "live", "bad mode"],
)
def test_serve_refuses_and_exits_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    extra: dict[str, str],
    flags: list[str],
    named: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in (*public.FORBIDDEN, *GOOD):
        monkeypatch.delenv(name, raising=False)
    for name, value in {**GOOD, **extra}.items():
        monkeypatch.setenv(name, value)
    assert cli.main(["serve", *flags]) == 2
    printed = "".join(capsys.readouterr())
    assert named in printed and SECRET not in printed


@pytest.mark.parametrize("name", ["LANGSMITH_TRACING", "ANTHROPIC_LOG"])
def test_the_environment_cannot_hide_a_value_in_the_file(name: str) -> None:
    value = "debug" if name == "ANTHROPIC_LOG" else "true"
    with pytest.raises(ConfigError, match=name):
        public.load_public({**GOOD, name: ""}, from_file={name: value})


@pytest.mark.parametrize("name", ["FAIRRENT_PURGE_PASSWORD", "FAIRRENT_ADDRESS_SECRET"])
def test_the_new_secrets_are_scrubbed(name: str) -> None:
    value = "zq8-" + name.lower() + "-9f3k"
    assert value not in Redactor.from_env({name: value}).scrub(f"failed with {value}")


def test_a_short_purge_password_refuses() -> None:
    with pytest.raises(ConfigError, match="FAIRRENT_PURGE_PASSWORD"):
        public.load_public({**GOOD, "FAIRRENT_PURGE_PASSWORD": "x"})


def command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: dict[str, str], argv: list[str]
) -> int:
    monkeypatch.setattr(envfile, "_default_directory", lambda: tmp_path)
    for name in (*public.FORBIDDEN, *GOOD):
        monkeypatch.delenv(name, raising=False)
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    return cli.main(argv)


def test_serve_refuses_a_key_that_is_only_in_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    written(tmp_path, f"GOOGLE_API_KEY={SECRET}\n")
    assert command(tmp_path, monkeypatch, GOOD, ["serve"]) == 2
    printed = "".join(capsys.readouterr())
    assert "GOOGLE_API_KEY" in printed and SECRET not in printed


@pytest.mark.parametrize("value", ["public", "demo"])
def test_web_checks_the_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    assert command(tmp_path, monkeypatch, {"FAIRRENT_MODE": value}, ["web"]) == 2
    assert "FAIRRENT_MODE" in "".join(capsys.readouterr()) or value == "public"


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ({"FAIRRENT_DB_HOST": "ep-x-pooler.example.net"}, "pooler"),
        ({"FAIRRENT_DB_HOST": "db.example.net"}, "FAIRRENT_DB_SSLROOTCERT"),
    ],
)
def test_the_database_host_is_checked(extra: dict[str, str], named: str) -> None:
    with pytest.raises(ConfigError, match=named):
        public.load_public({**GOOD, **extra})


def test_a_remote_connection_names_its_root_certificate() -> None:
    env = {
        "FAIRRENT_DB_HOST": "db.example.net",
        "FAIRRENT_DB_SSLROOTCERT": "system",
        "FAIRRENT_TOOLS_PASSWORD": "tools-password-123456",
    }
    args = dbconfig.connection_args(env, role="r", credential_var="FAIRRENT_TOOLS_PASSWORD")
    assert (args["sslmode"], args["sslrootcert"]) == ("verify-full", "system")
    assert "FAIRRENT_DB_SSLROOTCERT" in dbconfig.TOOLS_ENV  # the data-tool child reads it too
