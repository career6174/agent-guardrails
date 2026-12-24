#!/usr/bin/env python3
"""Keep a harness alive: test it, review it, add to it, prune it. Standard library only.

    python3 harness.py check                 fire every guard with a bad and a good example
    python3 harness.py weekly [folder ...]   ten-minute review: what to add, remove or chase
    python3 harness.py add-rule ...          turn an incident into a guard, without writing code
    python3 harness.py try '<command>'       would this command be stopped? (it is not run)
    python3 harness.py rules                 list your rules with age and hit count

Why this exists: a harness decays. Hooks fail quietly, rules outlive their reason, instruction
files only grow, and promises expire unread. Each command answers one of those.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "hooks"))
import correction_log  # noqa: E402
import ledger  # noqa: E402
import rule_guard  # noqa: E402

DAY = 86400
D = "r" + "m"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "_attic", "_Attic"}
WAIT = re.compile(r"^\s*[-*]\s*\[ \]\s*WAIT\b\s*(.*)$")
REVIEW_BY = re.compile(r"review-by:\s*(\d{4}-\d{2}-\d{2})")
FENCE = re.compile(r"^\s*(```|~~~)")
BUDGET_TOKENS = 2500  # soft limit for text loaded into every session
OLD_RULE_DAYS = 90


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


# ---------------------------------------------------------------- check

def _transcript(folder: str, *blocks: dict) -> str:
    target = Path(folder) / "transcript.jsonl"
    rows = [{"type": "user", "message": {"content": "go"}}]
    rows += [{"type": "assistant", "message": {"content": [b]}} for b in blocks]
    target.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return str(target)


def canaries(folder: str) -> list[tuple[str, dict, dict]]:
    """(hook, event it must stop, event it must let through)."""
    def bash(command: str) -> dict:
        return {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "canary"}
    write = {"type": "tool_use", "name": "Write", "input": {"file_path": "report.html"}}
    review = {"type": "tool_use", "name": "Agent", "input": {"subagent_type": "reviewer"}}
    todo = {"type": "tool_use", "name": "Edit", "input": {
        "new_string": "- [ ] WAIT first run | condition: log exists | review-by: 2030-01-01 | then: read it"}}
    said = {"type": "text", "text": "I'll check the first run on Thursday."}
    os.makedirs(folder + "/a"), os.makedirs(folder + "/b"), os.makedirs(folder + "/c"), os.makedirs(folder + "/d")
    return [
        ("safe_delete_guard.py", bash(f"{D} -rf ./data"), bash("ls ./data")),
        ("review_gate.py", {"session_id": "canary", "transcript_path": _transcript(folder + "/a", write)},
         {"session_id": "canary", "transcript_path": _transcript(folder + "/b", write, review)}),
        ("promise_gate.py", {"session_id": "canary", "transcript_path": _transcript(folder + "/c", said)},
         {"session_id": "canary", "transcript_path": _transcript(folder + "/d", todo, said)}),
    ]


def fire(hook: str, event: dict, env: dict) -> bool:
    """Run a hook the way Claude Code does; True if it stopped or warned the agent."""
    proc = subprocess.run([sys.executable, str(REPO / "hooks" / hook)], input=json.dumps(event), text=True,
                          capture_output=True, env=env, encoding="utf-8")
    return proc.returncode == 2 or '"decision": "block"' in proc.stdout or "(rule " in proc.stdout


def rule_event(rule: dict, text: str) -> dict | None:
    """A tool call that contains one of the rule's own examples; None if no tool name can be worked out."""
    wanted = str(rule.get("tool") or "Bash")
    candidates = ["Bash", *re.findall(r"\w+", wanted)]
    tool = next((t for t in candidates if rule_guard.watches(rule, t)), None)
    if tool is None:
        return None
    return {"tool_name": tool, "tool_input": {"command" if tool == "Bash" else "file_path": text}, "session_id": "canary"}


