import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import {
  clientId,
  expectRouted,
  expectSetupShell,
  expectSound,
  keepScreen,
} from "./support";

const steps = [
  ["/setup/1", "Create a Spotify app", "Create an app"],
  ["/setup/2", "Tell Spotify where to send you back", "Redirect URL"],
  ["/setup/3", "Paste your app's client ID", "Client ID"],
  ["/setup/4", "Connect your Spotify account", "Connect"],
] as const;
const problem = "Uh oh, Spotify stopped accepting your app";
const path = (page: Page) => new URL(page.url()).pathname;

test("each setup step renders at its own URL in the setup shell", async ({ page }) => {
  const apiRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) apiRequests.push(request.url());
  });
  for (const [url, heading, current] of steps) {
    await page.goto(`${url}?scenario=setup-none`);
    await expectRouted(page, heading);
    await expect(page.locator('[aria-current="step"]')).toHaveText(current);
    await expect(page.getByRole("list", { name: "Setup steps" }).getByRole("listitem")).toHaveCount(4);
    await expectSetupShell(page, "Alice");
    await expectSound(page);
    await keepScreen(page, `step-${url.at(-1)}`);
  }
  expect(apiRequests).toEqual([]);
});

// One test per row of the routing table: an app route, /setup, a step, /setup/problem and /.
const rows = [
  ["setup-none", "/setup/1", "/setup/1", "render", "/setup/1", "/setup/1"],
  ["setup-unchecked", "/setup/4", "/setup/4", "render", "/setup/4", "/setup/4"],
  ["setup-replacing", "/setup/4", "/setup/4", "render", "/setup/4", "/setup/4"],
  ["setup-broken-app-rejected", "/setup/problem", "/setup/problem", "render", "render", "/setup/problem"],
  ["setup-ok", "render", "/library", "/library", "/library", "/library"],
] as const;
for (const [scenario, app, index, step, problemPage, landing] of rows) {
  test(`the ${scenario} session lands where the routing table says`, async ({ page }) => {
    for (const [from, expected] of [
      ["/settings", app],
      ["/setup", index],
      ["/setup/2", step],
      ["/setup/problem", problemPage],
      ["/", landing],
      ["/setup/nine", index],
    ] as const) {
      await page.goto(`${from}?scenario=${scenario}`);
      if (expected === "render") {
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
        expect(path(page), from).toBe(from);
      } else {
        await expect(page).toHaveURL((url) => url.pathname === expected);
        if (expected.startsWith("/setup/"))
          await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
      }
    }
  });
}

test("a signed-out person gets the sign-in panel on every guarded page, and the landing at /", async ({ page }) => {
  for (const from of ["/settings", "/setup", "/setup/2", "/setup/problem"]) {
    await page.goto(`${from}?scenario=signed-out`);
    await expect(page.getByRole("heading", { level: 1, name: "Connect to Spotify" })).toBeVisible();
    expect(path(page), from).toBe(from);
  }
  await page.goto("/?scenario=signed-out");
  await expect(page.getByRole("heading", { level: 1, name: /Evolve your/u })).toBeVisible();
  expect(path(page)).toBe("/");
});

test("a redirect replaces the page it came from, so Back skips it", async ({ page }) => {
  await page.goto("/setup/2?scenario=setup-none");
  await expectRouted(page, steps[1][1]);
  await page.goto("/settings?scenario=setup-none");
  await expect(page).toHaveURL((url) => url.pathname === "/setup/1");
  await page.goBack();
  await expect(page).toHaveURL((url) => url.pathname === "/setup/2");
});

test("Continue and Back move between the steps as history entries", async ({ page }) => {
  await page.goto("/setup/1?scenario=setup-none");
  await page.getByRole("link", { name: "Continue", exact: true }).click();
  await expectRouted(page, steps[1][1]);
  await page.goBack();
  await expectRouted(page, steps[0][1]);
});

