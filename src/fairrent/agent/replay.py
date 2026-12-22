"""Record and replay LLM responses so most eval runs cost zero calls.

Recordings are JSON lines keyed by a hash of (provider, model, prompt). Prompt text is NOT stored
(only its hash) and responses are scrubbed of secrets before they are written. Eval inputs are
synthetic, so recordings are safe to commit.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from fairrent.agent.llm import Backend, MissingRecording
from fairrent.redact import Redactor


def recording_key(provider: str, model: str, prompt: str) -> str:
    payload = json.dumps([provider, model, prompt], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


PROVIDERS = ("gemini", "anthropic", "ollama")


class RecordingFormatError(Exception):
    """A recording file line is malformed."""


def recordings_path(directory: Path, provider: str, model: str) -> Path:
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}")
    safe = "".join(c if c.isalnum() or c in "-._" else "_" for c in model)
    return directory / provider / f"{safe}.jsonl"


class ReplayBackend:
    def __init__(self, path: Path, provider: str, model: str) -> None:
        self._provider, self._model = provider, model
        self._responses: dict[str, str] = {}
        if path.exists():
            for number, line in enumerate(path.read_text().split("\n"), start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    self._responses[row["key"]] = row["response"]
                except (ValueError, KeyError, TypeError):
                    raise RecordingFormatError(
                        f"{path} line {number} is not a valid recording; fix or re-record it."
                    ) from None

    def __call__(self, prompt: str) -> str:
        key = recording_key(self._provider, self._model, prompt)
        if key not in self._responses:
            raise MissingRecording(
                f"No recording for this prompt ({self._provider}/{self._model}, "
                f"{key[:12]}). Replay never calls the model. Record it once with --live."
            )
        return self._responses[key]


class RecordingBackend:
    def __init__(
        self, inner: Backend, path: Path, provider: str, model: str, redactor: Redactor
    ) -> None:
        self._inner, self._path = inner, path
        self._provider, self._model = provider, model
        self._redactor = redactor

    @property
    def last_usage(self) -> Any:
        return getattr(self._inner, "last_usage", None)

    def __call__(self, prompt: str) -> str:
        response = self._inner(prompt)
        row = {
            "key": recording_key(self._provider, self._model, prompt),
            "provider": self._provider,
            "model": self._model,
            "response": self._redactor.scrub(response),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._store(row)
        return response

    def _store(self, row: dict[str, str]) -> None:
        """One row per prompt: recording it again replaces the old answer."""
        old = self._path.read_text().split("\n") if self._path.exists() else []
        mark = f'"key": "{row["key"]}"'
        kept = [line for line in old if line.strip() and mark not in line]
        kept.append(json.dumps(row, ensure_ascii=False))
        partial = self._path.with_name(self._path.name + ".partial")
        partial.write_text("".join(f"{line}\n" for line in kept))
        partial.replace(self._path)
