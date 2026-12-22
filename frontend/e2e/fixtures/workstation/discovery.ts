import type { Route } from "@playwright/test";

export function mockDiscovery(route: Route, path: string): Promise<void> | undefined {
  if (path.endsWith("/market/stream")) {
    return route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream", "cache-control": "no-store" },
      body: "",
    });
  }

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
        summary_zh: "当前共有 8 类免费/本地数据源可直接正常使用；另有 3 类高价付费专业数据未接入。",
        honesty_pledge_zh: "所有行情与公告都写明来源和更新时间，绝不编造虚假数据。",
        tiers: [],
        counts: { total: 11, free_active: 8, optional_configured: 0, unlicensed_paid: 3 },
        sources: [
          {
            source_id: "sec_edgar",
            name_zh: "美国证监会官方公告与财报库（SEC EDGAR）",
            tier: "S0",
            tier_label_zh: "官方权威公开源",
            entitlement: "FREE_PUBLIC",
            configured: true,
            available: true,
            markets: ["US"],
            market_labels_zh: ["美股"],
            delay_label_zh: "官方披露后同步（无需付费）",
            capabilities_zh: ["年报/季报"],
            plain_summary_zh: "免费直连美国证监会官方数据库。",
            limitations_zh: "仅覆盖美股。",
            formal_signal_eligible: true,
          },
          {
            source_id: "opra_live_options_flow",
            name_zh: "美股实时期权扫单流（OPRA 付费专业源）",
            tier: "S1",
            tier_label_zh: "未接入的付费专业源",
            entitlement: "UNAVAILABLE",
            configured: false,
            available: false,
            markets: ["US"],
            market_labels_zh: ["美股期权"],
            delay_label_zh: "当前未接入",
            capabilities_zh: [],
            plain_summary_zh: "未接入付费源，绝不编造实时期权大单。",
            limitations_zh: "暂未接入。",
            formal_signal_eligible: false,
          },
        ],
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
}
