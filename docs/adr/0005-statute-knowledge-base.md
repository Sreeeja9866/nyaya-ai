# ADR 0005: Statute text as a packaged file, exact lookup first

Status: accepted (December 2026). Ticket #9.

## Context
The analysis and the draft cite sections of the BNS, BNSS, IPC and CrPC. Until now the model wrote what each section "covers" from memory, which a lawyer cannot rely on. Every citation should come with the official words of the section, and a section the model names that is not in the Act must be caught before it reaches a petition.

The texts are small (about 2,000 sections, 450 KB compressed), change only when Parliament amends them, and are public: s. 52(1)(q) of the Copyright Act allows reproducing Acts of a legislature.

## Decision
- **Build offline, ship a file.** `python -m nyaya.kb.build <folder>` reads the source PDFs and writes `nyaya/kb/data/statutes.jsonl.gz` (one section per line: act, section, heading, text, plus any note, state amendments and supplementary source) and `sources.json` (source URL, file SHA-256, counts, gaps). The file is packaged with the code, so the server needs no database and no network for it.
- **Exact lookup is the main path.** `store.section("BNS", "318(4)")` returns the heading, the sub-section's text and the whole section. A section that is not in the file returns `None`. The app must say "not found in our copy of the Act", never "does not exist", because the copies have known limits (below).
- **Keyword search for discovery.** `store.search()` runs SQLite FTS5 (porter stemming, heading weighted 20× the text) in memory. Every word must match first; then any word.
- **No vectors yet.** Embedding search is deferred until an eval shows keyword search misses provisions the analysis needs. Plain-English terms that never appear in the Act ("anticipatory bail", "default bail") are the known gap. They are handled by the section map and the model naming sections, not by search.
- **Later, Postgres.** When the app moves to Postgres (#8), the same rows load into a table with a full-text index (and pgvector if the eval asks for it). The file stays the source of truth and is rebuilt from the PDFs.

## Sources and their limits

| Act | Copy used | Limits |
|---|---|---|
| BNS, 2023 | Gazette of India text (PRS mirror) | Complete: 358 sections. |
| BNSS, 2023 | Gazette of India text (PRS mirror) | Complete: 531 sections. |
| IPC, 1860 | India Code text as amended to 2013 (IIT Kanpur mirror) | Predates the Criminal Law (Amendment) Act, 2018. Sections 376AB, 376DA and 376DB are added from that Act's Gazette text. Section 376 carries a note of the 2018 changes, not a rewritten text. |
| CrPC, 1973 | India Code text as amended to 2018 (government s3waas mirror) | State amendments are kept in a separate field, as printed. |
| Dowry Prohibition, NDPS, POCSO, SC/ST (Prevention of Atrocities), IT and NI Acts | India Code, fetched through its API | Current text; the "As on" date India Code prints is recorded in `sources.json`. |

- India Code itself serves its PDFs only through its web app, so mirrors on government and academic hosts were used. Each file's SHA-256 is recorded so a later rebuild can show whether a source changed.
- An earlier Maharashtra Police copy of the IPC and CrPC was rejected. It predates 2005, so it has no 41A or 436A CrPC.
- Eight BNS/BNSS headings are repaired by hand where the margin note wraps oddly. The build refuses any repair whose text is not in the source PDF.

## Consequences
- Citations can be checked deterministically (#11): the section exists, belongs to the right Act for the case's law version, and its official heading and text can be shown beside the model's reading.
- Six special statutes are in the file (#29). Any other Act (Arms Act, state Acts such as the Telangana depositors Act) returns `None` and is shown as "not checked".
- A rebuild is needed after any amendment; `tests/test_kb.py` pins the section counts and key headings, so a changed source cannot slip in unnoticed.
