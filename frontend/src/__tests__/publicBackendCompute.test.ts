import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { handleFetch } from "../../cloudflare-edge-worker.mjs";

const baseEnv = () => ({
  SNAPSHOTS_KV: { get: async () => null },
  ASSETS: { fetch: async () => new Response("not found", { status: 404 }) },
});

describe("W2 public compute routing", () => {
  const publicComputePaths = [
    "screener/scan",
    "backtest/run",
    "backtest/walk-forward",
    "backtest/batch-validate",
    "backtest/param-heatmap",
    "backtest/monte-carlo",
    "engine/backtest/portfolio",
    "engine/portfolio/backtest",
    "engine/copilot/synthesize",
    "engine/patterns/scan",
    "engine/signals/scan",
    "engine/signals/backtest",
    "engine/factors/evaluate",
    "trading/portfolio/diagnostics",
    "trading/onchain/pretrade-check",
  ] as const;

  it("declares the production Worker compute route as backend-required", () => {
    const config = JSON.parse(readFileSync(new URL("../../wrangler.jsonc", import.meta.url), "utf8")) as {
      vars?: Record<string, string>;
    };
    expect(config.vars?.BACKEND_URL).toBe("https://quantpilot-backend-production.up.railway.app");
    expect(config.vars?.PUBLIC_BACKEND_COMPUTE).toBe("true");
    expect(config.vars?.COMPUTE_REQUIRE_BACKEND).toBe("true");
  });

  it("routes all 15 public compute paths to the Python backend by default", async () => {
    for (const path of publicComputePaths) {
      const fetchImpl = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ engine: "python-backend", path }), { status: 200 }),
      );
      const req = new Request(`https://qp.example/api/${path}`, {
        method: "POST",
        body: JSON.stringify({ symbol: "NVDA" }),
        headers: { "content-type": "application/json" },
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
});
