import type { Route } from "@playwright/test";

export function mockCopilot(route: Route, path: string): Promise<void> | undefined {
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
}
