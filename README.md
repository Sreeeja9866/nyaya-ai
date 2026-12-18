# Nyaya AI

**An AI assistant that turns an FIR into a review-ready bail petition, with every statutory citation checked before a lawyer sees it.**

> Status: early development (v0.1). The design is complete and the first deterministic components are built and tested. The LLM pipeline, retrieval and UI are in progress. See [Status](#status) for exactly what exists today.

---

## The problem

When someone is arrested, or fears arrest, in India, their lawyer has to file a bail petition quickly. Drafting one by hand means reading the FIR, pulling out the facts, working out which sections of which law apply, finding supporting provisions and judgments, and writing it all up in the court's format. It is repetitive, time-pressured work, and mistakes carry real consequences for the client.

Two things make this harder to automate than it looks.

**1. India changed its criminal laws on 1 July 2024.**
The Indian Penal Code, Code of Criminal Procedure and Evidence Act were replaced by the Bharatiya Nyaya Sanhita (BNS), Bharatiya Nagarik Suraksha Sanhita (BNSS) and Bharatiya Sakshya Adhiniyam (BSA). For example, the anticipatory bail provision moved from CrPC section 438 to BNSS section 482. Which code applies depends on dates, and an FIR can mix old and new. Citing the wrong code in a court document is an error a lawyer cannot afford, and general-purpose AI tools frequently get this wrong.

**2. Language models invent citations.**
A model asked to write a legal document will happily produce a section number or a case name that sounds right and does not exist. In legal work a single fabricated citation can damage a lawyer's credibility with the court.

Lawyers also told us the tools they have tried feel overwhelming: too many panels and options for a task they want to finish in minutes.

## The idea

Use AI for what it is good at (reading messy documents, drafting prose) and use ordinary, testable code for everything where the law is certain. Never let the model decide which law applies or whether a citation is real.

- **Grounded.** Every provision in a draft must come from a verified legal knowledge base, not from the model's memory.
- **Rules where law is certain.** The choice between old and new law is made by a deterministic rule, not a prompt.
- **Ask, don't guess.** If the FIR does not state a fact (say, the date of the offence), the system asks the lawyer. It does not fill the gap.
- **The lawyer stays in control.** Two human checkpoints: confirm the extracted facts, then review the draft. The output is an editable Word file. Nothing is ever filed automatically.
- **Measurable.** Every stage is traced and scored against cases reviewed by a practising advocate, so a bad draft can be traced to the stage that caused it.

## What the user sees

A single, chat-style conversation, deliberately as simple as ChatGPT or Claude.

1. Choose regular or anticipatory bail and upload the FIR. You can add your own draft (Word, or typed), an earlier bail order and other papers in the same step.
2. The assistant replies with a short card of the extracted facts, each with its page reference. Anything missing is highlighted with a field to fill in. One button: *Confirm facts*.
3. It tells you which law it applied and why, then opens the draft beside the chat.
4. Verified citations are marked. Claims the FIR does not support are highlighted for the lawyer to confirm.
5. Ask for changes in plain language ("add a ground that he will cooperate"). Each change becomes a new version and is re-verified.
6. Download Word.

A clickable mock (sample data only) is here: <https://claude.ai/artifact/X1gjd15biJSNd8XEGHdiNa>. Design rationale: [ADR 0003](docs/adr/0003-chat-first-ui.md).

## How it works

```mermaid
flowchart LR
  A[Extract facts<br/>LLM] --> B[Resolve law version<br/>RULES]
  B --> C{{Confirm facts<br/>lawyer}}
  C --> D[Retrieve law<br/>hybrid search]
  D --> E[Bail grounds<br/>LLM + tools]
  E --> F[Draft petition<br/>LLM + template]
  F --> G[Verify citations<br/>RULES]
  G -->|blocking flag, max 2 retries| F
  G --> H{{Review draft<br/>lawyer}}
  H -->|follow-up edit| F
  H --> I[Export Word]
```

The two highlighted rule-based steps are the core design decision. They decide which law applies and whether a citation is real, so the model can never introduce a provision on its own.

| Piece | Approach |
|---|---|
| Orchestration | LangGraph state machine with two human-in-the-loop pauses, state checkpointed in Postgres so a case resumes where it stopped |
| Extraction | LLM with a strict Pydantic schema. Every field carries a source quote and page, or is marked `unknown` |
| Law version | Deterministic resolver on dates, plus an old-to-new section mapping table |
| Retrieval | Exact section-number lookup first, then keyword and vector search, then rerank (Postgres full-text and pgvector, one database) |
| Citation check | Every cited section or judgment must exist in the knowledge base under the right regime, or it is flagged inline |
| Evaluation | pytest harness scoring each stage against a lawyer-reviewed gold set, run in CI, with regressions blocking merges |
| Confidentiality | Per-lawyer isolation enforced in the database (row-level security), encryption at rest and in transit, synthetic data only in development |

Full design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Interesting engineering decisions

- **Two legal regimes, not one.** The original design picked the old or new law from the offence date alone. After review with a practising advocate, the procedural code (CrPC vs BNSS, which holds the bail sections) follows the FIR registration date, so an older FIR keeps CrPC even when bail is heard later. Where the offence predates 1 July 2024 but the FIR does not, the resolver asks the lawyer, pre-selecting BNS only when the FIR itself cites BNS offences. An offence that continues across the cut-over follows the FIR date. Sections written under the other code are converted and each conversion is confirmed: [ADR 0001](docs/adr/0001-regime-split.md), [advocate review](docs/advocate-review-2026-12.md).
- **Erase after download, unless the lawyer opts in.** By default, case data (FIR, facts, drafts) is deleted once the lawyer downloads the petition; only content-free metrics remain: [ADR 0004](docs/adr/0004-erase-after-download.md). A lawyer can choose to keep cases in "My cases", encrypted in Mumbai for 30 days: [ADR 0008](docs/adr/0008-my-cases-cloud-storage.md).
- **Unknown beats a plausible guess.** The data model makes it impossible to represent a fact with no source and no `unknown` flag. A value must cite its page and quote, or be explicitly unknown ([casefacts.py](backend/nyaya/models/casefacts.py)).
- **Chat interface, fixed workflow.** Typing "just draft it" cannot skip fact confirmation, and a follow-up edit cannot skip citation verification. The workflow rules live in the backend, not in the UI.
- **Metrics tied to failure modes.** Targets include field-level extraction F1 of at least 0.90, Recall@5 of at least 0.95 on gold sections, at most 2% unsupported claims, and zero fabricated citations reaching the lawyer unflagged.

## What we are building toward

**The goal for v0.1:** a lawyer uploads a typed FIR and, within a couple of minutes of confirming the facts, has a review-ready regular or anticipatory bail petition in Word. Every statutory citation is checked, every fact traces to the FIR, and anything uncertain is flagged for the lawyer instead of hidden.

**What success looks like.** These are targets we will measure against a gold set of about 20 FIRs reviewed by a practising advocate, not results we have achieved yet:

| Area | Target |
|---|---|
| Fact extraction | Field-level F1 of at least 0.90 |
| Choosing old vs new law | 100% correct on the test set (rule-based) |
| Finding the right provisions | Recall@5 of at least 0.95 |
| Unsupported claims in a draft | At most 2% of claims |
| Fabricated citations reaching the lawyer unflagged | Zero |
| Draft quality | Average of 4 or more out of 5, rated blind by a senior advocate |
| How much of the draft the lawyer keeps | At least 70% |
| Time to a review-ready draft | At least 60% faster than the manual baseline |
| Latency | Extraction under 30 seconds, full draft under 2 minutes after facts are confirmed |

**Scope of v0.1.** Regular and anticipatory bail petitions only, starting with the Sessions Courts and the High Court in Telangana, from typed (not scanned) English-language FIRs, supported by the main criminal codes and a small curated set of 10 to 20 landmark bail judgments. Output is an editable Word file.

**Deliberately out of scope for now:** scanned, handwritten or regional-language FIRs; other petition types; filing with the court; predicting bail outcomes; use by the general public; model fine-tuning; fully autonomous multi-agent workflows.

**Where it could go next** (not committed, depends on what advocates need after the pilot):
- More courts, states and petition types, each with its own advocate-approved template
- Scanned and regional-language FIRs
- A larger case-law base with checks that a cited judgment actually held what the draft says
- Growing the gold set from 20 to 50 cases with more advocates
- Team workspaces for law firms

### Roadmap

| Milestone | Focus | Outcome |
|---|---|---|
| **M1: Core engine** | Ingestion, fact extraction, law-version rules, knowledge base, retrieval, citation verifier, evaluation harness | The backend works end to end and is measured, with no UI needed |
| **M2: Chat UI and drafting** | Chat frontend, facts card, draft panel, drafting and grounds skills, follow-up edits, Word export | A lawyer can use it from upload to download |
| **Pilot** | A few invited advocates use it on anonymised cases | Real measurements of quality, time saved and trust, then decide what to build next |

## Status

This is a real project under active development, not a finished product.

**Built and tested**
- Project scaffold with CI (lint and tests on every push)
- `CaseFacts` schema with source-or-unknown validation
- Law Version Resolver built on two rounds of advocate review: FIR-date procedural rule, continuing offences, anticipatory bail before an FIR, and "ask, don't guess" for missing dates and unsettled cases
- Section-mapping table of 42 bail-relevant sections from the advocate's list, down to the sub-section, with 41 of 42 rows checked against the official BPR&D correspondence tables ([verification](docs/section-map-verification.md)), plus conversion of sections cited under the wrong code
- Gold set of five synthetic FIRs and a staged evaluation (form, law, analysis, draft); the form and law stages gate CI ([results](docs/evals.md))
- PDF ingestion: page-numbered text from typed PDFs, with clear rejections for scanned, password-protected, damaged and mostly regional-language files, and per-page flags for mixed Telugu or Hindi text
- Rule-based reader for the standard police FIR form (CCTNS): FIR details, sections, dates, complainant, accused, complaint and officer, each with the page and line it came from, plus the law-version check
- AI case analysis (Claude Opus 5.5, structured outputs): summary, sequence of events, each accused's alleged role, whether each section fits the allegations, and points for and against bail. Every point quotes the FIR, and the code checks each quote against the FIR before showing it ([ADR 0002](docs/adr/0002-llm-provider.md))
- Bail petition draft from three clicks (who the client is, custody, earlier applications): the court heading, parties, section, custody, undertaking, declaration and prayer are filled in by rules, and the AI writes the facts and grounds in the advocate's style. Anything the FIR does not give is left as a highlighted [blank], never guessed. Each ground's quote is checked against the FIR, and grounds that rely on words not in the FIR are marked in red
- An editable draft in the page, with a filing checklist, and a Word (.docx) download in court format (Times New Roman 12, 1.5 spacing)
- A chat page, as simple as ChatGPT: choose regular or anticipatory bail, upload the FIR and add optional notes. A facts card with page references asks only for what is needed (the client, the law version where the dates leave a choice, earlier applications), and one *Confirm facts and draft* button. Progress is one line, and the draft opens beside the chat. The earlier detailed view, with tabs for the summary, analysis and page text, is kept at `/classic`
- Follow-up edits in chat ("add a ground that he will cooperate"):
  - Each request makes a new version; earlier versions are kept, and the lawyer's own edits carry over.
  - Every version's citations are checked again.
  - A change that would add a section not in our copy of the Act, from the wrong code or not yet in force, or any judgment, is refused with the reason.
  - A figure that is in neither the FIR, the lawyer's message nor the earlier draft is marked for checking.
  - If a request needs a fact the FIR does not give, the assistant asks for it instead of guessing.
  - The heading, parties and title stay as the rules built them. Suggestion chips come from a fixed list.
- Pilot readiness: invite codes and a daily AI limit per tester, a privacy notice and one-time agreement (with a warning not to upload sexual-offence or POCSO FIRs), drafts saved only in the lawyer's browser and erased on download or after 7 days, and a feedback form. Usage records hold counts and timings, never case content
- Container image built and smoke-tested in CI, with a [deployment guide](docs/deploy.md) for Google Cloud Run in Mumbai
- Statute knowledge base: the official text of every section of the BNS, BNSS, IPC and CrPC (about 2,000 sections, with state amendments to the CrPC kept apart), and of the Dowry Prohibition, NDPS, POCSO, SC/ST, IT and NI Acts, built from Gazette and India Code copies. It offers exact lookup down to the sub-section, and keyword search ([ADR 0005](docs/adr/0005-statute-knowledge-base.md))
- Citation verifier, with no AI. Every section and judgment cited in the draft is found and checked:
  - The section must be in our copy of the Act, from the code the case is under, and in force on the offence date.
  - Anything else is listed for the lawyer and its paragraph is marked.
  - The analysis shows the official heading and text of each section beside the AI's reading, and the AI is given that text when it judges whether a section fits. Tested on 66 drafts with planted fabricated citations: none passes unflagged.
- The lawyer's own documents ([ADR 0006](docs/adr/0006-lawyer-documents-and-high-court.md)):
  - Several files at once, each recognised by rules as an FIR, a draft, an order or a remand report.
  - A draft brought in Word or typed can be *checked and improved*: its citations and bail provision are checked, its figures are checked against the FIR, and the AI reviews each paragraph against the FIR (quotes checked) and suggests improvements. Or it can be *restructured* into a full petition.
  - An earlier bail order is read for its reasons, each checked against the order, and the new petition answers each one.
  - High Court petitions, pre-selected when the Sessions Court has refused bail.
  - Documents can be added later from the chat box (for example a note of grounds), and every later change can use them. A ground taken from one quotes it, and the quote is checked and linked to its page.
- Standard petition templates for the District and Sessions Court and for the High Court ([ADR 0007](docs/adr/0007-standard-templates.md)):
  - The formal text of every petition comes, word for word, from one fixed template file per court. The AI writes only the facts and grounds.
  - Each file is pinned by its fingerprint, so an edited template is refused. A change means a new version.
  - Every draft records the version it was built on.
  - In chat, the AI can only fill blanks in template paragraphs.
  - The templates can be read, and downloaded in Word, at `/templates`.
- My cases, if the lawyer opts in ([ADR 0008](docs/adr/0008-my-cases-cloud-storage.md)):
  - Each case, with every version and paper, is encrypted (AES-256-GCM) in the app and kept in a Google Cloud Storage bucket in Mumbai.
  - The lawyer can reopen it on any device with their invite code. No other lawyer can see it.
  - Cases are kept for 30 days after the last save and can be deleted at any time.
- Ready for daily use: the daily AI limit per lawyer is kept in Cloud Storage (it survives restarts and works across instances, and a failed call is not counted), the AI call has a timeout and retries with backoff, every log record carries a request id and the cost, and errors show a reference the lawyer can quote. Capacity, release steps and daily checks: [operations](docs/operations.md)
- 390 unit tests (the AI is replaced by a fake in tests; no test calls the network)

**Designed, ticketed, not yet built:** filling missing facts inside the facts card, state Acts (such as the Telangana depositors Act), a checked list of judgments, workflow graph, React frontend.

**Open items needing legal input:** a check of 20 inferred rows and one disputed row in the section map, sample petitions for the template, test FIRs, and the set of landmark judgments to include.

Roadmap and tickets: [project board](https://github.com/users/Sreeeja9866/projects/7) and [issues](https://github.com/Sreeeja9866/nyaya-ai/issues). Milestone 1 builds the core engine; Milestone 2 builds the chat UI and drafting.

## Tech stack

**Running now:** Python 3.12, FastAPI, Pydantic v2, the Anthropic SDK (Claude Opus 5.5 with structured outputs), pypdf and pdfplumber, python-docx, SQLite FTS5 for the statute text, AES-256-GCM with Google Cloud Storage for My cases, a single-file HTML and JavaScript page, pytest and ruff. Hosted on Google Cloud Run in Mumbai, with Secret Manager and Cloud Logging; CI on GitHub Actions. How it all fits together: [architecture](docs/ARCHITECTURE.md).

**Planned, not built:** a workflow graph (LangGraph), Postgres with pgvector, a React frontend, tracing (Langfuse).

## Run the tests

```
cd backend
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

## Try the PDF reading step locally

```
cd backend
.venv\Scripts\activate
uvicorn nyaya.api.app:app --port 8000
```

Open http://127.0.0.1:8000, then upload a typed PDF or click "Try with a made-up FIR". Files are read in memory and never saved.

The AI analysis and the bail petition need Claude API credentials: sign in with `ant auth login`, or put `ANTHROPIC_API_KEY=...` in `backend/.env` (gitignored). The AI step sends the FIR text to the Anthropic API, so use made-up or anonymised FIRs.

## Important notes

- **Not legal advice and not a filing tool.** Output is a draft for a qualified advocate to review and edit.
- **Privacy.** FIRs contain personal data of accused persons and complainants. Development and evaluation use synthetic or anonymised documents only. Never commit real case data to this repository.
- The section mapping and legal reasoning in this repository are provisional until reviewed by a practising advocate.
