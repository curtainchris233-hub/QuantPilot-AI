import type { ChanlunPreset, ReplayOutcome } from "@/lib/api";
import type { ChanlunLayerToggles } from "@/components/ChanlunChart";
import type { PillTone } from "@/components/ui";

export type LeftTab = "radar" | "alerts";

export const INTERVAL_OPTIONS = [
  { id: "1wk", label: "周线", period: "5y" },
  { id: "1d", label: "日线", period: "1y" },
  { id: "4h", label: "4小时", period: "180d" },
  { id: "60m", label: "60分钟", period: "60d" },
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
