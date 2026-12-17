# ADR 0001: Substantive vs procedural regime

Status: **accepted** after two rounds of advocate review (docs/advocate-review-2026-12.md).

## Decision
- **Procedural code (CrPC vs BNSS) follows the FIR registration date.** FIR before 1 July 2024 → CrPC, even if the bail hearing is later.
- **Offence and FIR on the same side of 1 July 2024** → both codes follow that side.
- **Offence before, FIR on or after 1 July 2024** → the lawyer chooses IPC or BNS for the offence sections. If the FIR itself cites only BNS offences, BNS is pre-selected; the lawyer still confirms. Applying the new code to earlier conduct may raise an Article 20(1) issue, which is why the choice is never made silently.
- **Offence continuing across 1 July 2024** → substantive follows the FIR date.
- **Anticipatory bail before any FIR** (only if the lawyer opts in) → no FIR date is needed; procedural is BNSS, because any FIR registered now would be after the cut-over.
- **Missing or inconsistent dates** → ask the lawyer.
- **Sections written under the other code** are converted with the section map and each conversion is confirmed by the lawyer.
- **Special statutes** (NDPS, POCSO, SC/ST Act, IT Act, NI Act, state depositor acts) are unaffected.

Cut-over date: 2024-07-01 (on or after = new).

## Consequences
- The resolver returns `needs_confirmation` and, where the advocate gave a default, `suggested_substantive`. The UI shows the suggestion pre-selected; nothing is applied without the lawyer's confirmation.
- The resolver is re-run after every fact edit at checkpoint 1 (`resolve_facts`).
