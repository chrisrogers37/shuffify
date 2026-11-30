import { test } from "node:test";
import assert from "node:assert/strict";
const { isClientId, saveClientId } = await import("../src/pages/setup/spotify-app.ts");
const { createApiClient } = await import("../src/api/client.ts");

const clientId = "0123456789abcdef0123456789abcdef";

test("a client ID is 32 hexadecimal characters with nothing around them", () => {
  assert.equal(isClientId(clientId), true);
  assert.equal(isClientId(clientId.toUpperCase()), true);
  for (const value of [
    "",
    clientId.slice(1),
    `${clientId}0`,
    ` ${clientId}`,
    `${clientId}\n`,
    `${clientId.slice(1)}g`,
    "https://developer.spotify.com/dashboard",
  ])
    assert.equal(isClientId(value), false, JSON.stringify(value));
});

function client(status, body) {
  const requests = [];
  const api = createApiClient({
    transport: async (path, init) => {
      requests.push({ path, init });
      return new Response(JSON.stringify(body), { status });
    },
    getCsrfToken: () => "csrf",
  });
  return { api, requests };
}
const refusal = (code, retryable = false) => ({
  success: false,
  error_code: code,
  message: "The server's own words, never shown.",
  category: "error",
  retryable,
});

test("saving sends the client ID as typed, with the CSRF token, and reads the new status", async () => {
  const { api, requests } = client(200, { success: true, client_id: clientId, status: "unchecked" });
  assert.deepEqual(await saveClientId(api, clientId), { kind: "saved", status: "unchecked" });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, "/api/workspace/spotify-app");
  assert.equal(requests[0].init.method, "PUT");
  assert.equal(new Headers(requests[0].init.headers).get("X-CSRFToken"), "csrf");
  assert.deepEqual(JSON.parse(requests[0].init.body), { client_id: clientId });
});

for (const [status, body, kind] of [
  [400, refusal("invalid_client_id"), "invalid"],
  [409, refusal("app_in_use_elsewhere"), "in_use"],
  [429, refusal("rate_limited", true), "rate_limited"],
  [503, refusal("lock_timeout", true), "unavailable"],
  [401, refusal("spotify_app_broken"), "signed_out"],
  [400, refusal("validation_error"), "failed"],
  [409, refusal("some_other_conflict"), "failed"],
  [500, refusal("internal_error"), "failed"],
])
  test(`a ${status} ${body.error_code} answer becomes the ${kind} outcome`, async () => {
    const { api } = client(status, body);
    assert.deepEqual(await saveClientId(api, clientId), { kind });
  });

test("a save that never reaches the server is a failed outcome", async () => {
  const api = createApiClient({
    transport: async () => {
      throw new TypeError("offline");
    },
    getCsrfToken: () => "csrf",
  });
  assert.deepEqual(await saveClientId(api, clientId), { kind: "failed" });
});
