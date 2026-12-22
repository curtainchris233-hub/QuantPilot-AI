import { afterEach, describe, expect, expectTypeOf, it, vi } from "vitest";
import type { components } from "@/lib/generated/openapi";
import { pageResult, type PageResult } from "@/lib/api/types";
import {
  openapiClient as client,
  type ApiOptions, type ApiPathParams, type ApiQuery, type ApiRequestBody, type ApiResponse,
} from "@/lib/openapiClient";
import {
  ApiV2Error, enqueueBackfill, fetchDataManagerOverview, fetchSecurityResearch, fetchTodayBrief,
  requestV2, resetApiOriginCache, setOfflineRequestMode, updateJournalNote, validateStrategySpec,
  type V2TodayBriefResponse,
} from "@/lib/apiV2";

const today = "/api/v2/today/brief";
const research = "/api/v2/research/{symbol}";
const compare = "/api/v2/strategies/compare";

function mockFetch() {
  const fetch = vi.fn<typeof globalThis.fetch>().mockImplementation(async () => Response.json({}));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function mockStorage() {
  const values = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
    },
  });
  return values;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  resetApiOriginCache();
  setOfflineRequestMode(false);
});

describe("接口约束", () => {
  it("从接口声明推导路径、查询、正文和不同成功状态的返回类型", () => {
    type Schemas = components["schemas"];
    expectTypeOf<ApiPathParams<typeof research, "get">>().toEqualTypeOf<{ symbol: string }>();
    expectTypeOf<ApiQuery<typeof research, "get">["split"]>().toEqualTypeOf<boolean | undefined>();
    expectTypeOf<ApiRequestBody<typeof compare, "post">>().toEqualTypeOf<Schemas["CompareStrategiesRequest"]>();
    expectTypeOf<ApiRequestBody<typeof today, "get">>().toBeNever();
    expectTypeOf<ApiResponse<typeof today, "get">>().toEqualTypeOf<Schemas["V2TodayBriefResponse"]>();
    expectTypeOf<ApiResponse<typeof today, "GET">>().toEqualTypeOf<Schemas["V2TodayBriefResponse"]>();
    expectTypeOf<ApiResponse<"/api/v2/hypotheses", "post">>().toEqualTypeOf<Schemas["V2HypothesisRecord"]>();
    expectTypeOf<ApiResponse<"/api/v2/data-manager/backfill", "post">>().toEqualTypeOf<Schemas["V2DataBackfillJobResponse"]>();
    expectTypeOf<ApiOptions<"/api/v2/portfolio/backup/create", "post">["body"]>()
      .toEqualTypeOf<Schemas["V2BackupCreateRequest"] | null | undefined>();
  });

  // Compiled by tsc only. A widening of method, URL or payload types must fail typecheck.
  function invalidCalls() {
    // @ts-expect-error GET cannot target a POST-only route
    client.GET(compare);
    // @ts-expect-error unknown endpoint
    client.GET("/api/v2/unknown");
    // @ts-expect-error missing path parameter
    client.GET(research);
    // @ts-expect-error incorrect path parameter
    client.GET(research, { path: { symbol: 42 } });
    // @ts-expect-error required query cannot be omitted
    client.GET("/api/v2/strategies/verify-12stage/latest");
    // @ts-expect-error invalid query type
    client.GET("/api/v2/search", { query: { limit: "10" } });
    // @ts-expect-error unknown query field
    client.GET("/api/v2/search", { query: { other: true } });
    // @ts-expect-error GET without a body
    client.GET(today, { body: {} });
    // @ts-expect-error required request body
    client.POST(compare);
    // @ts-expect-error wrong array element type
    client.POST(compare, { body: { strategy_ids: [1] } });
    // @ts-expect-error no payload on this POST
    client.POST("/api/v2/jobs/{job_id}/cancel", { path: { job_id: "1" }, body: {} });
    // @ts-expect-error different response models cannot be interchanged
    const brief: PageResult<V2TodayBriefResponse> = pageResult(client.GET("/api/v2/jobs"));
    return brief;
  }
});

