"""Shared event log for the hooks: one JSON line per block, nudge or correction.

Kept separate so each hook still works when copied on its own: they import this inside a try.
Nothing leaves the machine. `harness.py weekly` reads the file; delete it any time.
"""
import json
import os
import time
from pathlib import Path


MAX_BYTES = 5_000_000


def path() -> Path:
    base = os.environ.get("AGENT_GUARDRAILS_STATE") or Path.home() / ".cache" / "agent-guardrails"
    return Path(base) / "events.jsonl"


def log(guard: str, action: str, detail: str = "", session: str = "") -> None:
    """Append one event. Never raises: losing a log line must not affect the agent."""
    try:
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": int(time.time()), "guard": guard, "action": action,
               "detail": str(detail)[:300], "session": str(session)[:64]}
        if target.exists() and target.stat().st_size > MAX_BYTES:
            os.replace(target, target.with_name("events.old.jsonl"))  # one older file is kept, then overwritten
        if not target.exists():
            target.touch(mode=0o600)  # it holds commands and prompts, so keep it private
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
