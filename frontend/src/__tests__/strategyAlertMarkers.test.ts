import { describe, expect, it, vi } from "vitest";
import type {
  Bar,
  EngineSignalTriggerItem,
  EngineSubscriptionTriggersResponse,
} from "@/lib/api";
import {
  fetchStrategyAlertTriggerRange,
  mapStrategyAlertTriggersToBars,
  strategyAlertCoverageNotice,
  STRATEGY_ALERT_PAGE_SIZE,
} from "@/features/stock/strategyAlertMarkers";

function trigger(id: number, barLabel: string, timeframe: string): EngineSignalTriggerItem {
  return {
    id,
    subscription_id: 42,
    source_kind: "strategy_source",
    source_ref: "7",
    symbol: "NVDA",
    symbol_name: "NVIDIA",
    direction: "BUY",
    trigger_price: 100 + id,
    bar_label: barLabel,
    title_zh: `提醒 ${id}`,
    reason_zh: "条件命中",
    invalidation_hint_zh: "条件失效",
    metadata: {},
    created_at: "2026-12-09T16:00:00Z",
    timeframe,
  };
}

function bar(date: string, close: number): Bar {
  return { date, open: close, high: close, low: close, close, volume: 1000 };
}

function pageResponse(
  triggers: EngineSignalTriggerItem[],
  total: number,
  offset: number,
  limit: number,
  hasMore: boolean,
): EngineSubscriptionTriggersResponse {
  return {
    total,
    limit,
    offset,
    has_more: hasMore,
    filters: { subscription_id: 42, symbol: "NVDA" },
    triggers,
  };
}

describe("当前图区提醒分页", () => {
  it("按后端返回行数逐页取全，并明确使用 500 条分页", async () => {
    const rows = Array.from({ length: 1024 }, (_, index) =>
      trigger(index + 1, `2026-12-09 10:${String(index % 60).padStart(2, "0")}:00`, "60m"),
    );
    const calls: number[] = [];
    const fetcher = vi.fn(async (_subscriptionId: number, params: { limit: number; offset: number }) => {
      calls.push(params.offset);
      const page = rows.slice(params.offset, params.offset + params.limit);
      const next = params.offset + page.length;
      return pageResponse(page, rows.length, params.offset, params.limit, next < rows.length);
    });

    const result = await fetchStrategyAlertTriggerRange(
      42,
      { symbol: "NVDA", start: "2026-12-01", end: "2026-12-09" },
      fetcher,
    );

    expect(STRATEGY_ALERT_PAGE_SIZE).toBe(500);
    expect(calls).toEqual([0, 500, 1000]);
    expect(result.loaded).toBe(1024);
    expect(result.total).toBe(1024);
    expect(result.pages).toBe(3);
    expect(result.truncated).toBe(false);
  });

  it("达到防失控页数上限时保留已读数据并返回明确截断原因", async () => {
    const fetcher = vi.fn(async (_subscriptionId: number, params: { limit: number; offset: number }) => {
      const page = Array.from({ length: params.limit }, (_, index) =>
        trigger(params.offset + index + 1, "2026-12-09 10:00:00", "60m"),
      );
      return pageResponse(page, 2_000, params.offset, params.limit, true);
    });

    const result = await fetchStrategyAlertTriggerRange(
      42,
      { symbol: "NVDA" },
      fetcher,
      { pageSize: 500, maxPages: 2, maxTriggers: 2_000 },
    );

    expect(result.loaded).toBe(1_000);
    expect(result.total).toBe(2_000);
    expect(result.pages).toBe(2);
    expect(result.truncated).toBe(true);
    expect(result.guardReason).toBe("PAGE_LIMIT");
    expect(
      strategyAlertCoverageNotice(result, {
        markers: [],
        loadedTriggerCount: result.loaded,
        matchedTriggerCount: 0,
        unmatchedTriggerCount: result.loaded,
        groupedMarkerCount: 0,
      }),
    ).toContain("已加载 1000 条");
  });
});

describe("提醒周期映射到当前图表 K 线", () => {
  it.each([
    ["1d", "2026-12-09"],
    ["1wk", "2026-12-11"],
  ])("%s 提醒在小时图落到对应交易日最后一根 K 线", (timeframe, label) => {
    const bars = [
      bar("2026-12-09 09:30:00", 100),
      bar("2026-12-09 10:30:00", 101),
      bar("2026-12-09 15:30:00", 102),
      bar("2026-12-11 09:30:00", 110),
      bar("2026-12-11 15:30:00", 111),
    ];

    const result = mapStrategyAlertTriggersToBars(
      [trigger(1, label, timeframe)],
      bars,
      "1h",
    );

    expect(result.markers).toHaveLength(1);
    expect(result.markers[0].bar_date).toBe(
      label === "2026-12-09" ? "2026-12-09 15:30:00" : "2026-12-11 15:30:00",
    );
    expect(result.markers[0].bar_index).toBe(label === "2026-12-09" ? 2 : 4);
  });

  it("小时提醒在日线图归入当日，同一日多条只生成一个图区标记", () => {
    const result = mapStrategyAlertTriggersToBars(
      [
        trigger(1, "2026-12-09 10:30:00", "60m"),
        trigger(2, "2026-12-09 14:30:00", "60m"),
      ],
      [bar("2026-12-09", 104)],
      "1d",
    );

    expect(result.markers).toHaveLength(1);
    expect(result.markers[0].bar_date).toBe("2026-12-09");
    expect(result.markers[0].signal_name_zh).toContain("同日 2 条提醒");
    expect(result.matchedTriggerCount).toBe(2);
    expect(result.groupedMarkerCount).toBe(1);
  });

  it("日内提醒在同一天的小时图选择时间最近的 K 线", () => {
    const result = mapStrategyAlertTriggersToBars(
      [trigger(1, "2026-12-09 09:55:00", "60m")],
      [
        bar("2026-12-09 09:30:00", 100),
        bar("2026-12-09 10:30:00", 101),
      ],
      "1h",
    );

    expect(result.markers).toHaveLength(1);
    expect(result.markers[0].bar_date).toBe("2026-12-09 09:30:00");
  });

  it("超出合理时间跨度的提醒不会被强行贴到无关 K 线", () => {
    const result = mapStrategyAlertTriggersToBars(
      [trigger(1, "2025-01-02", "1d")],
      [bar("2026-12-09", 104)],
      "1d",
    );

    expect(result.markers).toHaveLength(0);
    expect(result.unmatchedTriggerCount).toBe(1);
  });
});
