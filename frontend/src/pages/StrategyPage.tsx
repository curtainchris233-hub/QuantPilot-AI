import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  FlaskConical,
  Grid2x2,
  Lock,
  Play,
  ShieldAlert,
  ShieldCheck,
  Skull,
  Sparkles,
  X,
} from "lucide-react";
import { EquityCurveChart, type EquitySeriesPoint } from "@/components/EquityCurveChart";
import { SegmentedControl } from "@/components/SegmentedControl";
import {
  ApiV2Error,
  compareStrategies,
  draftStrategyFromNl,
  evaluateFactorLab,
  fetchLatestTwelveStageReport,
  fetchStrategyMortality,
  fetchStrategyRegistry,
  retireStrategyMortality,
  runStrategyBacktest,
  runStrategyPlateau,
  runTwelveStageVerification,
  validateStrategySpec,
  type CompareStrategiesResponse,
  type StrategyComparisonRecord,
  type V2BacktestResponse,
  type V2FactorEvaluationItem,
  type V2FactorHorizonPoint,
  type V2FactorLabResponse,
  type V2MortalityCascadeResponse,
  type V2NlDraftResponse,
  type V2PlateauResponse,
  type V2SpecAuditIssue,
  type V2TwelveStageVerifyResponse,
  type V2ValidateSpecResponse,
} from "@/lib/apiV2";
import { useWorkbench } from "@/lib/workbenchContext";
import "./hero2.css";

type StrategyStudioMode = "compare" | "workshop" | "factor-lab";
type EditorMode = "visual" | "yaml";
type WorkshopTfMode = "1d+4h" | "1d" | "4h";
type FactorCostStressMode = "1x" | "2x";

export interface CanonicalFactorOption {
  readonly key: string;
  readonly labelZh: string;
}

export const CANONICAL_FACTOR_OPTIONS: ReadonlyArray<CanonicalFactorOption> = [
  { key: "momentum_5d", labelZh: "5日动量" },
  { key: "momentum_20d", labelZh: "20日动量" },
  { key: "volatility_20d", labelZh: "20日波动" },
  { key: "volume_ratio", labelZh: "量比 5/20" },
  { key: "mean_reversion_zscore", labelZh: "均值回归 Z" },
  { key: "range_compression", labelZh: "ATR 挤压" },
  { key: "wilder_rsi_14", labelZh: "Wilder RSI" },
];

export const MORTALITY_REASON_CODE_OPTIONS: ReadonlyArray<{
  readonly code: string;
  readonly labelZh: string;
}> = [
  { code: "M1_MAX_DRAWDOWN_KILL", labelZh: "M1 回撤红线熔断" },
  { code: "M2_CUSUM_DRIFT", labelZh: "M2 样本外收益漂移" },
  { code: "S8_COST_EROSION", labelZh: "S8 2× 成本吞噬失效" },
  { code: "MANUAL_GOVERNANCE_RETIRE", labelZh: "治理复核主动退役" },
];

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

export type PlateauCellTone = "plateau-pos-strong" | "plateau-pos-mild" | "plateau-flat" | "plateau-neg";

export function classifyPlateauCellTone(oosReturnPct: number, oosTradeCount: number): PlateauCellTone {
  if (!Number.isFinite(oosReturnPct) || oosTradeCount <= 0) return "plateau-flat";
  if (oosReturnPct >= 5.0) return "plateau-pos-strong";
  if (oosReturnPct > 0.0) return "plateau-pos-mild";
  if (oosReturnPct === 0.0) return "plateau-flat";
  return "plateau-neg";
}

export function formatPlateauVerdictZh(verdict: string): { label: string; pillClass: string } {
  const code = String(verdict || "").toUpperCase();
  if (code === "ROBUST_PLATEAU") {
    return { label: "稳健高原", pillClass: "status-pill-ok" };
  }
  if (code === "FRAGILE_PEAK") {
    return { label: "脆弱孤峰", pillClass: "status-pill-warn" };
  }
  return { label: "样本外承压", pillClass: "status-pill-err" };
}

export function formatTwelveStageStatusZh(status: string): { label: string; pillClass: string } {
  const code = String(status || "").toUpperCase();
  if (code === "PASS") {
    return { label: "通过", pillClass: "status-pill-ok" };
  }
  if (code === "FAIL") {
    return { label: "未通过", pillClass: "status-pill-err" };
  }
  if (code === "WARN") {
    return { label: "警告", pillClass: "status-pill-warn" };
  }
  return { label: "待前向", pillClass: "status-pill-neutral" };
}

export function summarizeTwelveStageBadge(
  report:
    | Pick<
        V2TwelveStageVerifyResponse,
        "overall_status" | "core_10_passed" | "passed_stages_count" | "total_stages" | "persisted"
      >
    | null
    | undefined,
): { label: string; pillClass: string; sealTag: string } {
  if (!report) {
    return { label: "尚未验证", pillClass: "status-pill-neutral", sealTag: "待运行 S1–S12" };
  }
  const total = report.total_stages || 12;
  const passed = report.passed_stages_count ?? 0;
  const overall = String(report.overall_status || "").toUpperCase();
  const sealTag = report.persisted ? "已密封入库" : "预演未拆封";

  if (overall === "HOLDOUT_CONTAMINATED") {
    return { label: `保留集污染 (${passed}/${total})`, pillClass: "status-pill-err", sealTag };
  }
  if (report.core_10_passed) {
    return {
      label: `S1-10 通过·待前向 (${passed}/${total})`,
      pillClass: "status-pill-ok",
      sealTag,
    };
  }
  if (overall === "REJECTED" || overall === "REJECTED_PREVIEW") {
    return {
      label: `未过核心门禁 (${passed}/${total})`,
      pillClass: "status-pill-err",
      sealTag,
    };
  }
  return {
    label: `阶段检验 ${passed}/${total}`,
    pillClass: "status-pill-warn",
    sealTag,
  };
}

const FACTOR_LABEL_ZH: Readonly<Record<string, string>> = Object.fromEntries(
  CANONICAL_FACTOR_OPTIONS.map((item) => [item.key, item.labelZh]),
);

export function toggleFactorSelection(
  current: ReadonlyArray<string>,
  target: string,
): string[] {
  if (current.includes(target)) {
    if (current.length <= 1) return [...current];
    return current.filter((item) => item !== target);
  }
  return [...current, target];
}

export function isSurvivorshipBiased(
  res: Pick<V2FactorLabResponse, "survivorship_coverage_ratio" | "survivorship_warning" | "validity_tag">,
): boolean {
  return (
    Boolean(res.survivorship_warning) ||
    res.survivorship_coverage_ratio < 0.95 ||
    String(res.validity_tag || "").toUpperCase() === "EXPLORATORY_SURVIVORSHIP_BIASED"
  );
}

export function isVifCollinearityBlocked(
  item: Pick<V2FactorEvaluationItem, "vif" | "collinearity_blocked">,
): boolean {
  return Boolean(item.collinearity_blocked) || (typeof item.vif === "number" && item.vif > 5.0);
}

export function formatFactorDecaySummary(curve: ReadonlyArray<V2FactorHorizonPoint>): string {
  const targetHorizons = [1, 3, 5, 10];
  const byHorizon = new Map<number, number | null>();
  for (const pt of curve) {
    byHorizon.set(pt.horizon, pt.rank_ic);
  }
  return targetHorizons
    .map((h) => {
      const val = byHorizon.get(h);
      if (typeof val !== "number" || !Number.isFinite(val)) return "—";
      return `${val >= 0 ? "+" : ""}${val.toFixed(2)}`;
    })
    .join(" / ");
}

function fmtSignedDec(val: number | null | undefined, digits = 3): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(digits)}`;
}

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

const DEFAULT_COMPARE_IDS = [
  "A1_TSMOM_EMA_ADX",
  "B1_SWING_3_5D_ATR",
  "D1_TTM_SQUEEZE_ORB",
] as const;

const DEFAULT_WORKSHOP: WorkshopDraft = {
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

const QUICK_SYMBOLS = ["NVDA", "AAPL", "MSFT", "AVGO", "QQQ", "SPY", "0700.HK", "BTC-USDT"] as const;

const STRATEGY_TEMPLATE_META: Readonly<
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

export interface VerdictDisplayMeta {
  readonly shortLabel: string;
  readonly fullLabel: string;
  readonly dotClass: string;
}

export function formatVerdictMeta(verdict: string): VerdictDisplayMeta {
  const code = String(verdict || "").toUpperCase();
  if (code === "RETAIN") {
    return { shortLabel: "保留", fullLabel: "前向保留", dotClass: "status-dot-ok" };
  }
  if (code === "WATCH") {
    return { shortLabel: "观察", fullLabel: "前向观察", dotClass: "status-dot-accent" };
  }
  if (code === "DEMOTE") {
    return { shortLabel: "降权", fullLabel: "降权观察", dotClass: "status-dot-warn" };
  }
  return { shortLabel: "淘汰", fullLabel: "已淘汰", dotClass: "status-dot-err" };
}

function formatStrategyFamilyZh(family: string | null | undefined): string {
  const code = String(family || "").toUpperCase();
  const map: Record<string, string> = {
    TREND_FOLLOWING: "趋势跟踪",
    SHORT_TERM_MOMENTUM: "短线动量",
    VOLATILITY_BREAKOUT: "波动突破",
    MEAN_REVERSION: "均值回归",
    MEAN_REVERSION_MULTI_TF: "多周期均值回归",
    MARKET_STRUCTURE: "市场结构",
    VOLUME_ORDERFLOW: "量价订单流",
    EVENT_DRIVEN_PEAD: "事件驱动",
    SHADOW_MORTALITY: "影子淘汰",
  };
  return map[code] || family || "系统策略";
}

export const VALIDATION_BADGE_LABELS: Readonly<Record<string, string>> = {
  VALIDATED_CHAMPION: "已过门禁",
  CORE_10_PASSED_SHADOW_PENDING: "S1-10 通过·待前向",
  UNVALIDATED_DEMOTED: "未过门禁 · 降权",
  UNVALIDATED_RESEARCH_CANDIDATE: "待验证",
  RETIRED: "已淘汰",
  REVOKED: "已吊销",
};

function formatValidationBadgeZh(badge: string | null | undefined): string {
  const code = String(badge || "").toUpperCase();
  return VALIDATION_BADGE_LABELS[code] || badge || "待验证";
}

function formatLifecycleStageZh(stage: string | null | undefined): string {
  const code = String(stage || "").toUpperCase();
  if (code === "RESEARCH_DRAFT") return "研究草稿";
  if (code === "SHADOW_PAPER") return "前向模拟";
  if (code === "VALIDATED") return "已验证";
  return stage || "研究草稿";
}

function formatBacktestErrorZh(err: unknown, symbol: string, interval: string): string {
  const code =
    err instanceof ApiV2Error && err.detail && typeof err.detail === "object"
      ? String((err.detail as Record<string, unknown>).code || "").toUpperCase()
      : "";
  const rawMsg = err instanceof Error ? err.message : String(err || "");

  if (code === "LOCAL_BARS_NOT_FOUND" || /no local parquet bars found/i.test(rawMsg)) {
    return `本机暂无 ${symbol} (${interval}) 已收盘行情，请切换已同步标的（如 NVDA）或在任务中心补齐`;
  }
  if (code === "INSUFFICIENT_CLOSED_BARS" || /at least 30 closed bars/i.test(rawMsg)) {
    return `${symbol} (${interval}) 本地已收盘 K 线不足 30 根，暂无法运行因果回测`;
  }
  if (code === "INVALID_SYMBOL") {
    return `标的代号「${symbol}」格式无效，请输入标准代码（如 NVDA、AAPL）`;
  }
  if (code === "SPEC_AUDIT_FAILED" || code === "SPEC_PARSE_OR_SCHEMA_ERROR") {
    return "策略规则未通过静态编译审计，请检查左侧明细";
  }
  if (code === "INVALID_MARKET_BARS") {
    return `${symbol} 本地行情质量校验未通过，请先在任务中心修复分区`;
  }
  if (code === "UNKNOWN_STRATEGY_ID") {
    return "未识别的策略模板，请重新选择内置策略家族";
  }
  if (/failed to fetch|networkerror|load failed/i.test(rawMsg)) {
    return "无法连接本地量化计算服务，请确认后台服务已启动";
  }
  if (/[\u4e00-\u9fff]/.test(rawMsg) && rawMsg.length <= 72) {
    return rawMsg;
  }
  return `因果回测暂无法完成（${symbol} · ${interval}），请检查本机行情与参数`;
}

/**
 * Enforces 2..3 distinct strategy IDs for aligned side-by-side comparison.
 */
export function toggleCompareSelection(
  currentIds: ReadonlyArray<string>,
  targetId: string,
): { nextIds: string[]; notice?: string } {
  const exists = currentIds.includes(targetId);
  if (exists) {
    if (currentIds.length <= 2) {
      return { nextIds: [...currentIds], notice: "并排对比至少保留 2 个策略" };
    }
    return { nextIds: currentIds.filter((id) => id !== targetId) };
  }
  const next = [...currentIds];
  if (next.length >= 3) {
    next.shift();
  }
  next.push(targetId);
  return { nextIds: next };
}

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

const INVALID_AUDIT_SAMPLE_YAML = `api_version: "quantpilot.strategy/v2"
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

/**
 * Computes honest annualized CAGR (%) from a date range `"YYYY-MM-DD..YYYY-MM-DD"` and total net return (%).
 * Returns `null` if span < 60 calendar days (avoids misleading annualization of short windows).
 */
export function computeAnnualizedCagrPct(netReturnPct: number, dateRange: string): number | null {
  if (!Number.isFinite(netReturnPct) || !dateRange.includes("..")) return null;
  const [startRaw, endRaw] = dateRange.split("..");
  const t0 = Date.parse(startRaw.trim().slice(0, 10));
  const t1 = Date.parse(endRaw.trim().slice(0, 10));
  if (!Number.isFinite(t0) || !Number.isFinite(t1) || t1 <= t0) return null;
  const days = (t1 - t0) / 86_400_000;
  if (days < 60) return null;
  const growth = 1 + netReturnPct / 100;
  if (growth <= 0) return -100;
  const cagr = (Math.pow(growth, 365.25 / days) - 1) * 100;
  return Number.isFinite(cagr) ? Number(cagr.toFixed(2)) : null;
}

