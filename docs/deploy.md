# Deploying the pilot (Google Cloud Run, Mumbai)

This puts Nyaya AI on a private HTTPS link for invited advocates. It takes about 30 minutes
the first time. Steps marked **(you)** need your own accounts; nothing secret is ever put in
the repository, the image or a chat.

## What runs where

| Piece | Where | Notes |
|---|---|---|
| The app (FastAPI + pilot page) | Cloud Run, region `asia-south1` (Mumbai) | One container, built from `backend/Dockerfile` |
| Claude API key, invite codes | Google Secret Manager | Read by the app at start-up as environment variables |
| Daily AI-call counts per tester | Cloud Storage bucket in `asia-south1` | Tiny `usage/<day>/<label>` objects, deleted after 7 days; no case content |
| Usage and feedback records | Cloud Logging | Content-free JSON lines (ADR 0004); kept 30 days by default |
| FIRs and drafts | Nowhere on the server, unless the lawyer turns on My cases | Held in memory for one request; drafts are saved in the lawyer's browser |
| My cases (opt-in) | Cloud Storage bucket in `asia-south1` | Encrypted by the app before storing (ADR 0008); deleted 30 days after the last save |
| Encryption key for My cases | Google Secret Manager | Without it the bucket's files cannot be read |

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
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com storage.googleapis.com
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

## 4. My cases: bucket and key (optional)

Skip this step to run without My cases: the page then hides the button and nothing is kept.
Turn it on only once the advocate has agreed to ADR 0008.

Pick a bucket name; it must be unique across Google Cloud, for example `nyaya-pilot-cases`.
From the repository root:

```powershell
$bucket = "nyaya-pilot-cases"
gcloud storage buckets create "gs://$bucket" --location asia-south1 --uniform-bucket-level-access `
  --public-access-prevention --soft-delete-duration 0 --lifecycle-file docs/cases-lifecycle.json
gcloud storage buckets add-iam-policy-binding "gs://$bucket" `
  --member "serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com" --role roles/storage.objectUser
```

- `--soft-delete-duration 0`: a case the lawyer deletes is gone at once, not kept for 7 days.
- The lifecycle rule deletes a case 31 days after it was last saved, even if the app never
  looks at it again.

Make the encryption key and store it straight in Secret Manager, without it being shown or
written to a file:

```powershell
backend\.venv\Scripts\python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode(), end='')" |
  gcloud secrets create nyaya-cases-key --data-file=- --replication-policy user-managed --locations asia-south1
gcloud secrets add-iam-policy-binding nyaya-cases-key `
  --member "serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com" --role roles/secretmanager.secretAccessor
```

Never replace this key while cases are saved: a new key makes every saved case unreadable.

## 4b. Daily limit that survives restarts (do this before live use)

Without it the daily count per tester is kept in memory: it resets whenever Cloud Run stops
the idle instance, and only one instance can run. With it, counts are shared by every
instance and kept for the Indian day.

```powershell
$usage = "nyaya-pilot-usage"
gcloud storage buckets create "gs://$usage" --location asia-south1 --uniform-bucket-level-access `
  --public-access-prevention --soft-delete-duration 0 --lifecycle-file docs/usage-lifecycle.json
gcloud storage buckets add-iam-policy-binding "gs://$usage" `
  --member "serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com" --role roles/storage.objectUser
```

Then add `NYAYA_USAGE_BUCKET=nyaya-pilot-usage` to `--set-env-vars` below. If the bucket
cannot be reached, calls are allowed and a `usage_counter_error` record is logged, so check
for those (docs/operations.md).

## 5. Deploy

From `backend/`, without My cases:

```powershell
gcloud run deploy nyaya --source . --region asia-south1 --allow-unauthenticated `
  --max-instances 3 --min-instances 0 --cpu 1 --memory 1Gi --timeout 300 --concurrency 20 `
  --set-secrets "ANTHROPIC_API_KEY=anthropic-api-key:latest,NYAYA_INVITE_CODES=nyaya-invite-codes:latest" `
  --set-env-vars "NYAYA_DAILY_AI_LIMIT=60,NYAYA_USAGE_BUCKET=nyaya-pilot-usage"
```

