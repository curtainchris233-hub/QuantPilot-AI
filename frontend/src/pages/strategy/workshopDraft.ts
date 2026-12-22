export type EditorMode = "visual" | "yaml";
export type WorkshopTfMode = "1d+4h" | "1d" | "4h";

export const NL_STRATEGY_PRESETS: ReadonlyArray<{
  readonly id: string;
  readonly label: string;
  readonly prompt: string;
}> = [
  {
    id: "trend_4h",
    label: "4h 趋势突破",
    prompt: "美股 4h 趋势突破：收盘站上 EMA20、ADX>20、放量1.5倍，2倍ATR止损，3R止盈，最多持仓5天",
  },
  {
    id: "rsi_mr",
    label: "Wilder RSI 回归",
    prompt: "美股 1d RSI 均值回归：站上 SMA200 且 RSI<34，2倍ATR止损，2.5R止盈，最多持仓5天",
  },
  {
    id: "ttm_squeeze",
    label: "TTM 挤压突破",
    prompt: "美股 1d TTM Squeeze 波动率挤压突破：放量1.4倍，2倍ATR止损，3.5R止盈，最多持仓12天",
  },
];

export interface WorkshopDraft {
  readonly strategyId: string;
  readonly symbol: string;
  readonly tfMode: WorkshopTfMode;
  readonly emaFast: number;
  readonly emaSlow: number;
  readonly volRatioMin: number;
  readonly stopLossAtrMult: number;
  readonly takeProfitRMult: number;
  readonly maxHoldingBars: number;
}

export const DEFAULT_WORKSHOP: WorkshopDraft = {
  strategyId: "A1_TSMOM_EMA_ADX",
  symbol: "NVDA",
  tfMode: "1d+4h",
  emaFast: 12,
  emaSlow: 34,
  volRatioMin: 1.15,
  stopLossAtrMult: 2.0,
  takeProfitRMult: 3.0,
  maxHoldingBars: 15,
};

export const QUICK_SYMBOLS = ["NVDA", "AAPL", "MSFT", "AVGO", "QQQ", "SPY", "0700.HK", "BTC-USDT"] as const;

export const STRATEGY_TEMPLATE_META: Readonly<
  Record<
    string,
    {
      title: string;
      family: string;
      hypothesis: string;
      expectedRegimes: string[];
      failureModes: string[];
      invalidation: string;
    }
  >
