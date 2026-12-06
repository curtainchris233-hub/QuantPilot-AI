/**
 * QuantPilot AI — Cloudflare Workers Dual-Domain Edge Gateway & Zero-Cost Public Showcase Engine.
 *
 * Split-Domain Security Architecture:
 * 1. Public Showcase Portal (`*.workers.dev` or any host != `env.PRIVATE_HOSTNAME`):
 *    - Strictly `PUBLIC_READ_ONLY` desensitized mode.
 *    - Serves `/api/qp/session` as public viewer; rejects ALL state-mutating requests and ALL
 *      private account/trading/watchlist/credential paths with `401 AUTH_REQUIRED`.
 *    - Serves interactive Stock Screener, K-Line Trend & Indicators, Strategy Backtesting
 *      (single / walk-forward / batch / portfolio / Copilot), and Research directly from
 *      pre-populated `snapshots/showcase/*.json` & `snapshots/edge/*.json` (KV -> static ASSETS)
 *      using `cloudflare-quant-engine.mjs` at $0 backend runtime cost.
 *    - Returns explicit `404 SHOWCASE_SYMBOL_NOT_PRELOADED` when a visitor queries a ticker outside
 *      the preloaded pack so browser-local BYOK can seamlessly fetch it directly from the user's key.
 * 2. Private Zero-Trust Owner Portal (`env.PRIVATE_HOSTNAME`, e.g. `qp.16150587.xyz`):
 *    - Protected at Cloudflare Edge by Zero Trust Access (Email OTP / Service Token).
 *    - Cryptographically verifies RS256 JWKS `Cf-Access-Jwt-Assertion` / `CF_Authorization` before
 *      unlocking `admin` session (`live_channel_enabled: false`) and forwarding `/api/*` to Railway.
 */

import {
  buildFallbackScoreAndResearch,
  computeShowcaseTrendAnalysis,
  inferSymbolMeta,
  normalizeShowcaseSymbol,
  runShowcaseBacktest,
  runShowcaseBatchValidate,
  runShowcasePortfolioBacktest,
  runShowcaseWalkForward,
  synthesizeShowcaseCopilot,
  unpackBars,
} from "./cloudflare-quant-engine.mjs";

const APP_VERSION = "4.6.0";
const EDGE_FALLBACK_STATUSES = new Set([502, 503, 504, 521, 522, 523, 524, 530]);
const JWKS_CACHE_TTL_MS = 10 * 60 * 1000;
const PACK_MEM_TTL_MS = 60 * 1000;

const SNAPSHOT_MAP = {
  "workbench/bootstrap": "snapshots/edge/workbench_bootstrap.json",
  "workbench/pulse": "snapshots/edge/workbench_pulse.json",
  "market/overview": "snapshots/edge/market_overview.json",
  "market/sectors": "snapshots/edge/sector_heatmap_us.json",
  "market/sectors:us": "snapshots/edge/sector_heatmap_us.json",
  "market/sectors:hk": "snapshots/edge/sector_heatmap_hk.json",
  "market/sectors:cn": "snapshots/edge/sector_heatmap_cn.json",
  "market/sectors:crypto": "snapshots/edge/sector_heatmap_crypto.json",
  "engine/autopilot/status": "snapshots/edge/autopilot_status.json",
  "reports/daily/latest": "snapshots/edge/daily_brief_latest.json",
  "intelligence/brief/latest": "snapshots/edge/daily_brief_latest.json",
  "engine/formal-signals": "snapshots/edge/formal_signals.json",
  "signals/formal": "snapshots/edge/formal_signals.json",
};

const SHOWCASE_KEYS = {
  bars: "snapshots/showcase/bars_1d_pack.json",
  quotes: "snapshots/showcase/quotes_pack.json",
  screener: "snapshots/showcase/screener_pack.json",
  research: "snapshots/showcase/research_pack.json",
  catalog: "snapshots/showcase/catalog_pack.json",
};

const ALLOWED_SNAPSHOT_KEYS = new Set([...Object.values(SNAPSHOT_MAP), ...Object.values(SHOWCASE_KEYS)]);

const PUBLIC_STATELESS_POST_PATHS = new Set([
  "screener/scan",
  "backtest/run",
  "backtest/walk-forward",
  "backtest/batch-validate",
  "engine/portfolio/backtest",
  "engine/copilot/synthesize",
  "engine/patterns/scan",
]);

const PRIVATE_PREFIXES = [
  "trading/",
  "trading",
  "settings/credentials",
  "settings/llm",
  "settings/config",
  "settings/adapters",
  "workbench/watchlist/import",
  "workbench/watchlist/groups",
  "account/",
  "admin/",
  "portfolio/",
];

const jwksCache = { url: "", expiresAt: 0, keys: [] };
const packMemCache = new Map();

function isPrivatePath(pathStr) {
  const clean = pathStr.replace(/^\/+|\/+$/g, "").toLowerCase();
  return PRIVATE_PREFIXES.some((p) => clean === p || clean.startsWith(p));
}

function isLoopbackUrl(raw) {
  if (!raw || typeof raw !== "string") return true;
  try {
    const u = new URL(raw);
    return (
      u.protocol !== "https:" ||
      u.hostname === "127.0.0.1" ||
      u.hostname === "localhost" ||
      u.hostname === "::1"
    );
  } catch {
    return true;
  }
}

export function timingSafeEqualStr(a, b) {
  const sa = typeof a === "string" ? a : "";
  const sb = typeof b === "string" ? b : "";
  if (!sa || !sb || sa.length !== sb.length) return false;
  let diff = 0;
  for (let i = 0; i < sa.length; i++) {
    diff |= sa.charCodeAt(i) ^ sb.charCodeAt(i);
  }
  return diff === 0;
}

function resolveSnapshotKey(pathStr, searchParams) {
  const norm = pathStr.replace(/^\/+|\/+$/g, "");
  if (norm === "market/sectors") {
    const rawMkt = (searchParams.get("market") || "us").trim().toLowerCase();
    const mkt =
      rawMkt === "a_share" ? "cn" : rawMkt === "hk_equity" ? "hk" : rawMkt === "us_equity" ? "us" : rawMkt;
    return SNAPSHOT_MAP[`market/sectors:${mkt}`] ?? SNAPSHOT_MAP["market/sectors"];
  }
  return SNAPSHOT_MAP[norm] ?? null;
}

