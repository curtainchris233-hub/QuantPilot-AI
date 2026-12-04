import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  chooseSearchSubmission,
  clampSearchIndex,
  nextSearchIndex,
  parseSymbolSearchResponse,
} from "../lib/globalSearch";
import {
  analyzePatternScanCoverage,
  PATTERN_BACKTEST_MAX_SYMBOLS,
  PATTERN_SCAN_MAX_SYMBOLS,
  PATTERN_SELECTION_LIMIT,
  patternSelectionSummary,
  resolvePatternUniverseScope,
  togglePatternSelection,
} from "../features/screener/patternRadarHelpers";
import type { ScreenerPoolSpec } from "../lib/api";

describe("global symbol search response normalization", () => {
  it("accepts direct arrays, items, results and nested data envelopes", () => {
    const base = {
      symbol: "RKLB",
      name: "Rocket Lab",
      market: "US",
      instrument_type: "EQUITY",
      support_status: "supported",
    };
    expect(parseSymbolSearchResponse([base]).items[0]?.canonicalSymbol).toBe("RKLB");
    expect(parseSymbolSearchResponse({ items: [base] }).items[0]?.name).toBe("Rocket Lab");
    expect(parseSymbolSearchResponse({ results: [base] }).items[0]?.marketCode).toBe("US");
    expect(
      parseSymbolSearchResponse({ data: { items: [base], total: 1 } }).items,
    ).toHaveLength(1);
  });

  it("uses backend identity and support fields without inventing a supported status", () => {
    const parsed = parseSymbolSearchResponse({
      items: [
        {
          symbol: "VOD.L",
          canonical_symbol: "VOD.L",
          name: "Vodafone",
          market: "UK",
          market_label_zh: "英国市场",
          currency: "GBP",
          instrument_type: "equity",
          support_status: "needs_market_support",
          support_reason_zh: "英国市场行情尚未接入",
        },
        {
          symbol: "NA",
          name: "待识别",
          market: "UNKNOWN",
          instrument_type: "unknown",
        },
      ],
      total: 2,
      count: 2,
    });
    expect(parsed.items[0]).toMatchObject({
      marketLabel: "英国市场",
      currency: "GBP",
      instrumentLabel: "股票",
      supportStatus: "needs_market_support",
      selectable: false,
      reasonZh: "英国市场行情尚未接入",
    });
    expect(parsed.items[1]).toMatchObject({
      supportStatus: "unknown",
      selectable: false,
    });
  });

  it("marks truncated and explicitly partial responses as partial", () => {
    const item = {
      symbol: "0700.HK",
      name: "腾讯控股",
      market: "HK",
      instrument_type: "equity",
      support_status: "supported",
    };
    const truncated = parseSymbolSearchResponse({ items: [item], total: 9 });
    expect(truncated.partial).toBe(true);
    expect(truncated.total).toBe(9);
    expect(parseSymbolSearchResponse({ items: [item], partial: true }).partial).toBe(true);
  });

  it("distinguishes an invalid response from a legitimate empty result", () => {
    expect(parseSymbolSearchResponse({ items: [], total: 0 }).recognized).toBe(true);
    expect(parseSymbolSearchResponse({}).recognized).toBe(false);
    expect(parseSymbolSearchResponse(null).recognized).toBe(false);
    expect(
      parseSymbolSearchResponse({ items: [{ name: "缺少代码" }], total: 1 }).recognized,
    ).toBe(false);
  });

  it("reports malformed rows instead of silently treating them as missing matches", () => {
    const parsed = parseSymbolSearchResponse({
      items: [
        {
          symbol: "NVDA",
          canonical_symbol: "NVDA",
          support_status: "supported",
        },
        { name: "缺少代码" },
      ],
      total: 2,
    });
    expect(parsed.items).toHaveLength(1);
    expect(parsed.partial).toBe(true);
    expect(parsed.warnings.join(" ")).toContain("1 条搜索结果缺少可用代码");
  });

  it("wraps keyboard navigation without out-of-range indexes", () => {
    expect(nextSearchIndex(0, -1, 3)).toBe(2);
    expect(nextSearchIndex(2, 1, 3)).toBe(0);
    expect(nextSearchIndex(4, 1, 3)).toBe(0);
    expect(clampSearchIndex(-2, 3)).toBe(0);
    expect(clampSearchIndex(8, 3)).toBe(2);
    expect(clampSearchIndex(0, 0)).toBe(0);
  });

  it("submits only backend results and asks for disambiguation when needed", () => {
    const supported = parseSymbolSearchResponse({
      items: [
        {
          symbol: "NVDA",
          canonical_symbol: "NVDA",
          support_status: "supported",
        },
      ],
    }).items;
    expect(chooseSearchSubmission("NVDA", supported)).toMatchObject({
      kind: "result",
      match: { symbol: "NVDA" },
    });
    expect(chooseSearchSubmission("Apple", supported)).toMatchObject({
      kind: "result",
      match: { symbol: "NVDA" },
    });

    const multiple = parseSymbolSearchResponse({
      items: [
        { symbol: "AAPL", canonical_symbol: "AAPL", support_status: "supported" },
        { symbol: "APLE", canonical_symbol: "APLE", support_status: "supported" },
      ],
    }).items;
    expect(chooseSearchSubmission("Apple", multiple)).toEqual({
      kind: "disambiguate",
      count: 2,
    });
    expect(chooseSearchSubmission("UNKNOWN", [])).toEqual({ kind: "empty" });
  });
});

