import { describe, expect, it } from "vitest";
import type { TrendTimeframeItem } from "../lib/api";
import {
  chartTabForInterval,
  timeframePrimaryText,
  timeframeSecondaryText,
  timeframeTrendLabel,
  trendPillTone,
} from "../features/stock/timeframeSummary";

const available: TrendTimeframeItem = {
  interval: "1d",
  label_zh: "日线",
  available: true,
  reason_zh: null,
  bars_count: 252,
  last_closed_at: "2026-12-09",
  close: 150.57,
  trend: { state: "BEAR", label_zh: "空头排列" },
  momentum: { state: "BEAR", label_zh: "动量偏弱", rsi14: 38.24 },
  volatility: { state: "MEASURED", label_zh: "ATR14 2.10%", atr14: 3.16, atr14_pct: 2.1 },
  structure: { state: "DOWNTREND", label_zh: "高低点同步下移" },
  quality: "OK",
};

const unavailable: TrendTimeframeItem = {
  interval: "4h",
  label_zh: "4 小时",
  available: false,
  reason_zh: "港股午间休市让 240 分钟桶无法与小时线对齐，4 小时周期不提供。",
  bars_count: 1,
  last_closed_at: null,
  close: null,
  trend: {},
  momentum: {},
  volatility: {},
  structure: {},
  quality: "UNAVAILABLE",
};

describe("ST-02 多周期分析展示", () => {
  it("周期与图表页签一一对应", () => {
    expect(chartTabForInterval("1d")).toBe("day");
    expect(chartTabForInterval("4h")).toBe("4h");
    expect(chartTabForInterval("1h")).toBe("1h");
    expect(chartTabForInterval("2h")).toBeNull();
  });

  it("可用周期显示真实收盘/RSI/ATR，不显示占位符", () => {
    const text = timeframePrimaryText(available);
    expect(text).toContain("收盘 150.57");
    expect(text).toContain("RSI14 38.2");
    expect(text).toContain("ATR14 2.10%");
  });

  it("不可用周期只显示原因，不拿 0 或默认值冒充分析", () => {
    const text = timeframePrimaryText(unavailable);
    expect(text).toContain("港股午间休市");
    expect(text).not.toContain("收盘");
    expect(text).not.toContain("RSI");
    expect(text).not.toContain("0.00");
    expect(timeframeTrendLabel(unavailable)).toBe("不可用");
  });

  it("次行披露闭合时间与样本数；不可用周期不编时间", () => {
    expect(timeframeSecondaryText(available)).toBe("闭合至 2026-12-09 · 样本 252 根");
    expect(timeframeSecondaryText(unavailable)).toBe("已取到 1 根，不足以形成结论");
    expect(
      timeframeSecondaryText({ ...available, last_closed_at: null }),
    ).toBe("闭合时间未提供 · 样本 252 根");
  });

  it("趋势标签与颜色只来自后端状态", () => {
    expect(timeframeTrendLabel(available)).toBe("空头排列");
    expect(trendPillTone("BEAR")).toBe("negative");
    expect(trendPillTone("BULL")).toBe("positive");
    expect(trendPillTone("WAT")).toBe("neutral");
  });
});
