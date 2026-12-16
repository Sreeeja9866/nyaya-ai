# Architecture (v0.1)

Source: "Nyaya AI v0.1 - High-Level Design". This file tracks decisions as built.

## Pipeline (LangGraph, 9 nodes, 2 lawyer checkpoints)
Extract -> Resolve law -> **Confirm facts** -> Retrieve law -> Bail grounds -> Draft -> Verify -> **Review draft** -> (Revise draft -> Verify)* -> Export

- Rule-based (never LLM): Law Version Resolver, Citation Verifier (existence/regime checks).
- Verify failing with a blocking flag loops to Draft at most 2 times, then goes to review with flags.
- **Change vs HLD:** after checkpoint 1, if the lawyer edits offence date, FIR date or sections,
  Resolve law runs again (edge Confirm -> Resolve). See ADR 0001.

## Layout
- `backend/nyaya/models` Pydantic contracts (CaseFacts, Authority, Flag)
- `backend/nyaya/law` resolver + section map (deterministic)
- later: ingestion, skills, retrieval, graph, api, evals; `frontend/` React

## Principles
Grounded (KB only), rules where law is certain, ask don't guess, lawyer in control, measurable.

## UI
Chat-first, single conversation with a draft side panel (ADR 0003). Follow-up edits go through a Revise draft step that always re-verifies citations.

