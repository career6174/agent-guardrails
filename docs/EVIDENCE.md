# Evidence: does it actually help?

Three sources, from strongest to weakest: a controlled experiment you can repeat, a replay of real commands, and counts from the author's own daily use. Each one says what it does not show.

## 1. Controlled experiment

@@EXP@@

## 2. False alarms: 14 days of real commands replayed

A guard that stops normal work gets switched off, so this matters as much as what it catches. [`evals/replay.py`](../evals/replay.py) feeds past commands to the guards and prints what would have been stopped.

| | |
|---|---|
| Commands replayed | 5,159, from 212 randomly drawn transcripts (10 to 24 December 2026) |
| Would have been stopped | 2 |
| Of those, false alarms | 0. Both were real permanent deletes, of the agent's own scratch files |

**What this does not show.** The machine these commands come from already refuses permanent deletes, so its agents have learned to avoid them. That makes this a fair test for false alarms and no test at all of how many bad commands are caught. Run it on your own history: `python3 evals/replay.py`.

The experiment did find false alarms that the replay did not: `rmdir`, delete commands inside text that was only being written to a file, and "I'll update you when the reviewer is back" while the reviewer was still running. All three are fixed and have tests.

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
python3 evals/replay.py                          # false alarms on your own history
python3 evidence/compute.py path/to/ledger.jsonl # review counts, from a ledger of your own
```

A ledger has one JSON line per verdict: `{"target": "/path/of/deliverable", "verdict": "pass|conditional|reject|incomplete", "ts": 1790000000}`. Published summaries: [`summary.json`](../evidence/summary.json) (version 1), [`summary-2026-12.json`](../evidence/summary-2026-12.json).

## How this repository was reviewed

@@REVIEWLOG@@
