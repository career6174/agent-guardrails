---
name: harness-review
description: Use for the weekly ten-minute review of the user's agent setup, or when the user asks which rules to add, remove or fix, or whether the guards still work.
---
# Harness review

1. Run `python3 ~/.claude/agent-guardrails/harness.py check`. If anything says FAIL, fix that first: a broken guard is silent.
2. Run `python3 ~/.claude/agent-guardrails/harness.py weekly <project folders>` with the folders the user works in.
3. Go through "Do this week" one item at a time. For each, propose one of: **do it now**, **encode it** (see the encode-the-fix skill), **re-date it**, or **delete it**. Give your recommendation first.
4. Look at the example lines under each guard. Name any that stopped normal work, and propose the narrower rule.
5. Try to end with fewer lines than you started with. For each instruction-file rule ask: which program enforces it, and when did it last matter? No answer to both: propose deleting it.

Change nothing in the instruction file or the rules without a yes from the user. Finish with what was added, what was removed, and the new size.