test("the setup shell names the signed-in person, or says how they signed in", async ({ page }) => {
  await page.goto("/setup/3?scenario=setup-unnamed");
  await expectSetupShell(page, "Signed in with Google");
  await expect(page.locator(".sh-spotify-setup-identity p")).toHaveText("Signed in with Google. Not you?");
  await page.goto("/setup/3?scenario=setup-none");
  await expect(page.locator(".sh-spotify-setup-identity p")).toHaveText("Signed in as Alice. Not you?");
  await page.goto("/setup/4?scenario=setup-unchecked");
  await expect(page.locator(".sh-spotify-setup-identity p")).toHaveText("Signed in as Alice. Not you?");
  expect(await page.getByRole("heading", { level: 1 }).textContent()).not.toContain("Alice");
});

test("Log out is on every setup page and posts the session's CSRF token", async ({ page }) => {
  const logouts: (string | null)[] = [];
  await page.route("**/logout", (route) => {
    logouts.push(route.request().postData());
    return route.fulfill({
      contentType: "text/html",
      body: '<!doctype html><html lang="en"><title>Signed out</title><h1>Signed out</h1></html>',
    });
  });
  const pages = [
    ...steps.map(([url]) => `${url}?scenario=setup-unchecked`),
    "/setup/problem?scenario=setup-broken-access-revoked",
  ];
  for (const url of pages) {
    await page.goto(url);
    await page.evaluate(() =>
      sessionStorage.setItem("shuffify:react-routine-continuation:v1", "retained"),
    );
    await page
      .locator(".sh-spotify-setup-account")
      .getByRole("button", { name: "Log out", exact: true })
      .click();
    await expect(page.getByRole("heading", { name: "Signed out" })).toBeVisible();
    expect(
      await page.evaluate(() => sessionStorage.getItem("shuffify:react-routine-continuation:v1")),
    ).toBeNull();
  }
  expect(logouts).toEqual(pages.map(() => "csrf_token=fixture-only-csrf-token"));
});

test("step 1 states the Premium rule and offers a new app or an existing one", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/setup/1?scenario=setup-none");
  await expect(page.getByText("You need Spotify Premium.")).toBeVisible();
  await expect(page.getByText(/allows one app per person/u)).toBeVisible();
  const dashboard = page.getByRole("link", { name: "Open Spotify's dashboard (opens in a new tab)" });
  await expect(dashboard).toHaveAttribute("href", "https://developer.spotify.com/dashboard");
  await expect(dashboard).toHaveAttribute("target", "_blank");
  await expect(dashboard).toHaveAttribute("rel", "noopener noreferrer");
  await page.getByRole("button", { name: "Copy the app name" }).click();
  await expect(page.locator('[aria-live="polite"]')).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Raccoon");
  await page.getByRole("link", { name: "I already have a Spotify app" }).click();
  await expectRouted(page, steps[1][1]);
});

test("copying says how to copy by hand when the browser refuses", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: () => Promise.reject(new Error("refused")) },
    });
  });
  await page.goto("/setup/2?scenario=setup-none");
  await page.getByRole("button", { name: "Copy the redirect URL" }).click();
  await expect(page.getByRole("alert")).toHaveText(
    "Copying didn't work. Select the text and copy it yourself.",
  );
});

test("step 2 shows the whole redirect URL, the allow-list, and gates Continue on both", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/setup/2?scenario=setup-none");
  const url = page.locator("#redirect-url");
  await expect(url).toHaveText("https://app.example.invalid/spotify/callback");
  expect(
    await url.evaluate((element) => {
      const box = element.getBoundingClientRect();
      return element.scrollWidth <= element.clientWidth && box.left >= 0 && box.right <= innerWidth;
    }),
  ).toBe(true);
  await page.getByRole("button", { name: "Copy the redirect URL" }).click();
  await expect(page.locator('[aria-live="polite"]')).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "https://app.example.invalid/spotify/callback",
  );
  await expect(page.getByText(/INVALID_CLIENT: Invalid redirect URI/u)).toBeVisible();
  const allow = page.locator("#allow-list");
  await expect(allow).toContainText("Under User Management, add the name and email of the Spotify account you'll connect.");
  await expect(allow).toContainText("An app allows five accounts.");
  await expect(allow).toContainText("step 4");
  await expect(allow.getByRole("link", { name: "Open your account overview (opens in a new tab)" })).toHaveAttribute(
    "href",
    "https://www.spotify.com/account/overview/",
  );
  const next = page.getByRole("button", { name: "Continue", exact: true });
  await expect(next).toBeDisabled();
  await page.getByRole("checkbox", { name: "I've done both" }).check();
  await expect(next).toBeEnabled();
  await keepScreen(page, "step-2-confirmed");
  await next.click();
  await expectRouted(page, steps[2][1]);
});

