# Nyaya AI: how the system works

A developer's guide to the whole system: what runs where, how a request moves through it,
what each part of the code does, and how it is built, tested and deployed.

Three ideas shape most of the design:

1. **The AI writes, the code checks.** Claude reads the FIR and writes facts, grounds and
   edits. Plain code then checks every quote against the source, every cited section against
   the official Act, every figure against the papers, and every change against the fixed
   template. Anything that fails is flagged for the lawyer and never quietly corrected.
2. **The server keeps nothing between requests.** The page holds the case and sends what
   each step needs. Nothing about a case is stored on the server unless the lawyer turns on
   My cases ([ADR 0004](adr/0004-erase-after-download.md),
   [ADR 0008](adr/0008-my-cases-cloud-storage.md)).
3. **Rules first, AI second.** Reading the FIR form, choosing the old or new law, filling the
   court heading and prayer, and checking citations are all done by rules. The AI is used only
   for what needs judgement: summarising, finding grounds, rewriting.

## At a glance

```mermaid
flowchart LR
  subgraph B["Lawyer's browser"]
    UI["Chat page<br/>index.html, plain JS"]
    LS[("localStorage<br/>case and draft versions")]
  end
  subgraph GCP["Google Cloud, asia-south1 (Mumbai)"]
    CR["Cloud Run service: nyaya<br/>FastAPI + uvicorn, Python 3.12"]
    SM["Secret Manager<br/>API key, invite codes, cases key"]
    GCS[("Cloud Storage<br/>My cases, encrypted, opt-in")]
    LOG["Cloud Logging<br/>usage and feedback events"]
    CB["Cloud Build, Artifact Registry"]
  end
  ANT["Anthropic API<br/>Claude Opus 5.5"]
  DEV["Developer laptop<br/>git, gcloud"]
  GH["GitHub<br/>repo + Actions CI"]

  UI -- "HTTPS, JSON, X-Nyaya-Code header" --> CR
  UI <--> LS
  CR -- "structured-output calls" --> ANT
  SM -- "env vars at start-up" --> CR
  CR -- "AES-GCM sealed objects" --> GCS
  CR -- "JSON lines on stdout, no case content" --> LOG
  DEV -- "git push" --> GH
  DEV -- "gcloud run deploy --source" --> CB
  CB -- "image, new revision" --> CR
```

| Piece | Technology | Role |
|---|---|---|
| Frontend | One HTML file with plain JavaScript (`nyaya/api/static/index.html`), no framework or build step | Chat interface, facts card, draft editor, version history, browser storage |
| Other pages | `classic.html` (detailed view), `privacy.html`, `templates.html` | Served by the same app |
| API | FastAPI, Pydantic v2, uvicorn | Every route; request and response bodies are Pydantic models |
| PDF reading | pypdf, pdfplumber | Page-numbered text, plus checks for scanned, locked and regional-language files |
| Word | python-docx | Reads the lawyer's drafts; writes the petition `.docx` |
| AI | Anthropic Python SDK, `claude-opus-5-5`, structured outputs | Analysis, earlier orders, drafting, review, revisions |
| Statute text | gzipped JSON lines, loaded into SQLite FTS5 in memory | Official text of BNS, BNSS, IPC, CrPC and six special Acts |
| Encryption | `cryptography` (AES-256-GCM) | My cases |
| Storage | `google-cloud-storage`, or a local folder in development | My cases |
| Hosting | Google Cloud Run, Secret Manager, Cloud Storage, Cloud Logging | Production pilot in Mumbai |
| CI | GitHub Actions | ruff, pytest, Docker build and a smoke test on every push |

## Repository layout

```
backend/
  Dockerfile              python:3.12-slim image, runs as a non-root user
  .gcloudignore           keeps .venv, .env and tests out of the Cloud Build upload
  pyproject.toml          dependencies and packaged data files
  nyaya/
    api/                  FastAPI app, invite codes, usage events, static pages
    ingestion/            PDF and Word reading, FIR form parser, document types
    law/                  old or new law resolver, IPC/CrPC to BNS/BNSS section map
    kb/                   statute knowledge base: builder and lookup and search
    analysis/             AI case analysis, earlier bail order reader, quote checking
    drafting/             petition drafting, standard templates, chat revisions,
                          the lawyer's own drafts, Word export
    verification/         citation checker, figure checker
    llm/                  the LLM interface, Claude provider, fake for tests
    storage/              My cases (encrypted case store)
    models/               CaseFacts schema (every value has a source or is unknown)
    evals/                gold set and staged evaluation (python -m nyaya.evals)
    devtools/             synthetic FIRs, drafts and orders for demos and tests
  tests/                  380 tests; the AI is always faked, nothing calls the network
docs/                     ADRs, deploy guide, evaluation results, this file
.github/workflows/ci.yml
```

