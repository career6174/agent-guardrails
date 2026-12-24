#!/usr/bin/env python3
"""UserPromptSubmit hook: notice when the user corrects the agent, and when it is the second time.

First time: the correction is written to the local ledger, nothing else happens.
Second time a similar correction arrives: the agent is told, in one line, that a note did not
work last time and that this one should become a check (see skills/encode-the-fix).
The text stays on your machine. Never blocks; any error is ignored.
"""
import json
import re
import sys
from pathlib import Path

try:
    from ledger import log, path
except ImportError:  # needs the ledger to remember anything
    sys.exit(0)

CORRECTION = re.compile(
    r"\b(?:I (?:already )?told you|(?:as|like) I said|still (?:wrong|broken|not)|not what I asked"
    r"|(?:do not|don't|don\u2019t|never|stop) (?:ever |use|do|make|add|put|delete|remove|send|run|touch|change|commit|push|write)\w*"
    r"|from now on|always (?:use|do|run|check|ask|write))"
    r"|唔好再|不要再|別再|唔准|不准|以後(?:都|唔好|要|不要|請)|一律|講過|說過|又係咁|又這樣", re.I)
STOP = set("the and for with that this you your are was not but have has had from when what why how can will "
           "please just again always never from now said told already".split())
SIMILAR = 0.4
HARNESS = Path(__file__).resolve().parent.parent / "harness.py"


def words(text: str) -> set[str]:
    text = text.lower()
    latin = {w for w in re.findall(r"[a-z0-9_]{3,}", text) if w not in STOP}
    cjk = {run[i:i + 2] for run in re.findall(r"[\u4e00-\u9fff]+", text) for i in range(len(run) - 1)}
    return latin | cjk


def similarity(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def earlier(prompt: str, session: str) -> list[dict]:
    """Past corrections like this one, from other sessions."""
    hits = []
    if not path().exists():
        return hits
    for raw in path().read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            row = json.loads(raw)
            if row.get("guard") == "correction" and row.get("session") != session[:64] \
                    and similarity(row.get("detail", ""), prompt) >= SIMILAR:
                hits.append(row)
        except (ValueError, AttributeError, TypeError):  # one damaged line must not stop the log
            continue
    return hits


def main() -> int:
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))  # not the system code page
        prompt, session = str(event.get("prompt") or "")[:300], str(event.get("session_id") or "")
        if prompt.lstrip().startswith("<") or not CORRECTION.search(prompt):
            return 0
        before = earlier(prompt, session)
        log("correction", "repeat" if before else "first", prompt, session)
        if before:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
                f"The user has made a similar correction {len(before)} time(s) before (\"{before[-1]['detail'][:120]}\"). "
                "A note did not hold. Fix it now, then turn it into a check that cannot be forgotten: use the "
                f"encode-the-fix skill, or `python3 {HARNESS} add-rule --help`."}}))
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
