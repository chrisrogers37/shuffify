import { defineConfig } from "@playwright/test";
import { delimiter, dirname } from "node:path";
const fixtures = process.env.SETUP_FIXTURE_BUILD === "1";
export default defineConfig({
  testDir: "./tests/setup-browser",
  testMatch: fixtures ? "**/fixture.spec.ts" : "**/setup.spec.ts",
  fullyParallel: false,
  workers: 1,
  timeout: 30000,
  expect: { timeout: 5000 },
  retries: 0,
  reporter: "list",
  outputDir: `./test-results/setup-${fixtures ? "fixtures" : "build"}`,
  use: {
    baseURL: "http://127.0.0.1:4183",
    browserName: "chromium",
    launchOptions: { chromiumSandbox: !process.env.GITHUB_ACTIONS },
    colorScheme: "dark",
    locale: "en-US",
    timezoneId: "America/New_York",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "setup-360", use: { viewport: { width: 360, height: 800 } } },
    { name: "setup-desktop", use: { viewport: { width: 1440, height: 1000 } } },
  ],
  webServer: {
    command: `npm run ${fixtures ? "build:fixtures" : "build"} && npm run preview -- --port 4183`,
    url: "http://127.0.0.1:4183/",
    reuseExistingServer: false,
    timeout: 120000,
    env: {
      CONTACT_ADDRESS: "support@example.invalid",
      PATH: `${dirname(process.execPath)}${delimiter}${process.env.PATH ?? ""}`,
    },
  },
});