> = {
  A1_TSMOM_EMA_ADX: {
    title: "A1 · 趋势跟踪 (TSMOM + EMA + Wilder ADX)",
    family: "TREND_FOLLOWING",
    hypothesis: "波动率归一化时序动量配合 EMA 多头排列与 Wilder ADX>=20 可捕获中波段趋势延续。",
    expectedRegimes: ["UP_LOW_VOL", "UP_NORMAL"],
    failureModes: ["RANGE_HIGH_VOL", "SIDEWAYS_WHIPSAW"],
    invalidation: "宽幅无趋势拉锯市 ADX<15 或 2x 成本净收益转负。",
  },
  B1_SWING_3_5D_ATR: {
    title: "B1 · 3-5日 ATR 波动率归一化短线动量",
    family: "SHORT_TERM_MOMENTUM",
    hypothesis: "3-5 日 ATR 归一化强动量叠加温和放量与未过热 Wilder RSI 存在短波段惯性延续。",
    expectedRegimes: ["UP_LOW_VOL", "UP_NORMAL"],
    failureModes: ["RANGE_HIGH_VOL", "OVERNIGHT_GAP_REVERSAL"],
    invalidation: "高波震荡市次日即反转或 2x 成本吞噬全部短波段期望。",
  },
  D1_TTM_SQUEEZE_ORB: {
    title: "D1 · TTM Squeeze 波动率挤压突破",
    family: "VOLATILITY_BREAKOUT",
    hypothesis: "布林带收敛入肯特纳通道后的放量突破具备非对称向上扩张赔率。",
    expectedRegimes: ["UP_LOW_VOL", "RANGE_LOW_VOL"],
    failureModes: ["RANGE_HIGH_VOL", "FALSE_BREAKOUT_REVERSAL"],
    invalidation: "突破后跌回箱体上沿下方或高波假突破率上升。",
  },
  C1_RSI_ZSCORE_MR: {
    title: "C1 · 顺大势 Wilder RSI / Z-Score 均值回归",
    family: "MEAN_REVERSION",
    hypothesis: "长周期上升趋势中的短期流动性超卖在 1-5 日倾向回归均值。",
    expectedRegimes: ["RANGE_LOW_VOL", "UP_LOW_VOL", "UP_NORMAL"],
    failureModes: ["DOWN_TREND", "CRISIS_GAP_DOWN"],
    invalidation: "单边下行体制强制熔断禁开多。",
  },
  E1_CAUSAL_STRUCTURE: {
    title: "E1 · 严格因果市场结构 (Sweep & Reclaim)",
    family: "MARKET_STRUCTURE",
    hypothesis: "刺穿前期波段低点扫损后当日强收回结构位之上存在波段反转机会。",
    expectedRegimes: ["UP_LOW_VOL", "RANGE_LOW_VOL"],
    failureModes: ["DOWN_TREND", "RANGE_HIGH_VOL"],
    invalidation: "跌破扫损结构锚点或前缀截断审计检出重绘。",
  },
  F1_VWAP_CMF_PROXY: {
    title: "F1 · VWAP + CMF 量价代理共振",
    family: "VOLUME_ORDERFLOW",
    hypothesis: "站稳 RollingVWAP 且 CMF 资金流为正叠加温和放量反映买盘延续。",
    expectedRegimes: ["UP_LOW_VOL", "UP_NORMAL", "RANGE_LOW_VOL"],
    failureModes: ["RANGE_HIGH_VOL", "DOWN_TREND"],
    invalidation: "CMF 转负且跌破 RollingVWAP。",
  },
  H1_FREE_PEAD: {
    title: "H1-Free · SEC 公告时间 + 放量跳空 PEAD",
    family: "EVENT_DRIVEN_PEAD",
    hypothesis: "基于免费 SEC 披露时间映射财报后首个完整交易日并结合放量跳空捕捉 5-15 日漂移。",
    expectedRegimes: ["UP_LOW_VOL", "UP_NORMAL", "RANGE_LOW_VOL"],
    failureModes: ["DOWN_TREND", "SELL_THE_NEWS_REVERSAL"],
    invalidation: "跌破跳空日低点或 2x 成本期望转负。",
  },
};

/**
 * Generates an isomorphic, 100% schema-valid `StrategySpecV2` YAML string
 * without any forbidden hardcoded slippage/commission overrides.
 */
