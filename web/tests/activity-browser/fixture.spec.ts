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
