# Owner Activity and optional email

Activity belongs to the signed-in workspace. Its stable links open through sign-in and recheck the current owner and Spotify access. An incident's opening, review, correction and recovery share a timeline. Marking a partial reviewed records the owner's decision. A playlist hold has its own guarded review in the workshop. Once a held slot records its skip, releasing the hold leaves that slot final and restores eligibility for the next scheduled run.

## Release Activity first

1. Apply the database migrations before running the new web/API and worker versions. Keep `ACTIVITY_FEED_ENABLED=false` and `ACTIVITY_EMAIL_ENABLED=false` during the upgrade.
2. For each workspace run `flask audit-activity --workspace ID`. The read-only JSON report compares retained activity logs, execution history and withdrawal receipts to owner feed references. Its scheduled section reclassifies recorded commands and final skips, checks their slot facts, and looks for the opening, repeat or supporting evidence required by each qualifying outcome. It reports fixed upper source IDs and up to ten missing or mismatched execution IDs for each check. Private commands outside the Activity catalog are excluded. When the schedule has changed and its recorded interval is also missing, `cadence_unavailable` identifies slots whose adjacency can no longer be established. A deleted source has no remaining evidence to reconcile.
3. Run `flask backfill-activity --workspace ID --page-size 100` and repeat the audit. Source high-water marks bound each pass. Concurrent current sources publish their own feed references. Historical imports carry a feed-only marker. Let the worker drain pending slot projections, then sample the reported source IDs and corresponding owner-visible entries.
4. Enable `ACTIVITY_FEED_ENABLED=true` for the API and worker. Keep owner email off while checking an older link through sign-in, a second workspace, routine filters, withheld Spotify data, independent playlist writes, and a real worker restart in the held-slot case.

## Qualify email separately

The ordinary harness uses fake Google, fake Spotify and disabled mail. Run the held and unheld journeys with `scripts/harness.sh e2e -k 'verified_partial_hold or verified_partial_without_hold'`. Shut down that harness before the email run. Use a fresh harness database for each release gate.

Set `HARNESS_ACTIVITY_MAIL_PORT` to an unused local TCP port for the second setup and for its test command. Run `scripts/harness.sh setup --quick` and `scripts/harness.sh e2e tests/e2e/activity_mail_gate.py -k test_activity_opt_in_mail_gate`. The test hosts the TLS mail receiver on 127.0.0.1. The harness pins its generated certificate and allows only local service ports. Use `scripts/harness.sh down` afterward.

Enable production owner mail only after the separate release authorization. A workspace owner selects each activity type in Settings. A new verified alternative pauses delivery until confirmed or canceled. Existing accounts obtain a current default recipient through a verified Google sign-in. Re-enrollment and address changes apply prospectively.

## Investigate delivery

`flask audit-activity --workspace ID` reports pending projections, roots with multiple persisted openings, outstanding queue age, counts by activity type and delivery state, and up to ten unknown delivery IDs for inspection. Count worker or API log events named `activity_duplicate_opening_attempt` by activity type to see duplicate attempts rejected by the source identity constraint. The partial opening and the email intent have separate source keys. Check the original scheduled command or connection cause against the opening before inspecting the intent. The accepted count records provider submissions. Confirm arrival separately in the controlled mailbox during an authorized provider rollout.

Use `flask inspect-activity-delivery --workspace ID --delivery ID` to obtain the stored submission key, last attempt and any acceptance receipt. An unknown submission may already have been accepted. Compare it with the provider's submission records or the SMTP relay logs. When provider records confirm an outcome for that exact key and recipient, record it with `flask reconcile-activity-delivery --workspace ID --delivery ID --submission-key KEY --provider smtp --outcome accepted --receipt RECEIPT`. Use `resend` for an HTTP submission and `refused` for documented non-acceptance. This records the time of confirmation and performs zero sends. Keep it unknown when the provider cannot establish an outcome. The worker does not replay an unknown request. A definitive temporary refusal can retry up to three total attempts with unchanged recipient, sender, content and consent. SMTP Message-ID identifies the request and supplies no duplicate-prevention guarantee. Provider references for this boundary are [SMTP reply semantics](https://datatracker.ietf.org/doc/html/rfc5321#section-4.2.5) and [Resend's error catalog](https://resend.com/docs/api-reference/errors).

The submission boundary begins when the worker contacts the provider. A later opt-out or closure can cancel pending work. A provider may still deliver mail it already accepted. Notification retries and owner review perform no Spotify operations.

## Rollback and data requests

Disable `ACTIVITY_EMAIL_ENABLED` on the API and every worker. The feed can continue independently. Preview the queue with `flask pause-activity-email --workspace ID`. Run the same command with `--cancel-backlog` to cancel pending and retryable intents and clear pre-pause feed and slot markers. Repeat the audit before reactivation. Unknown and accepted records retain their reconciliation history. To roll back the feed interface, disable `ACTIVITY_FEED_ENABLED` and keep the additive schema while compatible code runs.

For a verified owner data request, use `flask export-activity --workspace ID` to stream the owner-visible Activity, incident transitions, current enrollment and delivery outcomes as JSON Lines. Treat this output as personal data. Workspace access and grant erasure govern what can be exported. Account erasure removes the workspace's feed, alternate recipient, pending verification and delivery rows. Waitlist invitations and operator alerts retain their separate recipients, commands and queues.
