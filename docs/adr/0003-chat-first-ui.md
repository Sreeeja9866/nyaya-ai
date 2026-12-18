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

## Implementation (v0.1 pilot)
Built after the first pilot lawyer found the tabbed page too busy and asked for "a simple UI like ChatGPT". The page (backend/nyaya/api/static/index.html) follows the mock:
- **Start:** regular or anticipatory bail, the FIR, optional notes. The notes go to the AI as the advocate's own facts.
- **Facts card:** asks only for what it needs (the client when there are several accused, the code where the dates leave a choice, the bail type, earlier applications). Missing facts are listed and left as [blanks] in the draft; filling them inside the card (#18) is still to come.
- **Follow-ups:** `/api/revise` (#20). It is stateless: the page sends the current version and keeps every version itself (ADR 0004). The rules live in the backend, in nyaya/drafting/revise.py:
  - The rule-built lines (heading, parties, title, signature) stay as built.
  - A new section or judgment that fails the citation check is refused.
  - A figure that appears from nowhere is marked for checking.
  - A missing fact makes it ask the advocate instead of guessing.
  - Every version's citations are checked again.
  - The suggestion chips come from a fixed list.

  The LangGraph path (#13) will take over this control flow later; the rules stay the same.
- **Detailed view:** the earlier tabbed page is kept at `/classic`.

## Consequences
New graph path: Review draft -> Revise draft -> Verify (follow-ups). Frontend becomes a chat shell plus facts card and draft panel components. See M2 tickets.
