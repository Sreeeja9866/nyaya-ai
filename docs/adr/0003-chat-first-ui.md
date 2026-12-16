# ADR 0003: Chat-first UI

Status: accepted (advocates reviewed a clickable mock and called the UI "perfect").
Mock: https://claude.ai/artifact/X1gjd15biJSNd8XEGHdiNa (sample data only)

## Context
Advocates found a competitor's UI overwhelming and asked for something as simple as Claude or ChatGPT. The HLD planned three separate screens.

## Decision
One conversation view instead of three screens.
1. Start: choose Regular or Anticipatory, upload the FIR, optional notes. Nothing else.
2. Checkpoint 1 appears as an assistant message: a facts card with page references. Missing or low-confidence facts are highlighted with an inline field. One "Confirm facts" button.
3. Progress is one line, not a dashboard.
4. Checkpoint 2: the draft opens in a side panel. Flags show inline (unverified citation, unsupported claim, missing fact). Verified citations are marked.
5. Follow-up requests in chat ("add a ground...") create a new draft version and always re-run citation verification.
6. Export is one button: Download Word.

## Rules that stay in the backend
The chat is the interface, not the control flow. Drafting cannot start until facts are confirmed, even if the user types "just draft it". Every draft version is verified before it is shown as ready.

## Not in v0.1
Settings, template picker, research panel, tabs, model controls.

## Consequences
New graph path: Review draft -> Revise draft -> Verify (follow-ups). Frontend becomes a chat shell plus facts card and draft panel components. See M2 tickets.
