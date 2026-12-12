import { expect, test, type Page, type Route } from "@playwright/test";
import session from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import { createLibraryFixtures } from "../../src/fixtures/library";
import { createRoutinesFixtures } from "../../src/fixtures/routines";

const eligibility = "/api/routines/starter/eligibility?surface=routines";
const visit = "/api/routines/starter/visit";
const offerName = "Schedule your first shuffle";
const expired = {
  success: false,
  category: "error",
  error_code: "starter_ineligible",
  message: "Starter eligibility changed or expired. Check eligibility again.",
};

async function mockStarter(
  page: Page,
  handlers: { eligibility?: (route: Route) => Promise<void>; visit: (route: Route) => Promise<void> },
  enabled = true,
  returning = false,
) {
  const backend = createRoutinesFixtures(returning ? "starter-proof" : "starter-journey");
  const library = createLibraryFixtures(returning ? "library" : "starter-journey");
  await page.route("**/api/**", async (route) => {
    const { pathname, search } = new URL(route.request().url());
    const path = pathname + search;
    if (pathname === "/api/session") return route.fulfill({
      json: { ...session, setup: { ...session.setup, routine_starter_enabled: enabled } },
    });
    if (!enabled && pathname === "/api/routines/starter/session") {
      return route.fulfill({ json: {
        success: true, scope: "b".repeat(64), available: false, unavailable_reason: "scheduler_paused",
      } });
    }
    if (path === eligibility && handlers.eligibility) return handlers.eligibility(route);
    if (path === visit) return handlers.visit(route);
    const method = route.request().method();
    const response = await backend(path, method) ?? await library(path, method);
    if (!response) return route.abort();
    return route.fulfill({ status: response.status, json: await response.json() });
  });
}

test("paused setup stays visible on both surfaces and explains the pause without reading eligibility", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/routines/starter/eligibility") {
      requests.push(request.url());
    }
  });
  await mockStarter(page, { visit: (route) => route.abort() }, false);
  await page.goto("/library");
  const setup = page.getByRole("link", { name: "Schedule a shuffle · Setup paused", exact: true });
  await expect(setup).toBeVisible();
  await page.goto("/routines");
  await expect(setup).toBeVisible();
  await expect(page.getByRole("link", { name: offerName, exact: true })).toHaveCount(0);
  await setup.click();
  await expect(page.getByText("Scheduling is paused for everyone.")).toBeVisible();
  expect(requests).toEqual([]);
});

test("returning users can open starter setup from Library and an existing Routines list", async ({ page }) => {
  await mockStarter(page, { visit: (route) => route.abort() }, true, true);
  const setup = page.getByRole("link", { name: "Schedule a shuffle", exact: true });
  await page.goto("/library");
  await expect(page.getByText(/Welcome back/)).toBeVisible();
  await expect(setup).toHaveAttribute("href", "/routines/starter");
  await page.goto("/routines");
  await expect(page.getByRole("region", { name: "Create a routine" }).locator(setup)).toBeVisible();
  await setup.click();
  await expect(page).toHaveURL(/\/routines\/starter$/u);
  await expect(page.getByRole("heading", { name: "Set up a shuffle routine" })).toBeVisible();
});

test("enabled starter routines explain why their runs are paused", async ({ page }) => {
  await mockStarter(page, { visit: (route) => route.abort() }, false, true);
  await page.goto("/routines");
  await expect(page.locator(".sh-routine-card").filter({ hasText: "Routine #1" })
    .getByText("Scheduled shuffle runs are paused for everyone.")).toBeVisible();
});

test("a first visit can finish after a full page navigation", async ({ page }) => {
  let start = () => {};
  let release = () => {};
  const started = new Promise<void>((resolve) => { start = resolve; });
  const respond = new Promise<void>((resolve) => { release = resolve; });
  await mockStarter(page, {
    visit: async (route) => {
      start();
      await respond;
      await route.fulfill({
        json: { success: true, surface: "library", eligible_at: new Date().toISOString() },
      });
    },
  });
  const saved = page.waitForResponse((reply) => new URL(reply.url()).pathname === visit);
  try {
    await page.goto("/library");
    await started;
    await page.goto("/");
  } finally {
    release();
  }
  expect((await saved).ok()).toBe(true);
});

