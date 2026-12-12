import { test, expect } from "@playwright/test";
import type { Page, Route } from "@playwright/test";
import initial from "../../fixtures/valid/settings-custom-params.json" with { type: "json" };
import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import signedOut from "../../fixtures/valid/session-signed-out.json" with { type: "json" };
const activeAccount = {
  state: "active",
  paused: false,
  connected: true,
  reconnect_ready: true,
  requested_at: null,
  settled_at: null,
  purge_at: null,
};
const disconnectHelp =
  "This immediately withdraws Spotify access. A change already sent to Spotify may still happen. raccoon.fm then deletes what it keeps about your playlists, such as snapshots and activity. Reconnecting does not bring them back. Your playlists stay in Spotify.";
const disconnectWords =
  "This immediately withdraws Spotify access and stops new work. A change already sent to Spotify may still happen. Once raccoon.fm records the outcome of outstanding work, it deletes what it keeps about your playlists: snapshots, activity, favorites, hidden playlists, custom order, workshop sessions, track locks, sources, collected tracks, raid and archive playlist links, and the playlists, options and run history of your routines. Reconnecting does not bring them back. Your playlists stay in Spotify.";
const closeWords =
  "This immediately disconnects Spotify and stops new work. A change already sent to Spotify may still happen. Once raccoon.fm records the outcome of outstanding work, it deletes what it keeps about your playlists: snapshots, activity, favorites, hidden playlists, custom order, workshop sessions, track locks, sources, collected tracks, raid and archive playlist links, and the playlists, options and run history of your routines. Activity email is turned off and queued emails are canceled. An email already submitted may arrive. Undoing closure does not bring them back. Your playlists stay in Spotify. You can leave this page while closure finishes. After that, sign in with Google and undo closure in Settings within 14 days.";

test.beforeEach(async ({ page }) => {
  await page.route("**/api/account/status", (route) =>
    route.fulfill({ json: { success: true, ...activeAccount } }),
  );
});
const error = (message: string, extra: object = {}) => ({
  success: false,
  error_code: "settings_error",
  category: "error",
  message,
  ...extra,
});
async function setup(
  page: Page,
  post?: (route: Route, index: number) => Promise<void>,
) {
  const posts: { body: Record<string, unknown>; csrf: string | undefined }[] =
    [];
  let settings = structuredClone(initial),
    signed = true,
    token = signedIn.csrf_token,
    gets = 0;
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: signed ? { ...signedIn, csrf_token: token } : signedOut,
    }),
  );
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "GET") {
      gets++;
      await route.fulfill({ json: settings });
      return;
    }
    posts.push({
      body: route.request().postDataJSON(),
      csrf: route.request().headers()["x-csrftoken"],
    });
    if (post) {
      await post(route, posts.length);
      return;
    }
    settings = {
      ...settings,
      message: "Settings saved successfully.",
      settings: { ...settings.settings, ...route.request().postDataJSON() },
    };
    await route.fulfill({ json: settings });
  });
  await page.goto("/settings");
  return {
    posts,
    get gets() {
      return gets;
    },
    setSigned(value: boolean) {
      signed = value;
    },
    setToken(value: string) {
      token = value;
    },
  };
}
const limit = (page: Page) =>
  page.getByRole("spinbutton", { name: "Maximum snapshots per playlist" });
const save = (page: Page) =>
  page.getByRole("button", { name: "Save settings", exact: true });
