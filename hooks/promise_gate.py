#!/usr/bin/env python3
"""Stop hook: a promise about the future needs a line in a to-do file.

"I'll check the first run on Thursday" is easy to say in a session that will not exist on
Thursday. If the final answer contains such a promise and this turn wrote no WAIT line, the
answer is sent back once with the format to use:

    - [ ] WAIT <what> | condition: <checkable> | review-by: YYYY-MM-DD | then: <action>

`harness.py weekly` lists the WAIT lines that are due. Asks once for each message from the user, then lets go.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

try:
    from ledger import log
except ImportError:
    def log(*_args, **_kwargs):
        pass

SOON = (r"(?:(?:once|as soon as)(?! you\b| your\b)|tomorrow|later|next (?:week|time|run)|tonight"
        r"|in (?:an?|\d+) (?:hour|minute|day|week)s?|on (?:mon|tues|wednes|thurs|fri|satur|sun)day)")
LATER = SOON[:-1] + r"|(?:when|after)(?! you\b| your\b))"
DO = (r"(?:check|verify|confirm|update|fix|run|rerun|retry|follow|report|come back|get back|send|review|look|revisit|monitor|watch|finish"
      r"|continue|remind|tell|let you know|notify|deliver|post|merge|deploy|clean)")
I_WILL = r"\bI(?:'|\u2019)?(?:ll| will) (?:then |also )?"
# "Once you confirm, I'll deploy" is not caught: the user has to come back first, and then the session is there.
PROMISE = re.compile(
    rf"{I_WILL}{DO}\b[^.\n]{{0,80}}?\b{LATER}\b"
    rf"|\b{SOON}\b[^.\n]{{0,60}}?,? {I_WILL}{DO}\b"
    r"|\bI(?:'|\u2019)?(?:ve| have)? scheduled (?:an?|the) "  # a session timer dies with the session
    r"|\bI(?:'|\u2019)?(?:ve| have)? (?:set up|set) an? [^.\n]{0,20}?(?:reminder|follow-up)(?= (?:for|to|on|at|tomorrow|tonight)\b|[.,!;]|$)"
    r"|(?:等(?!你|一下|陣)|到時|聽日|明天|下週|下星期|遲啲|稍後)[^。\n]{0,20}(?:我會|我再|我就|再幫你)", re.I)
TAIL_BYTES = int(os.environ.get("GUARDRAILS_TAIL_BYTES", 8_000_000))
STATE_DIR = Path(os.environ.get("AGENT_GUARDRAILS_STATE") or Path.home() / ".cache" / "agent-guardrails")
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
    if isinstance(content, list):
        content = next((b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"), None)
    return isinstance(content, str) and not content.lstrip().startswith(("Stop hook feedback", "<task-notification>"))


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
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))  # not the system code page
        lines = []
        transcript = Path(event.get("transcript_path") or "")
        if transcript.is_file():
            with open(transcript, "rb") as fh:  # the end is enough, and a long session must stay fast
                fh.seek(max(0, transcript.stat().st_size - TAIL_BYTES))
                raw_lines = fh.read().decode("utf-8", "ignore").splitlines()
            for raw in raw_lines:
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    lines.append(row)
        text, wrote = last_turn(lines)
        promise = find_promise(event.get("last_assistant_message") or text)
        if not promise or wrote or background_work(lines):
            return 0
        message = next((str(e.get("uuid") or e.get("timestamp") or n) for n, e in reversed(list(enumerate(lines))) if _is_human(e)), "none")
        key = f"{event.get('session_id')}|{message}|{promise if not lines else ''}"
        asked = STATE_DIR / f"promise-{hashlib.sha256(key.encode()).hexdigest()[:16]}.asked"
        if asked.exists():
            return 0  # once for each message from the user
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        asked.touch()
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
