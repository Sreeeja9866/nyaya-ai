"""Run the gold set.

    python -m nyaya.evals                 form + law stages only (free, deterministic)
    python -m nyaya.evals --ai            also the AI analysis and draft (calls Claude, costs money)
    python -m nyaya.evals --ai --case FIR-003 --out results.json
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from nyaya.evals.gold import GOLD
from nyaya.evals.score import run_case

STAGES = ("form", "law", "analysis", "draft")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m nyaya.evals")
    ap.add_argument("--ai", action="store_true", help="run the AI stages (calls Claude)")
    ap.add_argument("--case", action="append", help="only this case id (repeatable)")
    ap.add_argument("--out", help="write full results as JSON")
    args = ap.parse_args(argv)

    llm = None
    if args.ai:
        from nyaya.llm import ClaudeLLM

        llm = ClaudeLLM()
    cases = [g for g in GOLD if not args.case or g.id in args.case]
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

    print("\nStage scores")
    failed = False
    for st in STAGES:
        ok = sum(r.score(st)[0] for r in results)
        n = sum(r.score(st)[1] for r in results)
        if n:
            print(f"  {st:9s} {ok}/{n}  {100 * ok / n:.0f}%")
            failed |= ok < n
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    if costs:
        print(f"\nCost: ${sum(costs):.3f} total, ${sum(costs) / len(costs):.3f} per FIR")
        secs = [sum(r.seconds.values()) for r in results if r.seconds]
        print(f"Time: {sum(secs) / len(secs):.0f}s per FIR (analysis + draft)")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump([asdict(r) for r in results], f, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