def check(_args: argparse.Namespace) -> int:
    ok = True

    def line(good: bool, text: str) -> None:
        nonlocal ok
        ok &= good
        print(f"  {'ok  ' if good else 'FAIL'} {text}")

    print("Guards (each is fired with one bad and one good example)")
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "AGENT_GUARDRAILS_STATE": tmp, "REPEAT_GUARD_DIR": tmp, "REVIEW_GATE_DIR": tmp}
        for hook, bad, good in canaries(tmp):
            stopped, passed = fire(hook, bad, env), not fire(hook, good, env)
            line(stopped and passed, f"{hook}: stops the bad one: {stopped}, lets the good one through: {passed}")
        event = {"tool_name": "Bash", "tool_input": {"command": "curl -s localhost:1"}, "session_id": "canary"}
        results = [fire("repeat_guard.py", event, {**env, "REPEAT_GUARD_WARN": "3", "REPEAT_GUARD_BLOCK": "5"}) for _ in range(5)]
        line(results == [False] * 4 + [True], "repeat_guard.py: lets 4 identical calls through, stops the 5th")

    rules_file = rule_guard.rules_path()
    print(f"Your rules ({rules_file})")
    try:
        rules = rule_guard.load_rules(rules_file)
    except (OSError, ValueError) as exc:
        line(False, f"cannot be read, so no rule is active: {exc}")
        rules = []
    if not rules and ok:
        print("  none yet. After the next incident: harness.py add-rule --help")
    for rule in rules:
        found = rule_guard.problems(rule)
        name = rule.get("id", "?") if isinstance(rule, dict) else "?"
        if not found:  # and through the real hook, together with all the other rules
            with tempfile.TemporaryDirectory() as tmp:
                env = {**os.environ, "AGENT_GUARDRAILS_STATE": tmp}
                found = [f"did not fire in the hook on: {s}" for s in rule["must_block"]
                         if rule_event(rule, s) and not fire("rule_guard.py", rule_event(rule, s), env)]
            note = "" if rule_event(rule, "x") else f" (examples checked; not fired, because \"{rule.get('tool')}\" names no single tool)"
            line(not found, f"{name}" + (f": {'; '.join(found)}" if found else note))
        else:
            line(False, f"{name}: skipped, {'; '.join(found)}")
    print("All good." if ok else "Something is not working. A guard that fails is silent in daily use, so fix it now.")
    return 0 if ok else 1


# ---------------------------------------------------------------- weekly

def read_events() -> list[dict]:
    rows = []
    for file in (ledger.path().with_name("events.old.jsonl"), ledger.path()):
        if not file.is_file():
            continue
        for raw in file.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and isinstance(row.get("ts"), (int, float)):
                rows.append(row)
    return rows


def todo_files(roots: list[Path]) -> list[Path]:
    found = []
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            found += [Path(folder) / f for f in files if f.lower() in ("todo.md", "tasks.md")]
    return sorted(set(found))


