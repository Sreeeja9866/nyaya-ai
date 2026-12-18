# ADR 0008: My cases, saved in the cloud with the lawyer's consent

Status: accepted for the pilot (December 2026). Needs the advocate's agreement before testers use it,
because it changes the condition in ADR 0004.

## Context
ADR 0004 erases case data once the draft is downloaded, and the pilot kept drafts only in the
lawyer's browser. Lawyers asked to reopen earlier drafts: to continue on another device, to
file the same case in the High Court after a Sessions Court rejection, or to add papers later.
The browser copy cannot do this: it is lost on download, on another device, or when the
browser is cleared.

## Decision
- **Opt-in for each lawyer.** "My cases" is off until the lawyer ticks "Keep my cases in
  Nyaya's cloud storage". The box says what is kept, where, for how long and who can see it.
  With it off, nothing changes: ADR 0004 applies as before. Opening a saved case on another
  device turns it on for that device, so later edits are saved to the same case.
- **What is kept.** The whole case as the page holds it: the FIR text and analysis, confirmed
  facts, the lawyer's own draft, papers and orders added, and every version. The list of
  cases shows only a title (FIR number and police station), petition type, court, number of
  versions and dates, and that is encrypted too.
- **Where.** One Google Cloud Storage bucket in `asia-south1` (Mumbai), with uniform access and
  public access prevention, and soft delete turned off so a deleted case is not kept. Only the
  app's service account can read it.
- **Encryption.** The app encrypts each case with AES-256-GCM before it leaves the process.
  The owner and case id are bound in as associated data, so a file moved to another owner
  will not open. Object names use a keyed hash of the owner, never the label or case content.
  The key (`NYAYA_CASES_KEY`) is kept in Secret Manager; the bucket alone is not enough to read
  a case.
- **Who can see a case.** Only requests made with the same invite code (the owner is the
  invite label). There are no shared or firm-wide cases yet.
- **How long.** 30 days after the case was last saved (`NYAYA_CASES_DAYS`). Expired cases are
  not returned and are deleted when next seen; a bucket lifecycle rule deletes objects 31 days
  after they were last written, whatever the app does.
- **Deleting.** The lawyer can delete any case from My cases at any time; it is removed from
  the bucket at once. Downloading no longer erases a case that is in My cases; the message
  after download says so and gives the date it will be deleted.
- **Limits.** 60 cases per lawyer and 8 MB per case.
- **Records.** Usage records gain `case_saved`, `case_opened` and `case_deleted`, with counts
  and the tester label only, never content.
- **Off by default for the service.** Without `NYAYA_CASES_KEY` and a bucket, the routes answer
  "My cases is not turned on" and the page hides the button.

## Consequences
- Case content is now kept on the server for up to 30 days for lawyers who opt in. The privacy
  page says so, and the advocate must agree before the pilot enables it for testers.
- Anyone who has a lawyer's invite code can see that lawyer's cases. Invite codes must be sent
  privately and replaced if shared; changing the code but keeping the label keeps the cases.
- Losing `NYAYA_CASES_KEY` makes every saved case unreadable; rotating it needs a re-encryption
  step that does not exist yet. Changing it is the quickest way to make all cases unreadable.
- Proper accounts, firm-wide sharing, audit of who opened what, and server-side erase rules
  for all data stay with #8 and #26.
