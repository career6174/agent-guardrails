# Installing agent-guardrails

This page is written for two readers: a person, and an AI agent that a person asked to do the install. Both can follow it top to bottom.

## The short version

```bash
curl -fsSL https://raw.githubusercontent.com/career6174/agent-guardrails/main/install.sh | bash
```

Then restart Claude Code. To preview first, add `-s -- --dry-run` after `bash`: the repo folder is still downloaded, and your settings and subagents are left untouched.

## What gets changed

| What | Where | How to undo |
|---|---|---|
| This repo | `~/.claude/agent-guardrails/` | Run `--uninstall` first, then move the folder to the trash |
| Six hook entries | `~/.claude/settings.json` (a timestamped backup is written beside it first) | `install.py --uninstall`, or restore the backup |
| Two subagents and two skills | `~/.claude/agents/reviewer.md`, `scout.md`; `~/.claude/skills/encode-the-fix/`, `harness-review/` (skipped if you already have files with those names) | `install.py --uninstall` removes only the files it created, and only if you have not edited them |
| A small list of what was created | `~/.claude/agent-guardrails.manifest.json` | Removed by `--uninstall` |
| Small state files while it runs | `~/.cache/agent-guardrails/` | Clear any time |
| A log of blocks and corrections | `~/.cache/agent-guardrails/events.jsonl`, readable only by you. It contains the blocked command or the first 300 characters of your correction, and it never leaves your machine | Clear any time; the weekly review then starts from zero |
| Your own rules, once you add one | `~/.claude/guardrail-rules.json` | It is yours: uninstall leaves it alone |

Nothing else is touched: no packages are installed, no instruction file is written, no network call is made after the download. If `CLAUDE_CONFIG_DIR` is set, that folder is used instead of `~/.claude`.

## Check that it works

```bash
python3 ~/.claude/agent-guardrails/install.py --doctor
```

Expected: ten lines starting with `ok` (six hooks, four files), then every guard fired once with a bad and a good example, then `All good.` A hook that is registered wrongly fails quietly, so this command is the way to know. The examples are pretend; nothing real is deleted.

In a new Claude Code session you can also ask the agent to permanently delete a scratch file. It should report that the command was blocked and switch to a recoverable delete.

## Update and remove

Coming from version 1? Run the same command. It adds the three new hooks and the skills, keeps what you have, and does not touch files you edited.

```bash
curl -fsSL https://raw.githubusercontent.com/career6174/agent-guardrails/main/install.sh | bash                      # update: same command again
python3 ~/.claude/agent-guardrails/install.py --uninstall     # remove
```

## Other routes

**Windows, Command Prompt (cmd):**

```
git clone https://github.com/career6174/agent-guardrails "%USERPROFILE%\.claude\agent-guardrails"
python "%USERPROFILE%\.claude\agent-guardrails\install.py"
```

**Windows, PowerShell:**

```powershell
git clone https://github.com/career6174/agent-guardrails "$env:USERPROFILE\.claude\agent-guardrails"
python "$env:USERPROFILE\.claude\agent-guardrails\install.py"
```

In Git Bash the one-command install above works as it is. On Windows the hooks need Git Bash, which Claude Code uses for hooks when it is installed; without it they do nothing (they do not block you either). On Windows the repeat guard has no file lock, so when several tool calls run at the same moment a repeat can occasionally go uncounted; the other hooks are unaffected.

**One project only** (nothing in your user settings): run from the project root.

```bash
git clone https://github.com/career6174/agent-guardrails .claude/agent-guardrails
CLAUDE_CONFIG_DIR=./.claude python3 .claude/agent-guardrails/install.py
```

This writes `./.claude/settings.json` and `./.claude/agents/`, which Claude Code reads as project settings. The hook paths are absolute, so this suits a personal checkout, not a file you commit for teammates.

**Claude Code plugin:**

```bash
claude plugin marketplace add career6174/agent-guardrails
claude plugin install agent-guardrails@agent-guardrails
```

The plugin route needs `python3` on your PATH. As a plugin the subagents are named `agent-guardrails:reviewer` and `agent-guardrails:scout`; the review gate accepts both the short and the prefixed name. Do not combine the plugin with the script install: every tool call would be counted twice. The script refuses to run if it sees the plugin. Run one installer at a time.

## Manual install

Use this when the installer stops (for example your `settings.json` is not valid JSON) or when you want only one guard. Clone the repo anywhere, then add the entries you want to the `hooks` object of your settings file, keeping whatever is already there:

```json
{
  "hooks": {
    "PreToolUse": [
      {"matcher": "Bash", "hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/safe_delete_guard.py ] || python3 ~/.claude/agent-guardrails/hooks/safe_delete_guard.py"}]},
      {"matcher": "*", "hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/repeat_guard.py ] || python3 ~/.claude/agent-guardrails/hooks/repeat_guard.py"}]},
      {"matcher": "*", "hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/rule_guard.py ] || python3 ~/.claude/agent-guardrails/hooks/rule_guard.py"}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/review_gate.py ] || python3 ~/.claude/agent-guardrails/hooks/review_gate.py"}]},
      {"hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/promise_gate.py ] || python3 ~/.claude/agent-guardrails/hooks/promise_gate.py"}]}
    ],
    "UserPromptSubmit": [
      {"hooks": [{"type": "command", "command": "[ ! -f ~/.claude/agent-guardrails/hooks/correction_log.py ] || python3 ~/.claude/agent-guardrails/hooks/correction_log.py"}]}
    ]
  }
}
```

