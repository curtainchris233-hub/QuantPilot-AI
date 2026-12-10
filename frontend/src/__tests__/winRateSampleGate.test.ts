import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "../features/signals/signalTabs";

/**
 * Q-07：少于 10 笔已结算样本不展示胜率百分比（全站统一），
 * 页面必须使用共享格式化函数，不能各自 `.toFixed()`。
 */
describe("胜率样本门槛", () => {
  it("9 笔不给百分比，10 笔才给", () => {
    expect(MIN_WIN_RATE_SAMPLES).toBe(10);
    expect(formatWinRateText(70, 9)).toBeNull();
    expect(formatWinRateText(70, 10)).not.toBeNull();
  });

  it("缺失胜率或样本时返回 null，而不是 0%", () => {
    expect(formatWinRateText(null, 20)).toBeNull();
    expect(formatWinRateText(70, null)).toBeNull();
    expect(formatWinRateText(70, 0)).toBeNull();
  });

  const read = (rel: string) => fs.readFileSync(path.resolve(__dirname, rel), "utf-8");

  it("缠论统计与回放面板使用共享门槛，不再裸 toFixed 胜率", () => {
    for (const rel of [
      "../features/trend/ChanlunEventStudyCard.tsx",
      "../features/trend/TrendReplayPanel.tsx",
      "../features/strategy/StrategyDiagnosticsTabs.tsx",
    ]) {
      const src = read(rel);
      expect(src).toContain("formatWinRateText");
      expect(src).not.toMatch(/win_rate_\w+\.toFixed\(/);
      expect(src).not.toMatch(/fmtRate\(f\.oos_win_rate_pct\)/);
    }
  });
});
