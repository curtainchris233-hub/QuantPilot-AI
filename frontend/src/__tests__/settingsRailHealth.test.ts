import { describe, expect, it } from "vitest";
import {
  deriveRailBadge,
  type RailServiceRow,
  type RailServiceTone,
} from "../features/settings/railHealth";

function rows(tone: RailServiceTone): RailServiceRow[] {
  return ["data_feeds", "database", "local_engine", "notification_channels"].map((key) => ({
    key,
    label: key,
    statusText: tone,
    tone,
  }));
}

describe("settings rail overall badge", () => {
  it("uses the backend overall status so an invisible stale heartbeat is not shown as normal", () => {
    expect(deriveRailBadge("ready", "DEGRADED", rows("positive"))).toEqual({
      tone: "caution",
      text: "部分降级",
    });
    expect(deriveRailBadge("ready", "STALE", rows("positive"))).toEqual({
      tone: "caution",
      text: "快照过期",
    });
    expect(deriveRailBadge("ready", "OFFLINE", rows("positive"))).toEqual({
      tone: "negative",
      text: "服务离线",
    });
  });

  it("does not claim all normal when the overall status is missing or unknown", () => {
    expect(deriveRailBadge("ready", null, rows("positive"))).toEqual({
      tone: "neutral",
      text: "总状态未知",
    });
    expect(deriveRailBadge("ready", "SOMETHING_NEW", rows("positive"))).toEqual({
      tone: "neutral",
      text: "总状态未知",
    });
  });

  it("only shows all normal when the overall status and every visible service are healthy", () => {
    expect(deriveRailBadge("ready", "HEALTHY", rows("positive"))).toEqual({
      tone: "positive",
      text: "全部正常",
    });
    expect(deriveRailBadge("ready", "HEALTHY", rows("caution"))).toEqual({
      tone: "caution",
      text: "部分降级",
    });
    expect(deriveRailBadge("ready", "HEALTHY", rows("negative"))).toEqual({
      tone: "negative",
      text: "服务异常",
    });
  });
});