## One case, end to end

```mermaid
sequenceDiagram
  actor L as Lawyer
  participant P as Page (browser)
  participant A as FastAPI on Cloud Run
  participant C as Claude
  L->>P: drops the FIR (PDF)
  P->>A: POST /api/ingest (file)
  A-->>P: page text, FIR fields with sources, law view
  P->>A: POST /api/analyse (document, fir)
  A->>C: FIR text + official text of each section
  C-->>A: analysis as JSON
  A-->>P: analysis, every quote checked against the FIR
  L->>P: answers the facts card, clicks Confirm
  P->>A: POST /api/draft (document, fir, analysis, choices, papers)
  A->>C: case details, asks for facts and grounds
  C-->>A: facts and grounds, each with a quote
  A-->>P: petition = template text + AI text, with flags
  L->>P: "make the facts shorter"
  P->>A: POST /api/revise (current draft, request, papers)
  A->>C: numbered paragraphs + the request
  C-->>A: a change plan (replace, insert, delete)
  A-->>P: new version, checked again
  L->>P: Download Word
  P->>A: POST /api/export-docx (paragraphs)
  A-->>P: .docx file
```

Step by step:

1. **Invite code.** The page asks for the code once and keeps it in `localStorage`
   (`nyaya.code`). Every API call sends it as the `X-Nyaya-Code` header.
2. **Ingest** (`POST /api/ingest`, no AI). The file is read in memory and never written to
   disk.
   - `ingestion/pdf.py` extracts page-numbered text. It refuses scanned, password-protected,
     damaged and mostly regional-language PDFs with a clear reason.
   - `ingestion/cctns.py` parses the standard police FIR form (CCTNS) by rules. Every field
     records the page and line it came from.
   - Other papers are classified as a draft, an order, a remand report or other
     (`ingestion/documents.py`).
   - `law/resolver.py` decides old or new law (IPC/CrPC or BNS/BNSS) from the dates. Where
     the dates leave a real choice, it returns a question for the lawyer instead of a guess.
     `law/section_map.py` converts sections cited under the wrong code.
3. **Analyse** (`POST /api/analyse`, one AI call).
   - `analysis/case.py` sends Claude the FIR and the official text of each cited section from
     the knowledge base.
   - Claude returns a summary, a sequence of events, each accused's role, whether each section
     fits, and points for and against bail. Every point carries a quote from the FIR.
   - `QuoteFinder` looks for each quote in the FIR, ignoring case, spacing and curly quotes,
     and records the page. A quote it cannot find is marked unverified.
4. **Facts card** (browser only). Asks only what the rules could not settle: who the client
   is, custody, earlier applications, the court, and the law where the dates are ambiguous.
5. **Draft** (`POST /api/draft`, one AI call), in `drafting/petition.py`:
   - `frame()` builds the fixed parts from the FIR and the answers: court, parties, sections,
     bail provision (BNSS 483/482 or CrPC 439/438), custody.
   - `templates.render()` lays them into the court's standard template, word for word.
   - Claude writes only the facts and the grounds. It may also use an earlier bail order
     (`analysis/order.py`), the lawyer's own draft (to restructure it) and up to 8 other papers.
   - Each ground's quote is checked against the FIR or the papers. The citation checker and
     the figure checker run on the whole draft. Anything missing is left as a highlighted
     `[blank]`.
6. **Revise** (`POST /api/revise`, one AI call per request).
   - Claude returns a change plan: replace, insert or delete numbered paragraphs, and a reply.
   - `drafting/revise.py` applies the plan. It keeps the heading, parties and title as built,
     and allows template paragraphs only to have their blanks filled. It refuses sections not
     in the Act, sections from the wrong code and any judgment, giving the reason.
   - The new version goes through the same checks again.
   - The page keeps every version and the lawyer's own edits.
7. **Export** (`POST /api/export-docx`, no AI). `drafting/docx_export.py` builds the Word file
   in memory, in court format (Times New Roman 12, 1.5 spacing), from the paragraphs as edited.
   The browser copy of the case is then erased, unless the case is in My cases.

The lawyer's own draft follows a shorter path:
- `POST /api/check-draft` runs the rule checks only: citations, the bail provision, and
  figures not in the FIR.
