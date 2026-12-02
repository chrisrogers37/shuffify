import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

export const clientId = "0123456789abcdef0123456789abcdef";
/** The app's page on Spotify's Developer Dashboard, which step 3 saves. */
export const dashboardUrl = `https://developer.spotify.com/dashboard/${clientId}`;

/** The heading has focus and names the document, as on every routed page. */
export async function expectRouted(page: Page, heading: string) {
  const h1 = page.getByRole("heading", { level: 1 });
  await expect(h1).toHaveText(heading);
  await expect(h1).toBeFocused();
  await expect(page).toHaveTitle(`${heading} · Raccoon`);
}

/** Fits the viewport, has no inline style, and every control is a 44px target. */
export async function expectSound(page: Page) {
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),
  ).toBe(false);
  expect(await page.locator("[style],script:not([src]),style").count()).toBe(0);
  const controls = page.locator(
    "main button, main a.sh-button, main a.sh-button-secondary, main label.sh-check, header button",
  );
  for (const control of await controls.all()) {
    if (!(await control.isVisible())) continue;
    const box = await control.evaluate((el) => el.getBoundingClientRect().toJSON());
    expect(box.height, await control.textContent() ?? "").toBeGreaterThanOrEqual(44);
    expect(box.width, await control.textContent() ?? "").toBeGreaterThanOrEqual(44);
  }
}

/** Keeps a full-page picture of each screen for review, per viewport. */
export async function keepScreen(page: Page, name: string) {
  // From the top, so the skip link's spot above the viewport isn't drawn mid-page.
  await page.evaluate(() => scrollTo(0, 0));
  await page.screenshot({
    path: `test-results/setup-screens/${test.info().project.name}/${name}.png`,
    fullPage: true,
  });
}

/** The setup shell: the person, Log out, and no app navigation. */
export async function expectSetupShell(page: Page, person: string) {
  const account = page.locator(".sh-spotify-setup-account");
  await expect(account.locator("p")).toHaveText(person);
  await expect(account.getByRole("button", { name: "Log out", exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCount(0);
}
