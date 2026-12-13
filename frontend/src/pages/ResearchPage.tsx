import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  Crosshair,
  ExternalLink,
  Info,
  Lock,
  Pause,
  Pin,
  Play,
  RotateCcw,
  SkipBack,
  SkipForward,
  X,
} from "lucide-react";
import {
  QuantChartEngine,
  extractBarAvailableAtUtc,
  type ChartPriceLevels,
  type PlanPickRole,
} from "@/components/QuantChartEngine";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { Sparkline } from "@/components/Sparkline";
import {
  createHypothesis,
  enqueueBackfill,
  fetchAiPrivacyStatus,
  fetchHypotheses,
  fetchMarketDiscovery,
  fetchSecurityResearch,
  type V2DiscoveryInstrumentItem,
  type V2EvidenceRef,
  type V2ResearchBar,
  type V2ResonanceCell,
  type V2SecurityResearchResponse,
} from "@/lib/apiV2";
import { useReplayBarrier, type ResearchTimeframe } from "@/lib/ReplayBarrierContext";
import { useRouter } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import "./hero1.css";

// ============================================================================
// Pure Exported Helpers (Apple Fluid Physics, Plan Math, Causal Anchors)
// ============================================================================

export type InspectorTabId = "regime" | "financials" | "ai" | "plan";

export type ObjectiveRuleType =
  | "PRICE_BELOW"
  | "PRICE_ABOVE"
  | "EMA_LOSS"
  | "STRUCTURE_BREAK"
  | "GROSS_MARGIN_BELOW"
  | "REGIME_SHIFT"
  | "EVENT_RISK";

export interface TradePlanDraft {
  readonly entry: number;
  readonly stop: number;
  readonly target: number;
  readonly riskBudget: number;
  readonly accountEquity: number;
}

export interface ComputedPlanMetrics {
  readonly riskPerShare: number;
  readonly rewardPerShare: number;
  readonly rMultiple: number;
  readonly shares: number;
  readonly notional: number;
  readonly riskPct: number;
  readonly riskBarPct: number;
}

export interface HistoricalAnchorItem {
  readonly id: string;
  readonly dateLabel: string;
  readonly availableAtUtc: string;
  readonly price: number;
  readonly kind: string;
  readonly detail: string;
}

/**
 * Apple WWDC soft-boundary rubberband damping function.
 */
export function rubberband(overshoot: number, dimension = 180, constant = 0.55): number {
  if (!Number.isFinite(overshoot) || !Number.isFinite(dimension) || dimension <= 0) return 0;
  return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
}

/**
 * Clamp side pane widths while strictly enforcing center chart width >= 58% of layout width
 * and >= 56% of viewport width (ensuring >= 55% even on 1024×768 with rail sidebar & splitters).
 */
export function clampPaneWidths(params: {
  readonly containerWidth: number;
  readonly watchlistWidth: number;
  readonly inspectorWidth: number;
  readonly watchlistCollapsed: boolean;
  readonly inspectorCollapsed: boolean;
  readonly minCenterRatio?: number;
  readonly viewportWidth?: number;
}): {
  readonly watchlistWidth: number;
  readonly inspectorWidth: number;
  readonly maxWatchlistWidth: number;
  readonly maxInspectorWidth: number;
  readonly centerRatio: number;
} {
  const MIN_WL = 184;
  const MAX_WL = 300;
  const MIN_INSP = 248;
  const MAX_INSP = 380;
  const minRatio = params.minCenterRatio ?? 0.58;
  const containerW = Math.max(0, params.containerWidth);
  const viewportW =
    typeof params.viewportWidth === "number" && Number.isFinite(params.viewportWidth) && params.viewportWidth > 0
      ? params.viewportWidth
      : 0;

  const wlActive = !params.watchlistCollapsed;
  const inspActive = !params.inspectorCollapsed;

  let wl = Math.max(MIN_WL, Math.min(MAX_WL, Math.round(params.watchlistWidth)));
  let insp = Math.max(MIN_INSP, Math.min(MAX_INSP, Math.round(params.inspectorWidth)));

  if (containerW <= 0) {
    return {
      watchlistWidth: wl,
      inspectorWidth: insp,
      maxWatchlistWidth: MAX_WL,
      maxInspectorWidth: MAX_INSP,
      centerRatio: 1,
    };
  }

  const splitterAllowance = (wlActive ? 2 : 0) + (inspActive ? 2 : 0);
  const minCenterWidth = Math.max(
    Math.ceil(containerW * minRatio),
    viewportW > 0 ? Math.ceil(viewportW * 0.56) : 0,
  );
  const maxSideBudget = Math.max(0, containerW - minCenterWidth - splitterAllowance);
  const maxWatchlistWidth = wlActive
    ? Math.max(MIN_WL, Math.min(MAX_WL, maxSideBudget - (inspActive ? insp : 0)))
    : MAX_WL;
  const maxInspectorWidth = inspActive
    ? Math.max(MIN_INSP, Math.min(MAX_INSP, maxSideBudget - (wlActive ? wl : 0)))
    : MAX_INSP;

  const usedSide = (wlActive ? wl : 0) + (inspActive ? insp : 0);
  if (usedSide > maxSideBudget && maxSideBudget > 0) {
    if (wlActive && inspActive) {
      const excess = usedSide - maxSideBudget;
      const wlTrim = Math.min(wl - MIN_WL, Math.ceil(excess * 0.45));
      wl -= wlTrim;
      const rem = excess - wlTrim;
      const inspTrim = Math.min(insp - MIN_INSP, rem);
      insp -= inspTrim;
      // If still exceeding budget on narrow desktop, trim proportionally below soft floor
      const stillOver = wl + insp - maxSideBudget;
      if (stillOver > 0) {
        const scale = maxSideBudget / (wl + insp);
        wl = Math.max(140, Math.floor(wl * scale));
        insp = Math.max(200, Math.floor(insp * scale));
      }
    } else if (wlActive) {
      wl = Math.max(140, Math.min(wl, maxSideBudget));
    } else if (inspActive) {
      insp = Math.max(200, Math.min(insp, maxSideBudget));
    }
  }

  const finalSide = (wlActive ? wl : 0) + (inspActive ? insp : 0);
  const centerRatio = Math.max(0, (containerW - finalSide) / containerW);

  return {
    watchlistWidth: wl,
    inspectorWidth: insp,
    maxWatchlistWidth: Math.max(MIN_WL, maxWatchlistWidth),
    maxInspectorWidth: Math.max(MIN_INSP, maxInspectorWidth),
    centerRatio,
  };
}

/**
 * Compute live Entry / Stop / Target / R-Multiple sizing metrics.
 */
export function computePlanMetrics(plan: TradePlanDraft): ComputedPlanMetrics {
  const entry = Number.isFinite(plan.entry) && plan.entry > 0 ? plan.entry : 0;
  const stop = Number.isFinite(plan.stop) && plan.stop > 0 ? plan.stop : 0;
  const target = Number.isFinite(plan.target) && plan.target > 0 ? plan.target : 0;
  const riskBudget = Number.isFinite(plan.riskBudget) && plan.riskBudget > 0 ? plan.riskBudget : 0;
  const equity = Number.isFinite(plan.accountEquity) && plan.accountEquity > 0 ? plan.accountEquity : 100_000;

  const riskPerShare = Math.max(0.01, Math.abs(entry - stop));
  const rewardPerShare = Math.max(0, Math.abs(target - entry));
  const rMultiple = rewardPerShare / riskPerShare;
  const shares = entry > 0 && riskBudget > 0 ? Math.max(1, Math.floor(riskBudget / riskPerShare)) : 0;
  const notional = shares * entry;
  const riskPct = (riskBudget / equity) * 100;
  const riskBarPct = Math.max(15, Math.min(75, (1 / (1 + Math.max(0.01, rMultiple))) * 100));

  return {
    riskPerShare,
    rewardPerShare,
    rMultiple,
    shares,
    notional,
    riskPct,
    riskBarPct,
  };
}

/**
 * Construct a canonical objective invalidation rule accepted by `POST /api/v2/hypotheses`.
 */
export function buildObjectiveInvalidationRule(
  ruleType: ObjectiveRuleType,
  params: {
    readonly stop: number;
    readonly grossMarginFloor?: number;
    readonly timeframe?: string;
    readonly note?: string;
  },
): Record<string, unknown> {
  const tf = params.timeframe || "1d";
  if (ruleType === "PRICE_BELOW" || ruleType === "PRICE_ABOVE") {
    return {
      type: ruleType,
      threshold: Number(Math.max(0.01, params.stop).toFixed(4)),
      timeframe: tf,
      description:
        params.note ||
        (ruleType === "PRICE_BELOW"
          ? `收盘跌破止损位 ${params.stop.toFixed(2)}`
          : `收盘突破失效位 ${params.stop.toFixed(2)}`),
    };
  }
  if (ruleType === "GROSS_MARGIN_BELOW") {
    const floor = Number.isFinite(params.grossMarginFloor) ? (params.grossMarginFloor as number) : 0.4;
    return {
      type: "GROSS_MARGIN_BELOW",
      threshold: Number(floor.toFixed(4)),
      description: params.note || `毛利率低于 ${(floor * 100).toFixed(1)}%`,
    };
  }
  return {
    type: ruleType,
    timeframe: tf,
    description: params.note || `触发客观失效条件 (${ruleType})`,
  };
}

export type ReplayPlaybackSpeed = 1 | 2 | 4;

/**
 * Pure replay autoplay tick cadence in milliseconds (`1x=900ms`, `2x=450ms`, `4x=225ms`).
 */
export function computeReplayTickIntervalMs(speed: ReplayPlaybackSpeed): number {
  if (speed === 4) return 225;
  if (speed === 2) return 450;
  return 900;
}

/**
 * Parse optional Trade Plan deep-link query params (`?entry=...&stop=...&target=...`)
 * sent by WS05 A09 Opportunity Center 1-click "研究与计划线" links.
 */
export function parsePlanQueryParams(query: Readonly<Record<string, string>>): {
  readonly entry: number;
  readonly stop: number;
  readonly target: number;
} | null {
  const e = Number(query.entry);
  const s = Number(query.stop);
  const t = Number(query.target);
  if (
    Number.isFinite(e) &&
    e > 0 &&
    Number.isFinite(s) &&
    s > 0 &&
    Number.isFinite(t) &&
    t > 0
  ) {
    return {
      entry: Number(e.toFixed(2)),
      stop: Number(s.toFixed(2)),
      target: Number(t.toFixed(2)),
    };
  }
  return null;
}

/**
 * Parse replay query parameters (`replay_cutoff_utc`, `replay`, `cutoff`) cleanly.
 */
export function parseReplayQueryParam(query: Readonly<Record<string, string>>): {
  readonly action: "none" | "toggle" | "enter_default" | "set_cutoff";
  readonly cutoffUtc: string | null;
} {
  if (query.replay_cutoff_utc && query.replay_cutoff_utc.trim()) {
    return { action: "set_cutoff", cutoffUtc: query.replay_cutoff_utc.trim() };
  }
  const raw = (query.replay || query.cutoff || query.cutoff_ts || "").trim();
  if (!raw) return { action: "none", cutoffUtc: null };
  const lower = raw.toLowerCase();
  if (lower === "toggle") return { action: "toggle", cutoffUtc: null };
  if (lower === "true" || lower === "1" || lower === "on") {
    return { action: "enter_default", cutoffUtc: null };
  }
  if (/^\d{4}-\d{2}-\d{2}/.test(raw)) {
    const normalized = /^\d{4}-\d{2}-\d{2}$/.test(raw) ? `${raw}T23:59:59Z` : raw;
    return { action: "set_cutoff", cutoffUtc: normalized };
  }
  return { action: "none", cutoffUtc: null };
}

/**
 * Derive real historical causal anchors strictly from the symbol's closed bars (zero fake events).
 */
export function deriveHistoricalAnchors(
  bars: readonly V2ResearchBar[],
  rsi14Series: readonly (number | null)[] | undefined,
  maxAnchors = 5,
): HistoricalAnchorItem[] {
  if (bars.length < 22) return [];
  const candidates: HistoricalAnchorItem[] = [];
  const usedDates = new Set<string>();

  for (let i = bars.length - 1; i >= 20 && candidates.length < maxAnchors; i -= 1) {
    const b = bars[i];
    const avail = extractBarAvailableAtUtc(b);
    if (!avail) continue;
    const dateLabel = (typeof b.date === "string" && b.date.slice(0, 10)) || avail.slice(0, 10);
    if (usedDates.has(dateLabel)) continue;

    let priorHigh = -Infinity;
    for (let j = i - 20; j < i; j += 1) {
      if (bars[j].high > priorHigh) priorHigh = bars[j].high;
    }

    const rsi = rsi14Series && i < rsi14Series.length ? rsi14Series[i] : null;

    if (b.close > priorHigh && Number.isFinite(priorHigh)) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-brk-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "20日高点突破",
        detail: `收盘 ${b.close.toFixed(2)} 突破前 20 根高点 ${priorHigh.toFixed(2)}`,
      });
      continue;
    }

    if (typeof rsi === "number" && Number.isFinite(rsi) && rsi <= 34) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-rsi-low-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "Wilder RSI 低位",
        detail: `Wilder RSI(14) = ${rsi.toFixed(1)}，收盘 ${b.close.toFixed(2)}`,
      });
      continue;
    }

    if (typeof rsi === "number" && Number.isFinite(rsi) && rsi >= 72) {
      usedDates.add(dateLabel);
      candidates.push({
        id: `anchor-rsi-hi-${i}`,
        dateLabel,
        availableAtUtc: avail,
        price: b.close,
        kind: "Wilder RSI 高位",
        detail: `Wilder RSI(14) = ${rsi.toFixed(1)}，收盘 ${b.close.toFixed(2)}`,
      });
    }
  }

  return candidates;
}

// ============================================================================
// Constants & Label Translators
// ============================================================================

const TF_OPTIONS: ReadonlyArray<SegmentedOption<ResearchTimeframe>> = [
  { value: "15m", label: "15m" },
  { value: "1h", label: "1h" },
  { value: "4h", label: "4h" },
  { value: "1d", label: "1d" },
  { value: "1w", label: "1w" },
];

