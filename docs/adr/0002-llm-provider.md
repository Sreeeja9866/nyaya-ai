# ADR 0002: LLM provider

Status: **proposed** (implemented for development; confirm before the pilot).

## Decision
- **Claude Opus 5.5 (`claude-opus-5-5`) through the official Anthropic Python SDK.**
- All AI calls go through one interface, `LLM.structured(system, user, output_model)`, in `backend/nyaya/llm/`. The rest of the code never imports the SDK, so the provider can change in one place. Tests use `FakeLLM`; no test calls the network.
- **Structured outputs** (`messages.parse` with a Pydantic model): the answer always parses into the expected shape or the call fails loudly. No free-text parsing.
- **Effort `medium`** (changed from `high`, December 2026). On the synthetic FIR, `high` took 36.7s and `medium` 27.9s for the analysis, with the same points, the same section verdicts and no unverified quotes (one sample each, so a first signal, not a benchmark). Lawyers use this to save time, so the faster setting wins while quality holds. Recheck on the gold set (#14).
- **Waiting is hidden where possible.** With the lawyer's one-time consent, the analysis starts in the background as soon as the FIR is read; the draft waits for it only if it is still running. Measured end to end on the synthetic FIR: analysis about 24s, draft about 20s.
- **Fast mode is off.** It is faster but costs twice as much per token; turn it on only as a deliberate choice.
- **Server-side refusal fallback** (`fallbacks: "default"`): crime narratives can trip safety classifiers; a declined request is rerun on a fallback model inside the same call.

## Guardrails around the model
- Facts read by rules (FIR number, dates, sections) are given to the model, not re-extracted by it.
- Every AI point carries an exact quote; the code finds it in the FIR and works out the page. Quotes not found are flagged in the UI and counted (`unverified_quotes`).
- Section descriptions from the model are labelled as general knowledge until the knowledge base (#9, #29) can check them. No judgments are cited by the model at the analysis step.

## Data handling (ties to ADR 0004)
- The FIR text is sent to the Anthropic API. In development, use synthetic or anonymised FIRs.
- Before the pilot: confirm the API data-retention terms that apply to the account (zero data retention where available), and record the result here.

## Open
- Cost and latency per FIR: first measurement on the gold set is $0.12 and 39 s per FIR for analysis plus draft ([docs/evals.md](../evals.md)). The pilot logs token counts per call to measure this on real FIRs.
- Whether a cheaper model is good enough for parts of the pipeline, measured, not assumed.
