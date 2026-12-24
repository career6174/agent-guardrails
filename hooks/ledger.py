"""Shared event log for the hooks: one JSON line per block, nudge or correction.

Kept separate so each hook still works when copied on its own: they import this inside a try.
Nothing leaves the machine. `harness.py weekly` reads the file; delete it any time.
"""
import json
import os
import re
import time
from pathlib import Path


MAX_BYTES = 5_000_000
NAME = r"[\w-]*(?:password|passwd|passphrase|token|secret|api[_-]?key|access[_-]?key)[\w-]*"
SECRET = re.compile(rf"(?i)({NAME}[\"']?\s*[=:]\s*[\"']?|\b(?:password|passphrase|token|api key|secret)\s+is\s+|\bbearer\s+)[^\s\"',;]+"
                    r"|\b(?:sk-|gh[pousr]_|xox[a-z]-|AKIA)[A-Za-z0-9_-]{8,}")


def path() -> Path:
    base = os.environ.get("AGENT_GUARDRAILS_STATE") or Path.home() / ".cache" / "agent-guardrails"
    return Path(base) / "events.jsonl"


def hide_secrets(text: str) -> str:
    """Best effort: a password typed in a command or a correction should not end up in a log."""
    return SECRET.sub(lambda m: f"{m[1]}[hidden]" if m[1] else "[hidden]", text)


def log(guard: str, action: str, detail: str = "", session: str = "") -> None:
    """Append one event. Never raises: losing a log line must not affect the agent."""
    try:
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": int(time.time()), "guard": guard, "action": action,
               "detail": hide_secrets(str(detail))[:300], "session": str(session)[:64]}
        if target.exists() and target.stat().st_size > MAX_BYTES:
            os.replace(target, target.with_name("events.old.jsonl"))  # one older file is kept, then overwritten
        if not target.exists():
            target.touch(mode=0o600)  # it holds commands and prompts, so keep it private
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
