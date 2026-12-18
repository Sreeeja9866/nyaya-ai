# Running Nyaya AI for lawyers

How to keep the live service correct, see what it is doing, release changes safely and
grow it. Deployment from scratch is in [deploy.md](deploy.md); measuring quality is in
[evals.md](evals.md).

The order of priorities: **a correct draft, then an available service, then a cheap one.**
A wrong citation reaching a court costs a lawyer far more than a slow page.

## 1. Capacity: 40 petitions a day

One petition is about 3 to 5 AI calls: analysis, draft, and usually one to three chat
changes. Reading an earlier order or reviewing the lawyer's own draft adds one each.

| | Per petition | 40 a day | Source |
|---|---|---|---|
| AI calls | 3 to 5 | 120 to 200 | the workflow above |
| Cost, analysis + draft | $0.12 | $4.80 | gold set, 17 Dec 2026 ([evals.md](evals.md)) |
| Cost, with chat changes | about $0.15 to $0.25 | about $6 to $10 | estimate; the `cost_usd` field in the logs now gives the real figure |
| Time to a draft | about 40 s | | gold set average |

What limits it, and the setting that covers it:

| Limit | At 40 a day | Setting |
|---|---|---|
| One Cloud Run instance | Each AI call mostly waits on the network, so one instance with 1 CPU serves 20 requests at once. 40 a day is about 5 an hour at a working-day peak. | `--concurrency 20`, `--max-instances 3` for a margin |
| Daily limit per lawyer | 60 calls is about 12 to 20 petitions per lawyer per day | `NYAYA_DAILY_AI_LIMIT` |
| Daily limit kept in memory | Reset whenever the instance stopped, and blocked more than one instance | `NYAYA_USAGE_BUCKET` (deploy.md, step 4b) |
| Anthropic rate limits | Depend on the account's usage tier: check requests and tokens per minute in the Anthropic Console. 200 calls a day is low, but ten lawyers starting at 10:30 IST is a burst. The SDK retries a 429 twice with backoff. | Console → Limits; raise the tier before the pilot grows |
| Anthropic spend limit | The hard cap on cost. Set it to about twice the expected month (about $300 to $600 at 40 a day). | Console → workspace spend limit |
| Cold start | With `--min-instances 0` the first request after a quiet spell waits for the container to start | `--min-instances 1` during Indian working hours, if lawyers notice |

**So 40 petitions a day runs on the current setup**, once the usage bucket is on.

## 2. Release steps (any change reaching lawyers)

1. **CI green.** The form and law stages of the gold set, and all unit tests, run on every
   push. Never deploy a red build.
2. **AI evals, if the change can alter what the AI writes.** That means any change to a
   prompt (`SYSTEM` in `analysis/`, `drafting/`), the model or `effort`, a template, the
   knowledge base, the section map, or the verifier. Run:

   ```
   cd backend
   python -m nyaya.evals --ai --runs 3 --out eval-YYYY-MM-DD.json
   ```

   Ship only if no check fails in every run, and the "unstable" list is no longer than the
   last baseline. Add the scores as a new row in [evals.md](evals.md). About $2 for five
   FIRs, three runs.
3. **Deploy without traffic**, check, then switch:

   ```powershell
   gcloud run deploy nyaya --source . --region asia-south1 --no-traffic --tag candidate `
     (same flags as deploy.md)
   ```

   Open the `candidate` URL it prints, draft the made-up FIR end to end, download the Word
   file. Then:

   ```powershell
   gcloud run services update-traffic nyaya --region asia-south1 --to-latest
   ```

4. **Roll back** in one command if anything looks wrong:

   ```powershell
   gcloud run revisions list --service nyaya --region asia-south1
   gcloud run services update-traffic nyaya --region asia-south1 --to-revisions PREVIOUS_REVISION=100
   ```

5. Watch the logs (section 3) for the next hour.

Release outside Indian court hours (before 9:30 or after 18:00 IST) when you can.

## 3. Daily checks (5 minutes)

Every record is one JSON line in Cloud Logging, with no case content (ADR 0004). Every
record from one request carries the same `request_id`. In Logs Explorer:

| Look for | Query | Act when |
|---|---|---|
| AI failures | `jsonPayload.event=~"_failed$"` | More than a few a day; group by `jsonPayload.code` |
| Drafts with citation problems | `jsonPayload.event="draft" AND jsonPayload.citation_problems>0` | Any: open the pattern (which section, which code) and add a gold case |
| Unsupported grounds | `jsonPayload.event="draft" AND jsonPayload.unverified>0` | A rising count after a release means the prompt drifted |
| Cost | `jsonPayload.cost_usd>0` (sum by day) | Above the monthly budget's daily share |
| Usage counter | `jsonPayload.event="usage_counter_error"` | Any: the daily limit is not being enforced |
| Feedback | `jsonPayload.event="feedback"` | Every "no" or "partly": read the comment |

## 4. When a lawyer reports a problem

1. Ask for the **Reference** shown in the error message (the request id), or the time.
2. Find it: `jsonPayload.request_id="<reference>"`. You will see the step, the error code, the
   timings and the counts, never the FIR.
3. If the draft was wrong (not an error): ask the lawyer for an anonymised copy of the FIR
   with the names changed. Add it to the gold set (`evals/gold.py`) with the correct answer,
   then fix the code or prompt until it passes. **Every reported mistake becomes a test**, so
   it cannot come back.

| Symptom | Likely cause | First step |
|---|---|---|
| "The AI service is busy" | Anthropic 429 after retries | Check Console → Limits and usage; raise the tier |
| "The AI took too long" | A call ran past 150 s | Check Anthropic status; try again; look for a very long FIR |
| "You have used today's AI runs" | The lawyer reached the daily limit | Raise `NYAYA_DAILY_AI_LIMIT` or give them a higher limit |
| "The AI declined" | Safety refusal even after the fallback model | Note the request id; check the FIR type (POCSO is excluded) |
| 503 "not set up" | API key missing or revoked | Secret Manager → `anthropic-api-key` |

## 5. Growing past the pilot

Change one thing at a time, and only when a number in section 3 says it is needed.

| Stage | Volume | What changes |
|---|---|---|
| **Now** | up to about 100 petitions a day | Usage bucket on, up to 3 instances, release steps above, gold set grown to 20 real anonymised FIRs |
| **Next** | 100 to 500 a day, several firms | `--min-instances 1`; prompt caching on the fixed system prompts and templates; tracing per stage (Langfuse or OpenTelemetry); limits per firm, not just per lawyer; a higher Anthropic tier |
| **Later** | 500+ a day | Drafts as background jobs (Cloud Tasks) so a slow AI call never holds a browser request; case state in Postgres; the workflow as a LangGraph graph with checkpoints so a case resumes after a restart; Firestore or Redis instead of the usage bucket |

Correctness does not change with scale: every stage that decides the law or checks a
citation stays rule-based, every draft is checked before the lawyer sees it, and the gold
set gates every release.
