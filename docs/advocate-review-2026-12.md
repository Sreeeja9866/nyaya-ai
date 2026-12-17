# Advocate review, round 1 (December 2026)

Answers from the reviewing advocate to the questions in tickets #2, #3, #15 and related.
The advocate is not named in this public repository. Answers are paraphrased; decisions
that follow from them are listed with the ticket they change.

## A. Which law applies
| Question | Answer | Decision |
|---|---|---|
| Which date decides the code for a bail petition? | FIR date: FIR on/after enforcement of BNS/BNSS/BSA â†’ new codes; before â†’ IPC/CrPC/IEA. | Procedural regime follows FIR date. Implemented. |
| Offence June 2024, FIR August 2024? | Cite BNS, BNSS, BSA. | **Conflicts with the next two answers. Resolver asks the lawyer. Follow-up F1.** |
| Offence continuing across 1 July 2024? | If the codes were not in force "on that day", old codes apply. | Unclear which day. **Follow-up F2.** |
| FIR silent or vague on offence date? | Ask the user for FIR date and incident date; incident before enforcement â†’ old codes. | Resolver asks for missing dates. Implemented. The "incident date decides" part conflicts with answer 2. |
| FIR before 1 July 2024, hearing after? | CrPC. | Implemented (procedural follows FIR date). |
| Anticipatory bail before an FIR exists? | Cannot be sought without an FIR; ask the date of offence. | v0.1 already requires an FIR. **Follow-up F3** (we understand courts have allowed it pre-FIR). |
| Old-code sections cited for post-July events? | Convert to BNS/BNSS and ask the user to confirm. | Implemented in `normalise_sections`; every conversion needs confirmation. |

## B. Section mapping
- Trusted sources: official comparison tables and gazette notifications.
- Most-used sections provided (procedural, violent, property, women and family, group liability, special statutes). Loaded into `backend/nyaya/law/data/section_map.csv`.
  - `advocate`: one-to-one pairs as given.
  - `inferred`: the advocate gave a group (e.g. IPC 323-326 â†” BNS 115-118); the per-section split is ours.
  - `disputed`: IPC 109 listed against BNS 45. BNS 45 appears to correspond to IPC 107 and BNS 49 to IPC 109. **Follow-up F4.**
- Special statutes (NDPS, POCSO, SC/ST Act, IT Act, NI Act s.138, Telangana Protection of Depositors Act) are unaffected by the code change and are kept as written.
- Sign-off on the mapping: the **user** (the lawyer using the tool) confirms each conversion in the UI.

## C. Petition format
- Bail usually starts at the **Sessions Court**, then High Court, then SLP to the Supreme Court. First target: Sessions Court. The Telangana statute in the list suggests Telangana; **follow-up F5** to confirm state.
- Structure: brief facts in **one paragraph** â†’ analysis (why the accused is not guilty / arrest was wrong / not a flight risk) â†’ prayer for bail with or without conditions as the court deems fit.
- Style: crisp, to the point, flows like a story. No court-specific length or format rules.
- Templates (Q11) and easy-to-forget items (Q13) not yet answered. **Follow-up F6.**

## D. Judgments and grounds
- Judgments are optional: bail petitions generally do not quote judgments; the user adds quotes manually if wanted.
- Commonly cited: Arnesh Kumar and Satender Kumar Antil (on CrPC 41A / BNSS 35(3)).
- Core principles for both regular and anticipatory bail: bail is the rule and jail the exception; presumption of innocence.
- Sources trusted for checking judgments: official court sites, SCC, Manupatra, Indian Kanoon.

## E. Facts and inputs
- Also needed: the **remand report** if there is one; the user may upload other documents.
- Most often wrong in FIRs: **sections applied that do not fit the allegations.**
- Anonymised FIRs (Q21) and review of synthetic FIRs (Q22): not yet answered. **Follow-up F7.**

## F. Trust and workflow
- When unsure about a fact: **ask the user.**
- Acceptable: at most **3 corrections per draft**.
- Loses trust immediately: template-sounding drafting, unnecessary explanation, wrong interpretation of facts.
- Manual baseline: **10 minutes fastest, 30 minutes slowest.**
- Wants a human-toned draft; AI helps choose the right words.

## G. Confidentiality
- Client consent and bar-council obligations are the counsel's responsibility.
- Data residency in India not required, provided **data is erased once the draft is downloaded.**

## H. Availability
- About 1 hour a week. A second reviewer is up to us.

## Follow-up questions (round 2)
- **F1.** Offence in June 2024, FIR in August 2024: offence sections under IPC or BNS? Your answers say BNS in one place and "incident date decides" in another. (We understand Article 20(1) may bar applying the new code to earlier conduct.)
- **F2.** For an offence continuing across 1 July 2024, which date counts: start, end, or FIR?
- **F3.** Is anticipatory bail before an FIR ever filed in your practice? (We understand the Supreme Court has allowed it on reasonable apprehension of arrest.)
- **F4.** Abetment: is IPC 109 â†” BNS 49, and IPC 107 â†” BNS 45?
- **F5.** Which state first: Telangana?
- **F6.** Can you share one sample regular and one anticipatory petition (anonymised), and list what is easy to forget (affidavit, previous-application declaration, annexures, court fee)?
- **F7.** Can you share 5 anonymised FIRs with the petitions filed, or review our 5 synthetic ones?
- **F8.** Please check the 20 `inferred` rows in the section map (grouped sections we split one by one).
