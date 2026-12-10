import { describe, expect, it } from "vitest";
import {
  estimateScreenerSymbolCount,
  isScreenerResult,
  scanStageLabel,
} from "@/features/screener/screenerHelpers";

describe("screener async scan contracts", () => {
  it("accepts only scan payloads that contain both filtered and all-item collections", () => {
    expect(
      isScreenerResult({
        total_scanned: 2,
        evaluated_count: 2,
        items: [],
        all_items: [],
      }),
    ).toBe(true);
    expect(
      isScreenerResult({
        total_scanned: 2,
        evaluated_count: 2,
        items: [],
      }),
    ).toBe(false);
    expect(isScreenerResult(null)).toBe(false);
  });

  it("labels backend scan stages in user-facing language", () => {
    expect(scanStageLabel("PREPARING_DATA")).toBe("准备行情与共享基准");
    expect(scanStageLabel("SCANNING_UNIVERSE")).toBe("计算全池评分");
    expect(scanStageLabel("UNKNOWN_STAGE")).toBe("后台扫描");
  });

  it("uses the selected market pool size instead of only watchlist sizes", () => {
    const pools = [
      {
        id: "US_BROAD",
        label_zh: "美股跨行业均衡池",
        description_zh: "",
        symbols: new Array(57).fill("NVDA"),
      },
      { id: "group:2", label_zh: "账户自选", description_zh: "", symbols: [], count: 81 },
    ];

    expect(
      estimateScreenerSymbolCount({
        poolId: "US_BROAD",
        pools,
      }),
    ).toBe(57);
    expect(
      estimateScreenerSymbolCount({
        poolId: "group:2",
        pools,
      }),
    ).toBe(81);
  });

  it("prefers the visitor watchlist contents and all-watchlist total", () => {
    const pools = [
      { id: "US", label_zh: "美股核心池", description_zh: "", symbols: ["NVDA"] },
    ];

    expect(
      estimateScreenerSymbolCount({
        poolId: "watchlist:all",
        pools,
        watchlistTotal: 721,
      }),
    ).toBe(721);
    expect(
      estimateScreenerSymbolCount({
        poolId: "watchlist:all",
        pools,
        watchlistTotal: 721,
        localWatchlistSymbols: [],
      }),
    ).toBe(0);
  });
});
