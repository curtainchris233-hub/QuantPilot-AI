import { defineConfig } from "@playwright/test";

const BASE_URL = process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:5173";

/**
 * QuantPilot AI 2.0 Playwright Configuration (Vite 6 + React 19 SPA)
 *
 * Projects:
 * - design-desktop: QuantPilot AI 2.0 ACC-01..ACC-06 design contract, 6-viewport Light/Dark
 *   geometry/overflow, 5 legacy redirects, token/score purity, and @axe-core/playwright audits.
 * - visual-desktop: Pixel regression baselines at 1536×960 (deviceScaleFactor: 1) stored under
 *   e2e/__screenshots__/.
 * - desktop-1366x768 / mobile-390x844: General workstation E2E suites (excluding design/visual).
 */
const DESIGN_CONTRACT_FILES = /design-contract\.e2e\.ts$/;
const VISUAL_REGRESSION_FILES = /visual-regression\.e2e\.ts$/;

export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.(e2e|spec)\.ts$/,
  // Platform-scoped baseline path so macOS and Linux font antialiasing never collide.
  snapshotPathTemplate: "{testDir}/__screenshots__/{arg}-{platform}{ext}",
  timeout: 90_000,
  expect: {
    timeout: 10_000,
  },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: {
      args: ["--disable-dev-shm-usage", "--disable-gpu"],
      ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH
        ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH }
        : {}),
    },
  },
  projects: [
    {
      name: "desktop-1366x768",
      testIgnore: [DESIGN_CONTRACT_FILES, VISUAL_REGRESSION_FILES],
      use: {
        viewport: { width: 1366, height: 768 },
      },
    },
    {
      name: "mobile-390x844",
      testIgnore: [DESIGN_CONTRACT_FILES, VISUAL_REGRESSION_FILES],
      use: {
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
    {
      name: "design-desktop",
      testMatch: DESIGN_CONTRACT_FILES,
      use: {
        viewport: { width: 1536, height: 960 },
        deviceScaleFactor: 1,
        trace: "off",
      },
    },
    {
      name: "visual-desktop",
      testMatch: VISUAL_REGRESSION_FILES,
      use: {
        viewport: { width: 1536, height: 960 },
        deviceScaleFactor: 1,
        colorScheme: "light",
        trace: "off",
      },
    },
  ],
  webServer: process.env.PLAYWRIGHT_SKIP_WEBSERVER
    ? undefined
    : {
        command: "npm run dev",
        url: BASE_URL,
        reuseExistingServer: true,
        timeout: 60_000,
      },
});
