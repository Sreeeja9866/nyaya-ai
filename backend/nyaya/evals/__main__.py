"""Run the gold set.

    python -m nyaya.evals                 form + law stages only (free, deterministic)
    python -m nyaya.evals --ai            also the AI analysis and draft (calls Claude, costs money)
    python -m nyaya.evals --ai --runs 3   each case three times: the AI does not answer the same
                                          way twice, so one run is a first signal, not a result
    python -m nyaya.evals --ai --case FIR-003 --out results.json

Exit code 1 if any check failed in any run. Before releasing a prompt or model change, run
with --ai --runs 3 and record the scores in docs/evals.md (docs/operations.md).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import asdict

from nyaya.evals.gold import GOLD
from nyaya.evals.score import CaseResult, run_case

STAGES = ("form", "law", "analysis", "draft")


def summarise(runs: list[list[CaseResult]]) -> dict:
    """Per stage: checks passed over all runs, and the worst single run.

    Also lists checks that passed in some runs and failed in others ("unstable"): those
    are where the AI is unreliable, even when the average looks fine.
    """
    out: dict = {"stages": {}, "unstable": [], "always_failed": []}
    for st in STAGES:
        per_run = [(sum(r.score(st)[0] for r in run), sum(r.score(st)[1] for r in run))
                   for run in runs]
        n = sum(t for _, t in per_run)
        if n:
            ok = sum(o for o, _ in per_run)
            worst = min(per_run, key=lambda p: p[0] / p[1] if p[1] else 1)
            out["stages"][st] = {"passed": ok, "checks": n, "worst_run": list(worst)}
    outcomes: dict[tuple[str, str, str], list[bool]] = defaultdict(list)
    for run in runs:
        for r in run:
            for c in r.checks:
                outcomes[(r.id, c.stage, c.name)].append(c.ok)
    for (case, stage, name), oks in sorted(outcomes.items()):
        if all(oks):
            continue
        item = {"case": case, "stage": stage, "check": name, "passed": sum(oks), "runs": len(oks)}
        out["always_failed" if not any(oks) else "unstable"].append(item)
    costs = [r.cost_usd for run in runs for r in run if r.cost_usd is not None]
    secs = [sum(r.seconds.values()) for run in runs for r in run if r.seconds]
    if costs:
        out["cost_per_fir"] = round(sum(costs) / len(costs), 4)
        out["cost_max"] = max(costs)
    if secs:
        out["seconds_per_fir"] = round(sum(secs) / len(secs), 1)
        out["seconds_max"] = max(secs)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m nyaya.evals")
    ap.add_argument("--ai", action="store_true", help="run the AI stages (calls Claude)")
    ap.add_argument("--runs", type=int, default=1, help="repeat each case this many times")
    ap.add_argument("--case", action="append", help="only this case id (repeatable)")
    ap.add_argument("--out", help="write full results as JSON")
    args = ap.parse_args(argv)
    if args.runs < 1:
        ap.error("--runs must be at least 1")

    llm = None
    if args.ai:
        from nyaya.llm import ClaudeLLM

        llm = ClaudeLLM()
    cases = [g for g in GOLD if not args.case or g.id in args.case]
    runs: list[list[CaseResult]] = []
    for i in range(args.runs):
        if args.runs > 1:
            print(f"\n== run {i + 1} of {args.runs}", flush=True)
        results = []
        for g in cases:
            print(f"{g.id}  {g.title}", flush=True)
            r = run_case(g, llm)
            results.append(r)
            for c in r.checks:
                if not c.ok:
                    print(f"   FAIL [{c.stage}] {c.name}: {c.detail}")
            if r.seconds:
                print(f"   time: {r.seconds}  cost: ${r.cost_usd}")
        runs.append(results)

    s = summarise(runs)
    print("\nStage scores" + (f" over {args.runs} runs" if args.runs > 1 else ""))
    for st, v in s["stages"].items():
        line = f"  {st:9s} {v['passed']}/{v['checks']}  {100 * v['passed'] / v['checks']:.0f}%"
        if args.runs > 1:
            line += f"   worst run {v['worst_run'][0]}/{v['worst_run'][1]}"
        print(line)
    for label, key in (("Unstable (passed in some runs only)", "unstable"),
                       ("Failed in every run", "always_failed")):
        if s[key]:
            print(f"\n{label}:")
            for u in s[key]:
                print(f"  {u['case']} [{u['stage']}] {u['check']}: {u['passed']}/{u['runs']}")
    if "cost_per_fir" in s:
        print(f"\nCost: ${s['cost_per_fir']:.3f} per FIR (max ${s['cost_max']:.3f})")
        print(f"Time: {s['seconds_per_fir']:.0f}s per FIR (max {s['seconds_max']:.0f}s)")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"summary": s, "runs": [[asdict(r) for r in run] for run in runs]},
                      f, indent=2)
    failed = any(v["passed"] < v["checks"] for v in s["stages"].values())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