test("complete settings groups use typed saved values, current identity, local fonts and keyboard focus", async ({
  page,
}) => {
  const violations: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") violations.push(msg.text());
  });
  await setup(page);
  await expect(
    page.getByRole("heading", { name: "Settings", exact: true }),
  ).toBeFocused();
  await expect(page).toHaveTitle("Settings · raccoon.fm");
  for (const name of [
    "Shuffle defaults",
    "Snapshots & History",
    "Library",
    "Account",
  ])
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Default shuffle algorithm" }),
  ).toHaveValue("BasicShuffle");
  await expect(limit(page)).toHaveValue("10");
  await expect(
    page.getByRole("checkbox", {
      name: "Save a snapshot before shuffling",
      exact: true,
    }),
  ).toBeChecked();
  await expect(
    page.getByText("Connected as Alice.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(
      "Theme selection is not available yet. Your saved preference is preserved.",
    ),
  ).toBeVisible();
  const controls = page.locator(
    "#settings-form select,#settings-form input:not([type=hidden]),#settings-form button,#settings-logout-form button",
  );
  for (const control of await controls.all()) {
    const box = await control.evaluate((el) =>
      (el instanceof HTMLInputElement && el.type === "checkbox"
        ? el.closest("label")!
        : el
      )
        .getBoundingClientRect()
        .toJSON(),
    );
    expect(box.height).toBeGreaterThanOrEqual(44);
    expect(box.width).toBeGreaterThanOrEqual(44);
  }
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("combobox", { name: "Default shuffle algorithm" }),
  ).toBeFocused();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > innerWidth,
  );
  expect(overflow).toBe(false);
  expect(await page.locator("[style],script:not([src]),style").count()).toBe(0);
  expect(violations).toEqual([]);
});
test("keyboard save submits real booleans and numeric limit once with CSRF then clears draft guard", async ({
  page,
}) => {
  const state = await setup(page);
  await page
    .getByRole("combobox", { name: "Default shuffle algorithm" })
    .selectOption("");
  await page
    .getByRole("checkbox", {
      name: "Save a snapshot before shuffling",
      exact: true,
    })
    .uncheck();
  await page
    .getByRole("checkbox", { name: "Show recent activity", exact: true })
    .uncheck();
  await limit(page).fill("25");
  await save(page).focus();
  await page.keyboard.press("Enter");
  await expect(
    page
      .locator(".sh-toast")
      .getByText("Settings saved successfully.", { exact: true }),
  ).toBeVisible();
  expect(state.posts).toEqual([
    {
      body: {
        default_algorithm: null,
        auto_snapshot_enabled: false,
        max_snapshots_per_playlist: 25,
        dashboard_show_recent_activity: false,
      },
      csrf: signedIn.csrf_token,
    },
  ]);
  await expect(save(page)).toBeFocused();
  await page.getByRole("link", { name: "Privacy Policy", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Privacy Policy", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
test("pending save stays focusable, disables edits, and blocks duplicate click and Enter submits", async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const state = await setup(page, async (route) => {
    await gate;
    await route.fulfill({
      json: {
        ...initial,
        message: "Settings saved successfully.",
        settings: { ...initial.settings, max_snapshots_per_playlist: 22 },
      },
    });
  });
  await limit(page).fill("22");
  await save(page).click();
  const pending = page.getByRole("button", { name: "Saving…", exact: true });
  await expect(pending).toBeFocused();
  await expect(limit(page)).toBeDisabled();
  await pending.click({ force: true });
  await page.keyboard.press("Enter");
  expect(state.posts).toHaveLength(1);
  release();
  await expect(save(page)).toBeFocused();
  await expect(limit(page)).toBeEnabled();
  expect(state.posts).toHaveLength(1);
});
test("whole number validation focuses the field without POST", async ({
  page,
}) => {
  const state = await setup(page);
  for (const value of ["", "0", "51", "1.5"]) {
    await limit(page).fill(value);
    await save(page).click();
    await expect(limit(page)).toBeFocused();
    await expect(limit(page)).toHaveAttribute("aria-invalid", "true");
    await expect(
      page.getByText("Choose a whole number from 1 to 50.", { exact: true }),
    ).toBeVisible();
  }
  expect(state.posts).toHaveLength(0);
});
test("server field errors retain entered values and focus an actionable summary", async ({
  page,
}) => {
  const state = await setup(page, async (route) => {
    await route.fulfill({
      status: 400,
      json: error("Check your settings.", {
        field_errors: [
          {
            path: "max_snapshots_per_playlist",
            message: "Choose at most 20 snapshots.",
          },
        ],
      }),
    });
  });
  await limit(page).fill("30");
  await save(page).click();
  await expect(page.locator("#settings-error")).toBeFocused();
  await expect(limit(page)).toHaveValue("30");
  await page
    .locator("#settings-error")
    .getByRole("link", { name: "Maximum snapshots per playlist" })
    .click();
  await expect(limit(page)).toBeFocused();
  await expect(
    page.getByText("Choose at most 20 snapshots.", { exact: true }),
  ).toBeVisible();
  expect(state.posts).toHaveLength(1);
});
test("failed save retains draft and retries only on explicit activation", async ({
  page,
}) => {
  const state = await setup(page, async (route, index) => {
    await route.fulfill(
      index === 1
        ? { status: 500, json: error("Settings could not be saved.") }
        : {
            json: {
              ...initial,
              message: "Settings saved successfully.",
              settings: { ...initial.settings, max_snapshots_per_playlist: 18 },
            },
          },
    );
  });
  await limit(page).fill("18");
  await save(page).click();
  await expect(page.locator("#settings-error")).toBeFocused();
  await expect(limit(page)).toHaveValue("18");
  await expect(
    page
      .locator(".sh-toast")
      .getByText("Settings saved successfully.", { exact: true }),
  ).toHaveCount(0);
  expect(state.posts).toHaveLength(1);
  await save(page).click();
  await expect(
    page
      .locator(".sh-toast")
      .getByText("Settings saved successfully.", { exact: true }),
  ).toBeVisible();
  expect(state.posts).toHaveLength(2);
});
test("rate limit honors full hint without automatic retry or duplicate POST", async ({
  page,
}) => {
  const state = await setup(page, async (route, index) => {
    await route.fulfill(
      index === 1
        ? {
            status: 429,
            headers: { "Retry-After": "1" },
            json: error("Wait before saving again.", { retry_after: 2 }),
          }
        : { json: { ...initial, message: "Settings saved successfully." } },
    );
  });
  await limit(page).fill("11");
  await save(page).click();
  await expect(page.getByText(/Try again in 2 seconds/)).toBeVisible();
  await save(page).click({ force: true });
  expect(state.posts).toHaveLength(1);
  await expect(page.getByText(/Try again in/)).toHaveCount(0, {
    timeout: 4000,
  });
  expect(state.posts).toHaveLength(1);
  await save(page).click();
  await expect(
    page
      .locator(".sh-toast")
      .getByText("Settings saved successfully.", { exact: true }),
  ).toBeVisible();
  expect(state.posts).toHaveLength(2);
});
test("conflict is authored failure with no queued-operation polling", async ({
  page,
}) => {
  const unexpected: string[] = [];
  await page.route("**/api/operations/**", (route) => {
    unexpected.push(route.request().url());
    return route.abort();
  });
  await setup(page, async (route) => {
    await route.fulfill({
      status: 409,
      json: error("Your preferences changed. Review them before saving again."),
    });
  });
  await limit(page).fill("13");
  await save(page).click();
  await expect(page.locator("#settings-error")).toContainText(
    "Your preferences changed.",
  );
  await expect(limit(page)).toHaveValue("13");
  expect(unexpected).toEqual([]);
});
test("interrupted response remains unconfirmed with draft retained", async ({
  page,
}) => {
  const state = await setup(page, async (route) => {
    await route.abort("connectionreset");
  });
  await limit(page).fill("14");
  await save(page).click();
  await expect(page.locator("#settings-error")).toContainText(
    "Could not confirm your settings were saved.",
  );
  await expect(limit(page)).toHaveValue("14");
  expect(state.posts).toHaveLength(1);
});
test("dirty navigation cancellation restores clicked link focus and leaving is explicit", async ({
  page,
}) => {
  await setup(page);
  await limit(page).fill("12");
  const privacy = page.getByRole("link", {
    name: "Privacy Policy",
    exact: true,
  });
  await privacy.click();
  await expect(
    page.getByRole("dialog", { name: "Leave this page?" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Stay", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(privacy).toBeFocused();
  await expect(limit(page)).toHaveValue("12");
  await privacy.click();
  await page.getByRole("button", { name: "Leave page", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Privacy Policy", exact: true }),
  ).toBeVisible();
});
test("native signout posts only root logout and CSRF; dirty draft can cancel first", async ({
  page,
}) => {
  const state = await setup(page);
  const logouts: { method: string; body: string | null }[] = [];
  await page.route("**/logout", (route) => {
    logouts.push({
      method: route.request().method(),
      body: route.request().postData(),
    });
    return route.fulfill({
      contentType: "text/html",
      body: '<!doctype html><html lang="en"><title>Signed out</title><h1>Signed out</h1></html>',
    });
  });
  await page.evaluate(() => {
    sessionStorage.setItem("shuffify:react-routine-continuation:v1", "retained routine choices");
    sessionStorage.setItem("unrelated-test", "keep");
  });
  await limit(page).fill("17");
  const logout = page.getByRole("button", { name: "Log out", exact: true });
  await logout.click();
  await page.getByRole("button", { name: "Stay", exact: true }).click();
  await expect(logout).toBeFocused();
  expect(logouts).toHaveLength(0);
  expect(await page.evaluate(() => sessionStorage.getItem("shuffify:react-routine-continuation:v1"))).toBe("retained routine choices");
  await logout.click();
  await page.keyboard.press("Escape");
  await expect(logout).toBeFocused();
  expect(logouts).toHaveLength(0);
  expect(await page.evaluate(() => sessionStorage.getItem("shuffify:react-routine-continuation:v1"))).toBe("retained routine choices");
  await logout.click();
  await page.getByRole("button", { name: "Leave page", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
  expect(logouts).toEqual([
    { method: "POST", body: `csrf_token=${signedIn.csrf_token}` },
  ]);
  expect(state.posts).toHaveLength(0);
  expect(await page.evaluate(() => sessionStorage.getItem("shuffify:react-routine-continuation:v1"))).toBeNull();
  expect(await page.evaluate(() => sessionStorage.getItem("unrelated-test"))).toBe("keep");
});
test("authentication loss retains draft, reconnect check refreshes CSRF, and never replays failed save", async ({
  page,
}) => {
  let state: Awaited<ReturnType<typeof setup>>;
  state = await setup(page, async (route, index) => {
    if (index === 1) {
      state.setSigned(false);
      await route.fulfill({
        status: 401,
        json: error("Your session ended.", {
          error_code: "authentication_required",
        }),
      });
    } else
      await route.fulfill({
        json: {
          ...initial,
          message: "Settings saved successfully.",
          settings: { ...initial.settings, max_snapshots_per_playlist: 19 },
        },
      });
  });
  await limit(page).fill("19");
  await save(page).click();
  await expect(
    page.getByRole("heading", { name: "Sign in to continue", exact: true }),
  ).toBeVisible();
  expect(state.posts).toHaveLength(1);
  state.setSigned(true);
  state.setToken("fresh-settings-csrf");
  await page
    .getByRole("button", { name: "Check connection", exact: true })
    .click();
  await expect(limit(page)).toHaveValue("19");
  expect(state.posts).toHaveLength(1);
  await save(page).click();
  await expect(
    page
      .locator(".sh-toast")
      .getByText("Settings saved successfully.", { exact: true }),
  ).toBeVisible();
  expect(state.posts[1]?.csrf).toBe("fresh-settings-csrf");
});
test("settings load error is recoverable and does not expose an empty editable form", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  let gets = 0;
  await page.route("**/api/settings", (route) =>
    route.fulfill(
      ++gets === 1
        ? { status: 503, json: error("Settings are temporarily unavailable.") }
        : { json: initial },
    ),
  );
  await page.goto("/settings");
  await expect(
    page.getByRole("heading", { name: "Settings could not be loaded" }),
  ).toBeVisible();
  await expect(limit(page)).toHaveCount(0);
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(limit(page)).toHaveValue("10");
  expect(gets).toBe(2);
});

test("clean signout uses native POST without a confirmation dialog", async ({
  page,
}) => {
  const state = await setup(page);
  await page.evaluate(() => {
    sessionStorage.setItem("shuffify:react-routine-continuation:v1", "retained routine choices");
    sessionStorage.setItem("unrelated-test", "keep");
  });
  const calls: string[] = [];
  await page.route("**/logout", (route) => {
    calls.push(route.request().method());
    return route.fulfill({
      contentType: "text/html",
      body: '<!doctype html><html lang="en"><title>Signed out</title><h1>Signed out</h1></html>',
    });
  });
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
  expect(calls).toEqual(["POST"]);
  expect(state.posts).toHaveLength(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("shuffify:react-routine-continuation:v1"))).toBeNull();
  expect(await page.evaluate(() => sessionStorage.getItem("unrelated-test"))).toBe("keep");
});
test("repeated successful saves produce distinct accessible announcement events", async ({
  page,
}) => {
  await setup(page);
  await save(page).click();
  await expect(page.locator(".sh-toast")).toContainText(
    "Settings saved successfully.",
  );
  const live = page.locator('[aria-live="polite"] > span');
  const first = await live.elementHandle();
  await page.getByRole("button", { name: "Dismiss", exact: true }).click();
  await save(page).click();
  await expect(page.locator(".sh-toast")).toContainText(
    "Settings saved successfully.",
  );
  await expect
    .poll(async () => first?.evaluate((node) => node.isConnected))
    .toBe(false);
});
test("read rate limit waits before an explicit GET retry and does not retry automatically", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  let gets = 0;
  await page.route("**/api/settings", (route) =>
    route.fulfill(
      ++gets === 1
        ? {
            status: 429,
            headers: { "Retry-After": "1" },
            json: error("Wait before loading settings.", { retry_after: 1 }),
          }
        : { json: initial },
    ),
  );
  await page.goto("/settings");
  await expect(
    page.getByRole("heading", { name: "Settings could not be loaded" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Try again", exact: true })
    .click({ force: true });
  expect(gets).toBe(1);
  await expect(page.getByText(/Try again in/)).toHaveCount(0);
  expect(gets).toBe(1);
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(limit(page)).toHaveValue("10");
  expect(gets).toBe(2);
});

test("storage failure cannot block a clean native signout", async ({ page }) => {
  await setup(page);
  const calls: string[] = [];
  await page.route("**/logout", (route) => {
    calls.push(route.request().method());
    return route.fulfill({
      contentType: "text/html",
      body: '<!doctype html><html lang="en"><title>Signed out</title><h1>Signed out</h1></html>',
    });
  });
  await page.evaluate(() => {
    Storage.prototype.removeItem = () => { throw new DOMException("Storage is unavailable", "SecurityError"); };
  });
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
  expect(calls).toEqual(["POST"]);
});

test("disconnect blocks setup until erasure, then opens workspace BYO and Spotify consent", async ({ page }, testInfo) => {
  const posts: { action: string; csrf: string | undefined; body: unknown }[] = [];
  let account = { ...activeAccount, reconnect_ready: true };
  const staged: unknown[] = [];
  await page.route("**/api/settings", (route) => route.fulfill({ json: initial }));
  await page.route("**/api/session", (route) => route.fulfill({
    json: {
      ...signedIn,
      setup: {
        ...signedIn.setup,
        spotify_connected: account.connected,
        spotify_app: account.reconnect_ready && !account.connected ? "none" : "ok",
      },
    },
  }));
  await page.route("**/api/account/*", async (route) => {
    const action = new URL(route.request().url()).pathname.split("/").at(-1)!;
    if (action === "status") {
      await route.fulfill({ json: { success: true, ...account } });
      return;
    }
    expect(route.request().method()).toBe("POST");
    const body = route.request().postDataJSON();
    posts.push({ action, csrf: route.request().headers()["x-csrftoken"], body });
    account = action === "pause"
      ? { ...account, paused: body.paused }
      : { ...account, paused: true, connected: false, reconnect_ready: false };
    await route.fulfill({ json: { success: true } });
  });
  await page.route("**/api/workspace/spotify-app", async (route) => {
    expect(route.request().method()).toBe("PUT");
    expect(route.request().headers()["x-csrftoken"]).toBe(signedIn.csrf_token);
    staged.push(route.request().postDataJSON());
    await route.fulfill({ json: { success: true, status: "unchecked" } });
  });
  await page.route("**/spotify/connect", (route) => route.fulfill({
    contentType: "text/html",
    body: "<h1>Synthetic Spotify consent</h1>",
  }));
  await page.goto("/settings");
  await page.getByRole("button", { name: "Pause new work" }).click();
  await expect(page.getByText("New work is paused.")).toBeVisible();
  await page.getByRole("button", { name: "Resume new work" }).click();
  await expect(page.getByText("New work is enabled.")).toBeVisible();
  await page.getByRole("button", { name: "Disconnect Spotify" }).click();
  await page.getByRole("dialog", { name: "Disconnect Spotify?" })
    .getByRole("button", { name: "Disconnect Spotify", exact: true }).click();
  await expect(page.getByText(/finishes removing data/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Reconnect Spotify" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Set up Spotify" })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("pending-spotify-erasure.png") });
  account.reconnect_ready = true;
  await page.getByRole("button", { name: "Check account status" }).click();
  await expect(page.getByRole("button", { name: "Close account" })).toBeVisible();
  await page.getByRole("link", { name: "Set up Spotify" }).click();
  await expect(page).toHaveURL(/\/setup\/3$/);
  await expect(page.getByRole("heading", { name: "Connect your Spotify app" })).toBeVisible();
  await expect(page.locator("code")).toHaveText(signedIn.setup.redirect_url);
  await page.screenshot({ path: testInfo.outputPath("spotify-app-setup.png") });
  const dashboard = page.getByRole("textbox", { name: "Dashboard app URL" });
  await dashboard.fill("ab".repeat(16));
  await page.getByRole("button", { name: "Continue to Spotify" }).click();
  await expect(dashboard).toHaveValue("");
  await expect(page).toHaveURL(/\/setup\/3$/);
  expect(staged).toEqual([]);
  const dashboardUrl = `https://developer.spotify.com/dashboard/${"01".repeat(16)}`;
  await dashboard.fill(dashboardUrl);
  await page.getByRole("button", { name: "Continue to Spotify" }).click();
  await expect(page.getByRole("heading", { name: "Synthetic Spotify consent" })).toBeVisible();
  await expect(page).toHaveURL(/\/spotify\/connect$/);
  expect(staged).toEqual([{ dashboard_url: dashboardUrl }]);
  expect(posts).toEqual([
    { action: "pause", csrf: signedIn.csrf_token, body: { paused: true } },
    { action: "pause", csrf: signedIn.csrf_token, body: { paused: false } },
    { action: "disconnect", csrf: signedIn.csrf_token, body: null },
  ]);
});

test("disconnect asks first, says what it deletes, and sends nothing when canceled", async ({ page }, testInfo) => {
  const requests: string[] = [];
  await page.route("**/api/settings", (route) => route.fulfill({ json: initial }));
  await page.route("**/api/session", (route) => route.fulfill({ json: signedIn }));
  await page.route("**/api/account/disconnect", async (route) => {
    requests.push(route.request().method());
    await route.fulfill({ json: { success: true } });
  });
  await page.goto("/settings");
  await expect(page.getByText(disconnectHelp, { exact: true })).toBeVisible();
  const disconnect = page.getByRole("button", { name: "Disconnect Spotify", exact: true });
  await disconnect.click();
  const dialog = page.getByRole("dialog", { name: "Disconnect Spotify?" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAccessibleDescription(disconnectWords);
  await page.screenshot({ path: testInfo.outputPath("disconnect-dialog.png") });
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(disconnect).toBeFocused();
  expect(requests).toEqual([]);
  await disconnect.click();
  await dialog.getByRole("button", { name: "Disconnect Spotify", exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect.poll(() => requests).toEqual(["POST"]);
});

test("account closure confirms once, shows pending and allows undo before the server deadline", async ({ page }, testInfo) => {
  const requestedAt = "2026-12-01T14:15:22.625Z";
  const deadline = "2026-12-15T14:15:22.625Z";
  const requests: string[] = [];
  await page.clock.setFixedTime(new Date("2026-12-02T16:00:00Z"));
  let account: { state: string; paused: boolean; connected: boolean; reconnect_ready: boolean; requested_at: string | null; settled_at: string | null; purge_at: string | null } = { ...activeAccount };
  await page.route("**/api/settings", (route) => route.fulfill({ json: initial }));
  await page.route("**/api/session", (route) => route.fulfill({
    json: { ...signedIn, setup: { ...signedIn.setup, spotify_connected: account.connected } },
  }));
  await page.route("**/api/account/*", async (route) => {
    const action = new URL(route.request().url()).pathname.split("/").at(-1)!;
    if (action === "status") {
      await route.fulfill({ json: account });
      return;
    }
    expect(route.request().headers()["x-csrftoken"]).toBe(signedIn.csrf_token);
    expect(route.request().postData()).toBeNull();
    requests.push(action);
    account = action === "close"
      ? { ...account, state: "closing", paused: true, connected: false, reconnect_ready: false, requested_at: requestedAt }
      : { ...activeAccount, paused: true, connected: false };
    await route.fulfill({ json: account });
  });
  await page.goto("/settings");
  await page.getByRole("button", { name: "Close account", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Close your raccoon.fm account?" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAccessibleDescription(closeWords);
  await page.screenshot({ path: testInfo.outputPath("close-dialog.png") });
  expect(requests).toEqual([]);
  await dialog.getByRole("button", { name: "Close account", exact: true }).click();
  await expect(page.getByText(/Account closure is pending/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Undo account closure" })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("account-closing.png") });
  account = { ...account, state: "closed", settled_at: requestedAt, purge_at: deadline };
  await page.getByRole("button", { name: "Check account status" }).click();
  await expect(page.getByText("Your account is closed.")).toBeVisible();
  await expect(page.locator("time")).toHaveAttribute("datetime", deadline);
  await expect(page.locator("time")).toHaveText("2026-12-15 14:15:22.625 UTC");
  await page.screenshot({ path: testInfo.outputPath("account-closed.png") });
  await page.getByRole("button", { name: "Undo account closure" }).click();
  await expect(page.getByRole("link", { name: "Reconnect Spotify" })).toBeVisible();
  expect(requests).toEqual(["close", "restore"]);
});

test("a returning Google-only closed account reaches Settings without a Spotify request", async ({ page }) => {
  const deadline = "2026-12-15T14:15:22.625+00:00";
  await page.clock.setFixedTime(new Date("2026-12-02T16:00:00Z"));
  let authenticated = false;
  const productRequests: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (["/api/settings", "/api/library", "/spotify/connect"].includes(path)) {
      productRequests.push(path);
    }
  });
  await page.route("**/api/waitlist", (route) =>
    route.fulfill({ json: { open: false, success: true } }),
  );
  await page.route("**/api/session", (route) => route.fulfill({
    json: authenticated ? {
      ...signedIn,
      setup: { ...signedIn.setup, spotify_connected: false },
    } : signedOut,
  }));
  await page.route("**/login?legal_consent=*", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: '<a href="/auth/google/callback?code=synthetic">Allow synthetic Google account</a>',
    }),
  );
  await page.route("**/auth/google/callback?code=synthetic", (route) => {
    authenticated = true;
    return route.fulfill({ status: 302, headers: { Location: "/settings" } });
  });
  await page.route("**/api/account/status", (route) => route.fulfill({
    json: {
      state: "closed",
      paused: true,
      connected: false,
      reconnect_ready: false,
      requested_at: "2026-12-01T13:00:00+00:00",
      settled_at: "2026-12-01T14:15:22.625+00:00",
      purge_at: deadline,
    },
  }));
  await page.goto("/");
  await page.locator("#access").getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  await page.getByRole("checkbox", { name: /I agree/ }).check();
  await page.getByRole("button", { name: /Continue with Google/ }).click();
  await page.getByRole("link", { name: "Allow synthetic Google account" }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.locator("time")).toHaveAttribute("datetime", deadline);
  await expect(page.getByRole("button", { name: "Undo account closure" })).toBeVisible();
  await page.clock.setFixedTime(new Date(deadline));
  await page.reload();
  await expect(page.getByText("The deadline to undo closure has passed.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Undo account closure" })).toHaveCount(0);
  expect(productRequests).toEqual([]);
});

test("lost disconnect response hides connected settings until status is checked and preserves the draft", async ({ page }) => {
  let disconnects = 0;
  let failedStatusCheck = false;
  await page.route("**/api/account/status", async (route) => {
    if (disconnects > 0 && !failedStatusCheck) {
      failedStatusCheck = true;
      await route.abort("failed");
      return;
    }
    await route.fulfill({ json: activeAccount });
  });
  await page.route("**/api/account/disconnect", async (route) => {
    disconnects++;
    await route.abort("failed");
  });
  const state = await setup(page);
  await limit(page).fill("24");
  await page.getByRole("button", { name: "Disconnect Spotify", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Disconnect Spotify", exact: true }).click();

  await expect(page.getByRole("alert")).toHaveText(/change could not be confirmed/i);
  await expect(page.getByRole("link", { name: "Change Spotify app" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Pause new work" })).toHaveCount(0);
  await expect(save(page)).toHaveCount(0);
  await expect(page.locator("#max_snapshots_per_playlist")).toHaveValue("24");

  const checkStatus = page.getByRole("button", { name: "Check account status" });
  await checkStatus.click();
  await expect(page.getByRole("alert")).toHaveText("Account status could not be loaded.");
  await expect(save(page)).toHaveCount(0);
  await checkStatus.click();
  await expect(page.getByRole("link", { name: "Change Spotify app" })).toBeVisible();
  await expect(limit(page)).toHaveValue("24");
  expect(state.gets).toBe(1);
  expect(state.posts).toHaveLength(0);
  expect(disconnects).toBe(1);
});

test("checking an expired session loads the new workspace's own preferences", async ({ page }) => {
  const state = await setup(page, async (route) => {
    state.setSigned(false);
    await route.fulfill({ status: 401, json: error("Your session ended.") });
  });
  await limit(page).fill("24");
  await save(page).click();
  await expect(page.getByRole("heading", { name: "Sign in to continue" })).toBeVisible();
  await page.route("**/api/session", (route) => route.fulfill({
    json: {
      ...signedIn,
      user: { ...signedIn.user, id: "42", display_name: "Another listener" },
      workspace: { ...signedIn.workspace, id: 42 },
      csrf_token: "other-fixture-csrf",
    },
  }));
  await page.getByRole("button", { name: "Check connection" }).click();
  await expect(page.getByText("Another listener", { exact: true })).toBeVisible();
  await expect(limit(page)).toHaveValue(String(initial.settings.max_snapshots_per_playlist));
  expect(state.gets).toBe(2);
  expect(state.posts).toHaveLength(1);
});

test("a CSRF refresh across workspaces does not replay account closure", async ({ page }) => {
  const csrfTokens: (string | undefined)[] = [];
  let switched = false;
  await page.route("**/api/session", (route) => route.fulfill({
    json: switched ? {
      ...signedIn,
      user: { ...signedIn.user, id: "42", display_name: "Another listener" },
      workspace: { ...signedIn.workspace, id: 42 },
      csrf_token: "other-fixture-csrf",
    } : signedIn,
  }));
  await page.route("**/api/settings", (route) => route.fulfill({ json: initial }));
  await page.route("**/api/account/close", async (route) => {
    csrfTokens.push(route.request().headers()["x-csrftoken"]);
    switched = true;
    await route.fulfill({
      status: 400,
      json: error("The request needs a fresh session.", { error_code: "session_verification_expired" }),
    });
  });
  await page.goto("/settings");
  await page.getByRole("button", { name: "Close account", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Close account", exact: true }).click();
  await expect(page.getByText("Another listener", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Close account", exact: true })).toBeVisible();
  expect(csrfTokens).toEqual([signedIn.csrf_token]);
});

test("a Google-only owner can check a local unknown outcome without Spotify actions", async ({ page }) => {
  const productRequests: string[] = [];
  let status = "pending";
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.hostname.endsWith(".spotify.com") || url.pathname === "/api/activity" ||
        url.pathname.startsWith("/spotify/") || request.method() === "POST") {
      productRequests.push(url.pathname);
    }
  });
  await page.route("**/api/session", (route) => route.fulfill({
    json: { ...signedIn, setup: { ...signedIn.setup, spotify_connected: false } },
  }));
  await page.route("**/api/account/status", (route) => route.fulfill({
    json: { ...activeAccount, connected: false, reconnect_ready: false },
  }));
  await page.route("**/api/activity/feed", (route) => route.fulfill({
    json: { success: true, workspace_id: 1, show_spotify_history: false, grant_generation: 0, entries: [], next_cursor: null, types: [] },
  }));
  await page.route("**/api/activity/withdrawal", (route) => {
    expect(route.request().method()).toBe("GET");
    return route.fulfill({ json: { success: true, withdrawal_status: status } });
  });
  await page.goto("/settings");
  await page.getByRole("link", { name: "View withdrawal activity" }).click();
  await expect(page).toHaveURL(/\/activity$/);
  await expect(page.getByRole("heading", { name: "Checking the outcome" })).toBeVisible();
  status = "outcome_unknown";
  await page.getByRole("button", { name: "Check withdrawal status" }).click();
  await expect(page.getByRole("heading", { name: "Outcome unknown" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to Settings" })).toHaveAttribute("href", "/settings");
  expect(productRequests).toEqual([]);
});

test("operator reviews requests and queues waitlist and off-list invitations", async ({ page }) => {
  await page.route("**/api/session", route => route.fulfill({ json: signedIn }));
  let admitted = false;
  let invited = false;
  await page.route("**/api/ops/waitlist?version=2", route => route.fulfill({ json: {
    success: true, version: 2, enabled: true, next_before: null,
    entries: [
      ...(invited ? [{
        id: 18, email: "another@example.test", joined_at: null, state: "admitted", delivery: "pending", expired: false,
      }] : []),
      {
        id: 17, email: "listener@example.test", joined_at: "2026-12-05T00:00:00Z",
        state: admitted ? "admitted" : "waiting", delivery: admitted ? "pending" : null, expired: false,
      },
    ],
  } }));
  for (const path of ["17/admit", "admit"]) {
    await page.route(`**/api/ops/waitlist/${path}?version=2`, route => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers()["x-csrftoken"]).toBe(signedIn.csrf_token);
      if (path === "admit") {
        expect(route.request().postDataJSON()).toEqual({ email: "another@example.test" });
        invited = true;
      } else {
        admitted = true;
      }
      return route.fulfill({ json: { success: true, outcome: "admitted" } });
    });
  }
  await page.goto("/ops");
  await expect(page).toHaveURL(/\/ops\/waitlist$/);
  const listener = page.getByRole("listitem").filter({ hasText: "listener@example.test" });
  await expect(listener).toBeVisible();
  expect(admitted).toBe(false);
  await listener.getByRole("button", { name: "Admit", exact: true }).click();
  await expect(page.getByText("Admitted. The invitation email is queued.")).toBeVisible();
  await expect(listener.getByRole("button", { name: "Send again" })).toBeVisible();
  const form = page.getByRole("form", { name: "Admit an address" });
  await form.getByLabel("Email address").fill("another@example.test");
  await form.getByRole("button", { name: "Admit", exact: true }).click();
  const offList = page.getByRole("listitem").filter({ hasText: "another@example.test" });
  await expect(offList).toContainText("Off-list admission");
  await expect(offList.getByRole("button", { name: "Send again" })).toBeVisible();
  expect(invited).toBe(true);
});

test("operator sees an unreadable waitlist as a read failure", async ({ page }) => {
  await page.route("**/api/session", route => route.fulfill({ json: signedIn }));
  await page.route("**/api/ops/waitlist?version=2", route => route.fulfill({ json: { success: true, entries: [] } }));
  await page.goto("/ops/waitlist");
  await expect(page.getByRole("alert")).toContainText("The waitlist could not be loaded.");
  await expect(page.getByText("No requests or invitations")).toHaveCount(0);
});


test("operator can use existing waitlist actions while the previous API is serving", async ({ page }) => {
  await page.route("**/api/session", route => route.fulfill({ json: signedIn }));
  let admitted = false;
  await page.route("**/api/ops/waitlist?version=2", route => route.fulfill({ json: {
    success: true, enabled: true, next_before: null,
    entries: [
      { id: 17, email: "previous@example.test", state: admitted ? "active" : "waiting", delivery: admitted ? "pending" : null },
      { id: 16, email: "joined@example.test", state: "redeemed", delivery: "sent" },
    ],
  } }));
  await page.route("**/api/ops/waitlist/17/admit", route => {
    expect(route.request().headers()["x-csrftoken"]).toBe(signedIn.csrf_token);
    admitted = true;
    return route.fulfill({ json: { success: true } });
  });
  await page.goto("/ops/waitlist");
  await expect(page.getByText("Admission by address is unavailable during the update.")).toBeVisible();
  await expect(page.getByRole("form", { name: "Admit an address" })).toHaveCount(0);
  const previous = page.getByRole("listitem").filter({ hasText: "previous@example.test" });
  const joined = page.getByRole("listitem").filter({ hasText: "joined@example.test" });
  await expect(joined).toContainText("Signed up");
  await expect(joined.getByRole("button")).toHaveCount(0);
  await previous.getByRole("button", { name: "Admit", exact: true }).click();
  await expect(page.getByText("The invitation email is queued.")).toBeVisible();
  await expect(previous.getByRole("button", { name: "Send again" })).toBeVisible();
});

test("operator confirms a previous API write after reading the current waitlist API", async ({ page }) => {
  await page.route("**/api/session", route => route.fulfill({ json: signedIn }));
  await page.route("**/api/ops/waitlist?version=2", route => route.fulfill({ json: {
    success: true, version: 2, enabled: true, next_before: null,
    entries: [{
      id: 18, email: "listener@example.test", joined_at: "2026-12-05T00:00:00Z",
      state: "waiting", delivery: null, expired: false,
    }],
  } }));
  await page.route("**/api/ops/waitlist/18/admit?version=2", route => route.fulfill({ json: { success: true } }));
  await page.goto("/ops/waitlist");
  const row = page.getByRole("listitem").filter({ hasText: "listener@example.test" });
  await row.getByRole("button", { name: "Admit", exact: true }).click();
  await expect(page.getByText("The invitation email is queued.")).toBeVisible();
});

test("Activity settings confirm a link only after the owner acts and save each type separately", async ({ page }) => {
  const token = "a".repeat(43);
  const writes: Record<string, unknown>[] = [];
  const context = { ...signedIn, activity_email_settings_enabled: true };
  let state = {
    workspace_id: context.workspace.id, available: true, recipient: "owner@example.invalid",
    alternate: false, pending: "next@example.invalid" as string | null,
    types: [{ value: "routine_partial", label: "Routine partly completed", enabled: false }],
  };
  await page.route("**/api/session", route => route.fulfill({ json: context }));
  await page.route("**/api/settings", route => route.fulfill({ json: initial }));
  await page.route("**/api/activity/email", async route => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      expect(route.request().headers()["x-csrftoken"]).toBe(context.csrf_token);
      writes.push(body);
      if (body.action === "confirm") state = { ...state, recipient: state.pending!, alternate: true, pending: null };
      else if (body.action === "preference") state = { ...state, types: [{ ...state.types[0]!, enabled: body.enabled }] };
    }
    await route.fulfill({ json: state });
  });
  await page.goto("/settings#verify-activity-email=" + token);
  await expect(page.getByLabel("Verification code")).toHaveValue(token);
  expect(new URL(page.url()).hash).toBe("");
  expect(writes).toEqual([]);
  await page.getByRole("button", { name: "Confirm address" }).click();
  await expect(page.getByText(/Verified alternate address/)).toContainText("next@example.invalid");
  await page.getByText("Activity types (0 selected)").click();
  await page.getByRole("checkbox", { name: "Routine partly completed" }).click();
  await expect(page.getByRole("checkbox", { name: "Routine partly completed" })).toBeChecked();
  expect(writes).toEqual([
    { workspace_id: context.workspace.id, action: "confirm", token },
    { workspace_id: context.workspace.id, action: "preference", type: "routine_partial", enabled: true },
  ]);
});

test("Activity email lets a signed-out owner sign in and paste the verification code in Settings", async ({ page }) => {
  const token = "b".repeat(43);
  const recipient = "next@example.invalid";
  const session = { ...signedIn, activity_email_settings_enabled: true };
  let authenticated = false;
  let confirmed = false;
  await page.route("**/api/session", route => route.fulfill({ json: authenticated ? session : signedOut }));
  await page.route("**/api/settings", route => route.fulfill({ json: initial }));
  await page.route("**/login?*", route => {
    expect(route.request().url()).not.toContain(token);
    authenticated = true;
    return route.fulfill({ contentType: "text/html", body: '<a href="/settings">Open Settings</a>' });
  });
  await page.route("**/api/activity/email", route => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({ workspace_id: session.workspace.id, action: "confirm", token });
      confirmed = true;
    }
    return route.fulfill({ json: {
      workspace_id: session.workspace.id, available: true, recipient: confirmed ? recipient : null,
      alternate: confirmed, pending: confirmed ? null : recipient, types: [],
    } });
  });

  await page.goto("/settings#verify-activity-email=" + token);
  await page.locator("#reconnect-consent").check();
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page.getByRole("link", { name: "Open Settings" }).click();
  const code = page.getByLabel("Verification code");
  await expect(code).toHaveValue("");
  expect(confirmed).toBe(false);
  await code.fill(token);
  await page.getByRole("button", { name: "Confirm address" }).click();
  await expect(page.getByText(/Verified alternate address/)).toContainText(recipient);
});