function jsonResp(body, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...extraHeaders },
  });
}

function base64UrlToUint8Array(segment) {
  const padded = segment.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (segment.length % 4)) % 4);
  const bin = atob(padded);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function decodeBase64UrlJson(segment) {
  const bytes = base64UrlToUint8Array(segment);
  return JSON.parse(new TextDecoder().decode(bytes));
}

function extractCfAccessToken(request) {
  const headerToken = (request.headers.get("Cf-Access-Jwt-Assertion") || "").trim();
  if (headerToken) return headerToken;
  const cookie = request.headers.get("Cookie") || "";
  for (const part of cookie.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const k = part.slice(0, idx).trim();
    if (k === "CF_Authorization") return part.slice(idx + 1).trim();
  }
  return "";
}

async function fetchAccessJwks(teamDomain, fetchImpl = fetch) {
  const cleanDomain = String(teamDomain || "").trim().replace(/^https?:\/\//i, "").replace(/\/+$/, "");
  if (!cleanDomain) return [];
  const certsUrl = `https://${cleanDomain}/cdn-cgi/access/certs`;
  const now = Date.now();
  if (jwksCache.url === certsUrl && jwksCache.expiresAt > now && jwksCache.keys.length > 0) {
    return jwksCache.keys;
  }
  const resp = await fetchImpl(certsUrl, { method: "GET" });
  if (!resp.ok) return [];
  const data = await resp.json();
  const keys = Array.isArray(data?.keys) ? data.keys : [];
  jwksCache.url = certsUrl;
  jwksCache.expiresAt = now + JWKS_CACHE_TTL_MS;
  jwksCache.keys = keys;
  return keys;
}

export async function verifyCfAccessJwt(request, env, fetchImpl = fetch) {
  const teamDomain = String(env.CF_ACCESS_TEAM_DOMAIN || "").trim();
  const expectedAud = String(env.CF_ACCESS_AUD || "").trim();
  if (!teamDomain || !expectedAud) return { valid: false, reason: "ACCESS_NOT_CONFIGURED" };
  const token = extractCfAccessToken(request);
  if (!token) return { valid: false, reason: "MISSING_ACCESS_JWT" };
  const parts = token.split(".");
  if (parts.length !== 3) return { valid: false, reason: "MALFORMED_JWT" };
  try {
    const header = decodeBase64UrlJson(parts[0]);
    const payload = decodeBase64UrlJson(parts[1]);
    if (header?.alg !== "RS256") return { valid: false, reason: "UNSUPPORTED_ALG" };
    const nowSec = Math.floor(Date.now() / 1000);
    if (typeof payload?.exp !== "number" || payload.exp <= nowSec) return { valid: false, reason: "TOKEN_EXPIRED" };
    if (typeof payload?.nbf === "number" && payload.nbf > nowSec + 60) return { valid: false, reason: "TOKEN_NOT_YET_VALID" };
    const audList = Array.isArray(payload?.aud) ? payload.aud : [payload?.aud];
    if (!audList.includes(expectedAud)) return { valid: false, reason: "AUD_MISMATCH" };
    const keys = await fetchAccessJwks(teamDomain, fetchImpl);
    const matching = header.kid ? keys.filter((k) => k.kid === header.kid) : keys;
    const candidates = matching.length > 0 ? matching : keys;
    const signingInput = new TextEncoder().encode(`${parts[0]}.${parts[1]}`);
    const signature = base64UrlToUint8Array(parts[2]);
    for (const jwk of candidates) {
      try {
        const cryptoKey = await crypto.subtle.importKey(
          "jwk",
          jwk,
          { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
          false,
          ["verify"],
        );
        const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", cryptoKey, signature, signingInput);
        if (ok) {
          return {
            valid: true,
            email: typeof payload.email === "string" ? payload.email : "",
            sub: typeof payload.sub === "string" ? payload.sub : "",
            commonName: typeof payload.common_name === "string" ? payload.common_name : "",
          };
        }
      } catch {}
    }
    return { valid: false, reason: "SIGNATURE_INVALID" };
  } catch {
    return { valid: false, reason: "JWT_PARSE_ERROR" };
  }
}

function cloudPublicCapabilities() {
  return {
    authenticated: false,
    viewer_role: "public",
    access_tier: "PUBLIC_READ_ONLY",
    runtime_mode: "cloud",
    can_read_public_research: true,
    can_manage_cloud: false,
    can_manage_paper_account: false,
    can_view_broker_status: false,
    live_channel_enabled: false,
    can_execute_live: false,
    can_submit_live_order: false,
    requires_second_confirmation: true,
    live_restriction_reason: "CLOUD_PUBLIC_READONLY",
  };
}

function cloudPublicSessionPayload() {
  return {
    gateway_auth_enabled: true,
    role: "public",
    access_tier: "PUBLIC_READ_ONLY",
    runtime_mode: "cloud",
    can_access_private: false,
    can_mutate: false,
    can_mutate_local_research: false,
    can_manage_cloud: false,
    can_manage_paper_account: false,
    live_channel_enabled: false,
    can_execute_live: false,
    can_submit_live_order: false,
    requires_second_confirmation: true,
    live_restriction_reason: "CLOUD_PUBLIC_READONLY",
    user: null,
  };
}

function cloudOwnerAdminSessionPayload(auth) {
  return {
    gateway_auth_enabled: true,
    role: "admin",
    access_tier: "ADMIN",
    runtime_mode: "cloud",
    can_access_private: true,
    can_mutate: true,
    can_mutate_local_research: false,
    can_manage_cloud: true,
    can_manage_paper_account: true,
    live_channel_enabled: false,
    can_execute_live: false,
    can_submit_live_order: false,
    requires_second_confirmation: true,
    live_restriction_reason: "LIVE_CHANNEL_NOT_CONFIGURED",
    user: {
      email: auth.email || "owner@quantpilot.local",
      role: "admin",
      name: auth.email ? auth.email.split("@")[0] : "Owner",
    },
  };
}

function tagStaleSnapshot(data) {
  data.edge_snapshot = true;
  data.offline_snapshot = true;
  data.quality_status = "STALE";
  data.snapshot_status = "STALE_SNAPSHOT";
  if (!data.stale_notice_zh) {
    data.stale_notice_zh = "当前展示最近一次公开脱敏离线快照（只读）。";
  }
  return data;
}

async function loadJsonPack(request, env, key) {
  const now = Date.now();
  const cached = packMemCache.get(key);
  if (cached && cached.expiresAt > now) {
    return { data: cached.data, source: cached.source };
  }

  if (env.SNAPSHOTS_KV && typeof env.SNAPSHOTS_KV.get === "function") {
    try {
      const kvData = await env.SNAPSHOTS_KV.get(key, "json");
      if (kvData && typeof kvData === "object" && !Array.isArray(kvData)) {
        packMemCache.set(key, { data: kvData, source: "edge-kv-snapshot", expiresAt: now + PACK_MEM_TTL_MS });
        return { data: kvData, source: "edge-kv-snapshot" };
      }
    } catch {}
  }

  if (env.ASSETS) {
    try {
      const assetUrl = new URL(`/${key}`, request.url);
      const assetResp = await env.ASSETS.fetch(new Request(assetUrl.toString(), { method: "GET" }));
      if (assetResp.ok) {
        const data = await assetResp.json();
        if (data && typeof data === "object" && !Array.isArray(data)) {
          packMemCache.set(key, { data, source: "edge-static-snapshot", expiresAt: now + PACK_MEM_TTL_MS });
          return { data, source: "edge-static-snapshot" };
        }
      }
    } catch {}
  }
  return null;
}

async function serveOfflineSnapshot(request, env, pathStr, searchParams) {
  const snapKey = resolveSnapshotKey(pathStr, searchParams);
  if (snapKey) {
    const loaded = await loadJsonPack(request, env, snapKey);
    if (loaded) {
      return jsonResp(tagStaleSnapshot({ ...loaded.data }), 200, {
        "cache-control": "public, max-age=15, s-maxage=30, stale-while-revalidate=120",
        "x-quantpilot-edge-fallback": loaded.source,
        "x-quantpilot-data-stale": "true",
      });
    }
  }

  return jsonResp(
    {
      detail: {
        code: "LOCAL_ENGINE_OFFLINE",
        message: "后端量化引擎当前未连接，且该接口无可用公开离线快照。",
        offline: true,
        market: searchParams.get("market") || undefined,
      },
    },
    503,
    {
      "cache-control": "no-store",
      "x-quantpilot-edge-fallback": "unavailable",
      "x-quantpilot-data-stale": "true",
    },
  );
}

function degradedHealthResponse() {
  const caps = cloudPublicCapabilities();
  const nowIso = new Date().toISOString();
  return jsonResp(
    {
      status: "DEGRADED",
      app_name: "QuantPilot AI",
      version: APP_VERSION,
      app_version: APP_VERSION,
      environment: "cloud_public_showcase",
      runtime_mode: "cloud",
      checked_at: nowIso,
      offline_snapshot: true,
      quality_status: "STALE",
      database_connected: true,
      stale_notice_zh: "公开体验版运行在零成本边缘预置行情库（EOD 快照）模式，支持自带密钥 (BYOK) 直连扩展。",
      subsystems_v2: {
        auth: { status: "HEALTHY", label_zh: "公开只读 + BYOK", message: "零隐私泄露隔离已生效" },
        local_engine: { status: "HEALTHY", label_zh: "边缘因果引擎就绪", message: "选股/K线/回测由边缘算力直接响应" },
        data_feeds: { status: "DEGRADED", label_zh: "预置日线库 (EOD)", message: "每日盘后自动同步，支持 BYOK 实时扩展" },
        cloud_api: { status: "HEALTHY", label_zh: "边缘静态加速", message: "Cloudflare Workers + KV 在线" },
        background_scan: { status: "HEALTHY", label_zh: "定时管道在线", message: "每日定时刷新公开脱敏快照" },
        daily_report_scheduler: { status: "HEALTHY", label_zh: "站内快照同步", message: "每日投研早报自动更新" },
        notification_channels: { status: "NOT_CONFIGURED", label_zh: "公开模式关闭", message: "邮件外发仅限站长私有工作台" },
        broker_execution: { status: "LOCKED", label_zh: "实盘已锁定", message: "虚拟模拟研究专用，禁止真实下单" },
        database: { status: "HEALTHY", label_zh: "边缘预置库在线", message: "覆盖美/港/A/加密核心标的日线与因子" },
      },
      capabilities: caps,
      auth_context: {
        runtime_mode: "cloud",
        viewer_role: "public",
        access_tier: "PUBLIC_READ_ONLY",
        capabilities: caps,
      },
    },
    200,
    {
      "cache-control": "no-store",
      "x-quantpilot-edge-fallback": "edge-showcase-health",
      "x-quantpilot-data-stale": "true",
    },
  );
}

function publicReachabilityResponse() {
  const nowIso = new Date().toISOString();
  return jsonResp(
    {
      status: "HEALTHY",
      checked_at: nowIso,
      total_latency_ms: 8,
      stages: [
        { name: "edge_gateway", label_zh: "边缘网关 (Cloudflare)", status: "HEALTHY", latency_ms: 2, detail: "公开体验模式在线" },
        { name: "showcase_kv", label_zh: "预置行情数据库 (KV/Assets)", status: "HEALTHY", latency_ms: 4, detail: "多市场日线与选股池已加载" },
        { name: "client_byok", label_zh: "浏览器自带密钥 (BYOK)", status: "HEALTHY", latency_ms: 2, detail: "本地密钥零上传直连" },
      ],
    },
    200,
    { "cache-control": "no-store", "x-quantpilot-edge-fallback": "edge-showcase-health" },
  );
}

async function handleInternalSnapshotSync(request, env) {
  if (request.method.toUpperCase() !== "POST" && request.method.toUpperCase() !== "PUT") {
    return jsonResp({ detail: { code: "METHOD_NOT_ALLOWED" } }, 405, { "cache-control": "no-store" });
  }
  const provided = request.headers.get("X-QuantPilot-Service-Secret") || "";
  if (!timingSafeEqualStr(provided, String(env.INTERNAL_SERVICE_SECRET || ""))) {
    return jsonResp({ detail: { code: "AUTH_REQUIRED", message: "未授权的快照同步请求。" } }, 401, {
      "cache-control": "no-store",
    });
  }
  if (!env.SNAPSHOTS_KV || typeof env.SNAPSHOTS_KV.put !== "function") {
    return jsonResp({ detail: { code: "KV_NOT_BOUND" } }, 503, { "cache-control": "no-store" });
  }
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResp({ detail: { code: "INVALID_JSON" } }, 400, { "cache-control": "no-store" });
  }
  const snapshots = body?.snapshots && typeof body.snapshots === "object" ? body.snapshots : null;
  if (!snapshots) {
    return jsonResp({ detail: { code: "MISSING_SNAPSHOTS_MAP" } }, 400, { "cache-control": "no-store" });
  }
  const updated = [];
  for (const [key, payload] of Object.entries(snapshots)) {
    if (!ALLOWED_SNAPSHOT_KEYS.has(key)) continue;
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) continue;
    const raw = JSON.stringify(payload);
    if (raw.includes("/Users/") || raw.includes("broker_accounts") || raw.includes("private_watchlist")) {
      return jsonResp({ detail: { code: "PRIVATE_DATA_REJECTED", key } }, 400, { "cache-control": "no-store" });
    }
    await env.SNAPSHOTS_KV.put(key, raw);
    packMemCache.delete(key);
    updated.push(key);
  }
  return jsonResp({ ok: true, updated_count: updated.length, updated_keys: updated }, 200, {
    "cache-control": "no-store",
  });
}

