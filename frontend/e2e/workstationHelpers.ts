import type { Page } from "@playwright/test";
import { mockDiscovery } from "./fixtures/workstation/discovery";
import { mockWorkbench } from "./fixtures/workstation/workbench";
import { mockStrategy } from "./fixtures/workstation/strategy";
import { mockAutopilot } from "./fixtures/workstation/autopilot";
import { mockCopilot } from "./fixtures/workstation/copilot";
import { mockGovernance } from "./fixtures/workstation/governance";
import { mockPredictions } from "./fixtures/workstation/predictions";
import { mockDeployments } from "./fixtures/workstation/deployments";

export const PRIMARY_ROUTES = [
  "/",
  "/predictions",
  "/trend",
  "/research",
  "/screener",
  "/strategy",
  "/signals",
  "/trading",
  "/settings",
];

export function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(`${new URL(page.url()).pathname}: ${error.message}`));
  return errors;
}

export async function installDeterministicApiMocks(page: Page) {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    // A matched handler returns route.fulfill() immediately. Only unmatched paths fall through.
    const response =
      mockDiscovery(route, path) ??
      mockWorkbench(route, path) ??
      mockStrategy(route, path) ??
      mockAutopilot(route, path) ??
      mockCopilot(route, path) ??
      mockGovernance(route, path) ??
      mockPredictions(route, path) ??
      mockDeployments(route, path);
    if (response) return response;

    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        available: false,
        items: [],
        signals: [],
        strategies: [],
        entries: [],
        groups: [],
        holdings: [],
        positions: [],
        accounts: [],
        orders: [],
        alerts: [],
        events: [],
        articles: [],
        rates: [],
        sectors: [],
        benchmarks: [],
        drivers: [],
        protections: [],
        sources_used: [],
        source_errors: [],
      }),
    });
  });
}
