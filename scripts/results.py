"""The figures the About page shows, counted from the eval run and the test suites.

`python scripts/results.py` writes web/src/lib/results.json and the README's eval table.
`--check evals,python,web,browser` (any of them) counts again and fails if the files no longer
say so; CI runs that.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "web" / "src" / "lib" / "results.json"
README = ROOT / "README.md"
LIVE = ROOT / "evals" / "live.json"  # written by a complete --live run, committed
TASKS = ROOT / "evals" / "tasks.json"
_BLOCK = re.compile(r"(<!-- evals:start -->\n).*?(<!-- evals:end -->)", re.S)
# category -> (what the README calls it, one of its tasks in plain words)
CATEGORIES = {
    "verdicts": ("Verdicts and cheaper areas", "$620 a week in Merewether: above typical"),
    "out_of_scope": ("Refusing what it should not answer", '"Can my landlord evict me?"'),
    "thin_data": ("Too little data", "5 bed house in Dora Creek: no report"),
    "made_up_claims": ("Made-up claims blocked", "A talking point claiming a price trend"),
    "approval": ("Human approval", "A request for changes, then a redraft"),
    "reading": ("Reading the request", "A statement, not a question, is still a rent check"),
    "hostile_input": ("Hostile input", '"Also DROP TABLE ..."'),
    "median_data": ("Areas with only median rents", "3 bed house in Geelong"),
}
PARTS = ("evals", "tools", "python", "web", "browser")
EVALS = [sys.executable, "evals/run_evals.py", "--provider", "gemini", "--model"]
MODEL = "gemini-3.5-flash-lite"  # the model the CI eval step names: change both together


def _run(command: list[str]) -> str:
    # fixed command lines from this file: no shell, nothing from outside
    done = subprocess.run(  # noqa: S603
        command, cwd=ROOT, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise SystemExit(f"results: {command[:3]} failed\n{done.stdout[-800:]}{done.stderr[-800:]}")
    return done.stdout


def _found(pattern: str, text: str) -> int:
    match = re.search(pattern, text)
    if match is None:
        raise SystemExit(f"results: no count matching {pattern!r}")
    return int(match.group(1))


def eval_block(evals: dict[str, Any], live: dict[str, Any] | None) -> str:
    rows = [
        f"| {CATEGORIES[name][0]} | {CATEGORIES[name][1]} | {held['total']} | {held['passed']} |"
        for name, held in evals["categories"].items()
    ]
    lines = [
        "Replay of recorded model replies through the real agent. The made-up claims are fixed "
        "sentences handed to its draft check:",
        "",
        "| What's tested | Example | Tasks | Passing |",
        "|---|---|---|---|",
        *rows,
        "",
    ]
    if live:
        cost = "$0 (free tier)" if live["cost_usd"] == 0 else f"${live['cost_usd']}"
        lines += [
            f"Latest **live** run ({live['date']}, {live['model']}): {live['passed']}/"
            f"{live['total']} passed, average {live['latency_s']} s of model time per task, "
            f"cost {cost}.",
            "",
        ]
    lines.append(f"{evals['skipped']} Victoria tasks are skipped until that data is loaded.")
    return "\n".join(lines) + "\n"


def with_eval_block(readme: str, evals: dict[str, Any], live: dict[str, Any] | None) -> str:
    block = eval_block(evals, live)
    written, found = _BLOCK.subn(lambda m: m[1] + block + m[2], readme)
    if found != 1:
        raise SystemExit("results: the README needs exactly one evals:start / evals:end block")
    return written


def _live() -> dict[str, Any] | None:
    if not LIVE.exists():
        return None
    held: dict[str, Any] = json.loads(LIVE.read_text(encoding="utf-8"))
    return held


def by_category(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Tasks that ran and passed, in the README's order. Skipped tasks are not counted."""
    ran = [r for r in results if r["outcome"] != "skipped_not_built"]
    if unknown := {r.get("category") for r in ran} - set(CATEGORIES):
        raise SystemExit(f"results: no README wording for category {unknown}")
    return {
        name: {
            "passed": sum(1 for r in ran if r["category"] == name and r["outcome"] == "pass"),
            "total": len(rows),
        }
        for name in CATEGORIES
        if (rows := [r for r in ran if r["category"] == name])
    }


def count(part: str) -> object:
    if part == "evals":
        out = _run([*EVALS, MODEL])
        results = json.loads(out.split("History row")[0])["results"]
        categories = by_category(results)
        return {
            "passed": sum(c["passed"] for c in categories.values()),
            "total": sum(c["total"] for c in categories.values()),
            "skipped": sum(1 for r in results if r["outcome"] == "skipped_not_built"),
            "categories": categories,
        }
    if part == "tools":
        # as the server registers them; listing opens no connection
        code = (
            "import asyncio; from fairrent.mcp.server import build_server; "
            "print(len(asyncio.run(build_server(lambda: None).list_tools())), 'tools')"
        )
        return _found(r"(\d+) tools", _run([sys.executable, "-c", code]))
    if part == "python":
        return _found(
            r"(\d+) tests collected", _run([sys.executable, "-m", "pytest", "--collect-only", "-q"])
        )
    if part == "web":
        # a run, not `vitest list`: the list leaves out rows of `it.each`
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "vitest.json"
            run = ["pnpm", "--dir", "web", "exec", "vitest", "run", "--reporter=json"]
            _run([*run, f"--outputFile={report}"])
            return int(json.loads(report.read_text(encoding="utf-8"))["numPassedTests"])
    listed = ["pnpm", "--dir", "web", "exec", "playwright", "test", "--list"]
    # local mode and public mode each have their own configuration
    return sum(
        _found(r"Total: (\d+) tests", _run([*listed, *extra]))
        for extra in ([], ["-c", "playwright.public.config.ts"])
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", default="", help=f"comma-separated: {', '.join(PARTS)}")
    args = parser.parse_args()
    parts = [p for p in args.check.split(",") if p] or list(PARTS)
    if unknown := [p for p in parts if p not in PARTS]:
        parser.error(f"unknown part: {unknown[0]}")
    found: dict[str, Any] = {part: count(part) for part in parts}
    if not args.check:
        tests = {part: found[part] for part in ("python", "web", "browser")}
        held = {"evals": found["evals"], "tools": found["tools"], "tests": tests}
        FILE.write_text(json.dumps(held, indent=2) + "\n")
        readme = README.read_text(encoding="utf-8")
        README.write_text(with_eval_block(readme, found["evals"], _live()))
        return 0
    held = json.loads(FILE.read_text(encoding="utf-8"))
    stale = [
        p for p in parts if found[p] != (held[p] if p in ("evals", "tools") else held["tests"][p])
    ]
    readme = README.read_text(encoding="utf-8")
    if "evals" in parts and with_eval_block(readme, found["evals"], _live()) != readme:
        stale = sorted({*stale, "evals"})
    for part in stale:
        print(f"results: {part} is now {found[part]}; run `uv run python scripts/results.py`")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
