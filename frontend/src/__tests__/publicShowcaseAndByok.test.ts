import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  extractStockSymbolFromPathname,
  resolveStockRouteSymbol,
} from "../lib/symbolRoute";
import {
  computeShowcaseTrendAnalysis,
  runShowcaseBacktest,
  runShowcaseBatchValidate,
  runShowcasePortfolioBacktest,
  runShowcaseWalkForward,
  synthesizeShowcaseCopilot,
  unpackBars,
} from "../../cloudflare-quant-engine.mjs";
import { handleFetch } from "../../cloudflare-edge-worker.mjs";
import {
  clearAllVisitorLocalData,
  exportVisitorLocalBundle,
  fetchByokBars,
  hasActiveLlmByok,
  hasActiveMarketByok,
  importVisitorLocalBundle,
  readByokVault,
  readVisitorWatchlist,
  saveByokVault,
  tryResolveByokAfterNotPreloaded,
  toggleVisitorWatchlistSymbol,
} from "../lib/byokVault";

function makeSyntheticDailyBars(count = 280, startPrice = 100, drift = 0.0012): [string, number, number, number, number, number][] {
  const out: [string, number, number, number, number, number][] = [];
  let px = startPrice;
  const start = Date.UTC(2025, 0, 2);
  let dayOffset = 0;
  for (let i = 0; i < count; i++) {
    while (true) {
      const d = new Date(start + dayOffset * 86400000);
      dayOffset++;
      const wd = d.getUTCDay();
      if (wd !== 0 && wd !== 6) {
        const wave = Math.sin(i / 9) * 0.018 + drift;
        const open = px;
        const close = Math.max(5, px * (1 + wave));
        const high = Math.max(open, close) * 1.012;
        const low = Math.min(open, close) * 0.988;
        out.push([d.toISOString().slice(0, 10), Number(open.toFixed(4)), Number(high.toFixed(4)), Number(low.toFixed(4)), Number(close.toFixed(4)), 1_200_000]);
        px = close;
        break;
      }
    }
  }
  return out;
}

