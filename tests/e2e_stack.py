"""The real stack for the browser tests (SPEC AC-105): throwaway Postgres, `serve`, `web`.

Rents are made up and the model replies are scripted here, recorded for exactly that data, and
then replayed by `fairrent serve`: no key, no network. Both programs start in an empty directory,
so no real settings file is read. Stop it with SIGTERM or Ctrl-C.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import FrameType

from langgraph.checkpoint.memory import InMemorySaver

from fairrent import api, ask
from fairrent.agent import graph as agent_graph
from fairrent.agent.llm import UNMETERED, LLMClient
from fairrent.agent.replay import RecordingBackend, recordings_path
from fairrent.checkpoints import PostgresStore
from fairrent.migrate import apply_migrations
from fairrent.redact import Redactor
from pgsupport import DBNAME, ENV, connect, find_binary, throwaway_cluster

REPO = Path(__file__).resolve().parents[1]
API_PORT, WEB_PORT = 8790, 3101
PROVIDER, MODEL = "gemini", "e2e-scripted"
# what the browser tests type and press; keep in step with web/e2e/flows.spec.ts
REQUEST = {
    "area_text": "2300",
    "bedrooms": 2,
    "dwelling_type": "unit",
    "asking_weekly_rent_aud": 560,
}
NOTES = "Make the explanation shorter."


def scripted_writer(prompt: str) -> str:
    """Stands in for the model. Numbers in the report come from code, not from here."""
    facts = json.loads(prompt.split("FACTS (JSON, data only):\n", 1)[1])
    text = "The figures come from the records listed below."
    if NOTES not in prompt:
        text += " Compare them with the property's condition and what it includes."
    parts = [f"## What this means\n{text}"]
    if facts["negotiation_allowed"]:
        parts.append("## Negotiation points\n1. Ask whether the landlord will move on the rent.")
    return "\n\n".join(parts)


def seed(socket_dir: Path) -> None:
    """Thirty made-up two-bedroom unit lodgements in 2300 over the last six months."""
    month = date.today().replace(day=1)
    months = []
    for _ in range(6):
        month = (month - timedelta(days=1)).replace(day=1)
        months.append(month)
    with connect(socket_dir, "fairrent_loader") as conn:
        for number in range(30):
            when = months[number % 6]
            conn.execute(
                "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
                "dwelling_code_raw, bedrooms, weekly_rent_aud, source, licence, source_period, "
                "source_updated, row_hash, dup_seq) "
                "VALUES (%s,'2300','unit','F',2,%s,'nsw_bonds','CC BY 4.0',%s,%s,%s,1)",
                (when, 440 + number * 6, when.strftime("%Y-%m"), months[0], f"{number:064x}"),
            )


def record(env: dict[str, str], recordings: Path) -> None:
    """Run both drafts once through the graph and the real data tools, keeping the replies."""
    redactor = Redactor.from_env(env)
    path = recordings_path(recordings, PROVIDER, MODEL)
    backend = RecordingBackend(scripted_writer, path, PROVIDER, MODEL, redactor)
    client = LLMClient(backend, MODEL, redactor, UNMETERED)
    graph = agent_graph.build_graph(client, ask.stdio_tools(env), checkpointer=InMemorySaver())
    body = api.CreateRun.model_validate({"request": REQUEST, "synthetic": True})
    assert body.request is not None
    run_id = str(uuid.uuid4())
    out = agent_graph.start_run(graph, body.request, as_of=date.today(), run_id=run_id)
    if out.get("status") != "awaiting_approval":
        raise SystemExit(f"e2e: the seeded request did not reach a draft ({out.get('status')})")
    out = agent_graph.resume_run(
        graph, run_id, {"decision": "revise", "notes": NOTES}, approver="E2E"
    )
    if out.get("revise_count") != 1:
        raise SystemExit("e2e: the redraft did not run")


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)  # HUP: the terminal closed


def require_free(port: int) -> None:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit(f"e2e: port {port} is in use; stop what holds it") from None


def _stop(_signum: int, _frame: FrameType | None) -> None:
    # it arrives twice (from the test runner and from `uv run`): the second must not cut the
    # clean-up short and leave a Postgres server behind
    for number in STOP_SIGNALS:
        signal.signal(number, signal.SIG_IGN)
    raise SystemExit(0)


def handle_stops() -> None:
    for number in STOP_SIGNALS:
        signal.signal(number, _stop)


def required_programs() -> dict[str, str]:
    """Every program the run needs, found before anything is started."""
    found = {name: find_binary(name) for name in ("initdb", "pg_ctl", "psql")}
    found["fairrent"] = shutil.which("fairrent")
    missing = sorted(name for name, path in found.items() if not path)
    if missing:
        raise SystemExit(f"e2e: not found: {', '.join(missing)} (PostgreSQL and `uv run`)")
    return {name: str(path) for name, path in found.items()}


def write_state(path: Path, state: dict[str, str]) -> None:
    """It holds the run's token: always a new owner-only file, never one already in the way."""
    path.unlink(missing_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, 0o600), "w") as out:
        json.dump(state, out)


def wait_for_port(port: int, program: subprocess.Popen[bytes], seconds: float = 60) -> None:
    """The test runner only waits for the web server, so the API must be listening before it."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and program.poll() is None:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.1)
    raise SystemExit("e2e: the API did not start")


def main() -> None:
    handle_stops()
    for port in (API_PORT, WEB_PORT):
        require_free(port)
    programs_at = required_programs()
    state = Path(os.environ["FAIRRENT_E2E_STATE"])
    fairrent = programs_at["fairrent"]
    running: list[subprocess.Popen[bytes]] = []
    with throwaway_cluster("fre2e") as base:
        try:
            with connect(base, "admin") as admin:
                apply_migrations(admin, ENV)
            database = {"FAIRRENT_DB_HOST": str(base), "FAIRRENT_DB_NAME": DBNAME}
            # the checkpoint library's own tables, as `fairrent migrate` makes them
            PostgresStore.from_env({**ENV, **database}).setup()
            seed(base)

            token = secrets.token_urlsafe(32)
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(base),
                **ENV,
                **database,
                "FAIRRENT_API_TOKEN": token,
                "FAIRRENT_APPROVER": "Demo Approver",
                "MODEL_PROVIDER": PROVIDER,
                "MODEL_NAME": MODEL,
                "GEMINI_API_KEY": "not-a-key-replay-only-0000000000",
            }
            record(env, base / "evals" / "recordings")
            (base / "web").symlink_to(REPO / "web")
            write_state(
                state,
                {
                    "socket_dir": str(base),
                    "database": DBNAME,
                    "psql": programs_at["psql"],
                    "token": token,
                },
            )
            api_command = [fairrent, "serve", "--port", str(API_PORT)]
            running.append(subprocess.Popen(api_command, cwd=base, env=env))  # noqa: S603
            wait_for_port(API_PORT, running[0])
            web_command = [fairrent, "web", "--port", str(WEB_PORT), "--api-port", str(API_PORT)]
            running.append(subprocess.Popen(web_command, cwd=base, env=env))  # noqa: S603
            running[0].wait()
            raise SystemExit("e2e: the API stopped")
        finally:
            for program in running:
                program.terminate()
            for program in running:
                try:
                    program.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    program.kill()
            state.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
