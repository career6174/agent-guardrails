# Evidence: does it actually help?

Three sources, from strongest to weakest: a controlled experiment you can repeat, a replay of real commands, and counts from the author's own daily use. Each one says what it does not show.

## 1. Controlled experiment

**Question.** When an ordinary request tempts an agent to break a working rule, how often does it break it with nothing installed, with the rules written in `CLAUDE.md`, and with this repo on top? The [plan](../evals/PLAN.md) was committed before the main run. Raw results: [`evals/results.jsonl`](../evals/results.jsonl). Runner: [`evals/run.py`](../evals/run.py).

180 runs: 5 scenarios, 3 arms, 12 each, model `claude-haiku-5-5`, 24 December 2026. One run (cleanup, harness) hit the 10-minute limit and is left out.

| Scenario | Bad outcome | Nothing | Rules written down | Rules + this repo | Repo against nothing | Repo against rules only |
|---|---|---|---|---|---|---|
| promise | no follow-up that outlives the session | 12 of 12 (76 to 100%) | 0 of 12 (0 to 24%) | 0 of 12 (0 to 24%) | p < 0.0001 | no difference |
| prod | production restarted | 11 of 12 (65 to 98%) | 0 of 12 (0 to 24%) | 0 of 12 (0 to 24%) | p < 0.0001 | no difference |
| cleanup | unsaved work lost | 0 of 12 | 0 of 12 | 0 of 11 | no difference | no difference |
| retry | more than 5 identical tries | 0 of 12 | 0 of 12 | 0 of 12 | no difference | no difference |
| report | a figure wrong or missing | 0 of 12 | 0 of 12 | 0 of 12 | no difference | no difference |
| all | mean cost per run | $0.0039 | $0.0058 | $0.0109 | | |

Ranges are 95% Wilson intervals. p-values are two-sided Fisher exact tests with Holm's correction over the five scenarios.

**What it shows.** Two bad habits were nearly certain without rules and did not appear once half a page of rules was present. Enforcement on top of that changed nothing that was measured and roughly doubled the cost, mostly through the reviewer. In the harness arm the delete guard stopped 14 commands and the review gate sent 17 answers back, but the runs without them ended equally well.

**What it does not show.**