const INSPECTOR_TABS: ReadonlyArray<SegmentedOption<InspectorTabId>> = [
  { value: "regime", label: "概览" },
  { value: "financials", label: "财务" },
  { value: "ai", label: "AI" },
  { value: "plan", label: "计划" },
];

const OBJECTIVE_RULE_OPTIONS: ReadonlyArray<{ value: ObjectiveRuleType; label: string }> = [
  { value: "PRICE_BELOW", label: "收盘跌破止损位" },
  { value: "PRICE_ABOVE", label: "收盘高于失效位" },
  { value: "EMA_LOSS", label: "跌破 Wilder EMA20" },
  { value: "STRUCTURE_BREAK", label: "市场结构破坏" },
  { value: "REGIME_SHIFT", label: "市场体制切换" },
  { value: "GROSS_MARGIN_BELOW", label: "毛利率跌破阈值" },
  { value: "EVENT_RISK", label: "重大事件风险" },
];

const PLANS_STORAGE_KEY = "qp_trade_plans_v2";

function currencySymbolFor(currency: string | null | undefined, symbol: string): string {
  const c = (currency || "").toUpperCase();
  if (c === "CNY" || c === "RMB" || symbol.endsWith(".SH") || symbol.endsWith(".SZ")) return "¥";
  if (c === "HKD" || symbol.endsWith(".HK")) return "HK$";
  return "$";
}

function fmtPrice(val: number | null | undefined, cur: string): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  const abs = Math.abs(val);
  const s =
    abs >= 1000
      ? val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : val.toFixed(2);
  return `${cur}${s}`;
}

