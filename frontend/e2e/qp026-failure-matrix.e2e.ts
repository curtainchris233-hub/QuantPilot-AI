import { expect, test, type Page } from "@playwright/test";

type FailureKind = "401" | "403" | "500" | "timeout" | "empty";

type PageCase = {
  id: string;
  route: string;
  endpoint: string;
  errorState: RegExp;
  emptyState: RegExp;
};

const PUBLIC_SESSION = {
  authenticated: false,
  gateway_auth_enabled: true,
  role: "public",
  access_tier: "PUBLIC_READ_ONLY",
  runtime_mode: "cloud",
  can_access_private: false,
  can_mutate: false,
  can_mutate_local_research: false,
  can_manage_cloud: false,
  can_manage_paper_account: false,
  live_channel_enabled: false,
  can_execute_live: false,
  can_submit_live_order: false,
  requires_second_confirmation: true,
  live_restriction_reason: "LIVE_CAPABILITY_UNVERIFIED",
  user: null,
};

const PAGES: PageCase[] = [
  {
    id: "home",
    route: "/",
    endpoint: "/api/intelligence/news",
    errorState: /要闻暂不可用|暂无市场要闻|暂无可展示且可追溯来源的要闻/,
    emptyState: /暂无最新早报或市场要闻|暂无市场要闻|暂无可展示且可追溯来源的要闻|要闻暂不可用/,
  },
  {
    id: "screener",
    route: "/screener",
    endpoint: "/api/screener/scan",
    errorState: /筛选失败/,
    emptyState: /没有标的满足当前筛选门槛|筛选失败/,
  },
  {
    id: "stock_chart",
    route: "/stock/NVDA",
    endpoint: "/api/market/bars/NVDA",
    errorState: /K 线加载失败|暂不可用|不可用|失败/,
    emptyState: /暂无|不可用|失败/,
  },
  {
    id: "stock_research",
    route: "/stock/NVDA?tab=research",
    endpoint: "/api/research/NVDA",
    errorState: /无法生成 NVDA 研报|研报加载失败|暂不可用/,
    emptyState: /数据不可用|数据暂缺|暂无财报明细快照|无法生成 NVDA 研报/,
  },
  {
    id: "strategy",
    route: "/strategy?tab=single",
    endpoint: "/api/backtest/strategies",
    errorState: /策略列表加载失败/,
    emptyState: /策略列表加载失败|暂无|不可用/,
  },
  {
    id: "signals",
    route: "/signals",
    endpoint: "/api/engine/formal-signals",
    errorState: /信号账本读取失败/,
    emptyState: /信号账本读取失败|暂无|不可用/,
  },
  {
    id: "trading",
    route: "/trading",
    endpoint: "/api/engine/autopilot/status",
    errorState: /暂未能读取模拟交易总览状态|无法连接|加载失败/,
    emptyState: /暂无|不可用|加载失败|无法连接/,
  },
  {
    id: "settings",
    route: "/settings?tab=account",
    endpoint: "/api/settings/health",
    errorState: /健康检查失败|功能状态读取失败|检测失败|无法读取服务状态|公开只读 · 诊断受限/,
    emptyState: /状态未知|不可用|读取失败|健康检查失败|公开只读 · 诊断受限/,
  },
];

const FAILURES: FailureKind[] = ["401", "403", "500", "timeout", "empty"];

async function installFailure(
  page: Page,
  endpoint: string,
  failure: FailureKind,
): Promise<{ intercepted: () => number }> {
  let intercepted = 0;

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/qp/session") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(PUBLIC_SESSION),
      });
      return;
    }

    if (url.pathname !== endpoint) {
      await route.continue();
      return;
    }

    intercepted += 1;
    if (failure === "timeout") {
      await route.abort("timedout");
      return;
    }
    if (failure === "empty") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: "",
      });
      return;
    }
    await route.fulfill({
      status: Number(failure),
      contentType: "application/json",
      body: JSON.stringify({ detail: `QP-026 注入故障 ${failure}` }),
    });
  });

  return { intercepted: () => intercepted };
}

test.describe("QP-026 八页故障矩阵", () => {
  test.describe.configure({ mode: "serial" });

  for (const pageCase of PAGES) {
    for (const failure of FAILURES) {
      test(`${pageCase.id} · ${failure}`, async ({ page }, testInfo) => {
        test.skip(
          testInfo.project.name !== "desktop-1366x768",
          "故障矩阵只在桌面项目执行一次，避免同一组 40 例在移动项目重复。",
        );
        const pageErrors: string[] = [];
        page.on("pageerror", (error) => pageErrors.push(error.message));

        const failureController = await installFailure(page, pageCase.endpoint, failure);
        await page.goto(pageCase.route, {
          waitUntil: "domcontentloaded",
          timeout: 35_000,
        });

        await expect(page.locator("h1").first()).toBeVisible({ timeout: 20_000 });
        await expect
          .poll(() => failureController.intercepted(), { timeout: 20_000 })
          .toBeGreaterThan(0);

        const expected =
          failure === "empty" ? pageCase.emptyState : pageCase.errorState;
        await expect(page.locator("body")).toContainText(expected, { timeout: 15_000 });
        await expect
          .poll(() => page.locator('[aria-busy="true"]').count(), { timeout: 15_000 })
          .toBe(0);

        expect(
          pageErrors,
          `${pageCase.id} 在 ${failure} 下抛出未捕获页面异常`,
        ).toEqual([]);

        const metrics = await page.evaluate(() => ({
          title: document.title,
          h1: document.querySelector("h1")?.textContent?.trim() || "",
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
        }));
        expect(metrics.title.trim().length).toBeGreaterThan(0);
        expect(metrics.h1.trim().length).toBeGreaterThan(0);
        expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.innerWidth + 2);

        await testInfo.attach(`qp026-${pageCase.id}-${failure}.json`, {
          body: JSON.stringify(
            {
              page: pageCase.id,
              route: pageCase.route,
              endpoint: pageCase.endpoint,
              failure,
              intercepted: failureController.intercepted(),
              metrics,
              pageErrors,
            },
            null,
            2,
          ),
          contentType: "application/json",
        });
      });
    }
  }
});
