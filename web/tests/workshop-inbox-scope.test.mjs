import assert from "node:assert/strict";
import { test } from "node:test";
import { createApiClient } from "../src/api/client.ts";
import { createSessionStore } from "../src/auth/session-store.ts";
import { getWorkshopController } from "../src/pages/workshop/core/controller.ts";
import { context, json, signed, track, uri } from "./workshop-data.mjs";

const handoff = { recheckAccess: true };
const playlist = (...tracks) => json({ ...context(), tracks });
const failure = (status, headers) => json({
  success: false, category: "error", error_code: "unavailable", message: "Unavailable",
}, status, headers);

async function harness(read) {
  let workspaceId = 1, requests = 0;
  const api = createApiClient({
    transport: async (path) => {
      assert.equal(path, "/api/workshop/target");
      return read(++requests, workspaceId);
    },
  });
  const session = createSessionStore(async () => ({
    ...signed("alice"), workspace: { id: workspaceId, name: "Workspace " + workspaceId },
  }));
  await session.load();
  return {
    controller: () => getWorkshopController(api, session, "alice", "target"),
    requests: () => requests,
    switchTo: async (id) => {
      workspaceId = id;
      await session.refresh();
    },
  };
}

test("the same actor and playlist retain each workspace's own draft and original baseline", async () => {
  const h = await harness((read, workspace) =>
    read === 1 ? playlist(track(1), track(2)) : playlist(track(workspace + 5)),
  );
  const a = h.controller();
  assert.equal(await a.load(handoff), true);
  a.removeOccurrence(a.getSnapshot().working[0].key);
  const { baseline, working } = a.getSnapshot();

  await h.switchTo(2);
  const b = h.controller();
  assert.notEqual(b, a);
  assert.equal(a.permission("draft").allowed, false);
  assert.equal(await b.load(handoff), true);
  assert.deepEqual(b.getSnapshot().working.map(row => row.uri), [uri(7)]);
  assert.equal(b.hasDraft(), false);
  b.removeOccurrence(b.getSnapshot().working[0].key);

  await h.switchTo(1);
  assert.equal(h.controller(), a);
  assert.equal(await a.load(handoff), true);
  assert.equal(a.getSnapshot().context.tracks[0].uri, uri(6));
  assert.equal(a.getSnapshot().working, working);
  assert.equal(a.getSnapshot().baseline, baseline);
  assert.deepEqual(working.map(row => row.uri), [uri(2)]);
  assert.equal(b.permission("draft").allowed, false);
});

test("a clean handoff refreshes order and metadata for duplicate occurrences and expires prior previews", async () => {
  const fresh = [track(2, "new first"), track(1), track(2, "new second")];
  const h = await harness(read => read === 1 ? playlist(track(1), track(2)) : playlist(...fresh));
  const c = h.controller();
  await c.load();
  const preview = c.getPreviewInput();
  assert.equal(await c.load(handoff), true);
  const { baseline, working } = c.getSnapshot();
  assert.deepEqual(baseline.map(row => row.track), fresh);
  assert.deepEqual(working, baseline);
  assert.equal(c.hasDraft(), false);
  assert.equal(c.applyPreview(preview, preview.track_uris), false);
});

test("ordinary loads and new handoffs honor a context 429 until the deadline", async (t) => {
  let now = 100_000;
  t.mock.method(Date, "now", () => now);
  const h = await harness(read =>
    read === 2 ? failure(429, { "Retry-After": "9" }) : playlist(track(read)),
  );
  const c = h.controller();
  await c.load();
  assert.equal(await c.load(handoff), false);
  assert.equal(c.getSnapshot().retryUntil, now + 9000);
  now += 8999;
  assert.equal(await c.load(), false);
  assert.equal(await h.controller().load(handoff), false);
  assert.equal(h.requests(), 2);
  now++;
  assert.equal(await c.load(), true);
  assert.equal(c.getSnapshot().retryUntil, 0);
  assert.equal(c.getSnapshot().working[0].uri, uri(3));
});

test("a superseded context cannot confirm access or clear the newer in-flight request", async () => {
  const first = Promise.withResolvers(), second = Promise.withResolvers();
  const h = await harness(read => [first.promise, second.promise][read - 1]);
  const c = h.controller();
  const old = c.load(), current = c.load(handoff);
  first.resolve(playlist(track(1)));
  assert.equal(await old, false);
  assert.equal(c.getSnapshot().phase, "loading");
  assert.equal(c.getSnapshot().context, null);
  const joined = c.load();
  second.resolve(failure(403));
  assert.deepEqual(await Promise.all([current, joined]), [false, false]);
  assert.equal(c.accessConfirmed(), false);
  assert.equal(c.getSnapshot().phase, "error");
  assert.equal(h.requests(), 2);
});

test("a late 429 cannot replace a newer handoff's confirmed context or set a retry delay", async () => {
  const stale = Promise.withResolvers();
  const h = await harness(read => read === 1 ? stale.promise : playlist(track(3)));
  const c = h.controller();
  const old = c.load(handoff);
  assert.equal(await c.load(handoff), true);
  stale.resolve(failure(429, { "Retry-After": "30" }));
  assert.equal(await old, false);
  assert.equal(c.accessConfirmed(), true);
  assert.equal(c.getSnapshot().retryUntil, 0);
  assert.equal(c.getSnapshot().working[0].uri, uri(3));
});
