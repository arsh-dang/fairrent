"""The figures the About page shows, counted from the eval run and the test suites.

`python scripts/results.py` writes web/src/lib/results.json and the README's eval line.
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
_EVAL_LINE = re.compile(r"^Evals: .*$", re.M)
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


def eval_line(evals: dict[str, int]) -> str:
    return (
        f"Evals: {evals['passed']}/{evals['total']} passing on recorded replies "
        f"({evals['skipped']} Victoria tasks skipped)"
    )


def with_eval_line(readme: str, evals: dict[str, int]) -> str:
    written, found = _EVAL_LINE.subn(eval_line(evals), readme)
    if found != 1:
        raise SystemExit("results: the README needs exactly one line starting 'Evals: '")
    return written


def count(part: str) -> object:
    if part == "evals":
        row = _run([*EVALS, MODEL])
        return {
            "passed": _found(r"(\d+)/\d+ passed", row),
            "total": _found(r"\d+/(\d+) passed", row),
            "skipped": _found(r"(\d+) skipped: Victoria", row),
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
        README.write_text(with_eval_line(README.read_text(encoding="utf-8"), found["evals"]))
        return 0
    held = json.loads(FILE.read_text(encoding="utf-8"))
    stale = [
        p for p in parts if found[p] != (held[p] if p in ("evals", "tools") else held["tests"][p])
    ]
    readme = README.read_text(encoding="utf-8")
    if "evals" in parts and with_eval_line(readme, found["evals"]) != readme:
        stale = sorted({*stale, "evals"})
    for part in stale:
        print(f"results: {part} is now {found[part]}; run `uv run python scripts/results.py`")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
