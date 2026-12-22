// Starts the development server and checks what it must never do (ADR-0019): open the Node
// inspector for a caller, serve Next's MCP endpoint, write agent instruction files, or start at all
// with the API token.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { request } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const PORT = 3919;
const NAME = "FAIRRENT_API_TOKEN";

function start(extra) {
  const clean = Object.fromEntries(Object.entries(process.env).filter(([name]) => name !== NAME));
  const child = spawn(
    join(root, "node_modules", ".bin", "next"),
    ["dev", "-H", "127.0.0.1", "-p", String(PORT)],
    {
      cwd: root,
      detached: true,
      env: {
        ...clean,
        ...extra,
        FAIRRENT_WEB_PORT: String(PORT),
        NEXT_TELEMETRY_DISABLED: "1",
      },
    },
  );
  let output = "";
  child.stdout.on("data", (data) => (output += data));
  child.stderr.on("data", (data) => (output += data));
  const stopped = new Promise((done) => child.on("exit", done));
  const stop = async () => {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      // already gone
    }
    await stopped;
  };
  return { stopped, stop, output: () => output };
}

/** GET with a chosen Host header, which fetch() does not allow. */
function get(path, host) {
  return new Promise((resolve, reject) => {
    const call = request({ host: "127.0.0.1", port: PORT, path, headers: { host } }, (answer) => {
      let body = "";
      answer.on("data", (data) => (body += data));
      answer.on("end", () => resolve({ status: answer.statusCode, body }));
    });
    call.setTimeout(60_000, () => call.destroy(new Error("timeout")));
    call.on("error", reject);
    call.end();
  });
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const failures = [];
const expect = (ok, what) => ok || failures.push(what);

// an inherited NODE_ENV must not switch the guard off
for (const inherited of [{}, { NODE_ENV: "production" }, { NODE_ENV: "test" }]) {
  const withToken = start({ ...inherited, [NAME]: "canary-token-0123456789abcdefghijklmnopqrstuv" });
  const exited = await Promise.race([withToken.stopped.then(() => true), sleep(20_000)]);
  expect(exited === true, `the dev server ran with the API token ${JSON.stringify(inherited)}`);
  await withToken.stop();
}

// a stand-in editor: any web page can ask the dev server to open a file, so it must run nothing
const scratch = mkdtempSync(join(tmpdir(), "fairrent-editor-"));
const marker = join(scratch, "editor-ran");
const editor = join(scratch, "editor.sh");
writeFileSync(editor, `#!/bin/sh\ntouch '${marker}'\n`, { mode: 0o755 });

const server = start({ REACT_EDITOR: editor });
try {
  let page;
  for (let tries = 0; tries < 120 && !page; tries += 1) {
    await sleep(500);
    page = await get("/", `127.0.0.1:${PORT}`).catch(() => undefined);
  }
  expect(page?.status === 200, `the page did not load: ${server.output().slice(-500)}`);
  for (const host of ["evil.example", `127.0.0.1:${PORT}`]) {
    const inspector = await get("/__nextjs_attach-nodejs-inspector", host);
    expect(!/ws=|devtools/i.test(inspector.body), `the Node inspector opened for Host ${host}`);
  }
  const file = encodeURIComponent(join(root, "package.json"));
  await get(`/__nextjs_launch-editor?file=${file}&line1=1`, `127.0.0.1:${PORT}`);
  await sleep(2_000);
  expect(!existsSync(marker), "a request made the dev server start an editor");
  const mcp = await get("/_next/mcp", `127.0.0.1:${PORT}`);
  expect(mcp.status === 404, `the MCP endpoint answered ${mcp.status}`);
  expect(!/Debugger listening/.test(server.output()), "a debugger is listening");
} finally {
  await server.stop();
  rmSync(scratch, { recursive: true, force: true });
}
for (const name of ["AGENTS.md", "CLAUDE.md"]) {
  expect(!existsSync(join(root, name)), `${name} was written into web/`);
}

if (failures.length > 0) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("development server: no inspector, no MCP, no agent files, refuses the token");
