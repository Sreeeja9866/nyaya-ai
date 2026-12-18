# Evaluation

The gold set is five synthetic FIRs in the standard police form, each with the answers a
careful reader would give (`backend/nyaya/evals/gold.py`). Expected values come from the
advocate's rules, not from running the code.

| Case | What it tests |
|---|---|
| FIR-001 | Cheating; offence before 1 July 2024, FIR after, BNS cited: BNS pre-selected, lawyer confirms |
| FIR-002 | Theft in 2023 under the IPC: old codes throughout (CrPC 439) |
| FIR-003 | Assault in 2025, three accused, only A-1 given a specific act; client A-2, anticipatory |
| FIR-004 | Dowry harassment running across the cut-over: FIR date decides; a special Act kept as written; client A-4 living in another city |
| FIR-005 | FIR date and offence date blank, sections with no Act: the app asks instead of guessing |

## Stages and checks

| Stage | Runs | Checks |
|---|---|---|
| form | every CI run | each field read from the form, sections, accused, missing fields |
| law | every CI run | offence and procedure codes, bail provisions, questions asked, sections to confirm |
| analysis | on demand (`--ai`) | quotes found in the FIR; no dates or rupee amounts that the FIR does not contain; at most 5 questions and none the app already asks; section verdicts within the allowed set; expected points for bail |
| draft | on demand (`--ai`) | required facts and provision present; 4 to 7 grounds; ground quotes found; no invented dates or amounts; no cited judgments; custody and undertaking not repeated |

The AI expectations are loose on purpose: they catch clear misses, not style. Style is
judged by the advocate against their sample petitions.

```
cd backend
python -m nyaya.evals            # form + law, free
python -m nyaya.evals --ai       # also analysis + draft; calls Claude, about $0.12 per FIR
python -m nyaya.evals --ai --runs 3 --out eval.json   # before any release that can change AI output
```

With `--runs`, each case runs several times. The summary shows each stage's score over all
runs, the worst single run, and the checks that passed in some runs but not others
("unstable"): those show where the AI is unreliable even when the average looks fine.

## Results

### Baseline, 17 December 2026 (Claude Opus 5.5, effort medium)

| Stage | Score |
|---|---|
| form | 44/44 |
| law | 32/32 |
| analysis | 34/35 |
| draft | 38/39 |

Both failures were errors in the checks, since fixed: the draft check looked for "Section 483"
where the title has "SECTION 483", and the amount check read "numbers 420" as rupees. With
those fixed, no AI failures remain on this set.

- Cost: $0.119 per FIR on average (analysis + draft), from token counts at list price.
- Time: 39 seconds per FIR on average (analysis 20 to 31 s, draft 11 to 19 s).
- No dates or rupee amounts were invented, including on FIR-005 where the FIR gives no dates.

One run per case, so treat these as a first signal. Re-run after any prompt or model change
and add a row here.

## Next

- Add the advocate's anonymised FIRs (F7) and expected outcomes.
- Compare against Draft Bot Pro on the same FIRs (#25).
