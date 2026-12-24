#!/usr/bin/env python3
"""Replay your own past commands through the guards: what would have been stopped?

    python3 evals/replay.py                            all transcripts in your Claude Code folder, last 14 days
    python3 evals/replay.py --days 30 --show 50        print up to 50 stopped commands so you can judge them

Do this before you trust a guard and after you change one. Read-only, nothing leaves your machine.
Your rules in guardrail-rules.json are replayed too.
"""
import argparse
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))
import rule_guard  # noqa: E402
import safe_delete_guard  # noqa: E402


def commands(folder: Path, since: float, limit_seconds: float):
    """Yield (session file, command) for every Bash call in the transcripts."""
    files = []
    for path in folder.rglob("*.jsonl"):
        try:
            if path.stat().st_mtime >= since:
                files.append(path)
        except OSError:  # a session that was cleaned up, or a broken link
            continue
    random.Random(1).shuffle(files)  # if time runs out, what was read is a random sample of sessions
    stop = time.time() + limit_seconds
    for number, file in enumerate(files):
        if time.time() > stop:
            print(f"stopped after {number} of {len(files)} transcripts (time limit)", file=sys.stderr)
            return
        seen = set()  # resumed sessions repeat earlier lines
        with open(file, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if '"Bash"' not in line:
                    continue
                try:
                    content = (json.loads(line).get("message") or {}).get("content")
                except (json.JSONDecodeError, AttributeError):
                    continue
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("name") == "Bash" and block.get("id") not in seen:
                        seen.add(block.get("id"))
                        command = (block.get("input") or {}).get("command")
                        if isinstance(command, str):
                            yield file, command


def main() -> int:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", nargs="?", type=Path, default=config / "projects")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--show", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=300, help="stop reading after this long")
    parser.add_argument("--json", type=Path, help="also write every stopped command here (private!)")
    args = parser.parse_args()
    rules = [r for r in rule_guard.load_rules(rule_guard.rules_path()) if not rule_guard.problems(r)]
    total, sessions, reasons, stopped = 0, set(), Counter(), []
    for file, command in commands(args.folder, time.time() - args.days * 86400, args.seconds):
        total += 1
        sessions.add(file)
        reason = safe_delete_guard.check(command)
        if not reason:
            rule = rule_guard.first_match(rules, "Bash", {"command": command})
            reason = f"rule {rule['id']}" if rule else None
        if reason:
            reasons[reason] += 1
            stopped.append({"reason": reason, "command": command})
    print(f"{total} commands from {len(sessions)} transcripts; {len(stopped)} would have been stopped"
          + (f" ({1000 * len(stopped) / total:.1f} per 1,000)" if total else ""))
    for reason, count in reasons.most_common():
        print(f"  {count:5}  {reason}")
    for item in random.Random(1).sample(stopped, min(args.show, len(stopped))):
        print(f"  - [{item['reason']}] {' '.join(item['command'].split())[:160]}")
    if args.json:
        args.json.write_text(json.dumps(stopped, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
