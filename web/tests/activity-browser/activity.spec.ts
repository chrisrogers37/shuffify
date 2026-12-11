import { test, expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { fixtureEntries, fixtureFeed } from "../../src/fixtures/activity-feed";
import { parseActivityContext } from "../../src/pages/activity/model";
import type { FeedEntry } from "../../src/api/contracts";
import initial from "../../fixtures/activity/initial.json" with { type: "json" };
import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import signedOut from "../../fixtures/valid/session-signed-out.json" with { type: "json" };
const error = (message: string, extra: object = {}) => ({
  success: false,
  error_code: "activity_error",
  category: "error",
  message,
  ...extra,
});
async function setup(page: Page, value: unknown = initial, hash = "") {
  const context = parseActivityContext(value);
  const entries = fixtureEntries(context);
  let reads = 0;
  const unexpected: string[] = [];
  await page.route("**/api/**", (route) => {
    unexpected.push(route.request().url());
    return route.abort();
  });
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  await page.route("**/api/activity/feed**", (route) => {
    reads++;
    return route.fulfill({
      json: fixtureFeed(route.request().url(), entries, context),
    });
  });
  await page.goto(`/activity${hash}`);
  return {
    get reads() {
      return reads;
    },
    unexpected,
  };
}
test("stat tiles, bounded lists, title, labels and responsive targets match authoritative data", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  const state = await setup(page);
  await expect(
    page.getByRole("heading", { name: "Activity", exact: true }),
  ).toBeFocused();
  await expect(page).toHaveTitle("Activity · raccoon.fm");
  await expect(
    page.getByRole("group", { name: "Activity totals" }),
  ).toContainText("4Shuffles");
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
  await expect(page.locator(".sh-activity-event")).toHaveCount(4);
  for (const control of await page
    .locator("main select,main summary,main a")
    .all()) {
    const box = await control.boundingBox();
    if (box) {
      expect(box.height).toBeGreaterThanOrEqual(44);
      expect(box.width).toBeGreaterThanOrEqual(44);
    }
  }
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
  ).toBe(false);
  expect(await page.locator("[style],script:not([src]),style").count()).toBe(0);
  expect(errors).toEqual([]);
  expect(state.reads).toBe(1);
  expect(state.unexpected).toEqual([]);
});
test("activity type and attention filters read server-side and keep keyboard focus", async ({
  page,
}) => {
  const requests = await setup(page);
  const type = page.getByLabel("Activity type");
  const totals = page.getByRole("group", { name: "Activity totals" });
  await expect(totals).toBeVisible();
  await type.selectOption("shuffle");
  await expect(totals).toHaveCount(0);
  await expect(page.locator(".sh-activity-event")).toHaveCount(1);
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
  const status = page.getByLabel("Attention status");
  await status.focus();
  await page.keyboard.press("n");
  await page.keyboard.press("Enter");
  await expect(
    page.getByText("No activity matches these filters."),
  ).toBeVisible();
  await expect(status).toBeFocused();
  expect(requests.reads).toBe(3);
  await status.selectOption("");
  await type.selectOption("");
  await expect(totals).toBeVisible();
});
test("keyboard detail expand/collapse preserves focus and shows exact facts without invented counts", async ({
  page,
}) => {
  const state = await setup(page);
  const run = page.locator("#run-2"),
    summary = run.locator("summary");
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(run.locator("details")).toHaveAttribute("open", "");
  await expect(
    run.getByText("3 collected for review", { exact: true }),
  ).toBeVisible();
  await expect(
    run.getByText("Reorder — Failed", { exact: true }),
  ).toBeVisible();
  await expect(run.getByText(/999 positions/)).toHaveCount(0);
  await expect(
    run.getByText("Target playlist: Changes could not be verified", {
      exact: true,
    }),
  ).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(run.locator("details")).not.toHaveAttribute("open", "");
  await expect(summary).toBeFocused();
  expect(state.reads).toBe(1);
});
test("unknown/restored/archive and in-progress detail retain their precise semantics", async ({
  page,
}) => {
  await setup(page);
  const archive = page.locator("#run-3");
  await archive.locator("summary").click();
  await expect(
    archive.getByText("Rotate — Restoration verified", { exact: true }),
  ).toBeVisible();
  await expect(
    archive.getByText("Archive: Changes could not be verified", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    archive.getByText("Archive cleanup: Failed before a confirmed change", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    archive.getByText(
      "Review inbox restoration: Restoration could not be verified",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(
    archive.getByText("Run history: Save failed", { exact: true }),
  ).toBeVisible();
  await expect(
    archive.getByText("Run history could not be verified.", { exact: true }),
  ).toBeVisible();
  const running = page.locator("#run-4");
  await running.locator("summary").click();
  await expect(
    running.getByText("No new tracks collected", { exact: true }),
  ).toBeVisible();
  await expect(
    running.getByText("Add to playlist — Not started yet", { exact: true }),
  ).toBeVisible();
  await expect(running.getByText(/888 added/)).toHaveCount(0);
  const unchanged = page.locator("#run-7");
  await unchanged.locator("summary").click();
  await expect(
    unchanged.getByText("Order unchanged", { exact: true }),
  ).toBeVisible();
  await expect(
    unchanged.getByText("Target playlist: No change needed", { exact: true }),
  ).toBeVisible();
  await expect(
    unchanged.getByText("Run history: Save could not be verified", {
      exact: true,
    }),
  ).toBeVisible();
});
test("legacy and identity-mismatched detail stay unavailable without raw error or false precise counts", async ({
  page,
}) => {
  await setup(page);
  for (const id of [5, 6]) {
    const run = page.locator(`#run-${id}`);
    await expect(
      run.getByText("Step details unavailable", { exact: true }),
    ).toBeVisible();
    await expect(run.locator("details")).toHaveCount(0);
  }
  await expect(page.locator("#run-5")).toContainText(
    "Run failed; rollback reported",
  );
  await expect(page.locator("#run-6")).toContainText("Origin unavailable");
});
test("event cards preserve explicit origin and escape playlist destinations", async ({
  page,
}) => {
  await setup(page);
  const event = page.locator("#event-1");
  await expect(event).toContainText(
    "Manual Collect then add to playlist: Alice mix",
  );
  await expect(event).toContainText("Manual action");
  await expect(page.locator("#event-3")).toContainText("Origin unavailable");
  await expect(
    page
      .locator("#event-2")
      .getByRole("link", { name: "Bob mix", exact: true }),
  ).toHaveAttribute("href", "/workshop/bob-mix");
});
test("direct run fragment opens precise details, focuses exact run and keeps safe destination links", async ({
  page,
}) => {
  await setup(page, initial, "#run-3");
  await expect(page.locator("#run-3")).toBeFocused();
  await expect(page.locator("#run-3 details")).toHaveAttribute("open", "");
  await expect(
    page
      .locator("#run-3")
      .getByRole("link", { name: "Bob archive", exact: true }),
  ).toHaveAttribute("href", "/routines?routine_id=3&view=history");
  await expect(page.locator(".sh-activity-row")).toHaveCount(1);
});
test("empty histories show genuine empty states with zero stat tiles and usable filters", async ({
  page,
}) => {
  await setup(page, {
    ...initial,
    stats: {
      total_shuffles: 0,
      total_scheduled_runs: 0,
      total_snapshots: 0,
      active_schedule_count: 0,
    },
    executions: [],
    activities: [],
  });
  await expect(
    page.getByText("No activity yet.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/No loaded.*match/)).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "Activity type", exact: true }),
  ).toBeEnabled();
});
test("read failure retries explicitly, keeps honest state, and never submits writes", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  let reads = 0;
  const methods: string[] = [];
  await page.route("**/api/activity/feed", (route) => {
    methods.push(route.request().method());
    return route.fulfill(
      ++reads === 1
        ? { status: 503, json: error("Activity is temporarily unavailable.") }
        : {
            json: fixtureFeed(
              route.request().url(),
              fixtureEntries(parseActivityContext(initial)),
              parseActivityContext(initial),
            ),
          },
    );
  });
  await page.goto("/activity");
  await expect(
    page.getByRole("heading", { name: "Activity could not be loaded" }),
  ).toBeVisible();
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
  expect(methods).toEqual(["GET", "GET"]);
});
test("rate limit preserves full read hint and requires manual retry", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  let reads = 0;
  await page.route("**/api/activity/feed", (route) =>
    route.fulfill(
      ++reads === 1
        ? {
            status: 429,
            headers: { "Retry-After": "1" },
            json: error("Wait before loading activity.", { retry_after: 2 }),
          }
        : {
            json: fixtureFeed(
              route.request().url(),
              fixtureEntries(parseActivityContext(initial)),
              parseActivityContext(initial),
            ),
          },
    ),
  );
  await page.goto("/activity");
  await expect(
    page.getByText("Try again in 2 seconds.", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Try again", exact: true })
    .click({ force: true });
  expect(reads).toBe(1);
  await expect(page.getByText(/Try again in/)).toHaveCount(0, {
    timeout: 4000,
  });
  expect(reads).toBe(1);
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
});
test("authentication loss hides all protected records and renders native reconnect consent", async ({
  page,
}) => {
  let signed = true;
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signed ? signedIn : signedOut }),
  );
  await page.route("**/api/activity/feed", (route) => {
    signed = false;
    return route.fulfill({ status: 401, json: error("Your session ended.") });
  });
  await page.goto("/activity");
  await expect(
    page.getByRole("heading", { name: "Sign in to continue", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Activity", exact: true }),
  ).not.toBeVisible();
  await expect(page.locator('form[action="/login"]')).toHaveAttribute(
    "method",
    "get",
  );
});
test("an invalid feed response fails visibly", async ({ page }) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  await page.route("**/api/activity/feed", (route) =>
    route.fulfill({ json: initial }),
  );
  await page.goto("/activity");
  await expect(
    page.getByRole("heading", { name: "Activity could not be loaded" }),
  ).toBeVisible();
  await expect(page.locator(".sh-activity-row")).toHaveCount(0);
});
test("same exact-run link opens collapsed details again and keeps a stable share target", async ({
  page,
}) => {
  await setup(page, initial, "#run-3");
  await page.locator("#run-3 summary").click();
  await expect(page.locator("#run-3 details")).not.toHaveAttribute("open", "");
  await page
    .locator("#run-3")
    .getByRole("link", { name: "Link to run #3", exact: true })
    .click();
  await expect(page.locator("#run-3 details")).toHaveAttribute("open", "");
  await expect(page.locator("#run-3")).toBeFocused();
});

test("shows the reason a scheduled fire expired while busy", async ({
  page,
}) => {
  const run = {
    ...initial.executions[0],
    status: "skipped",
    result_detail: { detail_status: "unavailable", version: null, steps: null },
    scheduled_skip: {
      scheduled_for: "2026-11-24T13:00:00+00:00",
      reason:
        "Another operation was using this playlist until the retry window ended.",
    },
  };
  await setup(page, { ...initial, executions: [run] });
  await expect(
    page.getByText(run.scheduled_skip.reason, { exact: true }),
  ).toBeVisible();
});
const monday: FeedEntry = {
  id: 98,
  type: "routine_partial",
  state: "open",
  title: "Part of a routine completed",
  description: "Review the verified changes.",
  href: "/settings",
  occurred_at: "2026-12-07T09:00:00Z",
  run: null,
  activity: null,
  history: [
    {
      occurred_at: "2026-12-07T09:00:00Z",
      description: "The routine needs review.",
    },
  ],
};

test("a linked incident beyond the first page reads its current state and history without scanning pages", async ({
  page,
}) => {
  const context = parseActivityContext(initial),
    entries = [...fixtureEntries(context), monday];
  const paths: string[] = [];
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  await page.route("**/api/activity/feed**", (route) => {
    paths.push(new URL(route.request().url()).pathname);
    return route.fulfill({
      json: fixtureFeed(route.request().url(), entries, context, 2),
    });
  });
  await page.goto("/activity#entry-98");
  await expect(page.locator("#entry-98")).toBeFocused();
  await expect(page.locator("#entry-98")).toContainText("Needs attention");
  await expect(
    page.getByRole("region", { name: "Activity history" }),
  ).toContainText(monday.history[0]!.description);
  expect(paths).toEqual(["/api/activity/feed/98"]);
  await page.getByRole("link", { name: "Back to activity" }).click();
  await expect(page.locator(".sh-activity-row")).toHaveCount(2);
  await page.getByRole("button", { name: "Load older activity" }).click();
  await expect(page.locator(".sh-activity-row")).toHaveCount(4);
  await page.getByLabel("Attention status").selectOption("open");
  await expect(page.locator(".sh-activity-row")).toHaveCount(1);
  await page.getByRole("link", { name: "Link to activity" }).click();
  await expect(page).toHaveURL(/#entry-98$/);
});

test("owner changes discard protected rows before the next page is appended", async ({
  page,
}) => {
  let switched = false;
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: switched
        ? {
            ...signedIn,
            user: { ...signedIn.user, id: "second" },
            workspace: { id: 2, name: "Second workspace" },
          }
        : signedIn,
    }),
  );
  await page.route("**/api/activity/feed**", (route) => {
    const older = new URL(route.request().url()).searchParams.has("cursor");
    if (older) switched = true;
    return route.fulfill({
      json: {
        success: true,
        show_spotify_history: true,
        grant_generation: 1,
        workspace_id: switched ? 2 : 1,
        types: [],
        entries: switched ? [] : [monday],
        next_cursor: switched ? null : "cursor",
      },
    });
  });
  await page.goto("/activity");
  await expect(page.getByText(monday.title)).toBeVisible();
  await page.getByRole("button", { name: "Load older activity" }).click();
  await expect(page.getByText("No activity yet.")).toBeVisible();
  await expect(page.getByText(monday.title)).toHaveCount(0);
  await page.route("**/api/activity/feed/98", (route) =>
    route.fulfill({
      json: {
        success: true,
        workspace_id: 2,
        show_spotify_history: true,
        grant_generation: 1,
        entry: null,
      },
    }),
  );
  await page.goto("/activity#entry-98");
  await expect(page.getByText("This activity is unavailable.")).toBeVisible();
  await expect(page.getByText(monday.title)).toHaveCount(0);
});

test("broken Spotify grants can open safe local repair facts", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: {
        ...signedIn,
        setup: {
          ...signedIn.setup,
          spotify_connected: false,
          spotify_app: "broken",
          broken_reason: "access_revoked",
        },
      },
    }),
  );
  await page.route("**/api/activity/withdrawal", (route) =>
    route.fulfill({ json: { success: true, withdrawal_status: "none" } }),
  );
  await page.route("**/api/activity/feed/98", (route) =>
    route.fulfill({
      json: {
        success: true,
        workspace_id: 1,
        show_spotify_history: false,
        grant_generation: 0,
        entry: {
          ...monday,
          type: "connection_paused",
          title: "Spotify connection paused",
          description: "Reconnect Spotify.",
          history: [],
        },
      },
    }),
  );
  await page.goto("/activity#entry-98");
  await expect(page.getByText("Spotify connection paused")).toBeVisible();
  await expect(
    page.locator("#entry-98").getByRole("link", { name: "Open Settings" }),
  ).toHaveAttribute("href", "/settings");
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
});

