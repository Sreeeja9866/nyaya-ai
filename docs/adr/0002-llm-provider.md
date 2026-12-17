# ADR 0002: LLM provider

Status: **proposed** (implemented for development; confirm before the pilot).

## Decision
- **Claude Opus 5.5 (`claude-opus-5-5`) through the official Anthropic Python SDK.**
- All AI calls go through one interface, `LLM.structured(system, user, output_model)`, in `backend/nyaya/llm/`. The rest of the code never imports the SDK, so the provider can change in one place. Tests use `FakeLLM`; no test calls the network.
- **Structured outputs** (`messages.parse` with a Pydantic model): the answer always parses into the expected shape or the call fails loudly. No free-text parsing.
- **Effort `high`**: reading an FIR for a lawyer is judgment work.
- **Server-side refusal fallback** (`fallbacks: "default"`): crime narratives can trip safety classifiers; a declined request is rerun on a fallback model inside the same call.

## Guardrails around the model
- Facts read by rules (FIR number, dates, sections) are given to the model, not re-extracted by it.
- Every AI point carries an exact quote; the code finds it in the FIR and works out the page. Quotes not found are flagged in the UI and counted (`unverified_quotes`).
- Section descriptions from the model are labelled as general knowledge until the knowledge base (#9, #29) can check them. No judgments are cited by the model at the analysis step.

## Data handling (ties to ADR 0004)
- The FIR text is sent to the Anthropic API. In development, use synthetic or anonymised FIRs.
- Before the pilot: confirm the API data-retention terms that apply to the account (zero data retention where available), and record the result here.

## Open
- Cost and latency per FIR, measured on the gold set (#14).
- Whether a cheaper model is good enough for parts of the pipeline, measured, not assumed.
