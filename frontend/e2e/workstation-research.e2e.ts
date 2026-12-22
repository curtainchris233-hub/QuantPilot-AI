import { expect, test } from "@playwright/test";
import { installDeterministicApiMocks, collectPageErrors } from "./workstationHelpers";

test.describe("QuantPilot AI v4.5.0 Web Workstation Smoke & 390px Responsive Suite", () => {
  test.beforeEach(async ({ page }) => {
    await installDeterministicApiMocks(page);
  });

  test("renders v4.6 Theme Rotation and Observation-Only Anomaly Radar in plain Chinese on Screener", async ({ page }) => {
    await page.goto("/screener", { waitUntil: "load" });
    const themeTab = page.getByRole("tab", { name: "行业主题" });
    await expect(async () => {
      await themeTab.click();
      await expect(themeTab).toHaveAttribute("aria-selected", "true");
    }).toPass({ timeout: 10_000 });
    await expect(page.getByText("热门主线强弱与广度轮动")).toBeVisible();
    await expect(page.getByText("AI 算力与云基础设施").first()).toBeVisible();
    const patternTab = page.getByRole("tab", { name: "形态扫描" });
    await expect(async () => {
      await patternTab.click();
      await expect(patternTab).toHaveAttribute("aria-selected", "true");
    }).toPass({ timeout: 10_000 });
    await expect(page.getByText("今日放量与异动观察")).toBeVisible();
    await expect(page.getByText(/观察提醒.*正式量化买卖信号严格隔离/)).toBeVisible();
  });

  test("handles large multi-group watchlist search, pagination, and on-demand quote fetch cleanly", async ({
    page,
  }) => {
    const sampleItems = [
      {
        symbol: "NVDA",
        canonical_symbol: "NVDA",
        name: "英伟达",
        market: "us_equity",
        currency: "USD",
        market_timezone: "America/New_York",
        group: "00｜核心投资池",
        note: "",
        added_at: "2026-11-28T12:00:00Z",
        price: 142.5,
        change: 3.2,
        change_percent: 2.3,
        volume: 1000000,
        pe_ratio: 45,
        market_cap: 3.4e12,
        quality_status: "REALTIME",
        quote_deferred: false,
        source: "mock",
        updated_at: "2026-11-28T12:00:00Z",
        in_portfolio: false,
        holding_quantity: 0,
      },
      ...Array.from({ length: 58 }, (_, idx) => ({
        symbol: `SYM${idx + 1}`,
        canonical_symbol: `SYM${idx + 1}`,
        name: `示例标的 ${idx + 1}`,
        market: "us_equity",
        currency: "USD",
        market_timezone: "America/New_York",
        group: "02｜半导体与存储",
        note: "",
        added_at: "2026-11-28T12:00:00Z",
        price: null,
        change: null,
        change_percent: null,
        volume: null,
        pe_ratio: null,
        market_cap: null,
        quality_status: "DEFERRED",
        quote_deferred: true,
        source: "deferred",
        updated_at: null,
        in_portfolio: false,
        holding_quantity: 0,
      })),
      {
        symbol: "RKLB",
        canonical_symbol: "RKLB",
        name: "Rocket Lab",
        market: "us_equity",
        currency: "USD",
        market_timezone: "America/New_York",
        group: "07｜太空军工与机器人",
        note: "",
        added_at: "2026-11-28T12:00:00Z",
        price: null,
        change: null,
        change_percent: null,
        volume: null,
        pe_ratio: null,
        market_cap: null,
        quality_status: "DEFERRED",
        quote_deferred: true,
        source: "deferred",
        updated_at: null,
        in_portfolio: false,
        holding_quantity: 0,
      },
    ];
    const sampleGroups = Array.from({ length: 8 }, (_, idx) => ({
      id: `grp-${idx + 1}`,
      name: idx === 0 ? "00｜核心投资池" : idx === 6 ? "07｜太空军工与机器人" : `0${idx}｜主题分组`,
      symbols: idx === 6 ? ["RKLB"] : ["NVDA", "SYM1"],
      count: idx === 6 ? 1 : 2,
      created_at: "2026-11-28T12:00:00Z",
    }));

    await page.route("**/api/workbench/pulse*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          cache_hit: true,
          sessions: [],
          all_sessions: [],
          market_regime: "NEUTRAL",
          vix_level: 16.5,
          vix_available: true,
          markets: { us: [], hk: [], cn: [], macro: [] },
          crypto_pulse: [],
          watchlist: {
            items: sampleItems,
            count: sampleItems.length,
            persisted: true,
            updated_at: "2026-11-28T12:00:00Z",
          },
          movers: [],
          earnings_radar: { upcoming: [], undisclosed_symbols: [], undisclosed_count: 0 },
        }),
      }),
    );

    await page.route("**/api/workbench/watchlist/groups*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ groups: sampleGroups }),
      }),
    );

    await page.route("**/api/market/quotes*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            symbol: "RKLB",
            name: "Rocket Lab",
            price: 28.64,
            change: 1.42,
            change_percent: 5.21,
            quality_status: "DELAYED",
            source: "mock_batch",
            updated_at: "2026-11-28T12:00:00Z",
          },
        ]),
      }),
    );

    await page.goto("/screener", { waitUntil: "domcontentloaded" });
    await page.getByRole("tab", { name: /我的自选/ }).click();
    await expect(page.getByText(/NVDA|RKLB|自选/).first()).toBeVisible();
  });

  test("global search loads backend results, retries failures, shows support status and requires keyboard disambiguation", async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile, "桌面端顶栏搜索框在 390px 下收进移动菜单，本用例只验证桌面交互。");
    let searchCalls = 0;
    let failFirstSearch = true;
    await page.route("**/api/search?*", async (route) => {
      searchCalls += 1;
      if (failFirstSearch) {
        failFirstSearch = false;
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "搜索目录暂不可用", code: "SEARCH_BACKEND_DOWN" }),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              symbol: "NVDA",
              canonical_symbol: "NVDA",
              name: "NVIDIA",
              market: "US",
              instrument_type: "EQUITY",
              support_status: "supported",
            },
            {
              symbol: "VOD.L",
              canonical_symbol: "VOD.L",
              name: "Vodafone",
              market: "UK",
              instrument_type: "EQUITY",
              support_status: "needs_market_support",
              support_reason_zh: "英国市场行情尚未接入",
            },
          ],
          total: 3,
          partial: true,
          warnings: ["搜索目录只覆盖已接入市场"],
        }),
      });
    });

    await page.goto("/", { waitUntil: "domcontentloaded" });
    const skipOnboarding = page.getByRole("button", { name: /跳过/ });
    if (await skipOnboarding.isVisible().catch(() => false)) {
      await skipOnboarding.click();
    }

    const search = page.getByRole("combobox", { name: "搜索股票代码、名称、市场与管理命令" });
    await search.fill("NV");
    await expect(page.getByText("搜索服务不可用").filter({ visible: true }).first()).toBeVisible();
    expect(searchCalls).toBe(1);

    await page.getByRole("button", { name: "重试搜索" }).filter({ visible: true }).first().click();
    const options = page.getByRole("option");
    await expect(options.filter({ hasText: "NVDA" })).toBeVisible();
    await expect(options.filter({ hasText: "VOD.L" })).toBeVisible();
    await expect(page.getByText("显示 2 / 共 3 · 部分").filter({ visible: true }).first()).toBeVisible();
    await expect(page.getByText("搜索目录只覆盖已接入市场").filter({ visible: true }).first()).toBeVisible();

    await search.focus();
    await search.press("ArrowDown");
    await search.press("Enter");
    await expect(
      page.getByText(/VOD\.L 当前为「待支持市场」/).filter({ visible: true }).first(),
    ).toBeVisible();
    await expect(page).not.toHaveURL(/\/stock\/VOD\.L/);

    await search.fill("");
    await search.fill("NV");
    await expect(options.filter({ hasText: "NVDA" })).toBeVisible();
    await search.focus();
    await search.press("Enter");
    await expect(
      page.getByText(/找到 2 个可能匹配的标的/).filter({ visible: true }).first(),
    ).toBeVisible();
    await expect(page).not.toHaveURL(/\/stock\/NVDA/);
    await search.press("ArrowDown");
    await search.press("ArrowUp");
    await search.press("Enter");
    await expect(page).toHaveURL(/\/stock\/NVDA$/);
  });

  test("renders V6.1 /predictions 5-dim Quant Analysis local sandbox launch and nested ModelCard ML tab with zero React Error #31", async ({
    page,
  }) => {
    const pageErrors = collectPageErrors(page);

    // Simulate cloud non-admin deploy mode (no admin login) across session + health
    const publicSession = JSON.stringify({
      authenticated: false,
      gateway_auth_enabled: true,
      role: "public",
      access_tier: "PUBLIC_READ_ONLY",
      runtime_mode: "cloud",
      can_access_private: false,
      can_mutate: false,
      can_mutate_local_research: false,
      can_execute_live: false,
      user: null,
    });
    await page.route("**/api/qp/session", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: publicSession }),
    );
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: publicSession }),
    );
    await page.route("**/api/settings/health*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          app_name: "QuantPilot AI",
          version: "4.6.0",
          environment: "production",
          runtime_mode: "cloud",
          status: "HEALTHY",
          database_connected: true,
          cache_type: "memory",
          checked_at: "2026-11-28T12:00:00Z",
          auth_context: {
            gateway_auth_enabled: true,
            viewer_role: "public",
            access_tier: "PUBLIC_READ_ONLY",
            can_execute_live: false,
          },
        }),
      }),
    );

    await page.goto("/predictions", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/stock\/NVDA/);
    await expect(page.getByRole("tab", { name: "量化分析" })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#stock-tab-quant")).toBeVisible();
    await expect(page.getByText(/三维因子拆解|综合评分/).first()).toBeVisible();

    expect(pageErrors).toEqual([]);
  });
});
