import assert from "node:assert/strict";
import { test } from "node:test";
import { createServices } from "../src/app/services.ts";
import signedIn from "../fixtures/valid/session-signed-in.json" with { type: "json" };

const account = {
  workspace_id: signedIn.workspace.id,
  user_id: signedIn.user.id,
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
  const { inbox, session } = createServices(async (path, init) => {
    calls.push(path);
    return replies[path](init);
  });
  await session.load();
  await inbox.read();
  assert.deepEqual(calls, ["/api/session", "/api/inbox"]);
  assert.deepEqual(inbox.getSnapshot().data, summary);
  calls.length = 0;
  return { inbox, calls, replies, session };
}

test("stale data needs one matching status with effective account access", async () => {
  const { inbox, replies, calls } = await opened();
  replies["/api/inbox"] = () => failure(503);
  await inbox.read();
  assert.deepEqual(calls, ["/api/inbox", "/api/account/status"]);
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

test("a new grant for the same workspace clears cached finds before Inbox reentry", async () => {
  const { inbox, calls, replies, session } = await opened();
  inbox.leave();
  const replacement = "c".repeat(64);
  replies["/api/session"] = () => Response.json({
    ...signedIn,
    setup: { ...signedIn.setup, spotify_grant_scope: replacement },
  });
  await session.revalidateOrThrow();
  replies["/api/inbox"] = (init) => {
    assert.equal(new Headers(init.headers).get("X-Spotify-Grant-Scope"), replacement);
    return failure(503);
  };
  await inbox.read();
  assert.deepEqual(calls, ["/api/session", "/api/inbox"]);
  assert.equal(inbox.getSnapshot().data, null);
});

test("fallback status must accept the grant that populated the Inbox cache", async () => {
  const { inbox, calls, replies } = await opened();
  replies["/api/inbox"] = () => failure(503);
  replies["/api/account/status"] = (init) => {
    assert.equal(new Headers(init.headers).get("X-Spotify-Grant-Scope"), signedIn.setup.spotify_grant_scope);
    return Response.json({
      success: false, category: "error", error_code: "session_changed", message: "Workspace access changed.",
    }, { status: 409 });
  };
  replies["/api/session"] = () => Response.json({
    ...signedIn,
    setup: { ...signedIn.setup, spotify_grant_scope: "c".repeat(64) },
  });
  await inbox.read();
  assert.deepEqual(calls, ["/api/inbox", "/api/account/status", "/api/session"]);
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

test("Retry-After on the status read suppresses data and further reads through navigation", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1000 });
  const { inbox, replies, calls } = await opened();
  replies["/api/inbox"] = () => failure(503);
  replies["/api/account/status"] = () => failure(429, 8);
  await inbox.read();
  assert.equal(inbox.getSnapshot().retryUntil, 9000);
  assert.equal(inbox.getSnapshot().data, null);
  inbox.leave();
  calls.length = 0;
  t.mock.timers.tick(7999);
  await inbox.read();
  assert.deepEqual(calls, []);
  t.mock.timers.tick(1);
  replies["/api/account/status"] = () => Response.json(account);
  await inbox.read();
  assert.deepEqual(calls, ["/api/inbox", "/api/account/status"]);
  assert.deepEqual(inbox.getSnapshot().data, summary);
});

for (const [reason, changed] of [
  ["wrong workspace", { workspace_id: 99 }],
  ["wrong actor", { user_id: "bob" }],
  ["missing scope", { workspace_id: undefined, user_id: undefined }],
  ["closing account", { state: "closing" }],
]) {
  test(`a status with ${reason} discards cached rows even with a matching session`, async () => {
    const { inbox, calls, replies } = await opened();
    replies["/api/inbox"] = () => failure(503);
    replies["/api/account/status"] = () => Response.json({ ...account, ...changed });
    await inbox.read();
    assert.equal(inbox.getSnapshot().data, null);
    assert.ok(inbox.getSnapshot().error);

    calls.length = 0;
    replies["/api/account/status"] = () => Response.json(account);
    await inbox.read();
    assert.equal(inbox.getSnapshot().data, null);
    assert.deepEqual(calls, ["/api/inbox"]);

    const fresh = { ...summary, destinations: [] };
    replies["/api/inbox"] = () => Response.json(fresh);
    await inbox.read();
    assert.deepEqual(inbox.getSnapshot().data, fresh);
    assert.equal(inbox.getSnapshot().error, "");
  });
}

test("a refused summary revalidates once and never replays automatically", async () => {
  const { inbox, calls, replies } = await opened();
  replies["/api/inbox"] = () => failure(401);
  await inbox.read();
  assert.deepEqual(calls, ["/api/inbox", "/api/session"]);
  assert.equal(inbox.getSnapshot().data, null);
  assert.match(inbox.getSnapshot().error, /does not have access/);
});

for (const reason of ["refused summary", "wrong workspace status"]) {
  test(`rate-limited session revalidation after a ${reason} holds retry and reentry until the deadline`, async (t) => {
    t.mock.timers.enable({ apis: ["Date"], now: 1000 });
    const { inbox, calls, replies, session } = await opened();
    const revalidating = Promise.withResolvers();
    replies["/api/inbox"] = () => failure(reason === "refused summary" ? 403 : 503);
    replies["/api/account/status"] = () => Response.json({ ...account, workspace_id: 99 });
    replies["/api/session"] = () => {
      revalidating.resolve();
      const response = failure(429);
      response.headers.set("Retry-After", "8");
      return response;
    };

    const reading = inbox.read();
    await revalidating.promise;
    assert.equal(await session.revalidate(), null);
    await reading;
    assert.deepEqual(calls, reason === "refused summary"
      ? ["/api/inbox", "/api/session"]
      : ["/api/inbox", "/api/account/status", "/api/session"]);
    assert.equal(inbox.getSnapshot().data, null);
    assert.equal(inbox.getSnapshot().retryUntil, 9000);

    calls.length = 0;
    await inbox.read();
    inbox.leave();
    t.mock.timers.tick(7999);
    await inbox.read();
    assert.deepEqual(calls, []);
    assert.equal(inbox.getSnapshot().data, null);
    assert.equal(inbox.getSnapshot().retryUntil, 9000);

    t.mock.timers.tick(1);
    replies["/api/inbox"] = () => Response.json(summary);
    await inbox.read();
    assert.deepEqual(calls, ["/api/inbox"]);
    assert.deepEqual(inbox.getSnapshot().data, summary);
    assert.equal(inbox.getSnapshot().retryUntil, 0);
  });
}
