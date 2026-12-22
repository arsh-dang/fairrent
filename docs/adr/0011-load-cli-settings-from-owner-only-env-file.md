# 11. Load CLI settings from an owner-only env file through a stdlib allowlist parser

Date: 2026-12-21
Status: Accepted (decision K7, user); allowlist widened by ADR-0017

## Context
CLAUDE.md says secrets live only in the env file at the repo root, but nothing in the program loaded it: `cli.py` passed `os.environ` to the settings checks, the loaders and `fairrent ask`, so a value in the file never reached a process. The agent that develops the project may not read that file and the Bash guard blocks any command that names it, so the program has to read it itself.

## Decision
- A stdlib module `fairrent/envfile.py`, called once from `cli.main`, merges the allowed keys from the file in the current directory into a copy of the real environment. It never writes to `os.environ`, and it is imported only by `cli.py` (a test checks this).
- Allowlist, no wildcard: MODEL_PROVIDER, MODEL_NAME, GEMINI_API_KEY, FAIRRENT_DB_HOST, FAIRRENT_DB_PORT, FAIRRENT_DB_NAME, FAIRRENT_DB_SSLMODE, FAIRRENT_LOADER_PASSWORD, FAIRRENT_TOOLS_PASSWORD, FAIRRENT_API_PASSWORD. Any other key is ignored with a note that names the key only, so MODEL_TIER, ALLOW_REAL_USER_DATA and GEMINI_PAID_CONFIRMED can never come from the file. Widening the list needs a new decision. ADR-0017 adds FAIRRENT_API_TOKEN and FAIRRENT_APPROVER.
- A key already in the real environment wins, even if its value is empty.
- File checks: opened with O_NOFOLLOW in the current directory only (no search, no path from a variable); a regular file owned by the current user with no group or other permission bits (0600); at most 64 KiB; strict UTF-8 without NUL. A missing file is silently ignored (not an error, no note: `fetch` would print it every run). A FIFO or other non-regular file is refused without blocking (the open is non-blocking). The file is read in a loop up to the cap, and split on newlines only.
- Parsing: plain `KEY=VALUE`; no `export`, no expansion, no escapes, no inline comments, no multiline values, no duplicate keys; one matching pair of outer quotes is removed. Errors name the line number or the key, never line text or a value.
- The redactor is built from the merged mapping, so file values are scrubbed from logs and errors. The MCP data server child still receives only `dbconfig.TOOLS_ENV` plus PATH (`ask.stdio_tools`), so the model key and the loader and API passwords never reach it.

## Options considered
- python-dotenv: a new dependency, variable expansion on by default, writes into `os.environ`, and no file-permission checks, so it would need wrapping anyway. Rejected.
- A `--env-file PATH` flag: lets a flag point at any file, and the Bash guard blocks the file name in the agent's commands. Rejected.
- The person exports the values before each run: no code, but it is manual and the shell `source` step runs shell code. Rejected by the user.

## Consequences
- Settings work from a plain `uv run fairrent ...`, and a missing or unsafe file fails with the key or line only.
- Real downside: a file with mode 0644 stops every command, including `fetch` and `import` that need no secrets, until `chmod 600` is run (intended; fail closed). The check is "no group or other permission bits", so 0400 also passes.
- Tests never read the real file: an autouse fixture points the loader at an empty directory; the loader's own tests use fake files.
- Real downside: the loader is about 120 lines we own and must keep correct.
- DECISION K8: nobody reads the file any other way (no ad-hoc scripts importing the loader). `fairrent doctor` diagnoses settings instead: per key absent / empty / ok / too short, the file check, and per-role database reachability, never a value.
- Reversible: yes. Only `cli.py` calls it.

## Amendment (2026-12-22, decision K32, user)
`fairrent web` passes `FAIRRENT_API_TOKEN` to one child process, the frontend server (ADR-0019), with `PATH`, `HOME` and two port numbers. No other setting reaches it.
