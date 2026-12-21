"""PreToolUse hook for Bash: block commands that touch the secrets files.

Blocks `.env`, `.env.<anything>` and `.envrc` in the command text. `.env.example` is allowed.
Fails closed: any problem reading or parsing the hook input blocks the command (exit 2).
Limits: it matches text only, so it cannot catch obfuscation (quote-splitting, globs, variables)
or a script that opens the file. Redaction and the Read deny rules are the other layers.
"""

import json
import re
import sys

PATTERN = re.compile(r"\.env(rc)?\b")


def blocked(command: str) -> bool:
    return bool(PATTERN.search(command.replace(".env.example", "")))


def main() -> int:
    try:
        data = json.load(sys.stdin)
        command = data["tool_input"]["command"]
        if not isinstance(command, str):
            raise TypeError("command is not a string")
    except Exception:  # noqa: BLE001  fail closed on anything unexpected
        print("Blocked: hook could not read the command (failing closed).", file=sys.stderr)
        return 2
    if blocked(command):
        print("Blocked: commands touching .env or .envrc are not allowed.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
