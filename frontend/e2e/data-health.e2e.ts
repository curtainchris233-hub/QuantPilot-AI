import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator } from "@playwright/test";
import type { V2DataHealthResponse, V2DataHealthSummaryResponse } from "../src/lib/apiV2";

const summary: V2DataHealthSummaryResponse = {
  overall_status: "degraded", summary_zh: "1 项已更新，1 项失败。",
  stale: false, computing: false, last_error: null, last_success_at: "2025-05-14T22:01:00Z",
  survivorship_warning: true, survivorship_coverage_ratio: null,
  validity_tag: "EXPLORATORY_SURVIVORSHIP_BIASED", recent_job_summary: null,
};
const detail: V2DataHealthResponse = {
  ...summary,
  datasets: [
    {
      dataset_id: "us_intraday_4h", label_zh: "美股 4 小时线", semantics: "trade_date",
      status: "error", as_of: null, expected_as_of: "2025-05-14", lag_units: null,
      row_count: 0, symbol_count: 0, reason_zh: "最近一次补齐失败。",
    }, {
      dataset_id: "sec_xbrl_pit", label_zh: "美股财报", semantics: "report_period",
      status: "ok", as_of: "2024-12-31", expected_as_of: "2024-12-31", lag_units: 0,
      row_count: 1, symbol_count: 1, reason_zh: "已覆盖最近到期的报告期。",
    },
  ],
};

async function checkTable(container: Locator, entry: "settings" | "sheet") {
  const table = container.getByRole("table", { name: "本地数据更新明细" });
  await expect(table.getByText("最近一次补齐失败。")).toBeVisible();
  await expect(table.getByText("报告期", { exact: true })).toBeVisible();
  await expect(table.getByText("交易日", { exact: true })).toBeVisible();
  await expect(table.getByText("—", { exact: true })).toBeVisible();
  await expect(table.getByText("应有 2024-12-31")).toBeVisible();
  await expect(container.getByText(/幸存者偏差/)).toBeVisible();
  expect(await table.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  await table.screenshot({ path: test.info().outputPath(`health-${entry}.png`) });
}

for (const theme of ["light", "dark"]) {
  test(`数据状态在设置和任务抽屉中使用同一口径 · ${theme}`, async ({ page }) => {
    await page.addInitScript((value) => {
      localStorage.setItem("qp_workbench_prefs_v2", JSON.stringify({ theme: value }));
    }, theme);
    await page.route("**/api/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      const json = path === "/api/v2/data-health" ? detail : path === "/api/v2/data-health/summary" ? summary : {};
      return route.fulfill({ json });
    });
    await page.goto("/settings");
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    const manager = page.locator("section").filter({ hasText: "本地数据管理中心" });
    await checkTable(manager, "settings");
    const loaded = page.waitForResponse("**/api/v2/data-health/summary");
    await manager.getByRole("button", { name: /打开任务队列/ }).click();
    await loaded;
    const sheet = page.getByRole("dialog", { name: "本地任务与数据中心" });
    await sheet.locator("summary").filter({ hasText: summary.summary_zh }).click();
    await checkTable(sheet, "sheet");
    expect(await sheet.locator(".sheet-body").evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
    const result = await new AxeBuilder({ page }).include("details[open]").analyze();
    expect(result.violations.filter((v) => ["critical", "serious"].includes(v.impact ?? ""))).toEqual([]);
  });
}
