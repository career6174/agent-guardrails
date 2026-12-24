#!/usr/bin/env python3
"""PreToolUse hook: your own guards, written as data instead of code.

Rules live in `guardrail-rules.json` in your Claude Code config folder (or $AGENT_GUARDRAILS_RULES).
One rule is one lesson from one incident:

    {"id": "no-prod-restart",
     "tool": "Bash",
     "pattern": "docker (restart|stop) .*prod",
     "say": "Production is off limits. Report the problem instead.",
     "incident": "2026-01-10: an agent restarted prod to fix a warning; 40 min outage",
     "must_block": ["docker restart prod-db"],
     "must_allow": ["docker ps", "docker restart test-db"],
     "added": "2026-01-10"}

`pattern` is a Python regular expression searched in the tool input (the command for Bash, the
path and content for edits). `must_block` and `must_allow` are the rule's own test: a rule that
fails its test is skipped here and reported by `harness.py check`, so a typo can never lock you out.
"action": "warn" tells the agent without stopping it. Any internal error fails open.
"""
import json
import os
import re
import sys
from pathlib import Path

try:
    from ledger import log
except ImportError:  # copied on its own: still works, just does not log
    def log(*_args, **_kwargs):
        pass


def rules_path() -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return Path(os.environ.get("AGENT_GUARDRAILS_RULES") or config / "guardrail-rules.json")


def subject(tool: str, tool_input: dict) -> str:
    """The text a pattern is matched against."""
    if tool == "Bash":
        return str(tool_input.get("command", ""))
    return "\n".join(str(v) for v in tool_input.values() if isinstance(v, str))


def watches(rule: dict, tool: str) -> bool:
    wanted = str(rule.get("tool") or "Bash")
    return wanted == "*" or bool(re.fullmatch(wanted, tool))


def problems(rule: object) -> list[str]:
    """Why this rule cannot be trusted; empty list = good rule."""
    if not isinstance(rule, dict):
        return ["not an object"]
    found = [f"missing \"{key}\"" for key in ("id", "pattern", "say") if not rule.get(key)]
    if found:
        return found
    try:
        rx = re.compile(rule["pattern"])
        watches(rule, "Bash")
    except (re.error, TypeError) as exc:
        return [f"pattern or tool is not a valid regular expression: {exc}"]
    must_block, must_allow = rule.get("must_block") or [], rule.get("must_allow") or []
    if not isinstance(must_block, list) or not isinstance(must_allow, list):
        return ["must_block and must_allow must be lists"]
    if not must_block:
        found.append("no must_block example: nobody has seen this rule fire")
    if not must_allow:
        found.append("no must_allow example: nobody has checked it lets normal work through")
    found += [f"should block but does not: {s}" for s in must_block if not rx.search(str(s))]
    found += [f"should allow but blocks: {s}" for s in must_allow if rx.search(str(s))]
    return found


def load_rules(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    rules = data.get("rules") if isinstance(data, dict) else data
    return rules if isinstance(rules, list) else []


def first_match(rules: list, tool: str, tool_input: dict) -> dict | None:
    text = subject(tool, tool_input)
    warning = None
    for rule in rules:
        if problems(rule) or not watches(rule, tool):
            continue
        if re.search(rule["pattern"], text):
            if rule.get("action") != "warn":
                return rule
            warning = warning or rule
    return warning


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))  # not the system code page
        tool, tool_input = str(event.get("tool_name")), event.get("tool_input") or {}
        rule = first_match(load_rules(rules_path()), tool, tool_input)
        if not rule:
            return 0
        warn = rule.get("action") == "warn"
        log(f"rule:{rule['id']}", "warn" if warn else "block", subject(tool, tool_input), event.get("session_id", ""))
        message = f"{rule['say']} (rule {rule['id']}" + (f"; why: {rule['incident']})" if rule.get("incident") else ")")
    except Exception:  # noqa: BLE001 - a guard must never crash the agent
        return 0
    if warn:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}}))
        return 0
    print(f"Blocked: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
