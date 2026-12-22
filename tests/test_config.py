"""Startup configuration guards (SPEC section 12, AC-27)."""

from __future__ import annotations

import sys
from types import ModuleType

import pytest

from fairrent.config import Config, ConfigError, load_config

GEMINI_KEY = "AIza" + "FakeGeminiKey0123456789abcdefghijk"
ANTHROPIC_KEY = "sk-ant-" + "FakeAnthropicKey0123456789abcdefgh"
BASE = {"MODEL_NAME": "gemini-3.5-flash-lite", "GEMINI_API_KEY": GEMINI_KEY}


def problems(env: dict[str, str]) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load_config(env)
    return info.value.problems


def test_defaults_are_gemini_free_and_no_real_user_data() -> None:
    cfg = load_config(BASE)
    assert isinstance(cfg, Config)
    assert (cfg.provider, cfg.model, cfg.tier) == ("gemini", "gemini-3.5-flash-lite", "free")
    assert cfg.allow_real_user_data is False
    assert cfg.key_env_var == "GEMINI_API_KEY"


def test_model_name_is_required_with_no_default() -> None:
    errors = problems({"GEMINI_API_KEY": GEMINI_KEY})
    assert any("MODEL_NAME" in p for p in errors)
    assert problems({**BASE, "MODEL_NAME": "  "})


@pytest.mark.parametrize(
    "name",
    ["gemini-flash-lite-latest", "Gemini-LATEST", "has space", "semi;colon", "a/b", "$(x)", ""],
)
def test_model_name_must_be_pinned_and_clean(name: str) -> None:
    assert any("MODEL_NAME" in p for p in problems({**BASE, "MODEL_NAME": name}))


@pytest.mark.parametrize("name", ["gemini-3.5-flash-lite", "llama3.1:8b", "claude_x.y-1"])
def test_reasonable_model_names_pass(name: str) -> None:
    env = {"MODEL_PROVIDER": "ollama", "MODEL_NAME": name}
    assert load_config(env).model == name


def test_unknown_provider_is_refused() -> None:
    assert any("MODEL_PROVIDER" in p for p in problems({**BASE, "MODEL_PROVIDER": "openai"}))


@pytest.mark.parametrize(
    ("provider", "tier"),
    [("ollama", "free"), ("ollama", "paid"), ("anthropic", "free"), ("anthropic", "local"),
     ("gemini", "local"), ("gemini", "enterprise")],
)  # fmt: skip
def test_invalid_provider_tier_pairs_are_refused(provider: str, tier: str) -> None:
    env = {
        **BASE,
        "ANTHROPIC_API_KEY": ANTHROPIC_KEY,
        "MODEL_PROVIDER": provider,
        "MODEL_TIER": tier,
    }
    assert any("MODEL_TIER" in p for p in problems(env))


def test_per_provider_default_tiers() -> None:
    assert load_config({"MODEL_NAME": "m1", "MODEL_PROVIDER": "ollama"}).tier == "local"
    env = {"MODEL_NAME": "m1", "MODEL_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": ANTHROPIC_KEY}
    assert any("prices" in p for p in problems(env))  # its only tier is paid (AC-86)


def test_gemini_paid_needs_explicit_confirmation() -> None:
    paid = {**BASE, "MODEL_TIER": "paid"}
    assert any("GEMINI_PAID_CONFIRMED" in p for p in problems(paid))
    assert any(
        "GEMINI_PAID_CONFIRMED" in p for p in problems({**paid, "GEMINI_PAID_CONFIRMED": "false"})
    )
    confirmed = problems({**paid, "GEMINI_PAID_CONFIRMED": "true"})
    assert any("prices" in p for p in confirmed)
    assert not any("GEMINI_PAID_CONFIRMED" in p for p in confirmed)


def test_free_tier_with_real_user_data_is_refused() -> None:
    errors = problems({**BASE, "ALLOW_REAL_USER_DATA": "true"})
    assert any("free" in p and "ALLOW_REAL_USER_DATA" in p for p in errors)


def test_real_user_data_is_allowed_with_a_local_model() -> None:
    env = {"MODEL_NAME": "m1", "MODEL_PROVIDER": "ollama", "ALLOW_REAL_USER_DATA": "true"}
    assert load_config(env).allow_real_user_data is True


@pytest.mark.parametrize("value", ["yes", "True", "TRUE", "1", "0", "on", " true", "", "tru"])
def test_booleans_are_strict(value: str) -> None:
    assert any(
        "ALLOW_REAL_USER_DATA" in p for p in problems({**BASE, "ALLOW_REAL_USER_DATA": value})
    )
    paid = {**BASE, "MODEL_TIER": "paid", "GEMINI_PAID_CONFIRMED": value}
    assert any("GEMINI_PAID_CONFIRMED" in p for p in problems(paid))


def test_missing_key_names_the_variable_not_a_value() -> None:
    errors = problems({"MODEL_NAME": "gemini-3.5-flash-lite"})
    assert any("GEMINI_API_KEY" in p for p in errors)
    errors = problems({"MODEL_NAME": "m", "MODEL_PROVIDER": "anthropic"})
    assert any("ANTHROPIC_API_KEY" in p for p in errors)
    assert load_config({"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama"}).key_env_var is None


