import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchEngineSubscriptionTriggers } from "@/lib/api";
import {
  buildDslSpecObject,
  parseDeclaredDslScope,
  parseSavedDslRuleSeed,
} from "@/features/strategy/dslRuleSeed";
import type { EngineSourceItem } from "@/lib/api";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DSL 规则携带扫描范围", () => {
  it("保存时把 scope_mode / scope_limit 写进规则，读取时无损还原", () => {
    const spec = buildDslSpecObject({
      nameZh: "范围契约规则",
      universe: "watchlist:all",
      filter: "close > sma_50",
      orderBy: "rank(ret_20d)",
      topN: 6,
      rebalance: "weekly",
      weightScheme: "equal",
      scopeMode: "limited",
      scopeLimit: 60,
    });
    expect(spec.scope_mode).toBe("limited");
    expect(spec.scope_limit).toBe(60);

    const source = {
      id: 7,
      name_zh: "范围契约规则",
      universe_ref: "watchlist:all",
      source_code: JSON.stringify(spec),
      params: {},
      manifest: {},
    } as unknown as EngineSourceItem;
    const seed = parseSavedDslRuleSeed(source);
    expect(seed.scopeMode).toBe("limited");
    expect(seed.scopeLimit).toBe(60);

    const rebuilt = buildDslSpecObject({
      nameZh: seed.nameZh!,
      universe: seed.universe!,
      filter: seed.filter!,
      orderBy: seed.orderBy!,
      topN: seed.topN!,
      rebalance: seed.rebalance!,
      weightScheme: seed.weightScheme!,
      scopeMode: seed.scopeMode,
      scopeLimit: seed.scopeLimit,
    });
    expect(JSON.stringify(rebuilt)).toBe(JSON.stringify(spec));
  });

  it("全量模式不写入多余的上限字段", () => {
    const spec = buildDslSpecObject({
      nameZh: "全量规则",
      universe: "group:00",
      filter: "close > 0",
      orderBy: "rank(ret_20d)",
      topN: 5,
      rebalance: "weekly",
      weightScheme: "equal",
      scopeMode: "full",
      scopeLimit: 35,
    });
    expect(spec.scope_mode).toBe("full");
    expect("scope_limit" in spec).toBe(false);
  });

  it("回测读取规则自身范围，旧请求上限不能伪装成执行范围", () => {
    expect(parseDeclaredDslScope('{"scope_limit":60}')).toEqual({
      mode: "limited",
      limit: 60,
    });
    expect(parseDeclaredDslScope('{"scope_mode":"full"}')).toEqual({
      mode: "full",
      limit: null,
    });
    expect(parseDeclaredDslScope('{"filter":"close > 0"}')).toEqual({
      mode: "limited",
      limit: 35,
    });
    expect(parseDeclaredDslScope("not-json")).toBeNull();
  });
});

describe("图表按订阅查询真实触发记录", () => {
  it("带订阅、标的与日期范围请求，不读取全局最近 40 条", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ total: 0, limit: 200, offset: 0, has_more: false, filters: {}, triggers: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await fetchEngineSubscriptionTriggers(42, {
      symbol: "NVDA",
      start: "2026-12-01",
      end: "2026-12-09",
      limit: 200,
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain("/api/engine/subscriptions/42/triggers");
    expect(url).toContain("symbol=NVDA");
    expect(url).toContain("start=2026-12-01");
    expect(url).toContain("end=2026-12-09");
    expect(url).toContain("limit=200");
  });
});
