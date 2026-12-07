/**
 * Browser-local BYOK (Bring Your Own Key) Vault & Visitor Local Storage.
 *
 * Security & Privacy Invariants:
 * - All user-provided API keys (Market Data & LLM) live strictly in `window.localStorage`
 *   under `qp.byok.vault.v1` and are NEVER sent to any QuantPilot server.
 * - Browser-direct CORS requests go directly from the user's browser to the provider
 *   they configured (Twelve Data, Finnhub, FMP, Binance public spot, DeepSeek, OpenAI,
 *   OpenRouter, SiliconFlow, or custom OpenAI-compatible URL).
 * - Public visitors can also store their own local watchlist (`qp.visitorWatchlist.v1`),
 *   screener presets, and sandbox strategy drafts locally with 1-click JSON export/import/wipe.
 */

import {
  buildFallbackScoreAndResearch,
  computeShowcaseTrendAnalysis,
  inferSymbolMeta,
  normalizeShowcaseSymbol,
  runShowcaseBacktest,
  runShowcaseWalkForward,
  synthesizeShowcaseCopilot,
} from "../../cloudflare-quant-engine.mjs";
import type { Bar, Quote } from "./api/core";
import { VISITOR_SANDBOX_STORAGE_KEY } from "./visitorSandbox";

export const BYOK_VAULT_KEY = "qp.byok.vault.v1";
export const VISITOR_WATCHLIST_KEY = "qp.visitorWatchlist.v1";
export const BYOK_UPDATED_EVENT = "qp:byok-updated";
export const VISITOR_WATCHLIST_UPDATED_EVENT = "qp:visitor-watchlist-updated";

export type ByokMarketProvider = "none" | "twelvedata" | "finnhub" | "fmp";
export type ByokLlmProvider =
  | "none"
  | "deepseek"
  | "openai"
  | "openrouter"
  | "siliconflow"
  | "openai_compatible";

export type ByokVaultConfig = {
  marketProvider: ByokMarketProvider;
  marketApiKey: string;
  preferLiveByok: boolean;
  llmProvider: ByokLlmProvider;
  llmBaseUrl: string;
  llmModel: string;
  llmApiKey: string;
  updatedAt: string | null;
};

export const BYOK_LLM_DEFAULTS: Record<
  Exclude<ByokLlmProvider, "none">,
  { label: string; baseUrl: string; model: string }
> = {
  deepseek: {
    label: "DeepSeek（推荐 · 浏览器直连）",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  openai: {
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
  openrouter: {
    label: "OpenRouter（多模型聚合）",
    baseUrl: "https://openrouter.ai/api/v1",
    model: "deepseek/deepseek-chat",
  },
  siliconflow: {
    label: "硅基流动 SiliconFlow",
    baseUrl: "https://api.siliconflow.cn/v1",
    model: "deepseek-ai/DeepSeek-V3",
  },
  openai_compatible: {
    label: "自定义 OpenAI 兼容接口（本地 Ollama / 中转）",
    baseUrl: "http://localhost:11434/v1",
    model: "qwen2.5:14b",
  },
};

export const BYOK_MARKET_META: Record<
  Exclude<ByokMarketProvider, "none">,
  { label: string; markets: string; signupHint: string }
> = {
  twelvedata: {
    label: "Twelve Data（美/港/A/加密通用，免费 800 次/日）",
    markets: "US / HK / CN / Crypto",
    signupHint: "支持浏览器直接拉取全球任意股票历史日线与报价",
  },
  finnhub: {
    label: "Finnhub（美股实时报价与历史 K 线）",
    markets: "US Equity",
    signupHint: "免费层级支持美股报价直连",
  },
  fmp: {
    label: "Financial Modeling Prep（美股日线与估值）",
    markets: "US Equity / ETF",
    signupHint: "支持历史日线与基本面直连",
  },
};

export const DEFAULT_VISITOR_WATCHLIST: string[] = [
  "NVDA",
  "AAPL",
  "MSFT",
  "0700.HK",
  "9988.HK",
  "600519.SH",
  "300750.SZ",
  "BTC-USDT",
];

export const DEFAULT_BYOK_VAULT: ByokVaultConfig = {
  marketProvider: "none",
  marketApiKey: "",
  preferLiveByok: false,
  llmProvider: "none",
  llmBaseUrl: BYOK_LLM_DEFAULTS.deepseek.baseUrl,
  llmModel: BYOK_LLM_DEFAULTS.deepseek.model,
  llmApiKey: "",
  updatedAt: null,
};

function notifyEvent(name: string): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(name));
  }
}

export function maskSecret(raw: string): string {
  const s = (raw || "").trim();
  if (!s) return "未配置";
  if (s.length <= 8) return `${s.slice(0, 2)}****`;
  return `${s.slice(0, 4)}••••${s.slice(-4)}`;
}

