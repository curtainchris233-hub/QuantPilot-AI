import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { ScreenerFilters } from "../lib/api";
import { buildEmptyWatchlistResult } from "../features/screener/screenerHelpers";

/**
 * SC-01：自选池为空时必须是"扫描完成 0 只 + 明确提示添加"，
 * 不能拿系统目录或其他股票池补位。
 */
describe("选股雷达 · 空自选池", () => {
  const result = buildEmptyWatchlistResult({
    filters: {} as ScreenerFilters,
    poolId: "watchlist:all",
    labelZh: "我的自选（美股）",
  });

  it("完成扫描但 0 只，不产生任何标的", () => {
    expect(result.status).toBe("OK");
    expect(result.total_scanned).toBe(0);
    expect(result.evaluated_count).toBe(0);
    expect(result.matches_count).toBe(0);
    expect(result.items).toEqual([]);
    expect(result.all_items).toEqual([]);
    expect(result.pool?.total_symbols).toBe(0);
  });

  it("明确说明未用其他股票池或系统目录代替", () => {
    expect(result.score_note).toContain("没有自选标的");
    expect(result.score_note).toContain("未使用其他股票池或系统目录代替");
    expect(result.score_note).toContain("添加自选");
  });

  it("扫描入口在空自选池时提前返回，不发起后端请求", () => {
    const src = fs.readFileSync(
      path.resolve(__dirname, "../features/screener/useScreenerData.ts"),
      "utf-8",
    );
    expect(src).toContain("watchlistEmpty");
    expect(src).toContain("buildEmptyWatchlistResult");
    // guard 必须出现在构建请求之前
    expect(src.indexOf("if (watchlistEmpty)")).toBeLessThan(src.indexOf("const filtersPayload ="));
  });
});
