# #123 pilot and public invitations

Use the standalone waitlist gate independently of [the #120 cutover](09_cutover.md).
The connected pilot requires accepted owner cutover. If standalone intake
uses the database scheduled for the #120 wipe, open it after schema rebuild
or first approve and rehearse a way to preserve those entries. The waitlist
can open while owner acceptance is pending. Record each gate's status,
evidence, UTC time and approver against the release candidate SHA.
Keep evidence free of secrets, tokens and participant identifiers.

## Documentation gate

- [ ] Walk the cutover, setup and recovery instructions against the
  candidate. Confirm they preserve the original Spotify registration and
  require fresh consent, and that new owners bring independently owned apps.
- [ ] Review the privacy, consent, closure and waitlist copy against the
  candidate's behavior. Confirm it describes the data handled, what closure
  does, and how invitations work. Check the links between this runbook, the
  cutover and the production guide.

## Offline gate

- [ ] With synthetic Google and Spotify, enroll two owners with distinct
  subjects and app client IDs. Exercise the existing-app and new-app setup
  paths, fresh PKCE consent, denial and retry, repeat Google sign-in,
  and rejection of an app ID already attached to another workspace.
- [ ] Verify cross-workspace access is refused. Exercise token refresh, a
  scheduled run, broken-app pause and reconnect, and a snapshot restore
  using each workspace's own credentials and fixtures.
- [ ] Exercise consent and closure, including cancel, confirmation, and
  retry after partial failure. Verify work stops for the closed account,
  Google sign-in gives the expected closed-account outcome, and the other
  owner can still sign in, connect, and run their routines.
- [ ] Verify closed enrollment and the waitlist end to end. Check successful
  signup, duplicate submission, invalid input and rate-limit handling.
  Confirm a waitlist entry creates no account or workspace and confers
  no invitation. Exercise the transition from a closed invitation gate
  to an approved invitation using synthetic identities.

Run the named local suites with the project interpreter and PostgreSQL
binaries on PATH. Use the test-owned local PostgreSQL fixture and the suite's
fakes.

```sh
python -m pytest -q -rs --fail-on-skip tests/routes/test_invited_byo_acceptance.py \
  tests/routes/test_waitlist.py tests/routes/test_waitlist_invitations.py \
  tests/services/test_workspace_control.py tests/services/test_account_closure.py \
  tests/services/test_idle_grant_probe.py
```

## Standalone waitlist gate

- [ ] Review the public guide, waitlist notice and privacy copy before
  collecting email. Record the retention and deletion process for waitlist
  entries, notice outboxes and provider copies, including entries that never
  become accounts. Make clear that joining only requests an invitation.
- [ ] Verify valid and duplicate submissions return the same acknowledgement,
  invalid input is refused, and each anonymous limit accepts its boundary
  and refuses one more. Verify a failed notification leaves the entry
  reviewable and the submitter creates no account or workspace.
- [ ] Demonstrate invitation delivery and redemption with the fake mail and
  identity fixtures. Verify actual receipt of a controlled waitlist notice
  and a blocking-incident alert through the configured mail path. Follow
  [the operator delivery gate](#operator-delivery-gate) for mailbox
  evidence. Keep connected invitations disabled for this gate.
- [ ] After sign-off, set `WAITLIST_ENABLED=true` on the candidate API and
  verify the public waitlist is open. Owner cutover, Spotify BYO policy
  review and Google consent publication are separate connected-release gates.

## Real pilot gate

- [ ] Accept the owner cutover separately with Google in Testing. Before
  starting the connected pilot, record the basis for applying Spotify's
  terms to this hosted BYO arrangement. The published language leaves
  applicability open. Keep connected invitations closed until this
  decision, the offline checks, the [operator delivery gate](#operator-delivery-gate)
  and the owner's approval of a private pilot batch are recorded. Keep Google in Testing for the private pilot.
  Send the newcomer a private invitation through the normal waitlist
  operator commands. A production intake flag is independent of pilot
  authorization. Arrange the approved pilot entry through controlled
  intake if the public waitlist is still closed.
  [Spotify Developer Terms](https://developer.spotify.com/terms)

- [ ] Use two consenting owners on the invite-only production path, with
  separate Google identities and two independently owned Spotify apps with
  distinct client IDs. The original owner keeps the original Raccoon
  registration, name and client ID. The second owner supplies their own app.
  Have both owners give fresh Spotify consent when first connecting.
- [ ] Explain Google sign-in, Spotify playlist access and writes, and
  closure before taking consent. Have a first-time owner start from
  the public guide at `/guide` and an invitation email and finish uncoached.
  The setup form accepts the Spotify Developer Dashboard app page URL
  and displays the callback URI. Verify app ownership and account access
  in Spotify with each participant's consent. Check workspace and
  playlist isolation and denial of an uninvited Google sign-in.
  Run a routine in each workspace. Disconnect one and verify the other still runs.
- [ ] With explicit consent, have the newcomer close their account using
  a disposable playlist, find the exact restore deadline, and explicitly
  restore the account within the grace period. Verify the playlist
  survives, fresh Spotify consent reads its current order, and routines
  remain paused until individually resumed.
- [ ] Exercise withdrawal and erasure for a signed-out, idle workspace
  with all routines paused. Revoke access from Spotify while signed out.
  Record the UTC revocation time from the drill, when Raccoon detects it,
  and when erasure completes. Measure the **5 days** from the earliest
  withdrawal. In a separate closure run that stays closed, record local
  settlement and verify the displayed deadline is **14 days** from
  settlement. After expiry verify that maintenance purges the remaining
  live identity and related records. Use disposable data for both runs.
- [ ] Record the two owners' outcomes, unresolved defects and closure
  evidence. Keep invitations private while pilot acceptance is pending.

## Public-invite gate

- [ ] The documentation, standalone waitlist, offline and connected
  pilot gates pass. The owner signs off on capacity, retention and
  actual alert receipt. The owner reviews the public privacy and consent
  copy and explicitly approves publishing the Google OAuth app. Confirm Google is published before
  sending public invitations. The owner approves each invitation batch.
- [ ] Once the connected gates pass, invite eligible waitlisted owners who
  can supply independently owned apps, within the pilot-proven support
  capacity. Keep other entries on the waitlist.

## Two-workspace capacity rehearsal

Start with two workspaces. Submit five independent operations from one and one
from the other. Repeat with a scheduled fire for the second workspace. Record
the maximum admission-to-claim delay for **each** workspace, scheduled lateness,
and terminal failures. Use the following initial limits before adding invitees.

| Measure | Hold the next invitation batch when |
| --- | --- |
| Individual queue delay | Any operation waits more than 30 seconds for a claim |
| Scheduled lateness | A due routine starts more than 60 seconds late |
| Error rate and uncertain writes | Any unexpected terminal error or unconfirmed write occurs (target 0%) |
| Cost | Incremental hosting and email cost exceeds US $5 in a day |

Run the local rehearsal with
`MEASURE_PILOT_QUEUE=1 python -m pytest -s tests/routes/test_worker_claim_fairness.py`.
It uses local fakes and has a zero external-spend budget. In the connected
pilot, keep the operation receipt IDs in a private session. In read-only
SQL, capture `started_at` while each row is `queued` and on its first
claim. The worker overwrites that field on claim, so calculate delays
from the two observations. For a scheduled operation compare the first
claim with `scheduled_for`.

```sql
SELECT id, state, started_at, scheduled_for
FROM job_executions
WHERE id IN (42, 43);
```

Replace the example IDs with the drill's receipt IDs. If the row was
claimed before its queued timestamp was captured, record the exact delay
as unknown. You can use the UTC time immediately before submission (or
the scheduled due time) to bound the delay from above when clocks agree.
Hold the next batch if the evidence cannot establish the thresholds.
Measure actual usage against the hosting and mail provider records over
the same window. Record the UTC window, both workspaces' maxima, error
counts, costs, any held batch and the owner's approval. An observed
`sent` delivery state establishes adapter acceptance. Record the first
operator mailbox receipt separately and reconcile pending or uncertain
deliveries before approving the next batch.

## Operator controls and retention evidence

Apply the candidate's Alembic migrations using the API's
`scripts/pre-deploy.sh` before starting the upgraded API and worker.
Verify both services are on the approved revision and use the same database
and `SECRET_KEY`. Upgrade both services together so they write Spotify
responses under the same grant cache rules. The grant-cache migration is
forward-only because an older schema cannot preserve multiple pending erasures.
Both services reference the same public HTTPS
`PUBLIC_ORIGIN` (`https://raccoon.fm` at cutover). Keep the API's
`GOOGLE_SIGNUP_SUBJECTS` limited to the cutover owner.

Give the API and worker `WAITLIST_INVITATIONS_ENABLED=true` only while
approved invitations may be issued, delivered and redeemed. Keep the flag
on through redemption of the approved batch. Turning it off also blocks
existing unredeemed links and pending invitation sends. Keep intake on or
off independently via the API's `WAITLIST_ENABLED` setting. Check intake
with `curl -fsS https://raccoon.fm/api/waitlist` and verify the expected
`open` value.

Follow the [Railway configuration guide](../../../.railway/README.md#optional-waitlist-and-incident-email)
to select the SMTP mode and set the shared sender, relay and separate operator
recipients. The application reads SMTP and incident recipient settings on
the worker. The API records the waitlist operator recipient at intake.
Both services reference the shared invitation and incident flags.
Check that both deployments resolve the intended configuration before
using the operator commands.

Use the private shell of the deployed **worker** container on the approved
revision. It has the internal Redis network, database and mail configuration.
From `/app`, use the following commands. Replace the sample entry IDs with
the IDs approved by the owner. The review command prints email addresses.
Keep its output in the operator's private session.

```sh
cd /app
flask --app run.py waitlist review --limit 50
flask --app run.py waitlist review --entry 42
flask --app run.py waitlist admit 42 43
flask --app run.py waitlist dispatch --limit 10
flask --app run.py drain-incident-alerts --limit 25
```

Admit up to ten explicit IDs in one batch. Repeating `admit` for an entry
with a current invitation is refused. The running worker can dispatch
pending rows on its own, and the manual drain claims only pending rows.
An invitation expires after seven days. Use
`flask --app run.py waitlist review --entry 42 --delivery uncertain` and
the same command with `--delivery sending` to review claims. Reconcile
against provider or recipient evidence before taking any action. To replace
a link deliberately, run `flask --app run.py waitlist resend 42`. This
revokes the prior link and queues a new one, with a one-hour cooldown
and at most three replacements in 24 hours. Keep links in the invitee's
mailbox and out of support logs.

## Operator delivery gate

Before opening standalone intake or approving a private invitation batch,
record the owner's selected mail provider, authorized sender, and the
operators responsible for the waitlist and incident mailboxes. Verify SMTP
delivery from the intended worker environment. Keep `WAITLIST_ENABLED`
and `WAITLIST_INVITATIONS_ENABLED` false for the operator checks. Enable
`BLOCKING_INCIDENT_ALERTS_ENABLED` on both services to exercise the
incident path.

- [ ] From the deployed API shell, create a controlled entry as described
  below. Let the normal worker send the waitlist notice. Confirm the
  operator received it in the approved mailbox.
- [ ] In an approved isolated rehearsal, use the example hook in
  [the incident guide](../../guides/blocking-incidents.md) from
  `flask --app run.py shell`. Observe the worker drain and confirm actual
  receipt in the incident mailbox. An actual operator receipt from a genuine
  incident in the intended environment can also satisfy this check. Record
  the UTC time, fixed incident code, receipt outcome and approved revision.
- [ ] Reconcile any pending or uncertain attempts. Adapter acceptance and
  local fake sends are separate evidence. Keep credentials, invitation
  links and participant identifiers out of the record. Get the owner's
  sign-off on the receipt evidence before advancing either release gate.

Inspect incident claims in a private read-only SQL session on the verified
database:

```sql
SELECT id, incident_code, created_at, state
FROM blocking_incident_alerts
WHERE state IN ('pending', 'unknown')
ORDER BY id DESC
LIMIT 25;
```

An incident groups by fixed code for 15 minutes, and an unsent pending row
continues to group retries until it is claimed or expires. Reconcile an
`unknown` claim against provider records and the mailbox using its message
ID (`blocking-incident-<id>@<sender-domain>`). The drain attempts only
eligible pending rows.

With the signals retention change, anonymized alert rows expire after
30 days. Each row contains a fixed code, creation time, row ID and delivery
state. A new enqueue or an enabled drain
prunes expired rows in batches of up to 100. Expired rows are ineligible
for delivery even if a batch has yet to remove them. Review outstanding
claims before expiry. This window covers the application queue. Record mail
provider, mailbox, backup and log retention separately.

### Controlled waitlist notice

For controlled intake while the public switch is off, prefer an existing
approved entry. If needed, use the deployed **API** shell in `/app` and
create one operator-approved entry through the same storage and
notification path:

```sh
flask --app run.py shell
```

```python
from getpass import getpass
from shuffify.services.waitlist import join, normalize_email

address = normalize_email(getpass("Approved test or pilot email: "))
if address is None:
    raise ValueError("Provide a valid approved address.")

join(address)
```

Use a fresh address controlled by the operator for a waitlist notice
smoke test. Verify `operator/sent` with `waitlist review` and receipt
in the operator mailbox. Handle the test entry under the approved
waitlist retention process. For a pilot participant, use their approved
Google email and admit their entry only after the private pilot gate
permits it.

## Account retention checks

The continuously running worker advances account maintenance while every
routine is paused. It claims one due grant per maintenance tick. Successful
checks are scheduled again after 12 hours, and transient failures retry
after 15 minutes plus any worker backlog. The app records when it observes
external revocation. Use the actual Spotify revocation time from the drill
to assess the five-day deadline. Confirm the owner can sign in with Google
during erasure. Reconnect becomes available after outstanding writes settle
and old Spotify history and targets are removed from the live database.
Grant-specific cache cleanup can continue after reconnect. Complete fresh
consent before an old cache retry, check the current Spotify playlist order,
and verify that the retry preserves the new grant's cache and neighboring
workspace. Reselect targets as needed and re-enable routines individually.
Missed runs are skipped.

For a maintenance catch-up, use the deployed worker shell and run
`flask --app run.py maintain-accounts --limit 25`. Follow any non-null
`next_after_id` and `next_grant_after_id` with `--after-id` and
`--grant-after-id`, respectively. The command advances live settlement
and erasure. Its output can include workspace IDs. Record only the
sanitized counts and drill times. A zero backlog alone cannot establish
that a specific grant was erased. Verify the drill's record and each
affected store before signing off.

For the timed erasure drill, substitute the private test workspace and
account IDs in a read-only session. Match the rows to the withdrawal
generations exercised by the drill and record only their times.

```sql
SELECT generation, observed_at, local_erased_at, erased_at
FROM spotify_grant_erasures
WHERE workspace_id = 42
ORDER BY generation;

SELECT requested_at, settled_at, purge_at
FROM account_closures
WHERE user_id = 43;

SELECT EXISTS (SELECT 1 FROM users WHERE id = 43) AS account_still_present;
```

Read the lifecycle dates before final purge, then confirm the account and
its related live records are gone after maintenance runs. Check that the
other workspace remains intact. The five-day grant deadline starts at
withdrawal. The separate fourteen-day restore window starts at local
closure settlement.

Before public signup, inventory the live database and backups, Redis
persistence and sessions, hosting and edge logs, error reporting, and
email-provider records. For each copy, record the data covered, actual
retention, deletion controls and evidence of expiry or a documented
limitation. Confirm request-log redaction at the edge and app. Have the
owner sign off on the evidence and align the published privacy copy
with the verified deadlines before accepting a public batch.
The pilot provides no historical-order download or global disaster recovery.
