import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import library from "../../fixtures/valid/library-context.json" with { type: "json" };
import settings from "../../fixtures/valid/settings-custom-params.json" with { type: "json" };
import { clientId, expectRouted, keepScreen } from "./support";

const setup = (fields: Record<string, unknown> = {}) => ({
  spotify_app: "none",
  spotify_connected: false,
  redirect_url: "https://staging.example.invalid/spotify/callback",
  connect_notice: null,
  broken_reason: null,
  paused_schedules: 0,
  spotify_display_name: null,
  ...fields,
});
const refusal = (code: string) => ({
  success: false,
  error_code: code,
  message: "Your Spotify app needs attention.",
  category: "error",
  retryable: false,
});

async function serveSession(page: Page, initial: Record<string, unknown> | null) {
  const state = { session: initial, reads: 0 };
  await page.route("**/api/session", (route) => {
    state.reads++;
    return route.fulfill({
      json: state.session ? { ...signedIn, setup: state.session } : signedIn,
    });
  });
  return state;
}

test("a break seen mid-session lands on the problem page, with no sign-in panel and no retry loop", async ({ page }) => {
  const state = await serveSession(page, setup({ spotify_app: "ok", spotify_connected: true }));
  let settingsReads = 0;
  await page.route("**/api/settings", (route) => {
    settingsReads++;
    state.session = setup({
      spotify_app: "broken",
      broken_reason: "access_revoked",
      paused_schedules: 2,
      spotify_display_name: "Alice's Spotify",
    });
    return route.fulfill({ status: 401, json: refusal("spotify_app_broken") });
  });
  await page.goto("/settings");
  await expectRouted(page, "Uh oh, Spotify stopped accepting your app");
  await expect(page).toHaveURL((url) => url.pathname === "/setup/problem");
  await expect(page.getByText("2 schedules are paused")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Connect to Spotify" })).toHaveCount(0);
  await page.waitForTimeout(1000);
  expect(settingsReads).toBe(1);
  expect(state.reads).toBe(2);
  await keepScreen(page, "problem-mid-session");
});

test("a session without setup fields signed in through Spotify and routes as connected", async ({ page }) => {
  await serveSession(page, null);
  await page.route("**/api/settings", (route) => route.fulfill({ json: settings }));
  await page.route("**/api/library", (route) => route.fulfill({ json: library }));
  await page.goto("/settings");
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeFocused();
  for (const from of ["/setup", "/setup/3", "/setup/problem"]) {
    await page.goto(from);
    await expect(page).toHaveURL((url) => url.pathname === "/library");
  }
});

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
