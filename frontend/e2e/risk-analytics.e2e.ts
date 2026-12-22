import { expect, test } from "@playwright/test";

for (const theme of ["light", "dark"]) {
  test(`日线风险 · ${theme} · 按需加载并沿用回放截止时间`, async ({ page }, testInfo) => {
    await page.addInitScript((theme) => {
      localStorage.setItem("qp_workbench_prefs_v2", JSON.stringify({ theme }));
    }, theme);
    const cutoff = "2025-03-04T21:00:00Z";
    const requests: Record<string, unknown>[] = [];
    await page.route("**/api/v2/analytics/*", async route => {
      const request = route.request();
      requests.push(request.postDataJSON());
      const windows = [
        { window: 20, current: .21, current_percentile: 62.4 },
        { window: 60, current: null, current_percentile: null },
      ];
      const json = request.url().endsWith("/risk")
        ? { tail_risk: { confidence: .95, var: .021, cvar: .036 }, drawdown: { max_drawdown: -.12, ulcer_index: .05 } }
        : { securities: { NVDA: { volatility_cone: { windows } } } };
      await route.fulfill({ json });
    });

    await page.goto(`/stock/NVDA?replay_cutoff_utc=${encodeURIComponent(cutoff)}`);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.getByText("防前视屏障已锁定")).toBeVisible();
    const summary = page.getByText("日线风险与波动率", { exact: true });
    await expect(summary).toBeVisible();
    expect(requests).toEqual([]);
    await summary.click();
    const panel = page.locator("details").filter({ has: summary });
    await expect(panel).toContainText("3.60%");
    await expect(panel).toContainText("数据暂缺");
    await expect(panel).toContainText("62.4%");
    await expect(panel.locator("svg")).toHaveCount(1);
    expect(requests).toHaveLength(2);
    for (const request of requests) {
      expect(request).toMatchObject({ symbol: "NVDA", replay_cutoff_utc: cutoff });
    }
    expect(await panel.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
    await panel.screenshot({ path: testInfo.outputPath("risk.png") });
    await summary.click();
    await expect(panel.locator("svg")).toHaveCount(0);
  });
}
