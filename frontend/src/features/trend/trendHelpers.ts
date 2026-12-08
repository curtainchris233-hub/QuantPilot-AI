import type { ChanlunBar, ChanlunPreset, ReplayOutcome } from "@/lib/api";
import type { ChanlunLayerToggles } from "@/components/ChanlunChart";
import type { PillTone } from "@/components/ui";
import { atrSeries, bollingerSeries, emaSeries, kdjSeries, rsiSeries, smaSeries } from "@/lib/indicators";

export type LeftTab = "radar" | "alerts";

/**
 * K 线周期切换项。
 * 顺序与设计稿一致（日线 → 4小时 → 1小时 → 周线 → 月线），
 * `id` 必须保持后端既有取值（1d / 4h / 60m / 1wk / 1mo），不新增后端不支持的周期。
 */
export const INTERVAL_OPTIONS = [
  { id: "1d", label: "日线", period: "1y" },
  { id: "4h", label: "4小时", period: "180d" },
  { id: "60m", label: "1小时", period: "60d" },
  { id: "1wk", label: "周线", period: "5y" },
  { id: "1mo", label: "月线", period: "10y" },
] as const;

export const PRESET_OPTIONS: { id: ChanlunPreset; label: string; hint: string }[] = [
  { id: "practical", label: "实用新笔", hint: "至少 4 根合并 K 线成笔，兼顾灵敏与稳健（默认）" },
  { id: "strict", label: "严格五K", hint: "经典严格 5 合并 K 两阶段成笔 + 孤立分型跳过与去噪过滤" },
  { id: "loose", label: "敏锐短线", hint: "3 合并 K 快速成笔，适合宽基 ETF 或 60 分钟日内结构" },
];

export const LAYER_META: { key: keyof ChanlunLayerToggles; label: string; hint: string }[] = [
  { key: "fractals", label: "分型", hint: "包含处理后的顶底分型（顶▼/底▲）" },
  { key: "strokes", label: "笔(实/虚)", hint: "实线为已确认笔，虚线为未完成当下生长笔" },
  { key: "zhongshu", label: "中枢框", hint: "连续三笔重叠区间 [ZD, ZG] 矩形框与中枢级别演进" },
  { key: "signals", label: "买卖点", hint: "MACD 面积背驰与中枢离开回抽确认的 1/2/3 类买卖点及质量星标" },
  { key: "pending", label: "预判线", hint: "在主图右侧绘制下一次 1/2/3 类买卖点临界触发参考线" },
  { key: "planZones", label: "入场/风控带", hint: "当前结构计划给出的入场阴影带、止损线与 T1/T2 止盈线" },
  { key: "segments", label: "特征线段", hint: "高一级别特征序列线段（虚点靛蓝线，默认可按需开启）" },
];

/** 主图 MA 周期与配色（与设计稿一致：MA5 橙 / MA10 蓝 / MA20 紫 / MA60 绿）。 */
export const MA_PERIODS = [5, 10, 20, 60] as const;
export const MA_COLORS: Record<number, string> = {
  5: "#F59E0B",
  10: "#315CF5",
  20: "#8B5CF6",
  60: "#0EA472",
};

export function stanceTone(stance?: string | null): PillTone {
  if (stance === "BULLISH") return "positive";
  if (stance === "BEARISH") return "negative";
  if (stance === "NEUTRAL") return "caution";
  return "neutral";
}

export function stanceShort(stance?: string | null): string {
  if (stance === "BULLISH") return "偏多";
  if (stance === "BEARISH") return "偏空";
  if (stance === "NEUTRAL") return "震荡";
  return "未知";
}

export function planActionTone(action?: string | null): PillTone {
  if (action === "LONG_SETUP") return "positive";
  if (action === "SHORT_SETUP") return "negative";
  if (action === "WAIT_TRIGGER" || action === "WAIT_PULLBACK") return "accent";
  if (action === "AVOID_OR_REDUCE") return "negative";
  if (action === "OBSERVE_RANGE") return "caution";
  return "neutral";
}

export function outcomeMeta(outcome: ReplayOutcome): { label: string; tone: PillTone } {
  switch (outcome.status) {
    case "HIT_TARGET_2":
      return { label: "验证达标 · 触及第二止盈 T2", tone: "positive" };
    case "HIT_TARGET_1":
      return { label: "验证达标 · 先触及第一止盈 T1", tone: "positive" };
    case "HIT_STOP_LOSS":
      return { label: "触发风控 · 先触及止损防守位", tone: "negative" };
    case "ENTRY_NOT_TRIGGERED":
      return { label: "挂单未触发 · 未进入入场区间", tone: "caution" };
    case "OPEN_AT_END":
      return { label: "已入场 · 演进中未触止损/止盈", tone: "accent" };
    case "NO_ACTIVE_TRADE_PLAN":
      return { label: "当时计划观望 · 未建议开仓", tone: "neutral" };
    default:
      return { label: "已至最新 K 线", tone: "neutral" };
  }
}

