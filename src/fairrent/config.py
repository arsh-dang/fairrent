"""Startup configuration guards (SPEC section 12, ADR-0007, AC-27).

`load_config(env)` validates everything and reports every problem at once. It runs at startup and
again at the start of each run. It never echoes a value from the environment (a mis-pasted key
could sit in any variable), only variable names. It holds no secret: keys are read from the
environment when a backend is built, and the redactor registers them.

This is a configuration tripwire on what the operator declares. It cannot detect a free key
labelled `paid`. The pricing-table check from AC-27 is not built yet (prices need the user).
"""

from __future__ import annotations

import ipaddress
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fairrent.redact import Redactor, forbidden_debug_settings, normalise_secret

PROVIDERS = ("gemini", "anthropic", "ollama")
TIERS = {"gemini": ("free", "paid"), "anthropic": ("paid",), "ollama": ("local",)}
DEFAULT_TIER = {"gemini": "free", "anthropic": "paid", "ollama": "local"}
KEY_VARS = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "ollama": None}
DEFAULT_OLLAMA_URL = "http://localhost:11434"
OLLAMA_DEFAULT_PORT = 11434
MODEL_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")


class ConfigError(Exception):
    """Invalid configuration. `problems` lists every issue; none contains a variable's value."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("invalid configuration:\n- " + "\n- ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Config:
    provider: str
    model: str
    tier: str
    allow_real_user_data: bool
    key_env_var: str | None
    ollama_base_url: str | None
    timezone: str | None = None  # an IANA name; None means the machine's local zone


_TIMEZONE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}")


def valid_timezone(name: str) -> bool:
    """A plain IANA name that the system knows. No path characters, no other forms."""
    if len(name) > 40 or not _TIMEZONE_NAME.fullmatch(name):
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def _strict_bool(env: Mapping[str, str], name: str, problems: list[str]) -> bool | None:
    """Exactly `true` or `false`; unset gives False; anything else is a problem (returns None)."""
    if name not in env:
        return False
    value = env[name]
    if value == "true":
        return True
    if value == "false":
        return False
    problems.append(f"{name} must be exactly 'true' or 'false' (or unset)")
    return None


def _host_port(value: str) -> tuple[str | None, int | None, str | None]:
    """(hostname, port, scheme) of a URL or a bare host[:port]. Raises ValueError if malformed."""
    text = value.strip()
    has_scheme = "://" in text
    parts = urlsplit(text if has_scheme else "//" + text)
    return parts.hostname, parts.port, parts.scheme if has_scheme else None


def _suspicious_url(value: str) -> bool:
    """Whitespace, control characters, backslashes or userinfo make parsers disagree."""
    if any(c.isspace() or c == "\\" or ord(c) < 32 for c in value):
        return True
    parts = urlsplit(value)
    return parts.username is not None or parts.password is not None or "@" in parts.netloc


def _is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _check_ollama(env: Mapping[str, str], problems: list[str]) -> str | None:
    base = env.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL)
    try:
        if _suspicious_url(base):
            problems.append("OLLAMA_BASE_URL must not contain userinfo, spaces or backslashes")
            return None
        host, port, scheme = _host_port(base)
    except ValueError:
        problems.append("OLLAMA_BASE_URL is not a valid URL")
        return None
    if scheme not in ("http", "https") or not _is_loopback(host):
        problems.append(
            "OLLAMA_BASE_URL must be an http(s) URL on a loopback host for tier 'local'"
        )
        return None
    if "OLLAMA_HOST" in env:
        try:
            other_host, other_port, _ = _host_port(env["OLLAMA_HOST"])
        except ValueError:
            problems.append("OLLAMA_HOST is not a valid host")
            return base
        same_port = (other_port or OLLAMA_DEFAULT_PORT) == (port or OLLAMA_DEFAULT_PORT)
        if not _is_loopback(other_host) or not same_port:
            problems.append("OLLAMA_HOST conflicts with OLLAMA_BASE_URL (or is not loopback)")
    # Return the normalised URL: this exact value is what the backend must use.
    shown = f"[{host}]" if host and ":" in host else host
    return f"{scheme}://{shown}:{port or OLLAMA_DEFAULT_PORT}"


CLOUD_LANGFUSE_HOSTS = ("cloud.langfuse.com", "us.cloud.langfuse.com")  # UNVERIFIED names


def _check_langfuse(env: Mapping[str, str], problems: list[str]) -> None:
    """Langfuse sends Basic auth (public:secret) to this host, so it must be https and cloud."""
    allow_custom = _strict_bool(env, "LANGFUSE_ALLOW_CUSTOM_HOST", problems)
    for name in ("LANGFUSE_HOST", "LANGFUSE_BASE_URL"):
        if name not in env:
            continue
        value = env[name]
        try:
            suspicious = _suspicious_url(value)
            host, _, scheme = _host_port(value)
        except ValueError:
            problems.append(f"{name} is not a valid URL")
            continue
        if suspicious or scheme != "https" or host is None:
            problems.append(f"{name} must be a plain https URL")
        elif host.lower() not in CLOUD_LANGFUSE_HOSTS and allow_custom is not True:
            problems.append(
                f"{name} is not a known Langfuse cloud host; "
                "set LANGFUSE_ALLOW_CUSTOM_HOST=true only if you mean it"
            )


def _langchain_global_flags() -> list[str]:
    """Check LangChain's global debug/verbose flags, but only if LangChain is already imported."""
    module = sys.modules.get("langchain_core.globals")
    if module is None:
        return []
    found = []
    if module.get_debug():
        found.append("LangChain global debug is on (it logs prompts and responses)")
    if module.get_verbose():
        found.append("LangChain global verbose is on (it logs prompts and responses)")
    return found


