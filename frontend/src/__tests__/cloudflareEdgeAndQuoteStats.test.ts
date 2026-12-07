import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import {
  applyCloudflareAccessHeaders,
  EDGE_FALLBACK_STATUSES,
  resolveEdgeSnapshotKey,
  tryReadEdgeSnapshotFallback,
} from "../lib/edgeSnapshots";
import { fmtTurnoverAmount, fmtTurnoverRate } from "../features/stock/stockHelpers";

vi.mock("@/components/ui", () => ({
  fmtPct: (v: number, digits = 2) => `${v.toFixed(digits)}%`,
}));

vi.mock("@/lib/auth", () => ({
  getServerSession: vi.fn(async () => null),
  isAdminSession: vi.fn(() => false),
}));

vi.mock("@/lib/redis", () => ({
  checkRateLimit: vi.fn(async () => ({ success: true, limit: 60, remaining: 59 })),
  checkDailyBudget: vi.fn(async () => ({ allowed: true, count: 1, limit: 50 })),
}));

describe("Cloudflare edge snapshot helpers and quote turnover formatting", () => {
  const envBackup = { ...process.env };

  beforeEach(() => {
    process.env = { ...envBackup };
  });

  afterEach(() => {
    process.env = { ...envBackup };
    vi.restoreAllMocks();
  });

  it("injects CF-Access headers only when both client id and secret are present", () => {
    const h1 = applyCloudflareAccessHeaders(new Headers());
    expect(h1.has("CF-Access-Client-Id")).toBe(false);

    process.env.CF_ACCESS_CLIENT_ID = "cf-id-123";
    process.env.CF_ACCESS_CLIENT_SECRET = "cf-secret-xyz";
    const h2 = applyCloudflareAccessHeaders(new Headers());
    expect(h2.get("CF-Access-Client-Id")).toBe("cf-id-123");
    expect(h2.get("CF-Access-Client-Secret")).toBe("cf-secret-xyz");
  });

  it("resolves only whitelisted public snapshot paths and validates JSON payloads", async () => {
    expect(resolveEdgeSnapshotKey("workbench/bootstrap")).toBe("snapshots/edge/workbench_bootstrap.json");
    expect(resolveEdgeSnapshotKey("market/sectors", new URLSearchParams("market=hk"))).toBe(
      "snapshots/edge/sector_heatmap_hk.json",
    );
    expect(resolveEdgeSnapshotKey("market/sectors", new URLSearchParams("market=cn"))).toBe(
      "snapshots/edge/sector_heatmap_cn.json",
    );
    expect(resolveEdgeSnapshotKey("market/sectors", new URLSearchParams("market=crypto"))).toBe(
      "snapshots/edge/sector_heatmap_crypto.json",
    );
    expect(resolveEdgeSnapshotKey("trading/orders")).toBeNull();
    expect(EDGE_FALLBACK_STATUSES.has(530)).toBe(true);

    process.env.R2_SNAPSHOT_BASE_URL = "https://snapshots.example.com";
    const okSnap = await tryReadEdgeSnapshotFallback("market/overview", {
      fetchImpl: (async () =>
        new Response(JSON.stringify({ market_regime: "NEUTRAL", snapshot_mode: "r2_edge_fallback" }), {
          status: 200,
          headers: { "content-type": "application/json" },
        })) as unknown as typeof fetch,
    });
    expect(okSnap).toMatchObject({
      source: "r2-snapshot",
      data: { market_regime: "NEUTRAL", offline_snapshot: true, quality_status: "STALE" },
    });

    delete process.env.R2_SNAPSHOT_BASE_URL;
    const staticSnap = await tryReadEdgeSnapshotFallback("market/sectors", {
      searchParams: new URLSearchParams("market=hk"),
      requestOrigin: "https://quantpilot-web.example.workers.dev",
      fetchImpl: (async (url: string | URL | Request) => {
        expect(String(url)).toBe("https://quantpilot-web.example.workers.dev/snapshots/edge/sector_heatmap_hk.json");
        return new Response(JSON.stringify({ market: "hk", sectors: [] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }) as unknown as typeof fetch,
    });
    expect(staticSnap).toMatchObject({
      source: "edge-static-snapshot",
      data: { market: "hk", offline_snapshot: true, quality_status: "STALE" },
    });

    process.env.R2_SNAPSHOT_BASE_URL = "https://snapshots.example.com";
    const arrayRejected = await tryReadEdgeSnapshotFallback("market/overview", {
      fetchImpl: (async () =>
        new Response(JSON.stringify([1, 2, 3]), { status: 200 })) as unknown as typeof fetch,
    });
    expect(arrayRejected).toBeNull();
  });

  it("falls back to static snapshot immediately in cloud mode when BACKEND_URL is loopback, and returns 503 LOCAL_ENGINE_OFFLINE for uncached paths", async () => {
    process.env.RUNTIME_MODE = "cloud";
    process.env.BACKEND_URL = "http://127.0.0.1:8000";
    delete process.env.R2_SNAPSHOT_BASE_URL;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "https://app.example.com/snapshots/edge/sector_heatmap_cn.json") {
        return new Response(JSON.stringify({ market: "cn", sectors: [{ symbol: "512480.SS", name: "半导体" }] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      return new Response("not found", { status: 404 });
    });

    const { GET } = await import("../app/api/qp/[...path]/route");
    const reqHit = new NextRequest("https://app.example.com/api/qp/market/sectors?market=cn", { method: "GET" });
    const resHit = await GET(reqHit, { params: Promise.resolve({ path: ["market", "sectors"] }) });
    expect(resHit.status).toBe(200);
    expect(resHit.headers.get("x-quantpilot-edge-fallback")).toBe("edge-static-snapshot");
    expect(resHit.headers.get("x-quantpilot-data-stale")).toBe("true");
    expect(await resHit.json()).toMatchObject({ market: "cn", offline_snapshot: true, quality_status: "STALE" });

    const reqMiss = new NextRequest("https://app.example.com/api/qp/market/quote/NVDA", { method: "GET" });
    const resMiss = await GET(reqMiss, { params: Promise.resolve({ path: ["market", "quote", "NVDA"] }) });
    expect(resMiss.status).toBe(503);
    expect(resMiss.headers.get("x-quantpilot-edge-fallback")).toBe("unavailable");
    expect(await resMiss.json()).toMatchObject({
      detail: { code: "LOCAL_ENGINE_OFFLINE", offline: true },
    });
  });

  it("falls back to R2 snapshot on 530 in cloud public GET and forwards cf-connecting-ip / CF-Access headers", async () => {
    process.env.RUNTIME_MODE = "cloud";
    process.env.BACKEND_URL = "https://origin.example.com";
    process.env.INTERNAL_SERVICE_SECRET = "secret-value-at-least-24-chars";
    process.env.CF_ACCESS_CLIENT_ID = "id-abc";
    process.env.CF_ACCESS_CLIENT_SECRET = "sec-xyz";
    process.env.R2_SNAPSHOT_BASE_URL = "https://r2.example.com";

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.startsWith("https://origin.example.com")) {
        const hdrs = new Headers(init?.headers);
        expect(hdrs.get("CF-Access-Client-Id")).toBe("id-abc");
        expect(hdrs.get("CF-Access-Client-Secret")).toBe("sec-xyz");
        return new Response("Tunnel offline", { status: 530 });
      }
      if (url === "https://r2.example.com/snapshots/edge/workbench_bootstrap.json") {
        return new Response(JSON.stringify({ mode: "r2_snapshot", ok: true }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      return new Response("not found", { status: 404 });
    });

    const { GET } = await import("../app/api/qp/[...path]/route");
    const req = new NextRequest("https://app.example.com/api/qp/workbench/bootstrap", {
      method: "GET",
      headers: {
        "cf-connecting-ip": "203.0.113.42",
        "x-forwarded-for": "198.51.100.7",
      },
    });
    const res = await GET(req, { params: Promise.resolve({ path: ["workbench", "bootstrap"] }) });
    expect(res.status).toBe(200);
    expect(res.headers.get("x-quantpilot-edge-fallback")).toBe("r2-snapshot");
    expect(await res.json()).toMatchObject({ mode: "r2_snapshot", ok: true });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  it("formats real turnover amount and turnover rate while keeping missing values strictly 不可用", () => {
    expect(fmtTurnoverAmount(null, "CNY")).toBe("不可用");
    expect(fmtTurnoverAmount(undefined, "USD")).toBe("不可用");
    expect(fmtTurnoverAmount(-10, "CNY")).toBe("不可用");
    expect(fmtTurnoverAmount(2375000000, "CNY")).toBe("23.75 亿元");
    expect(fmtTurnoverAmount(560000, "HKD")).toBe("56.00 万港元");

    expect(fmtTurnoverRate(null)).toBe("不可用");
    expect(fmtTurnoverRate(undefined)).toBe("不可用");
    expect(fmtTurnoverRate(-0.5)).toBe("不可用");
    expect(fmtTurnoverRate(3.456)).toBe("3.46%");
  });

  it("enforces split-domain public/private routing, KV priority, and /api/qp/session in cloudflare-edge-worker", async () => {
    const { handleFetch } = await import("../../cloudflare-edge-worker.mjs");
    const kvStore = new Map<string, string>([
      [
        "snapshots/edge/market_overview.json",
        JSON.stringify({ market_regime: "BULL_KV", source: "kv_sync" }),
      ],
    ]);
    const mockEnv = {
      PRIVATE_HOSTNAME: "qp.16150587.xyz",
      CF_ACCESS_TEAM_DOMAIN: "achris233.cloudflareaccess.com",
      CF_ACCESS_AUD: "aud-test-123",
      BACKEND_URL: "https://backend.example.up.railway.app",
      INTERNAL_SERVICE_SECRET: "super-secret-token-value-12345678",
      SNAPSHOTS_KV: {
        get: async (key: string) => {
          const v = kvStore.get(key);
          return v ? JSON.parse(v) : null;
        },
        put: async (key: string, val: string) => {
          kvStore.set(key, val);
        },
      },
      ASSETS: {
        fetch: async () =>
          new Response(JSON.stringify({ market_regime: "STATIC_FALLBACK" }), {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
      },
    };

    // 1. Public workers.dev /api/qp/session returns public readonly viewer
    const pubSession = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/qp/session"),
      mockEnv,
    );
    expect(pubSession.status).toBe(200);
    expect(await pubSession.json()).toMatchObject({
      role: "public",
      access_tier: "PUBLIC_READ_ONLY",
      can_access_private: false,
      can_manage_paper_account: false,
    });

    // 2. Public workers.dev prefers KV snapshot over static ASSETS and marks STALE
    const kvHit = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/qp/market/overview"),
      mockEnv,
    );
    expect(kvHit.status).toBe(200);
    expect(kvHit.headers.get("x-quantpilot-edge-fallback")).toBe("edge-kv-snapshot");
    expect(kvHit.headers.get("x-quantpilot-data-stale")).toBe("true");
    expect(await kvHit.json()).toMatchObject({
      market_regime: "BULL_KV",
      offline_snapshot: true,
      quality_status: "STALE",
    });

    // 3. Private host without Cloudflare Access JWT is rejected with 401 AUTH_REQUIRED
    const unauthPrivate = await handleFetch(
      new Request("https://qp.16150587.xyz/api/qp/trading/accounts"),
      mockEnv,
    );
    expect(unauthPrivate.status).toBe(401);
    expect(await unauthPrivate.json()).toMatchObject({
      detail: { code: "AUTH_REQUIRED" },
    });

    // 4. Internal KV sync rejects wrong secret and accepts valid secret
    const badSync = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/internal/snapshots", {
        method: "POST",
        headers: { "content-type": "application/json", "X-QuantPilot-Service-Secret": "wrong" },
        body: JSON.stringify({ snapshots: {} }),
      }),
      mockEnv,
    );
    expect(badSync.status).toBe(401);

    const goodSync = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/internal/snapshots", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-QuantPilot-Service-Secret": "super-secret-token-value-12345678",
        },
        body: JSON.stringify({
          snapshots: {
            "snapshots/edge/formal_signals.json": { items: [], quality_status: "EOD" },
          },
        }),
      }),
      mockEnv,
    );
    expect(goodSync.status).toBe(200);
    expect(await goodSync.json()).toMatchObject({ ok: true, updated_count: 1 });

    // 5. Bare /api/* paths mirror next.config.mjs rewrites on Cloudflare Workers
    const bareKvHit = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/market/overview"),
      mockEnv,
    );
    expect(bareKvHit.status).toBe(200);
    expect(bareKvHit.headers.get("x-quantpilot-edge-fallback")).toBe("edge-kv-snapshot");

    const barePubPrivate = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/trading/accounts"),
      mockEnv,
    );
    expect(barePubPrivate.status).toBe(401);

    const bareUnauthPrivate = await handleFetch(
      new Request("https://qp.16150587.xyz/api/trading/accounts"),
      mockEnv,
    );
    expect(bareUnauthPrivate.status).toBe(401);

    const mastraRoute = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/mastra/analyze"),
      mockEnv,
    );
    expect(mastraRoute.status).toBe(503);

    const researchRedirect = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/research"),
      mockEnv,
    );
    expect(researchRedirect.status).toBe(308);
    expect(researchRedirect.headers.get("location")).toBe(
      "https://quantpilot-web.example.workers.dev/stock/NVDA?tab=report",
    );
  });

  it("serves all 2nd/3rd-level Cloudflare Edge quant endpoints on real showcase packs with zero 401/503 and finite math", async () => {
    const fs = await import("node:fs");
    const path = await import("node:path");
    const { handleFetch } = await import("../../cloudflare-edge-worker.mjs");

    const publicDir = path.resolve(process.cwd(), "public");
    const jsonCache = new Map<string, string>();
    const readPublicJson = (rel: string): string | null => {
      if (jsonCache.has(rel)) return jsonCache.get(rel)!;
      const full = path.join(publicDir, rel.replace(/^\/+/, ""));
      if (!fs.existsSync(full)) return null;
      const txt = fs.readFileSync(full, "utf8");
      jsonCache.set(rel, txt);
      return txt;
    };

    const realEnv = {
      PRIVATE_HOSTNAME: "qp.16150587.xyz",
      BACKEND_URL: "http://127.0.0.1:8000",
      ASSETS: {
        fetch: async (req: Request | string) => {
          const u = new URL(typeof req === "string" ? req : req.url);
          const txt = readPublicJson(u.pathname);
          if (txt != null) {
            return new Response(txt, {
              status: 200,
              headers: { "content-type": "application/json; charset=utf-8" },
            });
          }
          return new Response("Not Found", { status: 404 });
        },
      },
    };

    const assertFinitePayload = (obj: unknown, label: string) => {
      const visit = (v: unknown, keyPath: string) => {
        if (typeof v === "number") {
          expect(Number.isFinite(v), `${label}.${keyPath} must be finite`).toBe(true);
        } else if (Array.isArray(v)) {
          for (let i = 0; i < v.length; i += 1) visit(v[i], `${keyPath}[${i}]`);
        } else if (v && typeof v === "object") {
          for (const [k, val] of Object.entries(v as Record<string, unknown>)) {
            expect(val, `${label}.${keyPath}.${k} must not be undefined`).not.toBeUndefined();
            visit(val, `${keyPath}.${k}`);
          }
        }
      };
      visit(obj, "root");
    };

    const callGet = async (p: string) => {
      const res = await handleFetch(
        new Request(`https://quantpilot-web.example.workers.dev${p}`, { method: "GET" }),
        realEnv,
      );
      expect(res.status, `GET ${p} status`).toBe(200);
      const data = await res.json();
      assertFinitePayload(data, `GET ${p}`);
      return data;
    };

    const callPost = async (p: string, body: Record<string, unknown>) => {
      const res = await handleFetch(
        new Request(`https://quantpilot-web.example.workers.dev${p}`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        }),
        realEnv,
      );
      expect(res.status, `POST ${p} status`).toBe(200);
      const data = await res.json();
      assertFinitePayload(data, `POST ${p}`);
      return data;
    };

    // 1. Theme Rotation across 1d / 5d / 20d / 60d
    for (const h of ["1d", "5d", "20d", "60d"] as const) {
      const rot = await callGet(`/api/intelligence/rotation?horizon=${h}&include_sectors=true`);
      expect(rot.horizon).toBe(h);
      expect(rot.window).toBe(h);
      expect(Array.isArray(rot.themes)).toBe(true);
      expect(rot.themes.length).toBeGreaterThanOrEqual(4);
      expect(rot.themes[0].rank).toBe(1);
      expect(typeof rot.themes[0].equal_weight_return_pct).toBe("number");
      expect(Array.isArray(rot.themes[0].leaders)).toBe(true);
      expect(Array.isArray(rot.themes[0].laggards)).toBe(true);
      expect(Array.isArray(rot.themes[0].constituents)).toBe(true);
      expect(Array.isArray(rot.sectors)).toBe(true);
      expect(rot.sectors.length).toBeGreaterThan(0);
      expect(rot.breadth.total).toBeGreaterThan(10);
      expect(Array.isArray(rot.overlap_warnings)).toBe(true);
    }

    // 2. Pattern Catalog (all 12+ UI required keys), Custom Symbol Scan, Unified Signals & 2Y Backtest
    const patCat = await callGet("/api/engine/patterns");
    expect(patCat.total_patterns).toBeGreaterThanOrEqual(36);
    const allKeys = new Set(
      patCat.groups.flatMap((g: { patterns: { key: string }[] }) => g.patterns.map((p) => p.key)),
    );
    for (const reqKey of [
      "vol_contraction_squeeze",
      "bollinger_squeeze_break",
      "vol_confirmed_breakout",
      "pullback_ma20_hold",
      "rsi_oversold_turn",
      "hammer_reversal",
      "breakout_20d_high",
      "price_volume_resonance",
      "high_vol_stalling",
      "shooting_star",
      "supertrend_flip_bear",
      "ma_bull_stack",
    ]) {
      expect(allKeys.has(reqKey), `missing pattern key ${reqKey}`).toBe(true);
    }

    const patScanCustom = await callPost("/api/engine/patterns/scan", {
      symbols: ["NVDA", "AAPL", "MSFT", "TSM", "AVGO", "0700.HK"],
      pattern_keys: ["ma_bull_stack", "vol_contraction_squeeze", "breakout_20d_high"],
      match_mode: "OR",
    });
    expect(patScanCustom.symbols_scanned).toBe(6);
    expect(Array.isArray(patScanCustom.items)).toBe(true);

    const sigCat = await callGet("/api/engine/signals/catalog");
    expect(sigCat.count).toBe(6);
    expect(sigCat.signals.some((s: { signal_id: string }) => s.signal_id === "vol_squeeze")).toBe(true);

    const sigScan = await callPost("/api/engine/signals/scan", {
      universe_ref: "pool:US",
      recent_bars: 5,
      max_symbols: 25,
    });
    expect(sigScan.symbols_scanned).toBeGreaterThan(5);
    expect(Array.isArray(sigScan.hits)).toBe(true);

    const patBt = await callPost("/api/engine/signals/backtest", {
      pattern_keys: ["vol_contraction_squeeze", "breakout_20d_high", "pullback_ma20_hold"],
      match_mode: "OR",
      universe_ref: "pool:US",
      primary_horizon: 10,
      period: "2y",
      max_symbols: 15,
    });
    expect(patBt.symbols_evaluated).toBeGreaterThan(5);
    expect(patBt.total_events).toBeGreaterThan(0);
    expect(patBt.horizons["5d"]).toBeDefined();
    expect(patBt.horizons["10d"]).toBeDefined();
    expect(patBt.horizons["20d"]).toBeDefined();
    expect(Array.isArray(patBt.recent_events)).toBe(true);

    const sigBt = await callPost("/api/engine/signals/backtest", {
      signal_id: "momentum_resonance",
      universe_ref: "pool:US",
      primary_horizon: 10,
      period: "2y",
      max_symbols: 12,
    });
    expect(sigBt.signal_id).toBe("momentum_resonance");
    expect(sigBt.config?.signal_id).toBe("momentum_resonance");
    expect(sigBt.horizons["10d"].sample_count).toBeGreaterThanOrEqual(0);

    // 3. Stock Orderflow Proxy & Options Wall Graceful 200 Fallback
    const orderflow = await callGet("/api/orderflow/NVDA?interval=1d&lookback=90&anchor=session");
    expect(orderflow.available).toBe(true);
    expect(orderflow.delta_source).toBe("BAR_PROXY");
    expect(orderflow.delta_source_badge_zh).toContain("OHLCV");
    expect(orderflow.series.length).toBeGreaterThanOrEqual(60);
    expect(orderflow.leg_profile.available).toBe(true);
    expect(typeof orderflow.leg_profile.poc_price).toBe("number");
    expect(typeof orderflow.leg_profile.vah_price).toBe("number");
    expect(typeof orderflow.leg_profile.val_price).toBe("number");
    expect(orderflow.leg_profile.rows.length).toBe(18);

    const optsResp = await callGet("/api/market/options/NVDA");
    expect(optsResp.available).toBe(false);
    expect(optsResp.supported).toBe(false);
    expect(optsResp.reason).toContain("云端公开只读模式");

    // 4. 20-Factor Cross-Sectional Lab
    const facCat = await callGet("/api/engine/factors/catalog");
    expect(facCat.count).toBe(20);
    expect(facCat.factors.some((f: { factor_id: string }) => f.factor_id === "ret_20d")).toBe(true);
    expect(facCat.factors.some((f: { factor_id: string }) => f.factor_id === "pe_ratio")).toBe(true);

    const facEval = await callPost("/api/engine/factors/evaluate", {
      factor_ids: ["ret_20d", "volatility_20d", "cmf_20", "pe_ratio"],
      universe_ref: "pool:US",
      period: "1y",
      primary_horizon: 5,
      quantiles: 5,
      rebalance_days: 5,
      max_symbols: 25,
    });
    expect(facEval.symbols_evaluated).toBeGreaterThanOrEqual(10);
    expect(facEval.factors.length).toBe(4);
    const ret20 = facEval.factors.find((f: { factor_id: string }) => f.factor_id === "ret_20d");
    expect(typeof ret20.mean_ic_aligned).toBe("number");
    expect(typeof ret20.ic_ir).toBe("number");
    expect(typeof ret20.t_stat).toBe("number");
    expect(ret20.quantile_backtest.buckets.length).toBe(5);
    expect(ret20.quantile_backtest.equity_curves.length).toBeGreaterThan(5);
    expect(typeof ret20.quantile_backtest.survives_2x_cost).toBe("boolean");
    const peFac = facEval.factors.find((f: { factor_id: string }) => f.factor_id === "pe_ratio");
    expect(peFac.lifecycle_state).toBe("PIT_DATA_REQUIRED");
    expect(peFac.mean_ic_aligned).toBeNull();
    expect(facEval.correlation_matrix.length).toBe(4);

    const studies = await callGet("/api/engine/factors/studies");
    expect(studies).toMatchObject({ count: 0, items: [] });
    const trials = await callGet("/api/engine/research/trials");
    expect(trials).toMatchObject({ count: 0, items: [] });

    // 5. Daily Brief, Weekly Digest, Monitor Feed, Calibration, Deployments & Deviation Audit
    const brief = await callGet("/api/engine/autopilot/daily-brief");
    expect(brief.available).toBe(true);
    expect(brief.markdown.length).toBeGreaterThan(50);
    expect(brief.email_html).toContain("<html");

    const digest = await callGet("/api/signals/weekly-digest?base_currency=USD");
    expect(digest.display_currency).toBe("USD");
    expect(digest.multi_fx_views.CNY).toBeDefined();
    expect(digest.multi_fx_views.USD).toBeDefined();
    expect(digest.multi_fx_views.HKD).toBeDefined();
    expect(digest.markdown.length).toBeGreaterThan(50);

    const monitor = await callGet("/api/engine/autopilot/monitor-feed");
    expect(monitor.available).toBe(true);
    expect(typeof monitor.active_counts.L1).toBe("number");
    expect(Array.isArray(monitor.items)).toBe(true);

    const cal = await callGet("/api/signals/calibration?days=180");
    expect(Array.isArray(cal.bins)).toBe(true);
    expect(cal.bins.length).toBe(4);
    expect(cal.downward_scale_factor).toBeLessThanOrEqual(1.0);
    expect(cal.posterior_stats).toBeDefined();

    const deps = await callGet("/api/engine/deployments");
    expect(typeof deps.count).toBe("number");
    expect(Array.isArray(deps.items)).toBe(true);

    const devAudit = await callGet("/api/engine/deployments/deviation-audit");
    expect(devAudit.virtual_execution_audit).toBeDefined();
    expect(Array.isArray(devAudit.guardian_alerts)).toBe(true);

    // 6. On-Chain Spot Risk (Public GET assets & POST pretrade-check, while POST assets stays 401)
    const onchainAssets = await callGet("/api/trading/onchain/assets");
    expect(onchainAssets.count).toBeGreaterThanOrEqual(6);
    expect(onchainAssets.items.some((a: { symbol: string }) => a.symbol === "WETH")).toBe(true);

    const pretradePass = await callPost("/api/trading/onchain/pretrade-check", {
      chain: "ETH",
      contract_address: "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
      side: "BUY",
      trade_notional_usd: 5000,
      max_slippage_bps: 50,
      leverage: 1.0,
      unlimited_allowance: false,
    });
    expect(pretradePass.allowed).toBe(true);
    expect(pretradePass.signing_mode).toBe("UNSIGNED_INTENT_ONLY");
    expect(pretradePass.auto_broadcast).toBe(false);
    expect(pretradePass.private_key_touched).toBe(false);
    expect(pretradePass.checks.length).toBe(6);
    expect(pretradePass.unsigned_intent).toBeTruthy();

    const pretradeBlocked = await callPost("/api/trading/onchain/pretrade-check", {
      chain: "ETH",
      contract_address: "0x000000000000000000000000000000000000dEaD",
      side: "BUY",
      trade_notional_usd: 5000,
      max_slippage_bps: 50,
      leverage: 2.0,
      unlimited_allowance: true,
    });
    expect(pretradeBlocked.allowed).toBe(false);
    expect(pretradeBlocked.block_reasons).toContain("LEVERAGE_FORBIDDEN_ON_DEX");
    expect(pretradeBlocked.block_reasons).toContain("HONEYPOT_DETECTED");
    expect(pretradeBlocked.block_reasons).toContain("UNLIMITED_OR_EXCESS_ALLOWANCE_FORBIDDEN");
    expect(pretradeBlocked.unsigned_intent).toBeNull();

    // Ensure mutating POST /api/trading/onchain/assets remains strictly 401 in public mode
    const upsertBlocked = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/trading/onchain/assets", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ chain: "ETH", symbol: "TEST" }),
      }),
      realEnv,
    );
    expect(upsertBlocked.status).toBe(401);

    // 7. Data Source Catalog (honest, zero OpenBB internal jargon)
    const catalog = await callGet("/api/intelligence/data-catalog");
    expect(catalog.counts.free_active).toBeGreaterThanOrEqual(3);
    expect(catalog.counts.unlicensed_paid).toBeGreaterThanOrEqual(2);
    expect(JSON.stringify(catalog).toLowerCase()).not.toContain("openbb");

    // 8. Global Symbol Search (`GET /api/search?q=...`) — HTTP 200, never 503
    const searchAapl = await callGet("/api/search?q=AAPL&limit=20");
    expect(searchAapl.total).toBeGreaterThanOrEqual(1);
    expect(searchAapl.items[0].symbol).toBe("AAPL");
    expect(searchAapl.items[0].support_status).toBe("supported");
    const searchHk = await callGet("/api/search?q=%E8%85%BE%E8%AE%AF&limit=10");
    expect(searchHk.items.some((it: { symbol: string }) => it.symbol === "0700.HK")).toBe(true);

    // 9. Portfolio Backtest on canonical `/api/engine/backtest/portfolio` (HTTP 200, never 401)
    const portBt = await callPost("/api/engine/backtest/portfolio", {
      universe_ref: "group:02｜半导体与存储",
      benchmark_symbol: "QQQ",
      period: "1y",
      initial_capital: 100000,
      rebalance: "weekly",
      top_n: 4,
      weight_scheme: "equal_weight",
    });
    expect(portBt.symbols_evaluated).toBeGreaterThanOrEqual(3);
    expect(portBt.equity_curve.length).toBeGreaterThan(20);
    expect(typeof portBt.metrics.total_return_pct).toBe("number");
    expect(typeof portBt.metrics.sharpe_ratio).toBe("number");
    expect(portBt.cost_stress_2x).toBeDefined();

    // 10. 2D Parameter Plateau Heatmap (`POST /api/backtest/param-heatmap`) — HTTP 200
    const hm = await callPost("/api/backtest/param-heatmap", {
      symbol: "NVDA",
      strategy_id: "ma_trend_cross",
      period: "2y",
      initial_capital: 100000,
    });
    expect(hm.success).toBe(true);
    expect(hm.symbol).toBe("NVDA");
    expect(hm.x_values.length).toBeGreaterThanOrEqual(3);
    expect(hm.y_values.length).toBeGreaterThanOrEqual(3);
    expect(hm.cells.length).toBe(hm.x_values.length * hm.y_values.length);
    expect(hm.valid_trials_count).toBeGreaterThan(0);

    // 11. Deterministic Monte Carlo Stress (`POST /api/backtest/monte-carlo`) — HTTP 200
    const mc1 = await callPost("/api/backtest/monte-carlo", {
      symbol: "NVDA",
      strategy_id: "ma_trend_cross",
      period: "2y",
      initial_capital: 100000,
      n_sims: 200,
      slippage_shock_bps: 12,
      skip_prob: 0.05,
      dd_threshold_pct: 20,
      seed: 42,
    });
    const mc2 = await callPost("/api/backtest/monte-carlo", {
      symbol: "NVDA",
      strategy_id: "ma_trend_cross",
      period: "2y",
      initial_capital: 100000,
      n_sims: 200,
      slippage_shock_bps: 12,
      skip_prob: 0.05,
      dd_threshold_pct: 20,
      seed: 42,
    });
    expect(mc1.success).toBe(true);
    expect(mc1.trade_count).toBeGreaterThanOrEqual(3);
    expect(mc1.summary.p50_return_pct).toBe(mc2.summary.p50_return_pct);
    expect(mc1.summary.p95_max_dd_pct).toBeGreaterThanOrEqual(mc1.summary.p50_max_dd_pct);
    expect(mc1.fan_curve.length).toBeGreaterThanOrEqual(4);
    expect(mc1.dd_histogram.length).toBe(8);

    // 12. Walk-Forward folds include `is_range`, `oos_range`, and `oos_max_dd_pct`
    const wf = await callPost("/api/backtest/walk-forward", {
      symbol: "NVDA",
      strategy_id: "ma_trend_cross",
      period: "2y",
      n_splits: 3,
    });
    expect(wf.success).toBe(true);
    expect(wf.folds.length).toBeGreaterThanOrEqual(2);
    expect(wf.folds[0].is_range).toContain("~");
    expect(wf.folds[0].oos_range).toContain("~");
    expect(typeof wf.folds[0].oos_max_dd_pct).toBe("number");

    // 13. SOXL 1h & 4h intraday: fetches real Yahoo 60m & aggregates 4h, or cleanly degrades with HTTP 200 empty bars (zero 422, zero daily fake!)
    const baseTs = Math.floor(Date.UTC(2026, 8, 1, 13, 30) / 1000);
    const mockYahooTimestamps = Array.from({ length: 40 }, (_, i) => {
      const day = Math.floor(i / 7);
      const hr = i % 7;
      return baseTs + day * 86400 + hr * 3600;
    });
    const mockYahooFetch = (async () =>
      new Response(
        JSON.stringify({
          chart: {
            result: [
              {
                timestamp: mockYahooTimestamps,
                indicators: {
                  quote: [
                    {
                      open: mockYahooTimestamps.map((_, i) => 40 + i * 0.2),
                      high: mockYahooTimestamps.map((_, i) => 40.5 + i * 0.2),
                      low: mockYahooTimestamps.map((_, i) => 39.8 + i * 0.2),
                      close: mockYahooTimestamps.map((_, i) => 40.2 + i * 0.2),
                      volume: mockYahooTimestamps.map(() => 1_500_000),
                    },
                  ],
                },
              },
            ],
          },
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      )) as unknown as typeof fetch;

    const soxl1hResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/market/bars/SOXL?period=3mo&interval=1h"),
      realEnv,
      mockYahooFetch,
    );
    expect(soxl1hResp.status).toBe(200);
    const soxl1h = await soxl1hResp.json();
    expect(Array.isArray(soxl1h)).toBe(true);
    expect(soxl1h.length).toBe(40);
    expect(soxl1h[0].date).toContain("T");

    const soxl4hResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/market/bars/SOXL?period=3mo&interval=4h"),
      realEnv,
      mockYahooFetch,
    );
    expect(soxl4hResp.status).toBe(200);
    const soxl4h = await soxl4hResp.json();
    expect(Array.isArray(soxl4h)).toBe(true);
    expect(soxl4h.length).toBeGreaterThanOrEqual(6);
    expect(soxl4h.length).toBeLessThan(40);
    expect(soxl4h[0].date).toContain("T");

    const offlineYahooFetch = (async () => new Response("rate limited", { status: 429 })) as unknown as typeof fetch;
    const soxlFallbackResp = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/api/market/bars/SOXL?period=3mo&interval=4h"),
      realEnv,
      offlineYahooFetch,
    );
    expect(soxlFallbackResp.status).toBe(200);
    const soxlFallback = await soxlFallbackResp.json();
    expect(soxlFallback.available).toBe(false);
    expect(soxlFallback.bars).toEqual([]);
    expect(soxlFallback.count).toBe(0);
    expect(soxlFallback.degraded_reason).toContain("严禁以日线冒充小时线");
  });
});