def test_blank_or_too_short_key_is_refused_without_echoing_it() -> None:
    assert any("GEMINI_API_KEY" in p for p in problems({**BASE, "GEMINI_API_KEY": "   "}))
    errors = problems({**BASE, "GEMINI_API_KEY": "abc123"})
    assert any("GEMINI_API_KEY" in p for p in errors)
    assert "abc123" not in " ".join(errors)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434",
        "http://127.0.0.1:11434",
        "http://[::1]:11434",
        "http://127.1.2.3:9",
    ],
)
def test_loopback_ollama_urls_pass(url: str) -> None:
    env = {"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": url}
    assert load_config(env).ollama_base_url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://10.0.0.5:11434",
        "http://example.com:11434",
        "http://localhost.evil.com",
        "ftp://localhost",
        "localhost",
        "",
    ],
)
def test_non_loopback_or_malformed_ollama_urls_are_refused(url: str) -> None:
    env = {"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": url}
    assert any("OLLAMA_BASE_URL" in p for p in problems(env))


def test_ollama_default_url_is_loopback() -> None:
    cfg = load_config({"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama"})
    assert cfg.ollama_base_url == "http://localhost:11434"


def test_conflicting_ollama_host_is_refused() -> None:
    base = {
        "MODEL_NAME": "m",
        "MODEL_PROVIDER": "ollama",
        "OLLAMA_BASE_URL": "http://localhost:11434",
    }
    assert any(
        "OLLAMA_HOST" in p for p in problems({**base, "OLLAMA_HOST": "evil.example.com:11434"})
    )
    assert any(
        "OLLAMA_HOST" in p for p in problems({**base, "OLLAMA_HOST": "http://10.1.1.1:11434"})
    )
    assert load_config({**base, "OLLAMA_HOST": "localhost:11434"}).provider == "ollama"


@pytest.mark.parametrize(
    "name",
    ["LANGCHAIN_TRACING_V2", "LANGSMITH_API_KEY", "LANGSMITH_TRACING"],
)
def test_tracing_variables_are_refused(name: str) -> None:
    errors = problems({**BASE, name: "true"})
    assert any(name in p for p in errors)


def test_langchain_global_debug_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ModuleType("langchain_core.globals")
    fake.get_debug = lambda: True  # type: ignore[attr-defined]
    fake.get_verbose = lambda: False  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langchain_core.globals", fake)
    assert any("debug" in p.lower() for p in problems(BASE))
    fake.get_debug = lambda: False  # type: ignore[attr-defined]
    fake.get_verbose = lambda: True  # type: ignore[attr-defined]
    assert any("verbose" in p.lower() for p in problems(BASE))
    fake.get_verbose = lambda: False  # type: ignore[attr-defined]
    assert load_config(BASE).provider == "gemini"


def test_every_problem_is_reported_at_once() -> None:
    errors = problems(
        {"MODEL_PROVIDER": "gemini", "MODEL_TIER": "paid", "ALLOW_REAL_USER_DATA": "maybe"}
    )
    text = " ".join(errors)
    for name in ("MODEL_NAME", "GEMINI_PAID_CONFIRMED", "ALLOW_REAL_USER_DATA", "GEMINI_API_KEY"):
        assert name in text


def test_no_secret_value_ever_appears_in_an_error_or_the_config() -> None:
    env = {
        **BASE,
        "MODEL_PROVIDER": "openai",
        "ANTHROPIC_API_KEY": ANTHROPIC_KEY,
        "LANGCHAIN_TRACING_V2": "true",
        "ALLOW_REAL_USER_DATA": "maybe",
    }
    with pytest.raises(ConfigError) as info:
        load_config(env)
    shown = str(info.value) + " ".join(info.value.problems) + repr(info.value)
    assert GEMINI_KEY not in shown and ANTHROPIC_KEY not in shown
    ok = load_config(BASE)
    assert GEMINI_KEY not in repr(ok) and GEMINI_KEY not in str(ok)


def test_config_is_immutable() -> None:
    cfg = load_config(BASE)
    with pytest.raises(AttributeError):
        cfg.tier = "paid"  # type: ignore[misc]


# ---- review follow-ups -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://user:pw@localhost:11434",
        "http://localhost:11434@evil.com",
        "http://evil.com\\@localhost:11434",
        "http://localhost:11434 ",
        "http://local\thost:11434",
    ],
)
def test_ollama_urls_with_userinfo_or_odd_characters_are_refused(url: str) -> None:
    env = {"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": url}
    assert any("OLLAMA_BASE_URL" in p for p in problems(env))
    assert "pw" not in " ".join(problems(env))


def test_ollama_url_is_normalised_for_the_backend() -> None:
    env = {"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": "http://LocalHost"}
    assert load_config(env).ollama_base_url == "http://localhost:11434"


@pytest.mark.parametrize("name", ["LANGFUSE_HOST", "LANGFUSE_BASE_URL"])
@pytest.mark.parametrize(
    "url",
    ["http://cloud.langfuse.com", "https://evil.example.com", "https://cloud.langfuse.com@evil.com",
     "cloud.langfuse.com", "https://u:p@cloud.langfuse.com", "https://cloud.langfuse.com\\@evil.com"],
)  # fmt: skip
def test_langfuse_host_must_be_https_cloud(name: str, url: str) -> None:
    assert any(name in p for p in problems({**BASE, name: url}))


def test_langfuse_cloud_hosts_pass_and_custom_needs_opt_in() -> None:
    assert load_config({**BASE, "LANGFUSE_HOST": "https://cloud.langfuse.com"})
    assert load_config({**BASE, "LANGFUSE_HOST": "https://us.cloud.langfuse.com"})
    custom = {**BASE, "LANGFUSE_HOST": "https://langfuse.internal.example"}
    assert problems(custom)
    assert load_config({**custom, "LANGFUSE_ALLOW_CUSTOM_HOST": "true"})
    assert problems({**custom, "LANGFUSE_ALLOW_CUSTOM_HOST": "yes"})
    assert problems({**custom, "LANGFUSE_HOST": "http://langfuse.internal.example",
                     "LANGFUSE_ALLOW_CUSTOM_HOST": "true"})  # fmt: skip
