import { test } from "node:test";
import assert from "node:assert/strict";
import { createApiClient } from "../src/api/client.ts";
import { createSessionStore } from "../src/auth/session-store.ts";
import { createWorkshopController } from "../src/pages/workshop/core/controller.ts";
import { createToolsController } from "../src/pages/workshop/tools/controller.ts";
import { context, signed, json, uri } from "./workshop-data.mjs";
test("independent bootstrap holds defer lock installation without fabricating a user refusal notice", async () => {
  const api = createApiClient({
      transport: async (path) =>
        json(
          path.endsWith("/locks") ? { success: true, locks: [] } : context(),
        ),
    }),
    session = createSessionStore(async () => signed("alice"));
  await session.load();
  const c = createWorkshopController(api, session, "alice", "target");
  const release = c.claim({
    owner: "pair-bootstrap",
    resource: "tracks:target",
    access: "write",
    reason: "Confirm archive settings first.",
  });
  const t = createToolsController(c);
  await t.initialize();
  assert.equal(t.getSnapshot().locks.phase, "installing");
  assert.equal(c.permission("draft").allowed, false);
  assert.equal(c.getSnapshot().notice, "");
  release();
  assert.equal(t.getSnapshot().locks.phase, "ready");
  assert.equal(c.permission("draft").allowed, true);
  assert.equal(c.getSnapshot().notice, "");
  await t.initialize();
  assert.equal(c.permission("draft").allowed, true);
  const releaseUser = c.claim({
    owner: "other-user-action",
    resource: "tracks:target",
    access: "write",
    reason: "An actual target action remains.",
  });
  assert.equal(c.setLocks({}), false);
  assert.equal(c.getSnapshot().notice, "An actual target action remains.");
  releaseUser();
});

test("lock bootstrap recovers when its reply arrives during an access recheck", async () => {
  const access = Promise.withResolvers();
  const lockRequested = Promise.withResolvers();
  const locks = Promise.withResolvers();
  const lock = {
    id: 1,
    spotify_playlist_id: "target",
    track_uri: uri(1),
    position: 0,
    lock_tier: "super",
    created_at: null,
    expires_at: null,
  };
  let rechecking = false;
  const api = createApiClient({
    transport: async (path) => {
      if (path.endsWith("/locks")) {
        lockRequested.resolve();
        return rechecking ? json({ success: true, locks: [lock] }) : locks.promise;
      }
      if (rechecking) await access.promise;
      return json(context());
    },
  });
  const session = createSessionStore(async () => signed("alice"));
  await session.load();
  const c = createWorkshopController(api, session, "alice", "target");
  await c.load();
  const t = createToolsController(c);
  const bootstrap = t.initialize();
  await lockRequested.promise;
  assert.equal(t.getSnapshot().locks.phase, "loading");

  rechecking = true;
  const recheck = c.load({ recheckAccess: true });
  locks.resolve(json({ success: true, locks: [] }));
  await bootstrap;
  assert.deepEqual(c.getSnapshot().locks, {});
  assert.ok(c.getSnapshot().claims.some((claim) => claim.owner === "workshop-tools-locks"));

  access.resolve();
  await recheck;
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(t.getSnapshot().locks.phase, "ready");
  assert.equal(t.getSnapshot().locks.busy, false);
  const held = Object.keys(c.getSnapshot().locks);
  assert.equal(held.length, 1);
  assert.equal(c.getSnapshot().working.find((row) => row.key === held[0])?.uri, uri(1));
  assert.deepEqual(c.getSnapshot().locks, { [held[0]]: true });
  assert.equal(c.permission("draft").allowed, true);
});
