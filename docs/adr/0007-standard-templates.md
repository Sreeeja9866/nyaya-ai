# ADR 0007: Standard petition templates, fixed and versioned

Status: accepted for the v0.1 pilot (December 2026). The template text awaits the advocate's written sign-off (#30).

## Context
The formal parts of a petition were assembled in Python code:
- the heading, cause title and parties;
- the petition title;
- the custody, undertaking and earlier-application paragraphs;
- the prayer and the signature lines.

The format was correct, but it lived in code where nobody but a developer could read it. A code change could alter it silently, and nothing recorded which format a draft used.

The advocate asked for standard templates for the District and Sessions Court and for the High Court, kept ready and stable, so that every petition is drafted from the same text.

## Decision
- **One template file per court:** `backend/nyaya/drafting/templates/district-court.v1.txt` and `high-court.v1.txt`.
  - The file holds the exact text of every formal paragraph, in order.
  - Variants are marked: regular or anticipatory bail; no earlier petition, earlier details given, or earlier order uploaded.
  - Fields such as `{PS}` and `{CRIME}` are filled from the FIR, and `{one|many}` handles one or several petitioners.
  - `[      ]` marks a blank left for the lawyer.
  - The AI's work goes into two slots only, `{FACTS}` and `{GROUNDS}`; the parties go into `{PETITIONERS}`.
- **Fixed by fingerprint.**
  - `templates/index.json` records each file's SHA-256 (line endings made uniform), its version and its status, and names the version in use for each court.
  - Loading a file whose content does not match is refused, and the app does not start.
  - A test pins every released version's fingerprint a second time, so the file and the index cannot be changed together unnoticed.
  - A second test compares whole petitions, word for word, with a recorded copy (`tests/golden/petitions.json`).
- **Changing a format means a new version.** Add `district-court.v2.txt` and a new index entry, then point `current` at it. The old file and entry stay, so every earlier draft still names a template that exists.
- **Every draft records its template.** `Draft.template` (for example `high-court@1`) and its title are shown with the draft and kept in the usage records.
- **Chat edits keep the template.**
  - A paragraph that is template text is marked (standard) for the AI.
  - The code accepts a change to it only if the change fills its [blanks] (briefly) and leaves every other word alone.
  - The AI cannot delete one. A new ground aimed after one is placed with the other grounds.
  - Text the lawyer has rewritten by hand no longer matches the template, and is theirs to change.
  - The "Make the prayer shorter" chip was replaced by "Make the grounds more concise".
- **An order added after drafting** offers a new version from the template, because the earlier-application paragraph is template text.
- **Anyone can read the templates.**
  - `/templates` shows each version with every variant labelled, with a Word download for review.
  - `/api/templates` lists them.
- A draft the lawyer brings to be checked keeps their own format; no template applies. A restructured draft uses the template.

## Consequences
- Moving the format into the files changed no output: all 96 combinations of court, bail type, number of clients, earlier application and procedure code produce the same text as before, word for word.
- The advocate can review and sign off the exact text, and a signed-off version cannot drift.
- Fixing a typo in a template needs a new version. This is deliberate.
