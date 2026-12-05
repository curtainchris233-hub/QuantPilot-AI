import { afterEach, describe, expect, it, vi } from "vitest";
import {
  MARKET_SESSION_REFRESH_MS,
  extractAuthoritativeMarketSessions,
  fetchAuthoritativeMarketSessions,
} from "../lib/marketSessionBootstrap";
import { mergeBackendAndClientSessionClocks } from "../lib/marketSession";
import type { MarketSession } from "../lib/api";

function session(overrides: Partial<MarketSession>): MarketSession {
  return {
    market: "us_equity",
    market_code: "US",
    label: "美股",
    timezone: "America/New_York",
    local_time: "10:15",
    status: "OPEN",
    status_label: "盘中交易",
    countdown_label: "距收盘 5h 45m",
    is_open: true,
    ...overrides,
  };
}

function jsonResponse(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

describe("QP-015 全站交易所日历 bootstrap", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("深链 provider 从 pulse 的 all_sessions 读取真实日历", async () => {
    const sessions = [
      session({}),
      session({
        market: "hk_equity",
        market_code: "HK",
        label: "港股",
        timezone: "Asia/Hong_Kong",
        local_time: "15:55",
        status: "HOLIDAY_CLOSED",
        status_label: "法定节假日休市",
        countdown_label: "距下轮开盘 3天",
        is_open: false,
        is_holiday: true,
      }),
    ];
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ sessions: [], all_sessions: sessions }),
    );

    const loaded = await fetchAuthoritativeMarketSessions();
    expect(loaded).toEqual(sessions);
    expect(extractAuthoritativeMarketSessions({ sessions: [], all_sessions: sessions })).toEqual(
      sessions,
    );
  });

  it("日历为空时明确失败，不合成浏览器时区回退", async () => {
    expect(extractAuthoritativeMarketSessions({ sessions: [], all_sessions: [] })).toBeNull();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse({ sessions: [], all_sessions: [] }));

    await expect(fetchAuthoritativeMarketSessions()).rejects.toThrow(
      "交易所日历暂未返回可用的真实交易时段",
    );
    expect(mergeBackendAndClientSessionClocks(null)).toEqual([]);
  });

  it("顶层刷新会收到节假日和提前收盘的新状态", async () => {
    const holiday = session({
      status: "CLOSED",
      status_label: "法定节假日休市",
      countdown_label: "距下轮开盘 3天",
      is_open: false,
      is_holiday: true,
      local_time: "09:30",
    });
    const earlyClose = session({
      market: "hk_equity",
      market_code: "HK",
      label: "港股",
      timezone: "Asia/Hong_Kong",
      status: "CLOSED",
      status_label: "提前收盘已休市（12:00）",
      countdown_label: "距下轮开盘 2天 18h",
      is_open: false,
      is_early_close: true,
      regular_close_local: "12:00",
      local_time: "12:05",
    });
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse({ all_sessions: [holiday] }))
      .mockResolvedValueOnce(jsonResponse({ all_sessions: [earlyClose] }));

    const first = await fetchAuthoritativeMarketSessions();
    const refreshed = await fetchAuthoritativeMarketSessions();
    expect(first[0].status_label).toBe("法定节假日休市");
    expect(refreshed[0].status_label).toContain("提前收盘");
    expect(MARKET_SESSION_REFRESH_MS).toBeLessThanOrEqual(60_000);
  });

  it("只展示后端返回的市场，不补齐缺失市场或客户端猜测", () => {
    const clocks = mergeBackendAndClientSessionClocks([
      session({
        status: "HOLIDAY_CLOSED",
        status_label: "法定节假日休市",
        countdown_label: "距下轮开盘 1天 12h",
        is_open: false,
        is_holiday: true,
        local_time: "09:30",
      }),
    ]);
    expect(clocks).toHaveLength(1);
    expect(clocks[0]).toMatchObject({
      code: "US",
      phase: "HOLIDAY_CLOSED",
      phaseLabel: "法定节假日休市",
      countdownText: "距下轮开盘 1天 12h",
      localTime: "09:30",
      isOpen: false,
    });
  });
});
