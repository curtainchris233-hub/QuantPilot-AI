import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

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

function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(`${new URL(page.url()).pathname}: ${error.message}`));
  return errors;
}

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

    if (path.endsWith("/api/intelligence/data-catalog")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          view_scope: "public",
          private_sources_included: false,
          summary_zh:
            "当前公开展示已授权 0 类；仅研究环境受限使用 1 类；未接入付费源 1 类。接口可连通、无需密钥或最近调用成功，均不代表已获得公开展示授权。",
          honesty_pledge_zh:
            "透明承诺：把接口是否连通、账号或密钥是否配置、是否允许生产请求和是否允许公开展示分开说明。",
          tiers: [],
          access_scopes: [],
          counts: {
            total: 2,
            display_authorized: 0,
            research_only: 1,
            prohibited: 0,
            not_registered: 0,
            optional_configured: 0,
            local_private: 0,
            unlicensed_paid: 1,
          },
          sources: [
            {
              source_id: "sec_edgar",
              name_zh: "美国证监会公开披露适配器（SEC EDGAR）",
              tier: "S0",
              tier_label_zh: "官方披露入口（展示授权仍需核验）",
              entitlement: "PUBLIC_SOURCE",
              configured: true,
              available: false,
              authorization_status: "NOT_VERIFIED",
              authorization_label_zh: "授权未核验",
              authorization_note_zh:
                "SEC 官方条款允许脚本访问，但本系统尚未完成署名、联系信息与生产落库的单独授权核验。",
              access_scope: "RESEARCH_ONLY",
              access_scope_label_zh: "仅研究环境受限使用",
              public_display_allowed: false,
              research_network_allowed: true,
              production_network_allowed: false,
              fallback_allowed: false,
              markets: ["US"],
              market_labels_zh: ["美股"],
              delay_label_zh: "数据使用与展示授权未核验",
              capabilities_zh: ["10-K / 10-Q 披露字段", "8-K 披露字段", "Form 4 交易字段"],
              plain_summary_zh:
                "已配置 SEC 官方披露适配器，但公开展示授权尚未核验；当前只能按研究环境策略受限使用。",
              limitations_zh: "授权未核验；不得进入生产公共页面或正式信号；公开页只保留官方入口链接。",
              formal_signal_eligible: false,
            },
            {
              source_id: "opra_live_options_flow",
              name_zh: "美股实时期权扫单流（OPRA 付费专业源）",
              tier: "S1",
              tier_label_zh: "未接入的付费专业源",
              entitlement: "UNAVAILABLE",
              configured: false,
              available: false,
              authorization_status: "UNAVAILABLE",
              authorization_label_zh: "未接入",
              authorization_note_zh: "未订阅或未接入该付费专业源；系统不会生成替代数据。",
              access_scope: "UNLICENSED",
              access_scope_label_zh: "未接入付费源",
              public_display_allowed: false,
              research_network_allowed: false,
              production_network_allowed: false,
              fallback_allowed: false,
              markets: ["US"],
              market_labels_zh: ["美股期权"],
              delay_label_zh: "当前未接入",
              capabilities_zh: [],
              plain_summary_zh: "未接入付费源，绝不编造实时期权大单。",
              limitations_zh: "暂未接入。",
              formal_signal_eligible: false,
            },
          ],
          live_provider_health: {
            scope: "anonymous_summary",
            detail_visibility: "aggregate_only",
            provider_count: 0,
            observed_provider_count: 0,
            connectivity_status_counts: {},
            note_zh: "匿名视图只展示接口调用的聚合计数，不暴露提供方标识或逐项状态。",
          },
        }),
      });
    }

    if (path.endsWith("/api/intelligence/rotation")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          theme_version: "2026.04.v1",
          horizon: "5d",
          horizon_label_zh: "近 1 周（5 个交易日）",
          benchmark_symbol: "SPY",
          benchmark_return_pct: 1.25,
          plain_takeaway_zh: "近 1 周最强主线是「AI 算力与云基础设施」（平均 +4.60%，板块普涨）。",
          honesty_note_zh: "所有强弱排名均扣除大盘基准（SPY）同周期涨跌幅。",
          themes: [
            {
              theme_id: "ai_infra",
              name_zh: "AI 算力与云基础设施",
              short_name_zh: "AI 算力",
              version: "2026.04.v1",
              plain_desc_zh: "算力芯片、服务器与云计算底座。",
              horizon: "5d",
              rank: 1,
              equal_weight_return_pct: 4.6,
              weighted_return_pct: 5.1,
              relative_strength_pct: 3.35,
              benchmark_symbol: "SPY",
              benchmark_return_pct: 1.25,
              breadth: { advancing: 8, declining: 2, flat: 0, missing: 0, valid: 10, total: 10, advancing_ratio_pct: 80.0 },
              top3_contribution_pct: 48.0,
              breadth_pattern: "BROAD_RALLY",
              breadth_pattern_zh: "板块普涨（多数成分股同步走强）",
              coverage_ratio: 1.0,
              eligible_for_ranking: true,
              quality_status: "OK",
              plain_summary_zh: "近 1 周平均 +4.60%（跑赢大盘 +3.35%），8 涨 / 2 跌。",
              leaders: [{ symbol: "NVDA", name_zh: "英伟达", return_pct: 7.4 }],
              laggards: [{ symbol: "SMCI", name_zh: "超微电脑", return_pct: -1.1 }],
              constituents: [
                { symbol: "NVDA", name_zh: "英伟达", role_zh: "算力芯片龙头", market: "US", return_pct: 7.4, available: true },
                { symbol: "AVGO", name_zh: "博通", role_zh: "定制芯片", market: "US", return_pct: 5.2, available: true },
              ],
            },
          ],
          sectors: [],
          overlap_warnings: [],
        }),
      });
    }

    if (path.endsWith("/api/intelligence/anomalies")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          scanned_count: 20,
          evaluated_count: 20,
          notable_count: 1,
          research_state: "OBSERVATION",
          is_formal_signal: false,
          plain_summary_zh: "本次扫描 20 只标的，发现 1 只出现明显放量或大幅波动。",
          honesty_note_zh: "此处全部归类为「观察提醒」，与正式量化买卖信号严格隔离。",
          items: [
            {
              event_id: "mie_demo1",
              symbol: "NVDA",
              event_type: "VOLUME_PRICE_ANOMALY",
              research_state: "OBSERVATION",
              is_formal_signal: false,
              severity: "HIGH",
              title_zh: "NVDA 出现放量 · 向上跳空异动",
              plain_summary_zh: "最新上涨 +5.40%，成交量是平时同口径的 2.6 倍。",
              plain_disclaimer_zh: "这只是行情放量或异动的观察提醒，不是买入或卖出指令。",
              tags_zh: ["放量", "向上跳空"],
              is_notable: true,
              activity_score: 78.0,
              close: 142.5,
              return_1d_pct: 5.4,
              gap_pct: 3.1,
              event_time_utc: "2026-11-28T12:00:00Z",
              published_at_utc: "2026-11-28T12:00:00Z",
              evidence_items: [{ label_zh: "涨跌幅", value: "+5.40%" }],
              technical_metrics: { rvol: 2.6, rvol_basis: "FULL_SESSION_DAILY" },
              caveats_zh: [],
            },
          ],
        }),
      });
    }

    if (path.includes("/api/intelligence/company-events/")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          symbol: "NVDA",
          market: "us_equity",
          quality_status: "OK",
          source_tier: "S0",
          plain_summary_zh: "已直连美国证监会 SEC EDGAR 官方公告库。",
          themes: [{ theme_id: "ai_infra", name_zh: "AI 算力与云基础设施", short_name_zh: "AI 算力", role_zh: "算力芯片龙头", evidence_zh: "AI GPU 核心供应商" }],
          official_links: [{ label_zh: "美国证监会 SEC EDGAR 全部官方公告", url: "https://www.sec.gov/edgar/browse/?CIK=0001045810", source_tier: "S0" }],
          filings: [],
          insider_transactions: [],
          insider_reading_guide_zh: "只有高管自掏腰包在公开市场买入才算真金白银看多。",
          analyst_consensus: { status: "UNAVAILABLE", consensus_eps: null, target_price_mean: null, analyst_count: null, plain_note_zh: "当前免费版暂未接入，不编造目标价。" },
        }),
      });
    }

    if (path.endsWith("/api/intelligence/industry-kpis")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          version: "2026.04.v1",
          count: 1,
          plain_summary_zh: "整理能帮普通人看懂行业大趋势的核心景气指标。",
          items: [
            {
              metric_id: "ai_hyperscaler_capex_quarterly",
              theme_id: "ai_infra",
              theme_name_zh: "AI 算力与云基础设施",
              name_zh: "四大云厂商季度资本开支（AI 算力总预算风向标）",
              unit_zh: "亿美元 / 季度",
              frequency_zh: "每季度更新",
              source_name: "SEC EDGAR 10-Q/10-K",
              source_tier: "S0",
              source_url: "https://www.sec.gov/edgar/searchedgar/companysearch",
              data_status: "VERIFIED_PUBLIC_FILING",
              latest_period: "2025 Q4",
              trend_direction: "UP",
              trend_label_zh: "持续扩张",
              key_facts_zh: ["云巨头资本开支决定 AI 算力景气度。"],
              plain_takeaway_zh: "先看四家云大厂花钱建数据中心的速度有没有放慢。",
              related_symbols: ["NVDA", "AVGO"],
              observations: [],
            },
          ],
        }),
      });
    }

    if (path.includes("/api/intelligence/short-otc/")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          symbol: "NVDA",
          market: "us_equity",
          applicable: true,
          quality_status: "REFERENCE_ONLY",
          plain_summary_zh: "严格区分半月做空总仓位、当日卖空成交占比与延迟 2–4 周的场外周报。",
          short_interest: { available: false, title_zh: "做空总仓位（半月公布）", short_percent_of_float: null, days_to_cover: null, settlement_date: null, plain_definition_zh: "半月公布一次的存量数据。" },
          short_sale_volume: { available: false, title_zh: "当日卖空成交占比", short_volume_ratio_pct: null, trade_date: null, is_net_short_opening: false, plain_definition_zh: "含做市商对冲，不等于机构加空。" },
          weekly_ats: { available: false, title_zh: "场外交易周报（延迟 2–4 周）", is_realtime_dark_pool: false, official_lag_weeks: 2, ats_volume_share_pct: null, week_ending: null, plain_definition_zh: "官方延迟 2–4 周，不是实时暗池。" },
          anti_misleading_warning_zh: "绝不拿假数据冒充实时暗池大单。",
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

    if (path.includes("/api/trend/analyze/")) {
      const sym = decodeURIComponent(path.split("/").pop() || "NVDA").toUpperCase();
      const mockBars = Array.from({ length: 30 }, (_, idx) => {
        const day = String(idx + 1).padStart(2, "0");
        const base = 130 + idx * 0.5;
        return {
          index: idx,
          time: `2026-10-${day}`,
          label: `2026-10-${day}`,
          open: base,
          high: base + 1.8,
          low: base - 1.2,
          close: base + 0.6,
          volume: 4200000,
          dif: 0.4,
          dea: 0.3,
          macd_hist: 0.2,
        };
      });
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          symbol: sym,
          canonical_symbol: sym,
          name: sym === "NVDA" ? "英伟达" : sym,
          market: "us_equity",
          currency: "USD",
          requested_interval: "1d",
          effective_interval: "1d",
          interval_label: "日线",
          degraded_interval_note: null,
          data_quality: {
            quality_status: "REALTIME",
            source: "mock",
            fetched_at: "2026-11-28T12:00:00Z",
          },
          chanlun: {
            preset: "practical_4k",
            ma_filter: true,
            bars: mockBars,
            merged_count: 22,
            fractals: [],
            strokes: [],
            segments: [],
            zhongshu: [],
            signals: [],
            pending: [],
            divergences: [],
          },
          resonance: {
            stance: "BULLISH",
            verdict_label: "多周期偏多共振",
            confidence: 76,
            summary: "日线与周线均处于上升结构。",
            levels: [],
          },
          plan: {
            action: "BUY_PULLBACK",
            action_label: "回踩关注",
            direction: "LONG",
            entry_zone: [142.0, 144.0],
            stop_loss: 138.0,
            target_1: 152.0,
            target_2: 158.0,
            risk_reward_ratio: 2.1,
            trigger_condition: "回踩入场带分型企稳",
            invalidation_condition: "有效跌破 138.00 收盘止损。",
            rationale: "趋势结构保持多头排列。",
          },
          replay: {
            is_replay: false,
            total_bars: 30,
            cutoff_index: 29,
            cutoff_label: "2026-10-30",
            cutoff_close: 145.1,
            cutoff_change_pct: 1.24,
            remaining_future_bars: 0,
            ghost_future_bars: [],
            signal_bookmarks: [],
            outcome: null,
          },
        }),
      });
    }

    if (path.endsWith("/api/engine/library")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          strategies_count: 1,
          indicators_count: 2,
          strategies: [
            {
              id: "01_leader_pullback_rotation",
              kind: "dsl_cross_section",
              format: "dsl_json",
              filename: "01_leader_pullback_rotation.json",
              code_hash: "hash_s1",
              name_zh: "核心龙头回踩轮动",
              summary_plain_zh: "从主题分组挑选上升趋势中温和回踩的龙头股。",
              category: "dsl_rotation",
              suitable_market: "全市场",
              risk_note_zh: "注意板块轮动换手摩擦。",
              params: [],
              source_code: "{}",
            },
          ],
          indicators: [
            {
              id: "01_signal_forge_multi_confluence",
              kind: "indicator_v2",
              format: "python",
              filename: "01_signal_forge_multi_confluence.py",
              code_hash: "hash_i1",
              name_zh: "多指标共振信号锻造台",
              summary_plain_zh: "EMA、RSI、超级趋势共振时触发信号。",
              category: "confluence",
              suitable_market: "全市场",
              risk_note_zh: "震荡市注意假突破。",
              applicable_markets: ["US", "HK", "CN", "CRYPTO"],
              supported_intervals: ["1d", "4h", "60m"],
              params: [],
              source_code: "# mock",
            },
            {
              id: "02_ttm_squeeze_momentum",
              kind: "indicator_v2",
              format: "python",
              filename: "02_ttm_squeeze_momentum.py",
              code_hash: "hash_i2",
              name_zh: "TTM 波动率挤压爆发",
              summary_plain_zh: "布林钻入肯特纳蓄势释放。",
              category: "volatility",
              suitable_market: "全市场",
              risk_note_zh: "结合动能柱方向。",
              applicable_markets: ["US", "HK", "CN", "CRYPTO"],
              supported_intervals: ["1d", "4h", "60m"],
              params: [],
              source_code: "# mock",
            },
          ],
        }),
      });
    }

    if (path.endsWith("/api/engine/indicators/preview")) {
      const barDates = Array.from({ length: 30 }, (_, idx) => `2026-10-${String(idx + 1).padStart(2, "0")}`);
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          symbol: "NVDA",
          interval: "1d",
          code_hash: "hash_i1",
          name_zh: "多指标共振信号锻造台",
          description_zh: "多指标共振",
          params: {},
          param_specs: [],
          bar_count: 30,
          bar_dates: barDates,
          plots: [
            {
              name: "EMA快线",
              overlay: true,
              color: "#2563eb",
              values: barDates.map((_, idx) => 130.5 + idx * 0.48),
            },
          ],
          signals: [
            {
              bar_index: 24,
              bar_label: "2026-10-25",
              signal_type: "BUY",
              price: 142.6,
              label_zh: "多指标多头共振",
              reason_zh: "三项条件首次对齐",
            },
          ],
          latest_signals: [],
          summary: {},
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/status")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          autopilot_enabled: true,
          default_execution_mode: "VIRTUAL_PAPER",
          live_trading_locked: true,
          live_trading_note_zh: "当前默认自动影子盘模拟运行，真实资金券商通道默认锁定。",
          fleet_count: 3,
          running_count: 3,
          paused_count: 0,
          guardian_alert_count: 0,
          total_initial_capital: 300000,
          total_equity: 312450,
          total_pnl: 12450,
          total_return_pct: 4.15,
          worst_drawdown_pct: 3.2,
          total_virtual_trades: 9,
          active_opportunities_count: 2,
          latest_watermark_date: "2026-10-28",
          last_evaluated_at: "2026-11-28T12:00:00Z",
          posterior_stats: { evaluated_5d_count: 4, win_rate_5d_pct: 75.0, avg_ret_5d_pct: 2.8 },
          email_status: {
            provider: "resend",
            configured: true,
            ready_to_send: true,
            resend_priority: true,
            priority_label_zh: "Resend API 优先已就绪",
            sender_masked: "on***g@resend.dev",
            using_default_resend_from: true,
            sandbox_sender: true,
            sandbox_note_zh: "当前使用 Resend 默认发件人 onboarding@resend.dev。",
            recipients_masked: ["tr***r@example.com"],
            recipient_count: 1,
            status_plain_zh: "Resend 交易机会提醒已就绪（有新信号时自动直发邮箱）",
          },
          headline_plain_zh:
            "自动影子盘已运行 3/3 套策略，虚拟总资产 $312,450（累计模拟收益 +4.15%，最大回撤 -3.2%），实盘资金通道保持安全锁定。",
          deployments: [
            {
              id: 1,
              name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
              version_id: 1,
              version_tag: "v1.0-shadow",
              version_verdict: "PASS",
              mode: "VIRTUAL_PAPER",
              classification: "FORMAL",
              universe_ref: "pool:US",
              benchmark_symbol: "QQQ",
              timeframe: "1d",
              initial_capital: 100000,
              cash: 25000,
              current_equity: 106200,
              total_return_pct: 6.2,
              peak_equity: 107000,
              max_drawdown_pct: 1.9,
              max_allowed_dd_pct: 15,
              realistic_costs: true,
              status: "RUNNING",
              guardian_state: "HEALTHY",
              total_evaluations: 15,
              total_signals: 4,
              total_virtual_trades: 4,
            },
          ],
          recent_signals: [
            {
              id: 1,
              signal_uid: "sig_9f8e7d6c5b4a",
              deployment_id: 1,
              version_id: 1,
              version_tag: "v1.0-shadow",
              strategy_name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
              classification: "FORMAL",
              symbol: "NVDA",
              symbol_name: "NVDA",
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
              execution_status: "VIRTUAL_FILLED",
              delivery_status: "SENT",
              outcome_status: "PARTIAL",
              reason_zh: "收盘站稳 50 日均线且 20 日动量/低波综合排名前列",
              detail_5part: {},
            },
          ],
          recent_orders: [],
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/run")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          deployments_scanned: 3,
          total_processed_bars: 5,
          total_new_signals: 2,
          total_filled_orders: 2,
          per_deployment: [],
          errors: [],
          email_delivery: {
            attempted: true,
            ok: true,
            status: "SENT",
            provider: "resend",
            message_plain_zh: "已通过 resend 成功发送 2 条交易机会提醒邮件！",
          },
          summary_plain_zh: "自动影子盘推演完成：扫描 3 套策略，新增交易机会 2 条，模拟成交 2 笔。",
          status: {
            autopilot_enabled: true,
            default_execution_mode: "VIRTUAL_PAPER",
            live_trading_locked: true,
            live_trading_note_zh: "实盘资金通道保持安全锁定。",
            fleet_count: 3,
            running_count: 3,
            paused_count: 0,
            guardian_alert_count: 0,
            total_initial_capital: 300000,
            total_equity: 313800,
            total_pnl: 13800,
            total_return_pct: 4.6,
            worst_drawdown_pct: 3.2,
            total_virtual_trades: 11,
            active_opportunities_count: 3,
            latest_watermark_date: "2026-10-29",
            posterior_stats: { evaluated_5d_count: 4, win_rate_5d_pct: 75.0 },
            email_status: {
              provider: "resend",
              configured: true,
              ready_to_send: true,
              resend_priority: true,
              recipients_masked: ["tr***r@example.com"],
              recipient_count: 1,
              status_plain_zh: "Resend 交易机会提醒已就绪",
            },
            headline_plain_zh: "自动影子盘已更新至 2026-10-29，虚拟总资产 $313,800（+4.60%）。",
            deployments: [],
            recent_signals: [],
            recent_orders: [],
          },
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/test-email")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          status: "SENT",
          delivery_stage: "PROVIDER_ACCEPTED",
          provider: "resend",
          message_id: "re_e2e_test_001",
          recipients_masked: ["tr***r@example.com"],
          message_plain_zh: "测试交易机会邮件已通过 resend 发出，请检查收件箱。",
        }),
      });
    }

    if (path.endsWith("/engine/autopilot/email-vault")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          configured: true,
          ready_to_send: true,
          key_source: "DB_ENCRYPTED",
          env_key_locked: false,
          env_recipient_locked: false,
          requires_email_verification_to_modify: true,
          recipients_masked: ["tr***r@example.com"],
          recipient_count: 1,
          custom_sender_configured: false,
          updated_at: "2026-11-28T12:00:00Z",
          test_email_result: {
            ok: true,
            status: "SENT",
            provider: "resend",
            recipients_masked: ["tr***r@example.com"],
            message_plain_zh: "测试交易机会邮件已通过 resend 发出。",
          },
          message_plain_zh: "邮件发送密钥与收件邮箱已加密安全保存至数据库（仅写入不回显），交易机会邮件提醒已立即生效！ 测试机会提醒邮件已同步发送！",
        }),
      });
    }

    if (path.endsWith("/engine/autopilot/cron-tick")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          mode: "if_stale",
          skipped_fresh: true,
          age_minutes: 12.5,
          summary_plain_zh: "自动影子盘距上次推演仅 13 分钟，无需重复补跑。",
        }),
      });
    }

    if (path.endsWith("/engine/autopilot/daily-brief")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          cache_hit: true,
          date_bjt: "2026-11-28",
          generated_at: "2026-11-28T00:05:00Z",
          stance: "OFFENSIVE",
          stance_label_zh: "多头顺势 · 聚焦共振龙头",
          action_guide_zh: "多套健康影子盘共振看多核心算力标的，严格按次日开盘价与 ATR 止损红线执行模拟跟踪。",
          fleet_summary: {
            fleet_count: 5,
            running_count: 5,
            total_equity_usd: 518400,
            total_equity_cny: 3732480,
            total_return_pct: 3.68,
            worst_drawdown_pct: 2.4,
            total_virtual_trades: 14,
          },
          consensus_picks: [
            {
              symbol: "NVDA",
              market: "US",
              strategies_count: 2,
              strategy_names_zh: ["美股龙头趋势回踩轮动", "AI算力半导体先锋"],
              conviction_score: 88.5,
              avg_target_weight_pct: 22.0,
              latest_price: 144.1,
              invalidation_price: 136.5,
              status_label_zh: "多策略共振看多",
              actions: ["ENTRY"],
              plain_summary_zh: "同时被 2 套健康影子盘选中。",
            },
          ],
          top_opportunities: [],
          risk_exits: [],
          markdown: "## 今日实战定调\n\n- **50/30/20 全天候影子舰队**运行正常，重点跟踪 **NVDA**（止损参考 $136.50）。",
          email_html: "<html><body><h2>QuantPilot 08:00 实战早报</h2></body></html>",
          email_delivery: {
            attempted: true,
            ok: true,
            status: "SENT",
            provider: "resend",
            message_plain_zh: "今日实战早晚报已通过 resend 发送至收件箱！",
          },
        }),
      });
    }

    if (path.includes("/engine/autopilot/monitor-feed")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          generated_at: "2026-11-28T12:00:00Z",
          active_counts: { L1: 0, L2: 1, L3: 1 },
          total_count: 2,
          email_channel: {
            configured: true,
            provider: "resend",
            priority_label_zh: "Resend API 优先已就绪",
            recipients_masked: ["tr***r@example.com"],
          },
          headline_plain_zh: "实时巡检共跟踪到 L1 风控离场 0 条 · L2 影子调仓机会 1 条 · L3 量价异动观察 1 条。",
          items: [
            {
              event_id: "sig_9f8e7d6c5b4a",
              symbol: "NVDA",
              market: "US",
              level: "L2",
              direction: "LONG",
              category_zh: "自动影子盘实战信号",
              strategy_name_zh: "美股龙头趋势回踩轮动",
              title_zh: "NVDA 新开仓买入（美股龙头趋势回踩轮动）",
              trigger_price: 144.1,
              stop_loss: 136.5,
              target_weight_pct: 20,
              reason_zh: "收盘站稳 50 日均线且截面动量排名前列。",
              delivery_status: "SENT",
              bar_date: "2026-10-28",
              is_formal_signal: true,
            },
          ],
        }),
      });
    }

    if (path.endsWith("/intelligence/news")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          as_of: "2026-11-28T12:00:00Z",
          quality_status: "OK",
          sources_used: ["SEC EDGAR"],
          source_errors: [],
          sentiment_summary: {
            alignment: "BULLISH",
            alignment_label_zh: "消息面偏多",
            bullish_count: 1,
            bearish_count: 0,
            neutral_count: 0,
          },
          items: [
            {
              news_id: "news_v70_nvda_1",
              title: "英伟达新一代数据中心算力架构订单饱满",
              summary: "云厂商持续上调 AI 基础设施资本开支。",
              source: "SEC 公告摘要",
              url: "https://www.sec.gov",
              published_at: "2026-11-28T11:30:00Z",
              market: "us_equity",
              category: "行业催化",
              sentiment: "BULLISH",
              sentiment_label_zh: "偏多",
              affected_symbols: ["NVDA"],
              in_portfolio: false,
              in_watchlist: true,
            },
          ],
        }),
      });
    }

    if (path.endsWith("/intelligence/analyze-event")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          cache_hit: false,
          generated_at: "2026-11-28T12:01:00Z",
          generation_mode: "deterministic",
          llm_configured: false,
          llm_status: "not_configured",
          event_fact: {
            news_id: "news_v70_nvda_1",
            title: "英伟达新一代数据中心算力架构订单饱满",
            summary: "云厂商持续上调 AI 基础设施资本开支。",
            source: "SEC 公告摘要",
            url: "https://www.sec.gov",
            published_at: "2026-11-28T11:30:00Z",
            market: "us_equity",
            category: "行业催化",
          },
          affected_assets: [
            {
              symbol: "NVDA",
              name: "英伟达",
              market: "us_equity",
              currency: "USD",
              price: 144.1,
              change_percent: 2.4,
              quality_status: "REALTIME",
              composite_score: 81.4,
              risk_score: 28.0,
              in_watchlist: true,
              in_portfolio: true,
              holding_quantity: 120,
            },
          ],
          evidences: [
            {
              id: "E1",
              category: "新闻原文事实",
              fact: "来源 SEC 公告摘要 发布：英伟达新一代数据中心算力架构订单饱满",
              source: "SEC 公告摘要",
              as_of: "2026-11-28T11:30:00Z",
            },
          ],
          deterministic_analysis: {
            exposure_summary: "自动影子盘当前持有 NVDA（共 120 股）。",
            impact_dimensions: ["行业景气度与订单预期上修"],
            watch_triggers: ["关注放量站稳前高确认买盘承接"],
            falsification_conditions: ["若利好高开低走放量跌破 20 日均线则视为兑现"],
          },
          ai_interpretation: null,
          unavailable_metrics: [],
        }),
      });
    }

    if (path.endsWith("/api/engine/copilot/presets")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          count: 2,
          llm_configured: false,
          presets: [
            {
              id: "us_pullback_leaders",
              title_zh: "美股强势股回踩低吸",
              badge_zh: "胜率优先",
              prompt:
                "帮我做一个美股核心龙头策略：只买站稳 50 日均线、回调不追高的强势股，每周调仓拿前 5 只，最大回撤超 15% 就停。",
            },
            {
              id: "ai_semi_breakout",
              title_zh: "AI 半导体主升浪先锋",
              badge_zh: "高弹性进攻",
              prompt: "聚焦半导体和 AI 芯片龙头，捕捉放量主升浪，每周换仓拿最强的 4 只，回撤红线 18%。",
            },
          ],
        }),
      });
    }

    if (path.endsWith("/api/engine/copilot/synthesize")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          prompt: "美股站稳 50 日均线回踩低吸，每周选 5 只，最大回撤 15%",
          synthesis_mode: "DETERMINISTIC_QUANT_ENGINE",
          archetype: "pullback_trend",
          archetype_label_zh: "趋势回踩低吸",
          name_zh: "美股核心·趋势回踩低吸（AI 策略）",
          code_hash: "e2ecopilot9988",
          universe_ref: "pool:US",
          universe_label_zh: "美股核心池",
          benchmark_symbol: "QQQ",
          max_allowed_dd_pct: 15,
          dsl: {
            name_zh: "美股核心·趋势回踩低吸（AI 策略）",
            summary_plain_zh: "趋势向上回调低吸",
            universe: "pool:US",
            benchmark_symbol: "QQQ",
            filter: "close > sma_50 and rsi_14 <= 66",
            order_by: "0.45 * rank(ret_60d) + 0.30 * rank(cmf_20) - 0.25 * rank(volatility_20d)",
            top_n: 5,
            rebalance: "weekly",
            weight_scheme: "inverse_vol",
          },
          source_code: '{"filter":"close > sma_50","order_by":"rank(ret_60d)","top_n":5}',
          referenced_fields: ["close", "sma_50", "ret_60d"],
          explanation: {
            strategy_thesis_zh: "只在上升趋势回踩时低吸。",
            buy_rule_plain_zh: "站稳 50 日均线且未过热。",
            ranking_rule_plain_zh: "按中期趋势与资金流打分。",
            risk_control_plain_zh: "每周换仓前 5 只，回撤红线 -15%。",
            weak_regime_warning_zh: "单边闪崩熊市可能连续触发止损。",
          },
          readiness: {
            verdict: "PASS",
            readiness_code: "PASS_SHADOW_READY",
            label_zh: "通过初审 · 推荐投入自动影子盘实战",
            summary_zh: "历史回测收益 +18.60%，双倍成本抗压稳健，建议投入自动影子虚拟盘！",
          },
          backtest: {
            symbols_evaluated: 12,
            start_date: "2025-10-01",
            end_date: "2026-10-28",
            metrics: {
              total_return_pct: 18.6,
              excess_return_pct: 6.4,
              cagr_pct: 18.6,
              sharpe_ratio: 1.42,
              max_drawdown_pct: 8.9,
              trade_count: 24,
            },
            cost_stress_2x: {
              net_return_1x_pct: 18.6,
              net_return_2x_pct: 15.2,
              survives_2x_cost: true,
              summary_plain_zh: "成本翻倍后依然稳健。",
            },
            plain_summary_zh: "历史扣费收益 +18.60%，跑赢基准 QQQ +6.40%。",
            current_holdings: [
              { symbol: "NVDA", qty: 100, avg_cost: 130, last_price: 144.1, market_value: 14410, weight_pct: 22.5 },
            ],
          },
          generated_at: "2026-11-28T12:00:00Z",
        }),
      });
    }

    if (path.endsWith("/api/engine/copilot/deploy-shadow")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          version_id: 99,
          version_tag: "v1-ai",
          deployment: {
            id: 99,
            name_zh: "美股核心·趋势回踩低吸（AI 策略）",
            version_id: 99,
            version_tag: "v1-ai",
            mode: "VIRTUAL_PAPER",
            universe_ref: "pool:US",
            benchmark_symbol: "QQQ",
            initial_capital: 100000,
            current_equity: 100000,
            total_return_pct: 0,
            max_drawdown_pct: 0,
            max_allowed_dd_pct: 15,
            status: "RUNNING",
            guardian_state: "HEALTHY",
          },
          summary_plain_zh: "已成功固化策略「美股核心·趋势回踩低吸（AI 策略） (v1-ai)」并投入自动影子虚拟盘！",
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/arena")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          generated_at: "2026-11-28T12:00:00Z",
          total_strategies: 3,
          champions_count: 1,
          watch_count: 0,
          elimination_candidates_count: 0,
          arena_headline_zh:
            "当前竞技场共有 3 套影子策略（领跑主力 1 套）。目前第 1 名为「美股龙头趋势回踩轮动（自动影子盘）」，多策略共振聚焦 2 只核心标的。",
          leaderboard: [
            {
              id: 1,
              rank: 1,
              name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
              version_id: 1,
              version_tag: "v1.0-shadow",
              mode: "VIRTUAL_PAPER",
              universe_ref: "pool:US",
              benchmark_symbol: "QQQ",
              initial_capital: 100000,
              current_equity: 106200,
              total_return_pct: 6.2,
              max_drawdown_pct: 1.9,
              max_allowed_dd_pct: 15,
              status: "RUNNING",
              guardian_state: "HEALTHY",
              total_virtual_trades: 4,
              fitness_score: 79.4,
              arena_tier: "CHAMPION_CANDIDATE",
              arena_tier_label_zh: "领跑主力",
              arena_advice_zh: "表现稳健且回撤受控，建议重点跟踪。",
              drawdown_budget_used_pct: 12.7,
              win_rate_5d_pct: 75.0,
              avg_slippage_bps: 4.8,
              open_positions_count: 2,
              recommended_allocation_pct: 52.0,
            },
          ],
          consensus_picks: [
            {
              symbol: "NVDA",
              market: "US",
              strategies_count: 2,
              strategy_names_zh: ["美股龙头趋势回踩轮动（自动影子盘）", "全球核心 AI 算力动量先锋（自动影子盘）"],
              conviction_score: 88.5,
              avg_target_weight_pct: 21.5,
              latest_price: 144.1,
              invalidation_price: 136.5,
              status_label_zh: "多策略共振看多",
              actions: ["ENTRY", "HOLDING"],
              plain_summary_zh: "同时被 2 套健康影子盘选中，平均仓位 21.5%。",
            },
          ],
          allocation_plan: [
            {
              deployment_id: 1,
              name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
              arena_tier: "CHAMPION_CANDIDATE",
              arena_tier_label_zh: "领跑主力",
              fitness_score: 79.4,
              recommended_allocation_pct: 52.0,
              reason_zh: "表现稳健且回撤受控。",
            },
          ],
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/arena/auto-prune")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          dry_run: false,
          pruned_count: 0,
          pruned: [],
          message_plain_zh: "当前全部运行中的自动影子盘均在健康区间，无需淘汰任何策略。",
          arena: {
            generated_at: "2026-11-28T12:00:00Z",
            total_strategies: 3,
            champions_count: 1,
            watch_count: 0,
            elimination_candidates_count: 0,
            arena_headline_zh: "全部影子策略运行健康。",
            leaderboard: [],
            consensus_picks: [],
            allocation_plan: [],
          },
        }),
      });
    }

    if (path.endsWith("/api/engine/autopilot/send-digest")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          status: "SENT",
          delivery_stage: "PROVIDER_ACCEPTED",
          provider: "resend",
          message_id: "re_e2e_digest_001",
          recipients_masked: ["tr***r@example.com"],
          message_plain_zh: "影子盘竞技场与共识精选速报已通过 resend 发往收件箱！",
        }),
      });
    }

    if (path.endsWith("/api/engine/portfolio/templates")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          generated_at: "2026-12-03T07:50:00Z",
          benchmark_period: "3y",
          total_templates: 2,
          pass_count: 1,
          warn_count: 1,
          reject_count: 0,
          avg_abs_pairwise_corr: 0.142,
          high_correlation_pairs: [],
          correlation_matrix: {
            autopilot_us_etf_dual_mom_v1: {
              autopilot_us_etf_dual_mom_v1: 1.0,
              autopilot_hk_quality_lowvol_v1: 0.142,
            },
            autopilot_hk_quality_lowvol_v1: {
              autopilot_us_etf_dual_mom_v1: 0.142,
              autopilot_hk_quality_lowvol_v1: 1.0,
            },
          },
          combined_equal_weight_metrics: {
            total_return_pct: 48.2,
            sharpe_ratio: 1.074,
            max_drawdown_pct: 11.72,
            calmar_ratio: 1.38,
            strategies_blended: 2,
          },
          items: [
            {
              template_id: "autopilot_us_etf_dual_mom_v1",
              name_zh: "美股大类资产双动量轮动（股债金避险）",
              kind: "builtin_portfolio",
              market_group: "US",
              strategy_family_zh: "宏观双动量轮动",
              universe_ref: "pool:US_ETF",
              benchmark_symbol: "SPY",
              summary_plain_zh: "按风险调整双动量在美股宽基、黄金与美债之间轮动，弱势期自动停泊 SGOV 短期国债。",
              verdict: "PASS",
              verdict_summary_zh: "样本外、盲测区与双倍交易成本全部通过实证门槛。",
              params: { top_n: 3, rebalance: "monthly", weight_scheme: "inverse_vol" },
              risk_overlay: {
                regime_cash_shield: true,
                target_vol_pct: 0.14,
                cash_parking_symbol: "SGOV",
                daily_atr_stop_enabled: true,
                max_stop_loss_pct: 0.08,
              },
              source_code: JSON.stringify({
                adapter_id: "etf_dual_momentum_rotation",
                name_zh: "美股大类资产双动量轮动（股债金避险）",
                universe_ref: "pool:US_ETF",
                benchmark_symbol: "SPY",
              }),
              five_pillars: {
                price_formation_zh: "跨资产趋势持续性与绝对动量过滤",
                liquidity_change_zh: "仅在超深流动性 ETF 间切换，低滑点",
                market_regime_zh: "大盘转弱时自动切入 SGOV 现金停泊",
                opportunity_quality_zh: "要求相对与绝对动量同时为正",
                payoff_asymmetry_zh: "截断下行尾险并保留跨资产趋势右尾",
              },
              metrics_full_1x: {
                total_return_pct: 52.4,
                sharpe_ratio: 1.42,
                max_drawdown_pct: 8.6,
                payoff_asymmetry_ratio: 2.1,
                active_exposure_pct: 78.0,
              },
              metrics_oos: {
                total_return_pct: 21.8,
                sharpe_ratio: 1.35,
                max_drawdown_pct: 6.4,
              },
              cost_stress_2x: {
                survives_2x_cost: true,
                net_return_2x_pct: 49.5,
              },
              plateau: {
                plateau_ratio_pct: 86,
              },
            },
            {
              template_id: "autopilot_hk_quality_lowvol_v1",
              name_zh: "港股质量低波防御轮动",
              kind: "dsl_cross_section",
              market_group: "HK",
              strategy_family_zh: "港股质量低波",
              universe_ref: "pool:HK",
              benchmark_symbol: "2800.HK",
              summary_plain_zh: "精选港股低波与资金吸筹优质标的，当前双倍成本边界偏紧，保持谨慎观察。",
              verdict: "WARN",
              verdict_summary_zh: "港股印花税加倍压力测试边际收紧，标注谨慎观察。",
              params: { top_n: 5, rebalance: "monthly", weight_scheme: "inverse_vol" },
              risk_overlay: {
                regime_cash_shield: true,
                target_vol_pct: 0.16,
                daily_atr_stop_enabled: true,
                max_stop_loss_pct: 0.08,
              },
              source_code: JSON.stringify({
                name_zh: "港股质量低波防御轮动",
                universe_ref: "pool:HK",
                benchmark_symbol: "2800.HK",
              }),
              five_pillars: {
                price_formation_zh: "低波均值稳定与回撤收敛",
                liquidity_change_zh: "筛选成交额改善的港股核心权重",
                market_regime_zh: "恒指弱势区间降仓防御",
                opportunity_quality_zh: "要求价格效率与质量得分达标",
                payoff_asymmetry_zh: "动态 ATR 止损控制尾部回撤",
              },
              metrics_full_1x: {
                total_return_pct: 14.2,
                sharpe_ratio: 0.72,
                max_drawdown_pct: 11.4,
                payoff_asymmetry_ratio: 1.4,
                active_exposure_pct: 64.0,
              },
              metrics_oos: {
                total_return_pct: 5.4,
                sharpe_ratio: 0.61,
                max_drawdown_pct: 8.9,
              },
              cost_stress_2x: {
                survives_2x_cost: false,
                net_return_2x_pct: -1.8,
              },
              plateau: {
                plateau_ratio_pct: 62,
              },
            },
          ],
        }),
      });
    }

    if (path.endsWith("/api/engine/shadow-arena/audit-log")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total: 1,
          guardrails: {
            cooldown_days: 3,
            min_per_market_floor: 1,
            max_active_cap: 10,
            max_corr_threshold: 0.75,
            virtual_paper_only: true,
          },
          items: [
            {
              id: 101,
              event_type: "COOLDOWN_TICK",
              event_type_label_zh: "冷静期观察",
              deployment_id: 1,
              strategy_name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
              market_group: "US",
              market_group_label_zh: "美股",
              template_id: "autopilot_us_etf_dual_mom_v1",
              reason_zh: "连续第 1/3 个巡检日触发偏弱观察，尚未达到自动暂停门槛。",
              metrics_snapshot: { consecutive_elim_days: 1 },
              created_at: "2026-12-03T07:45:00Z",
            },
          ],
        }),
      });
    }

    if (path.endsWith("/api/engine/shadow-arena/governance-cycle")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          dry_run: true,
          as_of_date: "2026-12-03",
          guardrails: {
            cooldown_days: 3,
            min_per_market_floor: 1,
            max_active_cap: 10,
            max_corr_threshold: 0.75,
            virtual_paper_only: true,
          },
          cooldown_ticks: [],
          eliminated: [],
          promoted: [],
          blocked: [],
          events_recorded: 0,
          summary_plain_zh: "本次赛马守护演练完成：全舰队均处于健康与护栏区间内，无需淘汰或补位。",
        }),
      });
    }

    if (path.includes("/api/engine/deployments/") && path.endsWith("/replay-parity")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          deployment_id: 1,
          strategy_name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
          universe_ref: "pool:US",
          benchmark_symbol: "QQQ",
          lookback_bars: 60,
          parity_verdict: "PASS",
          max_nav_drift_bps: 3.4,
          final_nav_drift_bps: 1.8,
          backtest_return_pct: 6.24,
          shadow_return_pct: 6.22,
          backtest_trades: 6,
          shadow_filled_orders: 6,
          shadow_risk_stop_count: 1,
          ledger_max_conservation_error: 0.0,
          summary_plain_zh: "近 60 个交易日隔离回放通过同源一致性校验，期末净值偏差 1.8 基点，账本完全守恒。",
        }),
      });
    }

    if (path.endsWith("/api/engine/quant-analysis/radar")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          universe_ref: "pool:US",
          universe_label_zh: "美股核心池",
          scanned_count: 2,
          strong_focus_count: 1,
          signals_triggered_count: 1,
          headline_plain_zh: "已完成「美股核心池」2 只标的六维量化体检：1 只多维偏强、1 只近 5 日触发实战信号；领跑标的：NVDA(81分) / MSFT(66分)。",
          items: [
            {
              symbol: "NVDA",
              market: "US",
              as_of_date: "2026-11-28",
              last_close: 142.5,
              composite_score: 81.4,
              regime_label_zh: "多头主升/强势共振",
              action_verdict: "STRONG_FOCUS",
              action_verdict_label_zh: "多维量化偏强 · 适合纳入趋势/影子跟踪",
              ret_5d_pct: 4.2,
              ret_20d_pct: 11.8,
              rsi_14: 61.5,
              volume_ratio_5_20: 1.38,
              active_signals_zh: ["强势放量突破"],
              active_patterns_zh: ["多头吞没"],
              stop_loss_price: 133.2,
              target_1_price: 154.0,
              risk_reward_ratio: 1.24,
            },
            {
              symbol: "MSFT",
              market: "US",
              as_of_date: "2026-11-28",
              last_close: 428.0,
              composite_score: 66.2,
              regime_label_zh: "中期多头回踩蓄势",
              action_verdict: "PULLBACK_WATCH",
              action_verdict_label_zh: "趋势向上 · 回踩低吸观察",
              ret_5d_pct: 1.1,
              ret_20d_pct: 4.5,
              rsi_14: 53.0,
              volume_ratio_5_20: 0.94,
              active_signals_zh: [],
              active_patterns_zh: [],
              stop_loss_price: 412.0,
              target_1_price: 448.0,
              risk_reward_ratio: 1.25,
            },
          ],
          generated_at: "2026-11-28T12:00:00Z",
        }),
      });
    }

    if (path.includes("/api/engine/quant-analysis/") && path.endsWith("/launch-shadow")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: true,
          symbol: "NVDA",
          version_id: 901,
          version_tag: "v1.quant901",
          draft: {
            prompt: "围绕 NVDA 所属的半导体与晶圆设备池构建实战量化策略",
            synthesis_mode: "DETERMINISTIC_QUANT_ENGINE",
            archetype: "volume_money_flow",
            archetype_label_zh: "量价资金共振主升浪",
            name_zh: "NVDA 同线·半导体与晶圆设备量化实战（影子盘）",
            code_hash: "quant901hash",
            universe_ref: "theme:semiconductor",
            universe_label_zh: "半导体与晶圆设备池",
            benchmark_symbol: "QQQ",
            max_allowed_dd_pct: 16.0,
            dsl: { top_n: 4, rebalance: "weekly" },
            source_code: "top_n = 4",
            referenced_fields: ["close", "sma_20"],
            explanation: {},
            readiness: { verdict: "PASS" },
            backtest: null,
            backtest_error: null,
            generated_at: "2026-11-28T12:00:00Z",
          },
          deployment: {
            id: 501,
            name_zh: "NVDA 同线·半导体与晶圆设备量化实战（影子盘）",
            strategy_version_id: 901,
            version_tag: "v1.quant901",
            universe_ref: "theme:semiconductor",
            benchmark_symbol: "QQQ",
            execution_mode: "VIRTUAL_PAPER",
            status: "RUNNING",
            initial_capital: 100000,
            cash_balance: 100000,
            total_equity: 100000,
            cumulative_return_pct: 0.0,
            max_drawdown_pct: 0.0,
            max_allowed_dd_pct: 16.0,
          },
          initial_step: { processed_bars: 10, new_signals: 1 },
          summary_plain_zh: "已将「NVDA」量化分析结论直接落地为自动影子盘策略「NVDA 同线·半导体与晶圆设备量化实战（影子盘） (v1.quant901)」并开始零真金跟踪！",
        }),
      });
    }

    if (path.includes("/api/engine/quant-analysis/")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          symbol: "NVDA",
          market: "US",
          as_of_date: "2026-11-28",
          bars_count: 504,
          last_close: 142.5,
          composite_score: 81.4,
          regime_label_zh: "多头主升/强势共振",
          action_verdict: "STRONG_FOCUS",
          action_verdict_label_zh: "多维量化偏强 · 适合纳入趋势/影子跟踪",
          dimensions: [
            { key: "trend", label_zh: "趋势结构", score: 86.0, summary_zh: "MA20 136.40 / MA50 129.80 · ADX 28.4" },
            { key: "momentum", label_zh: "动量与过热控制", score: 78.5, summary_zh: "20日 +11.8% · RSI 61.5" },
            { key: "money_flow", label_zh: "量价资金共振", score: 82.0, summary_zh: "量比 1.38x · CMF +0.14" },
            { key: "risk_control", label_zh: "波动与回撤风控", score: 72.0, summary_zh: "年化波动 36.2% · 60日回撤 -5.8%" },
            { key: "signal_resonance", label_zh: "形态与实战信号", score: 84.0, summary_zh: "近5日命中 2 个形态 · 1 个实战信号" },
          ],
          indicators: {
            close: 142.5,
            ret_5d_pct: 4.2,
            ret_20d_pct: 11.8,
            rsi_14: 61.5,
            volume_ratio_5_20: 1.38,
          },
          observation_plan: {
            entry_low: 139.8,
            entry_high: 143.9,
            stop_loss_price: 133.2,
            target_1_price: 154.0,
            target_2_price: 161.8,
            risk_reward_ratio: 1.24,
            plan_note_zh: "基于 14 日真实波幅 ATR（5.40）自动标定：回踩关注带 139.80–143.90，防守失效参考 133.20，第一目标 154.00。",
          },
          bullish_points_zh: ["均线呈多头排列（收盘 142.50 > MA20 136.40 > MA50 129.80）。"],
          caution_points_zh: ["任何技术与量化指标在突发财报或黑天鹅事件下都可能失效，请严守止损红线。"],
          active_patterns: [
            {
              key: "bullish_engulfing",
              label_zh: "多头吞没",
              group_label_zh: "反转结构",
              bias: "BULL",
              hit_today: true,
              desc_zh: "阳线实体包覆前一根阴线，买盘主导。",
            },
          ],
          signals_backtest: [
            {
              signal_id: "breakout_volume",
              name_zh: "强势放量突破",
              direction: "BUY",
              category_zh: "趋势突破",
              hit_today: true,
              hit_last_5d: true,
              rule_plain_zh: "放量突破 20 日高点且站稳 50 日均线",
              historical_samples: 14,
              win_rate_5d_pct: 64.3,
              win_rate_10d_pct: 71.4,
              avg_ret_10d_pct: 4.82,
              win_rate_20d_pct: 78.6,
              avg_ret_20d_pct: 8.15,
              historical_verdict_zh: "历史正期望（10日胜率 71.4%）",
            },
          ],
          strategy_blueprint: {
            universe_ref: "theme:semiconductor",
            universe_label_zh: "半导体与晶圆设备池",
            benchmark_symbol: "QQQ",
            max_allowed_dd_pct: 16,
            recommended_signal_id: "breakout_volume",
            copilot_prompt_zh: "围绕 NVDA 所属的半导体与晶圆设备池构建实战量化策略：捕捉站上 20 日均线且放量走强、资金净流入的主升浪强势股，每周调仓精选前 4 只，最大回撤超 16% 自动暂停。",
            name_zh: "NVDA 同线·半导体与晶圆设备量化实战（影子盘）",
          },
          honesty_note_zh: "量化分析与历史信号胜率严格基于已闭合日线与次日开盘价（NEXT_OPEN）扣费测算。",
          generated_at: "2026-11-28T12:00:00Z",
        }),
      });
    }

    // Exact production nested-object ModelCard shape (regression guard against Minified React Error #31!)
    if (path.endsWith("/api/predictions/radar")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: false,
          model_version: "lgbm_calibrated_5y_v4.5",
          reason: "尚未生成 5Y 离线预测快照，可直接使用实战量化雷达或单标的推演。",
          quality_gate: {
            passed: false,
            status: "INSUFFICIENT_OOS",
            label_zh: "未通过质量门槛",
            reason_zh: "冷启动尚未生成全池快照。",
          },
          formal_signal_eligible: false,
          model_card: {
            schema_version: "1.1",
            model_version: "lgbm_calibrated_5y_v4.5",
            target_definition: "Triple-Barrier NEXT_OPEN (UP +1.8xATR14 / DOWN -1.3xATR14, horizon=10d)",
            train_window: { start_date: null, end_date: null, sample_count: 13825 },
            oos_window: { start_date: null, end_date: null, sample_count: 3393, embargo_days: 11 },
            missingness: { feature_missing_rate: 0.0024, label_unsettled_rate: 0.01, per_feature_max_missing_rate: 0.005 },
            calibration: { method: "platt_sigmoid_chrono_cv", long_brier_score: 0.221, long_ece: 0.031 },
            null_baseline: { method: "constant_train_prior", null_roc_auc: 0.5, beats_null_baseline: false },
            confidence_interval_95: { method: "deterministic_bootstrap_200", long_roc_auc_ci_95: [0.495, 0.558] },
            quality_gate_status: "INSUFFICIENT_OOS",
            formal_signal_eligible: false,
            roc_auc_disclaimer: "ROC-AUC 仅衡量历史排序区分能力，不构成自动交易资格。",
          },
          oos_scorecard: null,
          feature_importance: [],
          items: [],
        }),
      });
    }

    if (path.endsWith("/api/predictions/ablation")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: false,
          decision: "KEEP_24F",
          verdict_label_zh: "样本准备中，诚实保留 24F 主模型。",
          embargo_days: 11,
          delta_source: "OHLCV_PROXY",
          delta_source_badge_zh: "OHLCV 量价代理",
          fidelity_pct_range: "50-70%",
        }),
      });
    }

    if (path.includes("/api/predictions/")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          source: "ON_DEMAND_SINGLE_SYMBOL",
          symbol: "NVDA",
          market: "US",
          model_version: "lgbm_calibrated_5y_v4.5",
          data_cutoff_date: "2026-11-28",
          quality_gate: {
            passed: false,
            status: "WEAK_EDGE",
            label_zh: "样本外边际偏弱",
            reason_zh: "仅作研究参考，禁止直接生成正式交易信号。",
          },
          formal_signal_eligible: false,
          model_card: {
            schema_version: "1.1",
            model_version: "lgbm_calibrated_5y_v4.5",
            target_definition: "Triple-Barrier NEXT_OPEN (UP +1.8xATR14 / DOWN -1.3xATR14, horizon=10d)",
            train_window: { start_date: "2022-01-03", end_date: "2025-11-28", sample_count: 980 },
            oos_window: { start_date: "2025-12-15", end_date: "2026-11-28", sample_count: 230, embargo_days: 11 },
            missingness: { feature_missing_rate: 0.0 },
            calibration: { long_brier_score: 0.241, long_ece: 0.042 },
            null_baseline: { null_roc_auc: 0.5 },
            confidence_interval_95: { long_roc_auc_ci_95: [0.461, 0.542] },
            quality_gate_status: "WEAK_EDGE",
            formal_signal_eligible: false,
          },
          oos_scorecard: {
            long_roc_auc: 0.512,
            short_roc_auc: 0.508,
            long_brier_score: 0.241,
            short_brier_score: 0.238,
            top_conviction_hit_rate_pct: 52.4,
            base_long_rate_pct: 48.2,
            top_conviction_count: 42,
            train_samples: 980,
            oos_samples: 230,
            embargo_days: 11,
          },
          prediction: {
            symbol: "NVDA",
            market: "US",
            last_close: 142.5,
            live_price: 142.5,
            up_probability: 0.54,
            down_probability: 0.42,
            net_edge: 0.12,
            net_edge_pp: 12.0,
            atr_pct_14: 3.1,
            expected_return_low_pct: -2.4,
            expected_return_high_pct: 5.8,
            direction: "BULLISH_SWING",
            direction_label_zh: "波段偏多",
          },
          spacetime_15d: {
            available: true,
            anchor_price: 142.5,
            anchor_date: "2026-11-28",
            history_tail: [
              { date: "2026-11-26", close: 139.2 },
              { date: "2026-11-27", close: 141.0 },
              { date: "2026-11-28", close: 142.5 },
            ],
            points: [
              { date: "2026-12-01", p25_price: 140.0, p50_price: 144.0, p75_price: 148.0, p50_ret_pct: 1.05 },
              { date: "2026-12-02", p25_price: 139.5, p50_price: 145.2, p75_price: 150.5, p50_ret_pct: 1.89 },
            ],
          },
          feature_importance: [{ feature: "ret_20d", importance_pct: 14.2 }],
        }),
      });
    }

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
              universe_ref: "watchlist:all",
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
      await expect(async () => {
        await mobileMenuBtn.click();
        await expect(page.getByRole("dialog", { name: "导航菜单" })).toBeVisible({ timeout: 1500 });
      }).toPass({ timeout: 20_000 });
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
    // 08 系统设置按「设置分类」切换参数表单：先看数据与行情，再看系统状态
    await page.getByRole("tab", { name: "数据与行情" }).click();
    await expect(page.getByText("数据来源授权透明清单（公开展示 vs 研究受限）")).toBeVisible();
    await page.getByRole("tab", { name: "系统状态" }).click();
    await expect(page.getByText("系统各项功能运行状态")).toBeVisible();
    await expect(page.getByText("本地量化引擎")).toBeVisible();
    await expect(page.getByRole("button", { name: /导出脱敏诊断包/ }).first()).toBeVisible();
  });

  test("renders v4.6 Theme Rotation and Observation-Only Anomaly Radar in plain Chinese on Screener", async ({ page }) => {
    await page.goto("/screener", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("热门主线强弱与涨跌家数")).toBeVisible();
    await expect(page.getByText("AI 算力与云基础设施").first()).toBeVisible();
    await expect(page.getByText("今日放量与异动观察")).toBeVisible();
    await expect(page.getByText("仅观察提醒 · 不是买卖指令")).toBeVisible();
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
        group: "核心示例池",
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
        group: "核心示例池",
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
        group: "全球科技示例",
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
          name: idx === 0 ? "核心示例池" : idx === 6 ? "全球科技示例" : `示例分组 ${idx + 1}`,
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

    await page.goto("/", { waitUntil: "domcontentloaded" });
    const skipOnboarding = page.getByRole("button", { name: /跳过/ });
    if (await skipOnboarding.isVisible().catch(() => false)) {
      await skipOnboarding.click();
    }

    await page.getByRole("tab", { name: /自选 \(60\)/ }).click();
    await expect(page.getByRole("button", { name: "全部 (60)" })).toBeVisible();
    await expect(page.getByRole("button", { name: "展开全部 8 个分组" })).toBeVisible();
    await expect(page.getByText("已显示 40 / 60 只")).toBeVisible();

    await page.getByLabel("在关注列表中筛选标的").fill("RKLB");
    await expect(page.getByText("Rocket Lab")).toBeVisible();
    await expect(page.getByText("$28.64")).toBeVisible();
  });

  test("renders V5.4 4-step strategy workflow, K-line Indicator V2 & ledger signal overlay, and consolidated trading tabs", async ({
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

    // 2. /trend: 指标叠加面板（默认收起，点「指标」展开）+ 策略账本信号开关
    await page.goto("/trend?symbol=NVDA", { waitUntil: "domcontentloaded" });
    const indSelect = page.getByLabel("选择要叠加到 K 线的趋势指标");
    // dev 模式首屏 hydration 未完成时点击会被吞掉，用 toPass 重试「展开面板 → 断言可见」
    await expect(async () => {
      await page.getByRole("button", { name: "指标", exact: true }).click();
      await expect(indSelect).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 20_000 });
    await indSelect.selectOption("tpl:01_signal_forge_multi_confluence");
    await expect(page.getByText(/已叠：多指标共振信号锻造台/)).toBeVisible();
    const chart = page.getByTestId("chanlun-chart");
    await expect(chart).toHaveAttribute("data-indicator-series-count", "1");
    await expect(chart).toHaveAttribute("data-indicator-signal-count", "1");
    const indicatorLegend = page.getByTestId("chanlun-indicator-legend");
    await expect(indicatorLegend).toContainText("指标图例 · 多指标共振信号锻造台");
    await expect(indicatorLegend).toContainText("主图 · EMA快线");
    await expect(indicatorLegend).toContainText("预览信号 1 个");
    const mainPlot = page.getByTestId("chanlun-main-plot");
    await expect(mainPlot.locator("canvas").first()).toBeVisible();
    await page.waitForTimeout(150);
    const withIndicatorPixels = await mainPlot.screenshot();
    await mainPlot.screenshot({ path: testInfo.outputPath("indicator-overlay-on.png") });
    await page.getByRole("button", { name: "清除指标", exact: true }).click();
    await expect(indicatorLegend).toBeHidden();
    await expect(chart).toHaveAttribute("data-indicator-series-count", "0");
    await expect(chart).toHaveAttribute("data-indicator-signal-count", "0");
    await page.waitForTimeout(150);
    const clearedPixels = await mainPlot.screenshot();
    await mainPlot.screenshot({ path: testInfo.outputPath("indicator-overlay-off.png") });
    expect(Buffer.compare(withIndicatorPixels, clearedPixels)).not.toBe(0);
    await expect(page.getByRole("button", { name: /策略账本信号/ })).toBeVisible();

    // 3. /trading: consolidated 5 primary tabs + virtual account & manual ownership bridge + ?tab=onchain deep link
    await page.goto("/trading", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("独立多标策略虚拟盘 & 底仓归属保护概览")).toBeVisible();
    await expect(page.getByRole("link", { name: "策略中心 · 四步检验 →" })).toBeVisible();

    await page.goto("/trading?tab=onchain", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("button", { name: "链上现货六维风控" })).toBeVisible();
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
    await expect(search).toHaveAttribute("data-search-hydrated", "true");
    await search.fill("NV");
    await expect.poll(() => searchCalls).toBe(1);
    await expect(page.getByText("搜索服务不可用").filter({ visible: true }).first()).toBeVisible();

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

    // 1. Home `/` immediately displays the Autonomous Shadow Autopilot Cockpit in read-only/sandbox visitor mode
    await page.goto("/", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("模拟交易（影子盘）总览")).toBeVisible();
    await expect(page.getByText("虚拟资金自动模拟 · 零真金风险")).toBeVisible();

    // 2. `/signals` opens directly into 4 unified tabs & consensus view (without duplicate cockpit)
    await page.goto("/signals", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "信号中心", level: 1 })).toBeVisible();
    await expect(page.getByRole("tab", { name: /今日买卖机会/ })).toBeVisible();
    await expect(page.getByTestId("shadow-alpha-arena-panel")).toBeVisible();

    // 3. `/trading` opens directly into visitor Shadow hub with explicit Admin Login banner
    await page.goto("/trading", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("heading", { name: "模拟交易（影子盘）与风控", level: 1 })).toBeVisible();
    await expect(page.getByTestId("page-admin-login-banner")).toBeVisible();
    await expect(page.getByText("虚拟模拟盘 · 零真金风险")).toBeVisible();
    const arenaPanel = page.getByTestId("shadow-alpha-arena-panel");
    await expect(arenaPanel).toBeVisible();
    await expect(arenaPanel.getByText("影子盘竞技场 · 多策略共识焦点与优胜劣汰")).toBeVisible();
    await expect(arenaPanel.getByText("多策略共振看多").first()).toBeVisible();
    // Public visitor must NOT see admin-only digest trigger
    await expect(arenaPanel.getByRole("button", { name: "发送精选速报邮件" })).toHaveCount(0);

    // 4. `/settings` shows Admin Login banner + email status card (without exposing visitor write form)
    await page.goto("/settings", { waitUntil: "load" });
    await expect(page.getByTestId("page-admin-login-banner")).toBeVisible();
    await page.getByRole("tab", { name: "消息与邮件" }).click();
    await expect(page.getByRole("heading", { name: /交易机会邮件提醒/ }).first()).toBeVisible();
    await expect(page.getByTestId("resend-vault-form")).toHaveCount(0);

    // 5. V6.0 `/strategy?tab=copilot`: visitor runs 1x+2x backtest and saves to local browser sandbox
    await page.goto("/strategy?tab=copilot", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("AI 一句话写策略 · 自动回测 & 一键投入影子盘")).toBeVisible();
    const draftResult = page.getByTestId("copilot-draft-result");
    await expect(async () => {
      await page.getByRole("button", { name: "立即生成策略并跑历史回测" }).click();
      await expect(draftResult).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 20_000 });
    await expect(
      draftResult.getByText("+18.60%", { exact: true }),
    ).toBeVisible();
    await expect(async () => {
      await page.getByRole("button", { name: "一键固化并投入自动影子虚拟盘" }).click();
      await expect(page.getByText(/已保存至浏览器本地模拟沙箱/).first()).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 20_000 });

    expect(pageErrors).toEqual([]);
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
    await expect(page.getByRole("heading", { name: "五维量化体检", level: 1 })).toBeVisible();
    const quantPanel = page.getByTestId("quant-analysis-workbench");
    await expect(quantPanel).toBeVisible();
    await expect(page.getByTestId("quant-composite-score-card").getByText("81.4")).toBeVisible();
    await expect(quantPanel.getByText("强势放量突破").first()).toBeVisible();
    await expect(quantPanel.getByText("71.4%").first()).toBeVisible();

    // Visitor launch saves safely to local browser sandbox without touching shared DB
    await quantPanel.getByRole("button", { name: "一键据此生成策略并投入自动影子盘" }).click();
    await expect(page.getByTestId("quant-launch-success")).toBeVisible();
    await expect(page.getByTestId("quant-launch-success").getByText(/本地沙箱 · 已保存/).first()).toBeVisible();

    // Switch to Tab 2 via unified ResearchHubSwitch (5Y probability model with real nested ModelCard objects -> MUST NOT throw React Error #31!)
    await page.getByTestId("research-hub-switcher").getByRole("button", { name: /5 年概率与情景/ }).click();
    await expect(page.getByTestId("ml-5y-workbench")).toBeVisible();
    const mcStrip = page.getByTestId("ml-model-card-strip");
    await expect(mcStrip).toBeVisible();
    await expect(mcStrip.getByText(/2022-01-03 ~ 2025-11-28/)).toBeVisible();
    await expect(mcStrip.getByText("[0.461, 0.542]")).toBeVisible();

    expect(pageErrors).toEqual([]);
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

    const cockpit = page.getByTestId("shadow-autopilot-cockpit");
    await expect(cockpit).toBeVisible();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(CNY\)/)).toBeVisible();
    await cockpit.getByRole("button", { name: "USD $" }).click();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(USD\)/)).toBeVisible();
    await cockpit.getByRole("button", { name: "CNY ¥" }).click();
    await expect(cockpit.getByText(/模拟盘折合总资产 \(CNY\)/)).toBeVisible();

    // Local watchlist add without login wall
    const watchInput = page.getByPlaceholder(/添加自选代码/);
    await expect(watchInput).toBeVisible();
    await watchInput.fill("TSLA");
    await page.getByRole("button", { name: "添加", exact: true }).click();
    await expect(page.getByText(/已加入本地自选：TSLA/).first()).toBeVisible();

    // News Impact Analysis button opens analysis drawer without redirecting to /login!
    await page.getByRole("button", { name: "分析", exact: true }).first().click();
    const drawer = page.getByRole("dialog", { name: "事件影响分析" });
    await expect(drawer).toBeVisible();
    await expect(drawer.getByText("行业景气度与订单预期上修")).toBeVisible();
    await page.keyboard.press("Escape");

    // 2. Visitor `/signals`: 4-tab plain-Chinese layout + Public Brief & Monitor
    await page.goto("/signals", { waitUntil: "load" });
    await expect(page.getByRole("tab", { name: /今日买卖机会/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /实战早晚报/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /盘中异动与扫描/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /历史胜率账本/ })).toBeVisible();

    await page.getByRole("tab", { name: /实战早晚报/ }).click();
    const briefPanel = page.getByTestId("shadow-daily-brief-panel");
    await expect(briefPanel).toBeVisible();
    await expect(briefPanel.getByText("今日实战早晚报 · 模拟交易（影子盘）与精选机会")).toBeVisible();
    await expect(briefPanel.getByText(/多头顺势 · 聚焦共振龙头/).first()).toBeVisible();

    await page.getByRole("tab", { name: /盘中异动与扫描/ }).click();
    const monitorPanel = page.getByTestId("shadow-monitor-panel");
    await expect(monitorPanel).toBeVisible();
    await expect(monitorPanel.getByText("跨市场盘中异动与自动影子盘监控")).toBeVisible();
    await expect(monitorPanel.getByText(/NVDA 新开仓买入/).first()).toBeVisible();

    // 3. Admin session: Encrypted Email Vault save on `/settings` + Autopilot Run & Arena Digest on `/trading`
    viewerIsAdmin = true;
    await page.goto("/settings", { waitUntil: "load" });
    await page.getByRole("tab", { name: "消息与邮件" }).click();
    const vaultForm = page.getByTestId("resend-vault-form");
    await expect(vaultForm).toBeVisible();
    await vaultForm.getByLabel("邮件发送密钥").fill("re_example_placeholder");
    await vaultForm.getByLabel("默认收件邮箱").fill("trader@example.com");
    await vaultForm.getByRole("button", { name: "加密保存并发一封测试邮件" }).click();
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

  test("verifies 7-item 3-stage sidebar, unified ResearchHubSwitch inline report view, and CN/US market color toggle", async ({
    page,
    isMobile,
  }) => {
    const pageErrors = collectPageErrors(page);

    await page.goto("/predictions?symbol=NVDA", { waitUntil: "domcontentloaded" });

    if (!isMobile) {
      const primaryNav = page.locator('nav[aria-label="主导航"]');
      await expect(primaryNav).toBeVisible();
      // Flat 8-item navigation (approved design contract §1): no group captions,
      // 系统设置 is the eighth item and /settings stays reachable.
      await expect(primaryNav.locator("ul > li > a")).toHaveCount(8);
      await expect(primaryNav.locator('a[href="/trading"]')).toHaveText("模拟交易");
      await expect(primaryNav.locator('a[href="/settings"]')).toHaveText("系统设置");
      // 投研分析 is highlighted on /predictions
      await expect(primaryNav.locator('a[href="/predictions"]')).toHaveAttribute("aria-current", "page");
      // 系统设置 sits cleanly in the bottom utility dock inside aside
      const sidebar = page.locator('aside[aria-label="侧边栏"]');
      await expect(sidebar.locator('a[href="/settings"]')).toBeVisible();
    }

    // Unified ResearchHubSwitch switches cleanly to inline AI Evidence Report (?view=report&symbol=NVDA)
    const hubSwitch = page.getByTestId("research-hub-switcher");
    await expect(hubSwitch).toBeVisible();
    await expect(async () => {
      await hubSwitch.getByRole("button", { name: /AI 证据链研报/ }).click();
      await expect(page).toHaveURL(/\/predictions\?.*view=report/, { timeout: 1500 });
    }).toPass({ timeout: 20_000 });
    await expect(page).toHaveURL(/symbol=NVDA/);
    if (!isMobile) {
      await expect(page.locator('nav[aria-label="主导航"] a[href="/predictions"]')).toHaveAttribute(
        "aria-current",
        "page",
      );
    }

    // Settings: 涨跌配色单选 → 「保存设置」后立即生效并写入本机偏好（草稿式保存，参考图行为）
    await page.goto("/settings", { waitUntil: "load" });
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
      // The server-rendered menu button can receive an early click before hydration
      // attaches its handler. Retry the real interaction without weakening the assertion.
      await expect(async () => {
        await page.getByRole("button", { name: "打开导航菜单" }).click();
        await expect(page.getByTestId("mobile-admin-login")).toBeVisible({ timeout: 1500 });
      }).toPass({ timeout: 20_000 });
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

    // 4. `/research?symbol=NVDA` redirects to `/predictions?view=report&symbol=NVDA`
    await page.goto("/research?symbol=NVDA", { waitUntil: "load" });
    await expect(page).toHaveURL(/\/predictions\?.*view=report/);
    await expect(page).toHaveURL(/symbol=NVDA/);

    expect(forbiddenResponses).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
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
      await expect(page.getByText("数据更新时间未知", { exact: true })).toBeVisible();

      homeScript.resolve();
      await expect(page.getByText(/^数据更新 \d/)).toBeVisible();
      await expect(page.getByRole("region", { name: "市场概览" }).getByText("13,579.24", { exact: true })).toBeVisible();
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

  test("loads authoritative exchange calendar on stock deep links and after refresh", async ({
    page,
  }) => {
    let pulseRequests = 0;
    await page.route("**/api/workbench/pulse*", (route) => {
      pulseRequests += 1;
      const sessions =
        pulseRequests === 1
          ? [
              {
                market: "us_equity",
                market_code: "US",
                label: "美股",
                timezone: "America/New_York",
                local_time: "09:30",
                status: "CLOSED",
                status_label: "法定节假日休市",
                countdown_label: "距下轮开盘 3天",
                is_open: false,
                is_holiday: true,
              },
            ]
          : [
              {
                market: "us_equity",
                market_code: "US",
                label: "美股",
                timezone: "America/New_York",
                local_time: "13:05",
                status: "CLOSED",
                status_label: "提前收盘已休市（13:00）",
                countdown_label: "距下轮开盘 2天 18h",
                is_open: false,
                is_early_close: true,
                regular_close_local: "13:00",
              },
            ];
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ all_sessions: sessions }),
      });
    });

    await page.goto("/stock/NVDA", { waitUntil: "domcontentloaded" });
    const marketStatus = page.locator("[data-market-status]").filter({ visible: true }).first();
    await expect(marketStatus).toContainText("美股");
    await expect(marketStatus).toContainText("法定节假日休市");
    await expect(marketStatus).not.toContainText("日历同步中");

    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(marketStatus).toContainText("提前收盘已休市（13:00）");
    expect(pulseRequests).toBeGreaterThanOrEqual(2);
  });

  test("keeps home insight, AI view and sector sources scoped to the selected market", async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile, "Desktop coverage for the four-market content switch");

    const marketRequests: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (
        url.pathname.startsWith("/api/market/regime") ||
        url.pathname.startsWith("/api/market/temperature") ||
        url.pathname.startsWith("/api/intelligence/rotation") ||
        url.pathname.startsWith("/api/market/sectors")
      ) {
        marketRequests.push(`${url.pathname}${url.search}`);
      }
    });

    await page.route("**/api/market/regime*", (route) =>
      route.fulfill({
        json: {
          updated_at: "2026-12-05T01:30:00Z",
          vix_regime: {
            available: true,
            badge_zh: "波动率偏低",
            summary_zh: "美股 VIX 期限结构处于平静区间。",
            tone: "positive",
          },
          cross_market_liquidity: {
            available: true,
            badge_zh: "流动性平稳",
            summary_zh: "信用与美元压力未触发警报。",
            stress_level: "normal",
          },
        },
      }),
    );
    await page.route("**/api/market/temperature*", (route) =>
      route.fulfill({
        json: {
          updated_at: "2026-12-05T01:31:00Z",
          dimensions: [
            {
              key: "intraday_bubble_score",
              title_zh: "盘中过热",
              score: 52,
              status_zh: "短线情绪中性",
            },
            {
              key: "macro_bottom_score",
              title_zh: "中期底部",
              score: 41,
              status_zh: "尚未形成右侧确认",
            },
          ],
        },
      }),
    );
    await page.route("**/api/intelligence/rotation*", (route) =>
      route.fulfill({
        json: {
          as_of: "2026-12-05T01:32:00Z",
          horizon_label_zh: "近 5 日",
          plain_takeaway_zh: "美股主题轮动由科技领先。",
          themes: [],
        },
      }),
    );
    await page.route("**/api/market/sectors*", (route) =>
      route.fulfill({
        json: {
          period: "1d",
          basis: "SPDR",
          as_of: "2026-12-05T01:33:00Z",
          items: [
            {
              symbol: "XLK",
              name: "科技",
              en_name: "Technology",
              price: 220,
              change_percent: 1.2,
              quality_status: "DELAYED",
              source: "mock",
              as_of: "2026-12-05T01:33:00Z",
              available: true,
            },
          ],
        },
      }),
    );
    await page.route("**/api/intelligence/news*", (route) => {
      const scope = new URL(route.request().url()).searchParams.get("scope") || "all";
      return route.fulfill({
        json: {
          as_of: "2026-12-05T01:34:00Z",
          scope,
          quality_status: "DELAYED",
          sources_used: ["mock"],
          source_errors: [],
          cache_hit: false,
          count: 9,
          sentiment_summary: {
            bullish_count: 5,
            bearish_count: 2,
            neutral_count: 2,
            alignment: "BULLISH",
            alignment_label_zh: "偏多",
            avg_relevance: 3,
            scoring_method: "mock",
          },
          items: [],
        },
      });
    });

    await page.goto("/", { waitUntil: "domcontentloaded" });
    const newsCard = page.getByRole("region", { name: "今日要闻与智能预警" });
    const sectorCard = page.getByRole("region", { name: "行业表现" });
    await newsCard.getByRole("tab", { name: "市场解读" }).click();
    await expect(newsCard.getByText(/美股 VIX ·/)).toBeVisible();
    await expect(sectorCard).toContainText("科技");
    const usRequestCount = marketRequests.length;
    expect(usRequestCount).toBeGreaterThan(0);

    for (const { id, label, readCopy, aiCopy } of [
      {
        id: "hk",
        label: "港股",
        readCopy: "港股暂无独立的 VIX、市场温度与流动性解读数据",
        aiCopy: "港股资讯情绪：偏多",
      },
      {
        id: "cn",
        label: "A股",
        readCopy: "A 股暂无独立的 VIX、市场温度与流动性解读数据",
        aiCopy: "A股资讯情绪：偏多",
      },
      {
        id: "crypto",
        label: "加密",
        readCopy: "加密市场暂无可核验的市场解读数据",
        aiCopy: "加密市场暂无按市场范围授权的资讯情绪数据",
      },
    ] as const) {
      await page
        .locator(`[data-market-switch="${id}"]`)
        .filter({ visible: true })
        .first()
        .click();
      await expect(sectorCard).toContainText(`行业表现（${label}）`);
      await expect(sectorCard).toContainText("当前不套用美股 SPDR 行业口径");
      await newsCard.getByRole("tab", { name: "市场解读" }).click();
      await expect(newsCard.getByText(readCopy)).toBeVisible();
      await newsCard.getByRole("tab", { name: "AI 观点" }).click();
      await expect(newsCard.getByText(aiCopy)).toBeVisible();
    }

    expect(marketRequests.slice(usRequestCount)).toEqual([]);
  });

  test("enforces per-request nonce CSP without unsafe-inline in script-src and passes WCAG 2.2 AA axe-core audit with 0 critical/serious violations", async ({
    page,
  }) => {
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

    // Run automated WCAG 2.2 AA axe-core scan across representative core routes
    const auditRoutes = ["/", "/screener", "/signals", "/predictions", "/login"];
    for (const routePath of auditRoutes) {
      await page.goto(routePath, { waitUntil: "domcontentloaded" });
      await expect(page.locator("h1").first()).toBeVisible();
      // 入场动画（例如淡入）会让元素在采样瞬间处于半透明，
      // axe 会把「底色与文字混合后的颜色」当成真实颜色，从而误报对比度不足。
      // 这里只关掉动画与过渡，让元素停在最终状态；不去改 opacity 等真实样式。
      await page.addStyleTag({
        content: "*,*::before,*::after{animation:none !important;transition:none !important}",
      });
      await page.waitForTimeout(300);
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
        .analyze();
      const blocking = results.violations.filter(
        (v) => v.impact === "critical" || v.impact === "serious",
      );
      expect(
        blocking.map((v) => ({
          route: routePath,
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 140)),
        })),
        `WCAG 2.2 AA critical/serious violations on ${routePath}`,
      ).toEqual([]);
    }

    expect(cspErrors).toEqual([]);
  });
});
