import { expect, test } from "@playwright/test";
import { installDeterministicApiMocks, collectPageErrors } from "./workstationHelpers";

test.describe("QuantPilot AI v4.5.0 Web Workstation Smoke & 390px Responsive Suite", () => {
  test.beforeEach(async ({ page }) => {
    await installDeterministicApiMocks(page);
  });

  test("renders V5.4 4-step strategy workflow, K-line Indicator V2 & ledger signal overlay", async ({
    page,
  }, testInfo) => {
    // 1. /strategy: 回测视图顶端「创建规则 → 历史回测 → 样本外验证 → 模拟交易」验证流程 + 左配置右结果
    //    设计基准：docs/design/approved/reference/04-strategy.png（旧的四张大卡片说明已被批准设计替换）
    await page.goto("/strategy?tab=walk_forward", { waitUntil: "domcontentloaded" });
    const validationFlow = page.getByRole("region", { name: "验证流程" });
    await expect(validationFlow).toBeVisible();
    for (const step of ["创建规则", "历史回测", "样本外验证", "模拟交易"]) {
      await expect(validationFlow.getByText(step, { exact: true })).toBeVisible();
    }
    await expect(page.locator('[data-design-region="回测配置"]')).toBeVisible();
    await expect(page.locator('[data-design-region="回测结果"]')).toBeVisible();
    await expect(page.getByRole("button", { name: "运行样本外检验", exact: true })).toBeVisible();

    // 2. /trend redirects to unified /stock/NVDA with real timeframe controls (1小时/4小时/日线/周线/月线) & chart canvas
    await page.goto("/trend?symbol=NVDA", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/stock\/NVDA/);
    await expect(page.locator('[data-design-region="K线走势"]')).toBeVisible();
    await expect(page.getByRole("tab", { name: "日线", exact: true }).first()).toBeVisible();
    await expect(page.getByRole("tab", { name: "4小时", exact: true }).first()).toBeVisible();
  });

  test("runs V5.5 Autonomous Shadow Autopilot & Resend alerts in non-admin cloud deploy mode without crashes or login lockouts", async ({
    page,
  }) => {
    const pageErrors = collectPageErrors(page);

    // Override session + health + reachability to simulate Vercel production cloud deploy WITHOUT admin login
    await page.route("**/api/qp/session", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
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
        }),
      }),
    );
    await page.route("**/api/settings/health", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          app_name: "QuantPilot AI",
          version: "4.5.0",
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
          subsystems_v2: {
            auth: { status: "OK", label_zh: "云端公开", detail: "PUBLIC_READ_ONLY" },
            local_engine: { status: "OK", label_zh: "引擎在线", detail: "v4.5.0" },
            data_feeds: { status: "OK", label_zh: "行情源就绪" },
            cloud_api: { status: "OK", label_zh: "云端在线" },
            background_scan: { status: "OK", label_zh: "后台扫描就绪" },
            daily_report_scheduler: { status: "OK", label_zh: "定时调度就绪" },
            notification_channels: { status: "OK", label_zh: "Resend 就绪" },
            broker_execution: { status: "DISABLED", label_zh: "实盘已锁定" },
            database: { status: "OK", label_zh: "数据库正常" },
          },
        }),
      }),
    );
    await page.route("**/api/settings/reachability", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "REACHABLE",
          version: "4.5.0",
          runtime_mode: "cloud",
          access_tier: "PUBLIC_READ_ONLY",
          gateway_auth_enabled: true,
          viewer_role: "public",
          stages: {
            api_process: { ok: true },
            database: { ok: true, latency_ms: 1.5 },
            cache: { ok: true, latency_ms: 0.4 },
          },
          total_latency_ms: 3.8,
          checked_at: "2026-11-28T12:00:00Z",
        }),
      }),
    );

    // 1. Home `/` immediately displays the action-first 4-row layout including 模拟盘摘要
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("模拟盘摘要")).toBeVisible();
    await expect(page.getByText("虚拟权益")).toBeVisible();

    // 2. `/signals` opens directly into 4 unified tabs & consensus view (without duplicate cockpit)
    await page.goto("/signals", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "信号与提醒", level: 1 })).toBeVisible();
    await expect(page.getByRole("tab", { name: /交易机会/ })).toBeVisible();
    await expect(page.getByTestId("shadow-alpha-arena-panel")).toBeVisible();

    // 3. `/trading` opens directly into visitor Shadow hub with explicit Admin Login banner
    await page.goto("/trading", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: /模拟交易/, level: 1 })).toBeVisible();
    await expect(page.locator("main").getByText(/实盘关闭|模拟盘/).first()).toBeVisible();
    await expect(page.getByTestId("page-admin-login-banner")).toBeVisible();
    const overviewTab = page.getByRole("tab", { name: "组合总览与持仓" });
    await expect(overviewTab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("shadow-autopilot-cockpit")).toBeVisible();
    // Switch to 2nd tab「多策略竞技榜单」in-place (no full page reload) and verify arena panel
    await page.evaluate(() => {
      (window as unknown as { __qpTradingNoReloadMarker?: string }).__qpTradingNoReloadMarker = "alive";
    });
    const arenaTab = page.getByRole("tab", { name: "多策略竞技榜单" });
    await arenaTab.click();
    await expect(arenaTab).toHaveAttribute("aria-selected", "true");
    expect(
      await page.evaluate(
        () => (window as unknown as { __qpTradingNoReloadMarker?: string }).__qpTradingNoReloadMarker,
      ),
    ).toBe("alive");
    const arenaPanel = page.getByTestId("shadow-alpha-arena-panel");
    await expect(arenaPanel).toBeVisible();
    await expect(arenaPanel.getByText("影子盘竞技场 · 多策略共识焦点与优胜劣汰")).toBeVisible();
    await expect(arenaPanel.getByText("多策略共振看多").first()).toBeVisible();
    // Public visitor must NOT see admin-only digest trigger
    await expect(arenaPanel.getByRole("button", { name: "发送精选速报邮件" })).toHaveCount(0);

    // 4. `/settings` shows Admin Login banner + email status card (without exposing visitor write form)
    await page.goto("/settings", { waitUntil: "load" });
    await expect(page.getByTestId("page-admin-login-banner")).toBeVisible();
    await page.getByRole("tab", { name: "邮件与提醒" }).click();
    await expect(page.getByRole("heading", { name: /交易机会邮件提醒/ }).first()).toBeVisible();
    await expect(page.getByTestId("resend-vault-form")).toHaveCount(0);

    // 5. V6.0 `/strategy?tab=copilot`: visitor runs 1x+2x backtest and saves to local browser sandbox
    await page.goto("/strategy?tab=copilot", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("自然语言策略生成")).toBeVisible();
    await page.getByRole("button", { name: "立即生成策略并跑历史回测" }).click();
    await expect(page.getByTestId("copilot-draft-result")).toBeVisible();
    await expect(
      page.getByTestId("copilot-draft-result").getByText("+18.60%", { exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "一键固化并投入自动影子虚拟盘" }).click();
    await expect(page.getByText(/已保存至浏览器本地模拟沙箱/).first()).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("renders V7.2 orthogonal strategy matrix and shadow parity governance panels cleanly", async ({
    page,
  }) => {
    const pageErrors = collectPageErrors(page);

    // 1. /strategy?tab=portfolio — 5-pillar orthogonal strategy matrix + heatmap + 1-click load
    await page.goto("/strategy?tab=portfolio", { waitUntil: "load" });
    const matrix = page.getByTestId("orthogonal-strategy-matrix-panel");
    await expect(matrix).toBeVisible();
    await expect(matrix).toContainText("实证通过");
    await expect(matrix).toContainText("谨慎观察");

    await matrix.getByRole("button", { name: /查看策略相关性热图/ }).click();
    await expect(matrix).toContainText("跨策略日收益相关性矩阵热图");

    await matrix.getByRole("button", { name: /查看五维机理/ }).first().click();
    await expect(matrix).toContainText("五维现代策略机理拆解");

    await matrix.getByRole("button", { name: /一键载入组合回测/ }).first().click();
    await expect(page.locator("body")).toContainText("美股大类资产双动量轮动");

    // 2. /trading?tab=shadow — accelerated replay parity + institutional governance audit log
    await page.goto("/trading?tab=shadow", { waitUntil: "load" });
    const parityAudit = page.getByTestId("shadow-parity-and-audit-panel");
    await expect(parityAudit).toBeVisible();
    await expect(parityAudit).toContainText("冷静期观察");

    await parityAudit.getByRole("button", { name: /一键执行历史回放核验/ }).click();
    await expect(parityAudit).toContainText("同源一致");
    await expect(parityAudit).toContainText("1.8 基点");

    await parityAudit.getByRole("button", { name: /演练巡检/ }).click();
    await expect(parityAudit).toContainText("本次赛马守护演练完成");

    // 3. /signals — compact institutional guardrails strip
    await page.goto("/signals", { waitUntil: "load" });
    const compactStrip = page.getByTestId("shadow-governance-compact-strip");
    await expect(compactStrip).toBeVisible();
    await expect(compactStrip).toContainText("连续 3 日冷静期");
    await expect(compactStrip).toContainText("严禁触碰实盘");

    expect(pageErrors).toEqual([]);
  });
});
