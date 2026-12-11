import assert from "node:assert/strict";
import { test } from "node:test";
import { createServices } from "../src/app/services.ts";
import signedIn from "../fixtures/valid/session-signed-in.json" with { type: "json" };

const account = {
  state: "active",
  connected: true,
  paused: false,
  reconnect_ready: true,
  requested_at: null,
  settled_at: null,
  purge_at: null,
};
const summary = {
  success: true,
  workspace_id: signedIn.workspace.id,
  next_cursor: null,
  destinations: [
    {
      target_playlist_id: "evening",
      target_playlist_name: "Evening",
      pending_count: 1,
      tracks: [
        {
          id: 12,
          track_name: "Late train",
          track_artists: null,
          source_name: null,
          source_playlist_id: null,
          created_at: "2026-12-10T12:00:00Z",
        },
      ],
    },
  ],
};
const failure = (status, delay) =>
  Response.json(
    {
      success: false,
      category: "error",
      error_code: "unavailable",
      message: "Unavailable.",
      ...(delay ? { retry_after: delay } : {}),
    },
    { status },
  );

async function opened() {
  const replies = {
    "/api/session": () => Response.json(signedIn),
    "/api/inbox": () => Response.json(summary),
    "/api/account/status": () => Response.json(account),
  };
  const calls = [];
  const { inbox, session } = createServices(async (path) => {
    calls.push(path);
    return replies[path]();
  });
  await session.load();
  await inbox.read();
  assert.deepEqual(calls, ["/api/session", "/api/inbox"]);
  assert.deepEqual(inbox.getSnapshot().data, summary);
  calls.length = 0;
  return { inbox, calls, replies };
}

test("stale data needs both effective account access and a current matching session", async () => {
  const { inbox, replies, calls } = await opened();
  replies["/api/inbox"] = () => failure(503);
  await inbox.read();
  assert.deepEqual(calls, [
    "/api/inbox",
    "/api/account/status",
    "/api/session",
  ]);
  assert.deepEqual(inbox.getSnapshot().data, summary);
  assert.ok(inbox.getSnapshot().error);

  replies["/api/account/status"] = () => failure(503);
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
  replies["/api/account/status"] = () =>
    Response.json({ ...account, connected: false });
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
  assert.match(inbox.getSnapshot().error, /does not have access/);
  replies["/api/account/status"] = () => Response.json(account);
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
});

test("return during a summary cooldown checks the grant again before showing cached data", async () => {
  const { inbox, replies, calls } = await opened();
  replies["/api/inbox"] = () => failure(429, 60);
  await inbox.read();
  assert.deepEqual(inbox.getSnapshot().data, summary);
  inbox.leave();
  calls.length = 0;
  replies["/api/account/status"] = () =>
    Response.json({ ...account, connected: false });
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
  assert.deepEqual(calls, ["/api/account/status", "/api/session"]);
});

for (const endpoint of ["/api/session", "/api/account/status"]) {
  test(`Retry-After on ${endpoint} suppresses data and further reads through navigation`, async (t) => {
    t.mock.timers.enable({ apis: ["Date"], now: 1000 });
    const { inbox, replies, calls } = await opened();
    replies["/api/inbox"] = () => failure(503);
    replies[endpoint] = () => failure(429, 8);
    await inbox.read();
    assert.equal(inbox.getSnapshot().retryUntil, 9000);
    assert.equal(inbox.getSnapshot().data, null);
    inbox.leave();
    calls.length = 0;
    t.mock.timers.tick(7999);
    await inbox.read();
    assert.deepEqual(calls, []);
    t.mock.timers.tick(1);
    replies["/api/inbox"] = () => Response.json(summary);
    await inbox.read();
    assert.deepEqual(calls, ["/api/inbox"]);
    assert.deepEqual(inbox.getSnapshot().data, summary);
  });
}

test("a cookie switch during access confirmation invalidates the previously cached page", async () => {
  const { inbox, replies } = await opened();
  replies["/api/inbox"] = () => failure(503);
  replies["/api/session"] = () =>
    Response.json({ ...signedIn, workspace: { id: 99, name: "Other" } });
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
  replies["/api/session"] = () => Response.json(signedIn);
  await inbox.read();
  assert.equal(inbox.getSnapshot().data, null);
});

test("a refused summary revalidates once and never replays automatically", async () => {
  const { inbox, calls, replies } = await opened();
  replies["/api/inbox"] = () => failure(401);
  await inbox.read();
  assert.deepEqual(calls, ["/api/inbox", "/api/session"]);
  assert.equal(inbox.getSnapshot().data, null);
  assert.match(inbox.getSnapshot().error, /does not have access/);
});
