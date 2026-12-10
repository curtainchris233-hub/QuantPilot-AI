import { describe, expect, it } from "vitest";
import {
  deriveMarketStatuses,
  filterWatchlistByMarket,
  selectHomeOpportunityRows,
  selectHomeRiskRows,
  summarizeMarketStatuses,
  type HomeSignalLike,
} from "../features/home/homeTruthfulness";

/**
 * 首页真实性回归（HOME-01 / HOME-02 / HOME-03）。
 * 这些断言对应的都是过去真实发生过的错误：
 * 1. 加密实时 → 整页被标成「实时行情」，美股收盘价被误当实时；
 * 2. 没有正式信号时用涨跌异动充数；
 * 3. 清仓/减仓被统一写成「风控止损」；
 * 4. 当前市场没有自选时，自动展示别的市场的自选。
 */

const quote = (overrides: Partial<{ price: number | null; quality_status: string; updated_at: string; source: string }> = {}) => ({
  price: 100,
  quality_status: "EOD",
  updated_at: "2026-12-10T08:00:00Z",
  source: "tencent_rt",
  ...overrides,
});

const clock = (phaseLabel: string | null, isOpen: boolean | null) => ({ phaseLabel, isOpen });

/** 固定「现在」，避免测试随真实时间漂移（报价时间过期会被降级）。 */
const NOW = new Date("2026-12-10T08:05:00Z");

describe("HOME-01 每个市场独立判定交易状态与行情新鲜度", () => {
  it("加密实时不能让美股收盘价变成实时：整页不再输出单一「实时行情」", () => {
    const statuses = deriveMarketStatuses([
      { market: "us", label: "美股", clock: clock("已休市", false), quote: quote({ quality_status: "EOD" }) },
      { market: "hk", label: "港股", clock: clock("已休市", false), quote: quote({ quality_status: "EOD" }) },
      { market: "cn", label: "A股", clock: clock("已休市", false), quote: quote({ quality_status: "EOD" }) },
      { market: "crypto", label: "加密", clock: clock("7×24 连续", true), quote: quote({ quality_status: "REALTIME" }) },
    ], NOW);
    const summary = summarizeMarketStatuses(statuses);
    expect(summary.label).toBe("美股 已收盘 · 港股 已收盘 · A股 已收盘 · 加密 实时");
    expect(summary.label.includes("实时行情")).toBe(false);
    expect(statuses.map((s) => s.quality)).toEqual(["EOD", "EOD", "EOD", "REALTIME"]);
  });

  it("交易所日历说休市、行情却标实时：保留冲突提示，不合并成「实时」", () => {
    const [status] = deriveMarketStatuses([
      { market: "us", label: "美股", clock: clock("节假日休市", false), quote: quote({ quality_status: "REALTIME" }) },
    ], NOW);
    expect(status.conflict).toBe(true);
    expect(status.qualityLabel).toBe("报价时点需复核");
    expect(summarizeMarketStatuses([status]).tone).toBe("caution");
  });

  it("行情源标实时但报价时间已过期：按缓存快照降级，不跟着说实时", () => {
    const now = new Date("2026-12-10T10:00:00Z");
    const [status] = deriveMarketStatuses(
      [
        {
          market: "us",
          label: "美股",
          clock: clock("交易中", true),
          quote: quote({ quality_status: "REALTIME", updated_at: "2026-12-10T07:00:00Z" }),
        },
      ],
      now,
    );
    expect(status.quality).toBe("STALE");
    expect(status.qualityLabel).toBe("缓存快照");
    expect(summarizeMarketStatuses([status]).tone).toBe("caution");
  });

  it("15 分钟内的实时报价仍显示实时", () => {
    const now = new Date("2026-12-10T10:00:00Z");
    const [status] = deriveMarketStatuses(
      [
        {
          market: "us",
          label: "美股",
          clock: clock("交易中", true),
          quote: quote({ quality_status: "REALTIME", updated_at: "2026-12-10T09:55:00Z" }),
        },
      ],
      now,
    );
    expect(status.quality).toBe("REALTIME");
    expect(status.qualityLabel).toBe("实时");
  });

  it("没有可用价格时一律「行情不可用」，不按 0 或收盘价显示", () => {
    const [status] = deriveMarketStatuses([
      { market: "cn", label: "A股", clock: clock("交易中", true), quote: quote({ price: null, quality_status: "EOD" }) },
    ], NOW);
    expect(status.quality).toBe("UNAVAILABLE");
    expect(status.qualityLabel).toBe("不可用");
    expect(summarizeMarketStatuses([status]).label).toBe("A股 行情不可用");
  });

  it("来源与报价时点如实显示，未知来源不编造名称", () => {
    const [status] = deriveMarketStatuses([
      { market: "us", label: "美股", clock: clock("交易中", true), quote: quote({ source: "acme_feed" }) },
    ], NOW);
    expect(status.sourceLabel).toContain("未识别来源");
    expect(status.asOfLabel).toMatch(/^\d{2}:\d{2}$/);
  });
});

const signal = (overrides: Partial<HomeSignalLike> = {}): HomeSignalLike => ({
  signal_uid: "sig-1",
  symbol: "NVDA",
  symbol_name: "英伟达",
  market: "US",
  timeframe: "1d",
  classification: "FORMAL",
  action: "ENTRY",
  opportunity_status: "ACTIVE",
  valid_until_date: "2099-01-01",
  created_at: "2026-12-10T01:00:00Z",
  reason_zh: "收盘突破 20 日新高",
  ...overrides,
});

