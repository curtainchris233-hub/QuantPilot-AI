import type { Route } from "@playwright/test";

export function mockStrategy(route: Route, path: string): Promise<void> | undefined {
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
}
