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
      "https://quantpilot-web.example.workers.dev/predictions?view=report",
    );
  });
});