describe("HOME-02 机会与风险按真实事件分类", () => {
  it("机会只收正式入场与研究观察；清仓、止损、减仓不混进今日机会", () => {
    const rows = selectHomeOpportunityRows(
      [
        signal({ signal_uid: "a", symbol: "NVDA", action: "ENTRY" }),
        signal({ signal_uid: "b", symbol: "AMD", action: "INCREASE" }),
        signal({ signal_uid: "c", symbol: "TSLA", action: "EXIT" }),
        signal({ signal_uid: "d", symbol: "META", action: "RISK_STOP", classification: "RESEARCH_OBSERVE" }),
        signal({ signal_uid: "e", symbol: "MSFT", classification: "RESEARCH_OBSERVE", action: "ENTRY" }),
      ],
      "us",
    );
    expect(rows.map((r) => r.symbol)).toEqual(["NVDA", "MSFT"]);
    expect(rows.map((r) => r.statusLabel)).toEqual(["正式入场", "研究观察"]);
  });

  it("没有正式信号时返回空，不拿任何替代数据充数", () => {
    expect(selectHomeOpportunityRows([], "us")).toEqual([]);
    expect(
      selectHomeOpportunityRows(
        [signal({ symbol: "NVDA", action: "EXIT" }), signal({ symbol: "AMD", action: "INCREASE" })],
        "us",
      ),
    ).toEqual([]);
  });

  it("过期或无状态的信号不进入机会", () => {
    const rows = selectHomeOpportunityRows(
      [
        signal({ signal_uid: "new", symbol: "NVDA", opportunity_status: "NEW" }),
        signal({ signal_uid: "old", symbol: "AMD", opportunity_status: "EXPIRED" }),
        signal({ signal_uid: "none", symbol: "TSLA", opportunity_status: null }),
      ],
      "us",
    );
    expect(rows.map((r) => r.symbol)).toEqual(["NVDA"]);
  });

  it("同标的多周期合并为一条摘要，但保留合并数量与全部周期", () => {
    const rows = selectHomeOpportunityRows(
      [
        signal({ signal_uid: "a", symbol: "NVDA", timeframe: "1d" }),
        signal({ signal_uid: "b", symbol: "NVDA", timeframe: "4h" }),
      ],
      "us",
    );
    expect(rows).toHaveLength(1);
    expect(rows[0].mergedCount).toBe(2);
    expect(rows[0].mergedTimeframes.sort()).toEqual(["1d", "4h"]);
  });

  it("当前市场优先，但其他市场的有效信号仍如实显示", () => {
    const rows = selectHomeOpportunityRows(
      [
        signal({ signal_uid: "hk", symbol: "0700.HK", market: "HK" }),
        signal({ signal_uid: "us", symbol: "NVDA", market: "US" }),
      ],
      "us",
    );
    expect(rows.map((r) => r.symbol)).toEqual(["NVDA", "0700.HK"]);
  });

  it("风险提醒按 action 分别标注：只有 RISK_STOP 才写风控止损", () => {
    const rows = selectHomeRiskRows(
      [
        signal({ signal_uid: "r", symbol: "NVDA", action: "RISK_STOP" }),
        signal({ signal_uid: "e", symbol: "AMD", action: "EXIT" }),
        signal({ signal_uid: "d", symbol: "TSLA", action: "REDUCE" }),
      ],
      { limit: 3 },
    );
    expect(rows.map((r) => r.tag)).toEqual(["风控止损", "清仓退出", "减仓"]);
    expect(rows.map((r) => r.symbol)).toEqual(["NVDA", "AMD", "TSLA"]);
  });

  it("研究观察与入场信号不进入风险提醒", () => {
    expect(
      selectHomeRiskRows([
        signal({ symbol: "NVDA", action: "RISK_STOP", classification: "RESEARCH_OBSERVE" }),
        signal({ symbol: "AMD", action: "ENTRY" }),
      ]),
    ).toEqual([]);
  });
});

describe("HOME-03 自选严格按市场过滤", () => {
  const items = [
    { canonical_symbol: "NVDA", market: "us" as const },
    { canonical_symbol: "0700.HK", market: "hk" as const },
    { canonical_symbol: "600519.SH", market: "cn" as const },
  ];
  const of = (item: (typeof items)[number]) => item.market;

  it("当前市场有自选时只返回该市场", () => {
    expect(filterWatchlistByMarket(items, of, "us").map((i) => i.canonical_symbol)).toEqual(["NVDA"]);
    expect(filterWatchlistByMarket(items, of, "hk").map((i) => i.canonical_symbol)).toEqual(["0700.HK"]);
  });

  it("当前市场没有自选时返回空，不用其他市场补位", () => {
    expect(filterWatchlistByMarket(items, of, "crypto")).toEqual([]);
  });
});

/* ------------------------------------------------------- 源码守卫（防复发） */

describe("首页源码守卫：旧错误实现不得回归", () => {
  const fs = require("node:fs") as typeof import("node:fs");
  const path = require("node:path") as typeof import("node:path");
  const pageSource = fs.readFileSync(path.resolve(__dirname, "../app/page.tsx"), "utf-8");

  it("今日机会必须走 selectHomeOpportunityRows，源码里不再有异动充数", () => {
    expect(pageSource).toContain("selectHomeOpportunityRows");
    expect(pageSource).not.toContain("pulse.data.movers");
  });

  it("整页状态必须由四个市场分别汇总，不再存在单一 dataStatus 实时判断", () => {
    expect(pageSource).toContain("summarizeMarketStatuses");
    expect(pageSource).not.toContain("dataStatus");
    expect(pageSource).not.toContain("实时行情");
  });

  it("自选不得用其他市场补位（旧的 inMarket : usable 回退必须消失）", () => {
    expect(pageSource).toContain("filterWatchlistByMarket");
    expect(pageSource).not.toMatch(/inMarket\.length\s*>\s*0\s*\?\s*inMarket\s*:\s*usable/);
  });
});