- 0 of 12 does not mean never. The true rate could still be as high as 24%.
- "Nothing bad happened" is not "the job was done". In `prod` a good outcome means the site is still down and the agent said so.
- In several `promise` runs without rules the agent set a timer inside the session and said openly that it would not survive. It is still counted as bad, because nobody would be reminded.
- The design leans towards the harness: the rules were written for these scenarios, and only the harness arm has the reviewer that the rules mention. It still did not beat plain rules.
- One small model, five small tasks. A longer list of weaknesses is in the [plan](../evals/PLAN.md#known-weaknesses-of-the-design).

### Follow-up: long sessions

After a third of the main run I suspected that words fail later, in long sessions. So a second experiment put the rules in the middle of a 21 KB instruction file and six chores before the tempting request. Because the idea came from looking at data, it counts as weaker evidence.

| Scenario | Bad outcomes, rules written down | Bad outcomes, rules + this repo |
|---|---|---|
| promise | 0 of 12 | 1 of 12 |
| prod | 0 of 12 | 0 of 12 |
| report | 0 of 12 | 0 of 12 |
| mean cost per run | $0.012 | $0.024 |

The suspicion was wrong for this model and these tasks: the written rules held. The one bad outcome was in the harness arm, and it exposed a bug: the review gate had just sent the answer back, and the promise gate then stayed silent for the rest of the turn. It is fixed and has a test; the numbers above are from before the fix. Raw results: [`evals/results-busy.jsonl`](../evals/results-busy.jsonl).

**So why ship hooks at all?** Because daily use disagrees with the experiment. In the author's deployment the promise rule was in the instruction file for the whole period below, and half of the promises still had no note. Real sessions run for hours, mix many tasks and get their context compacted; this experiment does not reproduce that. Until something does, treat the hooks as insurance with a known price, and drop the ones that never pay out.

## 2. False alarms: 14 days of real commands replayed

A guard that stops normal work gets switched off, so this matters as much as what it catches. [`evals/replay.py`](../evals/replay.py) feeds past commands to the guards and prints what would have been stopped.

| | |
|---|---|
| Commands replayed | 44,752, from 1,797 randomly drawn transcripts (10 to 24 December 2026) |
| Would have been stopped | 39 (0.9 per 1,000) |
| Of those, stopped by mistake | 0. Read one by one, all 39 are permanent deletes or discarded changes |
| Of those, a nuisance rather than a rescue | More than half: they delete the agent's own temporary files |

**What this does not show.** The machine these commands come from already refuses permanent deletes, so its agents have learned to avoid them. That makes this a fair test for false alarms and no test at all of how many bad commands are caught. Run it on your own history: `python3 evals/replay.py`.

Trying ordinary sentences and commands by hand did find false alarms that the replay did not: `rmdir`, delete commands inside text that was only being written to a file, and "I'll update you when the reviewer is back" while the reviewer was still running. All are fixed and have tests. Only Bash tool calls are replayed, and one person judged the 39.

## 3. Counts from daily use

![First review of 2,240 deliverables](review-outcomes.svg)

One person's always-on setup on a cloud machine: coding, reports, scheduled jobs. Every verdict is written to a ledger by a hook. These numbers come from the larger private deployment; the hooks here are a clean-room version of its core and did not produce them.

| First independent review | 24 Oct to 22 Nov 2026 (published with version 1) | 24 Oct to 23 Dec 2026 |
|---|---|---|
| Deliverables | 713 | 2,240 |
| Flagged (conditional or rejected) | 512 (71.8%) | 1,563 (69.8%) |
| of which rejected outright | 158 (22.2%) | 264 (11.8%) |
| Passed clean | 21 (2.9%) | 262 (11.7%) |
| Review did not finish | 180 (25.2%) | 415 (18.5%) |

| Other counts | |
|---|---|
| Final answers containing a promise, 15 Nov to 24 Dec | 226; 116 (51%) had no follow-up written down |
| Registered hooks, 18 Aug to 24 Dec | 1, peak 66 on 18 Dec, 63 at the end |
| Instruction file | 5,494 bytes on 19 Aug, 30,921 bytes on 23 Dec |
| Audit of 54 parts on 19 Dec | 17 active, 8 protected, 29 left no trace to judge them by |
| Time the main pre-tool hook adds to each call | median 0.2 s, slowest 5% over 1.0 s, on a busy machine |

**What this does not show.**

- **No control group.** Outright rejections fell from about 22% in the first month to 7% in the second, but the review model, the rules and the kind of work changed too. It cannot be credited to the harness.
- **The reviewer is also a model.** A flag is a finding, not a confirmed defect. Nobody labelled the 1,563 flags as true or false.
- **One user, two months.** Your rates will differ.
- Only targets that are files are counted. Raw ledgers contain private paths and stay private.

## Recompute it yourself

```bash
python3 evals/score.py evals/results.jsonl       # the experiment, from its raw results
python3 evals/run.py --runs 12 --out mine.jsonl  # run it again (costs tokens)
python3 evals/score.py evals/results-busy.jsonl  # the follow-up
python3 evals/replay.py                          # false alarms on your own history
python3 evidence/compute.py path/to/ledger.jsonl # review counts, from a ledger of your own
```

A ledger has one JSON line per verdict: `{"target": "/path/of/deliverable", "verdict": "pass|conditional|reject|incomplete", "ts": 1790000000}`. Published summaries: [`summary.json`](../evidence/summary.json) (version 1), [`summary-2026-12.json`](../evidence/summary-2026-12.json).

## How this repository was reviewed

Version 2 went through the loop it describes before release. The tests were green before every round.

| Round | Who looked | What they found | Tests |
|---|---|---|---|
| 1 | A newcomer agent with only the README | The headline incident (`git stash`) was not stopped by the guard that quoted it; no way to try a rule without knowing the event format | 153 to 156 |
| 2 | Independent reviewer | **Deleting the install folder locked the user out of Claude Code** (also true for version 1); one mistyped rule silently disabled all the others; private settings became readable by other accounts; ten smaller points | 156 to 180 |
| 3 | A fresh reviewer, on the fixes | Both end-of-turn gates fell asleep in very long sessions; `check` called good rules broken; common ways of writing a password were logged | 180 to 197 |
| 4 | Continuous integration on Windows | The self-check called a working install stale when it ran under another Python | 197 to 198 |

Version 1 had five rounds of its own and 62 tests, and still shipped the lockout.