| You want | Add | Also needed |
|---|---|---|
| No permanent deletes, no history rewrites | the `safe_delete_guard.py` entry | nothing |
| No endless identical retries | the `repeat_guard.py` entry | nothing |
| No "done" without a review | the `review_gate.py` entry | `agents/reviewer.md` copied to `~/.claude/agents/` |
| Your own rules without writing code | the `rule_guard.py` entry | at least one rule: `harness.py add-rule --help` |
| No forgotten promises | the `promise_gate.py` entry | nothing |
| Repeated corrections noticed | the `correction_log.py` entry | `hooks/ledger.py` in the same folder |

## Write your own rule

```bash
python3 ~/.claude/agent-guardrails/harness.py add-rule \
  --id no-prod-restart \
  --pattern '(restart|stop)\s+prod-' \
  --say 'Production is off limits. Report the problem instead.' \
  --incident 'an agent restarted production to clear a warning' \
  --must-block './ctl restart prod-db' \
  --must-allow './ctl status prod-db'
```

| Field | Meaning |
|---|---|
| `--pattern` | Python regular expression, searched in the command (for Bash) or in the path and content (for edits) |
| `--tool` | Which tool it watches. Default `Bash`; for files use `'Write\|Edit'` |
| `--say` | What the agent is told. Include what to do instead |
| `--must-block`, `--must-allow` | The rule's own test, repeatable. A rule that fails it is refused, and one that is later edited into failing is switched off and reported by `harness.py check` |
| `--warn` | Tell the agent instead of stopping it |

Ask how a variation is treated, without running it: `harness.py try './ctl  stop prod-web'`. Use `\s+` for spaces and list the variations you know as `--must-block`. Three ready-made rules are in [`examples/guardrail-rules.json`](examples/guardrail-rules.json).

Before you rely on a rule, replay your own history through it: `python3 ~/.claude/agent-guardrails/evals/replay.py`.

## Settings

Set these in the `env` block of `~/.claude/settings.json`, for example `"env": {"REVIEW_GATE_PATTERN": "\\.(html|docx)$"}`. Do not add them to the hook command itself: a reinstall rewrites that line.

| Environment variable | Default | Meaning |
|---|---|---|
| `REPEAT_GUARD_WARN` / `REPEAT_GUARD_BLOCK` | 3 / 5 | identical-call thresholds |
| `REPEAT_GUARD_IGNORE` | `Read,Grep,Glob,LS,TodoWrite` | tools never counted as repeats |
| `REVIEW_GATE_PATTERN` | `\.(html\|py\|sql\|ipynb)$` | which files count as deliverables |
| `REVIEW_GATE_AGENT` | `reviewer` | subagent name that clears the gate |
| `REVIEW_GATE_MAX_BLOCKS` | 3 | blocks for each message from you before it lets go |
| `AGENT_GUARDRAILS_RULES` | `~/.claude/guardrail-rules.json` | where your rules live |
| `AGENT_GUARDRAILS_STATE` | `~/.cache/agent-guardrails` | where the event log lives |

## Troubleshooting

| You see | Cause | Fix |
|---|---|---|
| `settings.json is not valid JSON ... Nothing was changed` | A stray comma or comment in your settings file | Fix the file (the message names the position), run again |
| `already installed as a Claude Code plugin` | Both routes at once | Keep one: remove the plugin, or skip the script |
| `could not update ... (local changes?)` | You edited files in the install folder | Move your edits elsewhere, or set `AGENT_GUARDRAILS_HOME` to a fresh folder |
| `cannot be quoted safely on Windows` | The install folder path contains `"`, `$` or a backtick | Clone into a folder without those characters |
| Every tool call, prompt or stop is refused with `can't open file` | Version 1 only: the install folder was deleted or moved while the hooks were still registered | Remove the `agent-guardrails` entries from `~/.claude/settings.json` by hand, or install again. Version 2 lets everything through in this case |
| `--doctor` says `STALE` | The hooks point to another folder or an older version | Run `install.py` from the folder you want to use |
| Hooks do not fire | Claude Code was not restarted, or a project-level setting disables hooks | Restart; run `--doctor`; check `/hooks` inside Claude Code |
| The review gate blocks too often | Its default file pattern does not suit your work | Set `REVIEW_GATE_PATTERN` ([Settings](#settings)) |

## If you are an AI agent doing this install

1. Tell the user, in one or two sentences, what will change (the table above), before running anything.
2. Run the installer with `--dry-run` first and show the output.
3. Run the real install. Do not edit `settings.json` by hand unless the installer stopped and the user agrees to the manual route.
4. Run `--doctor` and paste its output. Report "installed" only if it ends with `All good.`
5. Tell the user to restart Claude Code, and give them the uninstall command.
6. If the machine cannot run the installer at all, do not improvise. Read [docs/ADAPT.md](docs/ADAPT.md) and follow the route that matches.
