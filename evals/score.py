#!/usr/bin/env python3
"""Turn results.jsonl into a table: share of good outcomes, 95% interval, exact test, cost.

    python3 evals/score.py evals/results.jsonl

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


def summarize(rows: list[dict]) -> dict:
    cells = defaultdict(list)
    for row in rows:
        if row.get("good") is not None:  # runs that never finished are counted separately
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
        tests[f"harness vs {other}"] = {s: {"p": round(ps[s], 4), "p_holm": round(q, 4)} for s, q in holm(ps).items()}
    return {"cells": table, "tests": tests, "unfinished": sum(r.get("good") is None for r in rows), "runs": len(rows)}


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
    print(f"{result['runs']} runs, {result['unfinished']} did not finish")
    return 0


if __name__ == "__main__":
    sys.exit(main())