test("step 3 checks the client ID on paste, blur and submit, announcing the error once", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  // Document loads only: frame navigations also fire for same-document history updates.
  const navigations: string[] = [];
  page.on("request", (request) => {
    if (request.isNavigationRequest()) navigations.push(request.url());
  });
  await page.goto("/setup/3?scenario=setup-none");
  const field = page.getByRole("textbox", { name: "Client ID" });
  await expect(field).not.toHaveAttribute("name");
  await expect(page.locator("input[type=password]")).toHaveCount(0);
  const error = "A client ID is 32 characters: the digits 0 to 9 and the letters a to f.";
  await field.pressSequentially("not a client");
  await expect(page.locator("#client-id-error")).toHaveCount(0);
  await field.fill("");
  await page.evaluate(() => {
    const region = document.querySelector('[aria-live="assertive"]')!;
    (window as unknown as { announcements: string[] }).announcements = [];
    new MutationObserver(() =>
      (window as unknown as { announcements: string[] }).announcements.push(region.textContent ?? ""),
    ).observe(region, { childList: true, subtree: true, characterData: true });
  });
  await page.evaluate(() => navigator.clipboard.writeText("not a client id"));
  await field.focus();
  await page.keyboard.press("ControlOrMeta+V");
  await expect(field).toHaveValue("not a client id");
  await expect(page.locator("#client-id-error")).toHaveText(error);
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(page.locator('[aria-live="assertive"]')).toHaveText(error);
  await field.blur();
  await page.getByRole("button", { name: "Save client ID" }).click();
  await expect(field).toBeFocused();
  expect(await page.evaluate(() => (window as unknown as { announcements: string[] }).announcements)).toEqual([error]);
  await field.fill(clientId);
  await field.blur();
  await expect(page.locator("#client-id-error")).toHaveCount(0);
  await field.fill("0123");
  await expect(page.locator("#client-id-error")).toHaveCount(0);
  await field.press("Enter");
  await expect(page.locator("#client-id-error")).toHaveText(error);
  await keepScreen(page, "step-3-format-error");
  expect(navigations).toHaveLength(1);
});

