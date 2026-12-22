import type { Route } from "@playwright/test";

export function mockGovernance(route: Route, path: string): Promise<void> | undefined {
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
}