for (const outcome of ["accepted", "unavailable", "rejected"] as const) {
  test(`an expired offscreen offer refreshes once when exposed (${outcome})`, async ({ page }) => {
    await page.route("**/assets/*.css", async (route) => {
      const original = await route.fetch();
      await route.fulfill({
        response: original,
        body: `${await original.text()}\na[href="/routines/starter?from=routines"] { display: inline-flex; margin-top: 200vh; }`,
      });
    });

    let now = 1_800_000_000;
    const issued: { issued_at: number; signature: string }[] = [];
    const visits: unknown[] = [];
    await mockStarter(page, {
      eligibility: (route) => {
        const assertion = { issued_at: now, signature: String(issued.length + 1).repeat(64) };
        issued.push(assertion);
        return route.fulfill({ json: issued.length > 1 && outcome === "unavailable"
          ? { success: true, status: "no_candidate" }
          : {
            success: true, status: "eligible", assertion, scope: "b".repeat(64),
            playlists: [{ id: "target1", name: "Evening collection" }],
          } });
      },
      visit: (route) => {
        const body = route.request().postDataJSON();
        visits.push(body);
        const assertion = issued.find((item) => item.signature === body.assertion?.signature);
        if (!assertion || now - assertion.issued_at > 300 || outcome === "rejected") {
          return route.fulfill({ status: 409, json: expired });
        }
        return route.fulfill({ json: { success: true, surface: body.surface, eligible_at: new Date(now * 1000).toISOString() } });
      },
    });
    await page.goto("/routines");
    const offer = page.getByRole("link", { name: offerName, exact: true });
    await expect(offer).toBeVisible();
    await expect(offer).not.toBeInViewport();
    expect(issued).toHaveLength(1);
    expect(visits).toEqual([]);
    now += 301;

    const first = page.waitForResponse((response) => new URL(response.url()).pathname === visit);
    const refreshed = outcome === "unavailable" ? undefined : page.waitForResponse((response) =>
      new URL(response.url()).pathname === visit &&
      response.request().postDataJSON().assertion?.signature === "2".repeat(64),
    );
    await offer.scrollIntoViewIfNeeded();
    expect((await first).status()).toBe(409);
    if (refreshed) {
      const response = await refreshed;
      expect(response.status()).toBe(outcome === "accepted" ? 200 : 409);
      expect((await response.json()).success).toBe(outcome === "accepted");
    } else {
      await expect(offer).toHaveCount(0);
    }
    expect(issued).toHaveLength(2);
    expect(visits).toEqual(issued.slice(0, outcome === "unavailable" ? 1 : 2)
      .map((assertion) => ({ surface: "routines", assertion })));
  });
}

test("click records a visible offer and retries a transient visit after navigation", async ({ page }) => {
  await page.addInitScript(() => {
    const observe = IntersectionObserver.prototype.observe;
    IntersectionObserver.prototype.observe = function (target) {
      // Let the click report first, as when the observer has yet to deliver its callback.
      if (target.getAttribute("href") !== "/routines/starter?from=routines") observe.call(this, target);
    };
  });
  let releaseFirstReply = () => {};
  const firstReply = new Promise<void>((resolve) => { releaseFirstReply = resolve; });
  const visits: unknown[] = [];
  await mockStarter(page, {
    visit: async (route) => {
      const body = route.request().postDataJSON();
      visits.push(body);
      if (visits.length === 1) {
        await firstReply;
        return route.fulfill({ status: 503, json: {
          success: false, category: "error", error_code: "workspace_busy", message: "Try again.",
        } });
      }
      return route.fulfill({ json: { success: true, surface: body.surface, eligible_at: new Date().toISOString() } });
    },
  });
  await page.goto("/routines");
  const accepted = page.waitForResponse((response) =>
    new URL(response.url()).pathname === visit && response.status() === 200,
  );
  try {
    await page.getByRole("link", { name: offerName, exact: true }).click();
    await expect(page).toHaveURL(/\/routines\/starter\?from=routines$/u);
  } finally {
    releaseFirstReply();
  }
  expect((await (await accepted).json()).success).toBe(true);
  expect(visits).toHaveLength(2);
  expect(visits[1]).toEqual(visits[0]);
});

for (const sameLogin of [true, false]) {
  test(`an expired reply after following the offer refreshes only for the original login (${sameLogin})`, async ({ page }) => {
    let releaseFirstReply = () => {};
    const firstReply = new Promise<void>((resolve) => { releaseFirstReply = resolve; });
    const visits: Array<{ assertion: { signature: string } }> = [];
    let reads = 0;
    await mockStarter(page, {
      eligibility: (route) => {
        reads += 1;
        return route.fulfill({ json: {
          success: true, status: "eligible",
          scope: (reads === 1 || sameLogin ? "b" : "c").repeat(64),
          assertion: { issued_at: 1_800_000_000, signature: String(reads).repeat(64) },
          playlists: [{ id: "target1", name: "Evening collection" }],
        } });
      },
      visit: async (route) => {
        visits.push(route.request().postDataJSON());
        if (visits.length === 1) {
          await firstReply;
          return route.fulfill({ status: 409, json: expired });
        }
        return route.fulfill({ json: { success: true, surface: "routines", eligible_at: new Date().toISOString() } });
      },
    });
    await page.goto("/routines");
    const refreshed = page.waitForResponse((response) => new URL(response.url()).pathname +
      new URL(response.url()).search === eligibility && reads === 2);
    const accepted = sameLogin ? page.waitForResponse((response) =>
      new URL(response.url()).pathname === visit && response.status() === 200) : undefined;
    try {
      await page.getByRole("link", { name: offerName, exact: true }).click();
      await expect(page).toHaveURL(/\/routines\/starter\?from=routines$/u);
    } finally {
      releaseFirstReply();
    }
    await refreshed;
    if (accepted) await accepted;
    else await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    expect(visits.map((attempt) => attempt.assertion.signature)).toEqual(
      sameLogin ? ["1".repeat(64), "2".repeat(64)] : ["1".repeat(64)],
    );
  });
}
