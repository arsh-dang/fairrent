"""Public demo mode: the switch and the startup checks (SPEC 15, ADR-0025).

Public mode has no model, so it takes none of local mode's model settings and refuses to start if
one is present, in the environment or in the settings file. Its values come from the real
environment only (the host's secret store); the file's contents are passed in just to refuse what
must not be there.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from fairrent import dbconfig
from fairrent.apitoken import ApiConfigError, check_token
from fairrent.config import Config, ConfigError, valid_timezone
from fairrent.redact import Redactor, forbidden_debug_settings

MODE_VAR = "FAIRRENT_MODE"
MODES = ("local", "public")
TIMEZONE = "Australia/Sydney"  # v1 covers NSW only (ADR-0024)
MIN_SECRET_LENGTH = 32
# Refused by name, whatever the value: a model key or setting, the loader's and admin's passwords,
# and every tracing credential (run state must not leave the host).
FORBIDDEN = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "MODEL_PROVIDER",
    "MODEL_NAME",
    "FAIRRENT_LOADER_PASSWORD",
    "PGPASSWORD",
    "LANGFUSE_SECRET_KEY",
    "LANGFUSE_PUBLIC_KEY",
)
REQUIRED = ("FAIRRENT_API_PASSWORD", "FAIRRENT_TOOLS_PASSWORD", "FAIRRENT_PURGE_PASSWORD")
ADDRESS_SECRET_VAR = "FAIRRENT_ADDRESS_SECRET"  # noqa: S105  a variable name
# local mode names the tracing settings it refuses; here every setting of those libraries is one
TRACING_PREFIXES = ("LANGSMITH_", "LANGCHAIN_")


@dataclass(frozen=True)
class PublicSettings:
    config: Config
    token: str = field(repr=False)
    address_secret: bytes = field(repr=False)


def mode(environ: Mapping[str, str]) -> str:
    """`local` or `public`, from the real environment only; unset is `local` (AC-125)."""
    value = environ.get(MODE_VAR, "local")
    if value not in MODES:
        raise ConfigError([f"{MODE_VAR} must be exactly 'local' or 'public' (or unset)"])
    return value


def refused_names(*sources: Mapping[str, str]) -> list[str]:
    """What public mode refuses to start with, by name (AC-126). Each source is looked at on its
    own: a blank value in one must not hide the other's."""
    found = {n for source in sources for n in forbidden_debug_settings(source)}
    found |= {n for s in sources for n in s if n in FORBIDDEN or n.startswith(TRACING_PREFIXES)}
    return sorted(found)


def load_public(
    environ: Mapping[str, str], *, from_file: Mapping[str, str] | None = None
) -> PublicSettings:
    """Check everything and report every problem at once, by name only (AC-126). `from_file` is
    what the settings file holds: looked at to refuse, never to take a value."""
    held = from_file or {}
    refused = refused_names(environ, held)
    problems = [f"{name} is set; public mode refuses it" for name in refused]
    problems += [f"{name} is not set" for name in REQUIRED if not environ.get(name, "")]
    host = environ.get("FAIRRENT_DB_HOST", "").strip()
    if "-pooler" in host:  # a pooled connection loses the run lock
        problems.append("FAIRRENT_DB_HOST must be the direct host, not a pooler")
    if (
        host
        and not dbconfig.is_local(host)
        and not environ.get("FAIRRENT_DB_SSLROOTCERT", "").strip()
    ):
        problems.append("FAIRRENT_DB_SSLROOTCERT is not set (use `system` or a CA file)")
    secret = environ.get(ADDRESS_SECRET_VAR, "")
    if len(secret) < MIN_SECRET_LENGTH:
        problems.append(f"{ADDRESS_SECRET_VAR} must be at least {MIN_SECRET_LENGTH} characters")
    token = ""
    try:
        token = check_token(environ)
    except ApiConfigError as exc:
        problems.append(str(exc))
    timezone = environ.get("FAIRRENT_TIMEZONE") or TIMEZONE
    if not valid_timezone(timezone):
        problems.append("FAIRRENT_TIMEZONE must be an IANA timezone name such as Australia/Sydney")
    try:
        Redactor.from_env(environ)
    except ValueError as exc:  # names the variable, never the value
        problems.append(str(exc))
    if problems:
        raise ConfigError(problems)
    config = Config("none", "none", "local", True, None, None, timezone)
    return PublicSettings(config, token, secret.encode())