export function readByokVault(): ByokVaultConfig {
  if (typeof window === "undefined") return { ...DEFAULT_BYOK_VAULT };
  try {
    const raw = window.localStorage.getItem(BYOK_VAULT_KEY);
    if (!raw) return { ...DEFAULT_BYOK_VAULT };
    const parsed = JSON.parse(raw) as Partial<ByokVaultConfig>;
    return {
      marketProvider: parsed.marketProvider || "none",
      marketApiKey: typeof parsed.marketApiKey === "string" ? parsed.marketApiKey : "",
      preferLiveByok: Boolean(parsed.preferLiveByok),
      llmProvider: parsed.llmProvider || "none",
      llmBaseUrl: typeof parsed.llmBaseUrl === "string" && parsed.llmBaseUrl.trim() ? parsed.llmBaseUrl : DEFAULT_BYOK_VAULT.llmBaseUrl,
      llmModel: typeof parsed.llmModel === "string" && parsed.llmModel.trim() ? parsed.llmModel : DEFAULT_BYOK_VAULT.llmModel,
      llmApiKey: typeof parsed.llmApiKey === "string" ? parsed.llmApiKey : "",
      updatedAt: typeof parsed.updatedAt === "string" ? parsed.updatedAt : null,
    };
  } catch {
    return { ...DEFAULT_BYOK_VAULT };
  }
}

export function saveByokVault(patch: Partial<ByokVaultConfig>): ByokVaultConfig {
  const prev = readByokVault();
  const next: ByokVaultConfig = {
    ...prev,
    ...patch,
    updatedAt: new Date().toISOString(),
  };
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(BYOK_VAULT_KEY, JSON.stringify(next));
      notifyEvent(BYOK_UPDATED_EVENT);
    } catch {
      /* ignore quota errors */
    }
  }
  return next;
}

export function clearByokVault(): ByokVaultConfig {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem(BYOK_VAULT_KEY);
      notifyEvent(BYOK_UPDATED_EVENT);
    } catch {
      /* ignore */
    }
  }
  return { ...DEFAULT_BYOK_VAULT };
}

export function hasActiveMarketByok(cfg?: ByokVaultConfig): boolean {
  const v = cfg ?? readByokVault();
  return v.marketProvider !== "none" && v.marketApiKey.trim().length >= 6;
}

export function hasActiveLlmByok(cfg?: ByokVaultConfig): boolean {
  const v = cfg ?? readByokVault();
  return v.llmProvider !== "none" && v.llmApiKey.trim().length >= 6 && v.llmBaseUrl.trim().length > 0;
}

/* --------------------------------------------------- Visitor Local Watchlist */

const LEGACY_LOCAL_WATCHLIST_KEY = "qp.localWatchlist.v70";

export function readVisitorWatchlist(): string[] {
  if (typeof window === "undefined") return [...DEFAULT_VISITOR_WATCHLIST];
  try {
    const raw = window.localStorage.getItem(VISITOR_WATCHLIST_KEY);
    if (!raw) {
      const legacyRaw = window.localStorage.getItem(LEGACY_LOCAL_WATCHLIST_KEY);
      if (legacyRaw) {
        const legacyParsed = JSON.parse(legacyRaw);
        if (Array.isArray(legacyParsed) && legacyParsed.length > 0) {
          const migrated = Array.from(
            new Set(
              legacyParsed
                .map((x) => normalizeShowcaseSymbol(String(x || "")))
                .filter(Boolean),
            ),
          ).slice(0, 100);
          if (migrated.length > 0) {
            window.localStorage.setItem(VISITOR_WATCHLIST_KEY, JSON.stringify(migrated));
            return migrated;
          }
        }
      }
      return [...DEFAULT_VISITOR_WATCHLIST];
    }
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [...DEFAULT_VISITOR_WATCHLIST];
    return Array.from(
      new Set(
        parsed
          .map((x) => normalizeShowcaseSymbol(String(x || "")))
          .filter(Boolean),
      ),
    ).slice(0, 100);
  } catch {
    return [...DEFAULT_VISITOR_WATCHLIST];
  }
}

export function writeVisitorWatchlist(symbols: string[]): string[] {
  const cleaned = Array.from(
    new Set(symbols.map((s) => normalizeShowcaseSymbol(s)).filter(Boolean)),
  ).slice(0, 100);
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(VISITOR_WATCHLIST_KEY, JSON.stringify(cleaned));
      notifyEvent(VISITOR_WATCHLIST_UPDATED_EVENT);
    } catch {
      /* ignore */
    }
  }
  return cleaned;
}

