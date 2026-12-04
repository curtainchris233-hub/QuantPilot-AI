import fs from "node:fs/promises";
import { performance } from "node:perf_hooks";
import { chromium } from "@playwright/test";

const baseUrl = (process.env.QP023_BASE_URL || "http://127.0.0.1:3100").replace(/\/+$/, "");
const samples = Number(process.env.QP023_SAMPLES || "30");
const warmups = Number(process.env.QP023_WARMUPS || "3");
const outputPath = process.env.QP023_P95_OUT || "";

if (!Number.isInteger(samples) || samples < 5) {
  throw new Error("QP023_SAMPLES must be an integer >= 5");
}
if (!Number.isInteger(warmups) || warmups < 1) {
  throw new Error("QP023_WARMUPS must be an integer >= 1");
}

function nearestRank(values, percentile) {
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.max(0, Math.ceil((percentile / 100) * sorted.length) - 1);
  return sorted[index];
}

async function oneNavigation(context) {
  const page = await context.newPage();
  try {
    const statusResponsePromise = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/engine/autopilot/status" &&
        response.request().method() === "GET",
      { timeout: 30000 },
    );
    const startedAt = performance.now();
    await page.goto(`${baseUrl}/trading`, {
      waitUntil: "domcontentloaded",
      timeout: 30000,
    });
    const statusResponse = await statusResponsePromise;
    if (!statusResponse.ok()) {
      throw new Error(`status API HTTP ${statusResponse.status()}`);
    }
    const statusBody = await statusResponse.json();
    if (Number(statusBody.fleet_count) !== 16 || statusBody.deployments?.length !== 16) {
      throw new Error(
        `unexpected fleet: fleet_count=${statusBody.fleet_count} deployments=${statusBody.deployments?.length}`,
      );
    }
    const runningCard = page.getByRole("region", { name: "运行中策略" });
    await runningCard.getByText("共 16 套可统计账本", { exact: false }).waitFor({
      state: "visible",
      timeout: 30000,
    });
    const elapsed = performance.now() - startedAt;
    return {
      elapsedMs: Number(elapsed.toFixed(3)),
      fleetCount: Number(statusBody.fleet_count),
      uniqueDeploymentIds: new Set(statusBody.deployments.map((item) => item.id)).size,
    };
  } finally {
    await page.close();
  }
}

const browser = await chromium.launch({
  headless: true,
  args: ["--disable-dev-shm-usage", "--disable-gpu"],
});
const context = await browser.newContext({
  viewport: { width: 1536, height: 864 },
  colorScheme: "light",
});

try {
  for (let index = 0; index < warmups; index += 1) {
    await oneNavigation(context);
  }

  const startedAt = new Date();
  const raw = [];
  for (let index = 0; index < samples; index += 1) {
    raw.push(await oneNavigation(context));
  }
  const endedAt = new Date();
  if (raw.some((item) => item.fleetCount !== 16 || item.uniqueDeploymentIds !== 16)) {
    throw new Error("all measured navigations must return 16 unique fleet deployments");
  }

  const durations = raw.map((item) => item.elapsedMs);
  const total = durations.reduce((sum, value) => sum + value, 0);
  const result = {
    measured_at: startedAt.toISOString(),
    measured_at_asia_shanghai: startedAt.toLocaleString("zh-CN", {
      timeZone: "Asia/Shanghai",
      hour12: false,
    }),
    finished_at: endedAt.toISOString(),
    base_url: baseUrl,
    environment: "local production standalone frontend + real local backend",
    cache_state: "warm: one shared browser context after explicit warm-up; no API mocking or route interception",
    metric:
      "navigation start -> /api/engine/autopilot/status (Next rewrite to backend) returned 16 unique deployments and the '运行中策略' card rendered '共 16 套可统计账本'",
    samples,
    warmups,
    p50_ms: nearestRank(durations, 50),
    p95_ms: nearestRank(durations, 95),
    min_ms: Math.min(...durations),
    mean_ms: Number((total / durations.length).toFixed(3)),
    max_ms: Math.max(...durations),
    all_fleet_counts_16: true,
    raw_ms: durations,
  };
  const payload = JSON.stringify(result, null, 2);
  console.log(payload);
  if (outputPath) {
    await fs.writeFile(outputPath, `${payload}\n`, "utf8");
  }
} finally {
  await context.close();
  await browser.close();
}
