import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { handleFetch, resetPublicRateLimitBuckets } from "../../cloudflare-edge-worker.mjs";

const baseEnv = () => ({
  SNAPSHOTS_KV: { get: async () => null },
  ASSETS: { fetch: async () => new Response("not found", { status: 404 }) },
});

describe("W2 public compute routing", () => {
  const publicComputePaths = [
    "intelligence/analyze-event",
    "screener/scan",
    "backtest/run",
    "backtest/walk-forward",
    "backtest/batch-validate",
    "backtest/cash-parking",
    "backtest/param-heatmap",
    "backtest/monte-carlo",
    "strategy-lab/factors/evaluate",
    "scoring/custom-evaluate",
    "engine/compile",
    "engine/dsl/evaluate",
    "engine/indicators/preview",
    "engine/backtest/portfolio",
    "engine/portfolio/backtest",
    "engine/portfolio/validate-matrix",
    "engine/copilot/synthesize",
    "engine/patterns/scan",
    "engine/signals/scan",
    "engine/signals/backtest",
    "engine/signals/optimize",
    "engine/evolution/run",
    "engine/factors/evaluate",
    "trading/portfolio/diagnostics",
    "trading/onchain/pretrade-check",
  ] as const;

  afterEach(() => {
    resetPublicRateLimitBuckets();
  });

  it("declares the production Worker compute route as backend-required and open-web ready", () => {
    const config = JSON.parse(readFileSync(new URL("../../wrangler.jsonc", import.meta.url), "utf8")) as {
      vars?: Record<string, string>;
      assets?: { run_worker_first?: string[] };
    };
    expect(config.vars?.BACKEND_URL).toBe("https://quantpilot-backend-production.up.railway.app");
    expect(config.vars?.PUBLIC_BACKEND_COMPUTE).toBe("true");
    expect(config.vars?.COMPUTE_REQUIRE_BACKEND).toBe("true");
    expect(config.vars?.OPEN_WEB_MODE).toBe("true");
    expect(config.vars?.PUBLIC_LIVE_READ_PROXY).toBe("true");
    expect(config.vars?.PUBLIC_RATE_LIMIT_ENABLED).toBe("true");
    expect(config.vars?.CANONICAL_PUBLIC_ORIGIN).toBe("https://quantpilot-web.curtainchris233.workers.dev");
    expect(config.assets?.run_worker_first).toEqual(
      expect.arrayContaining(["/", "/api/*", "/admin*", "/strategy*", "/settings*"]),
    );
  });

  it("routes all 25 public compute paths to the Python backend and strips spoofed admin headers (RC-07)", async () => {
    for (const path of publicComputePaths) {
      const fetchImpl = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ engine: "python-backend", path }), { status: 200 }),
      );
      const req = new Request(`https://qp.example/api/${path}`, {
        method: "POST",
        body: JSON.stringify({ symbol: "NVDA" }),
        headers: {
          "content-type": "application/json",
          "X-QuantPilot-User-Role": "admin",
          "X-QuantPilot-Service-Secret": "attacker-secret",
          "CF-Access-Client-Id": "spoofed-id",
        },
      });
      const res = await handleFetch(
        req,
        {
          ...baseEnv(),
          BACKEND_URL: "https://backend.example",
          INTERNAL_SERVICE_SECRET: "s",
        },
        fetchImpl,
      );
      expect(fetchImpl, path).toHaveBeenCalledTimes(1);
      expect(String(fetchImpl.mock.calls[0][0]), path).toBe(
        `https://backend.example/api/${path}`,
      );
      const forwarded = new Headers(fetchImpl.mock.calls[0][1]?.headers);
      expect(forwarded.get("X-QuantPilot-Service-Secret"), path).toBe("s");
      expect(forwarded.get("X-QuantPilot-User-Role"), path).toBe("public");
      expect(forwarded.get("CF-Access-Client-Id"), path).toBeNull();
      expect(res.headers.get("x-quantpilot-engine"), path).toBe("python-backend");
      expect(res.headers.get("x-quantpilot-compute-status"), path).toBe("ok");
    }
  });

  it("returns the backend error without silently computing on the edge", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: "invalid strategy" }), { status: 422 }),
    );
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
      headers: { "content-type": "application/json" },
    });
    const res = await handleFetch(
      req,
      { ...baseEnv(), BACKEND_URL: "https://backend.example", INTERNAL_SERVICE_SECRET: "s" },
      fetchImpl,
    );
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(res.status).toBe(422);
    expect(res.headers.get("x-quantpilot-engine")).toBe("python-backend");
    expect(res.headers.get("x-quantpilot-compute-status")).toBe("upstream-error");
    expect(await res.json()).toEqual({ detail: "invalid strategy" });
  });

  it("fails closed when the configured backend is unreachable", async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new Error("connection refused"));
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    const res = await handleFetch(
      req,
      { ...baseEnv(), BACKEND_URL: "https://backend.example" },
      fetchImpl,
    );
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(res.status).toBe(503);
    expect(res.headers.get("x-quantpilot-engine")).toBe("python-backend");
    expect(res.headers.get("x-quantpilot-compute-status")).toBe("unavailable");
    expect(await res.json()).toMatchObject({
      detail: { code: "COMPUTE_BACKEND_UNAVAILABLE", retryable: true },
    });
  });

  it("keeps the edge showcase engine for an explicitly backend-less demo", async () => {
    const fetchImpl = vi.fn();
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    const res = await handleFetch(req, baseEnv(), fetchImpl);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(res.headers.get("x-quantpilot-engine")).toBeNull();
    expect(res.headers.get("x-quantpilot-edge-fallback")).toBe("not-preloaded");
  });

  it("fails closed in production when the required backend URL is missing", async () => {
    const fetchImpl = vi.fn();
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    const res = await handleFetch(
      req,
      {
        ...baseEnv(),
        PUBLIC_BACKEND_COMPUTE: "true",
        COMPUTE_REQUIRE_BACKEND: "true",
      },
      fetchImpl,
    );
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(res.status).toBe(503);
    expect(res.headers.get("x-quantpilot-engine")).toBe("python-backend");
    expect(res.headers.get("x-quantpilot-compute-status")).toBe("unconfigured");
    expect(res.headers.get("x-quantpilot-edge-fallback")).toBeNull();
    expect(await res.json()).toMatchObject({
      detail: {
        code: "COMPUTE_BACKEND_UNCONFIGURED",
        retryable: false,
        engine: "python-backend",
      },
    });
  });

  it("rejects a configuration that requires the backend while disabling backend routing", async () => {
    const fetchImpl = vi.fn();
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    const res = await handleFetch(
      req,
      {
        ...baseEnv(),
        BACKEND_URL: "https://backend.example",
        PUBLIC_BACKEND_COMPUTE: "false",
        COMPUTE_REQUIRE_BACKEND: "true",
      },
      fetchImpl,
    );
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(res.status).toBe(503);
    expect(res.headers.get("x-quantpilot-engine")).toBe("python-backend");
    expect(res.headers.get("x-quantpilot-compute-status")).toBe("invalid-config");
    expect(await res.json()).toMatchObject({
      detail: {
        code: "COMPUTE_CONFIG_INVALID",
        retryable: false,
        engine: "python-backend",
      },
    });
  });

  it("supports an explicit incident opt-out from backend routing", async () => {
    const fetchImpl = vi.fn();
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    await handleFetch(
      req,
      {
        ...baseEnv(),
        BACKEND_URL: "https://backend.example",
        PUBLIC_BACKEND_COMPUTE: "false",
      },
      fetchImpl,
    );
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("supports single-domain OPEN_WEB_MODE with live public reads, strict admin boundary, canonical redirect, and build header", async () => {
    const fetchImpl = vi.fn(async (input: string | URL | Request, _init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/strategy-lab/overview")) {
        return new Response(JSON.stringify({ leaderboard: [], counts: { total_versions: 3 } }), { status: 200 });
      }
      if (url.includes("/api/market/bars/COST")) {
        return new Response(JSON.stringify({ symbol: "COST", bars: [{ date: "2026-12-11", close: 920 }] }), {
          status: 200,
        });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const openEnv = {
      ...baseEnv(),
      OPEN_WEB_MODE: "true",
      PUBLIC_LIVE_READ_PROXY: "true",
      CANONICAL_PUBLIC_ORIGIN: "https://qp.16150587.xyz",
      PRIVATE_HOSTNAME: "qp.16150587.xyz",
      BACKEND_URL: "https://backend.example",
      INTERNAL_SERVICE_SECRET: "real-secret",
      BUILD_SHA: "011ab95",
      ASSETS: {
        fetch: async () =>
          new Response("<!doctype html><html><head><title>QuantPilot</title></head><body>ok</body></html>", {
            status: 200,
            headers: { "content-type": "text/html; charset=utf-8" },
          }),
      },
    };

    // 1. Main domain serves public session without login wall
    const sessRes = await handleFetch(new Request("https://qp.16150587.xyz/api/qp/session"), openEnv, fetchImpl);
    expect(sessRes.status).toBe(200);
    expect(await sessRes.json()).toMatchObject({ role: "public", can_access_private: false });

    // 2. Strategy lab overview and any ticker live bars proxy directly with sanitized public role
    const ovRes = await handleFetch(
      new Request("https://qp.16150587.xyz/api/strategy-lab/overview", {
        headers: { "X-QuantPilot-User-Role": "admin" },
      }),
      openEnv,
      fetchImpl,
    );
    expect(ovRes.status).toBe(200);
    expect(ovRes.headers.get("x-quantpilot-edge-mode")).toBe("open-public-live");
    const ovForwarded = new Headers(fetchImpl.mock.calls[0][1]?.headers);
    expect(ovForwarded.get("X-QuantPilot-User-Role")).toBe("public");
    expect(ovForwarded.get("X-QuantPilot-Service-Secret")).toBe("real-secret");

    const costRes = await handleFetch(
      new Request("https://qp.16150587.xyz/api/market/bars/COST?interval=1d"),
      openEnv,
      fetchImpl,
    );
    expect(costRes.status).toBe(200);
    expect(await costRes.json()).toMatchObject({ symbol: "COST" });

    // 3. Private admin/settings/account routes and /admin gate remain strictly 401 for anonymous callers
    for (const blockedUrl of [
      "https://qp.16150587.xyz/api/settings/connections",
      "https://qp.16150587.xyz/api/trading/accounts",
      "https://qp.16150587.xyz/admin",
    ]) {
      const blocked = await handleFetch(
        new Request(blockedUrl, { headers: { "X-QuantPilot-User-Role": "admin" } }),
        openEnv,
        fetchImpl,
      );
      expect(blocked.status, blockedUrl).toBe(401);
    }

    // 4. Legacy *.workers.dev page visit redirects 308 to canonical domain
    const redir = await handleFetch(
      new Request("https://quantpilot-web.example.workers.dev/strategy?tab=my"),
      openEnv,
      fetchImpl,
    );
    expect(redir.status).toBe(308);
    expect(redir.headers.get("location")).toBe("https://qp.16150587.xyz/strategy?tab=my");

    // 5. HTML page carries X-QuantPilot-Build and open-web runtime header
    const pageRes = await handleFetch(new Request("https://qp.16150587.xyz/"), openEnv, fetchImpl);
    expect(pageRes.status).toBe(200);
    expect(pageRes.headers.get("X-QuantPilot-Build")).toBe("011ab95");
    expect(pageRes.headers.get("X-QuantPilot-Runtime")).toBe("cloudflare-workers-open");
  });

  it("rate-limits abusive public compute traffic per IP with HTTP 429 and Retry-After (RC-08)", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
    const rlEnv = {
      ...baseEnv(),
      BACKEND_URL: "https://backend.example",
      INTERNAL_SERVICE_SECRET: "s",
      PUBLIC_RATE_LIMIT_ENABLED: "true",
      PUBLIC_HEAVY_RPM: "2",
    };

    const mkReq = (ip: string) =>
      new Request("https://qp.16150587.xyz/api/screener/scan", {
        method: "POST",
        headers: { "content-type": "application/json", "CF-Connecting-IP": ip },
        body: JSON.stringify({ pool: "US" }),
      });

    expect((await handleFetch(mkReq("203.0.113.10"), rlEnv, fetchImpl)).status).toBe(200);
    expect((await handleFetch(mkReq("203.0.113.10"), rlEnv, fetchImpl)).status).toBe(200);

    const third = await handleFetch(mkReq("203.0.113.10"), rlEnv, fetchImpl);
    expect(third.status).toBe(429);
    expect(third.headers.get("x-quantpilot-compute-status")).toBe("rate-limited");
    expect(Number(third.headers.get("Retry-After"))).toBeGreaterThanOrEqual(1);
    expect(await third.json()).toMatchObject({ detail: { code: "PUBLIC_RATE_LIMITED" } });

    // A separate visitor IP is unaffected
    const otherIp = await handleFetch(mkReq("203.0.113.11"), rlEnv, fetchImpl);
    expect(otherIp.status).toBe(200);
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });
});
