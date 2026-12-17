# Deploying the pilot (Google Cloud Run, Mumbai)

This puts Nyaya AI on a private HTTPS link for invited advocates. It takes about 30 minutes
the first time. Steps marked **(you)** need your own accounts; nothing secret is ever put in
the repository, the image or a chat.

## What runs where

| Piece | Where | Notes |
|---|---|---|
| The app (FastAPI + pilot page) | Cloud Run, region `asia-south1` (Mumbai) | One container, built from `backend/Dockerfile` |
| Claude API key, invite codes | Google Secret Manager | Read by the app at start-up as environment variables |
| Usage and feedback records | Cloud Logging | Content-free JSON lines (ADR 0004); kept 30 days by default |
| FIRs and drafts | Nowhere on the server | Held in memory for one request; drafts are saved only in the lawyer's browser |

## 1. Anthropic: an API key with a spending cap (you)

1. In the [Anthropic Console](https://console.anthropic.com), create a workspace for the pilot
   (for example `nyaya-pilot`) and set a monthly spend limit on it.
2. Create an API key in that workspace. Keep it in your password manager, not in a file in
   the repository and not in chat.
3. Confirm the data-retention terms that apply to the account and record them in
   `docs/adr/0002-llm-provider.md` and on the privacy page (`backend/nyaya/api/static/privacy.html`).

## 2. Google Cloud project (you)

1. Create a Google Cloud account and a project (for example `nyaya-pilot`) with billing on.
   Set a budget alert under Billing → Budgets.
2. Install the [gcloud CLI](https://cloud.google.com/sdk/docs/install), then:

```powershell
gcloud auth login
gcloud config set project nyaya-pilot
gcloud config set run/region asia-south1
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
```

## 3. Secrets (you)

Make one invite code per tester. Labels (before the colon) appear in the usage records;
codes (after it) are what the tester types.

```powershell
cd backend
.venv\Scripts\python -c "import secrets; print(','.join(f'adv{i}:' + secrets.token_urlsafe(9) for i in range(1, 6)))"
```

Create the two secrets in the Cloud Console (Security → Secret Manager → Create secret),
pasting the values there, with the location set to `asia-south1`:

- `anthropic-api-key`: the key from step 1
- `nyaya-invite-codes`: the line printed above, for example `adv1:Xy...,adv2:Ab...`

Let Cloud Run read them (replace `PROJECT_NUMBER`, shown on the Cloud Console home page):

```powershell
foreach ($s in "anthropic-api-key", "nyaya-invite-codes") {
  gcloud secrets add-iam-policy-binding $s --member "serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com" --role roles/secretmanager.secretAccessor
}
```

## 4. Deploy

From `backend/`:

```powershell
gcloud run deploy nyaya --source . --region asia-south1 --allow-unauthenticated `
  --max-instances 1 --min-instances 0 --cpu 1 --memory 1Gi --timeout 300 --concurrency 20 `
  --set-secrets "ANTHROPIC_API_KEY=anthropic-api-key:latest,NYAYA_INVITE_CODES=nyaya-invite-codes:latest" `
  --set-env-vars "NYAYA_DAILY_AI_LIMIT=40"
```

- `--allow-unauthenticated` makes the page reachable; the invite codes protect everything that
  reads FIRs or calls the AI.
- `--max-instances 1`: the daily limit per tester is counted in memory, so the pilot runs one
  instance. A restart resets the counters, so the Anthropic spend limit (step 1) is the hard cap.
- `--timeout 300`: an analysis or draft can take a minute.

The command prints the service URL (`https://nyaya-....a.run.app`). Re-run the same command to
deploy a new version.

## 5. Check it

1. Open the URL. You should see "Before you start" asking for an invite code.
2. Enter a code, agree, click "Try with a made-up FIR", then draft a petition.
3. Send feedback on the draft.

## 6. Invite testers (you)

Send each advocate the link and their own code, separately. Ask them to read the privacy
notice and not to upload rape, sexual-assault or POCSO FIRs.

To add or remove a tester, add a new version of the `nyaya-invite-codes` secret and re-run the
deploy command.

## 7. Reading usage and feedback

Cloud Console → Logging → Logs Explorer, with this query:

```
resource.type="cloud_run_revision"
resource.labels.service_name="nyaya"
jsonPayload.event="feedback"
```

Other events: `ingest`, `analysis`, `draft`, `export` and the `*_failed` events, with timings,
counts and the tester label only. To keep them past 30 days, add a log sink to BigQuery or a
storage bucket.

## Not in the pilot yet

- Accounts and saved cases across devices (Postgres, #8), and server-side erase rules (#26)
- Scanned FIRs (OCR)
- Cited judgments (knowledge base and citation checker, #9 to #11)