describe("Public showcase deterministic quant engine & Edge Worker routes", () => {
  const nvdaBars = makeSyntheticDailyBars(280, 120, 0.0015);
  const spyBars = makeSyntheticDailyBars(280, 500, 0.0006);
  const btcBars = makeSyntheticDailyBars(280, 60000, 0.001);

  const barsPack = {
    as_of: "2026-12-06T00:00:00Z",
    symbols: {
      NVDA: { symbol: "NVDA", canonical_symbol: "NVDA", name: "英伟达", market: "us_equity", currency: "USD", market_timezone: "America/New_York", source: "showcase_eod_db", bars: nvdaBars },
      SPY: { symbol: "SPY", canonical_symbol: "SPY", name: "标普500 ETF", market: "us_equity", currency: "USD", market_timezone: "America/New_York", source: "showcase_eod_db", bars: spyBars },
      "BTC-USDT": { symbol: "BTC-USDT", canonical_symbol: "BTC-USDT", name: "比特币", market: "crypto", currency: "USDT", market_timezone: "UTC", source: "showcase_eod_db", bars: btcBars },
    },
  };

  it("resamples daily bars to weekly/monthly and computes Chanlun trend analysis", () => {
    const daily = unpackBars(nvdaBars, "1y", "1d");
    const weekly = unpackBars(nvdaBars, "1y", "1wk");
    expect(daily.length).toBe(252);
    expect(weekly.length).toBeGreaterThan(40);
    expect(weekly.length).toBeLessThan(70);

    const trend = computeShowcaseTrendAnalysis(barsPack.symbols.NVDA, nvdaBars, { interval: "1d", period: "1y", preset: "practical" });
    expect(trend.canonical_symbol).toBe("NVDA");
    expect(trend.chanlun?.bars.length).toBe(252);
    expect(trend.chanlun?.fractals.length).toBeGreaterThan(4);
    expect(trend.chanlun?.strokes.length).toBeGreaterThan(2);
    expect(trend.plan?.stop_loss).toBeGreaterThan(0);
    expect(trend.resonance?.levels.length).toBe(2);
  });

  it("runs causal single-stock, walk-forward, batch, portfolio, and copilot backtests", () => {
    const bt = runShowcaseBacktest(barsPack.symbols.NVDA, nvdaBars, spyBars, {
      symbol: "NVDA",
      strategy_id: "ma_trend_cross",
      period: "1y",
      initial_capital: 100000,
      commission: 1,
      slippage_pct: 0.001,
    });
    expect(bt.success).toBe(true);
    expect(bt.equity_curve.length).toBe(252);
    expect(bt.trades.length).toBeGreaterThan(0);
    expect(bt.metrics.final_equity).toBeGreaterThan(0);

    const wf = runShowcaseWalkForward(barsPack.symbols.NVDA, nvdaBars, spyBars, {
      symbol: "NVDA",
      strategy_id: "tsmom_vol_target",
      n_splits: 3,
    });
    expect(wf.success).toBe(true);
    expect(wf.folds.length).toBe(3);

    const batch = runShowcaseBatchValidate(barsPack, { symbols: ["NVDA", "SPY", "UNKNOWN"], strategy_id: "ma_trend_cross" });
    expect(batch.succeeded_count).toBe(2);
    expect(batch.leaderboard.find((x) => x.symbol === "UNKNOWN")?.success).toBe(false);

    const port = runShowcasePortfolioBacktest(barsPack, { universe_ref: "pool:US", top_n: 2, rebalance: "weekly", period: "1y" });
    expect(port.equity_curve.length).toBeGreaterThan(100);
    expect(port.metrics.final_equity).toBeGreaterThan(0);

    const copilot = synthesizeShowcaseCopilot(barsPack, { prompt: "美股动量前2只，每周调仓，回撤控制15%" });
    expect(copilot.dsl.top_n).toBe(2);
    expect(copilot.backtest?.metrics).toBeTruthy();

    // Micro-priced crypto tokens (e.g. PEPE-USDT at 0.00000346) must preserve significant digits instead of rounding to 0
    const microBars = Array.from({ length: 40 }, (_, i) => ({
      date: `2026-01-${String((i % 28) + 1).padStart(2, "0")}`,
      open: 0.0000034 + i * 0.00000002,
      high: 0.0000036 + i * 0.00000002,
      low: 0.0000033 + i * 0.00000002,
      close: 0.00000346 + i * 0.00000002,
      volume: 1_000_000_000,
    }));
    const microTrend = computeShowcaseTrendAnalysis(
      { symbol: "PEPE-USDT", canonical_symbol: "PEPE-USDT", name: "PEPE-USDT", market: "crypto", currency: "USDT" },
      microBars,
      { interval: "1d", period: "1y", live_byok: true },
    );
    expect(microTrend.primary_stage?.last_close).toBeGreaterThan(0);
    expect(microTrend.chanlun?.bars.at(-1)?.close).toBeGreaterThan(0);
  });

  it("serves public showcase endpoints on Edge Worker while keeping private routes strictly 401", async () => {
    const kv = new Map<string, string>([
      ["snapshots/showcase/bars_1d_pack.json", JSON.stringify(barsPack)],
      ["snapshots/showcase/quotes_pack.json", JSON.stringify({ generated_at: "2026-12-07T00:00:00Z", quotes: { NVDA: { symbol: "NVDA", price: 150, quality_status: "STALE" } } })],
      ["snapshots/showcase/screener_pack.json", JSON.stringify({ universe: { markets: [{ id: "US", label_zh: "美股核心池" }], themes: [], watchlist_groups: [] }, pools: { US: { pool: { id: "US" }, all_items: [{ symbol: "NVDA", canonical_symbol: "NVDA", composite_score: 82 }], items: [{ symbol: "NVDA", canonical_symbol: "NVDA", composite_score: 82 }] } } })],
      ["snapshots/showcase/catalog_pack.json", JSON.stringify({ strategies: [{ id: "ma_trend_cross", name: "均线趋势" }], engine_library: { strategies_count: 1, indicators_count: 0, strategies: [], indicators: [] }, engine_universes: { watchlist_total: 0, watchlist_groups: [] }, copilot_presets: { presets: [], llm_configured: false } })],
    ]);
    const env = {
      PRIVATE_HOSTNAME: "qp.16150587.xyz",
      SNAPSHOTS_KV: {
        get: async (k: string) => (kv.has(k) ? JSON.parse(kv.get(k)!) : null),
        put: async (k: string, v: string) => {
          kv.set(k, v);
        },
      },
      ASSETS: { fetch: async () => new Response("not found", { status: 404 }) },
    };

    const healthResp = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/settings/health"), env);
    expect(healthResp.status).toBe(200);
    const healthJson = await healthResp.json();
    expect(healthJson.environment).toBe("cloud_public_showcase");
    expect(["HEALTHY", "DEGRADED"]).toContain(healthJson.subsystems_v2?.local_engine?.status);
    expect(healthJson.snapshot_generated_at).toBe("2026-12-06T00:00:00Z");

    // QPR-002: equity intraday 1h/4h without intraday pack & offline upstream must return clean HTTP 200 empty bars (never 1d!)
    const offlineFetch = (async () => new Response("upstream unavailable", { status: 503 })) as unknown as typeof fetch;
    const intradayMissing = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/market/bars/NVDA?period=1mo&interval=1h"),
      env,
      offlineFetch,
    );
    expect(intradayMissing.status).toBe(200);
    const intradayBody = await intradayMissing.json();
    expect(intradayBody.available).toBe(false);
    expect(intradayBody.bars).toEqual([]);
    expect(intradayBody.count).toBe(0);
    expect(intradayBody.code).toBe("INTERVAL_UNAVAILABLE");
    expect(typeof intradayBody.degraded_reason).toBe("string");

    // QPR-001: symbolRoute prioritizes real browser pathname over static export fallback param
    expect(extractStockSymbolFromPathname("/stock/SOXL")).toBe("SOXL");
    expect(extractStockSymbolFromPathname("/stock/0700.HK/")).toBe("0700.HK");
    expect(resolveStockRouteSymbol("NVDA", "/stock/SOXL")).toBe("SOXL");
    expect(resolveStockRouteSymbol("NVDA", "/stock/NVDA")).toBe("NVDA");

    const uniResp = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/screener/universe"), env);
    expect(uniResp.status).toBe(200);
    const uniJson = await uniResp.json();
    expect(Array.isArray(uniJson.watchlist_groups)).toBe(true);
    expect(uniJson.watchlist_groups.length).toBe(0);

    const engUniResp = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/engine/universes"), env);
    expect(engUniResp.status).toBe(200);
    const engUniJson = await engUniResp.json();
    expect(engUniJson.watchlist_groups.length).toBeGreaterThanOrEqual(1);
    expect(engUniJson.watchlist_groups[0].id).toBe("pool:US");
    expect(engUniJson.watchlist_groups[0].symbols).toContain("NVDA");

    const scanResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/screener/scan", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ pool: "US" }),
      }),
      env,
    );
    expect(scanResp.status).toBe(200);
    expect((await scanResp.json()).all_items.length).toBe(1);

    const trendResp = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/trend/analyze/NVDA?interval=1d&period=1y"), env);
    expect(trendResp.status).toBe(200);
    expect((await trendResp.json()).chanlun.bars.length).toBe(252);

    const btResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/backtest/run", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ symbol: "NVDA", strategy_id: "ma_trend_cross", period: "1y" }),
      }),
      env,
    );
    expect(btResp.status).toBe(200);
    expect((await btResp.json()).success).toBe(true);

    const missingResp = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/market/bars/IONQ"), env);
    expect(missingResp.status).toBe(404);
    expect((await missingResp.json()).detail.code).toBe("SHOWCASE_SYMBOL_NOT_PRELOADED");

    // Zero-key public *-USDT crypto resolved same-origin at Cloudflare Edge
    const mockCryptoFetch = async () =>
      new Response(
        JSON.stringify(
          Array.from({ length: 40 }, (_, i) => [
            Date.UTC(2026, 0, 1 + i),
            String(0.0000034 + i * 0.00000002),
            String(0.0000036 + i * 0.00000002),
            String(0.0000033 + i * 0.00000002),
            String(0.00000346 + i * 0.00000002),
            "1000000000",
          ]),
        ),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    const liveCryptoResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/trend/analyze/PEPE-USDT?interval=1d&period=1y"),
      env,
      mockCryptoFetch as unknown as typeof fetch,
    );
    expect(liveCryptoResp.status).toBe(200);
    const liveCryptoJson = await liveCryptoResp.json();
    expect(liveCryptoJson.data_quality.quality_status).toBe("REALTIME");
    expect(liveCryptoJson.primary_stage.last_close).toBeGreaterThan(0);

    const privBlocked = await handleFetch(new Request("https://quantpilot-web.example.workers.dev/api/trading/accounts"), env);
    expect(privBlocked.status).toBe(401);

    const writeBlocked = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/trading/orders/intent", {
        method: "POST",
        body: JSON.stringify({}),
      }),
      env,
    );
    expect(writeBlocked.status).toBe(401);
  });
});

