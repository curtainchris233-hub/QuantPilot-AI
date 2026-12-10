import { describe, expect, it } from "vitest";
import {
  intervalLabel,
  lastSuccessAt,
  readDailySchedule,
  readIntervalSeconds,
  readScanEnabled,
} from "../features/settings/pipelineTruth";

/**
 * SET-01 / SET-02 回归：计划时间与最近运行必须来自真实配置/任务记录，
 * 读取失败必须显示「未知 + 重试」，不能退回默认列表或 0 用量。
 */
describe("SET-02 任务计划与最近运行只说真话", () => {
  it("计划周期取后端 interval_seconds：60 秒就是每 1 分钟，不是写死的 30 分钟", () => {
    const item = { details: { interval_seconds: 60 } };
    expect(readIntervalSeconds(item)).toBe(60);
    expect(intervalLabel(readIntervalSeconds(item))).toBe("每 1 分钟");
  });

  it("缺少 interval_seconds 时显示「周期未提供」，不猜默认值", () => {
    expect(readIntervalSeconds({ details: {} })).toBeNull();
    expect(intervalLabel(null)).toBe("周期未提供");
  });

  it("日报时间与时间区来自后端设置；缺失就是 null", () => {
    expect(
      readDailySchedule({ details: { send_time: "08:00", timezone: "Asia/Shanghai" } }),
    ).toEqual({ sendTime: "08:00", timezone: "Asia/Shanghai" });
    expect(readDailySchedule({ details: {} })).toEqual({ sendTime: null, timezone: null });
  });

  it("最近成功只认任务记录的 last_success_at；没有记录返回 null", () => {
    expect(lastSuccessAt({ last_success_at: "2026-12-10T00:00:00Z" })).toBe("2026-12-10T00:00:00Z");
    expect(lastSuccessAt({ last_success_at: null })).toBeNull();
    expect(lastSuccessAt({})).toBeNull();
  });

  it("后台巡检未配置 monitor_enabled 时不推断为已启用", () => {
    expect(readScanEnabled({ details: { monitor_enabled: true } })).toBe(true);
    expect(readScanEnabled({ details: { monitor_enabled: false } })).toBe(false);
    expect(readScanEnabled({ details: {} })).toBeNull();
  });
});

describe("SET-01/SET-02 源码守卫：假默认值不得回归", () => {
  const fs = require("node:fs") as typeof import("node:fs");
  const path = require("node:path") as typeof import("node:path");
  const read = (rel: string) => fs.readFileSync(path.resolve(__dirname, rel), "utf-8");

  it("管理员配置读取失败显示未知与重试，不再回退访客默认列表", () => {
    const src = read("../features/settings/CloudConnectionsPanel.tsx");
    expect(src).toContain("if (canAccessPrivate && !payload)");
    expect(src).toContain("本次未读取");
    expect(src).toMatch(/setLoadError\(/);
    // 失败分支必须同时记录错误，不能只把 payload 置空就静默回退
    expect(src).toMatch(/catch \(err\)[\s\S]{0,200}setLoadError/);
  });

  it("定时任务卡片不再写死「每 30 分钟」，也不再用健康检查时间冒充最近运行", () => {
    const src = read("../features/settings/CloudCronPipelinesCard.tsx");
    expect(src).not.toContain("每 30 分钟");
    expect(src).not.toContain("health?.checked_at");
    expect(src).not.toContain("autopilot?.last_evaluated_at");
    expect(src).toContain("pipelineTruth");
  });
});
