import type { BrowserContext, Page } from "@playwright/test";

export function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => { resolve = done; });
  return { promise, resolve };
}

export function proofVisibility(page: Page, state: "hidden" | "visible", restored = false) {
  return page.evaluate(({ state, restored }) => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: state });
    if (restored) window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    else document.dispatchEvent(new Event("visibilitychange"));
  }, { state, restored });
}

export async function withdrawalTab(context: BrowserContext, withdraw: () => void) {
  await context.route("**/proof-test-withdrawal", (route) => route.fulfill({ body: "Account settings" }));
  await context.route("**/api/account/disconnect", (route) => {
    withdraw();
    return route.fulfill({ json: { success: true } });
  });
  const tab = await context.newPage();
  await tab.goto("/proof-test-withdrawal");
  return () => tab.evaluate(async () => {
    const response = await fetch("/api/account/disconnect", { method: "POST" });
    if (!response.ok) throw Error("The withdrawal fixture failed.");
  });
}