describe("Browser-local BYOK vault & visitor local storage", () => {
  const store = new Map<string, string>();
  const origWindow = globalThis.window;

  beforeEach(() => {
    store.clear();
    Object.defineProperty(globalThis, "window", {
      value: {
        localStorage: {
          getItem: (k: string) => store.get(k) ?? null,
          setItem: (k: string, v: string) => store.set(k, v),
          removeItem: (k: string) => store.delete(k),
        },
        dispatchEvent: () => true,
      },
      configurable: true,
    });
  });

  afterEach(() => {
    Object.defineProperty(globalThis, "window", { value: origWindow, configurable: true });
  });

  it("saves BYOK keys locally, manages visitor watchlist, and exports redacted backups by default", async () => {
    expect(hasActiveMarketByok()).toBe(false);
    expect(hasActiveLlmByok()).toBe(false);
    // 首次访问没有自选就是空：不得用演示标的冒充「我的自选」。
    expect(readVisitorWatchlist()).toEqual([]);

    saveByokVault({
      marketProvider: "twelvedata",
      marketApiKey: "td_demo_key_123456",
      llmProvider: "deepseek",
      llmApiKey: "sk-demo-key-987654",
    });
    expect(hasActiveMarketByok()).toBe(true);
    expect(hasActiveLlmByok()).toBe(true);
    expect(readByokVault().marketProvider).toBe("twelvedata");

    // BYOK 只能替代行情读取，不能在前端跑第二套回测引擎。
    saveByokVault({ ...readByokVault(), preferLiveByok: true });
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { origin: "http://localhost:3000" },
    });
    expect(
      await tryResolveByokAfterNotPreloaded("/api/backtest/run", {
        method: "POST",
        body: JSON.stringify({ symbol: "NVDA", strategy_id: "ma_trend_cross" }),
      }),
    ).toBeNull();
    saveByokVault({ ...readByokVault(), preferLiveByok: false });

    const toggled = toggleVisitorWatchlistSymbol("PLTR");
    expect(toggled.added).toBe(true);
    expect(readVisitorWatchlist()).toContain("PLTR");

    const redacted = exportVisitorLocalBundle(false);
    expect(redacted.watchlist).toContain("PLTR");
    expect(redacted.byok?.marketApiKey).toBeUndefined();
    expect(redacted.byok?.llmApiKey).toBeUndefined();

    clearAllVisitorLocalData();
    expect(hasActiveMarketByok()).toBe(false);

    const restored = importVisitorLocalBundle(redacted);
    expect(restored.watchlistCount).toBe(1);
    expect(restored.keysImported).toBe(false);
  });

  it("coalesces concurrent zero-key crypto fetches and falls back to Bitget when Binance fails", async () => {
    const origFetch = globalThis.fetch;
    let binanceCalls = 0;
    let bitgetCalls = 0;
    const sampleRows = Array.from({ length: 40 }, (_, i) => [
      String(Date.UTC(2026, 0, 1 + i)),
      "50.0",
      "52.0",
      "49.0",
      String(50.5 + i * 0.2),
      "10000",
    ]);
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("data-api.binance.vision")) {
        binanceCalls += 1;
        throw new Error("simulated TLS reset");
      }
      if (url.includes("api.bitget.com")) {
        bitgetCalls += 1;
        return new Response(JSON.stringify({ code: "00000", data: sampleRows }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      throw new Error("unexpected url: " + url);
    }) as typeof fetch;

    try {
      const [r1, r2, r3] = await Promise.all([
        fetchByokBars("COALESCE-USDT", "1y"),
        fetchByokBars("COALESCE-USDT", "1mo"),
        fetchByokBars("COALESCE-USDT", "1y"),
      ]);
      expect(binanceCalls).toBe(1);
      expect(bitgetCalls).toBe(1);
      expect(r1?.source).toBe("bitget_public_cors");
      expect(r1?.bars.length).toBe(40);
      expect(r2?.bars.length).toBe(30);
      expect(r3?.bars.length).toBe(40);
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
