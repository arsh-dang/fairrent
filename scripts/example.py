"""Build the public site's recorded example from a committed eval recording (AC-134).

No model is called and no network is used: the draft is replayed from `evals/recordings` over the
made-up data in `evals/snapshot`. `--check` fails if the committed file differs.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

import run_evals  # noqa: E402
from harness import load_fixture, run_task  # noqa: E402

from fairrent.redact import Redactor  # noqa: E402

TARGET = ROOT / "web" / "src" / "lib" / "example.json"
TASK = "E1"  # above the range, so the model wrote negotiation points
MODEL = "gemini-3.5-flash-lite"


# The recording runs over made-up rents under real place names and real credit lines. On a public
# page that would read as official figures for a real suburb, so both are taken out here. The
# model's own points are left word for word.
PLACES = (("2291", "Area A"), ("2293", "Area B"), ("Merewether", "Area A"))
SOURCES = ["Made-up figures, invented for this example. No rental data was used."]
CAVEATS = [
    "Based on made-up lease records, not advertised asking rents.",
    "Covers an invented six-month period.",
    "In this data, house includes terraces, townhouses and semi-detached homes.",
    "General information, not advice.",
]


def _unnamed(value: object) -> object:
    if isinstance(value, str):
        for real, made_up in PLACES:
            value = value.replace(f"postcode {real}", made_up).replace(real, made_up)
        return value.replace(", NSW", "")
    if isinstance(value, list):
        return [_unnamed(item) for item in value]
    if isinstance(value, dict):
        return {key: _unnamed(item) for key, item in value.items()}
    return value


def build() -> str:
    args = run_evals.parse_args(["--provider", "gemini", "--model", MODEL])
    tasks = json.loads(args.tasks.read_text())
    task = next(t for t in tasks["tasks"] if t["id"] == TASK)
    make = run_evals.client_factory(args, os.environ, Redactor.from_env({}))
    record = run_task(
        dict(task, human=[]),
        make(),
        load_fixture(run_evals.SNAPSHOT, TASK),
        date.fromisoformat(tasks["as_of"]),
    )
    view = dict(record["draft_view"])
    view |= {"basis_label": "Made-up lease records", "sources": SOURCES, "caveats": CAVEATS}
    shown = {"request": str(task["input"]), "model": MODEL, "view": view}
    shown = _unnamed(shown)  # type: ignore[assignment]
    return json.dumps(shown, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    made = build()
    if "--check" in sys.argv[1:]:
        current = TARGET.read_text() if TARGET.exists() else ""
        if current != made:
            print("web/src/lib/example.json is stale: run uv run python scripts/example.py")
            return 1
        return 0
    TARGET.write_text(made)
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