export function severityTone(sev?: string | null): PillTone {
  if (sev === "HIGH") return "negative";
  if (sev === "MEDIUM") return "caution";
  return "accent";
}

/* ====================================================================== */
/* 数值与单位格式化（缺失统一写「不可用」，绝不填 0）                       */
/* ====================================================================== */

export const UNAVAILABLE = "不可用";

export function isFiniteNumber(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** 成交量：中文单位（万/亿），与设计稿「4,328.76万」一致；无数据返回「不可用」。 */
export function fmtVolumeZh(v?: number | null): string {
  if (!isFiniteNumber(v)) return UNAVAILABLE;
  const abs = Math.abs(v);
  if (abs >= 1e8) return `${(v / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) {
    return `${(v / 1e4).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}万`;
  }
  return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
}

export function fmtSigned(value?: number | null, digits = 2): string {
  if (!isFiniteNumber(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;
}

/* ====================================================================== */
/* 技术指标：全部由后端返回的真实 K 线收盘价本地计算，口径写在界面文案里      */
/* ====================================================================== */

/** 简单移动平均：统一走 @/lib/indicators（窗口未满 = null，绝不用 0 填充）。 */
export function computeMaSeries(values: (number | null)[], period: number): (number | null)[] {
  if (period <= 0) return new Array(values.length).fill(null);
  return smaSeries(values, period);
}

export type MaSnapshot = {
  series: Record<number, (number | null)[]>;
  latest: Record<number, number | null>;
};

export function computeMaSnapshot(bars: ChanlunBar[]): MaSnapshot {
  const closes = bars.map((b) => (isFiniteNumber(b.close) ? b.close : null));
  const series: Record<number, (number | null)[]> = {};
  const latest: Record<number, number | null> = {};
  for (const period of MA_PERIODS) {
    const s = computeMaSeries(closes, period);
    series[period] = s;
    latest[period] = s.length > 0 ? s[s.length - 1] ?? null : null;
  }
  return { series, latest };
}

/** 均线排列判断（多头/空头/交织），仅使用真实计算出的 MA5/MA10/MA20。 */
export function describeMaAlignment(latest: Record<number, number | null>): {
  label: string;
  tone: "positive" | "negative" | "neutral";
} {
  const ma5 = latest[5];
  const ma10 = latest[10];
  const ma20 = latest[20];
  if (!isFiniteNumber(ma5) || !isFiniteNumber(ma10) || !isFiniteNumber(ma20)) {
    return { label: UNAVAILABLE, tone: "neutral" };
  }
  if (ma5 > ma10 && ma10 > ma20) {
    return { label: "多头排列（MA5 > MA10 > MA20）", tone: "positive" };
  }
  if (ma5 < ma10 && ma10 < ma20) {
    return { label: "空头排列（MA5 < MA10 < MA20）", tone: "negative" };
  }
  return { label: "均线交织（方向未明）", tone: "neutral" };
}

/**
 * EMA(period)：与后端一致 = ewm(span=period, adjust=False, min_periods=period)，
 * 即递归从首根开始、预热满 period 根才输出（此前是"前 period 根算术均值"播种，与后端不同）。
 */
export function computeEmaSeries(closes: (number | null)[], period: number): (number | null)[] {
  if (period <= 0) return new Array(closes.length).fill(null);
  return emaSeries(closes, period);
}

export type BollingerSeries = {
  mid: (number | null)[];
  upper: (number | null)[];
  lower: (number | null)[];
};

/** BOLL(period, mult)：标准差用总体标准差 ddof=0，与后端 bollinger_bands 一致。 */
export function computeBollingerSeries(
  closes: (number | null)[],
  period = 20,
  mult = 2,
): BollingerSeries {
  if (period <= 1) {
    const empty: (number | null)[] = new Array(closes.length).fill(null);
    return { mid: empty, upper: [...empty], lower: [...empty] };
  }
  const bands = bollingerSeries(closes, period, mult);
  return { mid: bands.mid, upper: bands.upper, lower: bands.lower };
}

export type KdjSeries = {
  k: (number | null)[];
  d: (number | null)[];
  j: (number | null)[];
};

/**
 * 逐根 KDJ(n, kSmooth, dSmooth) 序列：统一走 @/lib/indicators（与后端 kdj 同口径）。
 * 一字板导致 rsv 分母为 0 时该根为 null（不用 50 冒充中性值），K/D 按 pandas ewm 语义延续。
 */
export function computeKdjSeries(
  bars: ChanlunBar[],
  n = 9,
  kSmooth = 3,
  dSmooth = 3,
): KdjSeries {
  const kdj = kdjSeries(bars, n, kSmooth, dSmooth);
  return { k: kdj.k, d: kdj.d, j: kdj.j };
}

/** 逐根 ATR(period)：Wilder 平滑 + SMA 播种，与后端 atr 一致（此前首根 TR 被跳过）。 */
export function computeAtrSeries(bars: ChanlunBar[], period = 14): (number | null)[] {
  return atrSeries(bars, period);
}

/**
 * RSI(period)：Wilder 平滑，与后端一致 = ewm(alpha=1/period, adjust=False, min_periods=period)。
 * 退化行情按后端约定：横盘 → 50（不是超买 100）、纯涨 → 100、纯跌 → 0。
 */
export function computeRsiSeries(closes: (number | null)[], period = 14): (number | null)[] {
  return rsiSeries(closes, period);
}

export type KdjSnapshot = {
  k: number | null;
  d: number | null;
  j: number | null;
  kPrev: number | null;
};

/**
 * KDJ 读数快照：与 computeKdjSeries 同一序列，取"最后一根 K 线"的值（预热期 = null）。
 * 修正点：不再用 K/D 初值 50 伪造前 16 根，也不再把一字板 rsv 当 50。
 */
export function computeKdjSnapshot(
  bars: ChanlunBar[],
  n = 9,
  kSmooth = 3,
  dSmooth = 3,
): KdjSnapshot {
  if (bars.length === 0) return { k: null, d: null, j: null, kPrev: null };
  const kdj = kdjSeries(bars, n, kSmooth, dSmooth);
  const last = bars.length - 1;
  const prev = last - 1;
  return {
    k: isFiniteNumber(kdj.k[last]) ? kdj.k[last] : null,
    d: isFiniteNumber(kdj.d[last]) ? kdj.d[last] : null,
    j: isFiniteNumber(kdj.j[last]) ? kdj.j[last] : null,
    kPrev: prev >= 0 && isFiniteNumber(kdj.k[prev]) ? kdj.k[prev] : null,
  };
}

export function momentumMeta(rsi: number | null): { label: string; tone: PillTone } {
  if (!isFiniteNumber(rsi)) return { label: UNAVAILABLE, tone: "neutral" };
  if (rsi >= 70) return { label: "超买", tone: "negative" };
  if (rsi >= 55) return { label: "中性偏强", tone: "positive" };
  if (rsi >= 45) return { label: "中性", tone: "neutral" };
  if (rsi >= 30) return { label: "中性偏弱", tone: "caution" };
  return { label: "超卖", tone: "positive" };
}

export function macdMeta(hist: number | null, dif: number | null, dea: number | null): {
  label: string;
  tone: PillTone;
} {
  if (!isFiniteNumber(hist) || !isFiniteNumber(dif) || !isFiniteNumber(dea)) {
    return { label: UNAVAILABLE, tone: "neutral" };
  }
  if (hist > 0 && dif > dea) return { label: "多头", tone: "positive" };
  if (hist < 0 && dif < dea) return { label: "空头", tone: "negative" };
  return { label: "收敛", tone: "caution" };
}

export function kdjMeta(k: number | null): { label: string; tone: PillTone } {
  if (!isFiniteNumber(k)) return { label: UNAVAILABLE, tone: "neutral" };
  if (k >= 80) return { label: "高位", tone: "caution" };
  if (k <= 20) return { label: "低位", tone: "accent" };
  return { label: "中位", tone: "neutral" };
}

export type MomentumSnapshot = {
  rsi: { value: number | null; delta: number | null };
  macd: { hist: number | null; dif: number | null; dea: number | null; delta: number | null };
  kdj: { k: number | null; d: number | null; j: number | null; delta: number | null };
  volume: { ma5: number | null; ma10: number | null; latest: number | null };
  ma: MaSnapshot;
  barsCount: number;
};

/**
 * 一次算好右栏与指标详情需要的全部派生指标。
 * 所有输入都是当前标的、当前周期的真实 K 线；不缺数据时不给 0。
 */
export function computeMomentumSnapshot(bars: ChanlunBar[]): MomentumSnapshot {
  const closes = bars.map((b) => (isFiniteNumber(b.close) ? b.close : null));
  const volumes = bars.map((b) => (isFiniteNumber(b.volume) ? b.volume : null));
  const ma = computeMaSnapshot(bars);
  const rsiSeries = computeRsiSeries(closes, 14);
  const kdj = computeKdjSnapshot(bars);
  const lastIdx = bars.length - 1;
  const prevIdx = lastIdx - 1;
  const lastBar = bars[lastIdx];
  const prevBar = prevIdx >= 0 ? bars[prevIdx] : null;
  const rsiValue = lastIdx >= 0 ? rsiSeries[lastIdx] ?? null : null;
  const rsiPrev = prevIdx >= 0 ? rsiSeries[prevIdx] ?? null : null;
  const volMa5 = computeMaSeries(volumes, 5);
  const volMa10 = computeMaSeries(volumes, 10);
  return {
    rsi: {
      value: rsiValue,
      delta: isFiniteNumber(rsiValue) && isFiniteNumber(rsiPrev) ? rsiValue - rsiPrev : null,
    },
    macd: {
      hist: lastBar && isFiniteNumber(lastBar.macd_hist) ? lastBar.macd_hist : null,
      dif: lastBar && isFiniteNumber(lastBar.dif) ? lastBar.dif : null,
      dea: lastBar && isFiniteNumber(lastBar.dea) ? lastBar.dea : null,
      delta:
        lastBar && prevBar && isFiniteNumber(lastBar.macd_hist) && isFiniteNumber(prevBar.macd_hist)
          ? lastBar.macd_hist - prevBar.macd_hist
          : null,
    },
    kdj: {
      k: kdj.k,
      d: kdj.d,
      j: kdj.j,
      delta:
        isFiniteNumber(kdj.k) && isFiniteNumber(kdj.kPrev) ? kdj.k - kdj.kPrev : null,
    },
    volume: {
      ma5: volMa5[lastIdx] ?? null,
      ma10: volMa10[lastIdx] ?? null,
      latest: lastBar && isFiniteNumber(lastBar.volume) ? lastBar.volume : null,
    },
    ma,
    barsCount: bars.length,
  };
}

/* ====================================================================== */
/* 关键价位：压力位＝近 N 根最高，支撑位＝MA20，强支撑＝MA60（全部真实计算）  */
/* ====================================================================== */

export type KeyLevelItem = {
  key: "resistance" | "support" | "strongSupport";
  label: string;
  price: number | null;
  hint: string;
  tone: "negative" | "positive";
};

export function computeKeyLevels(
  bars: ChanlunBar[],
  ma: Record<number, number | null>,
  window = 20,
): KeyLevelItem[] {
  let recentHigh: number | null = null;
  const start = Math.max(0, bars.length - window);
  for (let i = start; i < bars.length; i += 1) {
    const high = bars[i]?.high;
    if (!isFiniteNumber(high)) continue;
    if (recentHigh === null || high > recentHigh) recentHigh = high;
  }
  return [
    {
      key: "resistance",
      label: "压力位",
      price: recentHigh,
      hint: `近 ${window} 根最高，短期阻力`,
      tone: "negative",
    },
    {
      key: "support",
      label: "支撑位",
      price: ma[20] ?? null,
      hint: "MA20 支撑，短线关键",
      tone: "positive",
    },
    {
      key: "strongSupport",
      label: "强支撑",
      price: ma[60] ?? null,
      hint: "MA60 支撑，中期防守",
      tone: "positive",
    },
  ];
}

/* ====================================================================== */
/* 信号后续表现：信号出现价之后第 N 根 K 线收盘的相对涨跌（真实回算）        */
/* ====================================================================== */

export type ForwardPerformance = {
  pct: number | null;
  bars: number;
  label: string;
};

export function computeForwardPerformance(
  bars: ChanlunBar[],
  barIdx: number,
  entryPrice: number,
  horizon = 10,
): ForwardPerformance {
  const targetIdx = barIdx + horizon;
  if (
    !isFiniteNumber(barIdx) ||
    !isFiniteNumber(entryPrice) ||
    entryPrice <= 0 ||
    targetIdx >= bars.length
  ) {
    return { pct: null, bars: horizon, label: `未满 ${horizon} 根` };
  }
  const close = bars[targetIdx]?.close;
  if (!isFiniteNumber(close)) {
    return { pct: null, bars: horizon, label: `未满 ${horizon} 根` };
  }
  return {
    pct: ((close - entryPrice) / entryPrice) * 100,
    bars: horizon,
    label: `${horizon} 根`,
  };
}