describe("请求与缓存", () => {
  it.each(["BTC-USDT", "600519.SH", "HK/中文 #?%"])("按单个路径段编码 %s", async (symbol) => {
    const fetch = mockFetch();
    await client.GET(research, { path: { symbol } });
    expect(fetch.mock.calls[0][0]).toBe(`/api/v2/research/${encodeURIComponent(symbol)}`);
  });

  it("沿用查询顺序和空值处理，保留 false、0 与回放时点", async () => {
    const fetch = mockFetch();
    await client.GET("/api/v2/market/discovery", { query: { theme: null, market: undefined, q: "海 风&+" } });
    await client.GET("/api/v2/search", { query: { q: "", limit: 0 } });
    await client.GET(research, { path: { symbol: "A" }, query: { split: false } });
    await fetchSecurityResearch(" btc/usdt ", { split: true, replay_cutoff_utc: "2026-01-01T00:00Z" });
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/v2/market/discovery?q=%E6%B5%B7+%E9%A3%8E%26%2B",
      "/api/v2/search?limit=0",
      "/api/v2/research/A?split=false",
      "/api/v2/research/BTC%2FUSDT?tf=1d&split=true&replay_cutoff_utc=2026-01-01T00%3A00Z",
    ]);
  });

  it("只采用桌面应用的本机地址，缓存发现结果并拒绝外部地址", async () => {
    const fetch = mockFetch();
    const getRuntimeInfo = vi.fn().mockResolvedValueOnce({ api_origin: " http://127.0.0.1:8123/// " })
      .mockResolvedValue({ api_origin: "https://localhost.example.org" });
    vi.stubGlobal("window", { quantpilotDesktop: { getRuntimeInfo } });
    await Promise.all([client.GET(today), fetchTodayBrief()]);
    resetApiOriginCache();
    await client.GET(today);
    expect(getRuntimeInfo).toHaveBeenCalledTimes(2);
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      `http://127.0.0.1:8123${today}`, `http://127.0.0.1:8123${today}`, today,
    ]);
  });

  it("POST 发送 JSON 和传入的认证、跟踪头，不写入缓存", async () => {
    const saved = mockStorage();
    const fetch = mockFetch();
    const body = { strategy_ids: ["A", "B"] };
    const headers = { Authorization: "test", "X-Request-Id": "request-1", traceparent: "trace-1" };
    await client.POST(compare, { body, headers });
    expect(fetch).toHaveBeenCalledWith(compare, expect.objectContaining({
      method: "POST", body: JSON.stringify(body),
      headers: { Accept: "application/json", "Content-Type": "application/json", ...headers },
    }));
    expect(saved.size).toBe(0);
  });

  it("PUT、PATCH 和 DELETE 支持多段路径，保留字符串日志编号", async () => {
    const fetch = mockFetch();
    await client.PUT("/api/settings/{key}", { path: { key: "a/b" }, body: { enabled: false } });
    await updateJournalNote("001", "记录");
    await client.DELETE("/api/workbench/watchlist/groups/{group_id}/items/{symbol}", {
      path: { group_id: "a/b", symbol: "X/Y" },
    });
    expect(fetch.mock.calls.map(([url, options]) => [url, options?.method, options?.body])).toEqual([
      ["/api/settings/a%2Fb", "PUT", '{"enabled":false}'],
      ["/api/v2/portfolio/journal/001/note", "PATCH", '{"reason_note":"记录"}'],
      ["/api/workbench/watchlist/groups/a%2Fb/items/X%2FY", "DELETE", undefined],
    ]);
  });

  it("保留策略校验的两种正文、回填的离线偏好及显式覆盖", async () => {
    const fetch = mockFetch();
    setOfflineRequestMode(true);
    await validateStrategySpec("draft");
    await validateStrategySpec({ id: "A" });
    await enqueueBackfill({ symbols: ["A"] });
    await enqueueBackfill({ offline_mode: false });
    expect(fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))).toEqual([
      { raw: "draft" }, { spec: { id: "A" } }, { offline_mode: true, symbols: ["A"] }, { offline_mode: false },
    ]);
  });

  it("保留错误状态、错误码与完整详情，已有缓存也不掩盖 4xx", async () => {
    mockStorage();
    const fetch = mockFetch();
    const detail = { code: "REJECTED", message: "拒绝请求", report: { ok: false } };
    await fetchTodayBrief();
    fetch.mockResolvedValueOnce(Response.json({ detail }, { status: 422 }));
    const response = client.GET(today);
    await expect(response).rejects.toBeInstanceOf(ApiV2Error);
    await expect(response).rejects.toMatchObject({ status: 422, code: detail.code, message: detail.message, detail });
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("保留纯文本错误，写入请求不会重试或回退到读缓存", async () => {
    mockStorage();
    const fetch = mockFetch();
    await client.GET("/api/v2/hypotheses");
    fetch.mockResolvedValueOnce(new Response("暂不可用", { status: 503 }));
    await expect(client.POST("/api/v2/hypotheses", { body: {} }))
      .rejects.toMatchObject({ status: 503, detail: "暂不可用", message: "暂不可用" });
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("新旧入口共用缓存，服务异常和离线时区分原因", async () => {
    const saved = mockStorage();
    const fetch = mockFetch().mockResolvedValueOnce(Response.json({ value: null }))
      .mockResolvedValueOnce(new Response("", { status: 503 })).mockRejectedValue(new Error("断开连接"));
    await requestV2(today);
    expect(saved.has("qp_v2_api_cache:" + today)).toBe(true);
    const cached = { data: { value: null }, fromCache: true, cachedAtUtc: expect.any(String) };
    await expect(client.GET(today)).resolves.toMatchObject({ ...cached, staleReason: "HTTP 503" });
    await expect(fetchTodayBrief()).resolves.toMatchObject({ ...cached, staleReason: "BACKEND_UNREACHABLE" });
    await expect(client.GET("/api/v2/jobs")).rejects.toMatchObject({ status: 0, code: "NETWORK_UNREACHABLE" });
    setOfflineRequestMode(true);
    await expect(fetchTodayBrief()).resolves.toMatchObject({ ...cached, staleReason: "OFFLINE_MODE" });
    await expect(client.GET("/api/v2/jobs")).rejects.toMatchObject({ status: 0, code: "OFFLINE_NO_CACHE" });
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      today, today, today, "/api/v2/jobs", today, "/api/v2/jobs",
    ]);
  });

  it("数据总览计算中或失败时保留最近一次完整快照", async () => {
    mockStorage();
    const ok = { computing: false, parquet_storage: {}, sqlite_storage: {} };
    mockFetch().mockResolvedValueOnce(Response.json(ok))
      .mockResolvedValueOnce(Response.json({ ...ok, computing: true }))
      .mockResolvedValueOnce(Response.json({ ...ok, last_error: "失败" }))
      .mockRejectedValueOnce(new Error("断开连接"));
    await fetchDataManagerOverview();
    await fetchDataManagerOverview();
    await fetchDataManagerOverview();
    await expect(fetchDataManagerOverview()).resolves.toMatchObject({ fromCache: true, data: ok });
  });
});

