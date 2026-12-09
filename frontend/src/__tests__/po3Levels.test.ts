import { describe, expect, it } from "vitest";
import { LineStyle } from "lightweight-charts";
import { selectChartLevels, type Po3LevelLike } from "@/lib/po3Levels";

const levels: Po3LevelLike[] = [
  { kind: "PREV_DAY_HIGH", price: 110, role: "resistance", strength: 60 },
  { kind: "PREV_DAY_LOW", price: 90, role: "support", strength: 60 },
  { kind: "SWING_HIGH", price: 108, role: "resistance", strength: 55 },
  { kind: "SWING_LOW", price: 92, role: "support", strength: 55 },
  { kind: "EQUAL_HIGHS", price: 112, role: "resistance", strength: 75, swept_at: "2026-12-01" },
  { kind: "RANGE_20D_HIGH", price: 130, role: "resistance", strength: 50 },
  { kind: "RANGE_20D_LOW", price: 80, role: "support", strength: 50 },
];

describe("PO3 结构位 → 图表价格线", () => {
  it("只取现价上下最近各 3 条，老的远处结构不画", () => {
    const lines = selectChartLevels(levels, 100, { maxPerSide: 3 });
    expect(lines.map((line) => line.price)).toEqual([108, 110, 112, 92, 90, 80]);
    expect(lines).toHaveLength(6);
  });

  it("同价位去重，保留强度更高的那条", () => {
    const lines = selectChartLevels(
      [
        { kind: "SWING_HIGH", price: 110, role: "resistance", strength: 40 },
        { kind: "EQUAL_HIGHS", price: 110.00001, role: "resistance", strength: 80 },
      ],
      100,
    );
    expect(lines).toHaveLength(1);
    expect(lines[0].lineWidth).toBe(2);
    expect(lines[0].kind).toBe("EQUAL_HIGHS");
  });

  it("盘中时段位有独立标签：开盘区间 / 亚盘 / 午夜开盘", () => {
    const lines = selectChartLevels(
      [
        { kind: "SESSION_OPEN_HIGH", price: 105, role: "resistance", strength: 55 },
        { kind: "SESSION_ASIA_LOW", price: 95, role: "support", strength: 55 },
        { kind: "SESSION_MIDNIGHT_OPEN", price: 100, role: "pivot", strength: 55 },
      ],
      100,
    );
    expect(lines.find((line) => line.kind === "SESSION_OPEN_HIGH")?.title).toBe("开盘高");
    expect(lines.find((line) => line.kind === "SESSION_ASIA_LOW")?.title).toBe("亚盘低");
  });

  it("破位后的顶底互换标注为反压，不冒充同向信号", () => {
    const lines = selectChartLevels(
      [
        { kind: "PREV_DAY_LOW", price: 120, role: "resistance", strength: 60 },
        { kind: "SWING_HIGH", price: 80, role: "support", strength: 60 },
      ],
      100,
    );
    expect(lines.find((line) => line.price === 120)?.title).toBe("前日低·反压");
    expect(lines.find((line) => line.price === 80)?.title).toBe("摆动高·反压");
  });

  it("非法价位被丢弃，且没有现价时按强度挑", () => {
    const lines = selectChartLevels(
      [
        { kind: "PREV_DAY_HIGH", price: Number.NaN, role: "resistance" },
        { kind: "PREV_DAY_LOW", price: 0, role: "support" },
        { kind: "SWING_HIGH", price: 110, role: "resistance", strength: 30 },
      ],
      null,
    );
    expect(lines).toHaveLength(1);
    expect(lines[0].price).toBe(110);
  });

  it("线型与文案表达来源：前日虚线、等高虚点线、已扫标注", () => {
    const lines = selectChartLevels(levels, 100, { isDark: true });
    const pdh = lines.find((line) => line.kind === "PREV_DAY_HIGH")!;
    const equal = lines.find((line) => line.kind === "EQUAL_HIGHS")!;
    expect(pdh.lineStyle).toBe(LineStyle.Dashed);
    expect(pdh.title).toBe("前日高");
    expect(equal.lineStyle).toBe(LineStyle.Dotted);
    // 等高在现价上方、role=resistance，属于同向阻力，不标"反压"
    expect(equal.title).toBe("等高池·已扫");
    expect(pdh.color).toMatch(/^#/);
  });
});
