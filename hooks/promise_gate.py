#!/usr/bin/env python3
"""Stop hook: a promise about the future needs a line in a to-do file.

"I'll check the first run on Thursday" is easy to say in a session that will not exist on
Thursday. If the final answer contains such a promise and this turn wrote no WAIT line, the
answer is sent back once with the format to use:

    - [ ] WAIT <what> | condition: <checkable> | review-by: YYYY-MM-DD | then: <action>

`harness.py weekly` lists the WAIT lines that are due. Asks once per turn, then lets go.
"""
import json
import re
import sys
from pathlib import Path

try:
    from ledger import log
except ImportError:
    def log(*_args, **_kwargs):
        pass

LATER = (r"(?:once|when|after|as soon as|tomorrow|later|next (?:week|time|run)|tonight|in (?:an?|\d+) (?:hour|minute|day|week)s?"
         r"|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)")
PROMISE = re.compile(
    rf"\bI(?:'|\u2019)?(?:ll| will) (?!be happy|be glad|need)[^.\n]{{0,80}}?\b{LATER}\b"
    rf"|\b{LATER}\b[^.\n]{{0,60}}?,? I(?:'|\u2019)?(?:ll| will) (?:check|verify|update|fix|run|follow|report|come back|send|review|look)"
    r"|\bI(?:'|\u2019)?(?:ve| have)? (?:scheduled|set up|set|created) an? [^.\n]{0,30}?(?:check|reminder|follow-up|timer)\b"  # a timer dies with the session
    r"|(?:等|到時|之後|聽日|明天|下週|下星期|遲啲|稍後)[^。\n]{0,20}(?:我會|我再|我就|再幫你)", re.I)
WAIT_LINE = re.compile(r"\bWAIT\b[^\n]*review-by:\s*\d{4}-\d{2}-\d{2}")
STARTED = re.compile(r"(?:agentId|running in background with ID): ?([A-Za-z0-9_-]+)")
FINISHED = re.compile(r'<task-id>([A-Za-z0-9_-]+)</task-id>|"task_id": "([A-Za-z0-9_-]+)"')
QUOTED = re.compile(r"```.*?```|`[^`\n]*`|^>.*$", re.S | re.M)


def find_promise(text: str) -> str | None:
    match = PROMISE.search(QUOTED.sub(" ", text))
    return match.group(0).strip() if match else None


def _is_human(entry: dict) -> bool:
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "text" for b in content)


def background_work(lines: list[dict]) -> bool:
    """Is a subagent or background command still running? Then "I'll tell you when it's back" is kept by the session."""
    running: set[str] = set()
    for entry in lines:
        text = json.dumps(entry, ensure_ascii=False)
        if entry.get("type") == "user" and "tool_result" in text:
            running.update(STARTED.findall(text))
        running.difference_update(name for pair in FINISHED.findall(text) for name in pair)
    return bool(running)


def last_turn(lines: list[dict]) -> tuple[str, bool]:
    """(final text, did a tool call in this turn write a WAIT line)."""
    text, wrote = "", False
    for entry in lines:
        if _is_human(entry):
            text, wrote = "", False
            continue
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") != "assistant" or not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                text = block.get("text") or text
            elif block.get("type") == "tool_use":
                values = "\n".join(str(v) for v in (block.get("input") or {}).values())
                wrote = wrote or bool(WAIT_LINE.search(values))
    return text, wrote


def main() -> int:
    try:
        event = json.load(sys.stdin)
        if event.get("stop_hook_active"):
            return 0
        lines = []
        transcript = Path(event.get("transcript_path") or "")
        if transcript.is_file():
            for raw in transcript.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    lines.append(json.loads(raw))
                except json.JSONDecodeError:
                    continue
        text, wrote = last_turn(lines)
        promise = find_promise(event.get("last_assistant_message") or text)
        if not promise or wrote or background_work(lines):
            return 0
        log("promise_gate", "block", promise, event.get("session_id", ""))
    except Exception:  # noqa: BLE001 - never trap the user because the guard itself broke
        return 0
    print(json.dumps({"decision": "block", "reason":
        f'You promised something for later ("{promise}") but nothing will remember it. Add a line to the '
        "project's TODO.md: `- [ ] WAIT <what> | condition: <checkable> | review-by: YYYY-MM-DD | then: <action>`. "
        "If it is not a promise, or you can do it now, say so or do it, then finish."}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
