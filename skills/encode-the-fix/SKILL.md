---
name: encode-the-fix
description: Use when the same mistake happens a second time, when the user says "again" or "I told you", or after an incident that cost real time or data. Turns the lesson into something that cannot be forgotten, instead of another reminder.
---
# Encode the fix

If a mistake came back, "I'll remember" did not work. Do not write a stronger sentence. Climb this ladder and stop at the first step that is possible:

1. **Make it impossible.** Change a default, delete the wrong path, fix the template.
2. **Make a program catch it.** Add a guard at the moment it happens. Usually no code is needed:

   ```bash
   python3 ~/.claude/agent-guardrails/harness.py add-rule \
     --id no-prod-restart \
     --pattern 'docker (restart|stop) .*prod' \
     --say 'Production is off limits. Report the problem and wait.' \
     --incident '2026-01-10: restarted prod to clear a warning, 40 min outage' \
     --must-block 'docker restart prod-db' \
     --must-allow 'docker restart test-db'
   ```

   (Installed as a plugin? `harness.py` is in the plugin's own folder.)
3. **Make a test catch it.** Reproduce the old failure as a test case.
4. **Write it down.** Last resort, one line in the instruction file, with the reason. This is a reminder, not a fix.

## See it fail first
A check nobody has seen fail proves nothing. Run it on the bad case (it must stop it), then on a similar good case (it must let it through). `add-rule` refuses a rule that does not pass both.

## Then
- Look at why the last fix did not hold, and say so in one line.
- Remove the old reminder if the new check replaces it. Every line in the instruction file is paid for in every session.
- Finish with: which step you used, the file, and the command that shows it stopping the bad case.

A new guard changes what the agent may do. Show the user the rule and get a yes before adding it.