describe("pattern radar limits and coverage", () => {
  const groups: ScreenerPoolSpec[] = [
    {
      id: "group:a",
      label_zh: "核心自选",
      count: 12,
      symbols: ["AAPL", "NVDA"],
      description_zh: "",
    },
  ];

  it("refuses an extra selection at the limit instead of silently slicing it off", () => {
    const selected = Array.from(
      { length: PATTERN_SELECTION_LIMIT },
      (_, index) => `pattern-${index}`,
    );
    const blocked = togglePatternSelection(selected, "pattern-extra");
    expect(blocked.keys).toHaveLength(PATTERN_SELECTION_LIMIT);
    expect(blocked.limitReached).toBe(true);
    expect(blocked.added).toBe(false);
    expect(togglePatternSelection(selected, "pattern-0")).toMatchObject({
      added: false,
      limitReached: false,
    });
  });

  it("shows selected, maximum and catalog total in one explicit summary", () => {
    expect(patternSelectionSummary(3, 36)).toBe("已选 3 / 最多 8 / 共 36 个形态");
    expect(patternSelectionSummary(3, null)).toContain("共 未知");
  });

  it("describes all-watchlist and group scopes without pretending 40 is the total", () => {
    const all = resolvePatternUniverseScope({
      universeRef: "watchlist:all",
      watchlistGroups: groups,
      watchlistTotal: 724,
    });
    expect(all.knownTotal).toBe(724);
    expect(all.rangeText).toContain("724");
    expect(all.scanLimitText).toContain(String(PATTERN_SCAN_MAX_SYMBOLS));
    expect(all.rangeText).not.toContain("按前 40");

    const group = resolvePatternUniverseScope({
      universeRef: "group:a",
      watchlistGroups: groups,
      watchlistTotal: 724,
    });
    expect(group).toMatchObject({ labelZh: "核心自选", knownTotal: 12 });
    expect(PATTERN_BACKTEST_MAX_SYMBOLS).toBe(15);
  });

  it("marks a capped scan as partial and keeps unknown totals unknown", () => {
    const raw = {
      universe_label_zh: "全部自选池",
      symbols_scanned: 40,
      matched_count: 3,
      items: [{ symbol: "AAPL" }, { symbol: "NVDA" }, { symbol: "0700.HK" }],
    };
    const partial = analyzePatternScanCoverage(raw, 724);
    expect(partial.partial).toBe(true);
    expect(partial.labelZh).toBe("部分覆盖");
    expect(partial.knownTotal).toBe(724);
    expect(partial.summaryText).toContain("本次读取 40");
    expect(partial.reasons.join(" ")).toContain("724");

    const complete = analyzePatternScanCoverage({ ...raw, symbols_scanned: 40 }, 40);
    expect(complete.partial).toBe(false);
    expect(complete.labelZh).toBe("已返回范围完整覆盖");

    const unknown = analyzePatternScanCoverage(raw, null);
    expect(unknown.knownTotal).toBeNull();
    expect(unknown.labelZh).toBe("覆盖总数未知");
    expect(unknown.reasons.join(" ")).toContain("总数");
  });

  it("does not show a display-only sample order in the simulated visitor page", () => {
    const source = readFileSync(
      new URL("../features/trading/TradingVisitorHub.tsx", import.meta.url),
      "utf8",
    );
    expect(source).not.toContain("样例 1");
    expect(source).not.toContain("样例 2");
    expect(source).not.toContain("演示数据 · 非真实委托记录");
    expect(source).toContain("本页不展示演示委托或模拟样例");
    expect(source).toContain("管理员角色不等于实盘许可");
  });

  it("allows the BFF proxy to reach unified search and securities coverage", () => {
    const source = readFileSync(
      new URL("../app/api/qp/[...path]/route.ts", import.meta.url),
      "utf8",
    );
    const allowlist = source.slice(
      source.indexOf("const ALLOWED_PREFIXES"),
      source.indexOf("]);", source.indexOf("const ALLOWED_PREFIXES")),
    );
    expect(allowlist).toContain('"search"');
    expect(allowlist).toContain('"securities"');
  });
});