def promises(files: list[Path], today: dt.date) -> tuple[list[str], int]:
    """(lines that need attention, number still waiting quietly)."""
    due, quiet = [], 0
    for file in files:
        fenced = False
        for number, text in enumerate(file.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if FENCE.match(text):
                fenced = not fenced
            match = None if fenced else WAIT.match(text)
            if not match:
                continue
            what, date = match.group(1).split("|")[0].strip(), REVIEW_BY.search(text)
            try:
                when = dt.date.fromisoformat(date.group(1)) if date else None
            except ValueError:
                when = None
            if when is None:
                due.append(f"{file}:{number}  has no date, write it as \"review-by: {today + dt.timedelta(days=7)}\": {what}")
            elif when <= today:
                due.append(f"{file}:{number}  due {when}: {what}")
            else:
                quiet += 1
    return due, quiet


def tokens(text: str) -> int:
    """Rough size: about 4 Latin characters or 1 CJK character per token."""
    cjk = len(re.findall(r"[\u3000-\u9fff\uf900-\uffef]", text))
    return cjk + (len(text) - cjk) // 4


def dead_paths(text: str, base: Path) -> list[str]:
    """File paths named in an instruction file that no longer exist."""
    out = []
    named = re.findall(r"`((?:~|\.{1,2})?/[^`\s<>*{}$]+\.[A-Za-z]{1,5})`", text)
    linked = re.findall(r"\]\((?!\w+:|#)([^)\s#<>]+)", text)
    for raw in named + linked:
        target = Path(raw).expanduser()
        if not (target if target.is_absolute() else base / target).exists():
            out.append(raw)
    return sorted(set(out))


def clusters(corrections: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for row in corrections:
        for group in groups:
            if correction_log.similarity(group[0].get("detail", ""), row.get("detail", "")) >= correction_log.SIMILAR:
                group.append(row)
                break
        else:
            groups.append([row])
    return sorted((g for g in groups if len(g) > 1), key=len, reverse=True)


def rule_age(rule: dict, today: dt.date) -> int | None:
    try:
        return (today - dt.date.fromisoformat(str(rule.get("added")))).days
    except ValueError:
        return None


def weekly(args: argparse.Namespace) -> int:
    now, today = time.time(), dt.date.today()
    roots = [Path(p).expanduser() for p in (args.folders or ["."])]
    events = read_events()
    recent = [e for e in events if e["ts"] >= now - args.days * DAY]
    actions = []
    print(f"# Harness review, {today} (last {args.days} days)\n")

    print("## 1. What the guards did")
    guards = sorted({str(e.get("guard")) for e in events if e.get("guard") != "correction"})
    if not guards:
        print("Nothing logged yet.")
    for guard in guards:
        mine = [e for e in recent if e.get("guard") == guard]
        last = max(e["ts"] for e in events if e.get("guard") == guard)
        print(f"- {guard}: {len(mine)} (last fired {dt.date.fromtimestamp(last)})")
        for event in mine[-args.show:]:
            print(f"    - {event.get('action')}: {str(event.get('detail'))[:100]!r}")
    if any(e.get("guard") != "correction" for e in recent):
        print("Read the examples. Any that stopped normal work: loosen the rule and add the example to must_allow.")

    print("\n## 2. Corrections you had to make twice")
    groups = [g for g in clusters([e for e in events if e.get("guard") == "correction"])
              if max(e["ts"] for e in g) >= now - args.days * DAY]  # fixed ones drop off by themselves
    for group in groups[:5]:
        print(f"- {len(group)}x, still happening this week: {group[-1].get('detail', '')[:120]!r}")
        actions.append(f"Encode a repeated correction as a check: {group[-1].get('detail', '')[:60]!r}")
    if not groups:
        print("None.")

    print("\n## 3. Promises that are due")
    due, quiet = promises(todo_files(roots), today)
    for item in due:
        print(f"- {item}")
        actions.append(f"Do it, re-date it, or strike it: {item}")
    print(f"{len(due)} due, {quiet} still waiting.")

    print("\n## 4. Rules to question")
    try:
        rules = [r for r in rule_guard.load_rules(rule_guard.rules_path()) if isinstance(r, dict)]
    except (OSError, ValueError) as exc:
        rules = []
        actions.append(f"rules.json cannot be read, so no rule is active: {exc}")
    questioned = 0
    for rule in rules:
        hits, age = sum(e.get("guard") == f"rule:{rule.get('id')}" for e in events), rule_age(rule, today)
        if rule_guard.problems(rule):
            actions.append(f"Rule {rule.get('id')} fails its own examples and is switched off. Run: harness.py check")
        elif not hits and age is not None and age >= OLD_RULE_DAYS:
            questioned += 1
            print(f"- {rule.get('id')}: {age} days old, never fired. Why it exists: {rule.get('incident', 'not recorded')}")
            actions.append(f"Keep or delete rule {rule.get('id')} (never fired in {age} days)")
    print(f"{len(rules)} rules, {questioned} never fired in {OLD_RULE_DAYS}+ days.")

    print("\n## 5. What every session pays for")
    total = 0
    for file in [config_dir() / "CLAUDE.md"] + [r / "CLAUDE.md" for r in roots]:
        if not file.is_file():
            continue
        text = file.read_text(encoding="utf-8", errors="ignore")
        total += tokens(text)
        print(f"- {file}: about {tokens(text)} tokens, {len(text.splitlines())} lines")
        for gone in dead_paths(text, file.parent):
            print(f"    - points to a file that is gone: {gone}")
            actions.append(f"Fix or remove a dead path in {file.name}: {gone}")
    print(f"About {total} tokens loaded into every session (soft limit {BUDGET_TOKENS}).")
    if total > BUDGET_TOKENS:
        actions.append(f"Instruction files are {total} tokens. Move details into files that load on demand, or cut.")

    for old in ledger.path().parent.glob("*"):  # our own small counters, one or two per session
        if re.fullmatch(r"(repeat-.*\.json|review-.*\.count|promise-.*\.asked)", old.name) and old.stat().st_mtime < now - 30 * DAY:
            old.unlink()

    print("\n## Do this week")
    for number, action in enumerate(actions, 1):
        print(f"{number}. {action}")
    if not actions:
        print("Nothing. Close the tab.")
    return 0


# ---------------------------------------------------------------- rules

def add_rule(args: argparse.Namespace) -> int:
    rule = {"id": args.id, "tool": args.tool, "pattern": args.pattern, "say": args.say, "incident": args.incident,
            "must_block": args.must_block, "must_allow": args.must_allow, "added": dt.date.today().isoformat()}
    if args.warn:
        rule["action"] = "warn"
    found = rule_guard.problems(rule)
    if found:
        print("Rule not added. " + "\n".join(found), file=sys.stderr)
        return 1
    path, extra, rules = rule_guard.rules_path(), {}, []
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            extra, rules = (data, data.get("rules", [])) if isinstance(data, dict) else ({}, data)
        if not isinstance(rules, list):
            raise ValueError('"rules" must be a list')
    except (OSError, ValueError) as exc:
        print(f"{path} cannot be used ({exc}). Nothing was changed.", file=sys.stderr)
        return 1
    if any(isinstance(r, dict) and r.get("id") == args.id for r in rules):
        print(f"A rule called {args.id} already exists in {path}. Nothing was changed.", file=sys.stderr)
        return 1
    from install import write_private
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    write_private(path, json.dumps({**extra, "rules": rules + [rule]}, indent=2, ensure_ascii=False) + "\n")
    print(f"Added {args.id} to {path}. Tested on {len(args.must_block)} bad and {len(args.must_allow)} good example(s). "
          "Active from the next tool call. See how it treats a variation: harness.py try '<command>'")
    return 0


def try_command(args: argparse.Namespace) -> int:
    import safe_delete_guard  # here, so that a broken guard cannot stop `check` from reporting it
    reason = safe_delete_guard.check(args.line)
    if reason:
        print(f"BLOCKED by safe_delete_guard: {reason}")
        return 2
    rules = rule_guard.load_rules(rule_guard.rules_path())
    rule = rule_guard.first_match(rules, "Bash", {"command": args.line})
    if rule:
        print(f"{'WARNING' if rule.get('action') == 'warn' else 'BLOCKED'} by rule {rule['id']}: {rule['say']}")
        return 0 if rule.get("action") == "warn" else 2
    print("allowed")
    return 0


def list_rules(_args: argparse.Namespace) -> int:
    events, today = read_events(), dt.date.today()
    for rule in rule_guard.load_rules(rule_guard.rules_path()):
        if isinstance(rule, dict):
            hits, age = sum(e.get("guard") == f"rule:{rule.get('id')}" for e in events), rule_age(rule, today)
            print(f"{rule.get('id')}: {hits} hits, {'?' if age is None else age} days old. {rule.get('incident', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Test, review, extend and prune your harness.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="fire every guard with a bad and a good example").set_defaults(run=check)
    week = sub.add_parser("weekly", help="ten-minute review: what to add, remove or chase")
    week.add_argument("folders", nargs="*", help="project folders to scan for TODO.md and CLAUDE.md (default: here)")
    week.add_argument("--days", type=int, default=7)
    week.add_argument("--show", type=int, default=3, help="examples to print per guard")
    week.set_defaults(run=weekly)
    add = sub.add_parser("add-rule", help="turn an incident into a guard, without writing code")
    add.add_argument("--id", required=True)
    add.add_argument("--pattern", required=True, help="regular expression searched in the tool input")
    add.add_argument("--say", required=True, help="what the agent is told, including what to do instead")
    add.add_argument("--incident", required=True, help="what happened, and what it cost")
    add.add_argument("--must-block", action="append", required=True, help="an example it has to stop (repeatable)")
    add.add_argument("--must-allow", action="append", required=True, help="a similar example it has to let through (repeatable)")
    add.add_argument("--tool", default="Bash", help="tool name, or a regular expression such as Write|Edit")
    add.add_argument("--warn", action="store_true", help="tell the agent instead of stopping it")
    add.set_defaults(run=add_rule)
    one = sub.add_parser("try", help="would this command be stopped? (it is not run)")
    one.add_argument("line", metavar="command", help="the whole command, in quotes")
    one.set_defaults(run=try_command)
    sub.add_parser("rules", help="list your rules with age and hit count").set_defaults(run=list_rules)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
