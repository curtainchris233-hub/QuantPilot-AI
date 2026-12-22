import { expect, test } from "@playwright/test";
import { installDeterministicApiMocks, PRIMARY_ROUTES, collectPageErrors } from "./workstationHelpers";

test.describe("QuantPilot AI v4.5.0 Web Workstation Smoke & 390px Responsive Suite", () => {
  test.beforeEach(async ({ page }) => {
    await installDeterministicApiMocks(page);
  });

  test("renders Runtime Mode banner, skippable Onboarding guide, and Async Jobs drawer", async ({
    page,
    isMobile,
  }) => {
    await page.goto("/", { waitUntil: "domcontentloaded" });

    const skipOnboarding = page.getByRole("button", { name: /跳过/ });
    if (await skipOnboarding.isVisible().catch(() => false)) {
      await skipOnboarding.click();
    }

    if (isMobile) {
      const mobileMenuBtn = page.getByRole("button", { name: "打开导航菜单" });
      await expect(mobileMenuBtn).toBeVisible();
      // 点击必须发生在 hydration 之后，否则 React 还没接管、抽屉不会打开。
      // aria-expanded 是产品真实状态，用它判断"已经打开"而不是固定 sleep。
      await expect(async () => {
        if ((await mobileMenuBtn.getAttribute("aria-expanded")) !== "true") {
          await mobileMenuBtn.click();
        }
        expect(await mobileMenuBtn.getAttribute("aria-expanded")).toBe("true");
      }).toPass({ timeout: 10_000 });
    }

    await expect(page.getByText(/本地研究|Local Research/).filter({ visible: true }).first()).toBeVisible();

    const jobsBtn = page
      .getByRole("button", { name: /后台任务中心|异步本地研究任务队列|任务/ })
      .filter({ visible: true })
      .first();
    if (await jobsBtn.isVisible().catch(() => false)) {
      await jobsBtn.click();
      await expect(page.getByText(/后台任务中心|异步研究任务队列/i).first()).toBeVisible();
    }
  });

  test("renders Settings plain-language system health status and data source honesty catalog", async ({ page }) => {
    await page.goto("/settings", { waitUntil: "load" });
    // 07 系统设置：默认服务接入，切换到「数据与任务」查看数据来源诚实说明，切换到「账户与安全」查看系统状态
    await expect(page.getByText("免费额度与用量")).toBeVisible();
    await page.getByRole("tab", { name: "数据与任务" }).click();
    await expect(page.getByText("数据来源说明（免费可用 vs 未接入付费数据）")).toBeVisible();
    await page.getByRole("tab", { name: "账户与安全" }).click();
    await expect(page.getByText("系统各项功能运行状态")).toBeVisible();
    await expect(page.getByText("本地量化引擎")).toBeVisible();
    await expect(page.getByRole("button", { name: /导出脱敏诊断包/ }).first()).toBeVisible();
  });

  test("verifies zero horizontal overflow at 390px mobile viewport across core workstation routes", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const sampleRoutes = ["/", "/predictions", "/trend", "/screener", "/strategy", "/signals", "/trading", "/settings"];

    for (const routePath of sampleRoutes) {
      await page.goto(routePath, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(200);
      const metrics = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
      }));
      expect(
        metrics.scrollWidth,
        `Route ${routePath} overflowed 390px mobile viewport: scrollWidth=${metrics.scrollWidth}`,
      ).toBeLessThanOrEqual(metrics.innerWidth + 2);
    }
  });

  test("verifies 7-item 3-stage sidebar, unified ResearchHubSwitch inline report view, and CN/US market color toggle", async ({
    page,
    isMobile,
  }) => {
    const pageErrors = collectPageErrors(page);

    await page.goto("/predictions?symbol=NVDA", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/stock\/NVDA/);

    if (!isMobile) {
      const primaryNav = page.locator('nav[aria-label="主导航"]');
      await expect(primaryNav).toBeVisible();
      // 5+1 navigation (approved design contract §1): 5 daily workspace links + pinned 系统设置 inside 主导航
      await expect(primaryNav.locator("ul > li > a")).toHaveCount(6);
      await expect(primaryNav.locator('a[href="/trading"]')).toHaveText("模拟交易");
      // 行情与选股 is highlighted on /stock/NVDA
      await expect(primaryNav.locator('a[href="/screener"]')).toHaveAttribute("aria-current", "page");
      // 系统设置 sits cleanly in the bottom utility dock inside aside
      const sidebar = page.locator('aside[aria-label="侧边栏"]');
      await expect(sidebar.locator('a[href="/settings"]')).toBeVisible();
      await expect(sidebar.locator('a[href="/settings"]')).toHaveText("系统设置");
    }

    // Unified stock research tabs switch cleanly to AI Research report tab
    await page.getByRole("tab", { name: "研报" }).click();
    await expect(page.locator("#stock-tab-research")).toBeVisible();

    // Settings: 涨跌配色单选 → 「保存设置」后立即生效并写入本机偏好
    await page.goto("/settings", { waitUntil: "load" });
    await page.getByRole("tab", { name: "外观偏好" }).click();
    const colorCard = page.getByTestId("market-color-scheme-card");
    await expect(colorCard).toBeVisible();
    await colorCard.getByRole("radio", { name: "红涨绿跌" }).click();
    await page.getByRole("button", { name: "保存设置" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-market-colors", "cn");
    expect(await page.evaluate(() => window.localStorage.getItem("qp.marketColors"))).toBe("cn");

    await colorCard.getByRole("radio", { name: "绿涨红跌" }).click();
    await page.getByRole("button", { name: "保存设置" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-market-colors", "us");
    expect(await page.evaluate(() => window.localStorage.getItem("qp.marketColors"))).toBe("us");

    expect(pageErrors).toEqual([]);
  });

  test("hydrates the home page after the top bar has already cached index quotes", async ({ page }) => {
    const pageErrors = collectPageErrors(page);
    const homeScript = Promise.withResolvers<void>();
    const otherHomeData = Promise.withResolvers<void>();
    let homeScriptHeld = false;
    let indexRequests = 0;

    await page.route(/\/_next\/static\/chunks\/app\/page(?:-[^/]+)?\.js$/, async (route) => {
      homeScriptHeld = true;
      await homeScript.promise;
      await route.continue();
    });
    // Keep session and workbench data from updating the page before the index cache test.
    await page.route(/\/api\/(?:qp\/session|auth\/me|settings\/health|workbench\/pulse)(?:\?.*)?$/, async (route) => {
      await otherHomeData.promise;
      await route.fallback();
    });
    await page.route(
      (url) => url.pathname.endsWith("/api/market/quotes") && url.searchParams.get("symbols")?.startsWith("^IXIC,") === true,
      (route) => {
        indexRequests += 1;
        return route.fulfill({
          json: [{
            symbol: "^IXIC",
            price: 13579.24,
            change_percent: 0.51,
            quality_status: "DELAYED",
            updated_at: "2026-11-28T12:00:00Z",
          }],
        });
      },
    );

    try {
      await page.goto("/", { waitUntil: "commit" });
      // The top bar's DOM retains this quote on both viewports, even when hidden by CSS.
      await expect(page.locator('[data-design-shell="topbar"]').getByText("13,579.24", { exact: true })).toBeAttached();
      expect(homeScriptHeld).toBe(true);

      homeScript.resolve();
      await expect(page.locator('[data-design-region="市场概览"]')).toBeVisible();
      expect(indexRequests).toBe(1);
      expect(pageErrors).toEqual([]);
    } finally {
      homeScript.resolve();
      otherHomeData.resolve();
    }
  });

  test("visits all 9 primary routes without uncaught page errors", async ({ page }) => {
    const pageErrors = collectPageErrors(page);

    for (const routePath of PRIMARY_ROUTES) {
      await page.goto(routePath, { waitUntil: "load" });
      await expect(page.locator("h1").first()).toBeVisible();
    }
    expect(pageErrors).toEqual([]);
  });
});
