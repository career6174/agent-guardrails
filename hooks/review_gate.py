#!/usr/bin/env python3
"""Stop hook: the agent may not say "done" on a deliverable until an independent reviewer ran.

Reads the session transcript (JSONL). If the agent wrote/edited a file matching DELIVERABLE
after the last `reviewer` subagent launch, block the stop and tell it to get a review.

Loop safety: at most MAX_BLOCKS blocks for each message from the user, whatever is pending. Then the
gate lets go until the next message, so a broken reviewer or an endless review-and-edit loop cannot trap anyone.
"""
import hashlib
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

DELIVERABLE = re.compile(os.environ.get("REVIEW_GATE_PATTERN", r"\.(html|py|sql|ipynb)$"))
REVIEWER = os.environ.get("REVIEW_GATE_AGENT", "reviewer")
MAX_BLOCKS = int(os.environ.get("REVIEW_GATE_MAX_BLOCKS", 3))
STATE_DIR = Path(os.environ.get("REVIEW_GATE_DIR", Path.home() / ".cache" / "agent-guardrails"))
TAIL_BYTES = int(os.environ.get("GUARDRAILS_TAIL_BYTES", 30_000_000))
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}


def _is_reviewer(agent: object) -> bool:
    """Match "reviewer" and the name it gets when this repo is installed as a plugin."""
    return agent in (REVIEWER, "agent-guardrails:" + REVIEWER)


def last_message_id(lines: list[dict]) -> str:
    """Something unique to the user's latest message. Not a count: only the end of a long transcript is read."""
    latest = "none"
    for number, entry in enumerate(lines):
        if entry.get("type") == "user" and not entry.get("isMeta"):
            content = (entry.get("message") or {}).get("content")
            if isinstance(content, list):
                content = next((b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"), None)
            if isinstance(content, str) and not content.lstrip().startswith(("Stop hook feedback", "<task-notification>")):
                latest = str(entry.get("uuid") or entry.get("timestamp") or number)
    return latest


def needs_review(lines: list[dict]) -> tuple[list[str], int]:
    """Return (deliverable paths written after the last reviewer run, number of reviewer runs)."""
    pending: list[str] = []
    reviews = 0
    for entry in lines:
        content = entry.get("message", {}).get("content", [])
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name, inp = block.get("name"), block.get("input", {}) or {}
            path = inp.get("file_path") or inp.get("notebook_path") or ""
            if name in WRITE_TOOLS and DELIVERABLE.search(path):
                pending.append(path)
            elif name in ("Agent", "Task") and _is_reviewer(inp.get("subagent_type")):
                pending.clear()
                reviews += 1
    return sorted(set(pending)), reviews


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))  # not the system code page
        path = Path(event.get("transcript_path", ""))
        if not path.is_file():
            return 0
        lines = []
        with open(path, "rb") as fh:  # a very long session is read from the end, so the gate stays fast
            fh.seek(max(0, path.stat().st_size - TAIL_BYTES))
            raw_lines = fh.read().decode("utf-8", "ignore").splitlines()
        for raw in raw_lines:
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                lines.append(row)
        pending, _reviews = needs_review(lines)
        if not pending:
            return 0
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(f"{event.get('session_id')}|{last_message_id(lines)}".encode()).hexdigest()[:16]
        counter = STATE_DIR / f"review-{key}.count"
        n = int(counter.read_text() or 0) if counter.exists() else 0
        if n >= MAX_BLOCKS:
            return 0  # let go until the user's next message
        counter.write_text(str(n + 1))
        log("review_gate", "block", ", ".join(pending), event.get("session_id", ""))
    except Exception:  # noqa: BLE001 - never trap the user because the guard itself broke
        return 0
    print(json.dumps({"decision": "block", "reason":
        f"Unreviewed deliverables: {', '.join(pending)}. Launch the `{REVIEWER}` subagent, "
        "apply its fixes, then finish."}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
