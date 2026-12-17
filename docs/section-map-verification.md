# Section map: check against the official correspondence table (#3)

December 2026. Every row of `backend/nyaya/law/data/section_map.csv` was compared with the
correspondence tables published by the Bureau of Police Research and Development (BPR&D),
Ministry of Home Affairs, compiled at the Central Academy for Police Training, Bhopal:

- Correspondence Table and Comparison Summary of the BNS, 2023 to the IPC, 1860
- Correspondence Table and Comparison Summary of the BNSS, 2023 to the CrPC, 1973

The BPR&D site's certificate could not be validated from here, so the copies used were the
ones hosted by the Kerala Prisons department (keralaprisons.gov.in, files
`comparison_summary_BNS_to_IPC.pdf` and `comparison_summary_BNSS_to_CrPC.pdf`). The text
was extracted with code and each row looked up by its new section number.

## Result

| | Rows |
|---|---|
| Matches the table exactly | 39 |
| Matches the table at section level (sub-section is the advocate's) | 2 (CrPC 167(2) → BNSS 187(3), CrPC 41A → BNSS 35(3)) |
| Not listed by number in the table | 1 (IPC 143) |
| Contradicts the table | 0 |

## Changes made

- **Sub-sections added** where the table gives them, for example IPC 420 → BNS 318(4),
  IPC 406 → 316(2), IPC 409 → 316(5), IPC 379 → 303(2), IPC 324 → 118(1), IPC 326 → 118(2).
  Lookups now match sub-sections, so an FIR citing "318(4) BNS" converts to IPC 420 and
  "318(2)" (IPC 417, not in the map) is not mistaken for it.
- **Grouped rows settled.** Where the advocate gave a group (for example 323-326 / 115-118),
  the per-section pairs that were our inference now come from the table (status `official`).
- **Abetment settled.** The advocate listed BNS 45 against IPC 109. The table gives
  BNS 45 = IPC 107 (abetment of a thing) and BNS 49 = IPC 109 (punishment of abetment).
  The map uses BNS 49 for IPC 109. To confirm with the advocate (F4).
- **IPC 143** stays `inferred`: the table lists IPC 142 (being a member of an unlawful
  assembly) against BNS 189(2), which now carries the punishment IPC 143 gave.

## For the advocate (F8)

Please confirm the 20 rows marked `official` (formerly our inference) and the two notes
above (IPC 109 → BNS 49, IPC 143 → BNS 189(2)).