describe("请求取消与超时", () => {
  function pendingFetch() {
    return mockFetch().mockImplementation((_, options) => new Promise<Response>((_, reject) => {
      const signal = options!.signal!;
      if (signal.aborted) reject(signal.reason);
      else signal.addEventListener("abort", () => reject(signal.reason), { once: true });
    }));
  }

  it("页面传入的信号直接交给 fetch，取消时保留原有错误格式", async () => {
    const controller = new AbortController();
    const fetch = pendingFetch();
    const response = fetchSecurityResearch("NVDA", undefined, controller.signal);
    controller.abort();
    await expect(response).rejects.toMatchObject({ status: 0, code: "NETWORK_UNREACHABLE" });
    expect(fetch.mock.calls[0][1]?.signal).toBe(controller.signal);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("超时会中止请求并清理定时器，不会取消调用方的信号", async () => {
    vi.useFakeTimers();
    const fetch = pendingFetch();
    const controller = new AbortController();
    const response = client.GET(today, { timeoutMs: 20, signal: controller.signal });
    const check = expect(response).rejects.toMatchObject({ status: 0, code: "TIMEOUT" });
    await vi.advanceTimersByTimeAsync(20);
    await check;
    expect(fetch.mock.calls[0][1]?.signal?.aborted).toBe(true);
    expect(controller.signal.aborted).toBe(false);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("主动取消优先于未到期的超时，成功请求也清理定时器", async () => {
    vi.useFakeTimers();
    const controller = new AbortController();
    pendingFetch();
    const response = client.GET(today, { timeoutMs: 100, signal: controller.signal });
    await vi.advanceTimersByTimeAsync(1);
    controller.abort();
    await expect(response).rejects.toMatchObject({ status: 0, code: "NETWORK_UNREACHABLE" });
    expect(vi.getTimerCount()).toBe(0);
    mockFetch();
    await client.GET(today, { timeoutMs: 100 });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("读取超时保留已有快照，并标明超时原因", async () => {
    vi.useFakeTimers();
    mockStorage();
    mockFetch().mockResolvedValueOnce(Response.json({ as_of_utc: "2026-01-01T00:00Z" }));
    const previous = await fetchTodayBrief();
    pendingFetch();
    const response = client.GET(today, { timeoutMs: 20 });
    await vi.advanceTimersByTimeAsync(20);
    await expect(response).resolves.toMatchObject({
      data: previous.data, fromCache: true, staleReason: "TIMEOUT",
    });
  });
});