With My cases, add the key and the bucket:

```powershell
gcloud run deploy nyaya --source . --region asia-south1 --allow-unauthenticated `
  --max-instances 3 --min-instances 0 --cpu 1 --memory 1Gi --timeout 300 --concurrency 20 `
  --set-secrets "ANTHROPIC_API_KEY=anthropic-api-key:latest,NYAYA_INVITE_CODES=nyaya-invite-codes:latest,NYAYA_CASES_KEY=nyaya-cases-key:latest" `
  --set-env-vars "NYAYA_DAILY_AI_LIMIT=60,NYAYA_USAGE_BUCKET=nyaya-pilot-usage,NYAYA_CASES_BUCKET=nyaya-pilot-cases"
```

To turn My cases off again, deploy with the first command. Cases already saved stay in the
bucket until the lifecycle rule deletes them, or delete them now with
`gcloud storage rm "gs://nyaya-pilot-cases/**"`.

- `--allow-unauthenticated` makes the page reachable; the invite codes protect everything that
  reads FIRs or calls the AI.
- `--max-instances 3`: needs `NYAYA_USAGE_BUCKET` (step 4b). Without it, deploy with
  `--max-instances 1`, because each instance would keep its own counts. Either way the
  Anthropic spend limit (step 1) is the hard cap.
- `NYAYA_DAILY_AI_LIMIT=60`: AI calls per lawyer per day. One petition takes about 3 to 5
  (analysis, draft, a few chat changes), so 60 is about 12 to 20 petitions per lawyer.
  Raise it for a lawyer who drafts more; capacity is in docs/operations.md.
- `--timeout 300`: an analysis or draft can take a minute.

For a release to lawyers already using the app, follow the release steps in
docs/operations.md instead (deploy without traffic, check, then switch).

The command prints the service URL (`https://nyaya-....a.run.app`). Re-run the same command to
deploy a new version. `backend/.gcloudignore` keeps `.venv`, `.env` and the tests out of the upload.

Cloud Run reserves paths ending in `z`, so `/healthz` answers 404 from outside; check
`/api/cases/config` instead (it needs no invite code).

## 6. Check it

1. Open the URL. You should see "Before you start" asking for an invite code.
2. Enter a code, agree, click "Try with a made-up FIR", then draft a petition.
3. Send feedback on the draft.
4. With My cases on: click *My cases*, tick the box, draft the made-up FIR again, and check that
   it is listed. Open the URL in another browser with the same code: the case should open there.
   Delete it, and check `gcloud storage ls "gs://nyaya-pilot-cases/**"` lists nothing.

## 7. Invite testers (you)

Send each advocate the link and their own code, separately. Ask them to read the privacy
notice and not to upload rape, sexual-assault or POCSO FIRs.

To add or remove a tester, add a new version of the `nyaya-invite-codes` secret and re-run the
deploy command.

## 8. Reading usage and feedback

Cloud Console → Logging → Logs Explorer, with this query:

```
resource.type="cloud_run_revision"
resource.labels.service_name="nyaya"
jsonPayload.event="feedback"
```

Other events: `ingest`, `analysis`, `draft`, `export`, `case_saved`, `case_opened`, `case_deleted`
and the `*_failed` events, with timings,
counts and the tester label only. To keep them past 30 days, add a log sink to BigQuery or a
storage bucket.

## Not in the pilot yet

- Accounts, firm-wide shared cases and an audit of who opened what (#8), and server-side erase
  rules for all data (#26). My cases (step 4) is the opt-in stopgap.
- Scanned FIRs (OCR)
- Cited judgments (knowledge base and citation checker, #9 to #11)