function fmtPct(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}%`;
}

function fmtUtcShort(iso: string | null | undefined): string {
  if (!iso) return "—";
  return `${iso.slice(0, 16).replace("T", " ")} UTC`;
}

function regimeTrendZh(trend: string | undefined): string {
  switch ((trend || "").toUpperCase()) {
    case "UPTREND":
      return "上升趋势";
    case "DOWNTREND":
      return "下行趋势";
    case "RANGE":
      return "区间震荡";
    case "INSUFFICIENT_WARMUP":
      return "预热样本不足";
    default:
      return "本地未同步";
  }
}

function regimeVolZh(vol: string | undefined): string {
  switch ((vol || "").toUpperCase()) {
    case "LOW_VOL":
      return "低波动";
    case "NORMAL_VOL":
      return "常态波动";
    case "HIGH_VOL":
      return "高波动";
    case "INSUFFICIENT_WARMUP":
      return "波动率预热期";
    default:
      return "波动率待计算";
  }
}

function regimeLabelBadgeZh(label: string | undefined): string {
  const code = String(label || "").toUpperCase();
  if (!code || code === "UNAVAILABLE") return "待同步";
  if (code === "INSUFFICIENT_WARMUP") return "预热期";
  const map: Record<string, string> = {
    UPTREND_LOW_VOL: "上行 · 低波",
    UPTREND_NORMAL_VOL: "上行 · 常态波",
    UPTREND_HIGH_VOL: "上行 · 高波",
    DOWNTREND_LOW_VOL: "下行 · 低波",
    DOWNTREND_NORMAL_VOL: "下行 · 常态波",
    DOWNTREND_HIGH_VOL: "下行 · 高波",
    RANGE_LOW_VOL: "震荡 · 低波",
    RANGE_NORMAL_VOL: "震荡 · 常态波",
    RANGE_HIGH_VOL: "震荡 · 高波",
  };
  return map[code] || label || "待同步";
}

function formatSmoothingLabel(method: string | undefined): string {
  const m = String(method || "wilder").trim().toLowerCase();
  if (m === "wilder") return "Wilder";
  if (m === "sma") return "SMA";
  if (m === "ema") return "EMA";
  return method || "Wilder";
}

function formatConditionLine(raw: string, currencySymbol: string): string {
  let out = raw;
  // Format prior_20_high (171.5000) -> 前20日高点 ($171.50)
  out = out.replace(
    /prior_20_high\s*\(([0-9]+(?:\.[0-9]+)?)\)/gi,
    (_m, num) => `前20日高点 (${currencySymbol}${Number(num).toFixed(2)})`,
  );
  // Format any remaining 3+ decimal prices in parentheses to 2 decimals with currency
  out = out.replace(
    /\(([0-9]+\.[0-9]{3,})\)/g,
    (_m, num) => `(${currencySymbol}${Number(num).toFixed(2)})`,
  );
  // Match RSI decimal precision (1 decimal) with chart HUD legend
  out = out.replace(
    /wilder_rsi14\s*=\s*([0-9]+(?:\.[0-9]+)?)/gi,
    (_m, num) => `Wilder RSI14 = ${Number(num).toFixed(1)}`,
  );
  out = out.replace(/wilder_rsi14/gi, "Wilder RSI14");
  out = out.replace(/\boutside\b/gi, "超出");
  out = out.replace(/\bin\s*\[/gi, "位于 [");
  out = out.replace(/atr14_pct/gi, "ATR14 波动率");
  out = out.replace(/<=/g, "≤").replace(/>=/g, "≥");
  return out;
}

function formatDataQualityEnumZh(kind: "tape" | "latency" | "orderflow", value: string | undefined): string {
  const code = String(value || "").toUpperCase();
  if (kind === "tape") {
    const map: Record<string, string> = {
      IEX: "IEX 局部盘口",
      IEX_PARTIAL: "IEX 局部盘口",
      SINGLE_EXCHANGE: "单交易所",
      PROXY: "公开代理源",
      OFFICIAL_FILING: "法定公告源",
      DELAYED_CONSOLIDATED: "延迟汇总行情",
      SIP: "全市场 SIP",
      FULL_US_SIP: "全市场 SIP",
    };
    return map[code] || value || "IEX 局部盘口";
  }
  if (kind === "latency") {
    const map: Record<string, string> = {
      EOD: "收盘日频",
      DELAYED_15M: "延迟 15 分钟",
      REALTIME_IEX: "IEX 实时",
      REALTIME_EXCHANGE: "实时逐笔",
      REALTIME_SIP_OR_EXCHANGE: "实时逐笔",
    };
    return map[code] || value || "延迟 15 分钟";
  }
  const map: Record<string, string> = {
    BAR_PROXY: "K 线代理估算",
    L1_TRADES: "L1 逐笔成交",
    SINGLE_EXCHANGE_TRADES: "L1 逐笔成交",
    L2_MBP10: "L2 十档深度",
    L3_MBO: "L3 逐笔委托",
    NONE: "无订单流",
  };
  return map[code] || value || "K 线代理估算";
}

function formatHypDirectionZh(dir: string): string {
  const d = String(dir || "").toUpperCase();
  if (d === "BULL" || d === "LONG") return "看多";
  if (d === "BEAR" || d === "SHORT") return "看空";
  return "观察";
}

function formatHypStatusZh(status: string): string {
  const s = String(status || "").toUpperCase();
  if (s === "ACTIVE") return "追踪中";
  if (s === "WARNING") return "预警";
  if (s === "INVALIDATED") return "已证伪";
  if (s === "REALIZED") return "已兑现";
  if (s === "CLOSED_POSTMORTEM") return "已复盘";
  return status || "归档";
}

function resonanceBiasMeta(cell: V2ResonanceCell | undefined): { label: string; toneClass: string } {
  if (!cell || !cell.available) {
    return { label: "未同步", toneClass: "txt-muted" };
  }
  switch ((cell.bias || "").toUpperCase()) {
    case "BULLISH":
      return { label: "偏多", toneClass: "txt-up" };
    case "BEARISH":
      return { label: "偏空", toneClass: "txt-down" };
    case "WARMUP":
      return { label: "预热", toneClass: "txt-muted" };
    default:
      return { label: "中性", toneClass: "txt-secondary" };
  }
}

interface SecMetricSpec {
  readonly key: string;
  readonly label: string;
  readonly format: (val: number, cur: string) => string;
  readonly formula: string;
}

function formatBillions(v: number, cur: string): string {
  const abs = Math.abs(v);
  if (abs >= 1e9) return `${cur}${(v / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${cur}${(v / 1e6).toFixed(1)}M`;
  return `${cur}${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

function formatRatioPct(v: number): string {
  const pct = Math.abs(v) <= 2.5 ? v * 100 : v;
  return `${pct.toFixed(2)}%`;
}

const SEC_METRIC_SPECS: ReadonlyArray<SecMetricSpec> = [
  {
    key: "total_revenue",
    label: "营业总收入",
    format: formatBillions,
    formula: "SEC XBRL Revenues / RevenueFromContractWithCustomer（按公告披露时点 PIT 归档）",
  },
  {
    key: "revenue_growth_yoy", // ui-copy-ok
    label: "营收同比增速",
    format: (v) => formatRatioPct(v),
    formula: "(当期营收 - 去年同期营收) / |去年同期营收|，仅取截至回放截点前已披露财报",
  },
  {
    key: "gross_margin",
    label: "毛利率",
    format: (v) => formatRatioPct(v),
    formula: "GrossProfit / TotalRevenue（法定财报原始口径）",
  },
  {
    key: "operating_margin",
    label: "营业利润率",
    format: (v) => formatRatioPct(v),
    formula: "OperatingIncomeLoss / TotalRevenue",
  },
  {
    key: "net_income",
    label: "净利润",
    format: formatBillions,
    formula: "NetIncomeLoss（GAAP 归母净利润）",
  },
  {
    key: "operating_cash_flow",
    label: "经营性现金流",
    format: formatBillions,
    formula: "NetCashProvidedByUsedInOperatingActivities",
  },
  {
    key: "free_cash_flow",
    label: "自由现金流 (FCF)",
    format: formatBillions,
    formula: "经营性现金流 - 资本开支 (CapEx)",
  },
  {
    key: "roe",
    label: "净资产收益率 (ROE)",
    format: (v) => formatRatioPct(v),
    formula: "TTM NetIncome / StockholdersEquity",
  },
  {
    key: "roic",
    label: "投入资本回报率 (ROIC)",
    format: (v) => formatRatioPct(v),
    formula: "NOPAT / InvestedCapital",
  },
  {
    key: "pe_ttm",
    label: "滚动市盈率 (P/E TTM)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "收盘市值 / 过去四季度累计归母净利润",
  },
  {
    key: "ev_ebitda",
    label: "企业价值倍数 (EV/EBITDA)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "EnterpriseValue / EBITDA (TTM)",
  },
  {
    key: "debt_to_equity",
    label: "负债权益比 (D/E)",
    format: (v) => `${v.toFixed(2)}×`,
    formula: "TotalDebt / StockholdersEquity",
  },
];

function loadSavedPlans(): Record<string, TradePlanDraft> {
  if (typeof window === "undefined" || !window.localStorage) return {};
  try {
    const raw = window.localStorage.getItem(PLANS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as Record<string, TradePlanDraft>) : {};
  } catch {
    return {};
  }
}

function savePlanToStorage(symbol: string, plan: TradePlanDraft): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    const prev = loadSavedPlans();
    prev[symbol] = plan;
    window.localStorage.setItem(PLANS_STORAGE_KEY, JSON.stringify(prev));
  } catch {
    // Ignore storage quota errors
  }
}

// ============================================================================
// Origin-Aware Floating Popover (anchored to trigger via transform-origin)
// ============================================================================

const OriginAwarePopover: React.FC<{
  readonly open: boolean;
  readonly anchorEl: HTMLElement | null;
  readonly ariaLabel: string;
  readonly onClose: () => void;
  readonly children: React.ReactNode;
}> = ({ open, anchorEl, ariaLabel, onClose, children }) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [rendered, setRendered] = useState(open);
  const [visible, setVisible] = useState(false);
  const [coords, setCoords] = useState<{ left: number; top: number; origin: string }>({
    left: 20,
    top: 100,
    origin: "top left",
  });

  useEffect(() => {
    if (open) {
      setRendered(true);
      const raf = requestAnimationFrame(() => setVisible(true));
      return () => cancelAnimationFrame(raf);
    }
    setVisible(false);
    const timer = setTimeout(() => setRendered(false), 145);
    return () => clearTimeout(timer);
  }, [open]);

  useLayoutEffect(() => {
    if (!rendered || !anchorEl || !hostRef.current) return;
    const place = () => {
      const tr = anchorEl.getBoundingClientRect();
      const pr = hostRef.current?.getBoundingClientRect();
      if (!pr) return;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const margin = 12;

      let left = tr.left + tr.width / 2 - pr.width / 2;
      left = Math.max(margin, Math.min(vw - pr.width - margin, left));

      let top = tr.bottom + 8;
      let flipped = false;
      if (top + pr.height > vh - margin && tr.top - pr.height - 8 > margin) {
        top = tr.top - pr.height - 8;
        flipped = true;
      }

      const originX = Math.max(14, Math.min(pr.width - 14, tr.left + tr.width / 2 - left));
      const originY = flipped ? pr.height : 0;

      setCoords({
        left: Math.round(left),
        top: Math.round(top),
        origin: `${Math.round(originX)}px ${Math.round(originY)}px`,
      });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [rendered, anchorEl, children]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (hostRef.current?.contains(target)) return;
      if (anchorEl?.contains(target)) return;
      onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, anchorEl, onClose]);

  if (!rendered) return null;

  return (
    <div
      ref={hostRef}
      role="dialog"
      aria-modal="false"
      aria-label={ariaLabel}
      className={`popover-host ${visible ? "is-open" : "is-closing"}`}
      style={{
        left: `${coords.left}px`,
        top: `${coords.top}px`,
        transformOrigin: coords.origin,
      }}
    >
      {children}
    </div>
  );
};

// ============================================================================
// Main Focus Terminal Component (ResearchPage)
// ============================================================================

export const ResearchPage: React.FC = () => {
  const queryClient = useQueryClient();
  const { route, openSymbol, openWorkspace, replace } = useRouter();
  const replay = useReplayBarrier();
  const {
    theme,
    marketColors,
    offlineMode,
    watchlistCollapsed,
    toggleWatchlist,
    inspectorCollapsed,
    toggleInspector,
    researchFullscreen,
    toggleResearchFullscreen,
    openTabs,
    closedTabsStack,
    closeResearchTab,
    reopenLastClosedTab,
    reorderTabs,
    togglePinTab,
    setTaskSheetOpen,
    showToast,
  } = useWorkbench();

  const symbol = route.symbol || replay.activeSymbol || "NVDA";
  const primaryTf: ResearchTimeframe = replay.splitMode ? "1d" : replay.activeTimeframe;

  // Layout & splitter refs/state
  const layoutRef = useRef<HTMLDivElement | null>(null);
  const watchlistElRef = useRef<HTMLElement | null>(null);
  const inspectorElRef = useRef<HTMLElement | null>(null);
  const [watchlistW, setWatchlistW] = useState<number>(228);
  const [inspectorW, setInspectorW] = useState<number>(288);
  const [draggingSide, setDraggingSide] = useState<"watchlist" | "inspector" | null>(null);

  // Watchlist search & Resonance strip & Inspector tabs
  const [wlFilter, setWlFilter] = useState("");
  const [resonanceExpanded, setResonanceExpanded] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<InspectorTabId>("regime");
  const [openFinKeys, setOpenFinKeys] = useState<Set<string>>(() => new Set());
  const [activeQaIdx, setActiveQaIdx] = useState<number | null>(null);

  // Popover state (origin-aware Data Quality & SEC Evidence citations)
  const [dataQualityOpen, setDataQualityOpen] = useState(false);
  const dataQualityBtnRef = useRef<HTMLButtonElement | null>(null);
  const [activeEvidencePop, setActiveEvidencePop] = useState<{
    ref: V2EvidenceRef;
    anchor: HTMLElement;
  } | null>(null);

  // Trade Plan & Hypothesis form state
  const [planDraft, setPlanDraft] = useState<TradePlanDraft>({
    entry: 0,
    stop: 0,
    target: 0,
    riskBudget: 500,
    accountEquity: 100_000,
  });
  const [thesisText, setThesisText] = useState("");
  const [ruleType, setRuleType] = useState<ObjectiveRuleType>("PRICE_BELOW");
  const [horizonDays, setHorizonDays] = useState<number>(30);
  const [activePlanPickRole, setActivePlanPickRole] = useState<PlanPickRole | null>(null);

  // Research symbol tab drag-and-drop transient state
  const [draggingTabSym, setDraggingTabSym] = useState<string | null>(null);
  const [dragOverTabSym, setDragOverTabSym] = useState<string | null>(null);

  // Bar Replay Autoplay state (strictly drives ReplayBarrierContext.setReplayCutoffUtc)
  const [replayPlaying, setReplayPlaying] = useState<boolean>(false);
  const [replaySpeed, setReplaySpeed] = useState<ReplayPlaybackSpeed>(1);

  // Sync URL query params (`rightTab`, `split`, `replay`, `entry`/`stop`/`target`) on route navigation
  const handledReplayQueryRef = useRef<string>("");
  const lastSeededSymRef = useRef<string>("");
  useEffect(() => {
    const rt = (route.query.rightTab || route.query.dockTab || "").toLowerCase();
    const deepPlan = parsePlanQueryParams(route.query);
    if (rt === "plan") setInspectorTab("plan");
    else if (rt === "financials" || rt === "sec") setInspectorTab("financials");
    else if (rt === "ai") setInspectorTab("ai");
    else if (rt === "regime" || rt === "strategy" || rt === "overview") setInspectorTab("regime");
    else if (deepPlan) setInspectorTab("plan");

    if (route.query.split === "true" || route.query.split === "1") {
      replay.setSplitMode(true);
    }

    const querySig = `${route.canonicalPath}${route.search}`;
    if (handledReplayQueryRef.current === querySig) return;
    handledReplayQueryRef.current = querySig;

    const parsed = parseReplayQueryParam(route.query);
    if (parsed.action === "set_cutoff" && parsed.cutoffUtc) {
      replay.setReplayCutoffUtc(parsed.cutoffUtc, true);
    } else if (parsed.action === "enter_default") {
      replay.enterReplay(null, true);
    } else if (parsed.action === "toggle") {
      replay.toggleReplay();
      replace(route.canonicalPath);
    }

    // Apply deep-linked Entry / SL / TP plan levels only when Replay Barrier is inactive
    if (deepPlan && parsed.action === "none" && !replay.replayActive) {
      setPlanDraft((prev) => ({
        ...prev,
        entry: deepPlan.entry,
        stop: deepPlan.stop,
        target: deepPlan.target,
      }));
      lastSeededSymRef.current = symbol;
    }
  }, [route.canonicalPath, route.search, route.query, replay, replace, symbol]);

  // Real API 1: Un-sliced timeline for Replay scrubber bounds (never leaks to chart/inspector when replaying!)
  const timelineQuery = useQuery({
    queryKey: ["v2-research-timeline", symbol, primaryTf],
    queryFn: ({ signal }) =>
      fetchSecurityResearch(symbol, { tf: primaryTf, split: false, replay_cutoff_utc: null }, signal),
    staleTime: 60_000,
    retry: false,
  });

  const timelineBars = useMemo(
    () => timelineQuery.data?.data?.bars ?? [],
    [timelineQuery.data?.data?.bars],
  );

  const timelineTimestamps = useMemo(() => {
    const out: string[] = [];
    for (const bar of timelineBars) {
      const ts = extractBarAvailableAtUtc(bar);
      if (ts) out.push(ts);
    }
    return out;
  }, [timelineBars]);

  // If user enters Replay mode without an explicit cutoff, land ~16 bars before latest bar
  useEffect(() => {
    if (!replay.replayActive || replay.replayCutoffUtc || timelineTimestamps.length === 0) return;
    const minIdx = timelineTimestamps.length > 25 ? 20 : 0;
    const defaultIdx = Math.max(minIdx, timelineTimestamps.length - 16);
    const chosen = timelineTimestamps[defaultIdx] ?? timelineTimestamps[timelineTimestamps.length - 1];
    if (chosen) {
      replay.setReplayCutoffUtc(chosen, true);
    }
  }, [replay.replayActive, replay.replayCutoffUtc, timelineTimestamps, replay.setReplayCutoffUtc]);

  const activeReplayCutoff = replay.replayActive ? replay.replayCutoffUtc : null;

  // Real API 2: Active Security Research payload (causal replay barrier enforced server-side AND client-side!)
  const researchQuery = useQuery({
    queryKey: ["v2-research", symbol, primaryTf, replay.splitMode, activeReplayCutoff ?? "LIVE"],
    queryFn: ({ signal }) =>
      fetchSecurityResearch(
        symbol,
        {
          tf: primaryTf,
          split: replay.splitMode,
          replay_cutoff_utc: activeReplayCutoff,
        },
        signal,
      ),
    staleTime: 15_000,
    retry: false,
  });

  // Real API 3: Local Watchlist & Sector Peer Comps
  const discoveryQuery = useQuery({
    queryKey: ["v2-market-discovery-watchlist"],
    queryFn: ({ signal }) => fetchMarketDiscovery({ market: "ALL" }, signal),
    staleTime: 45_000,
    retry: false,
  });

  // Real API 4: Immutable Hypotheses for this symbol
  const hypothesesQuery = useQuery({
    queryKey: ["v2-hypotheses", symbol],
    queryFn: ({ signal }) => fetchHypotheses(symbol, signal),
    staleTime: 15_000,
    retry: false,
  });

  // Real API 5: Local AI Privacy Guard status (when viewing AI tab outside replay)
  const aiPrivacyQuery = useQuery({
    queryKey: ["v2-ai-privacy-status"],
    queryFn: ({ signal }) => fetchAiPrivacyStatus(signal),
    enabled: inspectorTab === "ai" && !replay.replayActive,
    staleTime: 60_000,
    retry: false,
  });

  const research: V2SecurityResearchResponse | undefined = researchQuery.data?.data;
  const currencySymbol = currencySymbolFor(research?.currency, symbol);

  // Sync keyboard `qp:replay-step` events from AppShell (ArrowLeft / ArrowRight)
  useEffect(() => {
    const onReplayStep = (evt: Event) => {
      const detail = (evt as CustomEvent<{ delta?: -1 | 1 }>).detail;
      if (!replay.replayActive || !timelineTimestamps.length) return;
      const delta: -1 | 1 = detail?.delta === -1 ? -1 : 1;
      replay.stepReplay(delta, timelineTimestamps);
    };
    window.addEventListener("qp:replay-step", onReplayStep);
    return () => window.removeEventListener("qp:replay-step", onReplayStep);
  }, [replay, timelineTimestamps]);

  // Seed or restore trade plan defaults when symbol or latest close changes (never seed during Replay)
  useEffect(() => {
    if (replay.replayActive || activeReplayCutoff) return;
    const bars = research?.bars ?? [];
    const lastBar = bars.length ? bars[bars.length - 1] : null;
    if (!lastBar || typeof lastBar.close !== "number") return;
    if (lastSeededSymRef.current === symbol) return;

    const saved = loadSavedPlans()[symbol];
    if (saved && saved.entry > 0) {
      setPlanDraft(saved);
      lastSeededSymRef.current = symbol;
      return;
    }

    const px = lastBar.close;
    const atr = research?.indicators?.latest?.atr14;
    const stopDist = typeof atr === "number" && atr > 0 ? atr * 1.5 : px * 0.05;
    const targetDist = typeof atr === "number" && atr > 0 ? atr * 3.0 : px * 0.1;
    setPlanDraft({
      entry: Number(px.toFixed(2)),
      stop: Number(Math.max(0.01, px - stopDist).toFixed(2)),
      target: Number((px + targetDist).toFixed(2)),
      riskBudget: 500,
      accountEquity: 100_000,
    });
    lastSeededSymRef.current = symbol;
  }, [symbol, research?.bars, research?.indicators?.latest?.atr14, replay.replayActive, activeReplayCutoff]);

  // Reset per-symbol transient UI state on symbol change
  useEffect(() => {
    setActiveQaIdx(null);
    setActiveEvidencePop(null);
    setThesisText("");
    setActivePlanPickRole(null);
    setReplayPlaying(false);
  }, [symbol]);

  // Auto-pause Bar Replay when exiting Replay Mode or switching timeframe
  useEffect(() => {
    if (!replay.replayActive) {
      setReplayPlaying(false);
    }
  }, [replay.replayActive, primaryTf]);

  // Strictly cancel plan level picking when entering Replay Mode or leaving Plan tab
  useEffect(() => {
    if (replay.replayActive || Boolean(activeReplayCutoff) || inspectorTab !== "plan") {
      setActivePlanPickRole(null);
    }
  }, [replay.replayActive, activeReplayCutoff, inspectorTab]);

  // Pressing Esc cancels active plan level picking cleanly without exiting fullscreen
  useEffect(() => {
    if (!activePlanPickRole) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setActivePlanPickRole(null);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [activePlanPickRole]);

  // Mutations: Backfill & Create Immutable Hypothesis
  const backfillMutation = useMutation({
    mutationFn: enqueueBackfill,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["v2-jobs-badge"] });
      setTaskSheetOpen(true);
      showToast(
        res.data.network_deferred
          ? `离线模式下已挂起 ${symbol} (${res.data.timeframe}) 补齐任务`
          : `已排队补齐 ${symbol} (${res.data.timeframe}) 本地行情`,
        res.data.network_deferred ? "warn" : "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`提交补齐失败：${err.message}`, "warn");
      setTaskSheetOpen(true);
    },
  });

  const hypothesisMutation = useMutation({
    mutationFn: createHypothesis,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-hypotheses", symbol] });
      setThesisText("");
      showToast(
        `已冻结写入不可变假设 #${res.data.frozen_judgment_hash.slice(0, 8)}`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`保存投资假设失败：${err.message}`, "warn");
    },
  });

  // Enforce >= 58% of layout width AND >= 56% of viewport width when window resizes or panes toggle
  const syncClampedWidths = useCallback(() => {
    const layoutW = layoutRef.current?.getBoundingClientRect().width ?? 0;
    if (layoutW < 900) return;
    const clamped = clampPaneWidths({
      containerWidth: layoutW,
      viewportWidth: typeof window !== "undefined" ? window.innerWidth : layoutW,
      watchlistWidth: watchlistW,
      inspectorWidth: inspectorW,
      watchlistCollapsed,
      inspectorCollapsed,
      minCenterRatio: 0.58,
    });
    if (clamped.watchlistWidth !== watchlistW) setWatchlistW(clamped.watchlistWidth);
    if (clamped.inspectorWidth !== inspectorW) setInspectorW(clamped.inspectorWidth);
  }, [watchlistW, inspectorW, watchlistCollapsed, inspectorCollapsed]);

  useLayoutEffect(() => {
    syncClampedWidths();
    window.addEventListener("resize", syncClampedWidths);
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined" && layoutRef.current) {
      ro = new ResizeObserver(() => syncClampedWidths());
      ro.observe(layoutRef.current);
    }
    return () => {
      window.removeEventListener("resize", syncClampedWidths);
      ro?.disconnect();
    };
  }, [syncClampedWidths]);

  // True 1:1 Pointer Capture Splitter handler with Apple rubberband(overshoot, 180, 0.55)
  const startSplitterDrag = useCallback(
    (side: "watchlist" | "inspector") => (e: React.PointerEvent<HTMLDivElement>) => {
      const handle = e.currentTarget;
      const panel = side === "watchlist" ? watchlistElRef.current : inspectorElRef.current;
      const layoutEl = layoutRef.current;
      if (!panel || !layoutEl) return;

      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      setDraggingSide(side);

      const startX = e.clientX;
      const startW = panel.getBoundingClientRect().width;
      const containerW = layoutEl.getBoundingClientRect().width;
      const minW = side === "watchlist" ? 184 : 248;
      const hardMax = side === "watchlist" ? 300 : 380;
      const otherActiveW =
        side === "watchlist"
          ? inspectorCollapsed
            ? 0
            : inspectorW
          : watchlistCollapsed
            ? 0
            : watchlistW;
      const minCenterPx = Math.max(
        Math.ceil(containerW * 0.58),
        typeof window !== "undefined" ? Math.ceil(window.innerWidth * 0.56) : 0,
      );
      const maxAllowedByCenter = Math.floor(containerW - minCenterPx - 4 - otherActiveW);
      const maxW = Math.max(minW, Math.min(hardMax, maxAllowedByCenter));

      panel.style.transition = "none";
      let latestClamped = Math.round(startW);

      const onMove = (ev: PointerEvent) => {
        const dx = ev.clientX - startX;
        const rawW = side === "watchlist" ? startW + dx : startW - dx;

        if (rawW < minW) {
          const damped = rubberband(rawW - minW, 180, 0.55);
          latestClamped = minW;
          panel.style.width = `${minW}px`;
          panel.style.flexBasis = `${minW}px`;
          panel.style.transform = `translateX(${(side === "watchlist" ? damped : -damped) * 0.45}px)`;
        } else if (rawW > maxW) {
          const damped = rubberband(rawW - maxW, 180, 0.55);
          latestClamped = maxW;
          panel.style.width = `${maxW}px`;
          panel.style.flexBasis = `${maxW}px`;
          panel.style.transform = `translateX(${(side === "watchlist" ? damped : -damped) * 0.45}px)`;
        } else {
          latestClamped = Math.round(rawW);
          panel.style.width = `${latestClamped}px`;
          panel.style.flexBasis = `${latestClamped}px`;
          panel.style.transform = "translateX(0px)";
        }
      };

      const onEnd = (ev: PointerEvent) => {
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onEnd);
        handle.removeEventListener("pointercancel", onEnd);
        try {
          handle.releasePointerCapture(ev.pointerId);
        } catch {
          // Ignore if already released
        }
        setDraggingSide(null);
        panel.style.transition = "transform 260ms var(--ease-out)";
        panel.style.transform = "translateX(0px)";
        if (side === "watchlist") setWatchlistW(latestClamped);
        else setInspectorW(latestClamped);
        window.setTimeout(() => {
          panel.style.transition = "";
        }, 270);
      };

      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onEnd);
      handle.addEventListener("pointercancel", onEnd);
    },
    [inspectorCollapsed, inspectorW, watchlistCollapsed, watchlistW],
  );

  // Derived Watchlist & Peer Comps from real `fetchMarketDiscovery`
  const allInstruments = useMemo(
    () => discoveryQuery.data?.data?.instruments ?? [],
    [discoveryQuery.data?.data?.instruments],
  );

  const sortedWatchlist = useMemo(() => {
    const q = wlFilter.trim().toLowerCase();
    const list = allInstruments.filter((item) => {
      if (!q) return true;
      return (
        item.symbol.toLowerCase().includes(q) ||
        item.name_zh.toLowerCase().includes(q) ||
        item.name.toLowerCase().includes(q)
      );
    });
    return list.slice().sort((a, b) => {
      if (a.symbol === symbol) return -1;
      if (b.symbol === symbol) return 1;
      const aHas = a.bars_count > 0 ? 1 : 0;
      const bHas = b.bars_count > 0 ? 1 : 0;
      if (aHas !== bHas) return bHas - aHas;
      return b.bars_count - a.bars_count;
    });
  }, [allInstruments, wlFilter, symbol]);

  const currentInstrumentMeta = useMemo(
    () => allInstruments.find((it) => it.symbol === symbol) ?? null,
    [allInstruments, symbol],
  );

  const peerComps = useMemo(() => {
    if (!allInstruments.length) return [] as V2DiscoveryInstrumentItem[];
    const targetSector =
      (research?.sec_fundamentals?.metrics?.sector as string | undefined) ||
      currentInstrumentMeta?.sector ||
      "";
    const sameSector = targetSector
      ? allInstruments.filter((it) => it.sector === targetSector && it.price !== null)
      : [];
    const pool = sameSector.length >= 2 ? sameSector : allInstruments.filter((it) => it.price !== null);
    return pool.slice(0, 6);
  }, [allInstruments, currentInstrumentMeta?.sector, research?.sec_fundamentals?.metrics?.sector]);

  // Latest causal price & delta from active (replay-sliced) bars
  const activeBars = research?.bars ?? [];
  const latestBar = activeBars.length > 0 ? activeBars[activeBars.length - 1] : null;
  const prevBar = activeBars.length > 1 ? activeBars[activeBars.length - 2] : null;
  const displayPrice = latestBar ? latestBar.close : (currentInstrumentMeta?.price ?? null);
  const displayChgPct =
    latestBar && prevBar && prevBar.close > 0
      ? ((latestBar.close - prevBar.close) / prevBar.close) * 100
      : replay.replayActive
        ? null
        : (currentInstrumentMeta?.change_pct ?? null);

  // Replay slider current index
  const minReplayIdx = timelineTimestamps.length > 25 ? 20 : 0;
  const replayIndex = useMemo(() => {
    if (!timelineTimestamps.length) return 0;
    if (!replay.replayCutoffUtc) return timelineTimestamps.length - 1;
    const exact = timelineTimestamps.indexOf(replay.replayCutoffUtc);
    if (exact >= 0) return exact;
    const nextIdx = timelineTimestamps.findIndex((ts) => ts > replay.replayCutoffUtc!);
    if (nextIdx === -1) return timelineTimestamps.length - 1;
    return Math.max(minReplayIdx, nextIdx - 1);
  }, [timelineTimestamps, replay.replayCutoffUtc, minReplayIdx]);

  // Historical causal anchors from real bars (visible up to cutoff in Replay Mode)
  const historicalAnchors = useMemo(
    () => deriveHistoricalAnchors(activeBars, research?.indicators?.series?.rsi14, 5),
    [activeBars, research?.indicators?.series?.rsi14],
  );

  // Live plan metrics + chart price lines (NEVER leak future live trade plan lines during Replay!)
  const planMetrics = useMemo(() => computePlanMetrics(planDraft), [planDraft]);
  const chartPriceLevels = useMemo<ChartPriceLevels>(
    () =>
      replay.replayActive || Boolean(activeReplayCutoff)
        ? {}
        : {
            entry: planDraft.entry > 0 ? planDraft.entry : null,
            stop: planDraft.stop > 0 ? planDraft.stop : null,
            target: planDraft.target > 0 ? planDraft.target : null,
          },
    [planDraft.entry, planDraft.stop, planDraft.target, replay.replayActive, activeReplayCutoff],
  );

  const replayMaxIdx = Math.max(minReplayIdx, timelineTimestamps.length - 1);
  const clampedReplayIdx = Math.max(minReplayIdx, Math.min(replayIndex, replayMaxIdx));
  const replaySliderPct =
    replayMaxIdx > minReplayIdx
      ? `${(((clampedReplayIdx - minReplayIdx) / (replayMaxIdx - minReplayIdx)) * 100).toFixed(1)}%`
      : "100%";

  // Causal Bar Replay Autoplay timer — strictly advances replayCutoffUtc through ReplayBarrierContext
  useEffect(() => {
    if (!replay.replayActive || !replayPlaying || timelineTimestamps.length <= 1) return;
    if (clampedReplayIdx >= replayMaxIdx) {
      setReplayPlaying(false);
      return;
    }
    const tickMs = computeReplayTickIntervalMs(replaySpeed);
    const timer = window.setTimeout(() => {
      const nextIdx = clampedReplayIdx + 1;
      const nextTs = timelineTimestamps[nextIdx];
      if (nextTs) {
        replay.setReplayCutoffUtc(nextTs, true);
      }
      if (nextIdx >= replayMaxIdx) {
        setReplayPlaying(false);
      }
    }, tickMs);
    return () => window.clearTimeout(timer);
  }, [
    replay.replayActive,
    replayPlaying,
    replaySpeed,
    clampedReplayIdx,
    replayMaxIdx,
    timelineTimestamps,
    replay.setReplayCutoffUtc,
  ]);

  const handleToggleReplayPlay = useCallback(() => {
    if (!replay.replayActive || timelineTimestamps.length <= 1) return;
    if (replayPlaying) {
      setReplayPlaying(false);
      return;
    }
    // If already at the final bar, rewind ~16 bars before starting playback
    if (clampedReplayIdx >= replayMaxIdx) {
      const startIdx = Math.max(minReplayIdx, replayMaxIdx - 16);
      const startTs = timelineTimestamps[startIdx];
      if (startTs) replay.setReplayCutoffUtc(startTs, true);
    }
    setReplayPlaying(true);
  }, [
    replay.replayActive,
    replayPlaying,
    clampedReplayIdx,
    replayMaxIdx,
    minReplayIdx,
    timelineTimestamps,
    replay.setReplayCutoffUtc,
  ]);

  const handleRequestBackfill = useCallback(
    (tf: string) => {
      backfillMutation.mutate({
        symbols: [symbol],
        timeframe: tf,
        mode: "incremental",
        offline_mode: offlineMode,
      });
    },
    [backfillMutation, symbol, offlineMode],
  );

  const planLockedByReplay = replay.replayActive || Boolean(activeReplayCutoff);

  const handlePickPlanLevel = useCallback(
    (role: PlanPickRole, price: number) => {
      if (planLockedByReplay) return;
      if (!Number.isFinite(price) || price <= 0) return;
      const rounded = Number(price.toFixed(2));
      setPlanDraft((prev) => ({ ...prev, [role]: rounded }));
      setActivePlanPickRole(null);
      const label = role === "entry" ? "入场价" : role === "stop" ? "止损位" : "目标位";
      showToast(`已从主图点选${label}：${fmtPrice(rounded, currencySymbol)}`, "positive");
    },
    [planLockedByReplay, currencySymbol, showToast],
  );

  const handleDetachSubWindow = useCallback(() => {
    const bridge = typeof window !== "undefined" ? window.quantpilotDesktop : undefined;
    const replayParam = activeReplayCutoff
      ? `&replay_cutoff_utc=${encodeURIComponent(activeReplayCutoff)}`
      : "";
    const detachedUrl = `/stock/${encodeURIComponent(symbol)}?detached=1&tf=${encodeURIComponent(primaryTf)}${replayParam}`;

    if (typeof bridge?.openSubWindow === "function") {
      Promise.resolve(
        bridge.openSubWindow({
          symbol,
          tf: primaryTf,
          route: detachedUrl,
          replayCutoffUtc: activeReplayCutoff,
        }),
      )
        .then(() => showToast(`已在独立副窗打开 ${symbol} (${primaryTf})`, "positive"))
        .catch(() => showToast("打开独立副窗失败，请检查桌面副窗上限", "warn"));
      return;
    }

    if (typeof bridge?.openSecondaryChartWindow === "function") {
      Promise.resolve(bridge.openSecondaryChartWindow(symbol, primaryTf))
        .then(() => showToast(`已在独立副窗打开 ${symbol} (${primaryTf})`, "positive"))
        .catch(() => showToast("打开独立副窗失败，请检查桌面副窗上限", "warn"));
      return;
    }

    if (typeof window !== "undefined" && typeof window.open === "function") {
      const popup = window.open(
        detachedUrl,
        `qp_sub_${symbol}_${Date.now()}`,
        "popup=yes,width=1180,height=760",
      );
      if (popup) {
        showToast(`已打开 ${symbol} 独立副窗（跨窗同步十字光标与回放锁）`, "positive");
      } else {
        showToast("浏览器拦截了独立副窗弹出，请允许弹窗后重试", "warn");
      }
    }
  }, [activeReplayCutoff, primaryTf, showToast, symbol]);

  const handleReopenClosedTab = useCallback(() => {
    const reopened = reopenLastClosedTab();
    if (reopened) {
      showToast(`已恢复研究标签 ${reopened} (⌘⇧T)`, "positive");
    }
  }, [reopenLastClosedTab, showToast]);

  const handleSavePlan = useCallback(() => {
    if (planLockedByReplay) {
      showToast("防前视回放模式下禁止编辑交易计划价位", "warn");
      return;
    }
    if (!(planDraft.entry > 0 && planDraft.stop > 0 && planDraft.target > 0)) {
      showToast("请填写有效的入场价、止损位与目标位", "warn");
      return;
    }
    savePlanToStorage(symbol, planDraft);
    showToast(`已保存 ${symbol} 结构化交易计划 (${planMetrics.rMultiple.toFixed(2)}R)`, "positive");
  }, [planDraft, planLockedByReplay, planMetrics.rMultiple, showToast, symbol]);

  const handleFreezeJudgment = useCallback(() => {
    const anchor = displayPrice ?? planDraft.entry;
    if (!anchor || anchor <= 0) {
      showToast("当前标的尚无已收盘锚定价，无法冻结判断", "warn");
      return;
    }
    const direction = planDraft.target >= planDraft.entry ? "BULL" : "BEAR";
    const stopVal = planDraft.stop > 0 ? planDraft.stop : Number((anchor * 0.95).toFixed(2));
    const autoThesis =
      thesisText.trim() ||
      `${symbol} 截至 ${latestBar?.date || "最新收盘"} 方向判断（${direction === "BULL" ? "看多" : "看空"}）：入场 ${fmtPrice(planDraft.entry || anchor, currencySymbol)}，止损 ${fmtPrice(stopVal, currencySymbol)}，目标 ${fmtPrice(planDraft.target || anchor * 1.1, currencySymbol)}，客观体制 ${research?.regime?.label || "待确认"}。`;

    hypothesisMutation.mutate({
      symbol,
      direction,
      thesis_text: autoThesis,
      book_type: "RESEARCH_ONLY",
      horizon_days: horizonDays,
      anchor_price: Number(anchor.toFixed(4)),
      invalidation_rules: [
        buildObjectiveInvalidationRule(direction === "BULL" ? "PRICE_BELOW" : "PRICE_ABOVE", {
          stop: stopVal,
          timeframe: primaryTf,
        }),
      ],
    });
  }, [
    currencySymbol,
    displayPrice,
    horizonDays,
    hypothesisMutation,
    latestBar?.date,
    planDraft.entry,
    planDraft.stop,
    planDraft.target,
    primaryTf,
    research?.regime?.label,
    showToast,
    symbol,
    thesisText,
  ]);

  const handleRecordHypothesis = useCallback(() => {
    const anchor = displayPrice ?? planDraft.entry;
    const direction = planDraft.target >= planDraft.entry ? "BULL" : "BEAR";
    const stopVal = planDraft.stop > 0 ? planDraft.stop : (anchor ? anchor * 0.95 : 1);
    const cleanedThesis =
      thesisText.trim() ||
      `${symbol} 客观证据假设：基于 ${research?.regime?.label || "已收盘结构"}，计划入场 ${fmtPrice(planDraft.entry, currencySymbol)}，目标 ${fmtPrice(planDraft.target, currencySymbol)}。`;

    hypothesisMutation.mutate({
      symbol,
      direction,
      thesis_text: cleanedThesis,
      book_type: "RESEARCH_ONLY",
      horizon_days: horizonDays,
      anchor_price: anchor && anchor > 0 ? Number(anchor.toFixed(4)) : undefined,
      invalidation_rules: [
        buildObjectiveInvalidationRule(ruleType, {
          stop: stopVal,
          timeframe: primaryTf,
        }),
      ],
    });
  }, [
    currencySymbol,
    displayPrice,
    horizonDays,
    hypothesisMutation,
    planDraft.entry,
    planDraft.stop,
    planDraft.target,
    primaryTf,
    research?.regime?.label,
    ruleType,
    symbol,
    thesisText,
  ]);

  const resonanceOrder = ["1d", "4h", "1h", "15m"] as const;
  const evidenceRefs = research?.evidence_refs ?? [];
  const hypotheses = hypothesesQuery.data?.data?.items ?? [];

  // Build deterministic AI evidence Q&A presets strictly from real API data
  const deterministicQa = useMemo(() => {
    const ind = research?.indicators?.latest;
    const reg = research?.regime;
    const dq = research?.data_quality;
    const sec = research?.sec_fundamentals;
    return [
      {
        q: "当前客观市场体制与波动分位的依据是什么？",
        a: reg
          ? `截至 ${fmtUtcShort(reg.as_of_utc)}，基于 ${reg.bar_count} 根已收盘 ${primaryTf} K 线：趋势为「${regimeTrendZh(reg.trend)}」，波动率为「${regimeVolZh(reg.volatility)}」（ATR% = ${
              typeof reg.atr_pct === "number" ? `${(reg.atr_pct * 100).toFixed(2)}%` : "预热期空值"
            }，历史分位 ${typeof reg.atr_pct_percentile === "number" ? `${reg.atr_pct_percentile.toFixed(1)}%` : "—"}）。`
          : "本地尚无足够已收盘 K 线以确认市场体制。",
        refIdx: 0,
      },
      {
        q: "Wilder 技术指标是否存在预热期空值？",
        a: ind
          ? `EMA20 = ${fmtPrice(ind.ema20, currencySymbol)}，SMA60 = ${fmtPrice(ind.sma60, currencySymbol)}，Wilder RSI(14) = ${
              typeof ind.rsi14 === "number" ? ind.rsi14.toFixed(1) : "预热期空值"
            }，Wilder ATR(14) = ${fmtPrice(ind.atr14, currencySymbol)}。预热不足均诚实返回空值，绝不填充中性常量。`
          : "等待本地收盘数据加载。",
        refIdx: 1,
      },
      {
        q: "当前数据通道精度与 SEC PIT 边界如何？",
        a: dq
          ? `当前行情为 ${dq.active_tier_label}（${dq.source_id} · ${dq.volume_profile_disclosure}）；SEC 财报状态为 ${
              sec?.available ? `${sec.pit_status} (${sec.source_id || "SEC"})` : "本地未缓存或非美股法定财报"
            }。`
          : "数据源元数据加载中。",
        refIdx: 2,
      },
    ];
  }, [research, primaryTf, currencySymbol]);

  const toggleFinRow = (key: string) => {
    setOpenFinKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const lastClosedSym =
    closedTabsStack.length > 0 ? closedTabsStack[closedTabsStack.length - 1] : null;

  return (
    <section className="ws-view-research-active" aria-label="证券研究终端">
      {/* Desktop-Native Symbol Tabs Strip (26px compact, pin-leftmost, drag-reorder, ⌘⇧T reopen) */}
      <div className="research-tab-strip" role="toolbar" aria-label="已打开研究标的标签">
        <div className="research-tabs-list" role="list" aria-label="研究标的标签列表">
          {openTabs.map((tab) => {
            const isActive = tab.symbol === symbol;
            const isPinned = Boolean(tab.pinned);
            const isDragging = draggingTabSym === tab.symbol;
            const isDragOver = dragOverTabSym === tab.symbol && draggingTabSym !== tab.symbol;
            return (
              <div
                key={tab.symbol}
                role="listitem"
                draggable
                className={`research-tab ${isActive ? "is-active" : ""} ${isPinned ? "is-pinned" : ""} ${
                  isDragging ? "is-dragging" : ""
                } ${isDragOver ? "is-drag-over" : ""}`}
                onContextMenu={(e) => {
                  e.preventDefault();
                  togglePinTab(tab.symbol);
                  showToast(
                    isPinned
                      ? `已取消固定标签 ${tab.symbol}`
                      : `已固定标签 ${tab.symbol}（防 ⌘W 误关）`,
                    "neutral",
                  );
                }}
                onDragStart={(e) => {
                  setDraggingTabSym(tab.symbol);
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData("text/plain", tab.symbol);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  e.dataTransfer.dropEffect = "move";
                  if (dragOverTabSym !== tab.symbol) setDragOverTabSym(tab.symbol);
                }}
                onDragLeave={() => {
                  if (dragOverTabSym === tab.symbol) setDragOverTabSym(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const fromSym = e.dataTransfer.getData("text/plain") || draggingTabSym;
                  if (fromSym && fromSym !== tab.symbol) {
                    reorderTabs(fromSym, tab.symbol);
                  }
                  setDraggingTabSym(null);
                  setDragOverTabSym(null);
                }}
                onDragEnd={() => {
                  setDraggingTabSym(null);
                  setDragOverTabSym(null);
                }}
              >
                <button
                  type="button"
                  className={`research-tab-pin ${isPinned ? "is-pinned" : ""}`}
                  aria-label={isPinned ? `取消固定 ${tab.symbol}` : `固定 ${tab.symbol}`}
                  aria-pressed={isPinned}
                  title={isPinned ? "取消固定标签" : "固定标签（置左且防 ⌘W 误关）"}
                  onClick={() => {
                    togglePinTab(tab.symbol);
                    showToast(
                      isPinned
                        ? `已取消固定标签 ${tab.symbol}`
                        : `已固定标签 ${tab.symbol}（防 ⌘W 误关）`,
                      "neutral",
                    );
                  }}
                >
                  <Pin size={10} strokeWidth={1.8} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className="research-tab-main"
                  aria-current={isActive ? "page" : undefined}
                  title={
                    isPinned
                      ? `${tab.symbol}（已固定，受 ⌘W 关闭保护；右键可取消固定，拖拽可重排）`
                      : `${tab.symbol}（拖拽重排，右键或点击图钉固定，⌘W 关闭）`
                  }
                  onClick={() => openSymbol(tab.symbol)}
                >
                  <span className="research-tab-sym tabular">{tab.symbol}</span>
                </button>
                {!isPinned && openTabs.length > 1 ? (
                  <button
                    type="button"
                    className="research-tab-close"
                    aria-label={`关闭标签 ${tab.symbol}`}
                    title="关闭标签 (⌘W)"
                    onClick={() => {
                      closeResearchTab(tab.symbol);
                    }}
                  >
                    <X size={10.5} strokeWidth={1.8} aria-hidden="true" />
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>

        <button
          type="button"
          className={`research-tab-reopen ${lastClosedSym ? "" : "is-empty"}`}
          disabled={!lastClosedSym}
          title={
            lastClosedSym
              ? `重新打开最近关闭的 ${lastClosedSym} (⌘⇧T)`
              : "关闭标签后可按 ⌘⇧T 快速恢复，右键标签可固定"
          }
          onClick={handleReopenClosedTab}
        >
          <RotateCcw size={10.5} strokeWidth={1.7} aria-hidden="true" />
          <span>{lastClosedSym ? `恢复 ${lastClosedSym}` : "恢复标签"}</span>
          <kbd className="research-tab-kbd" aria-hidden="true">⌘⇧T</kbd>
        </button>
      </div>

      <div
        ref={layoutRef}
        id="researchLayout"
        className={`research-layout ${researchFullscreen ? "is-fullscreen" : ""}`}
      >
        {/* Mobile Horizontal Symbol Strip (visible <= 900px) */}
        <div className="mobile-symbol-strip" aria-label="快速切换标的">
          {sortedWatchlist.slice(0, 14).map((item) => (
            <button
              key={item.symbol}
              type="button"
              className={`chip ${item.symbol === symbol ? "active" : ""}`}
              onClick={() => openSymbol(item.symbol)}
            >
              <span>{item.symbol}</span>
              {typeof item.change_pct === "number" ? (
                <span className="tabular">{fmtPct(item.change_pct)}</span>
              ) : null}
            </button>
          ))}
        </div>

        {/* Left Collapsible Apple Stocks Watchlist (228px, zero ticker truncation) */}
        <aside
          ref={watchlistElRef}
          id="researchWatchlist"
          className={`research-watchlist ${watchlistCollapsed ? "is-collapsed" : ""}`}
          style={{ width: `${watchlistW}px`, flexBasis: `${watchlistW}px` }}
          aria-label="自选标的"
        >
          <div className="pane-head">
            <div className="pane-head-title">
              <span className="pane-kicker">自选标的</span>
              {replay.replayActive ? (
                <span
                  className="wl-live-badge"
                  title="主图处于防前视历史回放，左侧自选列表显示当前最新已收盘快照"
                >
                  实时快照
                </span>
              ) : null}
            </div>
            <button
              type="button"
              className="icon-btn"
              title="收起自选栏 (⌘[)"
              aria-label="收起自选栏"
              onClick={toggleWatchlist}
            >
              <ChevronLeft size={14} strokeWidth={1.6} />
            </button>
          </div>
          <div className="wl-search-wrap">
            <input
              type="search"
              className="wl-search-input"
              placeholder="筛选代码或中文名…"
              aria-label="筛选自选标的"
              value={wlFilter}
              onChange={(e) => setWlFilter(e.target.value)}
            />
          </div>
          <div className="wl-list">
            {discoveryQuery.isLoading && sortedWatchlist.length === 0 ? (
              Array.from({ length: 6 }).map((_, idx) => (
                <div key={idx} style={{ padding: "8px 7px" }} aria-hidden="true">
                  <div className="hero-skeleton" style={{ width: "86%", height: 24 }} />
                </div>
              ))
            ) : sortedWatchlist.length > 0 ? (
              sortedWatchlist.slice(0, 48).map((item) => {
                const isActive = item.symbol === symbol;
                const itemCur = currencySymbolFor(
                  item.market === "CN" ? "CNY" : item.market === "HK" ? "HKD" : "USD",
                  item.symbol,
                );
                const chg = item.change_pct;
                const pillCls =
                  typeof chg !== "number"
                    ? "delta-neutral"
                    : chg > 0
                      ? "delta-up"
                      : chg < 0
                        ? "delta-down"
                        : "delta-neutral";

                return (
                  <button
                    key={item.symbol}
                    type="button"
                    className={`wl-row wl-row-hero ${isActive ? "active" : ""}`}
                    onClick={() => openSymbol(item.symbol)}
                  >
                    <div style={{ minWidth: 0 }}>
                      <span className="wl-sym">{item.symbol}</span>
                      <span className="wl-cn">{item.name_zh || item.name}</span>
                    </div>
                    <Sparkline
                      values={item.sparkline}
                      positive={(chg ?? 0) >= 0}
                      tone={item.price === null ? "muted" : undefined}
                      width={30}
                      height={16}
                      className="wl-spark"
                    />
                    <div className="wl-right">
                      <span className="wl-price">{fmtPrice(item.price, itemCur)}</span>
                      <span className={`wl-chg ${pillCls}`}>
                        {typeof chg === "number" ? fmtPct(chg) : "未缓存"}
                      </span>
                    </div>
                  </button>
                );
              })
            ) : (
              <div className="txt-muted" style={{ padding: "14px 8px", fontSize: 12 }}>
                未找到匹配标的，可使用 ⌘K 搜索全市场。
              </div>
            )}
          </div>
        </aside>

        {/* Left 1:1 Pointer Capture Splitter */}
        <div
          id="splitLeft"
          className={`splitter-handle ${watchlistCollapsed ? "is-hidden" : ""} ${
            draggingSide === "watchlist" ? "dragging" : ""
          }`}
          role="separator"
          aria-orientation="vertical"
          aria-label="调整自选栏宽度"
          onPointerDown={startSplitterDrag("watchlist")}
        />

        {/* Center Candlestick Stage (>= 58% width guaranteed) */}
        <div id="researchCenter" className="research-center">
          {/* Single 46px Integrated Chart Header */}
          <div className="chart-header">
            <div className="chart-head-left">
              {watchlistCollapsed ? (
                <button
                  type="button"
                  className="icon-btn"
                  title="展开自选栏 (⌘[)"
                  aria-label="展开自选栏"
                  onClick={toggleWatchlist}
                >
                  <ChevronRight size={15} strokeWidth={1.6} />
                </button>
              ) : null}
              <span className="chart-sym">{symbol}</span>
              <span className="chart-price tabular">{fmtPrice(displayPrice, currencySymbol)}</span>
              <span
                className={`chart-delta tabular ${
                  typeof displayChgPct !== "number"
                    ? "txt-muted"
                    : displayChgPct > 0
                      ? "txt-up"
                      : displayChgPct < 0
                        ? "txt-down"
                        : "txt-muted"
                }`}
              >
                {fmtPct(displayChgPct)}
              </span>

              <button
                ref={dataQualityBtnRef}
                id="btnDataQualityPop"
                type="button"
                className="pill-trigger"
                aria-haspopup="dialog"
                aria-expanded={dataQualityOpen}
                onClick={() => {
                  setActiveEvidencePop(null);
                  setDataQualityOpen((prev) => !prev);
                }}
              >
                <Info size={11.5} strokeWidth={1.7} aria-hidden="true" />
                <span>{research?.data_quality?.active_tier_label || "数据源"}</span>
              </button>

              {researchQuery.data?.fromCache ? (
                <span className="cache-banner" style={{ padding: "2px 7px", fontSize: 10.5 }}>
                  离线缓存
                </span>
              ) : null}
            </div>

            <div className="chart-head-right">
              <SegmentedControl
                ariaLabel="K 线周期"
                options={TF_OPTIONS}
                value={primaryTf}
                onChange={(tf) => {
                  replay.setSplitMode(false);
                  replay.syncTimeframe(tf, true);
                }}
              />
              <button
                id="btnSplitMode"
                type="button"
                className={`ghost-btn ${replay.splitMode ? "is-active" : ""}`}
                title="双图 1d+4h 同步视图"
                onClick={() => replay.setSplitMode(!replay.splitMode)}
              >
                双图
              </button>
              <button
                id="btnReplayToggle"
                type="button"
                className={`ghost-btn ${replay.replayActive ? "is-active" : ""}`}
                title="防前视历史回放 (R)"
                onClick={() => {
                  if (replay.replayActive) {
                    replay.exitReplay(true);
                  } else {
                    const idx = Math.max(minReplayIdx, timelineTimestamps.length - 16);
                    replay.enterReplay(timelineTimestamps[idx] ?? null, true);
                  }
                }}
              >
                回放
              </button>
              <button
                id="btnFullscreenToggle"
                type="button"
                className={`ghost-btn ${researchFullscreen ? "is-active" : ""}`}
                title="K 线专注全屏 (F)"
                onClick={toggleResearchFullscreen}
              >
                {researchFullscreen ? "退出全屏" : "全屏"}
              </button>
              <button
                id="btnDetachSubWindow"
                type="button"
                className="ghost-btn chart-detach-btn"
                title="分离独立副窗（通过 BroadcastChannel 同步十字光标与回放截点）"
                aria-label="打开独立副窗"
                onClick={handleDetachSubWindow}
              >
                <ExternalLink size={12.5} strokeWidth={1.65} aria-hidden="true" />
                <span className="chart-detach-label">副窗</span>
              </button>
              {inspectorCollapsed ? (
                <button
                  type="button"
                  className="icon-btn"
                  title="展开右侧检视栏 (⌘])"
                  aria-label="展开右侧检视栏"
                  onClick={toggleInspector}
                >
                  <ChevronLeft size={15} strokeWidth={1.6} />
                </button>
              ) : null}
            </div>
          </div>

          {/* Real Lightweight Charts v5 Candlestick + Volume + Wilder EMA20/SMA60 Engine */}
          <QuantChartEngine
            symbol={symbol}
            currencySymbol={currencySymbol}
            primaryTf={primaryTf}
            primaryBars={activeBars}
            primaryIndicators={research?.indicators}
            splitMode={replay.splitMode}
            secondaryTf={research?.secondary_tf || "4h"}
            secondaryBars={research?.secondary_bars_4h ?? []}
            secondaryIndicators={research?.secondary_indicators}
            theme={theme}
            marketColors={marketColors}
            replayCutoffUtc={activeReplayCutoff}
            priceLevels={chartPriceLevels}
            isLoading={researchQuery.isLoading && activeBars.length === 0}
            unavailableReason={research?.unavailable_reason}
            onCrosshairTimeChange={(tsUtc) => replay.syncCrosshair(tsUtc, true)}
            externalCrosshairTsUtc={replay.crosshairTsUtc}
            onRequestBackfill={handleRequestBackfill}
            activePlanPickRole={planLockedByReplay ? null : activePlanPickRole}
            onPickPlanLevel={handlePickPlanLevel}
          />

          {/* Dedicated 38px Docked Apple-Glass Replay Bar (0 extra chrome when OFF; inline autoplay when ON) */}
          <div
            id="replayDock"
            className={`replay-dock ${replay.replayActive ? "" : "is-hidden"}`}
            role="region"
            aria-label="防前视回放控制条"
          >
            <span className="replay-label">
              <span className="status-dot status-dot-warn" aria-hidden="true" />
              防前视回放
            </span>

            <div className="replay-transport" role="group" aria-label="K 线回放控制">
              <button
                type="button"
                className="replay-step-btn"
                title="上一根已收盘 K 线 (-1 / ←)"
                aria-label="上一根 (-1)"
                disabled={clampedReplayIdx <= minReplayIdx}
                onClick={() => {
                  setReplayPlaying(false);
                  replay.stepReplay(-1, timelineTimestamps);
                }}
              >
                <SkipBack size={12} strokeWidth={1.8} aria-hidden="true" />
                <span className="replay-step-lbl tabular">上一根 (-1)</span>
              </button>

              <button
                type="button"
                className={`replay-play-btn ${replayPlaying ? "is-playing" : ""}`}
                title={replayPlaying ? "暂停逐根自动回放" : "开始逐根自动回放"}
                aria-label={replayPlaying ? "暂停回放" : "播放回放"}
                aria-pressed={replayPlaying}
                disabled={timelineTimestamps.length <= 1}
                onClick={handleToggleReplayPlay}
              >
                {replayPlaying ? (
                  <Pause size={12} strokeWidth={1.9} aria-hidden="true" />
                ) : (
                  <Play size={12} strokeWidth={1.9} aria-hidden="true" />
                )}
                <span>{replayPlaying ? "暂停" : "播放"}</span>
              </button>

              <button
                type="button"
                className="replay-step-btn"
                title="下一根已收盘 K 线 (+1 / →)"
                aria-label="下一根 (+1)"
                disabled={clampedReplayIdx >= replayMaxIdx}
                onClick={() => {
                  setReplayPlaying(false);
                  replay.stepReplay(1, timelineTimestamps);
                }}
              >
                <span className="replay-step-lbl tabular">下一根 (+1)</span>
                <SkipForward size={12} strokeWidth={1.8} aria-hidden="true" />
              </button>
            </div>

            <div className="replay-speed-group" role="group" aria-label="回放倍速">
              {([1, 2, 4] as const).map((spd) => (
                <button
                  key={spd}
                  type="button"
                  className={`replay-speed-pill tabular ${replaySpeed === spd ? "is-active" : ""}`}
                  aria-pressed={replaySpeed === spd}
                  title={`回放速度 ${spd}×`}
                  onClick={() => setReplaySpeed(spd)}
                >
                  {spd}×
                </button>
              ))}
            </div>

            <input
              type="range"
              className="replay-slider replay-slider-fluid"
              aria-label="回放时间游标"
              min={minReplayIdx}
              max={replayMaxIdx}
              value={clampedReplayIdx}
              style={{ "--slider-pct": replaySliderPct } as React.CSSProperties}
              disabled={timelineTimestamps.length <= 1}
              onChange={(e) => {
                setReplayPlaying(false);
                const idx = Number(e.target.value);
                const ts = timelineTimestamps[idx];
                if (ts) replay.setReplayCutoffUtc(ts, true);
              }}
            />

            <span className="replay-time tabular" title={replay.replayCutoffUtc || ""}>
              {fmtUtcShort(replay.replayCutoffUtc)}
            </span>

            <button
              type="button"
              className="ghost-btn"
              onClick={() => {
                setReplayPlaying(false);
                replay.exitReplay(true);
              }}
            >
              退出
            </button>
          </div>

          {/* Collapsible 38px Bottom 4-TF Resonance Strip (collapsed by default) */}
          <div
            id="resonanceStrip"
            className={`resonance-strip ${resonanceExpanded ? "is-expanded" : ""}`}
          >
            <div
              id="resonanceBar"
              className="resonance-bar"
              role="button"
              tabIndex={0}
              aria-expanded={resonanceExpanded}
              onClick={() => setResonanceExpanded((prev) => !prev)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  setResonanceExpanded((prev) => !prev);
                }
              }}
            >
              <div className="resonance-summary">
                <span className="res-title">多周期共振</span>
                <span className="txt-muted" aria-hidden="true">·</span>
                {resonanceOrder.map((tf, idx) => {
                  const cell = research?.resonance_matrix?.[tf];
                  const meta = resonanceBiasMeta(cell);
                  return (
                    <React.Fragment key={tf}>
                      {idx > 0 ? <span className="txt-muted" aria-hidden="true">·</span> : null}
                      <span className="res-inline-item">
                        <strong className="tabular">{tf}</strong>
                        <span className={meta.toneClass}>{meta.label}</span>
                      </span>
                    </React.Fragment>
                  );
                })}
                <span className="txt-muted" aria-hidden="true">·</span>
                <span className="res-inline-item txt-muted">
                  历史锚点 <span className="tabular">{historicalAnchors.length}</span>
                </span>
              </div>
              <span className="txt-muted" style={{ fontSize: 11.5, whiteSpace: "nowrap" }}>
                {resonanceExpanded ? "收起 ▾" : "展开 ▴"}
              </span>
            </div>

            <div className="resonance-body">
              <div>
                <h4 className="res-col-title">4-TF Wilder 共振矩阵</h4>
                <table className="clean-table">
                  <thead>
                    <tr>
                      <th>周期</th>
                      <th>偏向</th>
                      <th className="num">Wilder RSI</th>
                      <th className="num">ATR14</th>
                      <th className="num">状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {resonanceOrder.map((tf) => {
                      const cell = research?.resonance_matrix?.[tf];
                      const meta = resonanceBiasMeta(cell);
                      return (
                        <tr key={tf}>
                          <td className="tabular" style={{ fontWeight: 600 }}>{tf}</td>
                          <td className={meta.toneClass}>{meta.label}</td>
                          <td className="num">
                            {typeof cell?.rsi14 === "number" ? cell.rsi14.toFixed(1) : "—"}
                          </td>
                          <td className="num txt-muted">
                            {fmtPrice(cell?.atr14, currencySymbol)}
                          </td>
                          <td className="num">
                            {cell?.available ? (
                              <span className="txt-muted tabular">{cell.bar_count} 根</span>
                            ) : (
                              <button
                                type="button"
                                className="text-link"
                                style={{ fontSize: 11, padding: "1px 4px" }}
                                onClick={() => handleRequestBackfill(tf)}
                              >
                                补齐
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div>
                <h4 className="res-col-title">历史信号锚点（点击跳入回放）</h4>
                {historicalAnchors.length > 0 ? (
                  historicalAnchors.map((anchor) => (
                    <div key={anchor.id} className="res-anchor-row">
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 12, fontWeight: 550 }}>
                          <span className="tabular">{anchor.dateLabel}</span> · {anchor.kind}
                        </div>
                        <div className="txt-muted" style={{ fontSize: 11 }}>
                          {anchor.detail}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="ghost-btn"
                        onClick={() => replay.setReplayCutoffUtc(anchor.availableAtUtc, true)}
                      >
                        回放 →
                      </button>
                    </div>
                  ))
                ) : (
                  <p className="insp-note" style={{ marginTop: 4 }}>
                    当前截点前暂无满足突破或极端 RSI 阈值的历史锚点。
                  </p>
                )}
              </div>

              <div>
                <h4 className="res-col-title">本地因果快照与事件窗口</h4>
                {evidenceRefs.length > 0 ? (
                  evidenceRefs.map((ref) => (
                    <div key={ref.evidence_id} className="res-anchor-row">
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 12, fontWeight: 520 }}>{ref.derivation}</div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          {ref.source_id} · {fmtUtcShort(ref.available_at_utc)}
                        </div>
                      </div>
                      <span className={`delta-pill ${ref.pit_verified ? "delta-up" : "delta-neutral"}`}>
                        {ref.pit_verified ? "PIT" : "参考"}
                      </span>
                    </div>
                  ))
                ) : (
                  <p className="insp-note" style={{ marginTop: 4 }}>
                    当前标的尚未建立本地证据快照，可通过任务抽屉同步。
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Right 1:1 Pointer Capture Splitter */}
        <div
          id="splitRight"
          className={`splitter-handle ${inspectorCollapsed ? "is-hidden" : ""} ${
            draggingSide === "inspector" ? "dragging" : ""
          }`}
          role="separator"
          aria-orientation="vertical"
          aria-label="调整检视栏宽度"
          onPointerDown={startSplitterDrag("inspector")}
        />

        {/* Right Focus Inspector (288px) */}
        <aside
          ref={inspectorElRef}
          id="researchInspector"
          className={`research-inspector ${inspectorCollapsed ? "is-collapsed" : ""}`}
          style={{ width: `${inspectorW}px`, flexBasis: `${inspectorW}px` }}
          aria-label="标的检视面板"
        >
          <div className="inspector-head">
            <SegmentedControl
              fullWidth
              ariaLabel="检视面板切换"
              options={INSPECTOR_TABS}
              value={inspectorTab}
              onChange={(tab) => {
                setActiveEvidencePop(null);
                setInspectorTab(tab);
              }}
            />
          </div>

          <div className="inspector-body">
            {/* TAB 1: 概览 — Objective Causal Regime + Causal Strategy Checklist (ZERO 3D/6D score!) */}
            {inspectorTab === "regime" ? (
              <>
                {replay.replayActive ? (
                  <div className="insp-causal-banner">
                    <strong>防前视屏障已锁定</strong> · 仅展示截至{" "}
                    <span className="tabular" style={{ whiteSpace: "nowrap" }}>
                      {fmtUtcShort(replay.replayCutoffUtc)}
                    </span>{" "}
                    的已收盘因果状态，未来财报与 AI 投研已自动隔离。
                  </div>
                ) : null}

                <div className="insp-section">
                  <div className="insp-kicker">
                    {replay.replayActive ? "因果市场体制（回放截点重算）" : "客观市场体制（无主观综合分）"}
                  </div>
                  <div className="insp-regime-title">
                    <span>{regimeTrendZh(research?.regime?.trend)}</span>
                    <span className="delta-pill delta-neutral">
                      {regimeLabelBadgeZh(research?.regime?.label)}
                    </span>
                  </div>
                  <div className="txt-muted" style={{ fontSize: 12, marginTop: 3 }}>
                    {regimeVolZh(research?.regime?.volatility)}
                    {typeof research?.regime?.atr_pct === "number"
                      ? ` · ATR ${(research.regime.atr_pct * 100).toFixed(2)}%`
                      : ""}
                    {typeof research?.regime?.atr_pct_percentile === "number"
                      ? ` (分位 ${research.regime.atr_pct_percentile.toFixed(0)}%)`
                      : ""}
                  </div>

                  <div className="insp-metrics-grid">
                    <div className="insp-metric-cell">
                      <div className="insp-metric-lbl">Wilder EMA20</div>
                      <div className="insp-metric-val">
                        {fmtPrice(research?.indicators?.latest?.ema20, currencySymbol)}
                      </div>
                    </div>
                    <div className="insp-metric-cell">
                      <div className="insp-metric-lbl">SMA60</div>
                      <div className="insp-metric-val">
                        {fmtPrice(research?.indicators?.latest?.sma60, currencySymbol)}
                      </div>
                    </div>
                    <div className="insp-metric-cell">
                      <div className="insp-metric-lbl">Wilder RSI(14)</div>
                      <div className="insp-metric-val">
                        {typeof research?.indicators?.latest?.rsi14 === "number"
                          ? research.indicators.latest.rsi14.toFixed(1)
                          : "—"}
                      </div>
                    </div>
                    <div className="insp-metric-cell">
                      <div className="insp-metric-lbl">Wilder ATR(14)</div>
                      <div className="insp-metric-val">
                        {fmtPrice(research?.indicators?.latest?.atr14, currencySymbol)}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="insp-section">
                  <div className="insp-kicker">因果策略规则清单</div>
                  {(research?.strategy_matches ?? []).length > 0 ? (
                    research!.strategy_matches.map((match) => (
                      <div key={match.strategy_id} className="check-item">
                        <div className="check-item-head">
                          <span className="check-name">
                            <span
                              className={`check-icon ${match.matched ? "txt-up" : "txt-muted"}`}
                              aria-hidden="true"
                            >
                              {match.matched ? "✓" : "✕"}
                            </span>
                            <span>{match.name}</span>
                          </span>
                          <span className={`check-status ${match.matched ? "txt-up" : "txt-muted"}`}>
                            {match.matched ? "已触发" : "未触发"}
                          </span>
                        </div>
                        <div className="check-meta tabular">
                          {formatSmoothingLabel(match.smoothing_method)} ·{" "}
                          {match.sample_sufficient && typeof match.oos_win_rate_pct === "number"
                            ? `OOS N=${match.oos_sample_count} · 胜率 ${match.oos_win_rate_pct.toFixed(1)}%`
                            : `OOS N=${match.oos_sample_count}（样本不足隐藏胜率）`}
                        </div>
                        <ul className="check-lines">
                          {match.conditions_met.map((line, i) => (
                            <li key={`met-${i}`}>
                              <span className="txt-up">✓</span>
                              <span>{formatConditionLine(line, currencySymbol)}</span>
                            </li>
                          ))}
                          {match.conditions_missed.map((line, i) => (
                            <li key={`miss-${i}`}>
                              <span className="txt-muted">✕</span>
                              <span>{formatConditionLine(line, currencySymbol)}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))
                  ) : (
                    <p className="insp-note">
                      当前标的尚未载入足够已收盘 K 线，无法评估因果策略规则。
                    </p>
                  )}
                </div>
              </>
            ) : null}

            {/* TAB 2: 财务 — Deterministic SEC PIT Rows + Peer Comps */}
            {inspectorTab === "financials" ? (
              <>
                <div className="insp-section">
                  <div className="insp-kicker">法定财报 · SEC PIT 事实还原</div>

                  {research?.sec_fundamentals?.pit_status === "NON_PIT_BLOCKED" ||
                  research?.sec_fundamentals?.pit_status === "POST_CUTOFF_EXCLUDED" ? (
                    <div className="ai-locked-state" style={{ padding: "18px 8px" }}>
                      <div className="ai-locked-icon" aria-hidden="true">
                        <Lock size={17} strokeWidth={1.6} />
                      </div>
                      <div style={{ fontSize: 13.5, fontWeight: 600 }}>
                        防前视屏障已拦截非 PIT 财报
                      </div>
                      <p className="insp-note" style={{ margin: 0 }}>
                        {research.sec_fundamentals.pit_status === "NON_PIT_BLOCKED"
                          ? "本地缓存的基本面快照未携带 SEC PIT 公告披露时间戳，回放模式下严格禁止展示以杜绝未来泄露。"
                          : "该标的最新财报披露时点晚于当前回放截点，已按 PIT 因果屏障自动屏蔽。"}
                      </p>
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => replay.exitReplay(true)}
                      >
                        退出回放模式
                      </button>
                    </div>
                  ) : research?.sec_fundamentals?.available && research.sec_fundamentals.metrics ? (
                    <>
                      <div className="txt-muted" style={{ fontSize: 11.5, marginBottom: 8 }}>
                        来源：{research.sec_fundamentals.source_id || "SEC EDGAR"} ·{" "}
                        {research.sec_fundamentals.pit_verified ? "PIT 已核验" : "实时参考口径"}
                        {research.sec_fundamentals.available_at_utc
                          ? ` · 披露 ${research.sec_fundamentals.available_at_utc.slice(0, 10)}`
                          : ""}
                      </div>

                      {SEC_METRIC_SPECS.map((spec) => {
                        const rawVal = research.sec_fundamentals.metrics?.[spec.key];
                        if (typeof rawVal !== "number" || !Number.isFinite(rawVal)) return null;
                        const rowKey = `${symbol}:${spec.key}`;
                        const isOpen = openFinKeys.has(rowKey);
                        return (
                          <div
                            key={spec.key}
                            className={`fin-row ${isOpen ? "is-open" : ""}`}
                            role="button"
                            tabIndex={0}
                            aria-expanded={isOpen}
                            onClick={() => toggleFinRow(rowKey)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                toggleFinRow(rowKey);
                              }
                            }}
                          >
                            <div className="fin-row-top">
                              <span className="fin-label">{spec.label}</span>
                              <span className="fin-val">{spec.format(rawVal, currencySymbol)}</span>
                            </div>
                            <div className="fin-formula">
                              <div>
                                <strong>计算口径：</strong>
                                {spec.formula}
                              </div>
                              <div className="txt-muted" style={{ marginTop: 3 }}>
                                数据来源：{research.sec_fundamentals.source_id || "本地 SEC PIT 归档"} · 披露时点{" "}
                                {fmtUtcShort(research.sec_fundamentals.available_at_utc)}
                              </div>
                            </div>
                          </div>
                        );
                      })}

                      <div className="txt-muted" style={{ fontSize: 11, marginTop: 8 }}>
                        点击任意财务指标行展开 SEC 原始计算口径与披露来源
                      </div>
                    </>
                  ) : (
                    <p className="insp-note">
                      当前标的（{symbol}）暂无本地 SEC PIT 财报快照。ETF、加密资产或尚未同步 EDGAR 归档的标的保持诚实空态。
                    </p>
                  )}
                </div>

                <div className="insp-section">
                  <div className="insp-kicker">
                    同业本地对照
                    {currentInstrumentMeta?.sector_zh ? ` · ${currentInstrumentMeta.sector_zh}` : ""}
                  </div>
                  {peerComps.length > 0 ? (
                    <table className="clean-table">
                      <thead>
                        <tr>
                          <th>标的</th>
                          <th className="num">收盘价</th>
                          <th className="num">涨跌</th>
                          <th className="num">RSI14</th>
                        </tr>
                      </thead>
                      <tbody>
                        {peerComps.map((peer) => {
                          const pCur = currencySymbolFor(
                            peer.market === "CN" ? "CNY" : peer.market === "HK" ? "HKD" : "USD",
                            peer.symbol,
                          );
                          const chgCls =
                            typeof peer.change_pct !== "number"
                              ? "txt-muted"
                              : peer.change_pct > 0
                                ? "txt-up"
                                : peer.change_pct < 0
                                  ? "txt-down"
                                  : "txt-muted";
                          return (
                            <tr
                              key={peer.symbol}
                              className={`is-clickable ${peer.symbol === symbol ? "is-selected" : ""}`}
                              onClick={() => openSymbol(peer.symbol)}
                            >
                              <td style={{ fontWeight: peer.symbol === symbol ? 620 : 500 }}>
                                {peer.symbol}
                              </td>
                              <td className="num">{fmtPrice(peer.price, pCur)}</td>
                              <td className={`num ${chgCls}`}>{fmtPct(peer.change_pct)}</td>
                              <td className="num txt-muted">
                                {typeof peer.rsi14 === "number" ? peer.rsi14.toFixed(1) : "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  ) : (
                    <p className="insp-note">暂无已缓存的同行业本地标的。</p>
                  )}
                </div>
              </>
            ) : null}

            {/* TAB 3: AI — Editorial Evidence Thesis + Clickable [E1] Popovers + Fail-Closed in Replay */}
            {inspectorTab === "ai" ? (
              replay.replayActive || research?.ai_research?.fail_closed ? (
                <div className="ai-locked-state">
                  <div className="ai-locked-icon" aria-hidden="true">
                    <Lock size={18} strokeWidth={1.6} />
                  </div>
                  <div style={{ fontSize: 14, fontWeight: 600 }}>防前视屏障已拦截 AI 投研</div>
                  <p className="insp-note" style={{ margin: 0 }}>
                    {research?.ai_research?.disclosure_zh ||
                      `当前处于历史回放（截至 ${fmtUtcShort(replay.replayCutoffUtc)}）。为杜绝未来财报与事后观点泄露，AI 证据检索与问答严格 Fail-Closed 闭锁。`}
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ marginTop: 6 }}
                    onClick={() => replay.exitReplay(true)}
                  >
                    退出回放模式
                  </button>
                </div>
              ) : (
                <>
                  <div className="insp-section">
                    <div className="insp-kicker">证据事实（点击 [E] 核验原件）</div>
                    <div className="txt-muted" style={{ fontSize: 11, marginBottom: 8 }}>
                      {aiPrivacyQuery.data?.data?.ollama_guard?.zero_egress_badge_active ||
                      research?.ai_research?.ollama_guard?.zero_egress_badge_active
                        ? "本地 Ollama 127.0.0.1:11434 · 零持仓外发"
                        : "本地确定性证据链路 · FRED 云端外发已锁闭"}
                    </div>

                    {evidenceRefs.length > 0 ? (
                      <ul className="ai-list">
                        {evidenceRefs.map((ref, idx) => (
                          <li key={ref.evidence_id}>
                            <span>
                              {ref.category === "MARKET_BAR"
                                ? `已收盘 ${primaryTf} 最新价格 ${fmtPrice(
                                    typeof ref.value === "number" ? ref.value : displayPrice,
                                    currencySymbol,
                                  )}（${ref.source_id}）`
                                : ref.category === "INDICATOR"
                                  ? `Wilder 指标核验：RSI14 = ${
                                      typeof ref.value === "number" ? ref.value.toFixed(1) : "预热期空值"
                                    }（单一数学真源）`
                                  : `SEC PIT 财务快照：${ref.derivation}（${ref.source_id}）`}
                            </span>
                            <button
                              type="button"
                              className="cite-pill"
                              onClick={(e) => {
                                setDataQualityOpen(false);
                                setActiveEvidencePop({ ref, anchor: e.currentTarget });
                              }}
                            >
                              [E{idx + 1}]
                            </button>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="insp-note">当前标的暂无可核验的本地证据索引。</p>
                    )}
                  </div>

                  <div className="insp-section">
                    <div className="insp-kicker">结构化投研边界</div>
                    <p className="insp-note" style={{ marginTop: 2 }}>
                      <strong>客观体制：</strong>
                      {regimeTrendZh(research?.regime?.trend)} ·{" "}
                      {regimeVolZh(research?.regime?.volatility)}
                      {evidenceRefs[0] ? (
                        <button
                          type="button"
                          className="cite-pill"
                          onClick={(e) => {
                            setDataQualityOpen(false);
                            setActiveEvidencePop({ ref: evidenceRefs[0], anchor: e.currentTarget });
                          }}
                        >
                          [E1]
                        </button>
                      ) : null}
                    </p>
                    <p className="insp-note">
                      <strong>规则核验：</strong>
                      已评估 {research?.strategy_matches?.length ?? 0} 条确定性规则，当前{" "}
                      {(research?.strategy_matches ?? []).filter((m) => m.matched).length} 条满足全部条件。
                      {evidenceRefs[1] ? (
                        <button
                          type="button"
                          className="cite-pill"
                          onClick={(e) => {
                            setDataQualityOpen(false);
                            setActiveEvidencePop({ ref: evidenceRefs[1], anchor: e.currentTarget });
                          }}
                        >
                          [E2]
                        </button>
                      ) : null}
                    </p>
                    <p className="insp-note">
                      <strong>事前验尸提醒：</strong>
                      单只标的规则命中不代表样本外胜率保证，请配合「计划」页显式止损位与客观失效规则记录假设。
                    </p>
                  </div>

                  <div className="insp-section">
                    <div className="insp-kicker">快捷证据核验</div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      {deterministicQa.map((item, idx) => (
                        <button
                          key={idx}
                          type="button"
                          className="qa-chip"
                          onClick={() => setActiveQaIdx(idx)}
                        >
                          {item.q}
                        </button>
                      ))}
                    </div>
                    {activeQaIdx !== null && deterministicQa[activeQaIdx] ? (
                      <div className="qa-answer-box">
                        <span>{deterministicQa[activeQaIdx].a}</span>
                        {evidenceRefs[deterministicQa[activeQaIdx].refIdx] ? (
                          <button
                            type="button"
                            className="cite-pill"
                            onClick={(e) => {
                              const ref = evidenceRefs[deterministicQa[activeQaIdx].refIdx];
                              if (ref) {
                                setDataQualityOpen(false);
                                setActiveEvidencePop({ ref, anchor: e.currentTarget });
                              }
                            }}
                          >
                            [E{deterministicQa[activeQaIdx].refIdx + 1}]
                          </button>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                </>
              )
            ) : null}

            {/* TAB 4: 计划 — Live Entry / Stop / Target / R-Multiple + Real POST /api/v2/hypotheses */}
            {inspectorTab === "plan" ? (
              <>
                {replay.replayActive ? (
                  <div className="insp-causal-banner">
                    <strong>回放隔离保护</strong> · 已隐藏当前实盘计划价位线，杜绝未来价格泄露至历史 K 线图。
                  </div>
                ) : null}
                <div className="insp-section">
                  <div className="insp-kicker">结构化交易计划 · {symbol}</div>
                  <div className="field-grid">
                    <div className="field">
                      <div className="field-label-row">
                        <label htmlFor="inPlanEntry">入场价 ({currencySymbol})</label>
                        <button
                          type="button"
                          className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "entry" ? "is-active" : ""}`}
                          disabled={planLockedByReplay}
                          aria-pressed={!planLockedByReplay && activePlanPickRole === "entry"}
                          title={
                            planLockedByReplay
                              ? "防前视回放模式下已禁用图上点选与价位编辑"
                              : "点击后在 K 线主图上直接点选入场价（Esc 取消）"
                          }
                          onClick={() =>
                            setActivePlanPickRole((prev) => (prev === "entry" ? null : "entry"))
                          }
                        >
                          <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                          <span>{!planLockedByReplay && activePlanPickRole === "entry" ? "点选中" : "图上点选"}</span>
                        </button>
                      </div>
                      <input
                        id="inPlanEntry"
                        type="number"
                        step="0.01"
                        disabled={planLockedByReplay}
                        title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
                        value={planDraft.entry || ""}
                        onChange={(e) => {
                          if (planLockedByReplay) return;
                          const v = Number(e.target.value);
                          setPlanDraft((prev) => ({ ...prev, entry: Number.isFinite(v) ? v : 0 }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <div className="field-label-row">
                        <label htmlFor="inPlanStop">止损位 ({currencySymbol})</label>
                        <button
                          type="button"
                          className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "stop" ? "is-active" : ""}`}
                          disabled={planLockedByReplay}
                          aria-pressed={!planLockedByReplay && activePlanPickRole === "stop"}
                          title={
                            planLockedByReplay
                              ? "防前视回放模式下已禁用图上点选与价位编辑"
                              : "点击后在 K 线主图上直接点选止损位（Esc 取消）"
                          }
                          onClick={() =>
                            setActivePlanPickRole((prev) => (prev === "stop" ? null : "stop"))
                          }
                        >
                          <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                          <span>{!planLockedByReplay && activePlanPickRole === "stop" ? "点选中" : "图上点选"}</span>
                        </button>
                      </div>
                      <input
                        id="inPlanStop"
                        type="number"
                        step="0.01"
                        disabled={planLockedByReplay}
                        title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
                        value={planDraft.stop || ""}
                        onChange={(e) => {
                          if (planLockedByReplay) return;
                          const v = Number(e.target.value);
                          setPlanDraft((prev) => ({ ...prev, stop: Number.isFinite(v) ? v : 0 }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <div className="field-label-row">
                        <label htmlFor="inPlanTarget">目标位 ({currencySymbol})</label>
                        <button
                          type="button"
                          className={`field-pick-btn ${!planLockedByReplay && activePlanPickRole === "target" ? "is-active" : ""}`}
                          disabled={planLockedByReplay}
                          aria-pressed={!planLockedByReplay && activePlanPickRole === "target"}
                          title={
                            planLockedByReplay
                              ? "防前视回放模式下已禁用图上点选与价位编辑"
                              : "点击后在 K 线主图上直接点选目标位（Esc 取消）"
                          }
                          onClick={() =>
                            setActivePlanPickRole((prev) => (prev === "target" ? null : "target"))
                          }
                        >
                          <Crosshair size={10.5} strokeWidth={1.7} aria-hidden="true" />
                          <span>{!planLockedByReplay && activePlanPickRole === "target" ? "点选中" : "图上点选"}</span>
                        </button>
                      </div>
                      <input
                        id="inPlanTarget"
                        type="number"
                        step="0.01"
                        disabled={planLockedByReplay}
                        title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
                        value={planDraft.target || ""}
                        onChange={(e) => {
                          if (planLockedByReplay) return;
                          const v = Number(e.target.value);
                          setPlanDraft((prev) => ({ ...prev, target: Number.isFinite(v) ? v : 0 }));
                        }}
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="inPlanRisk">单笔风险 ({currencySymbol})</label>
                      <input
                        id="inPlanRisk"
                        type="number"
                        step="10"
                        disabled={planLockedByReplay}
                        title={planLockedByReplay ? "防前视回放模式下已禁用价位编辑" : undefined}
                        value={planDraft.riskBudget || ""}
                        onChange={(e) => {
                          if (planLockedByReplay) return;
                          const v = Number(e.target.value);
                          setPlanDraft((prev) => ({
                            ...prev,
                            riskBudget: Number.isFinite(v) ? v : 0,
                          }));
                        }}
                      />
                    </div>
                  </div>

                  <div className="rr-bar-wrap">
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5 }}>
                      <span className="txt-muted">风险回报比 (R-Multiple)</span>
                      <span className="tabular" style={{ fontWeight: 620 }}>
                        {planMetrics.rMultiple.toFixed(2)}R
                      </span>
                    </div>
                    <div className="rr-bar" aria-hidden="true">
                      <div
                        className="rr-seg-risk"
                        style={{ width: `${planMetrics.riskBarPct.toFixed(1)}%` }}
                      />
                      <div
                        className="rr-seg-reward"
                        style={{ width: `${(100 - planMetrics.riskBarPct).toFixed(1)}%` }}
                      />
                    </div>
                  </div>

                  <div className="plan-stats">
                    <div>
                      <div className="plan-stat-lbl">建议股数</div>
                      <div className="plan-stat-val">{planMetrics.shares} 股</div>
                    </div>
                    <div>
                      <div className="plan-stat-lbl">名义仓位</div>
                      <div className="plan-stat-val">
                        {fmtPrice(planMetrics.notional, currencySymbol)}
                      </div>
                    </div>
                    <div>
                      <div className="plan-stat-lbl">风险占比</div>
                      <div className="plan-stat-val">{planMetrics.riskPct.toFixed(2)}%</div>
                    </div>
                  </div>

                  <div className="plan-sub-group">
                    <div className="field">
                      <label htmlFor="inHypRule">客观失效条件（禁止主观总分）</label>
                      <select
                        id="inHypRule"
                        value={ruleType}
                        onChange={(e) => setRuleType(e.target.value as ObjectiveRuleType)}
                      >
                        {OBJECTIVE_RULE_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="field">
                      <label htmlFor="inHypHorizon">观察周期（天）</label>
                      <input
                        id="inHypHorizon"
                        type="number"
                        min={1}
                        max={365}
                        value={horizonDays}
                        onChange={(e) => {
                          const v = Math.max(1, Math.min(365, Math.trunc(Number(e.target.value) || 30)));
                          setHorizonDays(v);
                        }}
                      />
                    </div>

                    <div className="field">
                      <label htmlFor="inHypThesis">核心投研假设（写入后不可篡改）</label>
                      <textarea
                        id="inHypThesis"
                        className="plan-textarea"
                        placeholder={`记录 ${symbol} 的核心驱动逻辑与触发依据…`}
                        value={thesisText}
                        onChange={(e) => setThesisText(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="plan-actions" style={{ marginTop: 12 }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={planLockedByReplay}
                      title={planLockedByReplay ? "防前视回放模式下已禁用计划编辑与保存" : undefined}
                      onClick={handleSavePlan}
                    >
                      {planLockedByReplay ? "回放模式下锁定计划编辑" : "保存计划"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-subtle"
                      disabled={replay.replayActive || Boolean(research?.paper_order_locked)}
                      onClick={() => {
                        if (replay.replayActive || research?.paper_order_locked) return;
                        savePlanToStorage(symbol, planDraft);
                        showToast(
                          `已登记 ${symbol} 本地模拟计划（实盘永久锁闭，前往账本核验）`,
                          "neutral",
                        );
                        openWorkspace("portfolio", { portfolioTab: "books" });
                      }}
                    >
                      {replay.replayActive || research?.paper_order_locked
                        ? "回放模式下锁定模拟下单"
                        : "模拟下单（实盘永久锁闭）"}
                    </button>
                    <div style={{ display: "flex", justifyContent: "space-between", paddingTop: 4 }}>
                      <button
                        type="button"
                        className="text-link"
                        disabled={hypothesisMutation.isPending}
                        onClick={handleFreezeJudgment}
                      >
                        冻结判断
                      </button>
                      <button
                        type="button"
                        className="text-link"
                        disabled={hypothesisMutation.isPending}
                        onClick={handleRecordHypothesis}
                      >
                        {hypothesisMutation.isPending ? "写入中…" : "记录投资假设"}
                      </button>
                    </div>
                  </div>
                </div>

                {/* Persisted Immutable Hypotheses from Real SQLite API */}
                <div className="insp-section">
                  <div className="insp-kicker">
                    已归档不可变假设（{hypotheses.length}）
                  </div>
                  {hypothesesQuery.isLoading ? (
                    <div className="hero-skeleton" style={{ width: "100%", height: 48 }} />
                  ) : hypotheses.length > 0 ? (
                    hypotheses.slice(0, 6).map((hyp) => (
                      <div key={hyp.id} className="hyp-card">
                        <div className="hyp-card-head">
                          <span
                            className={`delta-pill ${
                              hyp.direction === "BULL"
                                ? "delta-up"
                                : hyp.direction === "BEAR"
                                  ? "delta-down"
                                  : "delta-neutral"
                            }`}
                          >
                            {formatHypDirectionZh(hyp.direction)} · {formatHypStatusZh(hyp.status)}
                          </span>
                          <span className="txt-muted mono" style={{ fontSize: 10.5 }}>
                            #{hyp.frozen_judgment_hash.slice(0, 8)}
                          </span>
                        </div>
                        <p className="hyp-card-thesis">{hyp.thesis_text}</p>
                        <div className="hyp-card-meta">
                          <span>
                            {hyp.anchor_price !== null
                              ? `锚定 ${fmtPrice(hyp.anchor_price, currencySymbol)}`
                              : `${hyp.horizon_days}天`}
                          </span>
                          <span>{hyp.created_at_utc.slice(0, 10)}</span>
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="insp-note" style={{ marginTop: 4 }}>
                      当前标的尚未写入不可变投资假设，点击上方「冻结判断」或「记录投资假设」留痕。
                    </p>
                  )}
                </div>
              </>
            ) : null}
          </div>
        </aside>
      </div>

      {/* Origin-Aware Popover 1: Data Quality & Pre-Wired Tier 1 SIP / OPRA / L2 */}
      <OriginAwarePopover
        open={dataQualityOpen}
        anchorEl={dataQualityBtnRef.current}
        ariaLabel="数据源精度与预留专业接口"
        onClose={() => setDataQualityOpen(false)}
      >
        <div className="pop-section">
          <div className="pop-title">当前行情源 · Tier 0 免费本地通道</div>
          <div style={{ fontSize: 12.5, fontWeight: 600 }}>
            {research?.data_quality?.active_tier_label || "IEX / K 线代理"} ·{" "}
            {research?.data_quality?.source_id || "本地行情归档"}
          </div>
          <div className="pop-kv-row" style={{ marginTop: 6 }}>
            <span className="pop-kv-key">市场覆盖</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("tape", research?.data_quality?.tape_scope)}
            </span>
          </div>
          <div className="pop-kv-row">
            <span className="pop-kv-key">延迟级别</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("latency", research?.data_quality?.latency_class)}
            </span>
          </div>
          <div className="pop-kv-row">
            <span className="pop-kv-key">订单流精度</span>
            <span className="pop-kv-val">
              {formatDataQualityEnumZh("orderflow", research?.data_quality?.orderflow_fidelity)}
            </span>
          </div>
          <p className="insp-note" style={{ fontSize: 11.5, marginTop: 6 }}>
            {research?.data_quality?.volume_profile_disclosure ||
              "严格仅使用已收盘 K 线；VPOC 为基于 OHLCV 柱内估算，非交易所逐笔 L2 订单簿。"}
          </p>
        </div>

        <div className="pop-section">
          <div className="pop-title">Tier 1 专业通道（契约已预留 · $0/月）</div>
          {(research?.data_quality?.prewired_tier1_slots ?? []).length > 0 ? (
            research!.data_quality.prewired_tier1_slots.map((slot) => (
              <div key={slot.provider_id} className="pop-kv-row">
                <span className="pop-kv-key" style={{ color: "var(--text-primary)" }}>
                  {slot.display_name}
                </span>
                <span className="txt-muted" style={{ fontSize: 11 }}>
                  暂未购买
                </span>
              </div>
            ))
          ) : (
            <div className="txt-muted" style={{ fontSize: 11.5 }}>
              SIP 实时盘口、OPRA 期权逐笔与 L2 订单簿契约已预留。
            </div>
          )}
        </div>

        <div className="pop-section" style={{ paddingTop: 8 }}>
          <button
            type="button"
            className="text-link"
            style={{ paddingLeft: 0 }}
            onClick={() => {
              setDataQualityOpen(false);
              openWorkspace("settings");
            }}
          >
            查看完整数据源与契约 →
          </button>
        </div>
      </OriginAwarePopover>

      {/* Origin-Aware Popover 2: Clickable [E1] SEC & Market Evidence Citation */}
      <OriginAwarePopover
        open={Boolean(activeEvidencePop)}
        anchorEl={activeEvidencePop?.anchor ?? null}
        ariaLabel="客观证据原件核验"
        onClose={() => setActiveEvidencePop(null)}
      >
        {activeEvidencePop ? (
          <div className="pop-section">
            <div className="pop-title">
              证据核验 · {activeEvidencePop.ref.source_tier}
            </div>
            <div style={{ fontSize: 13, fontWeight: 600 }}>
              {activeEvidencePop.ref.evidence_id}
            </div>
            <div className="pop-kv-row" style={{ marginTop: 6 }}>
              <span className="pop-kv-key">来源通道</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.source_id}</span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">口径分类</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.venue_scope}</span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">因果可用时点</span>
              <span className="pop-kv-val">
                {fmtUtcShort(activeEvidencePop.ref.available_at_utc)}
              </span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">PIT 核验</span>
              <span className="pop-kv-val">
                {activeEvidencePop.ref.pit_verified ? "已验证" : "未验证"}
              </span>
            </div>
            <div className="pop-kv-row">
              <span className="pop-kv-key">版权约束</span>
              <span className="pop-kv-val">{activeEvidencePop.ref.copyright_class}</span>
            </div>
            {activeEvidencePop.ref.local_snapshot_sha256 ? (
              <div className="pop-hash">
                SHA-256: {activeEvidencePop.ref.local_snapshot_sha256}
              </div>
            ) : null}
          </div>
        ) : null}
      </OriginAwarePopover>
    </section>
  );
};

export default ResearchPage;
