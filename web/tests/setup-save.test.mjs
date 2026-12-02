import { test } from "node:test";
import assert from "node:assert/strict";
const { isDashboardUrl, saveDashboardUrl } = await import("../src/pages/setup/spotify-app.ts");
const { createApiClient } = await import("../src/api/client.ts");

const appId = "0123456789abcdef0123456789abcdef";
const dashboardUrl = `https://developer.spotify.com/dashboard/${appId}`;

test("a dashboard URL is an app's page on Spotify's Developer Dashboard, or its settings page", () => {
  for (const value of [
    dashboardUrl,
    `${dashboardUrl}/`,
    `${dashboardUrl}/settings`,
    `${dashboardUrl}/settings/`,
    `https://developer.spotify.com/dashboard/${appId.toUpperCase()}`,
  ])
    assert.equal(isDashboardUrl(value), true, value);
  for (const value of [
    "",
    appId,
    "https://developer.spotify.com/dashboard",
    `https://developer.spotify.com/dashboard/${appId.slice(1)}`,
    `${dashboardUrl}0`,
    `http://developer.spotify.com/dashboard/${appId}`,
    `https://developer.spotify.com.example/dashboard/${appId}`,
    `${dashboardUrl}/users`,
    `${dashboardUrl}?tab=settings`,
    ` ${dashboardUrl}`,
    `${dashboardUrl}\n`,
  ])
    assert.equal(isDashboardUrl(value), false, JSON.stringify(value));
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

test("saving sends the dashboard URL as given, with the CSRF token, and reads the new status", async () => {
  const { api, requests } = client(200, {
    success: true,
    message: "Spotify app ready to connect.",
    category: "success",
    status: "unchecked",
  });
  assert.deepEqual(await saveDashboardUrl(api, dashboardUrl), { kind: "saved", status: "unchecked" });
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, "/api/workspace/spotify-app");
  assert.equal(requests[0].init.method, "PUT");
  assert.equal(new Headers(requests[0].init.headers).get("X-CSRFToken"), "csrf");
  assert.deepEqual(JSON.parse(requests[0].init.body), { dashboard_url: dashboardUrl });
});

for (const [status, body, kind] of [
  [400, refusal("invalid_dashboard_url"), "invalid"],
  [429, refusal("rate_limited", true), "rate_limited"],
  [503, refusal("service_unavailable", true), "unavailable"],
  [401, refusal("authentication_required"), "signed_out"],
  [400, refusal("invalid_client_id"), "failed"],
  [409, refusal("app_in_use_elsewhere"), "failed"],
  [500, refusal("internal_error"), "failed"],
])
  test(`a ${status} ${body.error_code} answer becomes the ${kind} outcome`, async () => {
    const { api } = client(status, body);
    assert.deepEqual(await saveDashboardUrl(api, dashboardUrl), { kind });
  });

test("a save that never reaches the server is a failed outcome", async () => {
  const api = createApiClient({
    transport: async () => {
      throw new TypeError("offline");
    },
    getCsrfToken: () => "csrf",
  });
  assert.deepEqual(await saveDashboardUrl(api, dashboardUrl), { kind: "failed" });
});
