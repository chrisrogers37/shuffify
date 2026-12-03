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

- [ ] Use two consenting owners on the invite-only production path, with
  separate Google identities and two independently owned Spotify apps with
  distinct client IDs. The original owner keeps the original Raccoon
  registration, name and client ID. The second owner supplies their own app.
  Have both owners give fresh Spotify consent when first connecting.
- [ ] Explain Google sign-in, Spotify playlist access and writes, and
  closure before taking consent. Check that each owner sees only their own
  playlists and workspace, and that an uninvited Google sign-in creates
  no account. On agreed test playlists, verify scheduled writes, restore,
  and refresh after access-token expiry. Confirm revocation pauses the
  affected workspace and fresh consent restores it.
- [ ] With explicit pilot-owner consent, exercise account closure on the
  designated pilot account. Record the request date and completion evidence
  for Spotify data within **5 days** and Google user data within **14 days**
  of the request. Confirm scheduled work stops, the affected owner's access
  ends, and the other owner's workspace continues working. Account closure
  has no global disaster-recovery step. Keep the original Spotify
  registration available and check that the closure applies to the account
  and its grant and data.
- [ ] Record the two owners' outcomes, unresolved defects and closure
  evidence. Keep invitations private while pilot acceptance is pending.

## Public-invite gate

- [ ] The documentation, offline and real pilot gates pass. The owner reviews the public
  privacy and consent copy and explicitly approves publishing the Google
  OAuth app. Confirm Google is published before sending public invitations.
  Google stayed in Testing at #120 cutover. The API enrollment gate remains
  the admission control until the owner approves opening invitations.
- [ ] Record the owner's decision on proceeding while Spotify BYO policy
  applicability is unresolved. A working pilot establishes technical
  behavior. The applicability question remains open.
- [ ] While the gates are pending, route prospective users to the waitlist.
  Keep the waitlist open only when requests can be captured and reviewed
  reliably and the page clearly describes invitation status. After the
  owner approves opening invitations, invite eligible waitlisted owners
  who can supply independently owned apps, within the pilot-proven support
  capacity. Keep other entries on the waitlist.
