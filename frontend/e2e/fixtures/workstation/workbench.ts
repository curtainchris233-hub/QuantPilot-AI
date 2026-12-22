import type { Route } from "@playwright/test";

export function isRetiredApi(path: string): boolean {
  return path.startsWith("/api/sync/") || path.startsWith("/api/trading/onchain/") || path === "/api/settings/adapters";
}

export function mockWorkbench(route: Route, path: string): Promise<void> | undefined {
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

  if (isRetiredApi(path)) {
    return route.fulfill({
      status: 410,
      contentType: "application/json",
      body: JSON.stringify({ code: "ENDPOINT_RETIRED", detail: { code: "ENDPOINT_RETIRED" } }),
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
}
