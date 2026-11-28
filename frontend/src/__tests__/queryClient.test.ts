import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildCompositeQueryKey,
  canonicalizeQueryParams,
  createQuantPilotQueryClient,
  guardSymbolIdentity,
  isMatchingSymbolResponse,
  normalizeIntervalKey,
  queryKeys,
} from "../lib/queryClient";
import { fetchMarketSnapshot, type ApiError } from "../lib/api";

describe("Unified TanStack Query composite cache keys & identity guards (F07)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("produces deterministic composite keys regardless of param key insertion order", () => {
    const keyA = buildCompositeQueryKey({
      domain: "market.snapshot",
      symbol: "nvda",
      market: "us",
      interval: "240m",
      adjustment: "SPLIT_ADJUSTED",
      currency: "usd",
      scope: "local_research",
      params: { b: 2, a: 1, nested: { z: true, m: "ok" } },
    });

    const keyB = buildCompositeQueryKey({
      domain: "MARKET.SNAPSHOT",
      symbol: " NVDA ",
      market: "US",
      interval: "4h",
      adjustment: "split_adjusted",
      currency: "USD",
      scope: "LOCAL_RESEARCH",
      params: { nested: { m: "ok", z: true }, a: 1, b: 2 },
    });

    expect(JSON.stringify(keyA)).toBe(JSON.stringify(keyB));
    expect(keyA[2].interval).toBe("4h");
    expect(keyA[2].adjustment).toBe("split_adjusted");
  });

  it("strictly isolates cache keys across interval, adjustment, currency, market, and scope", () => {
    const rawKey = queryKeys.bars({ symbol: "0700.HK", interval: "1d", adjustment: "raw", currency: "HKD", scope: "PUBLIC" });
    const adjKey = queryKeys.bars({ symbol: "0700.HK", interval: "1d", adjustment: "forward", currency: "HKD", scope: "PUBLIC" });
    const fourHourKey = queryKeys.bars({ symbol: "0700.HK", interval: "4h", adjustment: "raw", currency: "HKD", scope: "PUBLIC" });
    const cnyKey = queryKeys.bars({ symbol: "0700.HK", interval: "1d", adjustment: "raw", currency: "CNY", scope: "PUBLIC" });
    const adminKey = queryKeys.bars({ symbol: "0700.HK", interval: "1d", adjustment: "raw", currency: "HKD", scope: "ADMIN" });

    const serialized = new Set([rawKey, adjKey, fourHourKey, cnyKey, adminKey].map((k) => JSON.stringify(k)));
    expect(serialized.size).toBe(5);
  });

  it("normalizes interval aliases and strips undefined fields in canonicalizeQueryParams", () => {
    expect(normalizeIntervalKey("240m")).toBe("4h");
    expect(normalizeIntervalKey("60m")).toBe("1h");
    expect(normalizeIntervalKey("1d")).toBe("1d");
    expect(canonicalizeQueryParams({ b: undefined, a: [1, undefined, { d: 2, c: 1 }] })).toEqual({
      a: [1, null, { c: 1, d: 2 }],
    });
  });

  it("blocks stale out-of-order responses during rapid cross-market symbol switches", () => {
    const switchSequence = ["NVDA", "TSLA", "0700.HK", "600519.SH", "BTC-USDT"];
    const finalActiveSymbol = switchSequence[switchSequence.length - 1];

    // Stale delayed responses from earlier symbols must be rejected
    for (const staleSym of switchSequence.slice(0, -1)) {
      expect(isMatchingSymbolResponse(finalActiveSymbol, staleSym)).toBe(false);
      expect(guardSymbolIdentity(finalActiveSymbol, { symbol: staleSym, price: 100 })).toBeNull();
    }

    // Matching symbol (case-insensitive or via canonical_symbol) passes guard
    const matchingPayload = { symbol: "btc-usdt", canonical_symbol: "BTC-USDT", close: 84200 };
    expect(guardSymbolIdentity(finalActiveSymbol, matchingPayload)).toEqual(matchingPayload);
    expect(isMatchingSymbolResponse("600519.SH", "600519", "600519.SH")).toBe(true);
  });

  it("configures QueryClient not to retry ABORTED or 4xx/409 responses", () => {
    const qc = createQuantPilotQueryClient();
    const retryFn = qc.getDefaultOptions().queries?.retry;
    expect(typeof retryFn).toBe("function");
    if (typeof retryFn === "function") {
      expect(retryFn(0, { code: "ABORTED", status: 0 } as ApiError)).toBe(false);
      expect(retryFn(0, { code: "SYNC_VERSION_CONFLICT", status: 409 } as ApiError)).toBe(false);
      expect(retryFn(0, { code: "UNAUTHORIZED", status: 401 } as ApiError)).toBe(false);
      expect(retryFn(0, { code: "SERVER_ERROR", status: 503 } as ApiError)).toBe(true);
      expect(retryFn(1, { code: "SERVER_ERROR", status: 503 } as ApiError)).toBe(false);
    }
  });

  it("propagates external AbortSignal and rejects with ABORTED when cancelled mid-flight", async () => {
    const controller = new AbortController();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => {
      return new Promise((_resolve, reject) => {
        const sig = init?.signal;
        if (sig?.aborted) {
          const abortErr = new Error("Aborted");
          abortErr.name = "AbortError";
          reject(abortErr);
          return;
        }
        sig?.addEventListener("abort", () => {
          const abortErr = new Error("Aborted");
          abortErr.name = "AbortError";
          reject(abortErr);
        });
      });
    });

    const pending = fetchMarketSnapshot("NVDA", { interval: "4h", adjustment: "raw" }, { signal: controller.signal });
    controller.abort();

    await expect(pending).rejects.toMatchObject({ code: "ABORTED" });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0];
    expect(init?.signal).toBeDefined();
  });
});