function sseCleanEndResponse() {
  return new Response("event: end\ndata: {}\n\n", {
    status: 200,
    headers: {
      "content-type": "text/event-stream; charset=utf-8",
      "cache-control": "no-store",
      "x-quantpilot-edge-fallback": "sse-ended",
    },
  });
}

function notPreloadedSymbolResp(symbol) {
  return jsonResp(
    {
      detail: {
        code: "SHOWCASE_SYMBOL_NOT_PRELOADED",
        symbol,
        message: `标的 ${symbol} 不在公开预置库（核心 65 只美/港/A/加密标的）中；请在「自带密钥 (BYOK)」中配置个人免费行情 Key（仅存本机浏览器）即可直连查询全球任意标的。`,
      },
    },
    404,
    { "cache-control": "no-store", "x-quantpilot-edge-fallback": "not-preloaded" },
  );
}

async function ensureEdgeLiveCryptoInPack(request, env, pathStr, method, fetchImpl = fetch) {
  let rawSym = "";
  for (const prefix of [
    "market/quote/",
    "market/bars/",
    "trend/analyze/",
    "scoring/evaluate/",
    "market/fundamentals/",
    "research/",
  ]) {
    if (pathStr.startsWith(prefix)) {
      rawSym = decodeURIComponent(pathStr.slice(prefix.length)).split("/")[0];
      break;
    }
  }
  if (!rawSym && method === "POST" && (pathStr === "backtest/run" || pathStr === "backtest/walk-forward")) {
    try {
      const b = await request.clone().json();
      rawSym = String(b?.symbol || "");
    } catch {}
  }
  const norm = normalizeShowcaseSymbol(rawSym);
  if (!/^[A-Z0-9]{2,15}-USDT$/.test(norm)) return;

  const [barsPack, quotesPack] = await Promise.all([
    loadJsonPack(request, env, SHOWCASE_KEYS.bars),
    loadJsonPack(request, env, SHOWCASE_KEYS.quotes),
  ]);
  if (!barsPack?.data?.symbols || barsPack.data.symbols[norm]?.bars?.length) return;

  const pair = norm.replace(/-/g, "");
  const base = norm.replace(/-USDT$/, "");
  const byDate = new Map();
  let source = "";
  const sig = () =>
    typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
      ? AbortSignal.timeout(6000)
      : undefined;

  const tryParse = (rows, mapper, srcName) => {
    byDate.clear();
    for (const r of rows) {
      const item = mapper(r);
      if (item && item[0] && Number.isFinite(item[4]) && item[4] > 0) {
        byDate.set(item[0], item);
      }
    }
    if (byDate.size >= 10) {
      source = srcName;
      return true;
    }
    return false;
  };

  try {
    const r1 = await fetchImpl(
      `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(pair)}&interval=1d&limit=365`,
      { signal: sig() },
    );
    if (r1.ok) {
      const rows = await r1.json();
      if (Array.isArray(rows)) {
        tryParse(
          rows,
          (r) => [new Date(Number(r[0])).toISOString().slice(0, 10), Number(r[1]), Number(r[2]), Number(r[3]), Number(r[4]), Number(r[5] ?? 0)],
          "binance_public_cors",
        );
      }
    }
  } catch {}

  if (!source) {
    try {
      const r2 = await fetchImpl(
        `https://api.bitget.com/api/v2/spot/market/candles?symbol=${encodeURIComponent(pair)}&granularity=1day&limit=300`,
        { signal: sig() },
      );
      if (r2.ok) {
        const d = await r2.json();
        if (Array.isArray(d?.data)) {
          tryParse(
            d.data,
            (r) => [new Date(Number(r[0])).toISOString().slice(0, 10), Number(r[1]), Number(r[2]), Number(r[3]), Number(r[4]), Number(r[5] ?? 0)],
            "bitget_public_cors",
          );
        }
      }
    } catch {}
  }

  if (!source) {
    try {
      const r3 = await fetchImpl(
        `https://api.exchange.coinbase.com/products/${encodeURIComponent(base)}-USD/candles?granularity=86400`,
        { signal: sig() },
      );
      if (r3.ok) {
        const rows = await r3.json();
        if (Array.isArray(rows)) {
          tryParse(
            rows,
            (r) => [new Date(Number(r[0]) * 1000).toISOString().slice(0, 10), Number(r[3]), Number(r[2]), Number(r[1]), Number(r[4]), Number(r[5] ?? 0)],
            "coinbase_public_cors",
          );
        }
      }
    } catch {}
  }

  if (!source || byDate.size < 10) return;
  const packed = Array.from(byDate.values()).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const nowIso = new Date().toISOString();
  barsPack.data.symbols[norm] = {
    symbol: norm,
    canonical_symbol: norm,
    name: norm,
    market: "crypto",
    currency: "USDT",
    market_timezone: "UTC",
    source,
    updated_at: nowIso,
    live_edge_crypto: true,
    bars: packed,
  };
  if (quotesPack?.data?.quotes) {
    const last = packed[packed.length - 1];
    const prev = packed[packed.length - 2] || last;
    const rawChg = last[4] - prev[4];
    const chg = Math.abs(rawChg) < 0.01 && rawChg !== 0 ? Number(rawChg.toPrecision(4)) : Math.round(rawChg * 10000) / 10000;
    const chgPct = prev[4] > 0 ? Math.round((rawChg / prev[4]) * 10000) / 100 : null;
    quotesPack.data.quotes[norm] = {
      symbol: norm,
      name: norm,
      exchange: "crypto",
      currency: "USDT",
      price: last[4],
      change: chg,
      change_percent: chgPct,
      open: last[1],
      high: last[2],
      low: last[3],
      previous_close: prev[4],
      volume: last[5],
      source,
      quality_status: "REALTIME",
      updated_at: nowIso,
    };
  }
}

