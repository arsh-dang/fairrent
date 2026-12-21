import json, re, sys

data = json.load(sys.stdin)
cmd = data.get("tool_input", {}).get("command", "")
cleaned = cmd.replace(".env.example", "")
if re.search(r"\.env\b", cleaned):
    print("Blocked: commands touching .env are not allowed.", file=sys.stderr)
    sys.exit(2)