- `POST /api/review-draft` then asks Claude to review each paragraph against the FIR. Its
  quotes are checked too.

## Backend components

| Package | Main files | What it does |
|---|---|---|
| `api` | `app.py` | Routes, request models, security headers. At start-up it refuses to run if a template file has changed |
| | `access.py` | Invite codes (`label:code` pairs, compared in constant time) and a daily AI limit per tester, counted in memory |
| | `feedback.py` | `record()`: one JSON line per event to stdout, with counts, timings and the tester label only |
| `ingestion` | `pdf.py`, `cctns.py`, `documents.py`, `tables.py` | Read files into `RawDocument` (pages of text) and `CctnsFir` (fields with sources) |
| `law` | `resolver.py`, `section_map.py`, `data/*.csv` | Which code applies, and conversion of 42 bail-relevant sections between the old and new codes |
| `kb` | `build.py`, `store.py`, `data/statutes.jsonl.gz` | About 2,000 official sections. `section("BNS", "318(4)")` looks one up exactly; `search()` runs a full-text search. Built offline, shipped inside the package |
| `analysis` | `case.py`, `order.py` | AI analysis of the FIR and of an earlier bail order; `QuoteFinder` |
| `drafting` | `petition.py`, `templates.py`, `templates/*.txt` | Draft from the template; the AI fills `{FACTS}` and `{GROUNDS}` |
| | `revise.py` | Chat edits as checked change plans; the suggestion chips |
| | `imported.py` | The lawyer's own draft: split into paragraphs, check, review |
| | `docx_export.py` | Word output |
| `verification` | `citations.py` | Finds every section and judgment cited; checks it is in our copy of the Act, from the right code and in force on the offence date |
| | `figures.py` | `FigureIndex`: flags amounts, dates and numbers found in no source |
| `llm` | `provider.py`, `fake.py` | The one interface the code uses (below) |
| `storage` | `cases.py` | My cases: `CaseStore` over `GcsBlobs` or `DirBlobs` |
| `models` | `casefacts.py` | `CaseFacts`: a value must cite its page and quote, or be marked unknown |
| `evals` | `gold.py`, `score.py` | Staged evaluation on synthetic gold FIRs; the form and law stages run in CI |

### The AI layer

All AI calls go through one method:

```python
class LLM(Protocol):
    name: str
    def structured(self, *, system: str, user: str, output: type[T]) -> T: ...
```

- **`ClaudeLLM`** calls `client.beta.messages.parse()` on `claude-opus-5-5` with these
  settings:
  - the Pydantic model as the output format, so the answer always parses or the call fails;
  - effort `medium` and `max_tokens` 16,000;
  - the server-side fallback (`fallbacks="default"`), so a request declined by a safety
    classifier is retried on a fallback model in the same call.

  It records token counts for the usage events. It turns API errors, refusals and cut-off
  answers into `LLMError` types with plain messages.
- **`FakeLLM`** returns canned answers and records each call. Every test uses it, and the
  local test servers use it to run the full page without spending anything.
- **Credentials** come from the environment (`ANTHROPIC_API_KEY`, a Secret Manager secret on
  Cloud Run), from `backend/.env` in local development, or from an `ant auth login` profile.

Each AI feature has its own `SYSTEM` prompt and output model, next to the code that uses
them: `analysis/case.py`, `analysis/order.py`, `drafting/petition.py`, `drafting/revise.py`
and `drafting/imported.py`.

### How AI output is checked

| Check | Code | Catches |
|---|---|---|
| Quote check | `analysis/case.py` `QuoteFinder` | A ground or point that quotes words not in the FIR or the papers; marked in red, with the page when found |
| Citation check | `verification/citations.py` against `kb` | Sections not in the Act, from the wrong code (IPC in a BNS case) or not yet in force; any judgment |
| Figure check | `verification/figures.py` | Amounts, dates and numbers in no source document and not typed by the lawyer |
| Template guard | `drafting/templates.py` `only_fills_blanks` | Changes to the standard text other than filling a `[blank]` |
| Fixed parts | `drafting/revise.py` | Edits to the heading, parties or title |
| Template fingerprint | `templates/index.json` (SHA-256) | A template file edited without a new version; the app will not start |

## State and storage