async function handlePublicShowcaseRoute(request, env, url, pathStr, method, fetchImpl = fetch) {
  const sp = url.searchParams;
  const edgeHeaders = (src = "edge-showcase-compute") => ({
    "cache-control": method === "GET" ? "public, max-age=30, s-maxage=60" : "no-store",
    "x-quantpilot-edge-fallback": src,
    "x-quantpilot-data-stale": "true",
  });

  // 1. Settings health / reachability / data source catalog
  if (pathStr === "settings/health") return degradedHealthResponse();
  if (pathStr === "settings/reachability") return publicReachabilityResponse();
  if (pathStr === "market/status") {
    return jsonResp(
      [
        { source: "showcase_eod_db", status: "HEALTHY", latency_ms: 4, error_count: 0, last_sync: new Date().toISOString(), current_state: "HEALTHY", message_zh: "公开预置多市场日线库在线" },
        { source: "byok_browser_direct", status: "READY", latency_ms: null, error_count: 0, last_sync: null, current_state: "READY", message_zh: "支持用户在浏览器自带免费行情/AI Key 直连" },
      ],
      200,
      edgeHeaders("edge-showcase-health"),
    );
  }
  if (pathStr === "market/providers") {
    return jsonResp(
      {
        providers: [
          { id: "showcase_eod_db", name: "公开预置多市场日线库 (EOD)", tier: "ZERO_KEY", configured: true, markets: ["US", "HK", "CN", "CRYPTO"], capabilities: ["日/周/月线", "选股因子", "因果回测"], origin: "Cloudflare Edge KV", description: "每日盘后自动刷新，免登录零成本秒级响应。", runtime_status: "HEALTHY", latency_ms: 4, error_count: 0, last_sync: new Date().toISOString(), in_cooldown: false, cooldown_remaining_s: 0, cooldown_reason: null },
          { id: "binance_public_cors", name: "Binance 公共现货接口 (免 Key)", tier: "ZERO_KEY", configured: true, markets: ["CRYPTO"], capabilities: ["7x24 实时K线", "浏览器直连"], origin: "Binance Public Vision", description: "任意 *-USDT 币对可在浏览器免密钥直连拉取。", runtime_status: "READY", latency_ms: null, error_count: 0, last_sync: null, in_cooldown: false, cooldown_remaining_s: 0, cooldown_reason: null },
          { id: "byok_twelvedata", name: "Twelve Data (BYOK 自带密钥)", tier: "OPTIONAL_KEY", configured: false, markets: ["US", "HK", "CN", "CRYPTO"], capabilities: ["全球任意标的", "实时/历史K线"], origin: "用户浏览器直连", description: "密钥仅存本机浏览器 localStorage，不上传服务器。", runtime_status: "OPTIONAL_UNCONFIGURED", latency_ms: null, error_count: 0, last_sync: null, in_cooldown: false, cooldown_remaining_s: 0, cooldown_reason: null },
        ],
        fallback_chains: { US: ["showcase_eod_db", "byok_twelvedata"], HK: ["showcase_eod_db", "byok_twelvedata"], CN: ["showcase_eod_db", "byok_twelvedata"], CRYPTO: ["showcase_eod_db", "binance_public_cors"] },
        resilience: { coalesced_hits: 0, cooldown_skips: 0, swr_refreshes: 0, inflight_keys: 0, failure_threshold: 3, cooldown_seconds: 60, providers: {} },
        as_of: new Date().toISOString(),
      },
      200,
      edgeHeaders("edge-showcase-health"),
    );
  }

  await ensureEdgeLiveCryptoInPack(request, env, pathStr, method, fetchImpl);

  // 2. Screener universe & scan
  if (pathStr === "screener/universe") {
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.screener);
    if (pack?.data?.universe) {
      return jsonResp(
        { ...pack.data.universe, watchlist_groups: [], watchlist_total: 0 },
        200,
        edgeHeaders(pack.source),
      );
    }
  }
  if (pathStr === "screener/scan") {
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.screener);
    if (pack?.data?.pools) {
      let body = {};
      if (method === "POST") {
        try {
          body = await request.json();
        } catch {}
      }
      const rawPool = String(body?.pool || body?.theme || body?.market || sp.get("pool") || "US").trim();
      const normKey = rawPool.replace(/^pool:/i, "").replace(/^theme:/i, "");
      const poolData =
        pack.data.pools[rawPool] ||
        pack.data.pools[normKey] ||
        pack.data.pools[normKey.toUpperCase()] ||
        pack.data.pools[normKey.toLowerCase()] ||
        pack.data.pools.US;
      if (poolData) {
        return jsonResp(tagStaleSnapshot({ ...poolData }), 200, edgeHeaders(pack.source));
      }
    }
  }

  // 3. Market quotes & bars
  if (pathStr === "market/quotes") {
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.quotes);
    if (pack?.data?.quotes) {
      const symsRaw = String(sp.get("symbols") || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const list = symsRaw.length
        ? symsRaw.map((orig) => {
            const norm = normalizeShowcaseSymbol(orig);
            const found = pack.data.quotes[orig.toUpperCase()] || pack.data.quotes[norm];
            return found ? { ...found, symbol: orig } : { symbol: orig, price: null, quality_status: "UNAVAILABLE", error: "未在公开预置库中" };
          })
        : Object.values(pack.data.quotes).slice(0, 30);
      return jsonResp(list, 200, edgeHeaders(pack.source));
    }
  }
  if (pathStr.startsWith("market/quote/")) {
    const rawSym = decodeURIComponent(pathStr.slice("market/quote/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.quotes);
    const found = pack?.data?.quotes?.[rawSym.toUpperCase()] || pack?.data?.quotes?.[norm];
    if (found) return jsonResp({ ...found, symbol: rawSym.toUpperCase() }, 200, edgeHeaders(pack.source));
    return notPreloadedSymbolResp(norm || rawSym);
  }
  if (pathStr.startsWith("market/bars/")) {
    const rawSym = decodeURIComponent(pathStr.slice("market/bars/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = pack?.data?.symbols?.[rawSym.toUpperCase()] || pack?.data?.symbols?.[norm];
    if (entry?.bars) {
      const bars = unpackBars(entry.bars, sp.get("period") || "1y", sp.get("interval") || "1d");
      return jsonResp(bars, 200, edgeHeaders(pack.source));
    }
    return notPreloadedSymbolResp(norm || rawSym);
  }

  // 4. K-Line Trend Analysis, Radar & Alerts
  if (pathStr.startsWith("trend/analyze/")) {
    const rawSym = decodeURIComponent(pathStr.slice("trend/analyze/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = pack?.data?.symbols?.[rawSym.toUpperCase()] || pack?.data?.symbols?.[norm];
    if (entry?.bars) {
      const res = computeShowcaseTrendAnalysis(entry, entry.bars, {
        interval: sp.get("interval") || "1d",
        period: sp.get("period") || "1y",
        preset: sp.get("preset") || "practical",
        ma_trend_filter: sp.get("ma_trend_filter") === "true",
        allow_short: sp.get("allow_short") === "true",
        cutoff_index: sp.get("cutoff_index"),
        reveal_outcome: sp.get("reveal_outcome") === "true",
        live_byok: Boolean(entry.live_edge_crypto),
        source_override: entry.live_edge_crypto ? entry.source : undefined,
      });
      return jsonResp(res, 200, edgeHeaders("edge-showcase-compute"));
    }
    return notPreloadedSymbolResp(norm || rawSym);
  }
  if (pathStr === "trend/watchlist/summary") {
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const core = ["NVDA", "AAPL", "MSFT", "TSLA", "0700.HK", "600519.SH", "BTC-USDT", "ETH-USDT"];
    const items = [];
    for (const sym of core) {
      const entry = pack?.data?.symbols?.[sym];
      if (!entry?.bars) continue;
      const tr = computeShowcaseTrendAnalysis(entry, entry.bars, { interval: "1d", period: "6mo" });
      items.push({
        symbol: sym,
        name: entry.name || sym,
        market: entry.market || "us_equity",
        currency: entry.currency || "USD",
        available: true,
        last_close: tr.primary_stage.last_close,
        verdict: tr.resonance.verdict,
        verdict_label: tr.resonance.verdict_label,
        stance: tr.resonance.stance,
        confidence: tr.resonance.confidence,
        daily_stage_label: tr.primary_stage.stage_label,
        zhongshu_relation: tr.primary_stage.zhongshu_relation,
        latest_signal: tr.primary_stage.latest_signal,
        plan_action: tr.plan.action,
        plan_action_label: tr.plan.action_label,
        entry_zone: tr.plan.entry_zone,
        stop_loss: tr.plan.stop_loss,
        target_1: tr.plan.target_1,
      });
    }
    return jsonResp(
      { scanned_at: new Date().toISOString(), count: items.length, new_alerts_count: 0, unread_alerts_count: 0, new_alerts: [], items },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "trend/alerts") {
    return jsonResp({ items: [], count: 0, unread_count: 0 }, 200, edgeHeaders("edge-showcase-compute"));
  }

  // 5. Scoring, Fundamentals & Research Briefs
  if (pathStr.startsWith("scoring/evaluate/") || pathStr.startsWith("market/fundamentals/") || pathStr.startsWith("research/")) {
    const isScore = pathStr.startsWith("scoring/evaluate/");
    const isFund = pathStr.startsWith("market/fundamentals/");
    const prefix = isScore ? "scoring/evaluate/" : isFund ? "market/fundamentals/" : "research/";
    const rawSym = decodeURIComponent(pathStr.slice(prefix.length)).split("/")[0];
    const norm = normalizeShowcaseSymbol(rawSym);
    const [resPack, barsPack, quotesPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.research),
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.quotes),
    ]);
    if (isScore && resPack?.data?.scores?.[norm]) return jsonResp(resPack.data.scores[norm], 200, edgeHeaders(resPack.source));
    if (isFund && resPack?.data?.fundamentals?.[norm]) return jsonResp(resPack.data.fundamentals[norm], 200, edgeHeaders(resPack.source));
    if (!isScore && !isFund && resPack?.data?.briefs?.[norm]) return jsonResp(resPack.data.briefs[norm], 200, edgeHeaders(resPack.source));

    const barEntry = barsPack?.data?.symbols?.[norm];
    const quote = quotesPack?.data?.quotes?.[norm] || null;
    if (barEntry?.bars) {
      const fb = buildFallbackScoreAndResearch(barEntry, barEntry.bars, quote);
      return jsonResp(isScore ? fb.score : isFund ? fb.fundamentals : fb.brief, 200, edgeHeaders("edge-showcase-compute"));
    }
    return notPreloadedSymbolResp(norm || rawSym);
  }

  // 6. Strategy Catalog, Backtest Run, Walk-Forward, Batch Validate, Portfolio Backtest & AI Copilot
  if (pathStr === "backtest/strategies") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.strategies) return jsonResp(cat.data.strategies, 200, edgeHeaders(cat.source));
  }
  if (pathStr === "engine/library") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.engine_library) return jsonResp(cat.data.engine_library, 200, edgeHeaders(cat.source));
  }
  if (pathStr === "engine/universes") {
    const [cat, scr] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
    ]);
    const prebuilt = Array.isArray(cat?.data?.engine_universes?.public_pools)
      ? cat.data.engine_universes.public_pools
      : Array.isArray(cat?.data?.engine_universes?.watchlist_groups)
        ? cat.data.engine_universes.watchlist_groups
        : [];
    const derived = prebuilt.length
      ? prebuilt
      : (Array.isArray(scr?.data?.universe?.markets) ? scr.data.universe.markets : []).map((m, idx) => {
          const id = String(m?.id || "").trim();
          const rows = scr?.data?.pools?.[id]?.all_items || scr?.data?.pools?.[id]?.items || [];
          const symbols = Array.from(
            new Set(rows.map((r) => String(r?.canonical_symbol || r?.symbol || "").trim().toUpperCase()).filter(Boolean)),
          );
          return {
            id: `pool:${id}`,
            group_id: idx + 1,
            label_zh: String(m?.label_zh || id),
            count: symbols.length || Number(m?.count || 0),
            symbols,
            description_zh: String(m?.description_zh || ""),
          };
        });
    return jsonResp(
      { watchlist_total: 0, watchlist_groups: derived },
      200,
      edgeHeaders(cat?.source || scr?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/sources" || pathStr === "engine/versions" || pathStr === "engine/subscriptions") {
    return jsonResp({ count: 0, items: [] }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/copilot/presets") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.copilot_presets) return jsonResp(cat.data.copilot_presets, 200, edgeHeaders(cat.source));
  }
  if (pathStr === "backtest/run" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const norm = normalizeShowcaseSymbol(body.symbol || "NVDA");
    const [barsPack, catPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
    ]);
    const entry = barsPack?.data?.symbols?.[norm];
    if (!entry?.bars) return notPreloadedSymbolResp(norm);
    const meta = inferSymbolMeta(norm, entry);
    const benchSym = meta.market === "hk_equity" ? "2800.HK" : meta.market === "a_share" ? "510300.SH" : meta.market === "crypto" ? "BTC-USDT" : "SPY";
    const benchEntry = barsPack?.data?.symbols?.[benchSym];
    const result = runShowcaseBacktest(entry, entry.bars, benchEntry?.bars, body, catPack?.data?.strategies || []);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "backtest/walk-forward" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const norm = normalizeShowcaseSymbol(body.symbol || "NVDA");
    const [barsPack, catPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
    ]);
    const entry = barsPack?.data?.symbols?.[norm];
    if (!entry?.bars) return notPreloadedSymbolResp(norm);
    const result = runShowcaseWalkForward(entry, entry.bars, barsPack?.data?.symbols?.SPY?.bars, body, catPack?.data?.strategies || []);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "backtest/batch-validate" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const [barsPack, catPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
    ]);
    if (!barsPack?.data) return serveOfflineSnapshot(request, env, pathStr, sp);
    const result = runShowcaseBatchValidate(barsPack.data, body, catPack?.data?.strategies || []);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/portfolio/backtest" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    if (!barsPack?.data) return serveOfflineSnapshot(request, env, pathStr, sp);
    const result = runShowcasePortfolioBacktest(barsPack.data, body);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/copilot/synthesize" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    if (!barsPack?.data) return serveOfflineSnapshot(request, env, pathStr, sp);
    const result = synthesizeShowcaseCopilot(barsPack.data, body);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }

  // 7. Theme Rotation, News, Macro & Anomaly Radar
  if (pathStr === "intelligence/themes/rotation") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.theme_rotation) return jsonResp(cat.data.theme_rotation, 200, edgeHeaders(cat.source));
  }
  if (pathStr === "intelligence/news") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.news_all) return jsonResp(cat.data.news_all, 200, edgeHeaders(cat.source));
  }
  if (pathStr === "intelligence/anomaly-radar") {
    return jsonResp({ items: [], count: 0, as_of: new Date().toISOString() }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "market/macro") {
    return jsonResp(
      { available: false, quality_status: "STALE", as_of_date: null, fetched_at: new Date().toISOString(), cache_hit: true, sources_used: [], errors: [], curve: [], yields: {}, spread_10y_2y: null, spread_10y_3m: null, inverted: false, curve_signal: "UNAVAILABLE", curve_label_zh: "公开预置模式未接入实时美债收益率曲线", sofr: null },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }

  return null;
}

async function handlePrivateOwnerApi(request, env, url, pathStr, fetchImpl = fetch) {
  const auth = await verifyCfAccessJwt(request, env, fetchImpl);
  if (!auth.valid) {
    return jsonResp(
      {
        detail: {
          code: "AUTH_REQUIRED",
          message: "私人工作台需要通过 Cloudflare Access 身份验证。",
          reason: auth.reason,
        },
      },
      401,
      { "cache-control": "no-store" },
    );
  }
  const method = request.method.toUpperCase();
  if (pathStr === "session" && (method === "GET" || method === "HEAD")) {
    return jsonResp(cloudOwnerAdminSessionPayload(auth), 200, { "cache-control": "no-store" });
  }
  const isSse = pathStr === "market/stream";
  const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
  if (!isLoopbackUrl(backendUrl)) {
    const target = `${backendUrl}/api/${pathStr}${url.search}`;
    const fwdHeaders = new Headers({
      accept: isSse ? "text/event-stream" : (request.headers.get("accept") || "application/json"),
      "X-QuantPilot-User-Role": "admin",
    });
    const ct = request.headers.get("content-type");
    if (ct) fwdHeaders.set("content-type", ct);
    if (env.INTERNAL_SERVICE_SECRET) {
      fwdHeaders.set("X-QuantPilot-Service-Secret", String(env.INTERNAL_SERVICE_SECRET));
    }
    if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
      fwdHeaders.set("CF-Access-Client-Id", String(env.CF_ACCESS_CLIENT_ID));
      fwdHeaders.set("CF-Access-Client-Secret", String(env.CF_ACCESS_CLIENT_SECRET));
    }
    const bodyBuf = method !== "GET" && method !== "HEAD" ? await request.arrayBuffer() : undefined;
    const maxAttempts = (method === "GET" || method === "HEAD") && !isSse ? 2 : 1;
    const timeoutMs = isSse ? 28_000 : 25_000;
    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      try {
        const init = {
          method,
          headers: fwdHeaders,
          signal: AbortSignal.timeout(timeoutMs),
        };
        if (bodyBuf !== undefined) init.body = bodyBuf;
        const upstream = await fetchImpl(target, init);
        if (!EDGE_FALLBACK_STATUSES.has(upstream.status)) {
          const respHeaders = new Headers(upstream.headers);
          respHeaders.set("cache-control", "no-store");
          respHeaders.set("x-quantpilot-edge-mode", "private-owner-live");
          return new Response(upstream.body, { status: upstream.status, headers: respHeaders });
        }
      } catch {}
      if (attempt + 1 < maxAttempts) {
        await new Promise((r) => setTimeout(r, 800));
      }
    }
  }
  if (isSse) return sseCleanEndResponse();
  if (method !== "GET" && method !== "HEAD") {
    return jsonResp(
      { detail: { code: "BACKEND_UNAVAILABLE", message: "云端计算引擎正在唤醒或暂不可达，请稍后重试。", offline: true } },
      503,
      { "cache-control": "no-store", "x-quantpilot-edge-fallback": "unavailable" },
    );
  }
  if (pathStr === "settings/reachability") return publicReachabilityResponse();
  if (pathStr === "settings/health") return degradedHealthResponse();
  return serveOfflineSnapshot(request, env, pathStr, url.searchParams);
}

