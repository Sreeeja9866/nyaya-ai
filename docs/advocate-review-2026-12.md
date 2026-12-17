# Advocate review (December 2026)

Answers from the reviewing advocate to the questions in tickets #2, #3, #15 and related,
in two rounds. The advocate is not named in this public repository. Answers are paraphrased;
decisions that follow from them are listed with the ticket they change.

## Round 1

### A. Which law applies
| Question | Answer | Decision |
|---|---|---|
| Which date decides the code for a bail petition? | FIR date: FIR on/after enforcement of BNS/BNSS/BSA → new codes; before → IPC/CrPC/IEA. | Procedural regime follows FIR date. Implemented. |
| Offence June 2024, FIR August 2024? | Cite BNS, BNSS, BSA. | Conflicted with the "incident date decides" answer. Settled in round 2 (F1). |
| Offence continuing across 1 July 2024? | If the codes were not in force "on that day", old codes apply. | Unclear which day. Settled in round 2 (F2). |
| FIR silent or vague on offence date? | Ask the user for FIR date and incident date; incident before enforcement → old codes. | Resolver asks for missing dates. Implemented. |
| FIR before 1 July 2024, hearing after? | CrPC. | Implemented (procedural follows FIR date). |
| Anticipatory bail before an FIR exists? | Cannot be sought without an FIR; ask the date of offence. | Refined in round 2 (F3). |
| Old-code sections cited for post-July events? | Convert to BNS/BNSS and ask the user to confirm. | Implemented in `normalise_sections`; every conversion needs confirmation. |

### B. Section mapping
- Trusted sources: official comparison tables and gazette notifications.
- Most-used sections provided (procedural, violent, property, women and family, group liability, special statutes). Loaded into `backend/nyaya/law/data/section_map.csv`.
  - `advocate`: one-to-one pairs as given.
  - `inferred`: the advocate gave a group (e.g. IPC 323-326 ↔ BNS 115-118); the per-section split is ours.
  - `disputed`: IPC 109 listed against BNS 45. BNS 45 appears to correspond to IPC 107 and BNS 49 to IPC 109. Still open (F4).
- Special statutes (NDPS, POCSO, SC/ST Act, IT Act, NI Act s.138, Telangana Protection of Depositors Act) are unaffected by the code change and are kept as written.
- Sign-off on the mapping: the **user** (the lawyer using the tool) confirms each conversion in the UI.

### C. Petition format
- Bail usually starts at the **Sessions Court**, then High Court, then SLP to the Supreme Court. First target: Sessions Court.
- Structure: brief facts in **one paragraph** → analysis (why the accused is not guilty / arrest was wrong / not a flight risk) → prayer for bail with or without conditions as the court deems fit.
- Style: crisp, to the point, flows like a story. No court-specific length or format rules.

### D. Judgments and grounds
- Judgments are optional: bail petitions generally do not quote judgments; the user adds quotes manually if wanted.
- Commonly cited: Arnesh Kumar and Satender Kumar Antil (on CrPC 41A / BNSS 35(3)).
- Core principles for both regular and anticipatory bail: bail is the rule and jail the exception; presumption of innocence.
- Sources trusted for checking judgments: official court sites, SCC, Manupatra, Indian Kanoon.

### E. Facts and inputs
- Also needed: the **remand report** if there is one; the user may upload other documents.
- Most often wrong in FIRs: **sections applied that do not fit the allegations.**

### F. Trust and workflow
- When unsure about a fact: **ask the user.**
- Acceptable: at most **3 corrections per draft**.
- Loses trust immediately: template-sounding drafting, unnecessary explanation, wrong interpretation of facts.
- Manual baseline: **10 minutes fastest, 30 minutes slowest.**
- Wants a human-toned draft; AI helps choose the right words.

### G. Confidentiality
- Client consent and bar-council obligations are the counsel's responsibility.
- Data residency in India not required, provided **data is erased once the draft is downloaded.**

### H. Availability
- About 1 hour a week. A second reviewer is up to us.

## Round 2

| # | Question | Answer | Decision |
|---|---|---|---|
| F1 | Offence June 2024, FIR August 2024: IPC or BNS? | Ask the user. If the FIR consists of BNS offences, the later law applies. | Resolver still asks. If the FIR cites only BNS sections, BNS is **pre-selected** (`suggested_substantive`); the lawyer confirms. IPC or mixed citations: no pre-selection. Implemented. |
| F2 | Offence continuing across 1 July 2024: which date counts? | FIR date. | New optional `offence_end_date`. If the offence period crosses 1 July 2024, substantive follows the FIR date. Implemented. |
| F3 | Anticipatory bail before an FIR? | Not in their practice; ask the user and do it if they want. | New `pre_fir` flag, allowed only for anticipatory bail and only when the lawyer opts in. FIR fields are not asked for; procedural is BNSS. Implemented in the model and resolver; UI prompt in M2. |
| F4 | Abetment: IPC 109 ↔ BNS 49, IPC 107 ↔ BNS 45? | Not answered. | Row stays `disputed`. Asked again. |
| F5 | Which state first? | Telangana. | First target: Telangana Sessions Courts. |
| F6 | Sample petitions; what is easy to forget? | Samples not yet shared. All four are easy to forget: affidavit, declaration about earlier bail applications, annexures, court fee. | Export shows a filing checklist with all four (ticket #23). Samples asked again. |
| F7 | 5 anonymised FIRs, or review of 5 synthetic ones? | Not answered. | Asked again. Evaluation uses synthetic FIRs only until then. |
| F8 | Check the 20 `inferred` rows? | Not answered. | Rows stay `inferred`; list to be sent. |

## Still open (round 3)
- **F4.** Abetment: is IPC 109 the same as BNS 49, and IPC 107 the same as BNS 45?
- **F6.** One sample regular and one anticipatory bail petition, names removed.
- **F7.** 5 FIRs with names removed (with the petitions filed), or a review of 5 synthetic FIRs we write.
- **F8.** Check the 20 sections we split from grouped ranges (list attached when sent).
