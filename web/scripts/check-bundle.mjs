// Builds with a made-up token and searches the output: the token must appear nowhere at all, and
// its variable's name in nothing that is sent to the browser (ADR-0019).
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, sep } from "node:path";
import { fileURLToPath } from "node:url";

const CANARY = "canary-token-0123456789abcdefghijklmnopqrstuv";
const NAME = "FAIRRENT_API_TOKEN";
const root = fileURLToPath(new URL("..", import.meta.url));
const output = join(root, ".next");

execFileSync("pnpm", ["run", "build"], {
  cwd: root,
  stdio: "inherit",
  env: { ...process.env, [NAME]: CANARY },
});

function files(folder) {
  return readdirSync(folder).flatMap((entry) => {
    const path = join(folder, entry);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const built = files(output).filter((path) => !path.startsWith(join(output, "cache") + sep));
const sent = built.filter((path) => path.startsWith(join(output, "static") + sep));
if (sent.length === 0) throw new Error("no browser files were built, so nothing was checked");
const holds = (path, text) => readFileSync(path).includes(text);
const found = [
  ...built.filter((path) => holds(path, CANARY)).map((path) => `token value in ${path}`),
  ...sent.filter((path) => holds(path, NAME)).map((path) => `token name in ${path}`),
];
for (const name of ["AGENTS.md", "CLAUDE.md"]) {
  if (existsSync(join(root, name))) found.push(`${name} was written by the build`);
}
if (found.length > 0) {
  console.error(found.join("\n"));
  process.exit(1);
}
console.log(`token not found: ${built.length} built files, ${sent.length} sent to the browser`);