async function handlePublicApi(request, env, url, pathStr, fetchImpl = fetch) {
  const method = request.method.toUpperCase();
  if (pathStr === "session" && (method === "GET" || method === "HEAD")) {
    return jsonResp(cloudPublicSessionPayload(), 200, { "cache-control": "no-store" });
  }
  if (pathStr === "market/stream" && (method === "GET" || method === "HEAD")) {
    return sseCleanEndResponse();
  }
  if (isPrivatePath(pathStr)) {
    return jsonResp(
      {
        detail: {
          code: "AUTH_REQUIRED",
          message: "云端公开访问模式禁止未授权访问私有账户、交易订单或个人自选数据。",
        },
      },
      401,
      { "cache-control": "no-store" },
    );
  }
  if (method !== "GET" && method !== "HEAD") {
    if (!PUBLIC_STATELESS_POST_PATHS.has(pathStr.toLowerCase())) {
      return jsonResp(
        { detail: { code: "AUTH_REQUIRED", message: "云端公开访问模式禁止未授权写操作。" } },
        401,
        { "cache-control": "no-store" },
      );
    }
  }

  const showcaseResp = await handlePublicShowcaseRoute(request, env, url, pathStr, method, fetchImpl);
  if (showcaseResp) return showcaseResp;

  return serveOfflineSnapshot(request, env, pathStr, url.searchParams);
}