def load_config(env: Mapping[str, str]) -> Config:
    problems: list[str] = []

    provider = env.get("MODEL_PROVIDER", "gemini")
    provider_ok = provider in PROVIDERS
    if not provider_ok:
        problems.append(f"MODEL_PROVIDER must be one of {', '.join(PROVIDERS)}")

    model = env.get("MODEL_NAME", "")
    if not model.strip():
        problems.append("MODEL_NAME is required and has no default; set a pinned model ID")
    elif not MODEL_NAME_PATTERN.fullmatch(model):
        problems.append("MODEL_NAME may contain only letters, digits and . _ : - (no spaces)")
    elif "latest" in model.lower():
        problems.append("MODEL_NAME must be a pinned ID, not a moving 'latest' alias")

    allow_real = _strict_bool(env, "ALLOW_REAL_USER_DATA", problems)
    paid_confirmed = _strict_bool(env, "GEMINI_PAID_CONFIRMED", problems)

    tier = ""
    key_var: str | None = None
    ollama_url: str | None = None
    if provider_ok:
        tier = env.get("MODEL_TIER", DEFAULT_TIER[provider])
        if tier not in TIERS[provider]:
            problems.append(
                f"MODEL_TIER for provider '{provider}' must be one of {', '.join(TIERS[provider])}"
            )
        if tier == "paid":
            # no price table yet, so a dollar limit could never fire (SPEC AC-86)
            problems.append(
                "paid tiers are refused until prices are supplied "
                "(use gemini with MODEL_TIER=free, or ollama)"
            )
        if provider == "gemini" and tier == "paid" and paid_confirmed is not True:
            problems.append("MODEL_TIER=paid for gemini requires GEMINI_PAID_CONFIRMED=true")
        if tier == "free" and allow_real is True:
            problems.append(
                "MODEL_TIER=free is synthetic-data only: it cannot be combined with "
                "ALLOW_REAL_USER_DATA=true"
            )
        key_var = KEY_VARS[provider]
        if key_var and not normalise_secret(env.get(key_var, "")):
            problems.append(f"{key_var} is not set (it is required for provider '{provider}')")
        if provider == "ollama":
            ollama_url = _check_ollama(env, problems)

    timezone = env.get("FAIRRENT_TIMEZONE") or None
    if timezone is not None and not valid_timezone(timezone):
        problems.append("FAIRRENT_TIMEZONE must be an IANA timezone name such as Australia/Sydney")
    problems += [
        f"{name} is set; tracing and debug settings are refused"
        for name in forbidden_debug_settings(env)
    ]
    _check_langfuse(env, problems)
    problems += _langchain_global_flags()
    try:
        Redactor.from_env(env)
    except ValueError as exc:  # names the variable, never the value
        problems.append(str(exc))

    if problems:
        raise ConfigError(problems)
    # allow_real is None only when a problem was recorded above, so it is a real bool here.
    return Config(provider, model, tier, allow_real is True, key_var, ollama_url, timezone)
