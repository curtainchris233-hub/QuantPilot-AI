/**
 * PO3 结构位 → 图表价格线。
 *
 * 只做"挑最近的几条 + 统一颜色/线型"，不发明价位：
 * - 价位全部来自后端 /api/market/po3-levels 的真实 K 线高低点；
 * - 图上最多显示现价上下各 3 条，避免把老结构全画上去变成一堵墙；
 * - 线型表达来源：前日高/低虚线、等高/等低点线、摆动点实线。
 */

import { LineStyle } from "lightweight-charts";

export type Po3LevelLike = {
  kind?: string;
  label_zh?: string;
  price?: number | null;
  role?: string | null;
  strength?: number | null;
  swept_at?: string | null;
  sweep_direction?: string | null;
};

export type ChartSrLine = {
  price: number;
  title: string;
  color: string;
  lineWidth: 1 | 2;
  lineStyle: LineStyle;
  kind: string;
  role: string;
};

const SHORT_LABEL: Record<string, string> = {
  PREV_DAY_HIGH: "前日高",
  PREV_DAY_LOW: "前日低",
  PREV_DAY_CLOSE: "前收",
  RANGE_20D_HIGH: "20日高",
  RANGE_20D_LOW: "20日低",
  SWING_HIGH: "摆动高",
  SWING_LOW: "摆动低",
  EQUAL_HIGHS: "等高池",
  EQUAL_LOWS: "等低池",
  SESSION_OPEN_HIGH: "开盘高",
  SESSION_OPEN_LOW: "开盘低",
  SESSION_ASIA_HIGH: "亚盘高",
  SESSION_ASIA_LOW: "亚盘低",
  SESSION_MIDNIGHT_OPEN: "午夜开",
};

function shortTitle(level: Po3LevelLike): string {
  const kind = String(level.kind || "");
  const role = String(level.role || "pivot");
  const base = SHORT_LABEL[kind] || String(level.label_zh || "结构位").slice(0, 8);
  // 破位后顶底互换：原来的支撑变成反压（或反过来），必须写清，避免看成同向信号
  const flipped =
    (role === "resistance" && (kind.includes("LOW") || kind === "EQUAL_LOWS")) ||
    (role === "support" && (kind.includes("HIGH") || kind === "EQUAL_HIGHS"));
  const suffix = flipped ? "·反压" : level.swept_at ? "·已扫" : "";
  return `${base}${suffix}`;
}

function lineStyleFor(kind: string): LineStyle {
  if (kind.startsWith("EQUAL_")) return LineStyle.Dotted;
  if (kind.startsWith("PREV_DAY_")) return LineStyle.Dashed;
  return LineStyle.Solid;
}

function colorFor(role: string, isDark: boolean): string {
  if (role === "resistance") return isDark ? "#fbbf24" : "#b45309";
  if (role === "support") return isDark ? "#38bdf8" : "#0369a1";
  return isDark ? "#94a3b8" : "#475569";
}

export function selectChartLevels(
  levels: Po3LevelLike[] | null | undefined,
  lastClose: number | null | undefined,
  opts?: { isDark?: boolean; maxPerSide?: number },
): ChartSrLine[] {
  const isDark = Boolean(opts?.isDark);
  const maxPerSide = Math.max(1, Math.min(6, opts?.maxPerSide ?? 3));
  const valid = (levels || []).filter((level): level is Po3LevelLike & { price: number } => {
    const price = Number(level?.price);
    return Number.isFinite(price) && price > 0;
  });

  // 同价位去重，保留强度更高的一条
  const byPrice = new Map<number, Po3LevelLike & { price: number }>();
  for (const level of valid) {
    const key = Math.round(level.price * 10000) / 10000;
    const existing = byPrice.get(key);
    if (!existing || Number(level.strength || 0) > Number(existing.strength || 0)) {
      byPrice.set(key, level);
    }
  }
  const unique = Array.from(byPrice.values());
  const close = Number(lastClose);
  const hasClose = Number.isFinite(close) && close > 0;

  let chosen = unique;
  if (hasClose) {
    const above = unique
      .filter((level) => level.price > close)
      .sort((a, b) => a.price - b.price)
      .slice(0, maxPerSide);
    const below = unique
      .filter((level) => level.price < close)
      .sort((a, b) => b.price - a.price)
      .slice(0, maxPerSide);
    chosen = [...above, ...below];
  } else {
    chosen = unique
      .slice()
      .sort((a, b) => Number(b.strength || 0) - Number(a.strength || 0))
      .slice(0, maxPerSide * 2);
  }

  return chosen.map((level) => {
    const kind = String(level.kind || "");
    const role = String(level.role || "pivot");
    const strength = Number(level.strength || 0);
    return {
      price: Number(level.price),
      title: shortTitle(level),
      color: colorFor(role, isDark),
      lineWidth: strength >= 70 ? 2 : 1,
      lineStyle: lineStyleFor(kind),
      kind,
      role,
    };
  });
}
