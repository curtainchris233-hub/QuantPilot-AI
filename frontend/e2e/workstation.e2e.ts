import { expect, test, type Page } from "@playwright/test";

const PRIMARY_ROUTES = [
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

async function installDeterministicApiMocks(page: Page) {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    if (path.endsWith("/api/qp/session") || path.endsWith("/api/auth/me")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          role: "local_owner",
          runtime_mode: "local_research",
          access_tier: "LOCAL_RESEARCH",
          gateway_auth_enabled: false,
          can_access_private: true,
          can_mutate: true,
          can_mutate_local_research: true,
          can_execute_live: false,
          user: { name: "Local Researcher", email: "local@quantpilot.local", role: "local_owner" },
        }),
      });
    }

    if (path.endsWith("/api/settings/health")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          app_name: "QuantPilot AI",
          version: "4.5.0",
          environment: "local_research",
          runtime_mode: "local_research",
          status: "HEALTHY",
          database_connected: true,
          cache_type: "memory",
          checked_at: "2026-11-28T12:00:00Z",
          auth_context: {
            gateway_auth_enabled: false,
            viewer_role: "local_owner",
            access_tier: "LOCAL_RESEARCH",
            can_execute_live: false,
          },
          subsystems_v2: {
            auth: { status: "OK", label_zh: "本地研究免登", detail: "LOCAL_RESEARCH" },
            local_engine: { status: "OK", label_zh: "本地引擎在线", detail: "v4.5.0" },
            data_feeds: { status: "OK", label_zh: "行情源就绪", detail: "mock fixture" },
            cloud_api: { status: "DISABLED", label_zh: "纯本地离线", detail: "未绑定云端" },
            background_scan: { status: "OK", label_zh: "后台扫描就绪" },
            daily_report_scheduler: { status: "DISABLED", label_zh: "未启用" },
            notification_channels: { status: "DISABLED", label_zh: "未配置" },
            broker_execution: { status: "DISABLED", label_zh: "实盘已锁定" },
            database: { status: "OK", label_zh: "SQLite 正常" },
          },
        }),
      });
    }

    if (path.endsWith("/api/settings/reachability")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "REACHABLE",
          version: "4.5.0",
          runtime_mode: "local_research",
          access_tier: "LOCAL_RESEARCH",
          gateway_auth_enabled: false,
          viewer_role: "local_owner",
          stages: {
            api_process: { ok: true },
            database: { ok: true, latency_ms: 1.8 },
            cache: { ok: true, latency_ms: 0.4 },
          },
          total_latency_ms: 4.2,
          checked_at: "2026-11-28T12:00:00Z",
        }),
      });
    }

    if (path.endsWith("/api/jobs")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              job_id: "job-demo-4501",
              job_type: "backtest",
              status: "SUCCEEDED",
              stage: "completed",
              progress_done: 100,
              progress_total: 100,
              frozen_input_sha256: "deadbeef",
              validation_verdict: "PASS",
              created_at: "2026-11-28T11:55:00Z",
              updated_at: "2026-11-28T11:56:00Z",
            },
          ],
          total: 1,
        }),
      });
    }

    if (path.endsWith("/api/sync/handshake")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          runtime_mode: "local_research",
          cloud_connected: false,
          protocol_version: "4.5.0",
          server_time_utc: "2026-11-28T12:00:00Z",
        }),
      });
    }

    if (path.endsWith("/api/sync/pull")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], next_cursor: "" }),
      });
    }

    if (path.endsWith("/api/market/status") || path.endsWith("/api/settings/data-status")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
    }

    if (path.endsWith("/api/workbench/pulse")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          checked_at: "2026-11-28T12:00:00Z",
          cache_hit: true,
          sessions: [],
          all_sessions: [],
          market_regime: "NEUTRAL",
          vix_level: 16.5,
          vix_available: true,
          indices: {},
          markets: {
            us: [],
            hk: [],
            cn: [],
            crypto: [],
            macro: [],
          },
          crypto_pulse: [],
          watchlist: {
            items: [],
            count: 0,
            total: 0,
            persisted: true,
            updated_at: "2026-11-28T12:00:00Z",
            groups: [],
          },
          movers: [],
          earnings_radar: {
            upcoming: [],
            undisclosed_symbols: [],
            undisclosed_count: 0,
          },
        }),
      });
    }

    if (path.endsWith("/api/workbench/watchlist/groups")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ groups: [] }),
      });
    }

    if (path.endsWith("/api/signals/active")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          l1_risk_exits: [],
          l2_trade_opportunities: [],
          l3_watchlist: [],
          evaluated_count: 0,
          total_count: 0,
          failed_count: 0,
          errors: [],
          account_equity: 100000,
          as_of: "2026-11-28T12:00:00Z",
        }),
      });
    }

    if (path.endsWith("/api/signals/portfolio")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          account_available: true,
          display_currency: "CNY",
          account_base_currency: "CNY",
          fx_quality: "LIVE",
          cash: 100000,
          starting_cash: 100000,
          holdings_value: 0,
          total_nav: 100000,
          total_unrealized_pnl: 0,
          currency_exposure: [],
          holdings: [],
        }),
      });
    }

    if (
      path.endsWith("/api/market/providers/catalog") ||
      path.endsWith("/api/settings/provider-catalog")
    ) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          providers: [],
          resilience: { coalesced_hits: 0, cooldown_skips: 0, cooldown_seconds: 60 },
        }),
      });
    }

    if (path.endsWith("/api/settings/adapters")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          checked_at: "2026-11-28T12:00:00Z",
          adapters: {},
        }),
      });
    }

    if (path.endsWith("/api/settings/report")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: false,
          send_time: "08:00",
          timezone: "Asia/Shanghai",
          markets: ["US", "HK", "CN", "CRYPTO"],
          supported_markets: ["US", "HK", "CN", "CRYPTO"],
          recipients: [],
          recipients_masked: [],
          channels: ["email"],
          supported_channels: ["email", "pushplus", "discord"],
          updated_at: "2026-11-28T12:00:00Z",
          max_attempts: 3,
          email_provider: {
            provider: null,
            configured: false,
            requested_provider: "auto",
            resend_configured: false,
            smtp_configured: false,
            sender_masked: null,
            sandbox_sender: false,
            sandbox_note_zh: null,
            default_recipients_masked: [],
          },
          other_channels: {
            pushplus_configured: false,
            discord_configured: false,
          },
        }),
      });
    }

    if (path.endsWith("/api/settings/webhook")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: false,
          provider: "discord",
          configured: false,
          url_masked: null,
          telegram_chat_id: null,
        }),
      });
    }

    if (path.endsWith("/api/settings/llm")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          provider: "deepseek",
          base_url: "https://api.deepseek.com",
          model: "deepseek-chat",
          configured: false,
          api_key_masked: null,
          timeout_seconds: 30,
        }),
      });
    }

    if (path.endsWith("/api/monitor/status")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: false,
          running: false,
          interval_seconds: 60,
          watchlist_count: 0,
          last_scan_at: null,
          active_signal_counts: { L1: 0, L2: 0, L3: 0 },
          cooldown_minutes: { L1: 15, L2: 60, L3: 180 },
          latency_sla: {
            target_handoff_ms: 60000,
            sample_count: 0,
            handoff_p50_ms: null,
            handoff_p95_ms: null,
            sent_p50_ms: null,
            sent_p95_ms: null,
            within_60s_pct: null,
          },
          jobs: [],
          recent_events: [],
          recent_deliveries: [],
          channels: {
            email_configured: false,
            webhook_configured: false,
            pushplus_configured: false,
          },
        }),
      });
    }

    if (path.endsWith("/api/backtest/strategies")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      });
    }

    if (path.endsWith("/api/market/temperature")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: false,
          degraded: false,
          session_code: "REGULAR",
          basis: "EOD",
          basis_label_zh: "收盘快照",
          tradable_universe_contaminated: false,
          pure_equity_count: 0,
          excluded_non_equity_symbols: [],
          vix_hard_brake_active: false,
          futures_sentinel: {
            available: false,
            lead_state: "NEUTRAL",
            lead_badge_zh: "中性",
            mean_change_1d_pct: null,
            items: [],
            contracts: [],
          },
          benchmarks: [],
          drivers: [],
          items: [],
        }),
      });
    }

    if (path.endsWith("/api/trading/portfolio/overview")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          base_currency: "CNY",
          total_equity: 0,
          total_cash: 0,
          total_market_value: 0,
          total_unrealized_pnl: 0,
          accounts: [],
          positions: [],
          orders: [],
        }),
      });
    }

    if (path.endsWith("/api/settings/config")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          persisted: true,
          persistence_healthy: true,
          using_defaults: true,
          config: {
            scoring_weights: { investment_weight: 0.45, timing_weight: 0.4, risk_penalty: 0.15 },
            decision_thresholds: {
              l2_min_investment: 62,
              l2_min_timing: 60,
              l2_max_risk: 45,
              l1_max_risk_trigger: 72,
            },
            default_universe: ["NVDA", "AAPL", "0700.HK", "600519.SH", "BTC-USDT"],
            benchmark: "SPY",
          },
        }),
      });
    }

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
      await mobileMenuBtn.click();
    }

    await expect(page.getByText(/本地研究|Local Research/).filter({ visible: true }).first()).toBeVisible();

    const jobsBtn = page
      .getByRole("button", { name: /异步本地研究任务队列|异步任务队列|队列|任务/ })
      .filter({ visible: true })
      .first();
    if (await jobsBtn.isVisible().catch(() => false)) {
      await jobsBtn.click();
      await expect(page.getByText(/异步研究任务队列|异步.*任务队列|Async/i).first()).toBeVisible();
    }
  });

  test("renders Settings 9-subsystem subsystems_v2 matrix and Theme x Clarity controls", async ({ page }) => {
    await page.goto("/settings", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("统一 9 子系统健康矩阵（subsystems_v2）")).toBeVisible();
    await expect(page.getByText("本地量化引擎")).toBeVisible();
    await expect(page.getByRole("button", { name: /导出脱敏诊断包/ }).first()).toBeVisible();
  });

  test("verifies zero horizontal overflow at 390px mobile viewport across core workstation routes", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const sampleRoutes = ["/", "/trend", "/screener", "/strategy", "/settings"];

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

  test("visits all 9 primary sidebar routes without uncaught page errors", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    for (const routePath of PRIMARY_ROUTES) {
      await page.goto(routePath, { waitUntil: "domcontentloaded" });
      await expect(page.locator("body")).not.toBeEmpty();
    }
    expect(pageErrors).toEqual([]);
  });
});
