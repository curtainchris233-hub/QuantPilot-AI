import type { ModelCardWindowObj } from "@/lib/api/analytics";
import type { PillTone } from "@/components/ui";

export type ResearchHubTab = "quant" | "research" | "ml_5y";

export const FEATURE_LABELS_ZH: Record<string, string> = {
  ret_1d: "1日动量收益",
  ret_3d: "3日短线动量",
  ret_5d: "5日波段动量",
  ret_10d: "10日趋势动量",
  ret_20d: "20日中期动量",
  ret_60d: "60日季度动量",
  dist_ma20_pct: "偏离 MA20 百分比",
  dist_ma60_pct: "偏离 MA60 百分比",
  rsi_14_norm: "RSI-14 强弱分位",
  macd_hist_pct: "价格归一 MACD 柱%",
  bb_width_pct: "布林带开口宽度%",
  bb_pos: "布林带通道位置",
  adx_14_norm: "ADX-14 趋势强度",
  stoch_k_norm: "Stoch-K 随机摆动",
  atr_pct_14: "14日归一化 ATR%",
  vol_ratio_5_20: "5/20日量能比",
  obv_slope_20d: "20日 OBV 能量潮斜率",
  range_pos_60d: "60日区间分位",
  rel_alpha_5d: "5日相对基准超额",
  rel_alpha_20d: "20日相对基准超额",
  macro_bench_ret_20d: "大盘基准 20日趋势",
  macro_bench_above_ma50: "大盘站上 MA50 状态",
  macro_vix_level_norm: "VIX 恐慌水位偏离",
  macro_vix_term_ratio: "VIX / VIX3M 期限比",
  of_clv_delta_z_20d: "20日单根净 Delta Z",
  of_cvd_drift_z_5d: "5日累计 CVD 漂移 Z",
  of_absorption_10d: "10日价量背离吸收度",
  of_vol_imbalance_5d: "5日主动买卖失衡度",
};

export function finiteNum(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

export function safeFixed(val: unknown, digits = 2, fallback = "—"): string {
  const n = finiteNum(val);
  return n === null ? fallback : n.toFixed(digits);
}

export function safeLocale(val: unknown, fallback = "—"): string {
  const n = finiteNum(val);
  return n === null ? fallback : n.toLocaleString("en-US");
}

/**
 * Safely render backend ModelCard train_window / oos_window which may be either a plain string
 * or a structured ModelCardWindow object ({ start_date, end_date, sample_count, embargo_days }).
 * Prevents Minified React Error #31 ("Objects are not valid as a React child").
 */
export function formatModelCardWindow(
  win: string | ModelCardWindowObj | null | undefined,
  fallback: string,
): string {
  if (!win) return fallback;
  if (typeof win === "string") return win.trim() || fallback;
  if (typeof win === "object") {
    const start = typeof win.start_date === "string" && win.start_date.trim() ? win.start_date.trim() : null;
    const end = typeof win.end_date === "string" && win.end_date.trim() ? win.end_date.trim() : null;
    const sampleCount = finiteNum(win.sample_count);
    const embargoDays = finiteNum(win.embargo_days);
    if (start && end) {
      return sampleCount && sampleCount > 0
        ? `${start} ~ ${end} (${sampleCount.toLocaleString("en-US")})`
        : `${start} ~ ${end}`;
    }
    if (sampleCount && sampleCount > 0) {
      return embargoDays != null
        ? `${sampleCount.toLocaleString("en-US")} 样本 · ${embargoDays}日隔离`
        : `${sampleCount.toLocaleString("en-US")} 样本`;
    }
    if (embargoDays != null) {
      return `${fallback} (${embargoDays}日隔离)`;
    }
  }
  return fallback;
}

export function directionTone(dir?: string): PillTone {
  if (dir === "BULLISH_SWING") return "positive";
  if (dir === "BEARISH_RISK") return "negative";
  if (dir === "CAUTIOUS_HOLD") return "caution";
  return "neutral";
}

export function qualityGateTone(status?: string, passed?: boolean): PillTone {
  if (passed) return "positive";
  if (status === "WEAK_EDGE") return "caution";
  if (status === "FAILED_VALIDATION") return "negative";
  return "neutral";
}
