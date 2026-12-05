import { describe, expect, it } from "vitest";
import { marketOverviewBadge } from "@/features/home/marketOverviewStatus";

describe("marketOverviewBadge", () => {
  it("never labels synthetic fixture quotes as real market data", () => {
    expect(
      marketOverviewBadge([{ quality_status: "SAMPLE", source: "FIXTURE" }], false, null),
    ).toEqual({ label: "示例数据", tone: "neutral" });
    expect(
      marketOverviewBadge([{ quality_status: "REALTIME", source: "FIXTURE_MARKET" }], false, null),
    ).toEqual({ label: "示例数据", tone: "neutral" });
  });

  it("derives the visible quality from the actual quote statuses", () => {
    expect(marketOverviewBadge([{ quality_status: "REALTIME", source: "provider" }], false, null)).toEqual({
      label: "含实时行情",
      tone: "positive",
    });
    expect(
      marketOverviewBadge(
        [
          { quality_status: "REALTIME", source: "provider" },
          { quality_status: "DELAYED", source: "provider" },
        ],
        false,
        null,
      ),
    ).toEqual({
      label: "部分实时/部分延迟",
      tone: "caution",
    });
    expect(
      marketOverviewBadge(
        [
          { quality_status: "REALTIME", source: "provider" },
          { quality_status: "STALE", source: "provider" },
        ],
        false,
        null,
      ),
    ).toEqual({
      label: "部分实时/部分延迟",
      tone: "caution",
    });
    expect(marketOverviewBadge([{ quality_status: "DELAYED", source: "provider" }], false, null)).toEqual({
      label: "延迟行情",
      tone: "caution",
    });
    expect(marketOverviewBadge([{ quality_status: "EOD", source: "provider" }], false, null)).toEqual({
      label: "收盘快照",
      tone: "neutral",
    });
    expect(marketOverviewBadge([{ quality_status: "STALE", source: "provider" }], false, null)).toEqual({
      label: "历史快照",
      tone: "caution",
    });
  });

  it("shows loading and unavailable states without inventing a healthy status", () => {
    expect(marketOverviewBadge([], true, null)).toEqual({ label: "行情加载中", tone: "neutral" });
    expect(marketOverviewBadge([], false, "timeout")).toEqual({ label: "行情不可用", tone: "caution" });
    expect(marketOverviewBadge([{ source: "provider" }], false, null)).toEqual({
      label: "行情未标注",
      tone: "neutral",
    });
  });
});