export function toggleVisitorWatchlistSymbol(symbol: string): { added: boolean; symbols: string[] } {
  const norm = normalizeShowcaseSymbol(symbol);
  const current = readVisitorWatchlist();
  if (!norm) return { added: false, symbols: current };
  if (current.includes(norm)) {
    return { added: false, symbols: writeVisitorWatchlist(current.filter((s) => s !== norm)) };
  }
  return { added: true, symbols: writeVisitorWatchlist([norm, ...current]) };
}

/* ------------------------------------------- Local Backup Export / Import */

export type VisitorLocalBundle = {
  schema: "quantpilot.visitor_local_bundle.v1";
  exported_at: string;
  include_keys: boolean;
  watchlist: string[];
  screener_presets: unknown[];
  sandbox_strategies: unknown[];
  byok?: Partial<ByokVaultConfig>;
};

export function exportVisitorLocalBundle(includeKeys = false): VisitorLocalBundle {
  const readJson = (key: string): unknown[] => {
    if (typeof window === "undefined") return [];
    try {
      const parsed = JSON.parse(window.localStorage.getItem(key) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  };
  const vault = readByokVault();
  const bundle: VisitorLocalBundle = {
    schema: "quantpilot.visitor_local_bundle.v1",
    exported_at: new Date().toISOString(),
    include_keys: includeKeys,
    watchlist: readVisitorWatchlist(),
    screener_presets: readJson("quantpilot.screener.presets.v1"),
    sandbox_strategies: readJson(VISITOR_SANDBOX_STORAGE_KEY),
  };
  if (includeKeys) {
    bundle.byok = vault;
  } else {
    bundle.byok = {
      marketProvider: vault.marketProvider,
      preferLiveByok: vault.preferLiveByok,
      llmProvider: vault.llmProvider,
      llmBaseUrl: vault.llmBaseUrl,
      llmModel: vault.llmModel,
    };
  }
  return bundle;
}

export function importVisitorLocalBundle(raw: unknown): { watchlistCount: number; keysImported: boolean } {
  if (!raw || typeof raw !== "object") {
    throw new Error("备份文件格式无效，需要 JSON 对象。");
  }
  const obj = raw as Partial<VisitorLocalBundle>;
  let watchlistCount = 0;
  if (Array.isArray(obj.watchlist)) {
    watchlistCount = writeVisitorWatchlist(obj.watchlist.map(String)).length;
  }
  if (typeof window !== "undefined") {
    if (Array.isArray(obj.screener_presets)) {
      window.localStorage.setItem("quantpilot.screener.presets.v1", JSON.stringify(obj.screener_presets.slice(0, 8)));
    }
    if (Array.isArray(obj.sandbox_strategies)) {
      window.localStorage.setItem(VISITOR_SANDBOX_STORAGE_KEY, JSON.stringify(obj.sandbox_strategies.slice(0, 20)));
    }
  }
  let keysImported = false;
  if (obj.byok && typeof obj.byok === "object") {
    saveByokVault(obj.byok);
    keysImported = Boolean(obj.byok.marketApiKey || obj.byok.llmApiKey);
  }
  return { watchlistCount, keysImported };
}

export function clearAllVisitorLocalData(): void {
  clearByokVault();
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem(VISITOR_WATCHLIST_KEY);
      window.localStorage.removeItem(VISITOR_SANDBOX_STORAGE_KEY);
      window.localStorage.removeItem("quantpilot.screener.presets.v1");
      notifyEvent(VISITOR_WATCHLIST_UPDATED_EVENT);
    } catch {
      /* ignore */
    }
  }
}

/* ------------------------------------------- Browser-Direct BYOK Fetchers */

const BYOK_BARS_CACHE = new Map<string, { bars: Bar[]; ts: number; source: string }>();
const BYOK_INFLIGHT = new Map<string, Promise<{ bars: Bar[]; source: string } | null>>();
const CACHE_TTL_MS = 5 * 60 * 1000;

function sliceBarsByPeriod(bars: Bar[], period = "1y"): Bar[] {
  const p = String(period || "1y").toLowerCase();
  if (p === "1mo") return bars.slice(-30);
  if (p === "3mo") return bars.slice(-70);
  if (p === "6mo") return bars.slice(-135);
  if (p === "1y") return bars.slice(-260);
  return bars;
}

function cleanAndSortBars(rows: Bar[]): Bar[] {
  const byDate = new Map<string, Bar>();
  for (const b of rows) {
    if (!b.date || !Number.isFinite(b.close) || b.close <= 0) continue;
    byDate.set(b.date, {
      date: b.date,
      open: Number.isFinite(b.open) && b.open > 0 ? b.open : b.close,
      high: Number.isFinite(b.high) && b.high > 0 ? b.high : b.close,
      low: Number.isFinite(b.low) && b.low > 0 ? b.low : b.close,
      close: b.close,
      volume: Number.isFinite(b.volume) && b.volume >= 0 ? b.volume : 0,
    });
  }
  return Array.from(byDate.values()).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
}

