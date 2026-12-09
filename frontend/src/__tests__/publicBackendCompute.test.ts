import { describe, expect, it, vi } from "vitest";
import { handleFetch } from "../../cloudflare-edge-worker.mjs";

const baseEnv = () => ({
  SNAPSHOTS_KV: { get: async () => null },
  ASSETS: { fetch: async () => new Response("not found", { status: 404 }) },
});

describe("W2 public compute routing", () => {
  it("routes public backtest to the Python backend when the switch is on", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ total_return_pct: 12.3 }), { status: 200 }),
    );
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
      headers: { "content-type": "application/json" },
    });
    const res = await handleFetch(
      req,
      { ...baseEnv(), PUBLIC_BACKEND_COMPUTE: "true", BACKEND_URL: "https://backend.example", INTERNAL_SERVICE_SECRET: "s" },
      fetchImpl,
    );
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(String(fetchImpl.mock.calls[0][0])).toBe("https://backend.example/api/backtest/run");
    expect(res.headers.get("x-quantpilot-engine")).toBe("python-backend");
  });

  it("does not proxy when the switch is off", async () => {
    const fetchImpl = vi.fn();
    const req = new Request("https://qp.example/api/backtest/run", {
      method: "POST",
      body: JSON.stringify({ symbol: "NVDA" }),
    });
    await handleFetch(req, { ...baseEnv(), BACKEND_URL: "https://backend.example" }, fetchImpl);
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});