test("sign-in consent preserves the exact local activity target", async ({
  page,
}) => {
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedOut }),
  );
  await page.goto("/activity#entry-98");
  const form = page.locator('form[action="/login"]');
  await expect(form.getByRole("checkbox")).toBeVisible();
  await expect(form.locator("[name=next]")).toHaveValue("/activity#entry-98");
});

test("a grant change during paging removes previously visible Spotify data", async ({
  page,
}) => {
  let revoked = false;
  const source = parseActivityContext(initial);
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: {
        ...signedIn,
        setup: { ...signedIn.setup, spotify_connected: !revoked },
      },
    }),
  );
  await page.route("**/api/activity/withdrawal", (route) =>
    route.fulfill({ json: { success: true, withdrawal_status: "pending" } }),
  );
  await page.route("**/api/activity/feed**", (route) => {
    if (new URL(route.request().url()).searchParams.has("cursor"))
      revoked = true;
    return route.fulfill({
      json: revoked
        ? {
            success: true,
            workspace_id: 1,
            show_spotify_history: false,
            grant_generation: 0,
            types: [],
            entries: [],
            next_cursor: null,
          }
        : fixtureFeed(route.request().url(), fixtureEntries(source), source, 1),
    });
  });
  await page.goto("/activity");
  await expect(page.locator(".sh-activity-run")).toHaveCount(1);
  await page.getByRole("button", { name: "Load older activity" }).click();
  await expect(page.getByText("No activity yet.")).toBeVisible();
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
  await expect(
    page.getByRole("group", { name: "Activity totals" }),
  ).toHaveCount(0);
});