function toTwelveDataSymbol(sym: string): string {
  if (sym.endsWith(".HK")) return `${sym.replace(/\.HK$/, "")}:HKEX`;
  if (sym.endsWith(".SH")) return `${sym.replace(/\.SH$/, "")}:SSE`;
  if (sym.endsWith(".SZ")) return `${sym.replace(/\.SZ$/, "")}:SZSE`;
  if (sym.endsWith("-USDT")) return `${sym.replace(/-USDT$/, "")}/USD`;
  return sym;
}

function providerTimeoutSignal(ms = 7000): AbortSignal | undefined {
  return typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
    ? AbortSignal.timeout(ms)
    : undefined;
}

async function fetchZeroKeyCryptoBars(sym: string): Promise<{ bars: Bar[]; source: string }> {
  const pair = sym.replace(/-/g, "").toUpperCase();
  const base = sym.replace(/-USDT$/i, "").toUpperCase();
  const errors: string[] = [];

  // Provider 1: Binance Public Vision (CORS: *)
  try {
    const resp = await fetch(
      `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(pair)}&interval=1d&limit=365`,
      { signal: providerTimeoutSignal(7000) },
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const rows = (await resp.json()) as unknown[][];
    const bars = cleanAndSortBars(
      (Array.isArray(rows) ? rows : []).map((r) => ({
        date: new Date(Number(r[0])).toISOString().slice(0, 10),
        open: Number(r[1]),
        high: Number(r[2]),
        low: Number(r[3]),
        close: Number(r[4]),
        volume: Number(r[5]),
      })),
    );
    if (bars.length >= 10) return { bars, source: "binance_public_cors" };
    throw new Error("empty");
  } catch (err) {
    errors.push(`binance: ${(err as Error).message}`);
  }

  // Provider 2: Bitget Public Spot Candles (CORS: *)
  try {
    const resp = await fetch(
      `https://api.bitget.com/api/v2/spot/market/candles?symbol=${encodeURIComponent(pair)}&granularity=1day&limit=300`,
      { signal: providerTimeoutSignal(7000) },
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const payload = (await resp.json()) as { data?: unknown[][] };
    const rows = Array.isArray(payload?.data) ? payload.data : [];
    const bars = cleanAndSortBars(
      rows.map((r) => ({
        date: new Date(Number(r[0])).toISOString().slice(0, 10),
        open: Number(r[1]),
        high: Number(r[2]),
        low: Number(r[3]),
        close: Number(r[4]),
        volume: Number(r[5] ?? 0),
      })),
    );
    if (bars.length >= 10) return { bars, source: "bitget_public_cors" };
    throw new Error("empty");
  } catch (err) {
    errors.push(`bitget: ${(err as Error).message}`);
  }

  // Provider 3: Coinbase Exchange Public Candles (CORS: *)
  try {
    const resp = await fetch(
      `https://api.exchange.coinbase.com/products/${encodeURIComponent(base)}-USD/candles?granularity=86400`,
      { signal: providerTimeoutSignal(7000) },
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const rows = (await resp.json()) as unknown[][];
    const bars = cleanAndSortBars(
      (Array.isArray(rows) ? rows : []).map((r) => ({
        date: new Date(Number(r[0]) * 1000).toISOString().slice(0, 10),
        low: Number(r[1]),
        high: Number(r[2]),
        open: Number(r[3]),
        close: Number(r[4]),
        volume: Number(r[5] ?? 0),
      })),
    );
    if (bars.length >= 10) return { bars, source: "coinbase_public_cors" };
    throw new Error("empty");
  } catch (err) {
    errors.push(`coinbase: ${(err as Error).message}`);
  }

  throw new Error(`公共加密行情源均不可用 (${errors.join("; ")})`);
}

async function fetchTwelveDataBars(
  sym: string,
  apiKey: string,
  period = "1y",
  signal?: AbortSignal,
  interval = "1d",
): Promise<Bar[]> {
  const normIv = String(interval || "1d").trim().toLowerCase();
  const tdIv =
    normIv === "1h" || normIv === "60m"
      ? "1h"
      : normIv === "4h" || normIv === "240m"
        ? "4h"
        : normIv === "1wk" || normIv === "1w"
          ? "1week"
          : normIv === "1mo"
            ? "1month"
            : "1day";
  const isIntraday = tdIv === "1h" || tdIv === "4h";
  const outputsize = isIntraday ? 320 : period === "10y" ? 2600 : period === "2y" || period === "3y" || period === "5y" ? 1300 : period === "6mo" ? 180 : 300;
  const tdSym = toTwelveDataSymbol(sym);
  const resp = await fetch(
    `https://api.twelvedata.com/time_series?symbol=${encodeURIComponent(tdSym)}&interval=${encodeURIComponent(tdIv)}&outputsize=${outputsize}&apikey=${encodeURIComponent(apiKey)}`,
    { signal },
  );
  if (!resp.ok) throw new Error(`Twelve Data 返回 HTTP ${resp.status}`);
  const data = (await resp.json()) as { status?: string; message?: string; values?: Record<string, string>[] };
  if (data.status === "error" || !Array.isArray(data.values)) {
    throw new Error(data.message || "Twelve Data 未返回有效 K 线");
  }
  return data.values
    .map((v) => ({
      date: isIntraday ? String(v.datetime || "").replace(" ", "T") : String(v.datetime || "").slice(0, 10),
      open: Number(v.open),
      high: Number(v.high),
      low: Number(v.low),
      close: Number(v.close),
      volume: Number(v.volume || 0),
    }))
    .filter((b) => b.date && Number.isFinite(b.close) && b.close > 0)
    .reverse();
}

async function fetchFmpBars(sym: string, apiKey: string, signal?: AbortSignal): Promise<Bar[]> {
  const resp = await fetch(
    `https://financialmodelingprep.com/stable/historical-price-eod/full?symbol=${encodeURIComponent(sym)}&apikey=${encodeURIComponent(apiKey)}`,
    { signal },
  );
  if (!resp.ok) throw new Error(`FMP 返回 HTTP ${resp.status}`);
  const rows = (await resp.json()) as Record<string, unknown>[];
  if (!Array.isArray(rows) || !rows.length) throw new Error("FMP 未返回有效日线");
  return rows
    .slice(0, 750)
    .map((v) => ({
      date: String(v.date || "").slice(0, 10),
      open: Number(v.open),
      high: Number(v.high),
      low: Number(v.low),
      close: Number(v.close),
      volume: Number(v.volume || 0),
    }))
    .filter((b) => b.date && Number.isFinite(b.close) && b.close > 0)
    .reverse();
}

async function fetchFinnhubBars(sym: string, apiKey: string, period = "1y", signal?: AbortSignal): Promise<Bar[]> {
  const nowSec = Math.floor(Date.now() / 1000);
  const days = period === "2y" ? 730 : period === "6mo" ? 190 : 370;
  const fromSec = nowSec - days * 86400;
  const resp = await fetch(
    `https://finnhub.io/api/v1/stock/candle?symbol=${encodeURIComponent(sym)}&resolution=D&from=${fromSec}&to=${nowSec}&token=${encodeURIComponent(apiKey)}`,
    { signal },
  );
  if (!resp.ok) throw new Error(`Finnhub 返回 HTTP ${resp.status}`);
  const d = (await resp.json()) as { s?: string; t?: number[]; o?: number[]; h?: number[]; l?: number[]; c?: number[]; v?: number[] };
  if (d.s !== "ok" || !Array.isArray(d.t) || !d.t.length) {
    throw new Error("Finnhub 免费 Key 可能不支持历史 K 线接口或无该标的数据");
  }
  return d.t.map((ts, i) => ({
    date: new Date(ts * 1000).toISOString().slice(0, 10),
    open: Number(d.o?.[i] ?? d.c?.[i]),
    high: Number(d.h?.[i] ?? d.c?.[i]),
    low: Number(d.l?.[i] ?? d.c?.[i]),
    close: Number(d.c?.[i]),
    volume: Number(d.v?.[i] ?? 0),
  }));
}

export async function fetchByokBars(
  rawSymbol: string,
  period = "1y",
  signal?: AbortSignal,
  interval = "1d",
): Promise<{ bars: Bar[]; source: string } | null> {
  const sym = normalizeShowcaseSymbol(rawSymbol);
  if (!sym) return null;
  const normIv = String(interval || "1d").trim().toLowerCase();
  const isIntraday = normIv === "1h" || normIv === "60m" || normIv === "4h" || normIv === "240m";
  const cacheKey = `${sym}::${normIv}`;
  const hit = BYOK_BARS_CACHE.get(cacheKey);
  if (hit && Date.now() - hit.ts < CACHE_TTL_MS) {
    return { bars: isIntraday ? hit.bars : sliceBarsByPeriod(hit.bars, period), source: hit.source };
  }

  let pending = BYOK_INFLIGHT.get(cacheKey);
  if (!pending) {
    pending = (async (): Promise<{ bars: Bar[]; source: string } | null> => {
      // Zero-key multi-provider public CORS for any *-USDT crypto pair (daily only here; intraday handled at edge)
      if (sym.endsWith("-USDT") && !isIntraday) {
        const res = await fetchZeroKeyCryptoBars(sym);
        BYOK_BARS_CACHE.set(cacheKey, { bars: res.bars, ts: Date.now(), source: res.source });
        return res;
      }

      const cfg = readByokVault();
      if (!hasActiveMarketByok(cfg)) return null;
      const key = cfg.marketApiKey.trim();

      let bars: Bar[];
      if (cfg.marketProvider === "twelvedata") {
        bars = await fetchTwelveDataBars(sym, key, isIntraday ? "3mo" : "2y", undefined, normIv);
      } else if (cfg.marketProvider === "fmp") {
        if (isIntraday) return null; // FMP EOD endpoint cannot supply 1h/4h bars
        bars = await fetchFmpBars(sym, key);
      } else if (cfg.marketProvider === "finnhub") {
        if (isIntraday) return null;
        bars = await fetchFinnhubBars(sym, key, "2y");
      } else {
        return null;
      }

      const source = `byok_${cfg.marketProvider}`;
      BYOK_BARS_CACHE.set(cacheKey, { bars, ts: Date.now(), source });
      return { bars, source };
    })().finally(() => {
      BYOK_INFLIGHT.delete(cacheKey);
    });
    BYOK_INFLIGHT.set(cacheKey, pending);
  }

  const res = await pending;
  if (signal?.aborted || !res) return null;
  return { bars: isIntraday ? res.bars : sliceBarsByPeriod(res.bars, period), source: res.source };
}

export function quoteFromBars(sym: string, bars: Bar[], source: string): Quote {
  const meta = inferSymbolMeta(sym);
  const last = bars[bars.length - 1];
  const prev = bars[bars.length - 2] || last;
  const rawChg = last && prev ? last.close - prev.close : null;
  const chg =
    rawChg === null
      ? null
      : Math.abs(rawChg) < 0.01 && rawChg !== 0
        ? Number(rawChg.toPrecision(4))
        : Math.round(rawChg * 10000) / 10000;
  const chgPct = last && prev && prev.close > 0 ? Math.round(((last.close - prev.close) / prev.close) * 10000) / 100 : null;
  return {
    symbol: meta.canonical_symbol,
    name: meta.name,
    exchange: meta.market,
    currency: meta.currency,
    price: last?.close ?? null,
    change: chg,
    change_percent: chgPct,
    open: last?.open ?? null,
    high: last?.high ?? null,
    low: last?.low ?? null,
    previous_close: prev?.close ?? null,
    volume: last?.volume ?? null,
    source,
    quality_status: "REALTIME",
    updated_at: new Date().toISOString(),
  };
}

export async function testByokMarketKey(cfg: ByokVaultConfig): Promise<{ ok: boolean; latencyMs: number; message: string }> {
  const t0 = performance.now();
  if (!hasActiveMarketByok(cfg)) {
    return { ok: false, latencyMs: 0, message: "请先选择行情服务商并填入有效 API Key。" };
  }
  try {
    const key = cfg.marketApiKey.trim();
    if (cfg.marketProvider === "twelvedata") {
      const bars = await fetchTwelveDataBars("AAPL", key, "1mo");
      return { ok: bars.length > 0, latencyMs: Math.round(performance.now() - t0), message: `Twelve Data 浏览器直连成功，读取 AAPL ${bars.length} 根真实日线。` };
    }
    if (cfg.marketProvider === "fmp") {
      const bars = await fetchFmpBars("AAPL", key);
      return { ok: bars.length > 0, latencyMs: Math.round(performance.now() - t0), message: `FMP 浏览器直连成功，读取 AAPL ${bars.length} 根真实日线。` };
    }
    if (cfg.marketProvider === "finnhub") {
      const r = await fetch(`https://finnhub.io/api/v1/quote?symbol=AAPL&token=${encodeURIComponent(key)}`);
      const d = (await r.json()) as { c?: number; error?: string };
      if (!r.ok || !d.c) throw new Error(d.error || `HTTP ${r.status}`);
      return { ok: true, latencyMs: Math.round(performance.now() - t0), message: `Finnhub 浏览器直连成功，AAPL 现价 $${d.c}。` };
    }
    return { ok: false, latencyMs: 0, message: "未选择受支持的行情服务商。" };
  } catch (err) {
    return { ok: false, latencyMs: Math.round(performance.now() - t0), message: `直连测试失败：${(err as Error).message}` };
  }
}

export async function callByokLlm(
  messages: { role: "system" | "user" | "assistant"; content: string }[],
  opts?: { maxTokens?: number; temperature?: number; signal?: AbortSignal; override?: Partial<ByokVaultConfig> },
): Promise<{ content: string; provider: string; model: string }> {
  const cfg = { ...readByokVault(), ...(opts?.override || {}) };
  if (!hasActiveLlmByok(cfg)) {
    throw new Error("未配置浏览器本地大模型 API Key。");
  }
  const baseUrl = cfg.llmBaseUrl.trim().replace(/\/+$/, "");
  const url = baseUrl.endsWith("/chat/completions") ? baseUrl : `${baseUrl}/chat/completions`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${cfg.llmApiKey.trim()}`,
    },
    body: JSON.stringify({
      model: cfg.llmModel.trim() || "deepseek-chat",
      messages,
      max_tokens: opts?.maxTokens ?? 400,
      temperature: opts?.temperature ?? 0.2,
    }),
    signal: opts?.signal,
  });
  if (!resp.ok) {
    const errText = await resp.text().catch(() => "");
    throw new Error(`模型接口返回 HTTP ${resp.status}${errText ? `: ${errText.slice(0, 160)}` : ""}`);
  }
  const data = (await resp.json()) as { choices?: Array<{ message?: { content?: string } }> };
  const content = data?.choices?.[0]?.message?.content?.trim() || "";
  if (!content) throw new Error("模型返回空内容");
  return { content, provider: cfg.llmProvider, model: cfg.llmModel };
}

export async function testByokLlmKey(cfg: ByokVaultConfig): Promise<{ ok: boolean; latencyMs: number; message: string }> {
  const t0 = performance.now();
  try {
    const res = await callByokLlm(
      [{ role: "user", content: "Reply with OK only." }],
      { maxTokens: 8, temperature: 0, override: cfg },
    );
    return {
      ok: true,
      latencyMs: Math.round(performance.now() - t0),
      message: `${res.provider} (${res.model}) 浏览器直连正常。`,
    };
  } catch (err) {
    return {
      ok: false,
      latencyMs: Math.round(performance.now() - t0),
      message: `浏览器直连模型失败：${(err as Error).message}`,
    };
  }
}

/* --------------------------------- Seamless Client-Side BYOK Request Bridge */

export async function tryResolveByokAfterNotPreloaded<T>(
  path: string,
  init?: RequestInit & { signal?: AbortSignal },
): Promise<T | null> {
  if (typeof window === "undefined") return null;
  const u = new URL(path, window.location.origin);
  const clean = u.pathname.replace(/^\/api\/(?:qp\/)?/, "").replace(/\/+$/, "");
  const method = (init?.method || "GET").toUpperCase();

  if (clean.startsWith("market/bars/")) {
    const sym = decodeURIComponent(clean.slice("market/bars/".length));
    const iv = u.searchParams.get("interval") || "1d";
    const fetched = await fetchByokBars(sym, u.searchParams.get("period") || "1y", init?.signal, iv);
    return fetched ? (fetched.bars as unknown as T) : null;
  }

  if (clean.startsWith("market/quote/")) {
    const sym = decodeURIComponent(clean.slice("market/quote/".length));
    const fetched = await fetchByokBars(sym, "1mo", init?.signal, "1d");
    return fetched ? (quoteFromBars(sym, fetched.bars, fetched.source) as unknown as T) : null;
  }

  if (clean.startsWith("trend/analyze/")) {
    const sym = decodeURIComponent(clean.slice("trend/analyze/".length));
    const period = u.searchParams.get("period") || "1y";
    const iv = u.searchParams.get("interval") || "1d";
    const isIntra = ["1h", "60m", "4h", "240m"].includes(iv.toLowerCase());
    const fetched = await fetchByokBars(sym, period, init?.signal, iv);
    if (!fetched) return null;
    const meta = inferSymbolMeta(sym);
    return computeShowcaseTrendAnalysis(meta, isIntra ? [] : fetched.bars, {
      interval: iv,
      period,
      preset: u.searchParams.get("preset") || "practical",
      ma_trend_filter: u.searchParams.get("ma_trend_filter") === "true",
      cutoff_index: u.searchParams.get("cutoff_index"),
      reveal_outcome: u.searchParams.get("reveal_outcome") === "true",
      live_byok: true,
      source_override: fetched.source,
      intraday_bars: isIntra ? fetched.bars : undefined,
    }) as unknown as T;
  }

  if (clean.startsWith("scoring/evaluate/") || clean.startsWith("market/fundamentals/") || clean.startsWith("research/")) {
    const isScore = clean.startsWith("scoring/evaluate/");
    const isFund = clean.startsWith("market/fundamentals/");
    const prefix = isScore ? "scoring/evaluate/" : isFund ? "market/fundamentals/" : "research/";
    const sym = decodeURIComponent(clean.slice(prefix.length)).split("/")[0];
    const fetched = await fetchByokBars(sym, "1y", init?.signal);
    if (!fetched) return null;
    const q = quoteFromBars(sym, fetched.bars, fetched.source);
    const fb = buildFallbackScoreAndResearch(inferSymbolMeta(sym), fetched.bars, q);
    if (isScore) return fb.score as unknown as T;
    if (isFund) return fb.fundamentals as unknown as T;
    const brief = fb.brief as Record<string, unknown>;
    if (hasActiveLlmByok()) {
      try {
        const llm = await callByokLlm(
          [
            { role: "system", content: "你是严谨的量化投研助手。请基于提供的实测价格与波动率事实，用中文给出 120 字以内的客观结构化解读与风险提示，不编造财报数据，不构成投资建议。" },
            { role: "user", content: JSON.stringify({ symbol: sym, summary: brief.executive_summary, evidences: brief.evidences }) },
          ],
          { maxTokens: 240, signal: init?.signal },
        );
        brief.llm_configured = true;
        brief.llm_provider = llm.provider;
        brief.llm_model = llm.model;
        brief.llm_status = "ok";
        brief.generation_mode = "llm_synthesized";
        brief.ai_interpretation = {
          type: "ai_interpretation",
          provider: `${llm.provider} (BYOK 浏览器直连)`,
          model: llm.model,
          content: llm.content,
          evidence_refs: ["E1", "E2"],
        };
      } catch {
        /* keep deterministic brief on LLM failure */
      }
    }
    return brief as unknown as T;
  }

  if ((clean === "backtest/run" || clean === "backtest/walk-forward") && method === "POST") {
    let body: Record<string, unknown> = {};
    try {
      body = JSON.parse(String(init?.body || "{}"));
    } catch {}
    const sym = String(body.symbol || "NVDA");
    const fetched = await fetchByokBars(sym, String(body.period || "1y"), init?.signal);
    if (!fetched) return null;
    const meta = inferSymbolMeta(sym);
    if (clean === "backtest/run") {
      return runShowcaseBacktest(meta, fetched.bars, [], body, []) as unknown as T;
    }
    return runShowcaseWalkForward(meta, fetched.bars, [], body, []) as unknown as T;
  }

  return null;
}

export async function maybeEnrichResponseWithByokLlm<T>(path: string, data: T, signal?: AbortSignal): Promise<T> {
  if (typeof window === "undefined" || !hasActiveLlmByok()) return data;
  const u = new URL(path, window.location.origin);
  const clean = u.pathname.replace(/^\/api\/(?:qp\/)?/, "").replace(/\/+$/, "");

  if (clean.startsWith("research/") && data && typeof data === "object") {
    const brief = data as Record<string, unknown>;
    if (!brief.ai_interpretation) {
      try {
        const llm = await callByokLlm(
          [
            { role: "system", content: "你是严谨的量化投研助手。请仅依据提供的实测证据，用中文输出 120 字以内的简明要点与风险证伪条件，不编造未知数据。" },
            { role: "user", content: JSON.stringify({ symbol: brief.canonical_symbol, summary: brief.executive_summary, evidences: brief.evidences }) },
          ],
          { maxTokens: 240, signal },
        );
        return {
          ...brief,
          llm_configured: true,
          llm_provider: llm.provider,
          llm_model: llm.model,
          llm_status: "ok",
          generation_mode: "llm_synthesized",
          ai_interpretation: {
            type: "ai_interpretation",
            provider: `${llm.provider} (BYOK 浏览器直连)`,
            model: llm.model,
            content: llm.content,
            evidence_refs: Array.isArray(brief.evidences)
              ? (brief.evidences as Array<{ id?: string }>).map((e) => String(e.id || "")).filter(Boolean).slice(0, 4)
              : [],
          },
        } as unknown as T;
      } catch {
        return data;
      }
    }
  }

  if (clean === "engine/copilot/synthesize" && data && typeof data === "object") {
    const draft = data as Record<string, unknown>;
    if (draft.synthesis_mode === "DETERMINISTIC_QUANT_ENGINE") {
      try {
        const llm = await callByokLlm(
          [
            { role: "system", content: "你是量化策略研究员。请用一句简练的大白话中文点评该策略的核心收益来源与适用市场环境（不超过 90 字）。" },
            { role: "user", content: JSON.stringify({ prompt: draft.prompt, dsl: draft.dsl, metrics: (draft.backtest as Record<string, unknown>)?.metrics }) },
          ],
          { maxTokens: 160, signal },
        );
        const prevExp = (draft.explanation as Record<string, unknown>) || {};
        return {
          ...draft,
          synthesis_mode: "BYOK_LLM_VERIFIED",
          explanation: {
            ...prevExp,
            strategy_thesis_zh: `${llm.content}（由个人自带密钥 ${llm.provider}/${llm.model} 浏览器直连增强）`,
          },
        } as unknown as T;
      } catch {
        return data;
      }
    }
  }

  return data;
}

export { synthesizeShowcaseCopilot };