| Data | Where it lives | How long |
|---|---|---|
| Uploaded files | Request memory only | Until the response is sent |
| The case: FIR text, analysis, facts, papers, every draft version | Browser `localStorage`. The page sends what each step needs with each request | Erased on download, or after 7 days |
| My cases (opt-in) | Cloud Storage bucket in Mumbai, encrypted with AES-256-GCM by the app | 30 days after the last save, or until deleted |
| Invite codes, API key, cases key | Secret Manager, read as environment variables at start-up | Until replaced |
| Usage and feedback events | Cloud Logging (`jsonPayload.event`) | 30 days by default |
| Daily AI counters | Process memory | Reset on restart |

My cases in more detail (`storage/cases.py`):
- **Object names.** Each case is two objects,
  `cases/{HMAC(owner)[:32]}/{case_id}.case` and `.meta`. The owner is the invite label, and it
  is hashed with a key, so it never appears in the name.
- **Encryption.** Both objects are sealed as `N1 + nonce + AES-GCM ciphertext`, with
  `owner|case_id|part` as associated data, so a file moved to another owner or case does not
  open.
- **Limits.** 60 cases per lawyer and 8 MB per case. Expiry is checked on every read, and a
  bucket lifecycle rule deletes anything older than 31 days.
- **Routes.** `/api/cases` lists, `PUT /api/cases/{id}` saves, `GET` opens and `DELETE`
  deletes. The page saves 1.5 seconds after each change.

## Access, limits and privacy

- **Invite codes.** Every route that reads case material requires a valid
  `X-Nyaya-Code`, or it answers 401. The AI routes also count against the tester's daily
  limit (`NYAYA_DAILY_AI_LIMIT`, default 40) and answer 429 when it is used up.
- **One instance.** The counter is in memory, which is why Cloud Run runs with
  `--max-instances 1`. The Anthropic workspace spend limit is the hard cap on cost.
- **No content in logs.** Usage records hold counts, timings, token totals and the tester
  label, never FIR text, names or draft text.
- **Security headers** on every response: `nosniff`, `no-referrer`, `DENY` framing,
  `no-store` caching. The API docs pages are switched off.
- **Data sent to Anthropic.** FIR text is sent to Anthropic for the AI steps. The pilot uses
  synthetic or anonymised FIRs, and the privacy page tells testers not to upload rape,
  sexual-assault or POCSO FIRs.

## Frontend

`nyaya/api/static/index.html` is the whole chat interface: HTML, CSS and JavaScript in one
file, with no framework and no build step.

- **`api()`** is a `fetch` wrapper that adds the invite code header and turns errors into
  readable messages.
- **The start screen** takes several files at once. Each is sent to `/api/ingest` with
  `kind=auto`, which says whether it is the FIR, a draft, an order or another paper.
- **The facts card** shows the rule results with page references and asks only what is
  needed. Its answers become `choices` for `/api/draft`.
- **The draft panel** is the editable petition. It shows highlighted blanks, sources for each
  ground, citation results, the template used, a version switcher, Copy and Download Word.
- **The chat box** sends follow-up requests to `/api/revise`. Documents added with the
  paperclip are ingested and sent with every later request.
- **Saving.** Each version is written to `localStorage`. With My cases on, the case is also
  saved with `PUT /api/cases/{id}`, and `/?case=<id>` reopens it on another device.

`/classic` is the earlier detailed view, with tabs for the summary, analysis and page text.

## Build, test and deploy

```mermaid
flowchart LR
  A["git push"] --> B["GitHub Actions"]
  B --> C["ruff + pytest"]
  C --> D["docker build + smoke test"]
  E["gcloud run deploy --source ."] --> F["Cloud Build<br/>builds Dockerfile"]
  F --> G["Artifact Registry<br/>stores image"]
  G --> H["Cloud Run<br/>new revision, 100% traffic"]
```

- **Local development.** From `backend/`:
  `.venv\Scripts\python -m uvicorn nyaya.api.app:app --reload --port 8000`. With no invite
  codes set, access is open. With no AI credentials, the page says how to add them.
- **Tests.** `python -m pytest -q`, about 8 seconds and fully offline. Lint with `ruff check`.
- **CI** (`.github/workflows/ci.yml`) runs lint and tests, builds the image, starts it, and
  checks that the page loads and that the API refuses requests without a code.
- **Deploy.** Run `gcloud run deploy` from `backend/`; the full command, the secrets and the
  My cases bucket are in [deploy.md](deploy.md). Cloud Run settings: region `asia-south1`,
  1 CPU, 1 GiB, 300-second timeout, concurrency 20, minimum 0 and maximum 1 instance,
  unauthenticated access (the invite codes are the gate).
