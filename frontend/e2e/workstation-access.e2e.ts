import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { isRetiredApi } from "./fixtures/workstation/workbench";
import { installDeterministicApiMocks, collectPageErrors } from "./workstationHelpers";

test.describe("QuantPilot AI v4.5.0 Web Workstation Smoke & 390px Responsive Suite", () => {
  test.beforeEach(async ({ page }) => {
    await installDeterministicApiMocks(page);
  });

  test("retired onchain deep link opens isolated books without calling retired endpoints", async ({ page }) => {
    const calls: string[] = [];
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (isRetiredApi(path)) {
        calls.push(path);
      }
    });
    for (const path of ["/trading", "/trading?tab=onchain"]) {
      await page.goto(path, { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("tab", { name: "三账本组合", selected: true })).toBeVisible();
      await expect(page.getByText(/实盘下单永久锁闭/).first()).toBeVisible();
      await expect(page.getByRole("button", { name: "链上现货六维风控" })).toHaveCount(0);
    }
    expect(calls).toEqual([]);
  });

  test("delivers V7.0 UX + Admin Security Boundaries: CNY/USD toggle, Local Watchlist, Public Brief/Monitor, and Admin-Only Encrypted Email Vault", async ({
    page,
  }) => {
    const pageErrors = collectPageErrors(page);

    let viewerIsAdmin = false;
    const buildSessionBody = () =>
      JSON.stringify(
        viewerIsAdmin
          ? {
              authenticated: true,
              gateway_auth_enabled: true,
              role: "admin",
              access_tier: "ADMIN",
              runtime_mode: "cloud",
              can_access_private: true,
              can_mutate: true,
              can_mutate_local_research: true,
              can_execute_live: false,
              user: { name: "Admin", email: "admin@example.com", role: "admin" },
            }
          : {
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
            },
      );

    await page.route("**/api/qp/session", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: buildSessionBody() }),
    );
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: buildSessionBody() }),
    );
    await page.route("**/settings/health*", (route) =>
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
            viewer_role: viewerIsAdmin ? "admin" : "public",
            access_tier: viewerIsAdmin ? "ADMIN" : "PUBLIC_READ_ONLY",
            can_execute_live: false,
          },
          subsystems_v2: {
            auth: { status: "OK", label_zh: viewerIsAdmin ? "管理员模式" : "云端公开", detail: viewerIsAdmin ? "ADMIN" : "PUBLIC_READ_ONLY" },
            local_engine: { status: "OK", label_zh: "引擎在线" },
            data_feeds: { status: "OK", label_zh: "行情源就绪" },
            cloud_api: { status: "OK", label_zh: "云端在线" },
            background_scan: { status: "OK", label_zh: "后台扫描就绪" },
            daily_report_scheduler: { status: "OK", label_zh: "定时调度就绪" },
            notification_channels: { status: "OK", label_zh: "邮件提醒就绪" },
            broker_execution: { status: "DISABLED", label_zh: "实盘已锁定" },
            database: { status: "OK", label_zh: "数据库正常" },
          },
        }),
      }),
    );
    await page.route("**/settings/reachability*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "REACHABLE",
          version: "4.6.0",
          runtime_mode: "cloud",
          access_tier: viewerIsAdmin ? "ADMIN" : "PUBLIC_READ_ONLY",
          gateway_auth_enabled: true,
          viewer_role: viewerIsAdmin ? "admin" : "public",
          stages: { api_process: { ok: true }, database: { ok: true }, cache: { ok: true } },
          total_latency_ms: 3.2,
          checked_at: "2026-11-28T12:00:00Z",
        }),
      }),
    );

    // 1. Visitor Home `/`: default CNY + CNY/USD toggle + Local Browser Watchlist + Zero-lockwall News Impact Analysis
    await page.goto("/", { waitUntil: "load" });
    const skipOnboarding = page.getByRole("button", { name: /跳过/ });
    if (await skipOnboarding.isVisible().catch(() => false)) {
      await skipOnboarding.click();
    }

    await page.goto("/trading?tab=shadow", { waitUntil: "load" });
    const cockpit = page.getByTestId("shadow-autopilot-cockpit");
    await expect(cockpit).toBeVisible();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(CNY\)/)).toBeVisible();
    await cockpit.getByRole("button", { name: "USD $" }).click();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(USD\)/)).toBeVisible();
    await cockpit.getByRole("button", { name: "CNY ¥" }).click();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(CNY\)/)).toBeVisible();

    // 2. Visitor `/signals`: 4-tab plain-Chinese layout + Public Brief & Monitor
    await page.goto("/signals", { waitUntil: "load" });
    await expect(page.getByRole("tab", { name: /交易机会/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /风险预警/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /每日早报/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /历史验证/ })).toBeVisible();

    await page.getByRole("tab", { name: /每日早报/ }).click();
    const briefPanel = page.getByTestId("shadow-daily-brief-panel");
    await expect(briefPanel).toBeVisible();
    await expect(briefPanel.getByText("今日实战早晚报 · 模拟交易（影子盘）与精选机会")).toBeVisible();
    await expect(briefPanel.getByText(/多头顺势 · 聚焦共振龙头/).first()).toBeVisible();

    await page.getByRole("tab", { name: /风险预警/ }).click();
    const monitorPanel = page.getByTestId("shadow-monitor-panel");
    await expect(monitorPanel).toBeVisible();
    await expect(monitorPanel.getByText("跨市场盘中异动与自动影子盘监控")).toBeVisible();
    await expect(monitorPanel.getByText(/NVDA 新开仓买入/).first()).toBeVisible();

    // 3. Admin session: Single-source Encrypted Email Vault on `/settings` (邮件与提醒 → 服务接入) + Autopilot Run & Arena Digest on `/trading`
    viewerIsAdmin = true;
    await page.goto("/settings", { waitUntil: "load" });
    await page.getByRole("tab", { name: "邮件与提醒" }).click();
    // 审计修复：无服务端支持的「推送频率/免打扰/频道开关」已移除，改为诚实说明 + 只展示真实回执
    await expect(page.getByText("推送节奏与防打扰（服务端当前为固定策略）")).toBeVisible();
    await expect(page.getByText("这里没有可保存的推送偏好")).toBeVisible();
    await expect(page.getByRole("button", { name: "保存推送策略" })).toHaveCount(0);
    await expect(page.getByTestId("resend-vault-form")).toHaveCount(0);
    await page.getByRole("button", { name: "前往服务接入配置密钥" }).click();
    const vaultForm = page.getByTestId("resend-vault-form");
    await expect(vaultForm).toBeVisible();
    await vaultForm.getByLabel("Resend 密钥").fill("re_example_placeholder");
    await vaultForm.getByRole("button", { name: "保存" }).click();
    await expect(page.getByText(/已加密安全保存/).first()).toBeVisible();

    await page.goto("/trading?tab=shadow", { waitUntil: "load" });
    await page.getByRole("button", { name: "立即更新行情并模拟下单" }).click();
    await expect(
      page.getByTestId("shadow-autopilot-cockpit").getByText(/自动影子盘推演完成/),
    ).toBeVisible();
    const adminArena = page.getByTestId("shadow-alpha-arena-panel");
    await adminArena.getByRole("button", { name: "发送精选速报邮件" }).click();
    await expect(
      adminArena.getByText(/影子盘竞技场与共识精选速报已通过 resend 发往收件箱/).first(),
    ).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("verifies public visitor 0-403 & 0-console-error across 7 primary routes, 4-point Admin Login visibility, /signals?tab=risk & /research redirect", async ({
    page,
    isMobile,
  }) => {
    const pageErrors = collectPageErrors(page);
    const consoleErrors: string[] = [];
    const forbiddenResponses: string[] = [];

    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("response", (res) => {
      if (res.status() === 403) forbiddenResponses.push(`${res.status()} ${res.url()}`);
    });

    const publicSessionBody = JSON.stringify({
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
      route.fulfill({ status: 200, contentType: "application/json", body: publicSessionBody }),
    );
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: publicSessionBody }),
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
    // Explicitly enforce 403 on admin-only endpoints to prove public visitor pages NEVER call them
    for (const adminOnly of [
      "**/api/trend/scorecard*",
      "**/api/sync/handshake*",
      "**/api/tasks*",
      "**/api/engine/shadow-arena/governance-cycle*",
      "**/api/engine/deployments/*/replay-parity*",
    ]) {
      await page.route(adminOnly, (route) =>
        route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "ADMIN_REQUIRED" }) }),
      );
    }

    // 1. 4-point Admin Login CTA visibility on Home `/`
    await page.goto("/", { waitUntil: "domcontentloaded" });
    if (!isMobile) {
      await expect(page.getByTestId("sidebar-admin-login")).toBeVisible();
      // 顶栏管理员入口已按批准设计收进账号菜单（Navbar 顶栏只保留搜索/通知/账号）
      await page.getByTestId("topbar-account-menu").click();
      await expect(page.getByTestId("topbar-admin-login")).toBeVisible();
      await page.keyboard.press("Escape");
    } else {
      await page.getByRole("button", { name: "打开导航菜单" }).click();
      await expect(page.getByTestId("mobile-admin-login")).toBeVisible();
      await page.keyboard.press("Escape");
    }

    // 2. Visit all 7 primary routes + /settings as public visitor with ZERO 403s
    for (const routePath of ["/", "/screener", "/trend", "/predictions", "/strategy", "/signals", "/trading", "/settings"]) {
      await page.goto(routePath, { waitUntil: "load" });
      await expect(page.locator("h1").first()).toBeVisible();
    }

    // 3. `/signals?tab=risk` deep link lands on risk focus banner
    await page.goto("/signals?tab=risk", { waitUntil: "load" });
    await expect(page.getByTestId("signals-risk-focus-banner")).toBeVisible();

    // 4. `/research?symbol=NVDA` redirects to `/stock/NVDA?tab=report`
    await page.goto("/research?symbol=NVDA", { waitUntil: "load" });
    await expect(page).toHaveURL(/\/stock\/NVDA\?.*tab=report/);

    expect(forbiddenResponses).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("enforces per-request nonce CSP without unsafe-inline in script-src and passes WCAG 2.2 AA axe-core audit with 0 critical/serious violations", async ({
    page,
  }, testInfo) => {
    // 全矩阵（7 页 × 浅/深 × 1366/390 = 28 次扫描）需要远超默认 45s；本用例自行切换视口，
    // 因此不再在 mobile 项目里重复跑一遍。
    test.setTimeout(300_000);
    test.skip(
      testInfo.project.name === "mobile-390x844",
      "全矩阵已在本用例内覆盖 390×844 视口，无需在移动项目重复执行",
    );
    const cspErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error" && /Content Security Policy|CSP/i.test(msg.text())) {
        cspErrors.push(msg.text());
      }
    });

    const firstResp = await page.goto("/", { waitUntil: "domcontentloaded" });
    expect(firstResp).not.toBeNull();
    const cspHeader = firstResp?.headers()["content-security-policy"] || "";
    expect(cspHeader).toContain("script-src");
    expect(cspHeader).toMatch(/script-src[^;]*'nonce-[A-Za-z0-9+/=]+'/);
    expect(cspHeader).not.toMatch(/script-src[^;]*'unsafe-inline'/);
    const secondResp = await page.goto("/screener", { waitUntil: "domcontentloaded" });
    const cspHeader2 = secondResp?.headers()["content-security-policy"] || "";
    expect(cspHeader2).toMatch(/script-src[^;]*'nonce-[A-Za-z0-9+/=]+'/);
    expect(cspHeader2).not.toEqual(cspHeader);

    // ── 全矩阵 WCAG 2.2 AA 扫描 ────────────────────────────────────────────
    // 回归背景（t35 验收发现的漏检）：旧门禁只扫 5 条路由、只有浅色、只用一个默认视口，
    // 因此「Pill/Badge 中性态 bg-track + text-inkSoft（深色 4.41:1）」「选中市场卡标题
    // bg-accentSoft + text-muted（深色 3.93:1）」「来源标签 text-muted/80（深色 4.27:1）」
    // 三处对比度不足都没有被拦住。现在改为 7 页 × 浅/深 × 1366/390 全矩阵，
    // 并且只在「数据/骨架已渲染稳定」之后采样，避免把加载态当成最终配色。
    const AUDIT_ROUTES = ["/", "/screener", "/stock/NVDA", "/strategy", "/signals", "/trading", "/settings"];
    const AUDIT_VIEWPORTS = [
      { id: "1366x768", width: 1366, height: 768 },
      { id: "390x844", width: 390, height: 844 },
    ] as const;
    const AUDIT_THEMES = ["light", "dark"] as const;

    const blockingOf = (violations: Awaited<ReturnType<AxeBuilder["analyze"]>>["violations"]) =>
      violations
        .filter((v) => v.impact === "critical" || v.impact === "serious")
        .map((v) => ({
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 160)),
        }));

    const auditFailures: Array<{ route: string; theme: string; viewport: string; violations: unknown }> = [];

    // 主题必须落盘后再整页装载（应用只读 localStorage，不跟随系统）
    await page.goto("/", { waitUntil: "domcontentloaded" });

    for (const theme of AUDIT_THEMES) {
      await page.evaluate((t) => {
        try {
          window.localStorage.setItem("qp.theme", t);
        } catch {
          /* storage disabled */
        }
      }, theme);

      for (const viewport of AUDIT_VIEWPORTS) {
        await page.setViewportSize({ width: viewport.width, height: viewport.height });

        for (const routePath of AUDIT_ROUTES) {
          await page.goto(routePath, { waitUntil: "domcontentloaded" });
          // 等骨架与数据渲染稳定：一级标题可见 + 网络静默 + 无 aria-busy 元素
          await expect(page.locator('[data-design-shell="main"] h1').first()).toBeVisible();
          await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => undefined);
          await expect(page.locator('[data-design-shell="main"] [aria-busy="true"]')).toHaveCount(0, {
            timeout: 8_000,
          }).catch(() => undefined);
          // 主题确实生效（否则整轮扫描会重复测同一个主题）
          expect(
            await page.evaluate(() => document.documentElement.classList.contains("dark")),
            `主题未生效：${theme} / ${routePath}`,
          ).toBe(theme === "dark");

          // 入场动画会让元素在采样瞬间处于半透明，axe 会把混合色当真实颜色误报；
          // 这里只停掉动画与过渡，不改 opacity 等真实样式。
          await page.addStyleTag({
            content: "*,*::before,*::after{animation:none !important;transition:none !important}",
          });
          await page.waitForTimeout(250);

          const results = await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
            .analyze();
          const blocking = blockingOf(results.violations);
          if (blocking.length > 0) {
            auditFailures.push({ route: routePath, theme, viewport: viewport.id, violations: blocking });
          }
        }
      }
    }

    expect(auditFailures, "WCAG 2.2 AA critical/serious violations（7 页 × 浅/深 × 1366/390）").toEqual([]);

    expect(cspErrors).toEqual([]);
  });
});
