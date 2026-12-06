import { createTool } from "@mastra/core/tools";
import { z } from "zod";

function getBackendBase(localSessionToken?: string): string {
  const base = (
    process.env.BACKEND_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
  if (localSessionToken && !/^http:\/\/(?:127\.0\.0\.1|localhost)(?::[1-9]\d{0,4})?$/.test(base)) {
    throw new Error("本地组合诊断只能连接本机计算引擎。");
  }
  return base;
}

function internalHeaders(localSessionToken?: string): Record<string, string> {
  if (localSessionToken) {
    return {
      Accept: "application/json",
      "X-QuantPilot-User-Role": "local_owner",
      "X-QuantPilot-Local-Token": localSessionToken,
    };
  }
  const secret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  return {
    Accept: "application/json",
    "X-QuantPilot-User-Role": "admin",
    ...(secret ? { "X-QuantPilot-Service-Secret": secret } : {}),
  };
}

export async function fetchQuantEngineJson<T>(
  path: string,
  localSessionToken?: string,
): Promise<{ ok: true; data: T } | { ok: false; status: number; error: string }> {
  try {
    const url = `${getBackendBase(localSessionToken)}${path}`;
    const res = await fetch(url, {
      method: "GET",
      headers: internalHeaders(localSessionToken),
      cache: "no-store",
      redirect: localSessionToken ? "error" : undefined,
      signal: AbortSignal.timeout(15_000),
    });
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      return {
        ok: false,
        status: res.status,
        error: text || `Backend HTTP ${res.status}`,
      };
    }
    return { ok: true, data: (await res.json()) as T };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: err instanceof Error ? err.message : "Quant engine unreachable",
    };
  }
}

export async function postQuantEngineJson<T>(
  path: string,
  payload: Record<string, unknown>,
  localSessionToken?: string,
): Promise<{ ok: true; data: T } | { ok: false; status: number; error: string }> {
  try {
    const url = `${getBackendBase(localSessionToken)}${path}`;
    const res = await fetch(url, {
      method: "POST",
      headers: {
        ...internalHeaders(localSessionToken),
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      cache: "no-store",
      redirect: localSessionToken ? "error" : undefined,
      signal: AbortSignal.timeout(15_000),
    });
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      return {
        ok: false,
        status: res.status,
        error: text || `Backend HTTP ${res.status}`,
      };
    }
    return { ok: true, data: (await res.json()) as T };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: err instanceof Error ? err.message : "Quant engine unreachable",
    };
  }
}

export const getMarketQuoteTool = createTool({
  id: "get-market-quote",
  description:
    "Fetch live or delayed market quote (price, change, market cap, PE, PB, market session, currency, source, quality_status) from the Python Quant Engine for a US or A-Share symbol.",
  inputSchema: z.object({
    symbol: z.string().min(1).describe("Ticker symbol such as NVDA, AAPL, 600519.SH, or 300750.SZ"),
  }),
  execute: async ({ symbol }) => {
    const clean = symbol.trim().toUpperCase();
    const res = await fetchQuantEngineJson<Record<string, unknown>>(
      `/api/market/quote/${encodeURIComponent(clean)}`,
    );
    if (!res.ok) {
      return { available: false, symbol: clean, error: res.error };
    }
    return { available: true, quote: res.data };
  },
});

export const get3DScoreTool = createTool({
  id: "get-3d-score",
  description:
    "Compute deterministic 3D QuantPilot scores (Investment Value, Timing, Risk, Composite) with provenance and heuristic limitations from the Python Quant Engine.",
  inputSchema: z.object({
    symbol: z.string().min(1).describe("Ticker symbol to evaluate"),
  }),
  execute: async ({ symbol }) => {
    const clean = symbol.trim().toUpperCase();
    const res = await fetchQuantEngineJson<Record<string, unknown>>(
      `/api/scoring/evaluate/${encodeURIComponent(clean)}`,
    );
    if (!res.ok) {
      return { available: false, symbol: clean, error: res.error };
    }
    return { available: true, score: res.data };
  },
});

export const getHistoricalBarsTool = createTool({
  id: "get-historical-bars",
  description:
    "Fetch recent daily OHLCV bars from the Python Quant Engine for price-action and drawdown context.",
  inputSchema: z.object({
    symbol: z.string().min(1).describe("Ticker symbol"),
    period: z.enum(["1mo", "3mo", "6mo", "1y"]).optional().default("3mo"),
  }),
  execute: async ({ symbol, period }) => {
    const clean = symbol.trim().toUpperCase();
    const res = await fetchQuantEngineJson<Array<Record<string, unknown>>>(
      `/api/market/bars/${encodeURIComponent(clean)}?period=${encodeURIComponent(period ?? "3mo")}`,
    );
    if (!res.ok) {
      return { available: false, symbol: clean, bars: [], error: res.error };
    }
    const bars = Array.isArray(res.data) ? res.data.slice(-30) : [];
    return { available: true, symbol: clean, count: bars.length, recentBars: bars };
  },
});

export const quantTools = {
  getMarketQuoteTool,
  get3DScoreTool,
  getHistoricalBarsTool,
};