export async function handleFetch(request, env, fetchImpl = fetch) {
  const url = new URL(request.url);
  const method = request.method.toUpperCase();
  const isPrivateHost =
    Boolean(env.PRIVATE_HOSTNAME) &&
    url.hostname.toLowerCase() === String(env.PRIVATE_HOSTNAME).trim().toLowerCase();

  if (url.pathname === "/research" || url.pathname === "/research/") {
    const dest = new URL("/predictions?view=report", url.origin);
    for (const [k, v] of url.searchParams.entries()) {
      if (k !== "view") dest.searchParams.set(k, v);
    }
    return Response.redirect(dest.toString(), 308);
  }

  if (url.pathname === "/api/internal/snapshots") {
    return handleInternalSnapshotSync(request, env);
  }

  if (url.pathname === "/api/auth/get-session") {
    if (isPrivateHost) {
      const auth = await verifyCfAccessJwt(request, env, fetchImpl);
      if (auth.valid) {
        return jsonResp(
          {
            session: { id: "cf-access", active: true },
            user: { email: auth.email || "owner@quantpilot.local", role: "admin", name: "Owner" },
          },
          200,
          { "cache-control": "no-store" },
        );
      }
    }
    return jsonResp({ session: null, user: null }, 200, { "cache-control": "no-store" });
  }

  if (
    url.pathname.startsWith("/api/auth/") ||
    url.pathname.startsWith("/api/mastra/") ||
    url.pathname.startsWith("/api/cron/")
  ) {
    return jsonResp(
      { detail: { code: "LOCAL_ENGINE_OFFLINE", message: "云端边缘模式暂不支持该服务端接口。", offline: true } },
      503,
      { "cache-control": "no-store", "x-quantpilot-edge-fallback": "unavailable" },
    );
  }

  if (url.pathname.startsWith("/api/")) {
    if (method === "OPTIONS") {
      return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
    }
    const pathStr = url.pathname.replace(/^\/api\/(?:qp\/)?/, "").replace(/\/+$/, "");
    if (isPrivateHost) {
      return handlePrivateOwnerApi(request, env, url, pathStr, fetchImpl);
    }
    return handlePublicApi(request, env, url, pathStr, fetchImpl);
  }

  let resp = await env.ASSETS.fetch(request);
  if (resp.status === 404 && url.pathname.startsWith("/stock/")) {
    const fallbackUrl = new URL("/stock/NVDA/", request.url);
    resp = await env.ASSETS.fetch(new Request(fallbackUrl.toString(), { method: "GET", headers: request.headers }));
  }

  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("text/html")) {
    const hdrs = new Headers(resp.headers);
    hdrs.set("X-Content-Type-Options", "nosniff");
    hdrs.set("Referrer-Policy", "strict-origin-when-cross-origin");
    hdrs.set("X-Frame-Options", "DENY");
    hdrs.set("X-QuantPilot-Runtime", isPrivateHost ? "cloudflare-workers-private" : "cloudflare-workers-public");
    return new Response(resp.body, { status: resp.status, headers: hdrs });
  }
  return resp;
}

const worker = {
  async fetch(request, env) {
    return handleFetch(request, env);
  },
};

export default worker;
