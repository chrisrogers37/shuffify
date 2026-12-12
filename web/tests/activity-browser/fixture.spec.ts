import { test, expect } from "@playwright/test";
test("recorded activity fixtures render exact bounded results with no API network fallback", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) requests.push(request.url());
  });
  await page.goto("/activity");
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
  await page
    .getByRole("combobox", { name: "Show runs", exact: true })
    .selectOption("unknown");
  await expect(page.locator("#run-3")).toBeVisible();
  await page.locator("#run-3 summary").click();
  await expect(page.locator("#run-3")).toContainText(
    "Run history could not be verified.",
  );
  expect(requests).toEqual([]);
});
test("maximum-size fixture preserves loaded bounds while filters remain local and keyboard operated", async ({
  page,
}) => {
  await page.goto("/activity?scenario=activity-large");
  await expect(page.locator(".sh-activity-run")).toHaveCount(20);
  await expect(page.locator(".sh-activity-event")).toHaveCount(100);
  const events = page.getByRole("combobox", {
    name: "Show events",
    exact: true,
  });
  await events.focus();
  // Native select type-ahead works across the host Chromium platform.
  await page.keyboard.press("m");
  await page.keyboard.press("Enter");
  await expect(page.locator(".sh-activity-event:visible")).toHaveCount(25);
  await expect(page.locator("#activity-event-count")).toHaveText(
    "25 of 100 loaded events shown",
  );
});
test("empty fixture retains honest zero totals and empty history", async ({
  page,
}) => {
  await page.goto("/activity?scenario=activity-empty");
  await expect(
    page.getByText("No routine runs yet.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("No app activity yet.", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
});
test("an exact compacted run renders above the full feed and independently of its filters", async ({ page }) => {
  await page.goto("/activity?scenario=activity-large&execution_id=34");
  const selected = page.getByRole("region", { name: "Selected run #34" });
  await expect(selected).toContainText("Captured morning playlist");
  await expect(selected).toContainText("America/Los_Angeles");
  await expect(selected).toContainText("Scheduled shuffle verified · 4 positions changed");
  await expect(selected.getByRole("link")).toHaveCount(0);
  await expect(page.locator(".sh-activity-run")).toHaveCount(20);
  expect(await selected.evaluate((section) => section.compareDocumentPosition(
    document.getElementById("activity-runs-heading")!,
  ) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
  await page.getByLabel("Show runs", { exact: true }).selectOption("unknown");
  await expect(selected).toBeVisible();
});
test("an unavailable exact selection leaves the feed visible", async ({ page }) => {
  await page.goto("/activity?execution_id=9001");
  await expect(page.getByRole("region", { name: "Selected run" })).toContainText("This run is unavailable.");
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
});
test("historical starter completion and manual activity do not render scheduled proof", async ({ page }) => {
  await page.goto("/activity?execution_id=37");
  const historical = page.getByRole("region", { name: "Selected run #37" });
  await expect(historical).toContainText("Could not verify the scheduled shuffle");
  await expect(historical).toContainText("Scheduled run");
  await page.goto("/activity?execution_id=1");
  const manual = page.getByRole("region", { name: "Selected run #1" });
  await expect(manual).toContainText("Manual action");
  await expect(manual).not.toContainText("Scheduled shuffle verified");
});
test("failure and rate-limit fixture scenarios recover through explicit retry", async ({
  page,
}) => {
  await page.goto("/activity?scenario=activity-failure");
  await expect(
    page.getByRole("heading", { name: "Activity could not be loaded" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
  await page.goto("/activity?scenario=activity-rate-limit");
  await expect(
    page.getByText("Try again in 2 seconds.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/Try again in/)).toHaveCount(0, {
    timeout: 4000,
  });
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
});
