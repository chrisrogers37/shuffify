import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import { clientId, expectRouted, keepScreen } from "./support";

const setup = (fields: Record<string, unknown> = {}) => ({
  spotify_app: "none",
  spotify_connected: false,
  spotify_app_pending: false,
  redirect_url: "https://staging.example.invalid/spotify/callback",
  connect_notice: null,
  broken_reason: null,
  enabled_schedule_count: 0,
  ...fields,
});
const refusal = (code: string) => ({
  success: false,
  error_code: code,
  message: "Your Spotify app needs attention.",
  category: "error",
  retryable: false,
});

async function serveSession(page: Page, initial: Record<string, unknown>) {
  const state = { session: initial, reads: 0 };
  await page.route("**/api/session", (route) => {
    state.reads++;
    return route.fulfill({ json: { ...signedIn, setup: state.session } });
  });
  return state;
}

const fixes = [
  ["app_rejected", "Create a new Spotify app"],
  ["access_revoked", "Connect Spotify again"],
  ["user_not_allowed", "Add your account to your app"],
] as const;
for (const [reason, fix] of fixes) {
  test(`a ${reason} break seen mid-session lands on its fix, with no sign-in panel and no retry loop`, async ({ page }) => {
    const state = await serveSession(page, setup({ spotify_app: "ok", spotify_connected: true }));
    let settingsReads = 0;
    await page.route("**/api/settings", (route) => {
      settingsReads++;
      state.session = setup({
        spotify_app: "broken",
        broken_reason: reason,
        enabled_schedule_count: 2,
      });
      return route.fulfill({ status: 401, json: refusal("spotify_app_broken") });
    });
    await page.goto("/settings");
    await expectRouted(page, "Uh oh, Spotify stopped accepting your app");
    await expect(page).toHaveURL((url) => url.pathname === "/setup/problem");
    await expect(page.getByRole("heading", { level: 2, name: fix, exact: true })).toBeVisible();
    await expect(page.getByText("2 schedules are paused")).toBeVisible();
    for (const panel of ["Connect Spotify", "Sign in to continue"])
      await expect(page.getByRole("heading", { name: panel, exact: true })).toHaveCount(0);
    await page.waitForTimeout(1000);
    expect(settingsReads).toBe(1);
    expect(state.reads).toBe(2);
    await keepScreen(page, `problem-mid-session-${reason}`);
  });
}

test("the landing sends a signed-in person where setup resumes", async ({ page }) => {
  const state = await serveSession(page, setup());
  await page.goto("/");
  await expect(page).toHaveURL((url) => url.pathname === "/setup/1");
  state.session = setup({ spotify_app: "unchecked" });
  await page.goto("/");
  await expect(page).toHaveURL((url) => url.pathname === "/setup/4");
  state.session = setup({ spotify_app: "broken", broken_reason: "user_not_allowed" });
  await page.goto("/");
  await expect(page).toHaveURL((url) => url.pathname === "/setup/problem");
});

test("step 2 has no redirect URL to copy while the site has none", async ({ page }) => {
  await serveSession(page, setup({ redirect_url: null }));
  await page.goto("/setup/2");
  await expectRouted(page, "Tell Spotify where to send you back");
  await expect(page.getByText("Raccoon's redirect URL isn't set up yet.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy the redirect URL" })).toHaveCount(0);
});

test("saving sends only the typed client ID with the CSRF token, and the page never submits itself", async ({ page }) => {
  const state = await serveSession(page, setup());
  const saves: { body: unknown; csrf: string | undefined; method: string }[] = [];
  await page.route("**/api/workspace/spotify-app", (route) => {
    saves.push({
      body: route.request().postDataJSON(),
      csrf: route.request().headers()["x-csrftoken"],
      method: route.request().method(),
    });
    state.session = setup({ spotify_app: "unchecked" });
    return route.fulfill({ json: { success: true, client_id: clientId, status: "unchecked" } });
  });
  const documents: string[] = [];
  page.on("request", (request) => {
    if (request.isNavigationRequest()) documents.push(request.url());
  });
  await page.goto("/setup/3");
  const field = page.getByRole("textbox", { name: "Client ID" });
  await expect(field).not.toHaveAttribute("name");
  await field.fill(clientId.toUpperCase());
  await field.press("Enter");
  await expect(page.getByRole("status")).toContainText("Client ID saved.");
  expect(saves).toEqual([
    { body: { client_id: clientId.toUpperCase() }, csrf: signedIn.csrf_token, method: "PUT" },
  ]);
  expect(documents).toHaveLength(1);
  expect(state.reads).toBe(2);
});

test("Connect Spotify is a same-tab GET to the connect start, with nothing in its query", async ({ page }) => {
  await serveSession(page, setup({ spotify_app: "unchecked" }));
  const starts: { method: string; search: string }[] = [];
  await page.route("**/spotify/connect*", (route) => {
    const url = new URL(route.request().url());
    starts.push({ method: route.request().method(), search: url.search });
    return route.fulfill({
      contentType: "text/html",
      body: '<!doctype html><html lang="en"><title>Spotify</title><h1>Spotify</h1></html>',
    });
  });
  await page.goto("/setup/4");
  await page.getByRole("button", { name: "Connect Spotify" }).click();
  await expect(page.getByRole("heading", { name: "Spotify" })).toBeVisible();
  expect(starts).toEqual([{ method: "GET", search: "" }]);
  expect(page.context().pages()).toHaveLength(1);
});
