# ADR 0004: Erase case data after the draft is downloaded

Status: proposed (from advocate review, December 2026).

## Context
The advocate accepts cloud processing without data residency in India on the condition that case data is erased once the draft is downloaded. The HLD planned to keep documents, facts, drafts and lawyer edits for metrics and audit.

## Decision
- On export, delete the FIR, remand report, extracted and confirmed facts, all draft versions, flags and graph checkpoints for that case, from Postgres and S3.
- Keep only content-free records: case id, timestamps, petition type, stage timings, token and cost figures, flag counts by kind, and an audit entry "exported and erased".
- Metrics that need content (share of draft kept) are computed at export time, before deletion, and stored as numbers only.
- If the lawyer never downloads, data is erased after a fixed period (proposed 7 days) with a warning.
- Choose an LLM provider with zero or short retention for API data; state it in the README.
- Evaluation uses only synthetic or advocate-provided anonymised cases, never user cases.

## Consequences
No case history for the lawyer to reopen in v0.1. Audit log shows who did what, not what the case contained.

## Amended by ADR 0008 (December 2026)
A lawyer may now choose to keep cases in "My cases": encrypted, in Mumbai, for 30 days after the
last save, deletable at any time. For those cases, downloading no longer erases them. With the
option off (the default), this ADR applies unchanged.