test("step 3 saves the client ID and continues to connecting", async ({ page }) => {
  await page.goto("/setup/3?scenario=setup-none");
  await expect(page.getByRole("link", { name: "Continue", exact: true })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Client ID" }).fill(clientId);
  await page.getByRole("button", { name: "Save client ID" }).click();
  await expect(page.getByRole("status")).toContainText("Client ID saved. Connecting is what checks it.");
  await expect(page.getByText(/INVALID_CLIENT: Invalid client/u).first()).toBeVisible();
  await keepScreen(page, "step-3-saved");
  await page.getByRole("link", { name: "Continue", exact: true }).click();
  await expectRouted(page, steps[3][1]);
});

for (const [scenario, text, serverText, link] of [
  ["setup-save-invalid", "A client ID is 32 characters: the digits 0 to 9 and the letters a to f.", "That isn't a client ID.", null],
  ["setup-save-in-use", "This app is already used by another workspace.", "This app belongs to another workspace.", "step 1"],
  ["setup-save-rate-limit", "Too many saves in a minute.", "Wait before saving again.", null],
  ["setup-save-unavailable", "Raccoon couldn't save the client ID just now.", "Saving is unavailable.", null],
] as const) {
  test(`step 3 words the ${scenario} answer itself`, async ({ page }) => {
    await page.goto(`/setup/3?scenario=${scenario}`);
    await page.getByRole("textbox", { name: "Client ID" }).fill(clientId);
    await page.getByRole("button", { name: "Save client ID" }).click();
    await expect(page.getByText(text).first()).toBeVisible();
    await expect(page.getByText(serverText)).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Continue", exact: true })).toHaveCount(0);
    await page.reload();
    await expect(page.getByText(text)).toHaveCount(0);
    if (link) {
      await page.getByRole("textbox", { name: "Client ID" }).fill(clientId);
      await page.getByRole("button", { name: "Save client ID" }).click();
      await page.getByRole("alert").getByRole("link", { name: link }).click();
      await expectRouted(page, steps[0][1]);
    }
  });
}

test("step 4 connects in the same tab and quotes both of Spotify's dead ends with their fixes", async ({ page }) => {
  await page.goto("/setup/4?scenario=setup-unchecked");
  const form = page.locator('form[action="/spotify/connect"]');
  await expect(form).toHaveAttribute("method", "get");
  await expect(form).not.toHaveAttribute("target");
  await expect(form.getByRole("button", { name: "Connect Spotify" })).toBeVisible();
  const deadEnds = page.locator(".sh-spotify-setup-dead-ends");
  await expect(deadEnds).toContainText("“INVALID_CLIENT: Invalid redirect URI”");
  await expect(deadEnds).toContainText("“INVALID_CLIENT: Invalid client”");
  await expect(page.getByText(/Both of Spotify's error pages begin “INVALID_CLIENT”/u)).toBeVisible();
  await expect(page.getByText(/use your browser's Back button/u)).toBeVisible();
  await deadEnds.getByRole("link", { name: "step 2" }).click();
  await expectRouted(page, steps[1][1]);
  await page.goBack();
  await deadEnds.getByRole("link", { name: "step 3" }).click();
  await expectRouted(page, steps[2][1]);
  await page.goBack();
  await page.getByRole("link", { name: "Change the client ID (step 3)" }).click();
  await expectRouted(page, steps[2][1]);
});

const notices = [
  ["access-denied", "You cancelled before Spotify finished connecting.", []],
  ["invalid-state", "That connect attempt expired.", []],
  ["missing-code", "Spotify didn't finish connecting.", []],
  ["oauth-failed", "Spotify didn't finish connecting.", []],
  ["spotify-user-not-allowed", "This Spotify account isn't allowed on your app.", [["step 2", "/setup/2"]]],
  ["spotify-app-rejected", "Spotify didn't recognise this app.", [["step 3", "/setup/3"], ["step 1", "/setup/1"]]],
  ["wrong-spotify-account", "This isn't the Spotify account this workspace started with.", []],
  ["spotify-account-in-use-elsewhere", "This Spotify account is already connected to another workspace.", []],
  ["spotify-error", "Spotify returned an error before connecting.", []],
  ["authentication-failed", "Raccoon couldn't finish connecting.", []],
] as const;
for (const [code, text, links] of notices) {
  test(`the ${code} connect notice shows inline on step 4 and survives a reload`, async ({ page }) => {
    await page.goto(`/setup/4?scenario=setup-notice-${code}`);
    const alert = page.getByRole("alert");
    await expect(alert).toContainText(text);
    await page.reload();
    await expect(page.getByRole("alert")).toContainText(text);
    for (const [name, target] of links) {
      await page.getByRole("alert").getByRole("link", { name }).click();
      await expect(page).toHaveURL((url) => url.pathname === target);
      await page.goBack();
    }
  });
}

test("the wrong-account notice names the bound account, or the first one without a name", async ({ page }) => {
  await page.goto("/setup/4?scenario=setup-notice-wrong-spotify-account");
  await expect(page.getByRole("alert")).toContainText("Connect Alice's Spotify to keep your routines and history.");
  await expect(page.getByRole("alert")).toContainText("Switching to a different account isn't available yet.");
  await page.goto("/setup/4?scenario=setup-notice-wrong-spotify-account-unnamed");
  await expect(page.getByRole("alert")).toContainText("Connect the account you first connected to keep your routines and history.");
  await keepScreen(page, "step-4-notice");
});

test("the allow-list notice links to step 2's allow-list panel", async ({ page }) => {
  await page.goto("/setup/4?scenario=setup-notice-spotify-user-not-allowed");
  await page.getByRole("alert").getByRole("link", { name: "step 2" }).click();
  await expect(page).toHaveURL((url) => url.pathname === "/setup/2" && url.hash === "#allow-list");
  await expect(page.locator("#allow-list")).toBeFocused();
});

const reasons = [
  ["app-rejected", "Spotify no longer recognises your app", "Create a new Spotify app", false],
  ["access-revoked", "Spotify access was removed", "Connect Spotify again", true],
  ["user-not-allowed", "Your account isn't on your app's list", "Add your account to your app", true],
] as const;
for (const [reason, badge, fix, connects] of reasons) {
  test(`the problem page gives the ${reason} fix and its paused count`, async ({ page }) => {
    await page.goto(`/setup/problem?scenario=setup-broken-${reason}`);
    await expectRouted(page, problem);
    await expect(page.getByText(badge)).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: fix })).toBeVisible();
    await expect(page.getByText("Nothing will run on your playlists until this is fixed.", { exact: false })).toBeVisible();
    await expect(page.getByText(/nothing has been changed/iu)).toHaveCount(0);
    await expect(page.getByText(/schedules? (is|are) paused/u)).toHaveCount(0);
    await expect(page.locator('form[action="/spotify/connect"]')).toHaveCount(connects ? 1 : 0);
    await expect(page.getByRole("link", { name: "Use a different app" })).toBeVisible();
    await expectSetupShell(page, "Alice");
    await expectSound(page);
    await page.goto(`/setup/problem?scenario=setup-broken-${reason}-paused`);
    await expect(page.getByRole("status")).toContainText(/^\d+ schedules? (is|are) paused/u);
    await keepScreen(page, `problem-${reason}`);
  });

  test(`a ${reason} workspace starts setup again and saves a new client ID`, async ({ page }) => {
    await page.goto(`/setup/problem?scenario=setup-broken-${reason}`);
    await page.getByRole("link", { name: "Start setup again" }).click();
    await expectRouted(page, steps[0][1]);
    await page.getByRole("link", { name: "Continue", exact: true }).click();
    await page.getByRole("checkbox", { name: "I've done both" }).check();
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await expectRouted(page, steps[2][1]);
    await page.getByRole("textbox", { name: "Client ID" }).fill(clientId);
    await page.getByRole("button", { name: "Save client ID" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Client ID saved." })).toBeVisible();
    await page.getByRole("link", { name: "Continue", exact: true }).click();
    await expectRouted(page, steps[3][1]);
    // The save moved the workspace from broken to unchecked: /setup now resumes at step 4.
    await page.evaluate(() => {
      history.pushState(null, "", "/setup");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await expect(page).toHaveURL((url) => url.pathname === "/setup/4");
  });
}

test("the banner counts schedules, singular and plural, and shows on every setup page while paused", async ({ page }) => {
  await page.goto("/setup/problem?scenario=setup-broken-access-revoked-paused");
  await expect(page.getByRole("status")).toContainText("1 schedule is paused");
  for (const [url] of steps) {
    await page.goto(`${url}?scenario=setup-replacing`);
    await expect(page.getByRole("status")).toContainText("3 schedules are paused");
  }
  await page.goto("/setup/1?scenario=setup-none");
  await expect(page.getByText(/schedules? (is|are) paused/u)).toHaveCount(0);
});

test("a connect notice shows inline on the problem page and survives a reload", async ({ page }) => {
  await page.goto("/setup/problem?scenario=setup-problem-notice");
  await expect(page.getByRole("alert")).toContainText("This Spotify account isn't allowed on your app.");
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("This Spotify account isn't allowed on your app.");
  await keepScreen(page, "problem-notice");
});

test("no setup page asks for the client secret, and only step 3 mentions it", async ({ page }) => {
  for (const url of [...steps.map(([step]) => step), "/setup/problem"]) {
    const scenario = url === "/setup/problem" ? "setup-broken-app-rejected" : "setup-none";
    await page.goto(`${url}?scenario=${scenario}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator("input[type=password]")).toHaveCount(0);
    expect(
      await page.locator("main input:not([type=hidden])").evaluateAll((inputs) =>
        inputs.map((input) => (input as HTMLInputElement).id || (input as HTMLInputElement).type),
      ),
    ).toEqual(url === "/setup/3" ? ["client-id"] : url === "/setup/2" ? ["checkbox"] : []);
    const mentions = (await page.locator("main").innerText()).match(/secret/giu) ?? [];
    if (url === "/setup/3") expect(mentions.length).toBeGreaterThan(0);
    else expect(mentions, url).toEqual([]);
  }
});
