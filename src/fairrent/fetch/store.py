"""Local state under `data/`: raw files, quarantine, drift reports, manifest, lock.

Names and paths are built here from validated parts only; nothing from a page or an API reaches
a path. Directories are 0700 and files 0600. The manifest is append-only and written atomically.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from fairrent.fetch import periods
from fairrent.fetch.errors import FetchError, LockHeld
from fairrent.fetch.sources import NAME_RE

SHA_RE = re.compile(r"^[0-9a-f]{64}$")
STATUSES = frozenset({"fetched", "loaded", "quarantined", "learning"})
ACCEPTED = frozenset({"fetched", "loaded"})
REQUIRED = ("source", "url", "period", "sha256", "bytes", "rows", "fetched_at", "licence", "status")


class Store:
    def __init__(self, root: Path, suffixes: dict[str, str] | None = None) -> None:
        self.root = root
        # file suffix per source name; `.xlsx` unless a source says otherwise (e.g. `.zip`)
        self.suffixes: dict[str, str] = suffixes if suffixes is not None else {}

    # -- paths ---------------------------------------------------------------------------------

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"

    def _dir(self, kind: str, name: str, period: str) -> Path:
        if not NAME_RE.fullmatch(name):
            raise ValueError("invalid source name")
        if not periods.is_valid(period):
            raise ValueError("invalid period")
        path = self.root / kind / name / period
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("path escapes the data directory")
        return path

    def raw_dir(self, name: str, period: str) -> Path:
        return self._dir("raw", name, period)

    def quarantine_dir(self, name: str, period: str) -> Path:
        return self._dir("quarantine", name, period)

    def raw_file(self, name: str, period: str) -> Path:
        return self.raw_dir(name, period) / f"{name}{self.suffixes.get(name, '.xlsx')}"

    def quarantine_file(self, name: str, period: str) -> Path:
        return self.quarantine_dir(name, period) / f"{name}{self.suffixes.get(name, '.xlsx')}"

    def drift_path(self, name: str, day: date, period: str | None = None) -> Path:
        """`period` is given only by backfill, so one run keeps a report per held period."""
        if not NAME_RE.fullmatch(name):
            raise ValueError("invalid source name")
        if period is None:
            return self.root / "drift" / f"{name}-{day.isoformat()}.md"
        if not periods.is_valid(period):
            raise ValueError("invalid period")
        return self.root / "drift" / f"{name}-{period}-{day.isoformat()}.md"

    def make_dir(self, path: Path) -> None:
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("path escapes the data directory")
        path.mkdir(parents=True, exist_ok=True, mode=0o700)

    # -- quarantine and promotion ---------------------------------------------------------------

    def discard_quarantine(self, name: str, period: str) -> None:
        directory = self.quarantine_dir(name, period)
        self.quarantine_file(name, period).unlink(missing_ok=True)
        for path in (directory, directory.parent):
            try:
                path.rmdir()
            except OSError:
                break

    def promote(self, name: str, period: str) -> Path:
        """Move the quarantined file into raw/; identical bytes already there is a no-op."""
        target = self.raw_file(name, period)
        if target.exists():
            if file_sha256(target) != file_sha256(self.quarantine_file(name, period)):
                raise FetchError(
                    "a different raw file already exists for this period; not overwriting"
                )
            self.discard_quarantine(name, period)
            return target
        self.make_dir(target.parent)
        os.replace(self.quarantine_file(name, period), target)
        os.chmod(target, 0o600)
        self.discard_quarantine(name, period)
        return target

    def write_report(self, name: str, day: date, text: str, period: str | None = None) -> Path:
        path = self.drift_path(name, day, period)
        self.make_dir(path.parent)
        fd = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    # -- manifest ------------------------------------------------------------------------------

    def read_manifest(self) -> list[dict[str, Any]]:
        if not self.manifest_path.exists():
            return []
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
            raise FetchError("manifest is corrupt; refusing to continue")
        return data

    @staticmethod
    def _validate(entry: dict[str, Any]) -> None:
        if any(key not in entry for key in REQUIRED):
            raise ValueError("manifest entry is missing fields")
        if not (isinstance(entry["source"], str) and NAME_RE.fullmatch(entry["source"])):
            raise ValueError("manifest entry has an invalid source")
        if not (isinstance(entry["period"], str) and periods.is_valid(entry["period"])):
            raise ValueError("manifest entry has an invalid period")
        if not (isinstance(entry["sha256"], str) and SHA_RE.fullmatch(entry["sha256"])):
            raise ValueError("manifest entry has an invalid sha256")
        if entry["status"] not in STATUSES:
            raise ValueError("manifest entry has an invalid status")

    def append_manifest(self, entry: dict[str, Any]) -> None:
        self._validate(entry)
        entries = self.read_manifest()
        entries.append(entry)
        self.make_dir(self.root)
        temp = self.root / f".manifest.{os.getpid()}.tmp"
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(entries, handle, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.manifest_path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

    def last_entry(self, name: str) -> dict[str, Any] | None:
        mine = [e for e in self.read_manifest() if e.get("source") == name]
        return mine[-1] if mine else None

    def accepted_for_period(self, name: str, period: str) -> dict[str, Any] | None:
        """The latest accepted entry of this exact period, if any."""
        mine = [
            e
            for e in self.read_manifest()
            if e.get("source") == name and e.get("status") in ACCEPTED and e.get("period") == period
        ]
        return mine[-1] if mine else None

    def nearest_accepted(
        self, name: str, period: str, within_months: int = 2
    ) -> dict[str, Any] | None:
        """The accepted entry closest in time (ties: the older one), at most `within_months` away.

        Further away there is no honest baseline (two years of change is not drift).
        """

        def months(p: str) -> int:
            year, month = periods.key(p)
            return year * 12 + month

        near = [
            e
            for e in self.read_manifest()
            if e.get("source") == name
            and e.get("status") in ACCEPTED
            and isinstance(e.get("period"), str)
            and periods.is_valid(e["period"])
        ]
        close = [e for e in near if abs(months(e["period"]) - months(period)) <= within_months]
        if not close:
            return None
        return min(
            close, key=lambda e: (abs(months(e["period"]) - months(period)), months(e["period"]))
        )

    def last_accepted(self, name: str) -> dict[str, Any] | None:
        mine = [
            e
            for e in self.read_manifest()
            if e.get("source") == name and e.get("status") in ACCEPTED
        ]
        valid = [
            e for e in mine if isinstance(e.get("period"), str) and periods.is_valid(e["period"])
        ]
        # the newest PERIOD (a later backfill of an older gap must not become the reference)
        return max(
            valid, key=lambda e: periods.key(e["period"]), default=mine[-1] if mine else None
        )

    # -- lock ----------------------------------------------------------------------------------

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.make_dir(self.root)
        fd = os.open(self.root / ".fetch.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                held = True
            else:
                held = False
            if held:
                raise LockHeld("another fetch is already running")
            yield
        finally:
            os.close(fd)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
