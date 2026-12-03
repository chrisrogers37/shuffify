# #123 pilot and public invitations

Use this runbook after [the #120 cutover](09_cutover.md). Record evidence
against the release candidate SHA. Keep test records free of secrets, tokens
and participant identifiers.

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

## Real pilot gate

- [ ] Accept the owner cutover separately with Google in Testing. Before
  starting the connected pilot, record the basis for applying Spotify's
  terms to this hosted BYO arrangement. The published language leaves
  applicability open. Keep connected invitations closed while this gate
  is unmet.

- [ ] Use two consenting owners on the invite-only production path, with
  separate Google identities and two independently owned Spotify apps with
  distinct client IDs. The original owner keeps the original Raccoon
  registration, name and client ID. The second owner supplies their own app.
  Have both owners give fresh Spotify consent when first connecting.
- [ ] Explain Google sign-in, Spotify playlist access and writes, and
  closure before taking consent. Have a first-time owner use the public
  guide to finish setup uncoached. Check workspace and playlist isolation
  and denial of an uninvited Google sign-in. Run a routine in each
  workspace. Disconnect one and verify the other still runs.
- [ ] With explicit consent, have the newcomer close their account using
  a disposable playlist, find the exact restore deadline, and explicitly
  restore the account within the grace period. Verify the playlist
  survives, fresh Spotify consent reads its current order, and routines
  remain paused until individually resumed.
- [ ] Exercise withdrawal and erasure for a signed-out, idle workspace
  with all routines paused. Record the earliest Spotify withdrawal and
  verify covered Spotify data is erased promptly and within **5 days** of
  that event. Record local settlement separately. The **14-day** restore
  period starts at local settlement. At expiry verify purge of the
  remaining live identity and related records. Account closure has no
  global disaster-recovery step.
- [ ] Record the two owners' outcomes, unresolved defects and closure
  evidence. Keep invitations private while pilot acceptance is pending.

## Public-invite gate

- [ ] The documentation, offline and connected pilot gates pass. The owner
  reviews the public privacy and consent copy and explicitly approves
  publishing the Google OAuth app. Confirm Google is published before
  sending public invitations. The owner approves each invitation batch.
- [ ] The standalone waitlist can open after its privacy, abuse, delivery
  and alert checks pass. Make clear that joining does not grant access.
  Once the connected gates pass, invite eligible waitlisted owners who can
  supply independently owned apps, within the pilot-proven support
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
| Failures | Any unexpected terminal failure or unconfirmed write occurs |
| Cost | Incremental hosting and email cost exceeds US $5 in a day |

Run the local rehearsal with
`MEASURE_PILOT_QUEUE=1 python -m pytest -s tests/routes/test_worker_claim_fairness.py`.
It uses local fakes and has a zero external-spend budget. For the connected
pilot, measure actual usage against the hosting and mail provider records over
the same window. Record the first operator alert receipt and review pending or
uncertain email deliveries before approving the next batch.