test("a denied second page drops previously loaded rows and totals before retry", async ({
  page,
}) => {
  const context = parseActivityContext(initial);
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  await page.route("**/api/activity/feed**", (route) => {
    if (new URL(route.request().url()).searchParams.has("cursor")) {
      return route.fulfill({
        status: 409,
        json: error("Workspace access changed. Reload Activity."),
      });
    }
    return route.fulfill({
      json: fixtureFeed(
        route.request().url(),
        fixtureEntries(context),
        context,
        1,
      ),
    });
  });
  await page.goto("/activity");
  await page.getByRole("button", { name: "Load older activity" }).click();
  await expect(
    page.getByRole("heading", { name: "Activity could not be loaded" }),
  ).toBeVisible();
  await expect(page.locator(".sh-activity-row")).toHaveCount(0);
  await expect(
    page.getByRole("group", { name: "Activity totals" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".sh-activity-row")).toHaveCount(1);
});

test("returning to Activity under another owner discards an open operation drawer", async ({
  page,
}) => {
  const context = parseActivityContext(initial);
  let switched = false;
  await page.route("**/api/session", (route) =>
    route.fulfill({
      json: switched
        ? {
            ...signedIn,
            user: { ...signedIn.user, id: "second" },
            workspace: { id: 2, name: "Second workspace" },
          }
        : signedIn,
    }),
  );
  await page.route("**/api/activity/feed", (route) =>
    route.fulfill({
      json: switched
        ? {
            success: true,
            workspace_id: 2,
            grant_generation: 1,
            show_spotify_history: true,
            entries: [],
            next_cursor: null,
            types: [],
          }
        : fixtureFeed(route.request().url(), fixtureEntries(context), context),
    }),
  );
  await page.route("**/api/operations/**", (route) =>
    route.fulfill({ status: 404, json: error("Operation unavailable.") }),
  );
  await page.goto("/activity");
  await page
    .getByRole("button", { name: "View operation #1", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Restore operation #1", exact: true }),
  ).toBeVisible();
  switched = true;
  await page.evaluate(() =>
    window.dispatchEvent(
      new PageTransitionEvent("pageshow", { persisted: true }),
    ),
  );
  await expect(page.getByText("No activity yet.")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Restore operation #1", exact: true }),
  ).toHaveCount(0);
});

test("a recorded manual Undo links only to its guarded operation review", async ({
  page,
}) => {
  const source = parseActivityContext(initial);
  const undo: FeedEntry = {
    id: 99,
    operation_id: 44,
    run: null,
    activity: null,
    type: "undo",
    state: null,
    title: "Undo",
    description: "The change was completed.",
    occurred_at: monday.occurred_at,
    href: null,
    history: [],
  };
  const calls: string[] = [];
  await page.route("**/api/session", (route) =>
    route.fulfill({ json: signedIn }),
  );
  await page.route("**/api/activity/feed**", (route) =>
    route.fulfill({ json: fixtureFeed(route.request().url(), [undo], source) }),
  );
  await page.route("**/api/operations/**", (route) => {
    calls.push(route.request().method());
    return route.fulfill({
      status: 404,
      json: error("Operation unavailable."),
    });
  });
  await page.goto("/activity#run-44");
  await expect(
    page.getByRole("heading", { name: "Undo", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Run details", { exact: true })).toHaveCount(0);
  const review = page.getByRole("button", { name: "View operation #44" });
  await expect(review).toHaveCount(1);
  expect(calls).toEqual([]);
  await review.click();
  await expect(
    page.getByRole("heading", { name: "Restore operation #44", exact: true }),
  ).toBeVisible();
  await expect.poll(() => calls.length).toBeGreaterThan(0);
  expect(calls.every((method) => method === "GET")).toBe(true);
});

for (const capability of ["absent", "disabled"] as const) {
  test(`the ${capability} capability keeps existing Activity and run bookmarks`, async ({
    page,
  }) => {
    const { activity_feed_enabled, ...oldSession } = signedIn;
    const session =
      capability === "absent"
        ? oldSession
        : { ...oldSession, activity_feed_enabled: false };
    const reads: string[] = [];
    await page.route("**/api/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      reads.push(path);
      if (path === "/api/session") return route.fulfill({ json: session });
      if (path === "/api/activity") return route.fulfill({ json: initial });
      return route.abort();
    });
    await page.goto("/activity#run-2");
    await expect(
      page.getByRole("heading", { name: "Recent routine runs" }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "App activity" }),
    ).toBeVisible();
    await expect(page.locator("#run-2")).toBeFocused();
    await expect(page.locator("#run-2 details")).toHaveAttribute("open", "");
    expect(reads).toEqual(["/api/session", "/api/activity"]);
  });
}

test("the disabled feed keeps the standalone withdrawal and account recovery view", async ({
  page,
}) => {
  const session = {
    ...signedIn,
    activity_feed_enabled: false,
    setup: { ...signedIn.setup, spotify_connected: false },
  };
  const reads: string[] = [];
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    reads.push(path);
    if (path === "/api/session") return route.fulfill({ json: session });
    if (path === "/api/activity/withdrawal")
      return route.fulfill({
        json: { success: true, withdrawal_status: "outcome_unknown" },
      });
    return route.abort();
  });
  await page.goto("/activity");
  await expect(
    page.getByRole("heading", { name: "Activity", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Outcome unknown" }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Back to Settings" }),
  ).toHaveAttribute("href", "/settings");
  expect(reads).toEqual(["/api/session", "/api/activity/withdrawal"]);
});

test("reviewing a partial updates its history without releasing the playlist hold", async ({page}) => {
  const context = parseActivityContext(initial);
  let entry: FeedEntry = monday;
  const writes: string[] = [];
  await page.route("**/api/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST") {
      writes.push(path);
      if (path.endsWith("/98/review")) {
        expect(request.postDataJSON()).toEqual({workspace_id: 1});
        expect(request.headers()["x-csrftoken"]).toBeTruthy();
        entry = {...entry, state: "reviewed", history: [...entry.history, {
          occurred_at: "2026-12-08T09:00:00Z", description: "Marked reviewed."
        }]};
        return route.fulfill({json: {success: true, workspace_id: 1, entry_id: 98, state: "reviewed"}});
      }
    }
    if (path === "/api/session") return route.fulfill({json: signedIn});
    if (path === "/api/activity/feed/98") return route.fulfill({json: fixtureFeed(path, [entry], context)});
    return route.abort();
  });
  await page.goto("/activity#entry-98");
  await page.getByRole("button", {name: "Mark reviewed"}).click();
  await expect(page.getByRole("region", {name: "Activity history"})).toContainText("Marked reviewed.");
  await expect(page.getByRole("button", {name: "Mark reviewed"})).toHaveCount(0);
  expect(writes).toEqual(["/api/activity/feed/98/review"]);
});
