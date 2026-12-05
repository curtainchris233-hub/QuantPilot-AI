import { expect, test, type Page, type Route } from "@playwright/test";

const SESSION = {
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

const nowNew = {
  id: 2001,
  signal_uid: "qp020-effective-new",
  deployment_id: 1,
  version_id: 1,
  version_tag: "qp020-fixed-clock",
  strategy_name_zh: "QP-020 固定时钟示例策略",
  classification: "FORMAL",
  symbol: "QP020NEW",
  symbol_name: "QP-020 今日新增示例",
  market: "US",
  timeframe: "1d",
  bar_date: "2026-12-05",
  valid_until_date: "2026-12-06",
  action: "ENTRY",
  prev_weight_pct: 0,
  target_weight_pct: 10,
  reference_price: 100,
  price_kind: "CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
  invalidation_price: 95,
  data_quality: "VERIFIED",
  opportunity_status: "NEW",
  execution_status: "NOT_REQUESTED",
  delivery_status: "NOT_CONFIGURED",
  outcome_status: "PENDING_WINDOW",
  reason_zh: "固定时钟测试记录，仅用于自动验收。",
  detail_5part: {
    why_triggered_zh: "固定时钟测试记录。",
    reliability_zh: "测试夹具，不代表真实策略表现。",
    how_to_observe_zh: "等待下一允许交易时段。",
    account_plan_zh: "不触达真实账户。",
    posterior_outcome_zh: "等待后市数据。",
  },
  created_at: "2026-12-05T00:00:00+00:00",
  updated_at: "2026-12-05T00:00:00+00:00",
};

const storedActiveButPast = {
  ...nowNew,
  id: 2002,
  signal_uid: "qp020-effective-expired",
  symbol: "QP020OLD",
  symbol_name: "QP-020 已过有效期示例",
  bar_date: "2026-12-01",
  valid_until_date: "2026-12-02",
  opportunity_status: "EXPIRED",
  reason_zh: "原记录曾为 ACTIVE，按市场本地日期已过期。",
};

async function fulfillJson(route: Route, payload: unknown): Promise<void> {
  await route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify(payload),
  });
}

async function installSignalBoundaryMocks(page: Page): Promise<void> {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    if (path === "/api/qp/session" || path === "/api/auth/me") {
      return fulfillJson(route, SESSION);
    }
    if (path === "/api/settings/health") {
      return fulfillJson(route, {
        status: "HEALTHY",
        app_name: "QuantPilot AI",
        version: "4.6.0",
        environment: "cloud",
        runtime_mode: "cloud",
        database_connected: true,
        cache_type: "memory",
        checked_at: "2026-12-05T00:00:00+00:00",
        auth_context: {
          gateway_auth_enabled: true,
          viewer_role: "public",
          access_tier: "PUBLIC_READ_ONLY",
          can_execute_live: false,
        },
        subsystems_v2: {},
      });
    }
    if (path === "/api/engine/formal-signals") {
      const status = url.searchParams.get("opportunity_status") || "ACTIVE_OR_NEW";
      const items =
        status === "EXPIRED"
          ? [storedActiveButPast]
          : status === "ALL"
            ? [nowNew, storedActiveButPast]
            : status === "ACTIVE"
              ? []
              : [nowNew];
      return fulfillJson(route, {
        count: items.length,
        scope_total_count: 2,
        formal_active_count: 1,
        research_active_count: 0,
        today_new_count: 1,
        valid_now_count: 1,
        expired_count: 1,
        lifecycle_counts: {
          ACTIVE_OR_NEW: 1,
          NEW: 1,
          ACTIVE: 0,
          EXPIRED: 1,
          SUPERSEDED: 0,
          REVOKED: 0,
        },
        status_counts: {
          NEW: 1,
          ACTIVE: 0,
          EXPIRED: 1,
          SUPERSEDED: 0,
          REVOKED: 0,
        },
        stale_active_reclassified_expired: 1,
        as_of: "2026-12-05T00:00:00+00:00",
        timezone_policy_zh: "测试夹具按市场本地日期判定。",
        posterior_stats: {},
        items,
      });
    }
    if (path === "/api/engine/autopilot/status") {
      return fulfillJson(route, {
        autopilot_enabled: false,
        default_execution_mode: "VIRTUAL_PAPER",
        live_trading_locked: true,
        live_trading_note_zh: "实盘锁定。",
        fleet_count: 0,
        running_count: 0,
        paused_count: 0,
        guardian_alert_count: 0,
        total_initial_capital: 100000,
        total_equity: 100000,
        total_pnl: 0,
        total_return_pct: 0,
        worst_drawdown_pct: 0,
        total_virtual_trades: 0,
        active_opportunities_count: 1,
        rejection_count: 0,
        rejected_orders_count: 0,
        filled_orders_count: 0,
        latest_watermark_date: "2026-12-04",
        last_evaluated_at: "2026-12-05T00:00:00+00:00",
        posterior_stats: {},
        email_status: {
          configured: false,
          ready_to_send: false,
          resend_priority: false,
          recipients_masked: [],
          recipient_count: 0,
          status_plain_zh: "未配置",
        },
        headline_plain_zh: "测试夹具。",
        deployments: [],
        recent_signals: [],
        recent_orders: [],
      });
    }
    return route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "QP-020 测试未使用的接口" }),
    });
  });
}

test("QP-020 列表、计数与标签使用同一生效状态", async ({ page }, testInfo) => {
  test.skip(
    testInfo.project.name !== "desktop-1366x768",
    "QP-020 浏览器联动只在桌面项目执行一次。",
  );
  await installSignalBoundaryMocks(page);
  await page.goto("/signals", { waitUntil: "domcontentloaded" });

  const activeRow = page.getByTestId("signal-ledger-row").filter({ hasText: "QP020NEW" });
  const formalCard = page.getByRole("button", { name: /正式交易信号/ });
  await expect(activeRow).toHaveCount(1);
  await expect(activeRow).toContainText("新触发");
  await expect(formalCard).toContainText("1");
  await expect(formalCard).toContainText("其中新触发 1 条");
  await expect(page.getByText("其中新触发 1 条")).toBeVisible();
  await expect(page.getByText("共 1 条信号")).toBeVisible();
  await expect(page.getByTestId("signal-ledger-row")).toHaveCount(1);
  await activeRow.click();
  const detailPanel = page.getByRole("region", { name: "信号详情" });
  await expect(detailPanel).toContainText("2026-12-05 00:00");
  await expect(detailPanel).toContainText("新触发");

  await page.getByLabel("按信号状态筛选").selectOption("EXPIRED");
  const expiredRow = page.getByTestId("signal-ledger-row").filter({ hasText: "QP020OLD" });
  await expect(expiredRow).toHaveCount(1);
  await expect(expiredRow).toContainText("已过期");
  await expect(expiredRow).not.toContainText("有效期内");
  await expect(page.getByTestId("signal-ledger-row")).toHaveCount(1);
  await expiredRow.click();
  await expect(detailPanel).toContainText("2026-12-01 00:00");
  await expect(detailPanel).toContainText("已过有效期");
});
