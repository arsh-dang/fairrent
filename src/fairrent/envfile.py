"""Load CLI settings from the owner-only env file in the current directory (ADR-0011, K7).

Only `cli.py` imports this. It returns a merged mapping and never writes to `os.environ`, so a
setting reaches a child process only if some code passes it on (the MCP data server still gets
just `dbconfig.TOOLS_ENV`). Rules:

- Only the file in the current directory, opened without following symlinks. It must be a regular
  file owned by the current user, not readable by group or others (mode 0600), at most 64 KiB,
  strict UTF-8 without NUL.
- Only the allowlisted keys are taken. Other keys are ignored with a note that names the key;
  tier and safety switches can never come from the file.
- A key already in the real environment wins, even if its value is empty.
- Plain `KEY=VALUE` lines. No `export`, no expansion, no escapes, no multiline values, no inline
  comments, no duplicate keys. One matching pair of outer quotes is removed.
- Errors name a line number or a key, never line text or a value.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

FILE_NAME = ".env"
MAX_BYTES = 64 * 1024
ALLOWED_KEYS = frozenset(
    {
        "MODEL_PROVIDER",
        "MODEL_NAME",
        "GEMINI_API_KEY",
        "FAIRRENT_DB_HOST",
        "FAIRRENT_DB_PORT",
        "FAIRRENT_DB_NAME",
        "FAIRRENT_DB_SSLMODE",
        "FAIRRENT_LOADER_PASSWORD",
        "FAIRRENT_TOOLS_PASSWORD",
        "FAIRRENT_API_PASSWORD",
        "FAIRRENT_API_TOKEN",  # ADR-0017
        "FAIRRENT_APPROVER",
    }
)
_KEY = re.compile(r"[A-Z_][A-Z0-9_]*")


def _default_directory() -> Path:
    """Where the file is looked for: the current directory. Tests replace this one function."""
    return Path.cwd()


class EnvFileError(Exception):
    """The file is unsafe or malformed. The message never contains file text or a value."""


def _read(directory: Path) -> str | None:
    path = directory / FILE_NAME
    try:
        # O_NONBLOCK: opening a FIFO must not hang; the S_ISREG check below then refuses it.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise EnvFileError(
            f"the settings file cannot be opened (a symlink or no permission?): {FILE_NAME}"
        ) from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise EnvFileError(f"{FILE_NAME} is not a regular file")
        if info.st_uid != os.getuid():
            raise EnvFileError(f"{FILE_NAME} is not owned by the current user")
        if info.st_mode & 0o077:
            raise EnvFileError(f"{FILE_NAME} is readable by others: run chmod 600 {FILE_NAME}")
        if info.st_size > MAX_BYTES:
            raise EnvFileError(f"{FILE_NAME} is larger than {MAX_BYTES} bytes")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_BYTES:  # a short read must not truncate a value silently
            chunk = os.read(fd, MAX_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise EnvFileError(f"{FILE_NAME} is larger than {MAX_BYTES} bytes")
    if b"\x00" in raw:
        raise EnvFileError(f"{FILE_NAME} contains a NUL byte")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise EnvFileError(f"{FILE_NAME} is not valid UTF-8") from None


def parse(text: str) -> dict[str, str]:
    """`KEY=VALUE` lines to a dict (every key, allowed or not). Errors name the line number."""
    found: dict[str, str] = {}
    # Split on newlines only: str.splitlines also splits on form feed, U+2028 and others, which
    # would cut a value in two.
    for number, line in enumerate(text.split("\n"), start=1):
        stripped = line.strip(" \t\r")
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition("=")
        key = key.strip()
        if not sep:
            raise EnvFileError(f"{FILE_NAME} line {number}: expected KEY=VALUE")
        if key.startswith("export ") or key == "export":
            raise EnvFileError(f"{FILE_NAME} line {number}: 'export' is not supported")
        if not _KEY.fullmatch(key):
            raise EnvFileError(f"{FILE_NAME} line {number}: the key name is not valid")
        if key in found:
            raise EnvFileError(f"{FILE_NAME} line {number}: duplicate key")
        value = value.strip()
        if value[:1] in {'"', "'"}:
            if len(value) < 2 or value[-1] != value[0]:
                raise EnvFileError(f"{FILE_NAME} line {number}: unterminated quote")
            value = value[1:-1]
        found[key] = value
    return found


class Inspection(NamedTuple):
    """One read of the file, for `fairrent doctor`: nothing here is a value."""

    file_ok: bool
    file_state: str  # a safe sentence: never file text or a value
    merged: dict[str, str]  # what the real commands would see (real environment if file unusable)
    keys: dict[str, tuple[str, int | None, int]]  # key -> (origin, length, distinct characters)


def inspect(environ: Mapping[str, str], directory: Path | None = None) -> Inspection:
    """Read the file once and describe it without revealing a value (ADR-0011, K8)."""
    try:
        text = _read(directory or _default_directory())
        from_file = parse(text) if text is not None else {}
    except EnvFileError as exc:
        return Inspection(False, f"problem: {exc}", dict(environ), _keys(environ, {}))
    state = (
        "missing (settings come from the real environment only)"
        if text is None
        else "ok (regular file, owned by you, no group or other access, parses cleanly)"
    )
    merged = dict(environ)
    for key, value in from_file.items():
        if key in ALLOWED_KEYS and key not in environ:
            merged[key] = value
    return Inspection(True, state, merged, _keys(environ, from_file))


def _keys(
    environ: Mapping[str, str], from_file: Mapping[str, str]
) -> dict[str, tuple[str, int | None, int]]:
    out: dict[str, tuple[str, int | None, int]] = {}
    for key in sorted(ALLOWED_KEYS):
        if key in environ:
            origin, value = "environment", environ[key]
        elif key in from_file:
            origin, value = "file", from_file[key]
        else:
            out[key] = ("-", None, 0)
            continue
        out[key] = (origin, len(value), len(set(value)))
    return out


def load(
    environ: Mapping[str, str],
    *,
    directory: Path | None = None,
    note: Callable[[str], None] | None = None,
) -> dict[str, str]:
    """The real environment plus the allowed keys from the file (the real environment wins).

    A missing file is not an error. `note` receives key-only messages (default: stderr).
    """
    say = note or (lambda message: print(message, file=sys.stderr))
    merged = dict(environ)
    text = _read(directory or _default_directory())
    if text is None:
        return merged
    for key, value in parse(text).items():
        if key not in ALLOWED_KEYS:
            say(f"{FILE_NAME}: ignoring {key} (not an allowed setting)")
        elif key not in environ:
            merged[key] = value
    return merged


def contents(directory: Path | None = None) -> dict[str, str]:
    """Every key in the file, allowed or not; empty when there is no file. For a caller that has
    to refuse settings (public mode), never for taking them."""
    text = _read(directory or _default_directory())
    return parse(text) if text is not None else {}
