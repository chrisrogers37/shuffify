import { test, expect } from "@playwright/test";
test("fixture feed renders the recorded execution without an API network fallback", async ({
  page,
}) => {
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) requests.push(request.url());
  });
  await page.goto("/activity#run-3");
  await expect(page.locator("#run-3")).toBeFocused();
  await expect(page.locator("#run-3")).toContainText(
    "Run history could not be verified.",
  );
  expect(requests).toEqual([]);
});
test("paging and keyboard filters work across the recorded history", async ({
  page,
}) => {
  await page.goto("/activity?scenario=activity-large");
  await expect(page.locator(".sh-activity-row")).toHaveCount(25);
  await page.getByRole("button", { name: "Load older activity" }).click();
  await expect(page.locator(".sh-activity-row")).toHaveCount(50);
  const type = page.getByLabel("Activity type");
  await type.focus();
  await page.keyboard.press("m");
  await page.keyboard.press("Enter");
  await expect(type).toHaveValue("manual");
  await expect(page.locator(".sh-activity-run")).toHaveCount(0);
  await expect(page.locator(".sh-activity-event").first()).toBeVisible();
});
test("empty, failure and rate-limit scenarios recover explicitly", async ({
  page,
}) => {
  await page.goto("/activity?scenario=activity-empty");
  await expect(page.getByText("No activity yet.")).toBeVisible();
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
    document.getElementById("activity-timeline-heading")!,
  ) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
  await page.getByLabel("Attention status").selectOption("open");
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
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
  await page.goto("/activity?scenario=activity-rate-limit");
  await expect(page.getByText("Try again in 2 seconds.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeEnabled({
    timeout: 4000,
  });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".sh-activity-run")).toHaveCount(7);
});
