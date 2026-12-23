"""Measure the public container's memory under load (ADR-0025): local Docker only.

Build first: `docker build -t fairrent:loadtest .`. Then `uv run python scripts/load_test.py`.
A throwaway Postgres container holds generated rents; the app container shares its network, so the
database is on loopback, and runs under a memory limit. This script stands in for the platform's
proxy: it names the public host and sets each visitor's address. TLS to the database and its
round-trip time are not measured.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import subprocess
import sys
import time
import uuid
from collections import Counter
from typing import Any

import httpx
import psycopg

from fairrent import hosted

IMAGE = "fairrent:loadtest"
DB_IMAGE = "postgres:18@sha256:3a82e1f56c8f0f5616a11103ac3d47e632c3938698946a7ad26da0df1334744a"
DB, APP = "fairrent-load-db", "fairrent-load-app"
DB_PORT, WEB_PORT = 18432, 18080
HOST = f"localhost:{WEB_PORT}"
BASE = f"http://127.0.0.1:{WEB_PORT}"
LIMITS_MB = (512, 1024)
PHASES = (5, 20, 60, 150)  # visitors at once
PHASE_S = 45

# about the size of the real NSW data: leases over 600 postcodes, their suburbs and neighbours
SEED = (
    "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
    "dwelling_code_raw, bedrooms, weekly_rent_aud, source, licence, source_period, row_hash, "
    "dup_seq) SELECT date_trunc('month', now())::date - make_interval(months => 1 + (n / 1800) "
    "% 12), "
    "(2000 + n % 600)::text, CASE WHEN (n / 600) % 3 = 0 THEN 'house' ELSE 'unit' END, "
    "CASE WHEN (n / 600) % 3 = 0 THEN 'H' ELSE 'F' END, 1 + (n / 21600) % 4, 400 + (n * 37) % 700, "
    "'nsw_bonds', 'CC BY 4.0', '2026-11', lpad(to_hex(n), 64, '0'), 1 "
    "FROM generate_series(1, 900000) AS n",
    "INSERT INTO rent.suburb_postcode SELECT CASE WHEN (n / 600) % 3 = 0 THEN 'VIC' ELSE 'NSW' "
    "END, "
    "lpad(n::text, 5, '0'), 'Suburb ' || n, 'suburb ' || n, (2000 + n % 600)::text, "
    "1000000, 1, true, '2021' FROM generate_series(1, 9000) AS n",
    "INSERT INTO rent.postcode_adjacency SELECT 'NSW', (2000 + n)::text, "
    "(2000 + (n + d) % 600)::text, 100, '2021' FROM generate_series(0, 599) AS n, "
    "generate_series(1, 6) AS d",
)


def docker(*args: str, check: bool = True) -> str:
    program = shutil.which("docker")
    if not program:
        raise SystemExit("load test: docker not found")
    done = subprocess.run([program, *args], capture_output=True, text=True, check=False)  # noqa: S603
    if check and done.returncode:
        raise SystemExit(f"docker {args[0]} failed: {done.stderr[-500:]}")
    return done.stdout


def connect(user: str, dbname: str = "fairrent") -> psycopg.Connection[Any]:
    return psycopg.connect(
        host="127.0.0.1", port=DB_PORT, user=user, dbname=dbname, autocommit=True
    )


def database(env: dict[str, str]) -> None:
    ports = ["-p", f"127.0.0.1:{DB_PORT}:5432", "-p", f"127.0.0.1:{WEB_PORT}:8080"]
    docker("run", "-d", "--name", DB, "-e", "POSTGRES_HOST_AUTH_METHOD=trust", *ports, DB_IMAGE)
    for _ in range(60):
        time.sleep(1)
        try:
            with connect("postgres", "postgres") as conn:
                conn.execute("CREATE ROLE hosted_admin LOGIN CREATEROLE NOSUPERUSER")
                conn.execute("CREATE DATABASE fairrent OWNER hosted_admin")
            break
        except psycopg.OperationalError:
            continue
    else:
        raise SystemExit("load test: the database did not start")
    with connect("hosted_admin") as admin:
        hosted.apply_hosted(admin, env)
    with connect("postgres") as conn:
        for statement in SEED:
            conn.execute(statement.encode())
        conn.execute("ANALYZE")


PROCESSES = (
    "for p in /proc/[0-9]*; do "
    "r=$(awk '/^VmRSS/{print int($2/1024)}' $p/status 2>/dev/null); "
    "[ -n \"$r\" ] && [ $r -gt 20 ] && echo \"$r MiB $(tr '\\0' ' ' < $p/cmdline | cut -c1-60)\"; "
    "done; true"
)


class Memory:
    """The container's working set (current use less file cache that can be dropped), sampled."""

    def __init__(self) -> None:
        self.peak = 0.0
        self.processes: list[str] = []  # resident MiB by process, at about the peak

    def read(self) -> float:
        script = "cat /sys/fs/cgroup/memory.current; grep '^inactive_file ' "
        script += "/sys/fs/cgroup/memory.stat"
        out = docker("exec", APP, "sh", "-c", script, check=False).split()
        if len(out) != 3:
            return 0.0
        used = (int(out[0]) - int(out[2])) / 1048576  # MiB
        if used > self.peak + 10:
            self.processes = docker("exec", APP, "sh", "-c", PROCESSES, check=False).split("\n")
        self.peak = max(self.peak, used)
        return used

    async def watch(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await asyncio.to_thread(self.read)
            await asyncio.sleep(0.5)


async def visit(
    client: httpx.AsyncClient, number: int, seen: Counter[str], took: list[float]
) -> None:
    """One visitor, from the landing page to an approved report."""
    headers = {
        "host": HOST,
        "origin": f"https://{HOST}",
        "fly-client-ip": f"10.{number >> 16 & 255}.{number >> 8 & 255}.{number & 255}",
        "cookie": f"__Host-fairrent={secrets.token_hex(32)}",
    }

    async def ask(method: str, path: str, **kw: Any) -> httpx.Response:
        kw["headers"] = headers | kw.pop("headers", {})
        answer = await client.request(method, path, **kw)
        seen[f"{method} {answer.status_code}"] += 1
        return answer

    await ask("GET", "/")
    body = {
        "request": {
            "area_text": str(2000 + number % 600),
            "bedrooms": 1 + number % 4,
            "dwelling_type": "unit",
            "asking_weekly_rent_aud": 500 + number % 500,
        }
    }
    for _ in range(40):  # the server takes two runs at once: wait for a place, as a person would
        made = await ask("POST", "/api/runs", json=body,
                         headers={"idempotency-key": str(uuid.uuid4())})  # fmt: skip
        if made.status_code == 202:
            break
        await asyncio.sleep(1)
    else:
        seen["gave up"] += 1
        return
    run, started = f"/api/runs/{made.json()['run_id']}", time.monotonic()
    async with client.stream("GET", f"{run}/events", headers=headers) as stream:
        seen[f"events {stream.status_code}"] += 1
        async for _line in stream.aiter_lines():
            pass
    for _ in range(60):
        state = (await ask("GET", run)).json()
        if state.get("status") != "running":
            break
        await asyncio.sleep(0.5)
    if state.get("status") == "awaiting_approval":
        decided = {"decision": "approve", "draft_version": state["draft_version"]}
        await ask("POST", f"{run}/decision", json=decided)
        for _ in range(60):
            state = (await ask("GET", run)).json()
            if state.get("status") == "approved":
                seen["approved"] += 1
                took.append(time.monotonic() - started)
                return
            await asyncio.sleep(0.5)
    seen[f"ended {state.get('status', 'unreadable')}"] += 1


async def load(memory: Memory) -> list[dict[str, Any]]:
    found, number = [], 0
    limits = httpx.Limits(max_connections=200)
    for visitors in PHASES:
        seen: Counter[str] = Counter()
        took: list[float] = []
        with connect("postgres") as conn:  # one phase's requests must not use up the next one's
            conn.execute("DELETE FROM checkpoints.rate_hits")
        memory.peak = 0.0
        stop, ends = asyncio.Event(), time.monotonic() + PHASE_S
        watcher = asyncio.create_task(memory.watch(stop))

        async def worker(
            client: httpx.AsyncClient, ends: float, seen: Counter[str], took: list[float]
        ) -> None:
            nonlocal number
            while time.monotonic() < ends:
                number += 1
                try:
                    await visit(client, number, seen, took)
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    seen[f"error {type(exc).__name__}"] += 1
                    await asyncio.sleep(1)

        async with httpx.AsyncClient(base_url=BASE, timeout=60, limits=limits) as client:
            await asyncio.gather(*(worker(client, ends, seen, took) for _ in range(visitors)))
        stop.set()
        await watcher
        median = round(sorted(took)[len(took) // 2], 1) if took else None
        found.append(
            {"visitors": visitors, "peak_mib": round(memory.peak), "run_s": median, **dict(seen)}
        )
        print(*[line for line in memory.processes if line], sep="\n  ")
        print(json.dumps(found[-1]), flush=True)
    return found


def main() -> int:
    env = {
        name: secrets.token_urlsafe(32)
        for name in ("FAIRRENT_API_PASSWORD", "FAIRRENT_TOOLS_PASSWORD",
                     "FAIRRENT_PURGE_PASSWORD", "FAIRRENT_API_TOKEN", "FAIRRENT_ADDRESS_SECRET")
    }  # fmt: skip
    app_env = env | {
        "FAIRRENT_DB_HOST": "127.0.0.1",
        "FAIRRENT_DB_NAME": "fairrent",
        "FAIRRENT_PUBLIC_HOST": HOST,
    }
    docker("rm", "-f", APP, DB, check=False)
    try:
        database(env)
        for limit in LIMITS_MB:
            with connect("postgres") as conn:
                conn.execute("TRUNCATE checkpoints.runs, checkpoints.rate_hits, "
                             "checkpoints.checkpoints, checkpoints.checkpoint_blobs, "
                             "checkpoints.checkpoint_writes")  # fmt: skip
            docker("rm", "-f", APP, check=False)
            settings = [part for k, v in app_env.items() for part in ("-e", f"{k}={v}")]
            docker("run", "-d", "--name", APP, "--network", f"container:{DB}",
                   f"--memory={limit}m", f"--memory-swap={limit}m", *settings, IMAGE)  # fmt: skip
            memory = Memory()
            for _ in range(60):
                time.sleep(1)
                try:
                    if httpx.get(f"{BASE}/healthz", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    continue
            else:
                raise SystemExit(f"load test: not up\n{docker('logs', APP)[-2000:]}")
            time.sleep(3)
            print(f"== limit {limit} MiB; idle {memory.read():.0f} MiB", flush=True)
            asyncio.run(load(memory))
            state = json.loads(docker("inspect", APP))[0]["State"]
            events = docker("exec", APP, "cat", "/sys/fs/cgroup/memory.events", check=False)
            print(f"running={state['Running']} oom_killed={state['OOMKilled']} "
                  f"{' '.join(events.split())}", flush=True)  # fmt: skip
            with connect("postgres") as conn:
                row = conn.execute(
                    "SELECT (SELECT count(*) FROM checkpoints.runs), "
                    "(SELECT sum(pg_total_relation_size(c.oid)) FROM pg_class c "
                    " JOIN pg_namespace n ON n.oid = c.relnamespace "
                    " WHERE n.nspname = 'checkpoints' AND c.relkind = 'r'), "
                    "pg_database_size(current_database())"
                ).fetchone()
            assert row  # noqa: S101
            runs, checkpoint_bytes, whole = row
            per_run = checkpoint_bytes // max(runs, 1)
            print(f"runs={runs} checkpoint_bytes={checkpoint_bytes} (~{per_run} a run) "
                  f"database_bytes={whole}")  # fmt: skip
            problems = [line for line in docker("logs", APP).splitlines() if "rror" in line]
            print(f"log lines naming an error: {len(problems)}", *problems[:5], sep="\n  ")
    finally:
        docker("rm", "-f", APP, DB, check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