function fmtSignedPct(val: number | null | undefined, digits = 1): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(digits)}%`;
}

function fmtNum(val: number | null | undefined, digits = 2): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return val.toFixed(digits);
}

function fmtR(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}R`;
}

function regimeCellToneClass(status: string): string {
  const s = String(status || "").toUpperCase();
  if (s === "VALID") return "regime-strong";
  if (s === "THROTTLE") return "regime-weak";
  return "regime-neutral";
}

function shortRegimeLabel(cell: { key: string; label_zh: string }): string {
  const k = cell.key.toUpperCase();
  if (k.includes("UP_NORMAL") || k.includes("UP_LOW")) return "多稳";
  if (k.includes("UP_HIGH")) return "多波";
  if (k.includes("RANGE")) return "震荡";
  if (k.includes("DOWN")) return "下行";
  return cell.label_zh.slice(0, 2);
}

function shortPitGrade(grade: string): string {
  if (grade === "PIT_VERIFIED") return "PIT 已验证";
  if (grade === "PARTIAL_SURVIVORSHIP_WARN") return "部分幸存者提示";
  return "非 PIT 探索";
}

function shortRegimeZh(code: string | null | undefined): string {
  const map: Record<string, string> = {
    UP_LOW_VOL: "上行低波",
    UP_NORMAL: "上行常态",
    UP_HIGH_VOL: "上行高波",
    RANGE_LOW_VOL: "震荡低波",
    RANGE_HIGH_VOL: "震荡高波",
    DOWN_TREND: "下行趋势",
  };
  return (code && map[code]) || code || "—";
}

interface ValidationViewState {
  readonly ok: boolean;
  readonly snapshotHash?: string | null;
  readonly lifecycleStage?: string;
  readonly formalEligible?: boolean;
  readonly violations: V2SpecAuditIssue[];
  readonly warnings: V2SpecAuditIssue[];
  readonly message?: string;
}

function parseValidationError(err: unknown): ValidationViewState {
  if (err instanceof ApiV2Error && err.detail && typeof err.detail === "object") {
    const d = err.detail as Record<string, unknown>;
    const violations = Array.isArray(d.violations) ? (d.violations as V2SpecAuditIssue[]) : [];
    const warnings = Array.isArray(d.warnings) ? (d.warnings as V2SpecAuditIssue[]) : [];
    return {
      ok: false,
      lifecycleStage: typeof d.effective_lifecycle_stage === "string" ? d.effective_lifecycle_stage : undefined,
      formalEligible: false,
      violations:
        violations.length > 0
          ? violations
          : [
              {
                code: typeof d.code === "string" ? d.code : "SPEC_AUDIT_FAILED",
                severity: "ERROR",
                field: "spec",
                message: typeof d.message === "string" ? d.message : err.message,
              },
            ],
      warnings,
      message: typeof d.message === "string" ? d.message : err.message,
    };
  }
  const msg = err instanceof Error ? err.message : "规则校验失败";
  return {
    ok: false,
    violations: [{ code: "VALIDATION_ERROR", severity: "ERROR", field: "spec", message: msg }],
    warnings: [],
    message: msg,
  };
}

interface BacktestBundle {
  readonly primary: V2BacktestResponse;
  readonly secondary4h: V2BacktestResponse | null;
  readonly secondary4hNote: string | null;
  readonly ranAtUtc: string;
}

