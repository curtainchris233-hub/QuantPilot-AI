import type { Route } from "@playwright/test";

export function mockDeployments(route: Route, path: string): Promise<void> | undefined {
  if (path.endsWith("/api/engine/formal-signals")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        count: 1,
        formal_active_count: 1,
        research_active_count: 0,
        posterior_stats: { evaluated_5d_count: 1, win_rate_5d_pct: 100.0, avg_ret_5d_pct: 3.4 },
        items: [
          {
            id: 1,
            signal_uid: "sig_9f8e7d6c5b4a",
            deployment_id: 1,
            version_id: 1,
            version_tag: "v1.0-pass",
            strategy_name_zh: "核心龙头回踩轮动",
            classification: "FORMAL",
            symbol: "NVDA",
            symbol_name: "英伟达",
            market: "US",
            timeframe: "1d",
            bar_date: "2026-10-28",
            valid_until_date: "2026-11-04",
            action: "ENTRY",
            prev_weight_pct: 0,
            target_weight_pct: 20,
            reference_price: 144.1,
            price_kind: "CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price: 136.5,
            data_quality: "VERIFIED",
            opportunity_status: "ACTIVE",
            execution_status: "NOT_REQUESTED",
            delivery_status: "NOT_CONFIGURED",
            outcome_status: "PENDING_WINDOW",
            reason_zh: "满足过滤条件且截面排名靠前",
            detail_5part: {
              why_triggered_zh: "截面动量排名前列",
              reliability_zh: "盲测 PASS",
              how_to_observe_zh: "次日开盘参考",
              account_plan_zh: "目标仓位 20%",
              posterior_outcome_zh: "观察窗口内",
            },
          },
        ],
      }),
    });
  }

  if (path.endsWith("/api/engine/deployments")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        count: 1,
        running_count: 1,
        guardian_alert_count: 0,
        items: [
          {
            id: 1,
            name_zh: "核心算力虚拟盘",
            version_id: 1,
            version_tag: "v1.0-pass",
            version_verdict: "PASS",
            mode: "VIRTUAL_PAPER",
            classification: "FORMAL",
            universe_ref: "group:00｜核心投资池",
            benchmark_symbol: "QQQ",
            timeframe: "1d",
            initial_capital: 100000,
            cash: 80000,
            current_equity: 103200,
            total_return_pct: 3.2,
            peak_equity: 103500,
            max_drawdown_pct: 0.29,
            max_allowed_dd_pct: 15.0,
            realistic_costs: true,
            status: "RUNNING",
            guardian_state: "HEALTHY",
            total_evaluations: 10,
            total_signals: 2,
            total_virtual_trades: 2,
            is_archived: false,
          },
        ],
      }),
    });
  }

  if (path.endsWith("/api/engine/deployments/deviation-audit")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        virtual_execution_audit: {
          total_orders: 2,
          filled_count: 2,
          rejected_count: 0,
          avg_open_slippage_bps: 4.8,
        },
        oms_strategy_slippage: [],
        recent_oms_fills: [],
        position_ownership: [
          {
            account_id: 1,
            symbol: "NVDA",
            strategy_id: "manual",
            is_manual_protected: true,
            quantity: 50,
            avg_entry_price: 120.0,
            realized_pnl: 0,
          },
        ],
        guardian_alerts: [],
      }),
    });
  }
}
