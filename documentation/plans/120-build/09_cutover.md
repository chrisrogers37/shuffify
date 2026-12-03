---
title: "[plan] Cutover: wipe, merge, owner acceptance (ops)"
type: plan
status: draft
owner: chrisrogers37
created: 2026-11-10
updated: 2026-11-25
tags: [enhancement, ops]
repos: chrisrogers37/shuffify
---

## Summary

Part of [the #120 build plan](00_overview.md) (main). Size: S, but ordered and
irreversible from the database wipe (step 9).

The owner is the only user, so the cutover is one sitting. `feat/workspaces`
merges into main and production's database is wiped and rebuilt. Then the
owner signs up with Google, attaches the existing Raccoon Spotify registration
under its current name and client ID, gives fresh Spotify consent through
PKCE, and rebuilds their routines. Time the guide from opening Spotify setup to the owner's
playlists (under 15 minutes) and record any differences from the live dashboard.
Until #123, the API admits first-time users from the owner's
`GOOGLE_SIGNUP_SUBJECTS` list.

The domain moved in phase 01b, and the pre-deploy script learned to build a
new database in phase 06 (while `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` is set,
from step 3 to step 11), so neither is done on this day.

**The wipe removes every account, and nobody else is told:** the other
accounts hold stale data from the original app. That is the plan's decision.
There is no staging environment (overview, F10), so the day's steps aren't
rehearsed anywhere first (step 1 says what stands in), and there is no
rollback at any step: every failure is fixed forward (Fix forward).

## Evidence

**What the deploy runs**
- The Railway api pre-deploy runs `scripts/pre-deploy.sh`. From phase 06 it
  runs `flask create-schema` and then `flask db upgrade`, both with
  `SCHEDULER_ENABLED=false SHUFFIFY_MIGRATION_STEP=1`, while
  `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` is set on the api, and only
  `flask db upgrade` while it is unset. `create-schema` refuses unless the
  variable is the Neon endpoint id of the database it runs on, and a refusal
  stops the deploy before the upgrade. `create-schema` builds and stamps head
  only when the database has no revision and no tables, an empty version
  table aside, leaves a database that has a revision to the upgrade, and
  refuses anything else.
- `migrations/env.py:54-66` refuses to upgrade a database with no revision,
  so `create-schema` has to run first on an empty database.
- The app's startup schema check refuses a database that isn't at head unless
  `SHUFFIFY_MIGRATION_STEP` is set (`shuffify/__init__.py:214, 284`). So
  `railway run … flask create-schema` against production, from a laptop,
  fails the startup check unless that variable is set, and it builds
  whatever schema the local checkout's models describe, not the deployed
  code's.
- The new migrations are never meant to run over production's old data:
  production is built by `create-schema` from an empty database, so the wipe
  has to land before the new api's pre-deploy starts.

**How Railway deploys**
- Both services build from `main` (the branch input given when the config
  was last applied, `.railway/README.md:13`), so the merge redeploys the
  worker too, whatever was done to it beforehand.
- Railway reads `.railway/` only when the config is applied, and a variable
  edit is a staged change that has to be deployed (overview, Evidence).
- The repo trigger deploys every push to `main` without waiting for check
  suites (`checkSuites=false`, as the owner recorded; confirm in the service
  settings). The merge starts the build at once, and the api's pre-deploy runs
  after the build finishes.
- The worker has no pre-deploy step and refuses to start on a schema that
  isn't at head: `create_app()` raises `SchemaOutOfDateError`
  (`shuffify/__init__.py:223-300`, called from `shuffify/worker.py:628`;
  `documentation/guides/production.md`, Recent data changes). Its restart
  policy is `ON_FAILURE` with 10 retries (`.railway/railway.ts`). A worker that
  starts against the emptied database before the api has built it therefore
  builds the app, refuses and exits without touching any data, and uses up its
  retries, leaving the deployment FAILED. That does no harm, and step 11
  redeploys the worker by hand in every case, so nothing needs to hold the new
  worker back.

**Backups:** the 2026-10-17 cutover's backup branch is the precedent for
taking a backup branch first (step 8). Both backups are kept only for step
14's check of the rebuilt configuration, and step 14 deletes them.

**Vercel:** Vercel's Instant Rollback (`production.md:88`) turns off
auto-assignment of production domains until it is undone, so a fix-forward
deploy after one wouldn't go live.

**Hosting**
- DNS is on DigitalOcean. By this phase raccoon.fm serves the site and
  shuffify.app redirects to it (01b). Vercel serves the web app, Railway the
  API, and production uses Neon branch `production`.
- Worker coordination and locks are in PostgreSQL, not Redis. The new code
  keeps sessions in Redis under the key prefix `shuffify:login:`
  (`SESSION_KEY_PREFIX` in `config.py`) and the old code under
  `shuffify:session:`, so the new api reads no session from before the
  wipe, and none can point at a row of the rebuilt database: a cookie that
  names an old session gets a new, empty one. Nothing else the old code
  wrote to Redis names a database row, and everything it left there expires
  on its own: rate-limit counters within a minute, cached Spotify reads
  (keyed by Spotify ids or search queries) within ten minutes, and the old
  sessions an hour after their last save. Redis needs no step on the day.

## Implementation Plan

### Dependencies
01, 01b, 03 to 08, and the gate below. Phase 09 is the only phase that
depends on 01b.

### Blocks
#121, #123.

### Steps

**Gate**
1. There is no staging environment, so steps 7 to 13 run for the first time
   on the day, against real Spotify, real Google and production's database.
   What stands in, at the cutover candidate SHA (the branch as it will
   merge, after phases 07 and 08 and the last merge of main, step 5):
   - CI is fully green, the harness job included. It builds a new PostgreSQL
     database with the two commands the pre-deploy runs (`flask
     create-schema`, then `flask db upgrade`) and boots the app on it: the
     only rehearsal of step 9's build;
   - the regression tests carried over with the security fixes merged from
     main (overview, Dependencies) are listed here and pass;
   - step 6's command file is read through by a second person before the
     day.

   The first real Google sign-in is step 10's, and setup's first run against
   Spotify's live dashboard is step 12's: anything either finds is fixed
   forward.

**Before cutover day**
2. **The owner creates production's Google OAuth client and obtains their
   Google subject.** [Invitation setup](../../guides/production.md#owner-enrollment-and-waitlist-operations)
   - authorized origin `https://raccoon.fm`;
   - redirect `https://raccoon.fm/auth/google/callback`;
   - scopes `openid email profile`, which are basic scopes with no
     sensitive-scope review;
   - the owner's Google subject in production's API enrollment list;
   - keep `WAITLIST_INVITATIONS_ENABLED` disabled on the cutover API and worker;
     approve the standalone waitlist independently. Apply the
     [shared-database wipe constraint](123_pilot-and-release.md) before
     collecting waitlist entries on the database scheduled for rebuild;
   - keep the Google consent audience in **Testing** for cutover. The API's
     subject allowlist enforces enrollment for the basic scopes above.
     Google publishing is a separate, owner-approved [#123 release
     gate](123_pilot-and-release.md#public-invite-gate).
3. **Give production's services the new variables, as a superset of the old
   ones.** Do it now, not on the day.
   1. Set the shared variables `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
      `GOOGLE_REDIRECT_URI` and `GOOGLE_SIGNUP_SUBJECTS`. Deploy the staged change.
   2. Land a small PR on main that adds the `GOOGLE_*` references to
      `.railway/railway.ts` and keeps the `SPOTIFY_*` ones. A service sees a
      shared variable only through such a reference, and Railway reads the
      file only when the config is applied (Evidence), so the branch's own
      edit to that file gives production nothing. The old code ignores the
      new names.
   3. Apply that config to production (confirm the link with
      `railway status` and inspect the plan first) and deploy.
   4. Set `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` on production's api service to
      the Neon endpoint id of production's database, read from Neon's
      metadata and not from `DATABASE_URL`. Set it on the service, not as a
      shared variable, after that apply (an apply can remove a variable the
      file doesn't name), and deploy the staged change. Main's
      pre-deploy doesn't read it, so it does nothing until the merge brings
      phase 06's script, whose pre-deploy then builds the wiped database
      (step 9). It goes at step 11.

   Keep the shared `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and
   `SPOTIFY_REDIRECT_URI`, and their references, until step 11: the old code
   reads them until step 7 stops it. Step 11 applies the merged
   `.railway/railway.ts`, which has no `SPOTIFY_*`, and removes them.
4. **The owner** clears their raid inbox and writes down what the wipe
   removes and has to be rebuilt by hand: schedule settings and routines,
   archive pairs, raid links, upstream sources, settings, and track locks if
   any exist by then. Make the list from a read-only export of the owner's
   own rows in production (ids and settings only, no names or emails), with a
   count of each kind, track locks included, read when the list is made, so
   the rebuild in step 13 doesn't depend on memory. The same rows can be read
   from step 8's backup after the wipe, until step 14 checks the rebuild
   against this list.
   **The wipe removes every account, and nobody else is told:** the other
   accounts hold stale data from the original app, so the list is the
   owner's alone. That is the plan's decision.
5. **Merge main into `feat/workspaces` one last time,** confirm which of #126
   and #128 to #131 have landed and are in, each with its regression test
   carried into the branch (overview, Dependencies), run
   `python scripts/check-migration-chain.py`, and wait for CI to be fully
   green.
   - **Main is frozen from this step through step 11.** No merge lands on
     main in that time except the cutover's own (step 9), the owner's and
     Dependabot's included. Announce the freeze before this step starts.
   - **If main moves anyway before the merge,** merge it into the branch
     again, run the chain check again, and merge only once CI has passed on
     that exact result. Railway deploys without waiting for checks and
     main's ruleset doesn't require an up-to-date branch, so a migration that
     landed on main in the gap would give the merge two Alembic heads, and
     `create-schema` fails on two heads, on the wiped database.
6. **Stage the commands** in a scratch file: the Neon identity check, the
   wipe statements, the removal of the old worker's and api's deployments,
   how step 9's new keys are set and deployed with the merge, and the new
   worker's redeploy.
   Verify the Neon branch's identity from Neon's metadata
   (`.railway/README.md`), not from a remembered id, and re-check whether
   production's `DATABASE_URL` is the pooled or the direct host. Nothing in
   the file runs anywhere before the day, so a second person reads each
   command in it through first.
   - **Prepare the wipe file** for the verified direct connection, using the
     API's database role. Read the database and schema ownership and role
     privileges before the day. The executing role must be able to drop
     `public` and create a schema in the database. Table ownership alone
     does not establish that. From the intended connection, check:
     ```sql
     SELECT current_database(), current_user,
            pg_get_userbyid(nspowner) AS schema_owner,
            pg_has_role(current_user, nspowner, 'USAGE') AS has_schema_owner_role,
            has_database_privilege(current_database(), 'CREATE') AS can_create_schema
     FROM pg_namespace
     WHERE nspname = 'public';
     ```
     Resolve any missing privilege before the cutover. Inventory installed
     extensions, their tables and all tables outside `public`. Resolve any
     unexpected objects before the wipe. A surviving or recreated table
     outside the version table makes `create-schema` refuse.
     Put the reviewed statements together in `cutover-wipe.sql`:
     ```sql
     SET LOCAL lock_timeout = '5s';
     DROP SCHEMA public CASCADE;
     CREATE SCHEMA public;
     ```
     If the approved executing role differs from the API role, make the
     API role the schema owner using `CREATE SCHEMA public AUTHORIZATION`
     with the verified role name. Include reviewed extension changes in
     the same file. At step 9, run the file in a single PostgreSQL
     transaction. An error rolls back the wipe:
     ```sh
     psql -X --set=ON_ERROR_STOP=1 --single-transaction --file=cutover-wipe.sql
     ```
     Supply the verified direct connection through private libpq settings.
     Before merging, confirm through the API connection that its role
     can create in `public`:
     ```sql
     SELECT current_database(), current_user,
            has_schema_privilege(current_user, 'public', 'CREATE') AS can_create;
     ```
   - **Confirm the original Spotify registration before the wipe.** Check its
     current name and client ID, the production callback
     `https://raccoon.fm/spotify/callback`, and the owner's account access.
     Use this registration in step 12.
   - **Redis needs no command:** the new api reads no session from before
     the wipe, and everything the old code left there expires on its own
     (Evidence, Hosting), so the file needs no access to Redis.
   - **Read back the variables the new api needs before it will start,** next
     to the Neon identity check. The new api refuses to start without
     `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI`
     (phase 05 step 2), and after the wipe the database is already empty, so a
     missing or mistyped value fails the deploy at the worst moment. **Read
     what each service resolves, not the shared list:** for the api,
     `GOOGLE_CLIENT_ID` is production's Google client from step 2,
     `GOOGLE_REDIRECT_URI` is exactly
     `https://raccoon.fm/auth/google/callback`, `PUBLIC_ORIGIN` is exactly
     `https://raccoon.fm`, `GOOGLE_CLIENT_SECRET` is set (compare it with
     the secret Google issued, without printing it into a shared log),
     `GOOGLE_SIGNUP_SUBJECTS` contains the owner's exact Google subject, and
     `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` is the endpoint id Neon's metadata
     gives for production's database, not one read from `DATABASE_URL`
     (step 3): without it the new pre-deploy can't build the wiped database.

**Cutover, in one sitting.** The old site serves until step 7, and the wipe
is followed immediately by the merge, so the downtime is the snapshot, the
wipe and one build. Nothing has timed it before the day, so plan the sitting
for a few hours.
7. **Stop admission and settle outstanding operations before removing the worker.**
   Remove the old API deployment in Railway. Disable scheduled admission
   by deploying the old worker with `SCHEDULER_ENABLED=false`. Keep the
   worker running to drain accepted operations. In a private SQL session
   on the verified database, check only counts by state:
   ```sql
   SELECT state, count(*)
   FROM job_executions
   WHERE kind IS NOT NULL AND state IN ('queued', 'running', 'compensating', 'needs_attention')
   GROUP BY state;
   ```
   Require zero queued, running and compensating operations, including
   deferred work. Review attention states and record any uncertain write
   privately before the wipe. Preserve unknown outcomes and avoid replay.
   Then remove the old worker deployment and confirm both services have
   stopped. The new worker checks the schema on startup. Step 11 restores
   `SCHEDULER_ENABLED=true` and redeploys after the API builds the schema.
8. **Take the snapshot.** With the old worker and api stopped, create a Neon
   backup branch of `production` (the 2026-10-17 precedent; `npx neonctl
   branches create --name backup-before-workspaces-<date> --parent
   production --project-id <project id of shuffify-db>`, flags confirmed with
   `neonctl branches create --help` because the repo docs don't show this
   command), and note its id. It is kept only for step 14's check of the
   rebuilt configuration.
9. **Wipe and merge, back to back.**
   1. Run the reviewed wipe file against verified `production` and check
      the API role's schema privileges (step 6). Continue only after both
      checks succeed.
   2. Give production new `TOKEN_ENCRYPTION_KEY` and `SECRET_KEY` values,
      taking effect with the new code's deploy. The wipe leaves nothing
      encrypted and the new api reads no session from before the wipe, so
      nothing has to be carried across. Step 6's file settles how the change
      is staged and deployed with the merge.
   3. Merge `feat/workspaces` into main straight away (squash). The site
      serves errors until the new api is up: that is the downtime.
   4. Railway builds the api; its pre-deploy, with
      `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` set (step 3), finds an empty
      database, builds the schema from the merged models, stamps head and
      logs the revision and the Neon endpoint id; `flask db upgrade` then has
      nothing to do. If a build is dropped or fails with a builder error,
      re-trigger it for the merge commit.
10. **Check the deploy:** the api deployment is SUCCESS on the merge SHA, the
    pre-deploy log shows the stamped revision and the Neon endpoint id it ran
    on (phase 06 step 7 logs both), `https://raccoon.fm/health` returns 200,
    and a Google sign-in as the owner reaches the setup page. Then sign in
    once, in a private window, with a Google account that isn't on
    `GOOGLE_SIGNUP_SUBJECTS`: it lands on the invitation notice, and no user
    or workspace is created for it. These are the app's first sign-ins
    against real Google, so anything they find is fixed forward before step
    12.
11. **Restore `SCHEDULER_ENABLED=true` and redeploy the worker** on the merge SHA
    by hand now that the API is at head (the merge's own worker build may have run out its restart retries
    against the unbuilt database), and confirm its deployment is SUCCESS and
    its health check passes. **Then retire the old Spotify settings,** with
    the new api and worker both up: apply the merged `.railway/railway.ts`
    (it has no `SPOTIFY_*` references) to production, confirming the link
    with `railway status` and inspecting the plan first, and deploy; then
    remove the shared `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and
    `SPOTIFY_REDIRECT_URI` from Railway (the redirect URL is now
    `PUBLIC_ORIGIN` plus `/spotify/callback`, F13) and deploy any staged
    change. Nothing running reads them, and no client secret stays in Railway
    (the design's decision 2). `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` goes here
    too, now that the schema exists: the file doesn't name it, so it goes
    with the apply if the apply removes the variables the file doesn't
    declare, and otherwise delete it from the api by hand with the
    `SPOTIFY_*` removal. Confirm it is gone: from then on an empty database
    fails the deploy again, as the repo's rule says (phase 06 step 7). These
    deploys restart the api and the worker once more, here: wait until both
    are SUCCESS before step 12, so the apply redeploys nothing during steps 12
    and 13.

**Acceptance, part one: by the owner, in the same sitting**
12. **Time the existing-app path** on raccoon.fm.
    1. Sign in with Google. On **Connect your Spotify app** (`/setup/3`),
       open the original Raccoon registration in the Spotify Developer
       Dashboard and confirm its name, client ID, redirect
       `https://raccoon.fm/spotify/callback`, and the owner's account access.
    2. Paste that registration's Spotify Developer Dashboard app page URL
       into **Dashboard app URL** and choose **Continue to Spotify**.
       Complete fresh consent through PKCE. The workspace obtains
       its own grant after the wipe. Keep the original registration, name,
       and client ID throughout cutover and the recovery drill.
    3. Record the time from opening the setup form to the owner's playlists. **The
       threshold is 15 minutes.** If it is longer, the copy follow-up PR also
       fixes the slowest step. Write down every place the copy or screenshots
       differ from Spotify's live dashboard, and fix them in that PR.

**Acceptance, part two: at the next schedule slots.** A slot can be a day
away, so this part isn't one sitting.
13. Rebuild through the product, in this order: archive pairs, raid links,
    upstream sources and settings (and any track locks) from step 4's list
    first, then schedules and routines. Turn a routine on only once what it
    works with is back: a routine that runs before its pairs, sources or
    locks are rebuilt changes real playlists on Spotify, which the wipe
    itself never touched. Watch the first scheduled run of each routine;
    snapshots (restore points) start fresh. If any track lock was rebuilt,
    confirm that a `super`-locked track keeps its position through the first
    scheduled shuffle.
    **Restore from one:** once the first scheduled run has produced a snapshot,
    open that run in the activity view, restore the playlist from its snapshot
    through the workspace's app, and confirm the playlist is back as it was
    before the run. Then break the app on purpose (remove Raccoon's access in
    the Spotify account's apps page), confirm the "uh oh" page appears (the
    access-removed case) and schedules pause, connect again, and confirm they
    resume at their next slot.

**Clean-up, after step 13**
14. In this order:
    1. Check the owner's hand-rebuilt configuration against step 4's list,
       then delete step 8's backup branch and the 2026-10-17 backup. They
       have no other end date.
    2. Update `documentation/guides/production.md`, the README and
       `.railway/README.md` with the new variables and this runbook's outcome
       (phase 06 step 7 already documented the pre-deploy variable). Correct
       their database host lines too: `production.md:16` and
       `.railway/README.md:5` say the api, the pre-deploy and the worker use
       the direct endpoint, and production uses the pooled host (as
       re-checked at step 6).
       **Update the README's sign-in wording** too: the "Spotify sign-in"
       feature bullet (README.md:34) and Getting Started step 1
       (README.md:38) still describe signing in with Spotify. They become:
       sign in with Google, choose or create a Spotify app you own, and
       connect it. The API's `GOOGLE_SIGNUP_SUBJECTS` controls enrollment
       until #123.

**Fix forward**

Fix failures forward from the database wipe. Keep the Spotify registration
available for fresh consent and reconnection. The backups stay only for
step 14's check of the rebuilt configuration.

## Test Plan

Steps 10, 12 and 13 provide cutover acceptance. The [#123 offline, pilot and
public-invite gates](123_pilot-and-release.md) follow cutover. Before the
merge, CI on `feat/workspaces` must be fully green at the candidate SHA,
including the harness job (step 1).

## Verification Checklist
- [ ] CI was fully green at the candidate SHA, the harness's build of a new
      database included, and a second person read step 6's command file
      through before the day (step 1).
- [ ] The `GOOGLE_*` references were applied to production, and what the api
      resolves for `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
      `GOOGLE_REDIRECT_URI`, `GOOGLE_SIGNUP_SUBJECTS`, `PUBLIC_ORIGIN` and
      `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` was read back before the wipe
      (steps 3 and 6).
- [ ] Main took no merge from step 5 through step 11 except the cutover's
      own, and the freeze was announced before step 5.
- [ ] Production's API has the owner's subject before the post-wipe sign-in.
      The owner's Google account enrolled, and an uninvited account got the
      invitation notice without a user or workspace being created (step 10).
- [ ] The regression tests carried over with the security fixes pass at the
      merge SHA.
- [ ] `curl -s https://raccoon.fm/health` returns 200.
- [ ] Railway api and worker deployments are SUCCESS on the merge SHA.
- [ ] The api's pre-deploy log shows the revision it stamped and the Neon
      endpoint id it ran on, and no startup schema error was logged.
- [ ] Google was in Testing for cutover. The owner kept the original Spotify
      registration, name and client ID, gave fresh Spotify consent, and saw
      their playlists from the guide alone in under 15 minutes. The owner
      rebuilt their routines and recorded any copy mismatches.
- [ ] Pairs, raid links, sources and settings were rebuilt from step 4's
      list before any routine was turned on.
- [ ] A playlist was restored from the first scheduled run's snapshot through
      the workspace's app and matched its state before the run.
- [ ] The broken-app drill paused and then resumed schedules.
- [ ] The merged `.railway/railway.ts` was applied to production once the
      new api and worker were up, and `SPOTIFY_CLIENT_ID`,
      `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI` and
      `SHUFFIFY_PREDEPLOY_CREATE_SCHEMA` are gone from Railway (step 11).
- [ ] The rebuilt configuration matched step 4's list before both backups
      were deleted (step 14).
- [ ] The README describes Google sign-in and connecting a Spotify app you own.

## What NOT To Do
- Don't run `create-schema` through `railway run` from a laptop against
  production; the pre-deploy script runs it from the deployed code.
- Don't run `flask db upgrade` on the emptied database before `create-schema`.
- Don't merge before the wipe: the pre-deploy would upgrade the old database
  through the new migrations. (Phase 04's migration refuses a database that
  has rows, which would fail that deploy and leave the data alone, but don't
  lean on it.)
- Don't skip step 11: the merge's own worker build may have refused and run
  out its retries, so redeploy it by hand once the api is at head.
- Don't leave the old worker or the old api running through the wipe (step
  7).
- Don't switch domain variables on this day; they moved in 01b.
- Don't remove the old Spotify variables (`SPOTIFY_CLIENT_ID`,
  `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`), or apply the merged
  `.railway/railway.ts` to production, before step 11: the old code reads
  them until step 7, and the apply redeploys the services, so it waits until
  the merge's api and worker are up.
- Don't merge anything else to main from step 5 through step 11.
- Don't start step 14 before step 13 is done.
- Don't use Vercel's Instant Rollback for the frontend (Evidence).

## Context
- Source skill: forge · Area: ops, hosting, docs · Effort: S · Risk: High · Priority: High