export function buildStrategySpecYaml(draft: WorkshopDraft): string {
  const meta = STRATEGY_TEMPLATE_META[draft.strategyId] ?? STRATEGY_TEMPLATE_META.A1_TSMOM_EMA_ADX;
  const tf = draft.tfMode === "4h" ? "4h" : "1d";
  const fast = Math.max(3, Math.min(60, Math.round(draft.emaFast)));
  const slow = Math.max(fast + 2, Math.min(200, Math.round(draft.emaSlow)));
  const vr = Math.max(0.8, Math.min(4.0, Number(draft.volRatioMin) || 1.15));
  const stopMult = Math.max(0.5, Math.min(10.0, Number(draft.stopLossAtrMult) || 2.0));
  const tpMult = Math.max(0.5, Math.min(20.0, Number(draft.takeProfitRMult) || 3.0));
  const holdBars = Math.max(1, Math.min(252, Math.round(draft.maxHoldingBars) || 15));

  if (draft.strategyId === "C1_RSI_ZSCORE_MR") {
    return `api_version: "quantpilot.strategy/v2"
id: "${draft.strategyId}"
version: "2.0.0"
title: "${meta.title}"
family: "${meta.family}"
market: "US"
timeframe: "${tf}"
direction: "LONG_ONLY"
source_origin: "VISUAL_BUILDER"
lifecycle_stage: "RESEARCH_DRAFT"
execution_timing: "NEXT_OPEN"
cost_profile: "MARKET_REALISTIC"
stress_multiplier: 1.0
idea_card:
  hypothesis: "${meta.hypothesis}"
  expected_regimes: [${meta.expectedRegimes.map((r) => `"${r}"`).join(", ")}]
  known_failure_modes: [${meta.failureModes.map((r) => `"${r}"`).join(", ")}]
  invalidation_criteria: "${meta.invalidation}"
indicator_bindings:
  - alias: "sma_slow"
    fn: "sma"
    unit: "PRICE"
    smoothing_method: "sma"
    params: { length: ${Math.max(50, slow)} }
  - alias: "ema_fast"
    fn: "ema"
    unit: "PRICE"
    smoothing_method: "ema"
    params: { length: ${fast} }
  - alias: "rsi_14"
    fn: "rsi"
    unit: "RATIO_0_100"
    smoothing_method: "wilder"
    params: { length: 14 }
  - alias: "z_20"
    fn: "rolling_zscore"
    unit: "ZSCORE"
    smoothing_method: "none"
    params: { length: 20 }
hard_gates:
  - "close > sma_slow"
entry_dsl: "rsi_14 < 35 or z_20 <= -1.6"
exit_dsl: "close > ema_fast or rsi_14 >= 60"
risk:
  stop_loss_atr_mult: ${stopMult.toFixed(1)}
  take_profit_r_mult: ${tpMult.toFixed(1)}
  max_holding_bars: ${holdBars}`;
  }

  return `api_version: "quantpilot.strategy/v2"
id: "${draft.strategyId}"
version: "2.0.0"
title: "${meta.title}"
family: "${meta.family}"
market: "US"
timeframe: "${tf}"
direction: "LONG_ONLY"
source_origin: "VISUAL_BUILDER"
lifecycle_stage: "RESEARCH_DRAFT"
execution_timing: "NEXT_OPEN"
cost_profile: "MARKET_REALISTIC"
stress_multiplier: 1.0
idea_card:
  hypothesis: "${meta.hypothesis}"
  expected_regimes: [${meta.expectedRegimes.map((r) => `"${r}"`).join(", ")}]
  known_failure_modes: [${meta.failureModes.map((r) => `"${r}"`).join(", ")}]
  invalidation_criteria: "${meta.invalidation}"
indicator_bindings:
  - alias: "ema_fast"
    fn: "ema"
    unit: "PRICE"
    smoothing_method: "ema"
    params: { length: ${fast} }
  - alias: "ema_slow"
    fn: "ema"
    unit: "PRICE"
    smoothing_method: "ema"
    params: { length: ${slow} }
  - alias: "adx_14"
    fn: "adx"
    output_field: "adx"
    unit: "RATIO_0_100"
    smoothing_method: "wilder"
    params: { length: 14 }
  - alias: "vr_5_20"
    fn: "volume_ratio"
    unit: "VOL_RATIO"
    smoothing_method: "sma"
    params: { short_win: 5, long_win: 20 }
  - alias: "atr_14"
    fn: "atr"
    unit: "ATR"
    smoothing_method: "wilder"
    params: { length: 14 }
hard_gates:
  - "adx_14 >= 20"
entry_dsl: "ema_fast > ema_slow and close > ema_fast and vr_5_20 >= ${vr.toFixed(2)} and (close - ema_fast) <= 2.2 * atr_14"
exit_dsl: "ema_fast < ema_slow or close < ema_slow"
risk:
  stop_loss_atr_mult: ${stopMult.toFixed(1)}
  take_profit_r_mult: ${tpMult.toFixed(1)}
  max_holding_bars: ${holdBars}`;
}

export const INVALID_AUDIT_SAMPLE_YAML = `api_version: "quantpilot.strategy/v2"
id: "demo_invalid_spec"
version: "2.0.0"
title: "违规示例（量纲错配 + 前视偏移 + 硬编码滑点）"
family: "MEAN_REVERSION"
market: "US"
timeframe: "1d"
direction: "LONG_ONLY"
source_origin: "USER_DSL"
lifecycle_stage: "RESEARCH_DRAFT"
execution_timing: "NEXT_OPEN"
slippage_bps: 5
idea_card:
  hypothesis: "用于验证编译器对量纲、前视与硬编码成本的静态拦截。"
indicator_bindings:
  - alias: "rsi_14"
    fn: "rsi"
    unit: "RATIO_0_100"
    smoothing_method: "wilder"
    params: { length: 14 }
hard_gates: []
entry_dsl: "rsi_14 < 0.7 and shift(close, -1) > close"
exit_dsl: "close < rsi_14"
risk:
  stop_loss_atr_mult: 1.5
  take_profit_r_mult: 2.5
  max_holding_bars: 5`;