export const StrategyPage: React.FC = () => {
  const queryClient = useQueryClient();
  const { theme, marketColors, showToast } = useWorkbench();

  const [mode, setMode] = useState<StrategyStudioMode>("compare");
  const [selectedIds, setSelectedIds] = useState<string[]>([...DEFAULT_COMPARE_IDS]);
  const [includeEventFamily, setIncludeEventFamily] = useState(false);
  const [mortalityOpen, setMortalityOpen] = useState(false);

  // Workshop state
  const [editorMode, setEditorMode] = useState<EditorMode>("visual");
  const [draft, setDraft] = useState<WorkshopDraft>(DEFAULT_WORKSHOP);
  const [yamlText, setYamlText] = useState<string>(() => buildStrategySpecYaml(DEFAULT_WORKSHOP));
  const [yamlDirty, setYamlDirty] = useState<boolean>(false);
  const [validationState, setValidationState] = useState<ValidationViewState | null>(null);
  const [btBundle, setBtBundle] = useState<BacktestBundle | null>(null);

  // NL-to-L1-DSL Drafter & 2D Plateau Heatmap state
  const [nlPrompt, setNlPrompt] = useState<string>(NL_STRATEGY_PRESETS[0].prompt);
  const [nlDraftMeta, setNlDraftMeta] = useState<V2NlDraftResponse | null>(null);
  const [activeCompiledSpec, setActiveCompiledSpec] = useState<Record<string, unknown> | null>(null);
  const [plateauResult, setPlateauResult] = useState<V2PlateauResponse | null>(null);
  const [plateauError, setPlateauError] = useState<string | null>(null);

  // 12-Stage Scientific Verification state
  const [twelveStageMode, setTwelveStageMode] = useState<"universe" | "single_symbol">("universe");
  const [twelveStageRunResult, setTwelveStageRunResult] = useState<V2TwelveStageVerifyResponse | null>(null);
  const [twelveStageError, setTwelveStageError] = useState<string | null>(null);
  const [twelveStagePendingPersist, setTwelveStagePendingPersist] = useState<boolean | null>(null);

  // Factor Lab state
  const [selectedFactors, setSelectedFactors] = useState<string[]>(() =>
    CANONICAL_FACTOR_OPTIONS.map((f) => f.key),
  );
  const [costStressMode, setCostStressMode] = useState<FactorCostStressMode>("2x");
  const [factorLabResult, setFactorLabResult] = useState<V2FactorLabResponse | null>(null);
  const [factorLabError, setFactorLabError] = useState<string | null>(null);

  // Mortality cascade retirement state
  const [retireFormOpen, setRetireFormOpen] = useState(false);
  const [retireTargetId, setRetireTargetId] = useState<string>("A1_TSMOM_EMA_ADX");
  const [retireReasonCodes, setRetireReasonCodes] = useState<string[]>(["M2_CUSUM_DRIFT"]);
  const [retireSummary, setRetireSummary] = useState<string>(
    "前向模拟收益偏离样本外预期或成本压力未通过，按统计治理规范永久退役归档并保留全部累计试验记录。",
  );
  const [retireConfirmed, setRetireConfirmed] = useState(false);
  const [lastCascadeProof, setLastCascadeProof] = useState<V2MortalityCascadeResponse | null>(null);

  const registryQuery = useQuery({
    queryKey: ["v2-strategy-registry"],
    queryFn: ({ signal }) => fetchStrategyRegistry(signal),
    staleTime: 30_000,
    retry: false,
  });

  const mortalityQuery = useQuery({
    queryKey: ["v2-strategy-mortality"],
    queryFn: ({ signal }) => fetchStrategyMortality(signal),
    staleTime: 60_000,
    retry: false,
  });

  const registry = registryQuery.data?.data;
  const allStrategies = registry?.strategies ?? [];

  const tableStrategies = useMemo(() => {
    if (includeEventFamily) return allStrategies;
    const core = allStrategies.filter((s) => s.is_core_family);
    return core.length > 0 ? core : allStrategies;
  }, [allStrategies, includeEventFamily]);

  // Keep selectedIds synced with actual registry strategy IDs
  useEffect(() => {
    if (!allStrategies.length) return;
    const validSet = new Set(allStrategies.map((s) => s.strategy_id));
    const filtered = selectedIds.filter((id) => validSet.has(id));
    if (filtered.length < 2) {
      const defaults = allStrategies.slice(0, 3).map((s) => s.strategy_id);
      setSelectedIds(defaults);
    } else if (filtered.length !== selectedIds.length) {
      setSelectedIds(filtered);
    }
  }, [allStrategies]);

  const compareQuery = useQuery({
    queryKey: ["v2-strategy-compare", ...selectedIds],
    queryFn: () => compareStrategies(selectedIds),
    enabled: selectedIds.length >= 2 && selectedIds.length <= 3 && allStrategies.length > 0,
    staleTime: 30_000,
    retry: false,
  });

  // Sync YAML automatically from Visual Builder unless manually edited in YAML mode
  useEffect(() => {
    if (!yamlDirty) {
      setYamlText(buildStrategySpecYaml(draft));
    }
  }, [draft, yamlDirty]);

  const validateMutation = useMutation({
    mutationFn: (rawYaml: string) => validateStrategySpec(rawYaml),
    onSuccess: (res) => {
      const payload: V2ValidateSpecResponse = res.data;
      setValidationState({
        ok: payload.valid,
        snapshotHash: payload.snapshot_hash,
        lifecycleStage: payload.effective_lifecycle_stage,
        formalEligible: payload.formal_eligible,
        violations: payload.violations ?? [],
        warnings: payload.warnings ?? [],
      });
      showToast(
        payload.valid
          ? `规则校验通过 · 快照 #${(payload.snapshot_hash || "").slice(0, 10)}`
          : "规则校验未通过，请检查审计明细",
        payload.valid ? "positive" : "warn",
      );
    },
    onError: (err) => {
      setValidationState(parseValidationError(err));
      showToast("静态编译器拦截到规则错误", "warn");
    },
  });

  const backtestMutation = useMutation({
    mutationFn: async (params: { draft: WorkshopDraft; useCustomYaml: boolean; rawYaml: string }) => {
      const targetInterval = params.draft.tfMode === "4h" ? "4h" : "1d";
      const sym = params.draft.symbol.trim().toUpperCase() || "NVDA";

      // If editing custom YAML, validate first to surface compiler errors honestly
      if (params.useCustomYaml) {
        const valRes = await validateStrategySpec(params.rawYaml);
        setValidationState({
          ok: valRes.data.valid,
          snapshotHash: valRes.data.snapshot_hash,
          lifecycleStage: valRes.data.effective_lifecycle_stage,
          formalEligible: valRes.data.formal_eligible,
          violations: valRes.data.violations ?? [],
          warnings: valRes.data.warnings ?? [],
        });
      }

      const primaryRes = await runStrategyBacktest({
        symbol: sym,
        strategy_id: params.useCustomYaml && activeCompiledSpec ? undefined : params.draft.strategyId,
        spec: params.useCustomYaml && activeCompiledSpec ? activeCompiledSpec : undefined,
        interval: targetInterval,
        stop_loss_atr_mult: params.draft.stopLossAtrMult,
        take_profit_r_mult: params.draft.takeProfitRMult,
        max_holding_bars: params.draft.maxHoldingBars,
      });

      let secondary4h: V2BacktestResponse | null = null;
      let secondary4hNote: string | null = null;
      if (params.draft.tfMode === "1d+4h") {
        try {
          const res4h = await runStrategyBacktest({
            symbol: sym,
            strategy_id: params.draft.strategyId,
            interval: "4h",
            stop_loss_atr_mult: params.draft.stopLossAtrMult,
            take_profit_r_mult: params.draft.takeProfitRMult,
            max_holding_bars: params.draft.maxHoldingBars,
          });
          secondary4h = res4h.data;
        } catch {
          secondary4hNote = `本机暂未同步 ${sym} 4h 分区，当前展示 1d 因果资金曲线与基准对照`;
        }
      }

      return {
        primary: primaryRes.data,
        secondary4h,
        secondary4hNote,
        ranAtUtc: new Date().toISOString().slice(11, 19) + " UTC",
      };
    },
    onSuccess: (bundle) => {
      setBtBundle(bundle);
      showToast(
        `因果回测完成 · ${bundle.primary.symbol} (${bundle.primary.interval}) · 净收益 ${fmtSignedPct(bundle.primary.metrics.net_return_pct)}`,
        "positive",
      );
    },
    onError: (err, variables) => {
      if (err instanceof ApiV2Error && err.status === 422 && editorMode === "yaml") {
        setValidationState(parseValidationError(err));
      }
      const sym = variables?.draft?.symbol?.trim().toUpperCase() || draft.symbol || "NVDA";
      const iv = variables?.draft?.tfMode === "4h" ? "4h" : "1d";
      showToast(formatBacktestErrorZh(err, sym, iv), "warn");
    },
  });

  // Trigger an automatic initial backtest once the user enters Workshop Mode if none has run yet
  useEffect(() => {
    if (mode === "workshop" && !btBundle && !backtestMutation.isPending && !backtestMutation.isError) {
      backtestMutation.mutate({ draft, useCustomYaml: false, rawYaml: yamlText });
    }
  }, [mode]);

  const nlDraftMutation = useMutation({
    mutationFn: (promptText: string) =>
      draftStrategyFromNl({
        prompt: promptText.trim(),
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        timeframe: draft.tfMode === "4h" ? "4h" : "1d",
      }),
    onSuccess: (res) => {
      const d = res.data;
      setNlDraftMeta(d);
      setActiveCompiledSpec(d.spec_dict ?? null);
      setYamlDirty(true);
      setYamlText(d.spec_yaml);
      setEditorMode("yaml");
      setValidationState({
        ok: d.valid,
        snapshotHash: d.snapshot_hash,
        lifecycleStage: d.lifecycle_stage,
        formalEligible: d.formal_eligible,
        violations: d.violations ?? [],
        warnings: d.warnings ?? [],
      });
      const parsed = d.parsed_parameters ?? {};
      setDraft((prev) => ({
        ...prev,
        stopLossAtrMult:
          typeof parsed.stop_loss_atr_mult === "number" ? parsed.stop_loss_atr_mult : prev.stopLossAtrMult,
        takeProfitRMult:
          typeof parsed.take_profit_r_mult === "number" ? parsed.take_profit_r_mult : prev.takeProfitRMult,
        maxHoldingBars:
          typeof parsed.max_holding_bars === "number" ? parsed.max_holding_bars : prev.maxHoldingBars,
      }));
      showToast(
        `已编译 L1 dsl_ast 草稿 (${d.detected_template}) · 永久锁定 RESEARCH_DRAFT`,
        "positive",
      );
    },
    onError: (err) => {
      setNlDraftMeta(null);
      setActiveCompiledSpec(null);
      const parsed = parseValidationError(err);
      setValidationState(parsed);
      if (err instanceof ApiV2Error && err.detail && typeof err.detail === "object") {
        const d = err.detail as Record<string, unknown>;
        if (typeof d.spec_yaml === "string" && d.spec_yaml.trim()) {
          setYamlDirty(true);
          setYamlText(d.spec_yaml);
          setEditorMode("yaml");
        }
      }
      showToast("NL 草稿未通过静态量纲或零前视审计，请查看拦截明细", "warn");
    },
  });

  const plateauMutation = useMutation({
    mutationFn: () =>
      runStrategyPlateau({
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        strategy_id: draft.strategyId,
        interval: draft.tfMode === "4h" ? "4h" : "1d",
        in_sample_ratio: 0.7,
        cost_multiplier: 1.0,
      }),
    onSuccess: (res) => {
      setPlateauError(null);
      setPlateauResult(res.data);
      showToast(
        `2D 参数高原完成 · ${res.data.total_cells} 格 (N_trials +${res.data.n_trials_increment}) · OOS 通过率 ${res.data.plateau_pass_pct.toFixed(1)}%`,
        "positive",
      );
    },
    onError: (err) => {
      const sym = draft.symbol.trim().toUpperCase() || "NVDA";
      const iv = draft.tfMode === "4h" ? "4h" : "1d";
      const msg = formatBacktestErrorZh(err, sym, iv);
      setPlateauError(msg);
      showToast(`2D 参数高原计算失败：${msg}`, "warn");
    },
  });

  const latestTwelveStageQuery = useQuery({
    queryKey: ["v2-strategy-12stage-latest", draft.strategyId],
    queryFn: ({ signal }) => fetchLatestTwelveStageReport(draft.strategyId, signal),
    enabled: mode === "workshop" && Boolean(draft.strategyId),
    staleTime: 30_000,
    retry: false,
  });

  useEffect(() => {
    setTwelveStageError(null);
    setTwelveStageRunResult((prev) => (prev && prev.strategy_id === draft.strategyId ? prev : null));
  }, [draft.strategyId]);

  const twelveStageMutation = useMutation({
    mutationFn: (persist: boolean) => {
      setTwelveStagePendingPersist(persist);
      return runTwelveStageVerification({
        strategy_id: draft.strategyId,
        mode: twelveStageMode,
        symbol: draft.symbol.trim().toUpperCase() || "NVDA",
        interval: draft.tfMode === "4h" ? "4h" : "1d",
        persist,
      });
    },
    onSuccess: (res, persist) => {
      setTwelveStagePendingPersist(null);
      setTwelveStageError(null);
      setTwelveStageRunResult(res.data);
      if (persist || res.data.persisted) {
        queryClient.invalidateQueries({ queryKey: ["v2-strategy-registry"] });
        queryClient.invalidateQueries({ queryKey: ["v2", "strategy", "registry"] });
        queryClient.invalidateQueries({ queryKey: ["v2-strategy-compare"] });
        queryClient.invalidateQueries({
          queryKey: ["v2-strategy-12stage-latest", res.data.strategy_id],
        });
        queryClient.invalidateQueries({ queryKey: ["v2-today-brief"] });
      }
      const badge = summarizeTwelveStageBadge(res.data);
      showToast(
        `12 阶段验证完成 · ${badge.label} (${badge.sealTag})`,
        res.data.core_10_passed ? "positive" : "warn",
      );
    },
    onError: (err) => {
      setTwelveStagePendingPersist(null);
      const sym = draft.symbol.trim().toUpperCase() || "NVDA";
      const iv = draft.tfMode === "4h" ? "4h" : "1d";
      const msg = formatBacktestErrorZh(err, sym, iv);
      setTwelveStageError(msg);
      showToast(`12 阶段验证失败：${msg}`, "warn");
    },
  });

  const activeTwelveStageReport: V2TwelveStageVerifyResponse | null = useMemo(() => {
    if (twelveStageRunResult && twelveStageRunResult.strategy_id === draft.strategyId) {
      return twelveStageRunResult;
    }
    const latest = latestTwelveStageQuery.data?.data;
    if (latest?.found && latest.report && latest.strategy_id === draft.strategyId) {
      return latest.report;
    }
    return null;
  }, [twelveStageRunResult, latestTwelveStageQuery.data, draft.strategyId]);

  const activeTwelveStageBadge = useMemo(
    () => summarizeTwelveStageBadge(activeTwelveStageReport),
    [activeTwelveStageReport],
  );

  const factorLabMutation = useMutation({
    mutationFn: (factors: string[]) =>
      evaluateFactorLab({
        factors,
        timeframe: "1d",
        primary_horizon: 5,
        horizons: [1, 3, 5, 10],
        compile_top_draft: true,
      }),
    onSuccess: (res) => {
      setFactorLabError(null);
      setFactorLabResult(res.data);
      showToast(
        `Polars 因果因子评估完成 · ${res.data.factors.length} 项因子 · ${res.data.symbols_evaluated.length} 标的`,
        "positive",
      );
    },
    onError: (err) => {
      const msg = err instanceof Error ? err.message : "因子评估失败，请确认本机已缓存 Parquet 日线行情";
      setFactorLabError(msg);
      showToast(`因子实验室评估失败：${msg}`, "warn");
    },
  });

  // Trigger an initial Factor Lab evaluation upon first entering the Factor Lab view
  useEffect(() => {
    if (
      mode === "factor-lab" &&
      !factorLabResult &&
      !factorLabMutation.isPending &&
      !factorLabMutation.isError
    ) {
      factorLabMutation.mutate(selectedFactors);
    }
  }, [mode]);

  const retireTargetStrategy = useMemo(
    () => allStrategies.find((s) => s.strategy_id === retireTargetId) ?? allStrategies[0] ?? null,
    [allStrategies, retireTargetId],
  );

  useEffect(() => {
    if (allStrategies.length > 0 && !allStrategies.some((s) => s.strategy_id === retireTargetId)) {
      setRetireTargetId(allStrategies[0].strategy_id);
    }
  }, [allStrategies, retireTargetId]);

  const retireMutation = useMutation({
    mutationFn: () => {
      const sid = retireTargetStrategy?.strategy_id || retireTargetId || "A1_TSMOM_EMA_ADX";
      const snapId =
        retireTargetStrategy?.snapshot_hash
          ? `snap_${retireTargetStrategy.snapshot_hash.slice(0, 16)}`
          : `snap_${sid.toLowerCase()}_v2`;
      const nTrialsBefore = Math.max(1, retireTargetStrategy?.oos?.n_trials ?? 1);
      return retireStrategyMortality({
        strategy_id: sid,
        snapshot_id: snapId,
        reason_codes: retireReasonCodes.length > 0 ? retireReasonCodes : ["MANUAL_GOVERNANCE_RETIRE"],
        obituary_summary:
          retireSummary.trim() || "触发策略退役联锁，永久封存墓志铭并保留累计试验次数。",
        n_trials_before: nTrialsBefore,
      });
    },
    onSuccess: (res) => {
      setLastCascadeProof(res.data);
      setRetireFormOpen(false);
      setRetireConfirmed(false);
      queryClient.invalidateQueries({ queryKey: ["v2-strategy-mortality"] });
      queryClient.invalidateQueries({ queryKey: ["v2-strategy-registry"] });
      showToast(
        `退役联锁完成 · ${res.data.strategy_id} 已归档为 RETIRED_OBITUARY (N_trials=${res.data.n_trials_after} 已保留)`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`触发退役联锁失败：${err.message}`, "warn");
    },
  });

  const handleLoadFactorDraftToYaml = () => {
    const compiled = factorLabResult?.compiled_strategy_draft;
    if (!compiled?.spec_yaml) {
      showToast("当前评估结果暂无可编译的因子策略草稿，请先运行评估", "warn");
      return;
    }
    setYamlText(compiled.spec_yaml);
    setYamlDirty(true);
    setEditorMode("yaml");
    setValidationState({
      ok: Boolean(compiled.audit_ok),
      snapshotHash: compiled.snapshot_hash ?? null,
      lifecycleStage: compiled.lifecycle_stage || "RESEARCH_DRAFT",
      formalEligible: Boolean(compiled.formal_eligible),
      violations: [],
      warnings: [],
    });
    setMode("workshop");
    showToast(
      `已将因果因子 ${compiled.factor_name} 编译草稿 (RESEARCH_DRAFT) 载入 YAML 编辑器`,
      "positive",
    );
  };

  const counts = useMemo(() => {
    let watch = 0;
    let demote = 0;
    let retired = 0;
    for (const st of tableStrategies) {
      const v = String(st.forward_paper.retention_verdict || "").toUpperCase();
      if (v === "WATCH") watch += 1;
      else if (v === "DEMOTE") demote += 1;
      else if (v === "RETIRED") retired += 1;
    }
    return { watch, demote, retired };
  }, [tableStrategies]);

  const compareData: CompareStrategiesResponse | undefined = compareQuery.data?.data;
  const comparedStrategies: StrategyComparisonRecord[] = useMemo(() => {
    if (compareData?.strategies?.length) return compareData.strategies;
    return allStrategies.filter((s) => selectedIds.includes(s.strategy_id));
  }, [compareData, allStrategies, selectedIds]);

  const winnerByMetric = useMemo(() => {
    const map = new Map<string, string>();
    for (const row of compareData?.metric_comparisons ?? []) {
      if (row.winner_strategy_id) {
        map.set(row.metric, row.winner_strategy_id);
      }
    }
    return map;
  }, [compareData]);

  const isLeader = (metric: string, strategyId: string): boolean =>
    winnerByMetric.get(metric) === strategyId;

  const handleToggleCompare = (id: string) => {
    const res = toggleCompareSelection(selectedIds, id);
    if (res.notice) {
      showToast(res.notice, "neutral");
      return;
    }
    setSelectedIds(res.nextIds);
  };

  const handleLoadIntoWorkshop = (
    st: StrategyComparisonRecord,
    options?: { focusTwelveStage?: boolean },
  ) => {
    const nextDraft: WorkshopDraft = {
      ...draft,
      strategyId: st.strategy_id,
      tfMode: st.sample.timeframe === "4h" ? "4h" : "1d+4h",
    };
    setDraft(nextDraft);
    setYamlDirty(false);
    setYamlText(buildStrategySpecYaml(nextDraft));
    setValidationState(null);
    setTwelveStageError(null);
    setTwelveStageRunResult(null);
    setMode("workshop");
    backtestMutation.mutate({
      draft: nextDraft,
      useCustomYaml: false,
      rawYaml: buildStrategySpecYaml(nextDraft),
    });
    if (options?.focusTwelveStage && typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        const panel = document.getElementById("twelve-stage-panel");
        if (panel) {
          const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
          panel.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
        }
      });
    }
  };

  const chartSeries = useMemo(() => {
    const primary: EquitySeriesPoint[] = [];
    const benchmark1d: EquitySeriesPoint[] = [];
    const series4h: EquitySeriesPoint[] = [];

    for (const pt of btBundle?.primary.equity_curve ?? []) {
      primary.push({ date: pt.date, value: pt.equity });
      benchmark1d.push({ date: pt.date, value: pt.benchmark });
    }
    for (const pt of btBundle?.secondary4h?.equity_curve ?? []) {
      series4h.push({ date: pt.date, value: pt.equity });
    }
    return { primary, benchmark1d, series4h };
  }, [btBundle]);

  const cagrPct = useMemo(() => {
    if (!btBundle) return null;
    return computeAnnualizedCagrPct(btBundle.primary.metrics.net_return_pct, btBundle.primary.date_range);
  }, [btBundle]);

  const obituaries = mortalityQuery.data?.data?.obituaries ?? [];
  const totalObituaries = mortalityQuery.data?.data?.total_obituaries ?? obituaries.length;

  return (
    <section className="ws-view-active" aria-label="策略库">
      <div className="editorial-wrap-wide">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">策略库</h1>
            <p className="masthead-sub">
              <span>
                {registry?.core_family_count ?? 6} 大策略家族 · 当前{" "}
                <strong>{registry?.validated_label || "0/6 通过样本外门禁"}</strong>
                {tableStrategies.length > 0
                  ? ` · ${counts.watch} 观察 · ${counts.demote} 降权 · ${counts.retired} 淘汰`
                  : ""}
              </span>
              {registryQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>
          <SegmentedControl<StrategyStudioMode>
            ariaLabel="策略库模式切换"
            value={mode}
            onChange={setMode}
            options={[
              { value: "compare", label: "策略对比库" },
              { value: "workshop", label: "策略工坊与回测" },
              { value: "factor-lab", label: "因子实验室" },
            ]}
          />
        </div>

        {mode === "compare" ? (
          <>
            <div className="hero2-toolbar" style={{ marginBottom: 10 }}>
              <span className="section-meta">
                统一真实成本撮合口径 · Wilder 单一指标真源 · 勾选 2–3 个策略并排对照
              </span>
              <div className="hero2-toolbar-group">
                {allStrategies.some((s) => !s.is_core_family) ? (
                  <button
                    type="button"
                    className={`chip ${includeEventFamily ? "active" : ""}`}
                    onClick={() => setIncludeEventFamily((v) => !v)}
                  >
                    {includeEventFamily ? "隐藏事件驱动 H1" : "+ 含事件驱动 H1-Free"}
                  </button>
                ) : null}
              </div>
            </div>

            <div className="strat-table-wrap">
              <div className="strat-row strat-row-head">
                <div>对比</div>
                <div>策略家族与周期</div>
                <div>门禁状态</div>
                <div className="strat-col-hide-sm">OOS 夏普 / 成本</div>
                <div className="strat-col-hide-sm">4 体制适应性</div>
                <div className="strat-col-hide-sm">前向模拟</div>
                <div style={{ textAlign: "right" }}>操作</div>
              </div>

              {registryQuery.isLoading ? (
                <div className="txt-muted" style={{ padding: "22px 8px", fontSize: 12.5 }}>
                  正在加载 6 大策略家族五维对比台账…
                </div>
              ) : tableStrategies.length === 0 ? (
                <div className="txt-muted" style={{ padding: "22px 8px", fontSize: 12.5 }}>
                  暂未读取到策略对比台账，请确认本地后端服务正在运行。
                </div>
              ) : (
                tableStrategies.map((st) => {
                  const checked = selectedIds.includes(st.strategy_id);
                  const verdictMeta = formatVerdictMeta(st.forward_paper.retention_verdict);
                  const compactCells = st.regime_adaptability.compact_cells.slice(0, 4);
                  const fwdR = st.forward_paper.forward_net_expectancy_r;
                  return (
                    <div key={st.strategy_id} className="strat-row">
                      <div>
                        <input
                          type="checkbox"
                          className="strat-check"
                          checked={checked}
                          onChange={() => handleToggleCompare(st.strategy_id)}
                          aria-label={`勾选对比 ${st.title}`}
                        />
                      </div>

                      <div style={{ minWidth: 0 }}>
                        <div className="strat-title" title={st.title}>
                          {st.title}
                        </div>
                        <div className="strat-sub strat-sub-meta" title={st.data_honesty_disclosure}>
                          <span>
                            {st.sample.timeframe} · {st.sample.universe} · {st.sample.symbol_count} 标的
                          </span>
                          {st.evidence_source === "LIVE_12STAGE_DB" ? (
                            <span
                              className={`strat-evidence-badge tabular ${
                                st.latest_core_10_passed ? "is-core-pass" : "is-live"
                              }`}
                              title={`实测 12 阶段验证入库 · 通过 ${st.latest_12stage_passed_count ?? 0}/12${
                                typeof st.latest_dsr_pct === "number"
                                  ? ` · DSR ${st.latest_dsr_pct.toFixed(1)}%`
                                  : ""
                              }${
                                typeof st.latest_pbo === "number"
                                  ? ` · PBO ${(st.latest_pbo * 100).toFixed(1)}%`
                                  : ""
                              }`}
                            >
                              实测 {st.latest_12stage_passed_count ?? 0}/12
                            </span>
                          ) : (
                            <span className="strat-evidence-badge is-baseline">基线估算</span>
                          )}
                        </div>
                      </div>

                      <div>
                        <span className="status-inline" title={st.forward_paper.verdict_reason}>
                          <span className={`status-dot ${verdictMeta.dotClass}`} aria-hidden="true" />
                          {verdictMeta.shortLabel}
                        </span>
                      </div>

                      <div className="strat-col-hide-sm tabular" style={{ fontSize: 12 }}>
                        <div>
                          {fmtNum(st.oos.is_sharpe)} → <strong>{fmtNum(st.oos.oos_sharpe)}</strong>
                        </div>
                        <div className="txt-muted" style={{ fontSize: 11 }}>
                          {typeof st.cost.breakeven_cost_mult === "number"
                            ? `${st.cost.breakeven_cost_mult.toFixed(2)}× 盈亏平衡`
                            : "成本抗压待测"}
                        </div>
                      </div>

                      <div className="strat-col-hide-sm">
                        <div className="regime-strip">
                          {compactCells.map((cell) => (
                            <span
                              key={cell.key}
                              className={`regime-cell ${regimeCellToneClass(cell.status)}`}
                              title={`${cell.label_zh} · 夏普 ${fmtNum(cell.oos_sharpe)} · 期望 ${fmtR(cell.expectancy_r)}`}
                            >
                              {shortRegimeLabel(cell)}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="strat-col-hide-sm tabular" style={{ fontSize: 12 }}>
                        <div>
                          {st.forward_paper.forward_days}天 · {st.forward_paper.forward_trades_n}笔
                        </div>
                        <div
                          className={
                            typeof fwdR === "number"
                              ? fwdR >= 0
                                ? "txt-up"
                                : "txt-down"
                              : "txt-muted"
                          }
                          style={{ fontSize: 11 }}
                        >
                          {typeof fwdR === "number" ? fmtR(fwdR) : "前向积累中"}
                        </div>
                      </div>

                      <div style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="ghost-btn strat-action-btn"
                          aria-label={`12阶 → ${st.title} 科学验证`}
                          title="进入策略工坊并运行或查看 12 阶段科学验证"
                          onClick={() => handleLoadIntoWorkshop(st, { focusTwelveStage: true })}
                        >
                          12阶 →
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <section className="diff-card" aria-label="五维策略并排对比矩阵">
              <div className="diff-card-head">
                <div>
                  <h2 className="section-title">
                    五维并排对比矩阵
                    <span className="section-meta tabular">
                      · 已选 {comparedStrategies.length} / 3 个策略
                    </span>
                  </h2>
                </div>
                <button
                  type="button"
                  className="text-link"
                  onClick={() => setMortalityOpen(true)}
                >
                  查看淘汰墓志铭 ({totalObituaries} 条记录) →
                </button>
              </div>

              <div className="diff-scroll">
                {comparedStrategies.length >= 2 ? (
                  <table className="diff-table diff-matrix-table">
                    <thead>
                      <tr>
                        <th className="diff-pillar-col">评估维度</th>
                        {comparedStrategies.map((st) => (
                          <th key={st.strategy_id} className="diff-col-head">
                            <div className="diff-col-title" title={st.title}>
                              {st.title}
                            </div>
                            <div className="diff-col-tags">
                              <span className="diff-tag">{formatStrategyFamilyZh(st.family)}</span>
                              <span className="diff-tag diff-tag-muted">
                                {formatValidationBadgeZh(st.validation_badge)}
                              </span>
                              {st.evidence_source === "LIVE_12STAGE_DB" ? (
                                <span
                                  className={`strat-evidence-badge tabular ${
                                    st.latest_core_10_passed ? "is-core-pass" : "is-live"
                                  }`}
                                >
                                  实测 {st.latest_12stage_passed_count ?? 0}/12
                                </span>
                              ) : null}
                              <button
                                type="button"
                                className="diff-verify-link"
                                aria-label={`12 阶验证 → ${st.title}`}
                                onClick={() => handleLoadIntoWorkshop(st, { focusTwelveStage: true })}
                              >
                                12 阶验证 →
                              </button>
                            </div>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {/* ① 样本与宇宙 */}
                      <tr className="diff-group-row">
                        <td colSpan={comparedStrategies.length + 1}>① 样本与宇宙</td>
                      </tr>
                      <tr>
                        <td className="diff-metric-label">股票池</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val" title={st.sample.universe}>
                            {st.sample.universe}
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">样本区间</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular" title={st.sample.date_range}>
                            {st.sample.date_range}
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">总交易 / OOS</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            <span className={isLeader("oos_trades_n", st.strategy_id) ? "diff-leader" : ""}>
                              {st.sample.total_trades_n} / {st.sample.oos_trades_n}
                              {isLeader("oos_trades_n", st.strategy_id) ? (
                                <span className="diff-leader-badge">领先</span>
                              ) : null}
                            </span>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">PIT 口径</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val" title={st.sample.pit_grade}>
                            {shortPitGrade(st.sample.pit_grade)}
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">数据指纹</td>
                        {comparedStrategies.map((st) => (
                          <td
                            key={st.strategy_id}
                            className="diff-metric-val mono txt-secondary"
                            style={{ fontSize: 11.5 }}
                            title={st.sample.parquet_snapshot_sha256}
                          >
                            #{st.sample.parquet_snapshot_sha256.slice(0, 12)}
                          </td>
                        ))}
                      </tr>

                      {/* ② 成本与摩擦 */}
                      <tr className="diff-group-row">
                        <td colSpan={comparedStrategies.length + 1}>② 成本与摩擦</td>
                      </tr>
                      <tr>
                        <td className="diff-metric-label">毛收益 → 净收益</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            <span className={isLeader("net_return_pct", st.strategy_id) ? "diff-leader" : ""}>
                              {fmtSignedPct(st.cost.gross_return_pct)} →{" "}
                              <strong>{fmtSignedPct(st.cost.net_return_pct)}</strong>
                            </span>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">1× / 2× / 3× 期望</td>
                        {comparedStrategies.map((st) => (
                          <td
                            key={st.strategy_id}
                            className="diff-metric-val tabular"
                            title={`1x=${fmtR(st.cost.stress_1x_r)}, 2x=${fmtR(st.cost.stress_2x_r)}, 3x=${fmtR(st.cost.stress_3x_r)}`}
                          >
                            <span className={isLeader("stress_2x_r", st.strategy_id) ? "diff-leader" : ""}>
                              {fmtR(st.cost.stress_1x_r)} / {fmtR(st.cost.stress_2x_r)} /{" "}
                              {fmtR(st.cost.stress_3x_r)}
                            </span>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">单笔往返成本 (1×)</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            {st.cost.round_trip_cost_1x_pct.toFixed(3)}%
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">盈亏平衡倍数</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            <strong
                              className={isLeader("breakeven_cost_mult", st.strategy_id) ? "diff-leader" : ""}
                            >
                              {typeof st.cost.breakeven_cost_mult === "number"
                                ? `${st.cost.breakeven_cost_mult.toFixed(2)}×`
                                : "—"}
                              {isLeader("breakeven_cost_mult", st.strategy_id) ? (
                                <span className="diff-leader-badge">最优</span>
                              ) : null}
                            </strong>
                          </td>
                        ))}
                      </tr>

                      {/* ③ 样本外与稳健性 */}
                      <tr className="diff-group-row">
                        <td colSpan={comparedStrategies.length + 1}>③ 样本外与稳健性</td>
                      </tr>
                      <tr>
                        <td className="diff-metric-label">IS → OOS 夏普</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            <span className={isLeader("oos_sharpe", st.strategy_id) ? "diff-leader" : ""}>
                              {fmtNum(st.oos.is_sharpe)} → <strong>{fmtNum(st.oos.oos_sharpe)}</strong>
                              {isLeader("oos_sharpe", st.strategy_id) ? (
                                <span className="diff-leader-badge">领先</span>
                              ) : null}
                            </span>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">衰减 / P95 回撤</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular txt-down">
                            {typeof st.oos.oos_decay_pct === "number"
                              ? `-${Math.abs(st.oos.oos_decay_pct).toFixed(1)}%`
                              : "—"}{" "}
                            · {fmtSignedPct(st.oos.mc_p95_max_dd_pct)}
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">WFO 折通过</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            {st.oos.wf_folds_passed} / {st.oos.wf_folds_total} 折
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">累计试验次数</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            <span className={isLeader("n_trials", st.strategy_id) ? "diff-leader" : ""}>
                              {st.oos.n_trials}
                            </span>
                          </td>
                        ))}
                      </tr>

                      {/* ④ 市场体制适应性 */}
                      <tr className="diff-group-row">
                        <td colSpan={comparedStrategies.length + 1}>④ 市场体制适应性</td>
                      </tr>
                      <tr>
                        <td className="diff-metric-label">最佳 / 失效体制</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val">
                            <span className="txt-up" title={st.regime_adaptability.best_regime || ""}>
                              {shortRegimeZh(st.regime_adaptability.best_regime)}
                            </span>
                            <span className="txt-muted"> / </span>
                            <span className="txt-down" title={st.regime_adaptability.failure_regime || ""}>
                              {shortRegimeZh(st.regime_adaptability.failure_regime)}
                            </span>
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">4 体制期望分布</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val">
                            <div className="regime-strip">
                              {st.regime_adaptability.compact_cells.slice(0, 4).map((cell) => (
                                <span
                                  key={cell.key}
                                  className={`regime-cell ${regimeCellToneClass(cell.status)}`}
                                  title={`${cell.label_zh} · OOS 夏普 ${fmtNum(cell.oos_sharpe)}`}
                                >
                                  {typeof cell.expectancy_r === "number"
                                    ? fmtR(cell.expectancy_r)
                                    : "样本不足"}
                                </span>
                              ))}
                            </div>
                          </td>
                        ))}
                      </tr>

                      {/* ⑤ 前向模拟与裁决 */}
                      <tr className="diff-group-row">
                        <td colSpan={comparedStrategies.length + 1}>⑤ 前向模拟与裁决</td>
                      </tr>
                      <tr>
                        <td className="diff-metric-label">前向模拟</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            {st.forward_paper.forward_days}天 · {st.forward_paper.forward_trades_n}笔 (
                            {fmtR(st.forward_paper.forward_net_expectancy_r)})
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">滑点漂移</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val tabular">
                            {typeof st.forward_paper.live_vs_bt_slippage_drift_bps === "number"
                              ? `${st.forward_paper.live_vs_bt_slippage_drift_bps.toFixed(1)} bps`
                              : "待实测"}
                          </td>
                        ))}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">保留裁决</td>
                        {comparedStrategies.map((st) => {
                          const vm = formatVerdictMeta(st.forward_paper.retention_verdict);
                          return (
                            <td key={st.strategy_id} className="diff-metric-val">
                              <span className="status-inline">
                                <span className={`status-dot ${vm.dotClass}`} aria-hidden="true" />
                                <strong>{vm.fullLabel}</strong>
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                      <tr>
                        <td className="diff-metric-label">裁决依据</td>
                        {comparedStrategies.map((st) => (
                          <td key={st.strategy_id} className="diff-metric-val">
                            <p className="insp-note" style={{ fontSize: 11.5, margin: 0 }}>
                              {st.forward_paper.verdict_reason}
                            </p>
                          </td>
                        ))}
                      </tr>
                    </tbody>
                  </table>
                ) : (
                  <div style={{ padding: 28, textAlign: "center" }} className="txt-muted">
                    请在上方勾选 2–3 个策略进行五维并排对照。
                  </div>
                )}
              </div>

              {compareData?.trade_off_notes?.length ? (
                <div className="diff-tradeoffs">
                  <div className="insp-kicker" style={{ marginBottom: 2 }}>
                    对比权衡与诚实门禁说明
                  </div>
                  {compareData.trade_off_notes.map((note, idx) => (
                    <div key={idx} className="diff-tradeoff-item">
                      • {note}
                    </div>
                  ))}
                </div>
              ) : null}
            </section>
          </>
        ) : mode === "factor-lab" ? (
          /* Mode C: Polars 因果因子实验室 (Integrated cleanly without a 3rd tab bar) */
          <section className="surface-card" aria-label="Polars 因果因子实验室">
            <div className="section-head" style={{ marginBottom: 14 }}>
              <div>
                <h2 className="section-title">
                  <FlaskConical size={15} strokeWidth={1.8} />
                  Polars 向量化因果因子实验室
                </h2>
                <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                  仅使用本机缓存 Parquet 已收盘数据 · 次日开盘 (NEXT_OPEN) 前向收益 · 行业/规模中性化严限样本内 (IS) 拟合
                </p>
              </div>
              <div className="hero2-toolbar-group">
                <button
                  type="button"
                  className="btn btn-subtle"
                  disabled={!factorLabResult?.compiled_strategy_draft?.spec_yaml}
                  onClick={handleLoadFactorDraftToYaml}
                >
                  <FileCode2 size={14} strokeWidth={1.8} />
                  编译为策略草稿 (RESEARCH_DRAFT)
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={factorLabMutation.isPending}
                  onClick={() => factorLabMutation.mutate(selectedFactors)}
                >
                  <Play size={13} strokeWidth={1.9} />
                  {factorLabMutation.isPending ? "Polars 计算中…" : "运行因子评估"}
                </button>
              </div>
            </div>

            {/* Factor Selection & 1x / 2x Cost Stress Strip */}
            <div className="factor-controls-row">
              <div className="factor-chip-group" role="group" aria-label="选择因果因子">
                {CANONICAL_FACTOR_OPTIONS.map((opt) => {
                  const active = selectedFactors.includes(opt.key);
                  return (
                    <button
                      key={opt.key}
                      type="button"
                      className={`chip ${active ? "active" : ""}`}
                      aria-pressed={active}
                      onClick={() =>
                        setSelectedFactors((prev) => toggleFactorSelection(prev, opt.key))
                      }
                    >
                      {opt.labelZh}
                    </button>
                  );
                })}
              </div>

              <div className="factor-stress-group" role="group" aria-label="交易成本压力倍数">
                <span className="txt-muted" style={{ fontSize: 11.5 }}>
                  成本压力：
                </span>
                <button
                  type="button"
                  className={`chip ${costStressMode === "1x" ? "active" : ""}`}
                  aria-pressed={costStressMode === "1x"}
                  onClick={() => setCostStressMode("1x")}
                >
                  1× 基准成本
                </button>
                <button
                  type="button"
                  className={`chip ${costStressMode === "2x" ? "active" : ""}`}
                  aria-pressed={costStressMode === "2x"}
                  onClick={() => setCostStressMode("2x")}
                >
                  2× 压力成本
                </button>
              </div>
            </div>

            {/* Honest EXPLORATORY_SURVIVORSHIP_BIASED Gate Notice */}
            {factorLabResult && isSurvivorshipBiased(factorLabResult) ? (
              <div className="audit-banner audit-banner-warn" role="status" style={{ marginBottom: 16 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                  <AlertTriangle size={14} strokeWidth={1.8} />
                  <span className="mono">EXPLORATORY_SURVIVORSHIP_BIASED</span>
                  <span className="tabular">
                    · PIT 退市覆盖率 {(factorLabResult.survivorship_coverage_ratio * 100).toFixed(1)}% (&lt; 95%)
                  </span>
                </div>
                <div style={{ marginTop: 4 }}>
                  当前本机 Parquet 股票池退市覆盖率未达 95% 无偏门槛，本轮截面 Rank IC、分位收益与 Long-Only 净值仅作探索性研究参考，严禁冒充无幸存者偏差的样本外结论。
                </div>
              </div>
            ) : null}

            {factorLabError ? (
              <div className="audit-banner audit-banner-err" role="alert" style={{ marginBottom: 16 }}>
                <strong>因子评估未完成：</strong>
                {factorLabError}
              </div>
            ) : null}

            {/* Summary Metrics Strip */}
            <div className="kpi-strip-4" style={{ marginBottom: 16, paddingBottom: 14 }}>
              <div>
                <div className="hero-kpi-lbl">本机评估面板</div>
                <div className="hero-kpi-val tabular" style={{ fontSize: 19 }}>
                  {factorLabResult ? `${factorLabResult.symbols_evaluated.length} 标的` : "—"}
                </div>
                <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                  {factorLabResult
                    ? `${factorLabResult.panel_rows.toLocaleString("en-US")} 行 · ${factorLabResult.date_range || "—"}`
                    : "Polars 向量化引擎"}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">前视翻转检查</div>
                <div
                  className={`hero-kpi-val tabular ${
                    factorLabResult && factorLabResult.lookahead_flips === 0 ? "txt-up" : ""
                  }`}
                  style={{ fontSize: 19 }}
                >
                  {factorLabResult ? `${factorLabResult.lookahead_flips} 次` : "—"}
                </div>
                <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                  {factorLabResult
                    ? `${factorLabResult.execution_timing} · MAD ${factorLabResult.mad_sigma.toFixed(0)}σ`
                    : "严格因果截断"}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">VIF &gt; 5.0 共线性拦截</div>
                <div
                  className={`hero-kpi-val tabular ${
                    (factorLabResult?.collinearity_blocked_factors.length ?? 0) > 0
                      ? "txt-down"
                      : "txt-up"
                  }`}
                  style={{ fontSize: 19 }}
                >
                  {factorLabResult ? `${factorLabResult.collinearity_blocked_factors.length} 项` : "—"}
                </div>
                <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                  IS 中性化占比{" "}
                  {factorLabResult ? `${Math.round(factorLabResult.in_sample_ratio * 100)}%` : "70%"}
                </div>
              </div>
              <div>
                <div className="hero-kpi-lbl">候选编译草稿</div>
                <div className="hero-kpi-val mono" style={{ fontSize: 15, marginTop: 6 }}>
                  {factorLabResult?.compiled_strategy_draft?.factor_name || "待评估"}
                </div>
                <div className="txt-muted" style={{ fontSize: 11 }}>
                  {factorLabResult?.compiled_strategy_draft
                    ? `${factorLabResult.compiled_strategy_draft.lifecycle_stage} · #${(
                        factorLabResult.compiled_strategy_draft.snapshot_hash || ""
                      ).slice(0, 10)}`
                    : "仅产出 RESEARCH_DRAFT"}
                </div>
              </div>
            </div>

            {/* Clean Apple-Style Factor Metrics Table */}
            <div className="clean-table-wrap">
              <table className="clean-table factor-lab-table">
                <thead>
                  <tr>
                    <th>因果因子</th>
                    <th className="num">Rank IC</th>
                    <th className="num">ICIR</th>
                    <th className="num">HAC t-stat</th>
                    <th className="num">1d / 3d / 5d / 10d 衰减</th>
                    <th className="num">Q1→Q5 单调性</th>
                    <th className="num">VIF 门禁</th>
                    <th className="num">BH FDR q</th>
                    <th className="num">
                      Long-Only 1× / 2× 净收益 ({costStressMode.toUpperCase()} 高亮)
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {factorLabMutation.isPending ? (
                    <tr>
                      <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                        正在使用 Polars 引擎对本机缓存 Parquet 分区执行 MAD 5σ 去极值、IS 中性化与 1×/2× 撮合成本核算…
                      </td>
                    </tr>
                  ) : !factorLabResult || factorLabResult.factors.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                        选择因果因子后点击「运行因子评估」，即刻核算截面 Rank IC、HAC t-stat、衰减曲线与 Long-Only 成本压力净值。
                      </td>
                    </tr>
                  ) : (
                    factorLabResult.factors.map((item) => {
                      const vifBlocked = isVifCollinearityBlocked(item);
                      const decaySummary = formatFactorDecaySummary(item.decay_curve);
                      const net1x = item.long_only_net_curve.net_1x_return_pct;
                      const net2x = item.long_only_net_curve.net_2x_return_pct;
                      const activeDrag =
                        costStressMode === "2x"
                          ? item.long_only_net_curve.cost_drag_2x_pct
                          : item.long_only_net_curve.cost_drag_1x_pct;
                      const quantileTooltip = item.quantiles
                        .map((q) => `${q.quantile}: ${fmtSignedPct(q.mean_forward_return_pct, 2)}`)
                        .join(" · ");
                      return (
                        <tr key={item.factor_name}>
                          <td>
                            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                              <span style={{ fontWeight: 580 }}>
                                {FACTOR_LABEL_ZH[item.factor_name] || item.factor_name}
                              </span>
                              {item.uses_quant_core_indicators ? (
                                <span className="diff-tag diff-tag-muted">quant_core</span>
                              ) : null}
                            </div>
                            <div
                              className="txt-muted mono"
                              style={{ fontSize: 11 }}
                              title={item.description}
                            >
                              {item.factor_name}
                            </div>
                          </td>
                          <td
                            className={`num tabular ${
                              typeof item.rank_ic === "number"
                                ? item.rank_ic >= 0
                                  ? "txt-up"
                                  : "txt-down"
                                : "txt-muted"
                            }`}
                            style={{ fontWeight: 600 }}
                          >
                            {fmtSignedDec(item.rank_ic, 4)}
                          </td>
                          <td className="num tabular">{fmtSignedDec(item.icir, 2)}</td>
                          <td className="num tabular">{fmtSignedDec(item.hac_tstat, 2)}</td>
                          <td
                            className="num tabular txt-secondary"
                            style={{ fontSize: 11.5, whiteSpace: "nowrap" }}
                            title={item.decay_curve
                              .map(
                                (pt) =>
                                  `${pt.horizon}d: IC=${fmtSignedDec(pt.rank_ic, 4)}, ICIR=${fmtSignedDec(pt.icir, 2)} (n=${pt.n_dates})`,
                              )
                              .join("\n")}
                          >
                            {decaySummary}
                          </td>
                          <td
                            className={`num tabular ${
                              typeof item.quantile_monotonicity === "number"
                                ? item.quantile_monotonicity >= 0.5
                                  ? "txt-up"
                                  : item.quantile_monotonicity <= -0.5
                                    ? "txt-down"
                                    : ""
                                : "txt-muted"
                            }`}
                            title={quantileTooltip || undefined}
                          >
                            {fmtSignedDec(item.quantile_monotonicity, 2)}
                          </td>
                          <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                            {vifBlocked ? (
                              <span className="status-pill-nowrap status-pill-err">
                                VIF {typeof item.vif === "number" ? item.vif.toFixed(2) : ">5.0"} · 拦截
                              </span>
                            ) : (
                              <span>{typeof item.vif === "number" ? item.vif.toFixed(2) : "—"}</span>
                            )}
                          </td>
                          <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                            <span>
                              {typeof item.fdr_q_value === "number"
                                ? item.fdr_q_value.toFixed(4)
                                : "—"}
                            </span>
                            {item.fdr_significant ? (
                              <span className="diff-leader-badge">FDR 显著</span>
                            ) : null}
                          </td>
                          <td className="num tabular" style={{ whiteSpace: "nowrap" }}>
                            <div>
                              <span
                                className={
                                  costStressMode === "1x"
                                    ? typeof net1x === "number" && net1x >= 0
                                      ? "txt-up"
                                      : "txt-down"
                                    : "txt-muted"
                                }
                                style={{ fontWeight: costStressMode === "1x" ? 640 : 450 }}
                              >
                                1× {fmtSignedPct(net1x, 2)}
                              </span>
                              <span className="txt-muted"> / </span>
                              <span
                                className={
                                  costStressMode === "2x"
                                    ? typeof net2x === "number" && net2x >= 0
                                      ? "txt-up"
                                      : "txt-down"
                                    : "txt-muted"
                                }
                                style={{ fontWeight: costStressMode === "2x" ? 640 : 450 }}
                              >
                                2× {fmtSignedPct(net2x, 2)}
                              </span>
                            </div>
                            <div className="txt-muted tabular" style={{ fontSize: 10.5 }}>
                              {typeof activeDrag === "number"
                                ? `${costStressMode} 拖累 -${Math.abs(activeDrag).toFixed(2)}%`
                                : "统一撮合成本"}
                              {" · "}
                              {item.long_only_net_curve.passes_2x_cost_gate
                                ? "过 2× 门禁"
                                : "未过 2× 门禁"}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {factorLabResult?.compiled_strategy_draft ? (
              <div className="factor-draft-footer">
                <div>
                  <div style={{ fontSize: 12.5, fontWeight: 580 }}>
                    最优候选因果草稿：
                    <span className="mono">{factorLabResult.compiled_strategy_draft.factor_name}</span>{" "}
                    <span className="delta-pill delta-neutral">
                      {factorLabResult.compiled_strategy_draft.lifecycle_stage}
                    </span>
                  </div>
                  <div className="txt-muted tabular" style={{ fontSize: 11.5, marginTop: 2 }}>
                    强制锁定为研究草稿（formal_eligible = false）· 仅使用真实撮合模型{" "}
                    <span className="mono">{factorLabResult.execution_model_version}</span>
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleLoadFactorDraftToYaml}
                >
                  <FileCode2 size={14} strokeWidth={1.8} />
                  编译为策略草稿 (RESEARCH_DRAFT)
                </button>
              </div>
            ) : null}
          </section>
        ) : (
          /* Mode B: 策略工坊与回测 */
          <div className="workshop-grid">
            <div className="surface-card">
              <div className="section-head">
                <h2 className="section-title">规则编排与静态审计</h2>
                <SegmentedControl<EditorMode>
                  ariaLabel="策略编辑模式"
                  value={editorMode}
                  onChange={setEditorMode}
                  options={[
                    { value: "visual", label: "可视化" },
                    { value: "yaml", label: "YAML" },
                  ]}
                />
              </div>

              {/* NL -> L1 dsl_ast Strategy Drafter (permanently locked to RESEARCH_DRAFT) */}
              <div className="nl-drafter-block" aria-label="自然语言策略草稿生成器">
                <div className="nl-drafter-head">
                  <span className="nl-drafter-title">
                    <Sparkles size={13} strokeWidth={1.8} aria-hidden="true" />
                    NL → L1 <span className="mono">dsl_ast</span> 草稿生成器
                  </span>
                  <span className="diff-tag diff-tag-muted">锁定 RESEARCH_DRAFT</span>
                </div>
                <div className="nl-drafter-row">
                  <input
                    id="nl-draft-input"
                    type="text"
                    className="nl-drafter-input"
                    aria-label="自然语言策略描述"
                    placeholder="例：美股 4h 趋势突破：收盘站上 EMA20、ADX>20、放量1.5倍，2倍ATR止损，3R止盈"
                    value={nlPrompt}
                    onChange={(e) => setNlPrompt(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && nlPrompt.trim().length >= 2 && !nlDraftMutation.isPending) {
                        e.preventDefault();
                        nlDraftMutation.mutate(nlPrompt);
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="btn btn-subtle nl-drafter-submit"
                    disabled={nlDraftMutation.isPending || nlPrompt.trim().length < 2}
                    onClick={() => nlDraftMutation.mutate(nlPrompt)}
                  >
                    {nlDraftMutation.isPending ? "编译中…" : "生成草稿 (RESEARCH_DRAFT)"}
                  </button>
                </div>
                <div className="nl-preset-chips" role="group" aria-label="快捷中文策略示例">
                  {NL_STRATEGY_PRESETS.map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      className={`chip ${nlPrompt === preset.prompt ? "active" : ""}`}
                      onClick={() => {
                        setNlPrompt(preset.prompt);
                        nlDraftMutation.mutate(preset.prompt);
                      }}
                    >
                      {preset.label}
                    </button>
                  ))}
                  {nlDraftMeta ? (
                    <span className="txt-muted mono" style={{ fontSize: 10.5, marginLeft: "auto" }}>
                      {nlDraftMeta.detected_template} · formal=false
                    </span>
                  ) : null}
                </div>
              </div>

              {editorMode === "visual" ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  <div className="field">
                    <label htmlFor="ws-strategy">策略模板</label>
                    <select
                      id="ws-strategy"
                      value={draft.strategyId}
                      onChange={(e) => {
                        setYamlDirty(false);
                        setDraft((prev) => ({ ...prev, strategyId: e.target.value }));
                      }}
                    >
                      {Object.entries(STRATEGY_TEMPLATE_META).map(([id, m]) => (
                        <option key={id} value={id}>
                          {m.title}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="ws-symbol">本地测试标的</label>
                      <input
                        id="ws-symbol"
                        type="text"
                        list="ws-symbol-options"
                        value={draft.symbol}
                        onChange={(e) =>
                          setDraft((prev) => ({ ...prev, symbol: e.target.value.toUpperCase() }))
                        }
                      />
                      <datalist id="ws-symbol-options">
                        {QUICK_SYMBOLS.map((sym) => (
                          <option key={sym} value={sym} />
                        ))}
                      </datalist>
                    </div>
                    <div className="field">
                      <label htmlFor="ws-tf">因果周期模式</label>
                      <select
                        id="ws-tf"
                        value={draft.tfMode}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({
                            ...prev,
                            tfMode: e.target.value as WorkshopTfMode,
                          }));
                        }}
                      >
                        <option value="1d+4h">1d + 4h 因果对照</option>
                        <option value="1d">仅 1d 日线</option>
                        <option value="4h">仅 4h 周期</option>
                      </select>
                    </div>
                  </div>

                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="ws-ema-fast">快线 EMA 周期</label>
                      <input
                        id="ws-ema-fast"
                        type="number"
                        min={5}
                        max={50}
                        value={draft.emaFast}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({ ...prev, emaFast: Number(e.target.value) || 12 }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="ws-ema-slow">慢线 EMA 周期</label>
                      <input
                        id="ws-ema-slow"
                        type="number"
                        min={15}
                        max={120}
                        value={draft.emaSlow}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({ ...prev, emaSlow: Number(e.target.value) || 34 }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="ws-atr-stop">Wilder ATR 止损倍数</label>
                      <input
                        id="ws-atr-stop"
                        type="number"
                        step={0.1}
                        min={0.5}
                        max={6.0}
                        value={draft.stopLossAtrMult}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({
                            ...prev,
                            stopLossAtrMult: Number(e.target.value) || 2.0,
                          }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="ws-tp-r">止盈 R 倍数</label>
                      <input
                        id="ws-tp-r"
                        type="number"
                        step={0.5}
                        min={1.0}
                        max={10.0}
                        value={draft.takeProfitRMult}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({
                            ...prev,
                            takeProfitRMult: Number(e.target.value) || 3.0,
                          }));
                        }}
                      />
                    </div>
                  </div>

                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="ws-vr">最小量比阈值</label>
                      <input
                        id="ws-vr"
                        type="number"
                        step={0.05}
                        min={0.8}
                        max={3.0}
                        value={draft.volRatioMin}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({
                            ...prev,
                            volRatioMin: Number(e.target.value) || 1.15,
                          }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="ws-hold">最大持有 K 线数</label>
                      <input
                        id="ws-hold"
                        type="number"
                        min={2}
                        max={90}
                        value={draft.maxHoldingBars}
                        onChange={(e) => {
                          setYamlDirty(false);
                          setDraft((prev) => ({
                            ...prev,
                            maxHoldingBars: Number(e.target.value) || 15,
                          }));
                        }}
                      />
                    </div>
                  </div>

                  <div className="txt-muted" style={{ fontSize: 11.5 }}>
                    统一真实成本撮合口径 · 仅已收盘 K 线次日开盘成交 · 禁止自定义固定佣金与滑点
                  </div>
                </div>
              ) : (
                <div>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                      marginBottom: 8,
                    }}
                  >
                    <span className="txt-muted" style={{ fontSize: 11.5 }}>
                      StrategySpec v2 同构 YAML
                    </span>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        type="button"
                        className="ghost-btn"
                        onClick={() => {
                          setYamlDirty(false);
                          setActiveCompiledSpec(null);
                          setNlDraftMeta(null);
                          setYamlText(buildStrategySpecYaml(draft));
                          setValidationState(null);
                        }}
                      >
                        重置合规模板
                      </button>
                      <button
                        type="button"
                        className="ghost-btn"
                        onClick={() => {
                          setYamlDirty(true);
                          setActiveCompiledSpec(null);
                          setYamlText(INVALID_AUDIT_SAMPLE_YAML);
                          setValidationState(null);
                        }}
                      >
                        测试量纲/前视拦截
                      </button>
                    </div>
                  </div>
                  <textarea
                    className="spec-yaml-textarea"
                    aria-label="StrategySpec v2 YAML 编辑器"
                    value={yamlText}
                    onChange={(e) => {
                      setYamlDirty(true);
                      setActiveCompiledSpec(null);
                      setYamlText(e.target.value);
                    }}
                  />
                </div>
              )}

              <div
                style={{
                  marginTop: 14,
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <button
                  type="button"
                  className="btn btn-subtle"
                  disabled={validateMutation.isPending}
                  onClick={() => validateMutation.mutate(yamlText)}
                >
                  <ShieldCheck size={14} strokeWidth={1.7} />
                  {validateMutation.isPending ? "校验中…" : "校验规则"}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={backtestMutation.isPending}
                  onClick={() =>
                    backtestMutation.mutate({
                      draft,
                      useCustomYaml: editorMode === "yaml" && yamlDirty,
                      rawYaml: yamlText,
                    })
                  }
                >
                  <Play size={13} strokeWidth={1.9} />
                  {backtestMutation.isPending ? "回测计算中…" : "运行因果回测"}
                </button>
              </div>

              {validationState ? (
                <div
                  className={`audit-banner ${
                    validationState.ok ? "audit-banner-ok" : "audit-banner-err"
                  }`}
                  role="status"
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                    {validationState.ok ? (
                      <CheckCircle2 size={14} strokeWidth={1.8} />
                    ) : (
                      <ShieldAlert size={14} strokeWidth={1.8} />
                    )}
                    <span>
                      {validationState.ok
                        ? `静态编译与量纲审计通过 · ${formatLifecycleStageZh(validationState.lifecycleStage)}`
                        : `静态审计拦截 ${validationState.violations.length} 项违规`}
                    </span>
                  </div>
                  {validationState.ok && validationState.snapshotHash ? (
                    <div className="mono" style={{ fontSize: 11, marginTop: 4 }}>
                      快照指纹：{validationState.snapshotHash}
                    </div>
                  ) : null}
                  {validationState.violations.length > 0 ? (
                    <ul className="audit-issue-list">
                      {validationState.violations.map((v, i) => (
                        <li key={`${v.code}-${i}`}>
                          <strong>[{v.code}]</strong> {v.field ? `(${v.field}) ` : ""}
                          {v.message}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {validationState.warnings.length > 0 ? (
                    <ul className="audit-issue-list">
                      {validationState.warnings.map((w, i) => (
                        <li key={`${w.code}-${i}`}>
                          提示 [{w.code}]：{w.message}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ) : null}

              <div className="workshop-assumptions" aria-label="因果回测快照与成本压力">
                <div className="insp-kicker">因果快照与成本压力</div>
                <div className="summary-row">
                  <span className="summary-label">测试标的与区间</span>
                  <span className="summary-val tabular">
                    {btBundle
                      ? `${btBundle.primary.symbol} · ${btBundle.primary.date_range}`
                      : `${draft.symbol} · 待运行`}
                  </span>
                </div>
                <div className="summary-row">
                  <span className="summary-label">评估已收盘 K 线</span>
                  <span className="summary-val tabular">
                    {btBundle
                      ? `${btBundle.primary.bars_evaluated} 根 (${
                          btBundle.primary.execution_timing === "NEXT_OPEN"
                            ? "次日开盘成交"
                            : btBundle.primary.execution_timing
                        })`
                      : "—"}
                  </span>
                </div>
                <div className="summary-row">
                  <span className="summary-label">确定性回测指纹</span>
                  <span
                    className="summary-val mono"
                    style={{ fontSize: 11 }}
                    title={btBundle?.primary.deterministic_hash || ""}
                  >
                    {btBundle ? `#${btBundle.primary.deterministic_hash.slice(0, 14)}` : "—"}
                  </span>
                </div>
                {btBundle ? (
                  <div className="stress-strip">
                    {(["1x", "2x", "3x"] as const).map((lvl) => {
                      const st = btBundle.primary.stress_test[lvl];
                      return (
                        <div key={lvl} className="stress-cell">
                          <div className="stress-cell-lbl">{lvl} 真实成本</div>
                          <div
                            className={`stress-cell-val ${
                              st.return_pct >= 0 ? "txt-up" : "txt-down"
                            }`}
                          >
                            {fmtSignedPct(st.return_pct)}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : null}
              </div>
            </div>

            <div className="surface-card">
              <div className="kpi-strip-4">
                <div>
                  <div className="hero-kpi-lbl">
                    {cagrPct !== null ? "年化 CAGR / 1× 净收益" : "1× 净收益率"}
                  </div>
                  <div
                    className={`hero-kpi-val ${
                      btBundle
                        ? btBundle.primary.metrics.net_return_pct >= 0
                          ? "txt-up"
                          : "txt-down"
                        : "txt-muted"
                    }`}
                  >
                    {btBundle
                      ? cagrPct !== null
                        ? fmtSignedPct(cagrPct)
                        : fmtSignedPct(btBundle.primary.metrics.net_return_pct)
                      : "—"}
                  </div>
                  <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
                    {btBundle && cagrPct !== null
                      ? `累计 ${fmtSignedPct(btBundle.primary.metrics.net_return_pct)}`
                      : "1× 基准成本"}
                  </div>
                </div>

                <div>
                  <div className="hero-kpi-lbl">夏普比率</div>
                  <div className={`hero-kpi-val ${btBundle ? "" : "txt-muted"}`}>
                    {btBundle ? fmtNum(btBundle.primary.metrics.sharpe_ratio) : "—"}
                  </div>
                  <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
                    {btBundle ? `已平仓 ${btBundle.primary.metrics.closed_trade_count} 笔` : "待测"}
                  </div>
                </div>

                <div>
                  <div className="hero-kpi-lbl">最大回撤</div>
                  <div className={`hero-kpi-val ${btBundle ? "txt-down" : "txt-muted"}`}>
                    {btBundle ? fmtSignedPct(btBundle.primary.metrics.max_drawdown_pct) : "—"}
                  </div>
                  <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
                    {btBundle
                      ? `拖累 -${btBundle.primary.metrics.cost_drag_pct.toFixed(2)}%`
                      : "含手续费与滑点"}
                  </div>
                </div>

                <div>
                  <div className="hero-kpi-lbl">成本盈亏平衡</div>
                  <div
                    className={`hero-kpi-val ${
                      btBundle && typeof btBundle.primary.stress_test.breakeven_cost_mult === "number"
                        ? ""
                        : "txt-muted"
                    }`}
                  >
                    {btBundle &&
                    typeof btBundle.primary.stress_test.breakeven_cost_mult === "number"
                      ? `${btBundle.primary.stress_test.breakeven_cost_mult.toFixed(2)}×`
                      : "—"}
                  </div>
                  <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                    {btBundle
                      ? btBundle.primary.stress_test.passes_2x_gate
                        ? "通过 2× 成本压力"
                        : "未过 2× 成本门禁"
                      : "2× 压力门槛"}
                  </div>
                </div>
              </div>

              <div className="section-head" style={{ marginBottom: 8 }}>
                <h3 className="section-title">多周期因果资金曲线</h3>
                <span className="section-meta tabular">
                  {btBundle ? `更新 ${btBundle.ranAtUtc}` : "归一化起点 100.0"}
                </span>
              </div>

              <EquityCurveChart
                primarySeries={chartSeries.primary}
                primaryLabel={
                  btBundle
                    ? `${btBundle.primary.strategy_id} (${btBundle.primary.interval})`
                    : `${draft.strategyId} (${draft.tfMode})`
                }
                secondary1dSeries={chartSeries.benchmark1d}
                secondary1dLabel={`${btBundle?.primary.symbol || draft.symbol} 1d 买入持有`}
                secondary4hSeries={chartSeries.series4h}
                secondary4hLabel="4h 因果净值"
                baselineValue={100.0}
                theme={theme}
                marketColors={marketColors}
                emptyMessage={
                  backtestMutation.isPending
                    ? "正在基于本机已收盘行情与统一撮合引擎计算因果资金曲线…"
                    : "选择策略模板与标的，点击左侧「运行因果回测」绘制真实多周期资金曲线"
                }
              />

              {btBundle?.secondary4hNote ? (
                <div className="txt-muted" style={{ fontSize: 11.5, marginTop: -12, marginBottom: 16 }}>
                  {btBundle.secondary4hNote}
                </div>
              ) : null}

              {/* Walk-Forward IS/OOS & 2D Parameter Sensitivity Plateau Heatmap (<= 25 cells) */}
              <div className="plateau-section" aria-label="样本外 Walk-Forward 与 2D 参数高原热力图">
                <div className="section-head" style={{ marginBottom: 10 }}>
                  <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                    <h3 className="section-title" style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                      <Grid2x2 size={14} strokeWidth={1.8} aria-hidden="true" />
                      样本外 Walk-Forward 与 2D 参数高原
                    </h3>
                    <span className="section-meta" style={{ display: "block" }}>
                      前 70% IS / 后 30% OOS 严格因果切分 · 全网格走统一真实撮合成本模型
                    </span>
                  </div>
                  <div className="hero2-toolbar-group">
                    {plateauResult ? (
                      <span className="diff-tag tabular" title="本轮网格探索计入多重检验试验次数">
                        N_trials +{plateauResult.n_trials_increment}
                      </span>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-subtle"
                      disabled={plateauMutation.isPending}
                      onClick={() => plateauMutation.mutate()}
                    >
                      <Grid2x2 size={13} strokeWidth={1.8} aria-hidden="true" />
                      {plateauMutation.isPending ? "计算 2D 高原中…" : "运行 2D 参数高原 (≤25格)"}
                    </button>
                  </div>
                </div>

                {plateauError ? (
                  <div className="audit-banner audit-banner-err" role="alert" style={{ marginBottom: 12 }}>
                    {plateauError}
                  </div>
                ) : null}

                {plateauResult ? (
                  <>
                    <div className="plateau-kpi-strip">
                      <div className="plateau-kpi-cell">
                        <div className="hero-kpi-lbl">样本内 IS ({Math.round(plateauResult.in_sample_ratio * 100)}%)</div>
                        <div
                          className={`plateau-kpi-val tabular ${
                            plateauResult.in_sample.net_return_pct >= 0 ? "txt-up" : "txt-down"
                          }`}
                        >
                          {fmtSignedPct(plateauResult.in_sample.net_return_pct)}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          夏普 {fmtNum(plateauResult.in_sample.sharpe_ratio)} · {plateauResult.in_sample.closed_trade_count} 笔
                        </div>
                      </div>

                      <div className="plateau-kpi-cell">
                        <div className="hero-kpi-lbl">样本外 OOS ({Math.round((1 - plateauResult.in_sample_ratio) * 100)}%)</div>
                        <div
                          className={`plateau-kpi-val tabular ${
                            plateauResult.out_of_sample.net_return_pct >= 0 ? "txt-up" : "txt-down"
                          }`}
                        >
                          {fmtSignedPct(plateauResult.out_of_sample.net_return_pct)}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          夏普 {fmtNum(plateauResult.out_of_sample.sharpe_ratio)} · {plateauResult.out_of_sample.closed_trade_count} 笔
                        </div>
                      </div>

                      <div className="plateau-kpi-cell">
                        <div className="hero-kpi-lbl">高原 OOS 正收益占比</div>
                        <div className="plateau-kpi-val tabular">
                          {plateauResult.plateau_pass_pct.toFixed(1)}%
                        </div>
                        <div style={{ marginTop: 2 }}>
                          <span
                            className={`status-pill-nowrap ${formatPlateauVerdictZh(plateauResult.plateau_verdict).pillClass}`}
                            style={{ fontSize: 10.5, padding: "1px 6px" }}
                          >
                            {formatPlateauVerdictZh(plateauResult.plateau_verdict).label} · {plateauResult.oos_positive_cells}/{plateauResult.total_cells}
                          </span>
                        </div>
                      </div>

                      <div className="plateau-kpi-cell">
                        <div className="hero-kpi-lbl">IS→OOS 衰减 / 试验计数</div>
                        <div className="plateau-kpi-val tabular">
                          {typeof plateauResult.oos_decay_pct === "number"
                            ? `${plateauResult.oos_decay_pct > 0 ? "-" : "+"}${Math.abs(plateauResult.oos_decay_pct).toFixed(1)}%`
                            : "—"}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          累计试验 N_trials +{plateauResult.n_trials_increment} ({plateauResult.grid_rows}×{plateauResult.grid_cols})
                        </div>
                      </div>
                    </div>

                    <div className="clean-table-wrap" style={{ marginTop: 10 }}>
                      <table className="plateau-grid-table" aria-label="2D 参数敏感度 OOS 净收益高原矩阵">
                        <thead>
                          <tr>
                            <th className="plateau-axis-corner">
                              {plateauResult.y_label_zh} \ {plateauResult.x_label_zh}
                            </th>
                            {plateauResult.x_values.map((xv, ci) => (
                              <th key={`px-${ci}`} className="tabular">
                                {Number.isInteger(xv) ? xv : xv.toFixed(1)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {plateauResult.matrix.map((row, ri) => (
                            <tr key={`py-${ri}`}>
                              <th scope="row" className="plateau-row-head tabular">
                                {Number.isInteger(plateauResult.y_values[ri])
                                  ? plateauResult.y_values[ri]
                                  : plateauResult.y_values[ri].toFixed(1)}
                              </th>
                              {row.map((cell) => {
                                const tone = classifyPlateauCellTone(cell.oos_return_pct, cell.oos_trade_count);
                                return (
                                  <td
                                    key={`pc-${cell.row_index}-${cell.col_index}`}
                                    className={`plateau-cell ${tone} ${cell.is_default_cell ? "is-default" : ""}`}
                                    title={`${plateauResult.x_label_zh}=${cell.x_value} × ${plateauResult.y_label_zh}=${cell.y_value} | IS ${fmtSignedPct(cell.is_return_pct)} (SR ${fmtNum(cell.is_sharpe)}) | OOS ${fmtSignedPct(cell.oos_return_pct)} (SR ${fmtNum(cell.oos_sharpe)}, ${cell.oos_trade_count} 笔)`}
                                  >
                                    <div className="plateau-cell-ret tabular">
                                      {fmtSignedPct(cell.oos_return_pct, 1)}
                                    </div>
                                    <div className="plateau-cell-sub tabular">
                                      SR {fmtNum(cell.oos_sharpe, 2)}
                                    </div>
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                ) : (
                  <div className="plateau-placeholder">
                    点击右上角「运行 2D 参数高原 (≤25格)」，在本地已收盘行情上执行前 70% IS / 后 30% OOS Walk-Forward 与 5×5 参数敏感度检验，验证策略是否存在宽阔高原而非过拟合孤峰。
                  </div>
                )}
              </div>

              {/* 12-Stage Scientific Verification Panel (S1–S12) */}
              <div
                id="twelve-stage-panel"
                className="twelve-stage-section"
                aria-label="12 阶段科学验证面板"
              >
                <div className="twelve-stage-header">
                  <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>
                    <div className="twelve-stage-title-row">
                      <h3
                        className="section-title"
                        style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}
                      >
                        <ShieldCheck size={14} strokeWidth={1.8} aria-hidden="true" />
                        12 阶段科学验证 (S1–S12)
                      </h3>
                      <span
                        className={`status-pill-nowrap ${activeTwelveStageBadge.pillClass} tabular`}
                      >
                        {activeTwelveStageBadge.label}
                      </span>
                    </div>
                    <span className="section-meta" style={{ display: "block" }}>
                      统一真实撮合成本口径 · S1–S10 核心门禁 · 一次性拆封保留集防污染锁
                    </span>
                  </div>
                  <span className="diff-tag diff-tag-muted tabular">
                    {activeTwelveStageBadge.sealTag}
                  </span>
                </div>

                <div className="twelve-stage-controls">
                  <SegmentedControl<"universe" | "single_symbol">
                    ariaLabel="12 阶段验证标的模式"
                    value={twelveStageMode}
                    onChange={setTwelveStageMode}
                    options={[
                      { value: "universe", label: "21 股组合池" },
                      {
                        value: "single_symbol",
                        label: `当前单股 ${draft.symbol.trim().toUpperCase() || "NVDA"}`,
                      },
                    ]}
                  />
                  <div className="twelve-stage-actions">
                    <button
                      type="button"
                      className="btn btn-subtle"
                      disabled={twelveStageMutation.isPending}
                      onClick={() => twelveStageMutation.mutate(false)}
                    >
                      <FlaskConical size={13} strokeWidth={1.8} aria-hidden="true" />
                      {twelveStageMutation.isPending && twelveStagePendingPersist === false
                        ? "预演验证中…"
                        : "预演验证 (不拆封)"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={twelveStageMutation.isPending}
                      onClick={() => twelveStageMutation.mutate(true)}
                    >
                      <Lock size={13} strokeWidth={1.8} aria-hidden="true" />
                      {twelveStageMutation.isPending && twelveStagePendingPersist === true
                        ? "密封入库中…"
                        : "正式密封验证并入库"}
                    </button>
                  </div>
                </div>

                {twelveStageError ? (
                  <div
                    className="audit-banner audit-banner-err"
                    role="alert"
                    style={{ marginTop: 0, marginBottom: 12 }}
                  >
                    {twelveStageError}
                  </div>
                ) : null}

                {twelveStageMutation.isPending ? (
                  <div className="plateau-placeholder" role="status">
                    正在本机 Parquet 闭合 K 线上运行{" "}
                    {twelveStageMode === "universe"
                      ? "21 股组合池等权"
                      : `单股 ${draft.symbol.trim().toUpperCase() || "NVDA"}`}{" "}
                    12 阶段因果审计（零前视翻转、WFO 滚动、1×/2×/3× 成本压力、DSR / CSCV PBO、块重采样蒙特卡洛）…
                  </div>
                ) : activeTwelveStageReport ? (
                  <>
                    <div
                      className={`twelve-stage-verdict-banner ${
                        activeTwelveStageReport.overall_status === "HOLDOUT_CONTAMINATED"
                          ? "is-err"
                          : activeTwelveStageReport.core_10_passed
                            ? "is-ok"
                            : "is-neutral"
                      }`}
                      role="status"
                    >
                      <div style={{ fontWeight: 560 }}>
                        {activeTwelveStageReport.recommendation_zh ||
                          "已完成本轮 12 阶段科学验证，请逐项核查 S1–S12 证据明细。"}
                      </div>
                      <div className="twelve-stage-verdict-meta tabular">
                        <span>
                          范围：{activeTwelveStageReport.symbol_or_universe} (
                          {activeTwelveStageReport.timeframe})
                          {activeTwelveStageReport.symbols_evaluated.length > 0
                            ? ` · ${activeTwelveStageReport.symbols_evaluated.length} 标的`
                            : ""}
                        </span>
                        <span>
                          {activeTwelveStageReport.persisted &&
                          typeof activeTwelveStageReport.report_id === "number"
                            ? `台账报告 #${activeTwelveStageReport.report_id} · 已密封`
                            : "预演结果（未写入 SQLite，不消耗拆封次数）"}
                        </span>
                      </div>
                    </div>

                    <div className="twelve-stage-kpi-strip" aria-label="12 阶段核心量化指标摘要">
                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">通过阶数</div>
                        <div className="twelve-stage-kpi-val tabular">
                          {activeTwelveStageReport.passed_stages_count} /{" "}
                          {activeTwelveStageReport.total_stages}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          累计试验 N_trials = {activeTwelveStageReport.cumulative_trials_used}
                        </div>
                      </div>

                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">综合净 OOS Sharpe</div>
                        <div className="twelve-stage-kpi-val tabular">
                          {fmtNum(activeTwelveStageReport.oos_sharpe, 2)}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          IS {fmtNum(activeTwelveStageReport.is_sharpe, 2)} · OOS{" "}
                          {activeTwelveStageReport.oos_trades_n} 笔
                        </div>
                      </div>

                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">2× 摩擦净收益</div>
                        <div
                          className={`twelve-stage-kpi-val tabular ${
                            typeof activeTwelveStageReport.stress_2x_return_pct === "number"
                              ? activeTwelveStageReport.stress_2x_return_pct >= 0
                                ? "txt-up"
                                : "txt-down"
                              : ""
                          }`}
                        >
                          {fmtSignedPct(activeTwelveStageReport.stress_2x_return_pct, 1)}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          1× {fmtSignedPct(activeTwelveStageReport.stress_1x_return_pct, 1)} · 3×{" "}
                          {fmtSignedPct(activeTwelveStageReport.stress_3x_return_pct, 1)}
                        </div>
                      </div>

                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">DSR 去偏夏普</div>
                        <div className="twelve-stage-kpi-val tabular">
                          {typeof activeTwelveStageReport.dsr_pct === "number"
                            ? `${activeTwelveStageReport.dsr_pct.toFixed(1)}%`
                            : "—"}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          多重检验校正置信度
                        </div>
                      </div>

                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">CSCV PBO 过拟合概率</div>
                        <div
                          className={`twelve-stage-kpi-val tabular ${
                            typeof activeTwelveStageReport.pbo === "number"
                              ? activeTwelveStageReport.pbo > 0.6
                                ? "txt-down"
                                : activeTwelveStageReport.pbo <= 0.4
                                  ? "txt-up"
                                  : ""
                              : ""
                          }`}
                        >
                          {typeof activeTwelveStageReport.pbo === "number"
                            ? `${(activeTwelveStageReport.pbo * 100).toFixed(1)}%`
                            : "—"}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          红线 ≤ 60.0%
                          {typeof activeTwelveStageReport.pbo === "number"
                            ? ` · 原值 ${activeTwelveStageReport.pbo.toFixed(2)}`
                            : ""}
                        </div>
                      </div>

                      <div className="twelve-stage-kpi-cell">
                        <div className="hero-kpi-lbl">MC P95 最大回撤</div>
                        <div
                          className={`twelve-stage-kpi-val tabular ${
                            typeof activeTwelveStageReport.mc_p95_max_dd_pct === "number"
                              ? "txt-down"
                              : ""
                          }`}
                        >
                          {typeof activeTwelveStageReport.mc_p95_max_dd_pct === "number"
                            ? `-${Math.abs(activeTwelveStageReport.mc_p95_max_dd_pct).toFixed(1)}%`
                            : "—"}
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          总成交 {activeTwelveStageReport.total_trades_n} 笔 · WFO{" "}
                          {activeTwelveStageReport.wf_folds_passed}/
                          {activeTwelveStageReport.wf_folds_total} 折
                        </div>
                      </div>
                    </div>

                    <div
                      className="twelve-stage-grid"
                      role="list"
                      aria-label="S1 至 S12 阶梯证据列表"
                    >
                      {activeTwelveStageReport.stages.map((stage) => {
                        const stMeta = formatTwelveStageStatusZh(stage.status);
                        return (
                          <div
                            key={`stage-${stage.stage_num}-${stage.key}`}
                            className="twelve-stage-card"
                            role="listitem"
                          >
                            <div className="twelve-stage-card-head">
                              <div className="twelve-stage-card-title">
                                <span className="twelve-stage-num mono">S{stage.stage_num}</span>
                                <span className="twelve-stage-name" title={stage.name_zh}>
                                  {stage.name_zh}
                                </span>
                              </div>
                              <span className={`status-pill-nowrap ${stMeta.pillClass}`}>
                                {stMeta.label}
                              </span>
                            </div>
                            <p className="twelve-stage-summary">{stage.summary_zh}</p>
                          </div>
                        );
                      })}
                    </div>

                    <div className="twelve-stage-provenance">
                      <div className="twelve-stage-prov-hashes">
                        <span
                          className="hash-pill"
                          title={activeTwelveStageReport.execution_model_version}
                        >
                          撮合 {activeTwelveStageReport.execution_model_version}
                        </span>
                        <span className="hash-pill" title={activeTwelveStageReport.dataset_sha256}>
                          数据 #{(activeTwelveStageReport.dataset_sha256 || "—").slice(0, 10)}
                        </span>
                        <span
                          className="hash-pill"
                          title={activeTwelveStageReport.indicator_manifest_hash}
                        >
                          指标 #
                          {(activeTwelveStageReport.indicator_manifest_hash || "—").slice(0, 10)}
                        </span>
                        <span className="txt-muted tabular" style={{ fontSize: 11 }}>
                          {activeTwelveStageReport.as_of_utc.slice(0, 19).replace("T", " ")} UTC
                        </span>
                      </div>
                      <p className="twelve-stage-disclosure">
                        不可绕过门禁声明：S11 前向影子盘验证（≥14 交易日且 ≥10 笔严格 FORWARD
                        归因成交）与 S12 实盘资金准入闸门（数据库级永久锁定{" "}
                        <code className="mono">live_execution_locked_off=1</code>
                        ）均不可跳过或人工覆写。
                      </p>
                    </div>
                  </>
                ) : (
                  <div className="plateau-placeholder">
                    {latestTwelveStageQuery.isLoading
                      ? "正在读取该策略最新的密封 12 阶段验证台账…"
                      : "当前策略尚无已密封入库的 12 阶段验证报告。可先点击「预演验证 (不拆封)」快速体检，确认后再点击「正式密封验证并入库」同步更新五维对比库。"}
                  </div>
                )}
              </div>

              <div className="section-head">
                <h3 className="section-title">1 / 3 / 5 根 K 线持有周期对照</h3>
                <span className="section-meta">
                  样本 &lt; 10 笔强制隐藏胜率（统计诚实门禁）
                </span>
              </div>

              <div className="clean-table-wrap">
                <table className="clean-table">
                  <thead>
                    <tr>
                      <th>持有周期</th>
                      <th className="num">信号笔数</th>
                      <th className="num">胜率</th>
                      <th className="num">毛均值收益</th>
                      <th className="num">净均值收益</th>
                      <th className="num">净中位收益</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(btBundle?.primary.horizon_summary ?? []).length > 0 ? (
                      btBundle!.primary.horizon_summary.map((row) => (
                        <tr key={row.horizon_bars}>
                          <td style={{ fontWeight: 560 }}>{row.horizon_bars} 根 K 线</td>
                          <td className="num">{row.sample_count}</td>
                          <td className="num">
                            {row.sample_sufficient && typeof row.win_rate_pct === "number"
                              ? `${row.win_rate_pct.toFixed(1)}%`
                              : "样本不足 (<10)"}
                          </td>
                          <td className="num">{fmtSignedPct(row.avg_gross_return_pct, 2)}</td>
                          <td
                            className={`num ${
                              typeof row.avg_net_return_pct === "number"
                                ? row.avg_net_return_pct >= 0
                                  ? "txt-up"
                                  : "txt-down"
                                : "txt-muted"
                            }`}
                            style={{ fontWeight: 600 }}
                          >
                            {fmtSignedPct(row.avg_net_return_pct, 2)}
                          </td>
                          <td className="num">{fmtSignedPct(row.median_net_return_pct, 2)}</td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={6} className="txt-muted" style={{ textAlign: "center", padding: 20 }}>
                          {backtestMutation.isPending
                            ? "正在核算 1 / 3 / 5 根 K 线因果前向收益…"
                            : "运行因果回测后将在此展示 1 / 3 / 5 根 K 线持有分布。"}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Centered Mortality Log Modal */}
      {mortalityOpen ? (
        <div
          className="modal-overlay is-open"
          role="dialog"
          aria-modal="true"
          aria-label="策略淘汰墓志铭"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMortalityOpen(false);
          }}
        >
          <div className="modal-dialog hero2-modal-wide">
            <div className="section-head" style={{ marginBottom: 14 }}>
              <div>
                <h2 className="sheet-title">策略淘汰墓志铭</h2>
                <p className="sheet-subtitle tabular">
                  诚实归档吊销与淘汰记录 · 累计保留试验次数 N_trials ={" "}
                  {mortalityQuery.data?.data?.total_n_trials_preserved ?? 0}（严禁清理多重检验历史）
                </p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="关闭墓志铭弹窗"
                onClick={() => setMortalityOpen(false)}
              >
                <X size={16} strokeWidth={1.6} />
              </button>
            </div>

            {/* Live Mortality Cascade Retirement Interlock */}
            <div className="mortality-retire-panel" aria-label="策略退役联锁操作区">
              <div className="mortality-retire-head">
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>
                    策略退役联锁 (RETIRED_OBITUARY)
                  </div>
                  <div className="txt-muted" style={{ fontSize: 11.5, marginTop: 2 }}>
                    原子归档不可逆：永久阻断新 FORMAL 信号 · 活跃持仓 RISK_STOP 100% 保留 · N_trials 严禁扣减
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-subtle"
                  onClick={() => {
                    setRetireFormOpen((v) => !v);
                    setRetireConfirmed(false);
                  }}
                >
                  <Skull size={13} strokeWidth={1.8} />
                  {retireFormOpen ? "收起联锁表单" : "触发退役联锁 (RETIRED_OBITUARY)"}
                </button>
              </div>

              {retireFormOpen ? (
                <div className="mortality-retire-form">
                  <div className="field-grid">
                    <div className="field">
                      <label htmlFor="retire-strategy-select">待退役策略快照</label>
                      <select
                        id="retire-strategy-select"
                        value={retireTargetId}
                        onChange={(e) => setRetireTargetId(e.target.value)}
                      >
                        {(allStrategies.length > 0
                          ? allStrategies
                          : Object.entries(STRATEGY_TEMPLATE_META).map(([id, m]) => ({
                              strategy_id: id,
                              title: m.title,
                              snapshot_hash: `snap_${id.toLowerCase()}`,
                              oos: { n_trials: 1 },
                            }))
                        ).map((st) => (
                          <option key={st.strategy_id} value={st.strategy_id}>
                            {st.title} (N_trials={st.oos.n_trials})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label>退役病因标签（至少选 1 项）</label>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", paddingTop: 2 }}>
                        {MORTALITY_REASON_CODE_OPTIONS.map((opt) => {
                          const active = retireReasonCodes.includes(opt.code);
                          return (
                            <button
                              key={opt.code}
                              type="button"
                              className={`chip ${active ? "active" : ""}`}
                              aria-pressed={active}
                              onClick={() =>
                                setRetireReasonCodes((prev) =>
                                  prev.includes(opt.code)
                                    ? prev.length > 1
                                      ? prev.filter((c) => c !== opt.code)
                                      : prev
                                    : [...prev, opt.code],
                                )
                              }
                            >
                              {opt.labelZh}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  <div className="field" style={{ marginTop: 10 }}>
                    <label htmlFor="retire-summary-input">墓志铭归因摘要（永久写入只读台账）</label>
                    <textarea
                      id="retire-summary-input"
                      rows={2}
                      value={retireSummary}
                      onChange={(e) => setRetireSummary(e.target.value)}
                    />
                  </div>

                  <label className="mortality-confirm-guard">
                    <input
                      type="checkbox"
                      checked={retireConfirmed}
                      onChange={(e) => setRetireConfirmed(e.target.checked)}
                    />
                    <span>
                      我确认永久退役该策略快照为 <strong className="mono">RETIRED_OBITUARY</strong>：
                      立即阻断新 FORMAL 信号、保留活跃持仓 RISK_STOP 保护，并完整保留累计 N_trials。
                    </span>
                  </label>

                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 10 }}>
                    <button
                      type="button"
                      className="ghost-btn"
                      onClick={() => {
                        setRetireFormOpen(false);
                        setRetireConfirmed(false);
                      }}
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger-soft"
                      disabled={!retireConfirmed || retireMutation.isPending}
                      onClick={() => retireMutation.mutate()}
                    >
                      <ShieldAlert size={13} strokeWidth={1.8} />
                      {retireMutation.isPending
                        ? "执行联锁中…"
                        : "确认执行退役联锁 (RETIRED_OBITUARY)"}
                    </button>
                  </div>
                </div>
              ) : null}

              {lastCascadeProof ? (
                <div className="audit-banner audit-banner-ok" role="status" style={{ marginTop: 10 }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <span style={{ fontWeight: 600 }}>
                      实时退役联锁凭证 ·{" "}
                      <span className="mono">{lastCascadeProof.obituary_id}</span>
                    </span>
                    <span className="mono" style={{ fontSize: 11 }}>
                      {lastCascadeProof.lifecycle_stage}
                    </span>
                  </div>
                  <div className="mortality-proof-pills">
                    <span className="status-pill-nowrap status-pill-ok">
                      {lastCascadeProof.formal_signals_blocked ? "✓ 阻断新 FORMAL" : "未阻断 FORMAL"}
                    </span>
                    <span className="status-pill-nowrap status-pill-ok tabular">
                      {lastCascadeProof.risk_stop_remains_active
                        ? `✓ 活跃持仓 RISK_STOP 100% 保留 (${lastCascadeProof.preserved_risk_stops_count})`
                        : "RISK_STOP 异常"}
                    </span>
                    <span className="status-pill-nowrap status-pill-ok tabular">
                      {lastCascadeProof.n_trials_preserved
                        ? `✓ N_trials 严禁扣减 (${lastCascadeProof.n_trials_before} → ${lastCascadeProof.n_trials_after})`
                        : "N_trials 校验异常"}
                    </span>
                    <span className="delta-pill delta-neutral tabular">
                      过期未确认机会 {lastCascadeProof.expired_opportunities_count} 条
                    </span>
                  </div>
                </div>
              ) : null}
            </div>

            {mortalityQuery.isLoading ? (
              <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                正在读取策略淘汰台账…
              </div>
            ) : obituaries.length === 0 ? (
              <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                暂无已归档的淘汰墓志铭记录。
              </div>
            ) : (
              obituaries.map((ob) => (
                <div key={ob.obituary_id} className="task-item">
                  <div className="task-top">
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 13.5 }}>{ob.version_tag}</strong>
                      <span className="delta-pill delta-down">
                        {ob.status === "REVOKED_NON_REPRODUCIBLE"
                          ? "不可复现已吊销"
                          : ob.status === "RETIRED_OBITUARY"
                            ? "已退役归档"
                            : "12 阶段淘汰"}
                      </span>
                    </div>
                    <span className="txt-muted tabular" style={{ fontSize: 11.5 }}>
                      N_trials={ob.n_trials_preserved} · {ob.recorded_at_utc.slice(0, 10)}
                    </span>
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                    {ob.death_cause_codes.map((code) => (
                      <span key={code} className="hash-pill">
                        <AlertTriangle size={11} strokeWidth={1.7} />
                        {code}
                      </span>
                    ))}
                    {ob.formal_signals_blocked ? (
                      <span className="delta-pill delta-neutral">阻断新 FORMAL</span>
                    ) : null}
                    {ob.risk_stop_remains_active ? (
                      <span className="delta-pill delta-neutral">RISK_STOP 保留</span>
                    ) : null}
                  </div>
                  <p className="insp-note" style={{ marginTop: 6 }}>
                    {ob.attribution_summary_zh}
                  </p>
                  <div className="frozen-note" style={{ marginTop: 6, fontSize: 11.5 }}>
                    <strong>研发教训：</strong>
                    {ob.actionable_lesson_for_kb}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
};

export default StrategyPage;
