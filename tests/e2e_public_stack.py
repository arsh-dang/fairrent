"""The public-mode stack for the browser tests (SPEC 15): a hosted database, `serve`, `web`.

`web/e2e-public/platform.mjs` stands in for the hosting platform: it ends TLS and sets the client
address header. No model, no key, no network. Stop it with SIGTERM or Ctrl-C.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

from e2e_stack import REPO, handle_stops, require_free, wait_for_port
from hostedsupport import host_env, hosted_cluster
from pgsupport import connect

API_PORT, WEB_PORT, TLS_PORT = 8791, 3102, 3443


def seed(socket_dir: Path) -> None:
    """Thirty made-up two-bedroom unit lodgements in 2300 over the last six months."""
    month = date.today().replace(day=1)
    months = []
    for _ in range(6):
        month = (month - timedelta(days=1)).replace(day=1)
        months.append(month)
    with connect(socket_dir, "admin") as conn:
        for number in range(30):
            when = months[number % 6]
            conn.execute(
                "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
                "dwelling_code_raw, bedrooms, weekly_rent_aud, source, licence, source_period, "
                "source_updated, row_hash, dup_seq) "
                "VALUES (%s,'2300','unit','F',2,%s,'nsw_bonds','CC BY 4.0',%s,%s,%s,1)",
                (when, 440 + number * 6, when.strftime("%Y-%m"), months[0], f"{number:064x}"),
            )


def certificate(folder: Path) -> None:
    """A self-signed certificate for localhost, gone with the folder."""
    openssl = shutil.which("openssl")
    if not openssl:
        raise SystemExit("e2e: openssl not found")
    subprocess.run(  # noqa: S603
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem"),
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True, timeout=60,
    )  # fmt: skip


def main() -> None:
    handle_stops()
    for port in (API_PORT, WEB_PORT, TLS_PORT):
        require_free(port)
    fairrent, node = shutil.which("fairrent"), shutil.which("node")
    if not fairrent or not node:
        raise SystemExit("e2e: not found: fairrent or node (run through `uv run`)")
    running: list[subprocess.Popen[bytes]] = []
    with hosted_cluster() as base:
        try:
            seed(base)
            certificate(base)
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(base),
                **host_env(base),
                "FAIRRENT_MODE": "public",
                "FAIRRENT_PUBLIC_HOST": f"localhost:{TLS_PORT}",
                "FAIRRENT_API_TOKEN": secrets.token_urlsafe(32),
                "FAIRRENT_ADDRESS_SECRET": secrets.token_urlsafe(32),
            }
            (base / "web").symlink_to(REPO / "web")
            api_command = [fairrent, "serve", "--port", str(API_PORT)]
            running.append(subprocess.Popen(api_command, cwd=base, env=env))  # noqa: S603
            wait_for_port(API_PORT, running[0])
            web_command = [fairrent, "web", "--port", str(WEB_PORT), "--api-port", str(API_PORT)]
            running.append(subprocess.Popen(web_command, cwd=base, env=env))  # noqa: S603
            wait_for_port(WEB_PORT, running[1])
            proxy = [node, str(REPO / "web" / "e2e-public" / "platform.mjs"),
                     str(base), str(TLS_PORT), str(WEB_PORT)]  # fmt: skip
            running.append(subprocess.Popen(proxy, cwd=base, env={"PATH": env["PATH"]}))  # noqa: S603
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


if __name__ == "__main__":
    main()
