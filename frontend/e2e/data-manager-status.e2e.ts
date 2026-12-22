import { expect, test } from "@playwright/test";

for (const theme of ["light", "dark"]) {
  test(`存储盘点在两个入口共享进度和上次成功结果 · ${theme}`, async ({ page }) => {
    const path = "/api/v2/data-manager/overview";
    const cacheKey = "qp_v2_api_cache:" + path;
    await page.addInitScript((theme) => {
      localStorage.setItem("qp_workbench_prefs_v2", JSON.stringify({ theme }));
    }, theme);
    let status: "pending" | "ready" | "failed" = "pending";
    await page.route("**/api/**", async (route) => {
      if (new URL(route.request().url()).pathname !== path) {
        await route.fulfill({ json: {} });
        return;
      }
      const cold = status === "pending";
      await route.fulfill({ json: {
        computing: cold,
        last_error: status === "failed" ? "本机存储盘点失败，请稍后重试。" : null,
        last_success_at: cold ? null : "2025-01-02T00:00:00Z",
        parquet_storage: cold ? null : {
          total_rows: 12345, total_symbols: 1, total_files: 1, total_bytes: 256,
          missing_day_gap_count: 0,
          partitions: [{ market: "US", timeframe: "1d", rows: 12345, files: 1, bytes: 256, symbol_count: 1 }],
        },
        sqlite_storage: cold ? null : {
          total_bytes: 512, wal_enabled: true, integrity_status: "OK", table_count: 3, manifest_count: 1,
        },
        tier0_active: [], tier1_prewired: [],
      } });
    });
    await page.goto("/settings");
    const manager = page.locator("section").filter({ hasText: "本地数据管理中心" });
    const sheet = page.getByRole("dialog", { name: "本地任务与数据中心" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(manager.getByText("正在盘点本机存储…")).toBeVisible();
    await expect(manager.getByText(/暂未检测到/)).toHaveCount(0);
    await manager.getByRole("button", { name: /打开任务队列/ }).click();
    await expect(sheet.getByText("正在盘点本机存储…")).toBeVisible();
    await expect(sheet.getByText(/暂无已写入/)).toHaveCount(0);
    expect(await page.evaluate((key) => localStorage.getItem(key), cacheKey)).toBeNull();

    status = "ready";
    await expect(sheet.getByText(/12,345 行/)).toBeVisible();
    await sheet.getByRole("button", { name: "关闭任务中心" }).click();
    await expect(manager.getByText(/^12,345 行/)).toBeVisible();
    await expect(manager.getByRole("cell", { name: /12,345 行/ })).toBeVisible();
    const saved = await page.evaluate((key) => localStorage.getItem(key), cacheKey);
    expect(saved).toContain("12345");

    status = "failed";
    await page.reload();
    await expect(manager.getByText(/以下为上次盘点结果/)).toBeVisible();
    await expect(manager.getByText(/^12,345 行/)).toBeVisible();
    await expect(manager.getByRole("cell", { name: /12,345 行/ })).toBeVisible();
    expect(await page.evaluate((key) => localStorage.getItem(key), cacheKey)).toBe(saved);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
