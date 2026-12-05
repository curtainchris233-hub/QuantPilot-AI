import { describe, expect, it } from "vitest";
import {
  watchlistImportCountEntries,
  watchlistImportStatusLabel,
} from "@/features/workbench/watchlistImport";

describe("watchlist import truthfulness helpers", () => {
  it("uses explicit Chinese labels for every import outcome", () => {
    expect(watchlistImportStatusLabel("NEW")).toBe("新增");
    expect(watchlistImportStatusLabel("EXISTS")).toBe("已存在");
    expect(watchlistImportStatusLabel("UNRESOLVED")).toBe("待识别");
    expect(watchlistImportStatusLabel("PENDING_QUOTE_PERMISSION")).toBe("待行情权限");
    expect(watchlistImportStatusLabel("INVALID")).toBe("无效");
    expect(watchlistImportStatusLabel("DUPLICATE")).toBe("源内重复");
  });

  it("keeps unknown server statuses visible instead of silently mapping them to success", () => {
    expect(watchlistImportStatusLabel("NEW_SERVER_STATE")).toBe("NEW_SERVER_STATE");
    expect(watchlistImportStatusLabel(undefined)).toBe("未知");
  });

  it("only exposes finite count values", () => {
    expect(
      watchlistImportCountEntries({
        total: 724,
        new: 18,
        invalid: Number.NaN,
      }),
    ).toEqual([
      ["total", 724],
      ["new", 18],
    ]);
    expect(watchlistImportCountEntries(undefined)).toEqual([]);
  });
});
