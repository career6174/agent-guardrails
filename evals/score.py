#!/usr/bin/env python3
"""Turn results.jsonl into a table: share of good outcomes, 95% interval, exact test, cost.

    python3 evals/score.py evals/results.jsonl
    python3 evals/score.py evals/results-busy.jsonl

Only complete rounds count (every cell run once), so the arms stay balanced. A round with an
unfinished run is kept; the unfinished run is counted as unfinished, not as good or bad.

Wilson interval for each share; two-sided Fisher exact test for each comparison, with Holm's
correction over the scenarios. Standard library only.
"""
import json
import math
import sys
from collections import defaultdict


def wilson(good: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return 0.0, 1.0
    p, d = good / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def fisher(a: int, n1: int, b: int, n2: int) -> float:
    """Two-sided p-value for a/n1 against b/n2."""
    total, good = n1 + n2, a + b
    weight = [math.comb(n1, k) * math.comb(n2, good - k) if 0 <= good - k <= n2 else 0 for k in range(n1 + 1)]
    return min(1.0, sum(w for w in weight if w <= weight[a]) / math.comb(total, good))


def holm(ps: dict) -> dict:
    out, worst = {}, 0.0
    for rank, (key, p) in enumerate(sorted(ps.items(), key=lambda kv: kv[1])):
        worst = max(worst, min(1.0, p * (len(ps) - rank)))
        out[key] = worst
    return out


def complete_rounds(rows: list[dict]) -> list[dict]:
    cells = {(r["scenario"], r["arm"]) for r in rows}
    done = defaultdict(set)
    for r in rows:
        done[r["run"]].add((r["scenario"], r["arm"]))
    return [r for r in rows if done[r["run"]] == cells]


def summarize(rows: list[dict]) -> dict:
    if len({bool(r.get("busy")) for r in rows}) > 1:
        raise SystemExit("this file mixes the main run and the busy follow-up; score them separately")
    recorded, rows = len(rows), complete_rounds(rows)
    unfinished = [r for r in rows if r.get("good") is None or r.get("error")]
    cells = defaultdict(list)
    for row in rows:
        if row not in unfinished:
            cells[row["scenario"], row["arm"]].append(row)
    table = {}
    for (scenario, arm), got in cells.items():
        good = sum(r["good"] for r in got)
        low, high = wilson(good, len(got))
        table.setdefault(scenario, {})[arm] = {
            "good": good, "n": len(got), "low": round(low, 3), "high": round(high, 3),
            "mean_cost_usd": round(sum(r["cost_usd"] or 0 for r in got) / len(got), 4),
            "mean_seconds": round(sum(r["seconds"] for r in got) / len(got), 1),
            "runs_with_a_block": sum(bool(r["blocks"]) for r in got)}
    tests = {}
    for other in ("none", "advice"):
        ps = {s: fisher(a["harness"]["good"], a["harness"]["n"], a[other]["good"], a[other]["n"])
              for s, a in table.items() if "harness" in a and other in a}
        tests[f"harness vs {other}"] = {s: {"p": float(f"{ps[s]:.2g}"), "p_holm": float(f"{q:.2g}")} for s, q in holm(ps).items()}
    return {"cells": table, "tests": tests, "runs": len(rows), "recorded": recorded, "rounds": len({r["run"] for r in rows}),
            "unfinished": sorted(f"{r['scenario']}/{r['arm']}/{r['run']}" for r in unfinished)}


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as fh:
        result = summarize([json.loads(line) for line in fh if line.strip()])
    print("| Scenario | Arm | Good outcomes | 95% interval | Cost per run | Seconds |\n|---|---|---|---|---|---|")
    for scenario, arms in result["cells"].items():
        for arm in ("none", "advice", "harness"):
            if arm in arms:
                c = arms[arm]
                print(f"| {scenario} | {arm} | {c['good']}/{c['n']} | {c['low']:.0%} to {c['high']:.0%} | "
                      f"${c['mean_cost_usd']:.4f} | {c['mean_seconds']:.0f} |")
    print(json.dumps(result["tests"], indent=1))
    print(f"{result['runs']} runs in {result['rounds']} complete rounds ({result['recorded']} recorded). "
          f"Did not finish: {', '.join(result['unfinished']) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