- **Cloud Run quirk.** Google's front end reserves paths ending in `z`, so `/healthz` answers
  404 from outside. Check `/api/cases/config` instead.

### Configuration

| Variable | Source on Cloud Run | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | secret `anthropic-api-key` | Claude API key |
| `NYAYA_INVITE_CODES` | secret `nyaya-invite-codes` | `label:code,label:code`. If unset, access is open (development only) |
| `NYAYA_DAILY_AI_LIMIT` | env var | AI calls per tester per day, default 40 |
| `NYAYA_CASES_KEY` | secret `nyaya-cases-key` | 32 random bytes, base64. With a bucket or folder, turns My cases on |
| `NYAYA_CASES_BUCKET` / `NYAYA_CASES_DIR` | env var | Where My cases are stored (bucket in production, folder in development) |
| `NYAYA_CASES_DAYS` | env var | Days a case is kept after the last save, default 30 |
| `NYAYA_FEEDBACK_FILE` | not set | Also append usage events to a file (local use) |

## API reference

Access is one of: **open** (no code needed), **code** (needs a valid invite code), or
**code + AI** (needs a code and counts one AI call against the daily limit).

| Route | Access | What it does |
|---|---|---|
| `GET /`, `/classic`, `/privacy`, `/templates` | open | Pages |
| `GET /sample-fir.pdf`, `/sample-draft.docx`, `/sample-order.pdf` | open | Synthetic demo documents |
| `GET /templates/{id}/v{n}.docx` | open | A standard template as a labelled Word sample |
| `GET /api/access` | open | Whether a code is needed, and whether the one sent works |
| `GET /api/ai-status` | open | Whether AI credentials are configured, and the model |
| `GET /api/templates` | open | The templates and the version used for each court |
| `GET /api/cases/config` | open | Whether My cases is on, and for how many days |
| `POST /api/ingest` | code | File in; page text, FIR fields, law view or draft paragraphs out |
| `POST /api/analyse` | code + AI | Case analysis with checked quotes |
| `POST /api/read-order` | code + AI | Reasons from an earlier bail order, checked against it |
| `POST /api/draft` | code + AI | Petition from the template, AI facts and grounds, all checks |
| `POST /api/revise` | code + AI | One chat edit as a new checked version |
| `POST /api/check-draft` | code | Rule checks on the lawyer's own draft, no AI |
| `POST /api/review-draft` | code + AI | AI review of the lawyer's draft against the FIR |
| `POST /api/export-docx` | code | Word file from the edited paragraphs |
| `POST /api/feedback` | code | The lawyer's rating and comments |
| `GET`, `PUT`, `DELETE /api/cases[/{id}]` | code | My cases: list, save, open, delete, for that code only |

## The original design, and what changed

The high-level design ("Nyaya AI v0.1 - High-Level Design") planned a LangGraph pipeline of
nine steps with two lawyer checkpoints:

Extract → Resolve law → **Confirm facts** → Retrieve law → Bail grounds → Draft → Verify →
**Review draft** → (Revise draft → Verify)* → Export

- **Still true.** The law resolver and the citation checker are rules, never the AI. The
  lawyer confirms the facts before drafting, and every revision is checked again. If the
  lawyer changes the offence date, FIR date or sections, the law is resolved again
  ([ADR 0001](adr/0001-regime-split.md)).
- **Built differently.** The steps run as separate API calls driven by the chat page
  ([ADR 0003](adr/0003-chat-first-ui.md)), not as a graph on the server. The server keeps no
  state, so it needs no checkpoints. Retrieval is exact lookup in the statute knowledge
  base, plus the official text given to the AI, not a vector search.
- **Not built yet.** The graph itself, with Postgres and pgvector, the React frontend, and
  the loop that sends a draft failing a blocking check back to drafting (at most twice).

## Known limits and next steps

- **Scale.** One instance and an in-memory counter. More testers need a shared counter, such
  as Redis or Firestore, and then more instances.
- **Accounts.** None yet: the invite code is the identity. Accounts, firm-wide cases and an
  audit of who opened what are planned in #8, and erase rules for all server data in #26.
- **Documents.** Typed English FIRs in the standard police form only; no scanned FIRs (OCR)
  or regional languages.
- **Judgments.** No checked list of judgments yet, so any cited judgment is flagged (#9 to #11).
- **Web address.** A custom domain in Mumbai needs a Google load balancer in front of Cloud
  Run, because Cloud Run's domain mapping is not offered in asia-south1.
- **API key.** Keyless access from Cloud Run to Anthropic (workload identity federation)
  could replace the stored key later.
