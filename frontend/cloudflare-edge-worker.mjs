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
  buildEdgeDataSourceCatalog,
  buildEdgeOptionsFallback,
  buildFallbackScoreAndResearch,
  canonicalizeInterval,
  computeEdgeDeploymentsList,
  computeEdgeDeviationAudit,
  computeEdgeFactorsEvaluate,
  computeEdgeMonitorFeed,
  computeEdgeOrderflowAnalysis,
  computeEdgePatternScan,
  computeEdgePortfolioDiagnostics,
  computeEdgeShadowDailyBrief,
  computeEdgeSignalBacktest,
  computeEdgeSignalCalibration,
  computeEdgeSignalScan,
  computeEdgeSrAnchors,
  computeEdgeSymbolGuards,
  computeEdgeThemeRotation,
  computeEdgeWeeklyDigest,
  computeShowcaseTrendAnalysis,
  EDGE_PATTERN_CATALOG,
  evaluateEdgeDexPretradeRisk,
  getEdgeFactorsCatalogPayload,
  getEdgeSignalsCatalogPayload,
  inferSymbolMeta,
  isIntradayInterval,
  listEdgeOnchainAssets,
  normalizeShowcaseSymbol,
  runShowcaseBacktest,
  runShowcaseBatchValidate,
  runShowcaseMonteCarlo,
  runShowcaseParamHeatmap,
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
  barsIntraday: "snapshots/showcase/bars_intraday_pack.json",
  quotes: "snapshots/showcase/quotes_pack.json",
  screener: "snapshots/showcase/screener_pack.json",
  research: "snapshots/showcase/research_pack.json",
  catalog: "snapshots/showcase/catalog_pack.json",
};

const ALLOWED_SNAPSHOT_KEYS = new Set([...Object.values(SNAPSHOT_MAP), ...Object.values(SHOWCASE_KEYS)]);

const PUBLIC_STATELESS_POST_PATHS = new Set([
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
]);

const PUBLIC_HEAVY_COMPUTE_PATHS = new Set([
  "screener/scan",
  "backtest/walk-forward",
  "backtest/batch-validate",
  "backtest/param-heatmap",
  "backtest/monte-carlo",
  "engine/backtest/portfolio",
  "engine/portfolio/backtest",
  "engine/portfolio/validate-matrix",
  "engine/copilot/synthesize",
  "engine/signals/optimize",
  "engine/evolution/run",
]);

const PUBLIC_LIVE_READ_EXACT = new Set([
  "workbench/bootstrap",
  "workbench/pulse",
  "search",
  "securities/search",
  "securities/coverage",
  "intelligence/news",
  "intelligence/data-catalog",
  "intelligence/themes",
  "intelligence/rotation",
  "intelligence/anomalies",
  "intelligence/industry-kpis",
  "intelligence/candidate-factors",
  "intelligence/brief/latest",
  "reports/daily/latest",
  "market/overview",
  "market/quotes",
  "market/status",
  "market/macro",
  "market/providers/catalog",
  "market/sectors",
  "market/regime",
  "market/temperature",
  "market/macro-calendar",
  "market/fx-rates",
  "predictions/radar",
  "predictions/ablation",
  "signals/calibration",
  "signals/webhook/events",
  "signals/weekly-digest",
  "signals/formal",
  "trading/portfolio/diagnostics",
  "trading/onchain/assets",
  "trading/shadow/sessions",
  "backtest/strategies",
  "backtest/runtime-health",
  "strategy-lab/overview",
  "strategy-lab/versions",
  "strategy-lab/validations",
  "strategy-lab/experiments",
  "strategy-lab/factors",
  "strategy-lab/families",
  "strategy-lab/rd/sandbox-spec",
  "screener/universe",
  "engine/library",
  "engine/universes",
  "engine/dsl/spec",
  "engine/patterns",
  "engine/signals/catalog",
  "engine/factors/catalog",
  "engine/factors/studies",
  "engine/research/trials",
  "engine/sources",
  "engine/versions",
  "engine/deployments",
  "engine/deployments/deviation-audit",
  "engine/formal-signals",
  "engine/subscriptions",
  "engine/autopilot/status",
  "engine/autopilot/arena",
  "engine/autopilot/email-vault",
  "engine/autopilot/daily-brief",
  "engine/autopilot/monitor-feed",
  "engine/portfolio/templates",
  "engine/shadow-arena/audit-log",
  "engine/copilot/presets",
  "engine/quant-analysis/radar",
  "engine/changes/daily-diff",
]);

const PUBLIC_LIVE_READ_PREFIXES = [
  "intelligence/company-events/",
  "intelligence/short-otc/",
  "market/quote/",
  "market/bars/",
  "market/snapshots/",
  "market/fundamentals/",
  "market/sr-anchors/",
  "market/po3-levels/",
  "market/options/",
  "market/guards/",
  "market/data-quality/",
  "predictions/",
  "scoring/evaluate/",
  "scoring/history/",
  "research/",
  "trend/analyze/",
  "trend/",
  "orderflow/",
  "engine/library/",
  "engine/versions/",
  "engine/deployments/",
  "engine/quant-analysis/",
  "trading/shadow/sessions/",
  "strategy-lab/validations/",
];

const publicRateLimitBuckets = new Map();
const RATE_LIMIT_WINDOW_MS = 60_000;
const RATE_LIMIT_MAX_KEYS = 2000;

export function resetPublicRateLimitBuckets() {
  publicRateLimitBuckets.clear();
}

function getClientIpKey(request) {
  const cfIp = (request.headers.get("CF-Connecting-IP") || "").trim();
  if (cfIp) return cfIp;
  const xff = (request.headers.get("X-Forwarded-For") || "").split(",")[0].trim();
  return xff || "anonymous";
}

function parsePositiveInt(raw, fallback) {
  const n = Number.parseInt(String(raw ?? ""), 10);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

function checkPublicRateLimit(request, env, pathStr, method) {
  if (env.PUBLIC_RATE_LIMIT_ENABLED !== "true") {
    return { allowed: true, limit: 0, remaining: 0, retryAfterSeconds: 0 };
  }
  const clean = pathStr.replace(/^\/+|\/+$/g, "").toLowerCase();
  const isPost = method === "POST";
  const tier = isPost
    ? (PUBLIC_HEAVY_COMPUTE_PATHS.has(clean) ? "heavy" : "compute")
    : "read";
  const limit =
    tier === "heavy"
      ? parsePositiveInt(env.PUBLIC_HEAVY_RPM, 10)
      : tier === "compute"
        ? parsePositiveInt(env.PUBLIC_COMPUTE_RPM, 30)
        : parsePositiveInt(env.PUBLIC_READ_RPM, 60);

  const now = Date.now();
  const key = `${tier}:${getClientIpKey(request)}`;
  const cutoff = now - RATE_LIMIT_WINDOW_MS;
  let timestamps = publicRateLimitBuckets.get(key) || [];
  timestamps = timestamps.filter((ts) => ts > cutoff);
  if (timestamps.length >= limit) {
    const oldest = timestamps[0] || now;
    const retryAfterSeconds = Math.max(1, Math.ceil((oldest + RATE_LIMIT_WINDOW_MS - now) / 1000));
    publicRateLimitBuckets.set(key, timestamps);
    return { allowed: false, limit, remaining: 0, retryAfterSeconds, tier };
  }
  timestamps.push(now);
  publicRateLimitBuckets.set(key, timestamps);
  if (publicRateLimitBuckets.size > RATE_LIMIT_MAX_KEYS) {
    for (const [k, list] of publicRateLimitBuckets.entries()) {
      if (!list.length || list[list.length - 1] <= cutoff) {
        publicRateLimitBuckets.delete(k);
      }
      if (publicRateLimitBuckets.size <= RATE_LIMIT_MAX_KEYS * 0.75) break;
    }
  }
  return {
    allowed: true,
    limit,
    remaining: Math.max(0, limit - timestamps.length),
    retryAfterSeconds: 0,
    tier,
  };
}

function rateLimitExceededResponse(rl) {
  return jsonResp(
    {
      detail: {
        code: "PUBLIC_RATE_LIMITED",
        message: "公开请求过于频繁，请稍后重试。",
        retry_after_seconds: rl.retryAfterSeconds,
        limit_per_minute: rl.limit,
        tier: rl.tier,
      },
    },
    429,
    {
      "cache-control": "no-store",
      "Retry-After": String(rl.retryAfterSeconds),
      "X-RateLimit-Limit": String(rl.limit),
      "X-RateLimit-Remaining": "0",
      "x-quantpilot-compute-status": "rate-limited",
    },
  );
}

function isPublicLiveReadPath(pathStr) {
  const clean = pathStr.replace(/^\/+|\/+$/g, "").toLowerCase();
  if (!clean || isPrivatePath(clean)) return false;
  if (PUBLIC_LIVE_READ_EXACT.has(clean)) return true;
  return PUBLIC_LIVE_READ_PREFIXES.some((prefix) => clean.startsWith(prefix));
}

function buildSanitizedBackendHeaders(request, env, role, extra = {}) {
  const fwd = new Headers();
  for (const [k, v] of request.headers.entries()) {
    const lower = k.toLowerCase();
    // RC-07: unconditionally strip ALL client-supplied internal identity / Access headers
    if (
      lower === "host" ||
      lower === "content-length" ||
      lower.startsWith("x-quantpilot-") ||
      lower.startsWith("cf-access-")
    ) {
      continue;
    }
    fwd.set(k, v);
  }
  if (env.INTERNAL_SERVICE_SECRET) {
    fwd.set("X-QuantPilot-Service-Secret", String(env.INTERNAL_SERVICE_SECRET));
  }
  fwd.set("X-QuantPilot-User-Role", role === "admin" ? "admin" : "public");
  if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
    fwd.set("CF-Access-Client-Id", String(env.CF_ACCESS_CLIENT_ID));
    fwd.set("CF-Access-Client-Secret", String(env.CF_ACCESS_CLIENT_SECRET));
  }
  for (const [k, v] of Object.entries(extra)) {
    if (v !== undefined && v !== null) fwd.set(k, String(v));
  }
  return fwd;
}

const PRIVATE_PREFIXES = [
  "trading/",
  "trading",
  "settings/credentials",
  "settings/connections",
  "settings/quota",
  "settings/llm",
  "settings/config",
  "settings/adapters",
  "watchlist/",
  "workbench/watchlist/import",
  "workbench/watchlist/groups",
  "account/",
  "admin/",
  "portfolio/",
  "internal/",
];

const jwksCache = { url: "", expiresAt: 0, keys: [] };
const packMemCache = new Map();

function isPrivatePath(pathStr) {
  const clean = pathStr.replace(/^\/+|\/+$/g, "").toLowerCase();
  if (
    clean === "trading/portfolio/diagnostics" ||
    clean === "trading/onchain/assets" ||
    clean === "trading/onchain/pretrade-check" ||
    clean === "trading/shadow/sessions" ||
    clean.startsWith("trading/shadow/sessions/")
  ) {
    return false;
  }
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

function escapeHtmlText(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function intervalUnavailableResp(symbol, requestedInterval, reasonZh) {
  return jsonResp(
    {
      detail: {
        code: "INTERVAL_UNAVAILABLE",
        symbol,
        requested_interval: requestedInterval,
        actual_interval: null,
        message:
          reasonZh ||
          `${symbol} 当前无真实可用的 ${requestedInterval} 闭合 K 线数据（绝不以日线冒充分钟/小时周期）。`,
      },
    },
    422,
    { "cache-control": "no-store", "x-quantpilot-edge-fallback": "interval-unavailable" },
  );
}

async function buildPublicHealthResponse(request, env, isPrivateBackendDown = false) {
  const caps = cloudPublicCapabilities();
  const t0 = Date.now();
  const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
  const kvMs = Math.max(0, Date.now() - t0);
  const snapshotAt = barsPack?.data?.snapshot_generated_at || barsPack?.data?.as_of || null;
  const packOk = Boolean(barsPack?.data?.symbols);
  return jsonResp(
    {
      status: isPrivateBackendDown ? "UNAVAILABLE" : "DEGRADED",
      app_name: "QuantPilot AI",
      version: APP_VERSION,
      app_version: APP_VERSION,
      environment: isPrivateBackendDown ? "cloud_private_degraded" : "cloud_public_showcase",
      runtime_mode: "cloud",
      checked_at: snapshotAt,
      snapshot_generated_at: snapshotAt,
      offline_snapshot: true,
      quality_status: packOk ? "STALE" : "UNAVAILABLE",
      database_connected: false,
      stale_notice_zh: isPrivateBackendDown
        ? "云端后端计算引擎当前不可达，已降级为只读快照状态（未连接数据库）。"
        : "公开只读快照模式（非实时行情，未连接私有数据库）；个人密钥与云端自动执行需在私人工作台登录配置。",
      subsystems_v2: {
        auth: {
          status: "HEALTHY",
          label_zh: isPrivateBackendDown ? "私人工作台鉴权正常" : "公开只读边界",
          message: "零隐私泄露隔离已生效",
        },
        local_engine: {
          status: isPrivateBackendDown ? "DOWN" : packOk ? "DEGRADED" : "DOWN",
          label_zh: isPrivateBackendDown ? "云端引擎暂不可达" : "边缘只读快照计算",
          message: isPrivateBackendDown
            ? "后端服务正在唤醒或异常，请稍后重试"
            : packOk
              ? `快照时间 ${snapshotAt || "未知"} · KV 实测耗时 ${kvMs}ms`
              : "未检测到公开快照包",
        },
        data_feeds: {
          status: packOk ? "DEGRADED" : "DOWN",
          label_zh: "公开收盘快照 (EOD)",
          message: snapshotAt ? `最近快照时间：${snapshotAt}` : "尚未同步公开快照",
        },
        cloud_api: {
          status: isPrivateBackendDown ? "DOWN" : "HEALTHY",
          label_zh: "边缘网关 (Cloudflare)",
          message: isPrivateBackendDown ? "后端上游连接失败" : "Cloudflare Workers 静态与只读快照在线",
        },
        background_scan: {
          status: snapshotAt ? "HEALTHY" : "DEGRADED",
          label_zh: "云端定时管道",
          message: snapshotAt ? `最近快照生成于 ${snapshotAt}` : "等待首次云端管道运行",
        },
        daily_report_scheduler: {
          status: snapshotAt ? "HEALTHY" : "DEGRADED",
          label_zh: "每日 08:00 BJT 早报",
          message: "由云端 Cron 调度，无需本机常驻",
        },
        notification_channels: {
          status: "NOT_CONFIGURED",
          label_zh: "公开模式关闭",
          message: "邮件外发与回执仅限登录后的私有工作台",
        },
        broker_execution: {
          status: "LOCKED",
          label_zh: "实盘已关闭",
          message: "虚拟模拟研究专用，禁止真实下单",
        },
        database: {
          status: "NOT_CONNECTED",
          label_zh: isPrivateBackendDown ? "数据库未连接" : "公开模式不直连私有库",
          message: isPrivateBackendDown
            ? "后端暂不可达，无法访问 PostgreSQL"
            : "公开只读页面仅读取脱敏静态/KV快照",
        },
      },
      capabilities: caps,
      auth_context: {
        runtime_mode: "cloud",
        viewer_role: "public",
        access_tier: "PUBLIC_READ_ONLY",
        capabilities: caps,
      },
    },
    isPrivateBackendDown ? 503 : 200,
    {
      "cache-control": "no-store",
      "x-quantpilot-edge-fallback": isPrivateBackendDown ? "private-backend-down" : "edge-showcase-health",
      "x-quantpilot-data-stale": "true",
    },
  );
}

async function buildPublicReachabilityResponse(request, env) {
  const t0 = Date.now();
  const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
  const kvMs = Math.max(0, Date.now() - t0);
  const snapshotAt = barsPack?.data?.snapshot_generated_at || barsPack?.data?.as_of || new Date().toISOString();
  const packOk = Boolean(barsPack?.data?.symbols);
  return jsonResp(
    {
      status: packOk ? "DEGRADED" : "UNAVAILABLE",
      version: APP_VERSION,
      viewer_role: "public",
      checked_at: snapshotAt,
      snapshot_generated_at: snapshotAt,
      total_latency_ms: kvMs,
      stages: {
        api_process: {
          ok: true,
          label_zh: "边缘网关 (Cloudflare Workers)",
          latency_ms: 0,
          detail: "公开只读边缘网关运行正常",
        },
        database: {
          ok: false,
          label_zh: "云端私有数据库",
          latency_ms: null,
          detail: "公开模式不直连私有数据库，仅读取脱敏公开快照",
        },
        cache: {
          ok: packOk,
          label_zh: "公开快照库 (KV / Assets)",
          latency_ms: kvMs,
          detail: packOk
            ? `公开快照在线（数据时间 ${snapshotAt}）`
            : "公开快照暂不可用",
        },
      },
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

async function fetchEdgeLiveCryptoIntraday(norm, interval, fetchImpl = fetch) {
  if (!/^[A-Z0-9]{2,15}-USDT$/.test(norm)) return null;
  const iv = canonicalizeInterval(interval);
  if (iv !== "1h" && iv !== "4h") return null;
  const pair = norm.replace(/-/g, "");
  const sig = () =>
    typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
      ? AbortSignal.timeout(6000)
      : undefined;
  const nowMs = Date.now();
  const durMs = iv === "4h" ? 4 * 3600 * 1000 : 3600 * 1000;

  // 1. Binance Public Vision (1h / 4h, closed bars only: closeTime <= now)
  try {
    const r1 = await fetchImpl(
      `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(pair)}&interval=${iv}&limit=240`,
      { signal: sig() },
    );
    if (r1.ok) {
      const rows = await r1.json();
      if (Array.isArray(rows)) {
        const bars = [];
        for (const r of rows) {
          const openMs = Number(r[0]);
          const closeMs = Number(r[6] || openMs + durMs);
          if (closeMs > nowMs) continue; // strictly closed bars only
          const c = Number(r[4]);
          if (Number.isFinite(openMs) && Number.isFinite(c) && c > 0) {
            bars.push([new Date(openMs).toISOString().slice(0, 19) + "Z", Number(r[1]), Number(r[2]), Number(r[3]), c, Number(r[5] ?? 0)]);
          }
        }
        if (bars.length >= 10) return { bars, source: "binance_public_intraday", interval: iv };
      }
    }
  } catch {}

  // 2. OKX Public Candles (1H / 4H, confirm === "1" closed bars only)
  try {
    const okxBar = iv === "4h" ? "4H" : "1H";
    const r2 = await fetchImpl(
      `https://www.okx.com/api/v5/market/candles?instId=${encodeURIComponent(norm)}&bar=${okxBar}&limit=200`,
      { signal: sig() },
    );
    if (r2.ok) {
      const payload = await r2.json();
      if (Array.isArray(payload?.data)) {
        const bars = [];
        for (const r of payload.data) {
          if (String(r[8] || "1") !== "1") continue;
          const openMs = Number(r[0]);
          const c = Number(r[4]);
          if (Number.isFinite(openMs) && Number.isFinite(c) && c > 0) {
            bars.push([new Date(openMs).toISOString().slice(0, 19) + "Z", Number(r[1]), Number(r[2]), Number(r[3]), c, Number(r[5] ?? 0)]);
          }
        }
        bars.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
        if (bars.length >= 10) return { bars, source: "okx_public_intraday", interval: iv };
      }
    }
  } catch {}

  return null;
}

function toYahooSymbol(norm) {
  if (!norm) return "";
  if (norm.endsWith(".SH")) return norm.replace(/\.SH$/, ".SS");
  if (!norm.includes(".") && !norm.includes("-")) return norm;
  if (/^[A-Z]+\.[A-Z]$/.test(norm)) return norm.replace(".", "-");
  return norm;
}

function aggregate1hTo4hBars(hourlyRows) {
  if (!Array.isArray(hourlyRows) || hourlyRows.length < 4) return [];
  const buckets = new Map();
  for (const row of hourlyRows) {
    const ts = String(row[0] || "");
    const day = ts.slice(0, 10);
    const hour = Number(ts.slice(11, 13));
    if (!day || !Number.isFinite(hour)) continue;
    const bucketIdx = Math.floor(hour / 4);
    const key = `${day}#${bucketIdx}`;
    const cur = buckets.get(key);
    if (!cur) {
      buckets.set(key, [ts, Number(row[1]), Number(row[2]), Number(row[3]), Number(row[4]), Number(row[5] ?? 0)]);
    } else {
      cur[2] = Math.max(cur[2], Number(row[2]));
      cur[3] = Math.min(cur[3], Number(row[3]));
      cur[4] = Number(row[4]);
      cur[5] = Math.round((cur[5] + Number(row[5] ?? 0)) * 100) / 100;
    }
  }
  return Array.from(buckets.values()).sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
}

async function fetchEdgeLiveEquityIntraday(norm, interval, fetchImpl = fetch) {
  const iv = canonicalizeInterval(interval);
  if (iv !== "1h" && iv !== "4h") return null;
  if (!norm || norm.endsWith("-USDT") || norm.endsWith("-USD")) return null;
  const yahooSym = toYahooSymbol(norm);
  if (!yahooSym) return null;
  const sig = () =>
    typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
      ? AbortSignal.timeout(5000)
      : undefined;
  const nowMs = Date.now();
  const hosts = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"];

  for (const host of hosts) {
    try {
      const resp = await fetchImpl(
        `https://${host}/v8/finance/chart/${encodeURIComponent(yahooSym)}?range=60d&interval=60m&includePrePost=false`,
        {
          headers: {
            accept: "application/json",
            "user-agent": "Mozilla/5.0 (compatible; QuantPilotAI/4.6)",
          },
          signal: sig(),
        },
      );
      if (!resp.ok) continue;
      const payload = await resp.json();
      const result = payload?.chart?.result?.[0];
      const timestamps = Array.isArray(result?.timestamp) ? result.timestamp : [];
      const quote = result?.indicators?.quote?.[0];
      if (!timestamps.length || !quote) continue;
      const opens = Array.isArray(quote.open) ? quote.open : [];
      const highs = Array.isArray(quote.high) ? quote.high : [];
      const lows = Array.isArray(quote.low) ? quote.low : [];
      const closes = Array.isArray(quote.close) ? quote.close : [];
      const volumes = Array.isArray(quote.volume) ? quote.volume : [];

      const hourly = [];
      for (let i = 0; i < timestamps.length; i++) {
        const tsSec = Number(timestamps[i]);
        const c = Number(closes[i]);
        if (!Number.isFinite(tsSec) || !Number.isFinite(c) || c <= 0) continue;
        // Strictly closed 60m bars only (bar end <= now)
        if ((tsSec + 3600) * 1000 > nowMs) continue;
        const o = Number.isFinite(Number(opens[i])) && Number(opens[i]) > 0 ? Number(opens[i]) : c;
        const h = Number.isFinite(Number(highs[i])) && Number(highs[i]) > 0 ? Number(highs[i]) : Math.max(o, c);
        const l = Number.isFinite(Number(lows[i])) && Number(lows[i]) > 0 ? Number(lows[i]) : Math.min(o, c);
        const v = Number.isFinite(Number(volumes[i])) && Number(volumes[i]) >= 0 ? Number(volumes[i]) : 0;
        hourly.push([new Date(tsSec * 1000).toISOString().slice(0, 19) + "Z", o, h, l, c, v]);
      }
      if (hourly.length < 10) continue;
      if (iv === "1h") {
        return { bars: hourly, source: "yahoo_public_intraday", interval: "1h" };
      }
      const bars4h = aggregate1hTo4hBars(hourly);
      if (bars4h.length >= 6) {
        return { bars: bars4h, source: "yahoo_public_intraday_4h", interval: "4h" };
      }
    } catch {}
  }
  return null;
}

async function resolveShowcaseIntradayBars(request, env, norm, interval, fetchImpl = fetch) {
  const iv = canonicalizeInterval(interval);
  if (!isIntradayInterval(iv)) return null;
  if (/^[A-Z0-9]{2,15}-USDT$/.test(norm)) {
    const live = await fetchEdgeLiveCryptoIntraday(norm, iv, fetchImpl);
    if (live?.bars?.length) return live;
  }
  const intraPack = await loadJsonPack(request, env, SHOWCASE_KEYS.barsIntraday);
  const symEntry = intraPack?.data?.symbols?.[norm]?.[iv];
  if (symEntry?.bars?.length) {
    return {
      bars: symEntry.bars,
      source: symEntry.source || intraPack.source || "showcase_intraday_db",
      interval: iv,
      updated_at: symEntry.updated_at || intraPack?.data?.snapshot_generated_at || null,
    };
  }
  if (!/^[A-Z0-9]{2,15}-USDT$/.test(norm)) {
    const liveEquity = await fetchEdgeLiveEquityIntraday(norm, iv, fetchImpl);
    if (liveEquity?.bars?.length) return liveEquity;
  }
  return null;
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
  if (
    !rawSym &&
    method === "POST" &&
    (pathStr === "backtest/run" ||
      pathStr === "backtest/walk-forward" ||
      pathStr === "backtest/param-heatmap" ||
      pathStr === "backtest/monte-carlo")
  ) {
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
      `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(pair)}&interval=1d&limit=750`,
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

  // 1. Settings health / reachability / data source catalog (QPR-005: strictly real timestamps & measured latency)
  if (pathStr === "settings/health") return buildPublicHealthResponse(request, env, false);
  if (pathStr === "settings/reachability") return buildPublicReachabilityResponse(request, env);
  if (pathStr === "market/status") {
    const t0 = Date.now();
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const kvMs = Math.max(0, Date.now() - t0);
    const snapAt = barsPack?.data?.snapshot_generated_at || barsPack?.data?.as_of || null;
    const ok = Boolean(barsPack?.data?.symbols);
    return jsonResp(
      [
        {
          source: "showcase_eod_db",
          status: ok ? "HEALTHY" : "DOWN",
          latency_ms: kvMs,
          error_count: ok ? 0 : 1,
          last_sync: snapAt,
          current_state: ok ? "HEALTHY" : "DOWN",
          message_zh: ok ? `公开收盘快照在线（数据时间 ${snapAt || "未知"}）` : "公开收盘快照暂不可用",
        },
        {
          source: "binance_okx_public",
          status: "READY",
          latency_ms: null,
          error_count: 0,
          last_sync: null,
          current_state: "READY",
          message_zh: "加密 1h/4h/日线支持免密钥公共行情",
        },
      ],
      200,
      edgeHeaders("edge-showcase-health"),
    );
  }
  if (pathStr === "market/providers" || pathStr === "market/providers/catalog") {
    const t0 = Date.now();
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const kvMs = Math.max(0, Date.now() - t0);
    const snapAt = barsPack?.data?.snapshot_generated_at || barsPack?.data?.as_of || null;
    const ok = Boolean(barsPack?.data?.symbols);
    return jsonResp(
      {
        providers: [
          {
            id: "showcase_eod_db",
            name: "公开收盘快照库 (EOD)",
            tier: "ZERO_KEY",
            configured: ok,
            markets: ["US", "HK", "CN", "CRYPTO"],
            capabilities: ["日/周/月线", "选股因子", "因果回测"],
            origin: "Cloudflare Edge KV",
            description: "由云端管道定时刷新，公开访问免登录。",
            runtime_status: ok ? "HEALTHY" : "DOWN",
            latency_ms: kvMs,
            error_count: ok ? 0 : 1,
            last_sync: snapAt,
            in_cooldown: false,
            cooldown_remaining_s: 0,
            cooldown_reason: null,
          },
          {
            id: "binance_public_cors",
            name: "Binance / OKX 公共加密行情 (免 Key)",
            tier: "ZERO_KEY",
            configured: true,
            markets: ["CRYPTO"],
            capabilities: ["1h/4h/日线 闭合K线"],
            origin: "Binance / OKX Public",
            description: "加密币对支持真实 1 小时、4 小时与日线拉取。",
            runtime_status: "READY",
            latency_ms: null,
            error_count: 0,
            last_sync: null,
            in_cooldown: false,
            cooldown_remaining_s: 0,
            cooldown_reason: null,
          },
          {
            id: "twelvedata",
            name: "Twelve Data (支持在设置页配置免费 Key)",
            tier: "OPTIONAL_KEY",
            configured: false,
            markets: ["US", "HK", "CN", "CRYPTO"],
            capabilities: ["1h/4h/日线", "全球多市场"],
            origin: "服务端加密库 / 访客会话",
            description: "登录后可加密保存在云端供定时任务使用。",
            runtime_status: "OPTIONAL_UNCONFIGURED",
            latency_ms: null,
            error_count: 0,
            last_sync: null,
            in_cooldown: false,
            cooldown_remaining_s: 0,
            cooldown_reason: null,
          },
        ],
        fallback_chains: {
          US: ["showcase_eod_db", "twelvedata"],
          HK: ["showcase_eod_db", "twelvedata"],
          CN: ["showcase_eod_db", "twelvedata"],
          CRYPTO: ["binance_public_cors", "showcase_eod_db"],
        },
        resilience: { coalesced_hits: 0, cooldown_skips: 0, swr_refreshes: 0, inflight_keys: 0, failure_threshold: 3, cooldown_seconds: 60, providers: {} },
        as_of: snapAt,
      },
      200,
      edgeHeaders("edge-showcase-health"),
    );
  }

  await ensureEdgeLiveCryptoInPack(request, env, pathStr, method, fetchImpl);

  // 2a. Global Symbol Search (`GET /api/search?q=...` & `/api/securities/search`)
  if (pathStr === "search" || pathStr === "securities/search") {
    const qRaw = String(sp.get("q") || "").trim();
    const marketFilter = String(sp.get("market") || "").trim().toUpperCase();
    const limit = Math.max(1, Math.min(50, Math.round(Number(sp.get("limit") || 20))));
    const [barsPack, scrPack, quotesPack, catPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
      loadJsonPack(request, env, SHOWCASE_KEYS.quotes),
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
    ]);

    const KNOWN_ETF = new Set([
      "SOXL", "TQQQ", "SQQQ", "SPY", "QQQ", "VOO", "DIA", "IWM", "SMH", "SGOV", "GLD", "TLT",
      "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "XLY", "XLB", "XLC", "XLRE",
      "2800.HK", "3033.HK", "510300.SH", "512480.SH", "515030.SH", "512880.SH", "512010.SH",
    ]);
    const ALIAS_MAP = {
      AAPL: "苹果 Apple",
      NVDA: "英伟达 NVIDIA GPU AI芯片",
      MSFT: "微软 Microsoft",
      AMZN: "亚马逊 Amazon",
      GOOGL: "谷歌 Alphabet Google",
      META: "脸书 Meta",
      TSLA: "特斯拉 Tesla",
      AMD: "超威半导体 AMD",
      AVGO: "博通 Broadcom",
      TSM: "台积电 TSMC",
      SOXL: "三倍做多半导体 ETF Semiconductor",
      SPY: "标普500 ETF S&P 500",
      QQQ: "纳斯达克100 ETF Nasdaq",
      "0700.HK": "腾讯控股 Tencent",
      "9988.HK": "阿里巴巴 Alibaba",
      "3690.HK": "美团 Meituan",
      "1810.HK": "小米集团 Xiaomi",
      "600519.SH": "贵州茅台 Moutai",
      "300750.SZ": "宁德时代 CATL",
      "BTC-USDT": "比特币 Bitcoin BTC",
      "ETH-USDT": "以太坊 Ethereum ETH",
      "SOL-USDT": "索拉纳 Solana SOL",
    };

    const normMarketCode = (rawMkt, sym) => {
      const s = String(sym || "").toUpperCase();
      if (s.endsWith("-USDT") || s.endsWith("-USD") || s.endsWith("USDT")) return "CRYPTO";
      if (s.endsWith(".HK") || s === "^HSI") return "HK";
      if (s.endsWith(".SH") || s.endsWith(".SZ") || s.endsWith(".SS") || s.endsWith(".BJ")) return "CN";
      const m = String(rawMkt || "").trim().toUpperCase();
      if (m.startsWith("HK")) return "HK";
      if (m.startsWith("CN") || m.startsWith("A_SHARE")) return "CN";
      if (m.startsWith("CRYPTO")) return "CRYPTO";
      return "US";
    };
    const marketLabelZh = (code) =>
      code === "HK" ? "港股" : code === "CN" ? "A 股" : code === "CRYPTO" ? "加密" : "美股";
    const inferInstrumentType = (sym, code) => {
      if (sym.startsWith("^")) return "INDEX";
      if (code === "CRYPTO") return "CRYPTO";
      if (KNOWN_ETF.has(sym)) return "ETF";
      return "EQUITY";
    };

    const bySym = new Map();
    const upsert = (rawSym, patch = {}) => {
      const sym = normalizeShowcaseSymbol(rawSym);
      if (!sym) return;
      const cur = bySym.get(sym) || {
        symbol: sym,
        canonical_symbol: sym,
        name: sym,
        market: normMarketCode(patch.market, sym),
        currency: inferSymbolMeta(sym).currency,
        sector: "",
        industry: "",
      };
      const nextName = String(patch.name || patch.name_zh || "").trim();
      if (nextName && (cur.name === sym || nextName.length > cur.name.length)) cur.name = nextName;
      if (patch.sector && !cur.sector) cur.sector = String(patch.sector).trim();
      if (patch.industry && !cur.industry) cur.industry = String(patch.industry).trim();
      if (patch.currency) cur.currency = String(patch.currency).trim();
      cur.market = normMarketCode(patch.market || cur.market, sym);
      bySym.set(sym, cur);
    };

    for (const [sym, entry] of Object.entries(barsPack?.data?.symbols || {})) {
      upsert(sym, entry || {});
    }
    for (const [sym, qObj] of Object.entries(quotesPack?.data?.quotes || {})) {
      upsert(sym, qObj || {});
    }
    for (const poolObj of Object.values(scrPack?.data?.pools || {})) {
      const rows = poolObj?.all_items || poolObj?.items || [];
      for (const row of rows) {
        upsert(row?.canonical_symbol || row?.symbol, row || {});
      }
    }
    for (const grp of catPack?.data?.engine_universes?.watchlist_groups || []) {
      for (const sym of grp?.symbols || []) upsert(sym, {});
    }

    const qLower = qRaw.toLowerCase();
    const qUpper = qRaw.toUpperCase();
    const scored = [];
    for (const item of bySym.values()) {
      if (marketFilter && item.market !== marketFilter) continue;
      const alias = ALIAS_MAP[item.symbol] || "";
      const haystack = `${item.symbol} ${item.canonical_symbol} ${item.name} ${item.sector} ${item.industry} ${item.market} ${marketLabelZh(item.market)} ${alias}`.toLowerCase();
      let rank = 0;
      if (!qLower) {
        rank = 1;
      } else if (item.symbol === qUpper || item.canonical_symbol === qUpper) {
        rank = 100;
      } else if (item.symbol.startsWith(qUpper) || item.canonical_symbol.startsWith(qUpper)) {
        rank = 80;
      } else if (item.name.toLowerCase().includes(qLower) || alias.toLowerCase().includes(qLower)) {
        rank = 60;
      } else if (haystack.includes(qLower)) {
        rank = 40;
      }
      if (rank > 0) {
        scored.push({
          rank,
          item: {
            symbol: item.symbol,
            canonical_symbol: item.canonical_symbol,
            name: item.name,
            market: item.market,
            market_label_zh: marketLabelZh(item.market),
            currency: item.currency,
            instrument_type: inferInstrumentType(item.symbol, item.market),
            sector: item.sector || null,
            industry: item.industry || null,
            support_status: "supported",
            supported: true,
          },
        });
      }
    }
    scored.sort((a, b) => b.rank - a.rank || (a.item.symbol < b.item.symbol ? -1 : 1));
    const items = scored.slice(0, limit).map((x) => x.item);
    return jsonResp(
      {
        query: qRaw,
        total: scored.length,
        items,
        partial: false,
        warnings: [],
      },
      200,
      edgeHeaders("edge-showcase-search"),
    );
  }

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
      const customSyms = Array.isArray(body?.symbols)
        ? body.symbols.map((s) => normalizeShowcaseSymbol(String(s || ""))).filter(Boolean)
        : [];
      if (rawPool.toLowerCase().startsWith("watchlist") || customSyms.length > 0) {
        const wantSet = new Set(customSyms);
        const bySym = new Map();
        for (const pObj of Object.values(pack.data.pools)) {
          const rows = pObj?.all_items || pObj?.items || [];
          for (const row of rows) {
            const key = normalizeShowcaseSymbol(row?.canonical_symbol || row?.symbol || "");
            if (key && !bySym.has(key)) bySym.set(key, row);
          }
        }
        const matched = customSyms.length > 0
          ? customSyms.map((s) => bySym.get(s)).filter(Boolean)
          : [];
        const baseMeta = pack.data.pools.US || {};
        return jsonResp(
          tagStaleSnapshot({
            ...baseMeta,
            pool: rawPool,
            pool_label_zh: "本地自选股",
            total_universe: customSyms.length,
            total_scanned: customSyms.length,
            total_matched: matched.length,
            matched_count: matched.length,
            items: matched,
            all_items: matched,
          }),
          200,
          edgeHeaders(pack.source),
        );
      }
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
    const reqInt = canonicalizeInterval(sp.get("interval") || "1d");
    const period = sp.get("period") || "1y";
    if (isIntradayInterval(reqInt)) {
      const intra = await resolveShowcaseIntradayBars(request, env, norm, reqInt, fetchImpl);
      if (intra?.bars?.length) {
        const unpacked = unpackBars(intra.bars, period, reqInt, { sourceInterval: reqInt });
        if (unpacked.length) {
          return jsonResp(unpacked, 200, edgeHeaders(intra.source || "edge-intraday"));
        }
      }
      // Strictly NEVER substitute daily bars for intraday requests; return clean HTTP 200 empty structure
      return jsonResp(
        {
          symbol: norm || rawSym,
          interval: reqInt,
          requested_interval: reqInt,
          actual_interval: null,
          bars: [],
          count: 0,
          available: false,
          code: "INTERVAL_UNAVAILABLE",
          degraded_reason: "当前标的小时级行情暂不可用（系统严禁以日线冒充小时线），请切换日线查看",
        },
        200,
        { "cache-control": "no-store", "x-quantpilot-edge-fallback": "interval-unavailable" },
      );
    }
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = pack?.data?.symbols?.[rawSym.toUpperCase()] || pack?.data?.symbols?.[norm];
    if (entry?.bars) {
      const bars = unpackBars(entry.bars, period, reqInt, { sourceInterval: "1d" });
      return jsonResp(bars, 200, edgeHeaders(pack.source));
    }
    return notPreloadedSymbolResp(norm || rawSym);
  }

  // 4. K-Line Trend Analysis, Radar & Alerts (strict multi-timeframe: QPR-002)
  if (pathStr.startsWith("trend/analyze/")) {
    const rawSym = decodeURIComponent(pathStr.slice("trend/analyze/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const reqInt = canonicalizeInterval(sp.get("interval") || "1d");
    const pack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = pack?.data?.symbols?.[rawSym.toUpperCase()] || pack?.data?.symbols?.[norm];
    let intradayRes = null;
    if (isIntradayInterval(reqInt)) {
      intradayRes = await resolveShowcaseIntradayBars(request, env, norm, reqInt, fetchImpl);
      if (!intradayRes?.bars?.length) {
        return intervalUnavailableResp(norm || rawSym, reqInt);
      }
    }
    if (entry?.bars || intradayRes?.bars?.length) {
      const baseEntry = entry || inferSymbolMeta(norm);
      const res = computeShowcaseTrendAnalysis(baseEntry, entry?.bars || [], {
        interval: reqInt,
        period: sp.get("period") || (isIntradayInterval(reqInt) ? "3mo" : "1y"),
        preset: sp.get("preset") || "practical",
        ma_trend_filter: sp.get("ma_trend_filter") === "true",
        allow_short: sp.get("allow_short") === "true",
        cutoff_index: sp.get("cutoff_index"),
        reveal_outcome: sp.get("reveal_outcome") === "true",
        live_byok: Boolean(entry?.live_edge_crypto || intradayRes?.source?.includes("public_intraday")),
        source_override: intradayRes?.source || (entry?.live_edge_crypto ? entry.source : undefined),
        intraday_bars: intradayRes?.bars || null,
      });
      if (res?.available === false && res?.error_code === "INTERVAL_UNAVAILABLE") {
        return intervalUnavailableResp(norm || rawSym, reqInt, res.reason_zh);
      }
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
  if (pathStr === "backtest/param-heatmap" && method === "POST") {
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
    const result = runShowcaseParamHeatmap(entry, entry.bars, benchEntry?.bars, body, catPack?.data?.strategies || []);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "backtest/monte-carlo" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const hasTrades = Array.isArray(body?.trades) && body.trades.length > 0;
    const norm = normalizeShowcaseSymbol(body.symbol || "NVDA");
    const [barsPack, catPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.catalog),
    ]);
    const entry = barsPack?.data?.symbols?.[norm] || null;
    if (!hasTrades && !entry?.bars) return notPreloadedSymbolResp(norm);
    const meta = entry ? inferSymbolMeta(norm, entry) : null;
    const benchSym = meta?.market === "hk_equity" ? "2800.HK" : meta?.market === "a_share" ? "510300.SH" : meta?.market === "crypto" ? "BTC-USDT" : "SPY";
    const benchEntry = barsPack?.data?.symbols?.[benchSym];
    const result = runShowcaseMonteCarlo(entry, entry?.bars || [], benchEntry?.bars, body, catPack?.data?.strategies || []);
    return jsonResp(result, 200, edgeHeaders("edge-showcase-compute"));
  }
  if ((pathStr === "engine/backtest/portfolio" || pathStr === "engine/portfolio/backtest") && method === "POST") {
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

  // 6b. Quality-gated 5Y Probability endpoints (QPR-012: never 503-crash, never emit unvalidated probabilities)
  if (pathStr === "predictions/radar" || pathStr === "predictions/ablation" || pathStr.startsWith("predictions/")) {
    const sym = pathStr.startsWith("predictions/") && !["predictions/radar", "predictions/ablation"].includes(pathStr)
      ? normalizeShowcaseSymbol(decodeURIComponent(pathStr.slice("predictions/".length)))
      : "NVDA";
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const snapAt = barsPack?.data?.snapshot_generated_at || barsPack?.data?.generated_at || barsPack?.data?.as_of || null;
    const gate = {
      status: "INSUFFICIENT_OOS",
      passed: false,
      label_zh: "未通过样本外门槛 · 已隐藏方向概率",
      reason_zh: "公开只读边缘环境未运行完整 5 年滚动训练与校准，按质量门槛要求不输出方向概率外推。",
      allow_point_extrapolation: false,
    };
    if (pathStr === "predictions/radar") {
      return jsonResp(
        { available: false, items: [], quality_gate: gate, generated_at: snapAt, formal_signal_eligible: false },
        200,
        edgeHeaders("edge-showcase-compute"),
      );
    }
    if (pathStr === "predictions/ablation") {
      return jsonResp(
        { available: false, decisions: [], quality_gate: gate, generated_at: snapAt },
        200,
        edgeHeaders("edge-showcase-compute"),
      );
    }
    return jsonResp(
      {
        available: false,
        symbol: sym,
        quality_gate: gate,
        formal_signal_eligible: false,
        prediction: null,
        spacetime_15d: null,
        oos_scorecard: null,
        feature_importance: [],
        reason: gate.reason_zh,
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }

  // 7. Theme Rotation, News, Macro, Anomaly Radar, Regime, Guards, S/R, Patterns, Arena & Diagnostics
  if (pathStr === "intelligence/themes/rotation" || pathStr === "intelligence/rotation") {
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    if (barsPack?.data?.symbols) {
      return jsonResp(
        computeEdgeThemeRotation(barsPack.data, {
          horizon: sp.get("horizon") || sp.get("window") || "5d",
          include_sectors: sp.get("include_sectors") !== "false",
          symbols: sp.get("symbols") || undefined,
        }),
        200,
        edgeHeaders("edge-showcase-compute"),
      );
    }
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.theme_rotation) return jsonResp(cat.data.theme_rotation, 200, edgeHeaders(cat.source));
    return jsonResp(computeEdgeThemeRotation(null, { horizon: sp.get("horizon") || sp.get("window") || "5d" }), 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "intelligence/data-catalog") {
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    return jsonResp(buildEdgeDataSourceCatalog(barsPack?.data), 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "intelligence/news" || pathStr === "news/feed") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    if (cat?.data?.news_all) return jsonResp(cat.data.news_all, 200, edgeHeaders(cat.source));
    return jsonResp({ items: [], count: 0, as_of: new Date().toISOString() }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "intelligence/anomaly-radar" || pathStr === "intelligence/anomalies") {
    return jsonResp({ items: [], count: 0, as_of: new Date().toISOString() }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "reports/daily") {
    const briefPack = await loadJsonPack(request, env, SNAPSHOT_MAP["reports/daily/latest"]);
    const latest = briefPack?.data || null;
    const dateStr = latest?.date || latest?.date_bjt || new Date().toISOString().slice(0, 10);
    const items = latest
      ? [
          {
            id: latest.id || 1,
            date: dateStr,
            date_bjt: dateStr,
            generated_at: latest.generated_at || latest.snapshot_generated_at || new Date().toISOString(),
            l1_count: latest.l1_count ?? latest.counts?.l1 ?? 0,
            l2_count: latest.l2_count ?? latest.counts?.l2 ?? 0,
            l3_count: latest.l3_count ?? latest.counts?.l3 ?? 0,
            headline: latest.report?.three_minute_conclusion?.headline || latest.subject || "多市场每日研究简报",
            report: latest.report || latest,
          },
        ]
      : [];
    return jsonResp({ total: items.length, items, limit: 20, offset: 0 }, 200, edgeHeaders(briefPack?.source || "edge-showcase-compute"));
  }
  if (pathStr === "signals/daily-brief") {
    const briefPack = await loadJsonPack(request, env, SNAPSHOT_MAP["reports/daily/latest"]);
    if (briefPack?.data) return jsonResp(tagStaleSnapshot(briefPack.data), 200, edgeHeaders(briefPack.source));
    return jsonResp({ date: new Date().toISOString().slice(0, 10), l1_count: 0, l2_count: 0, l3_count: 0, markdown: "" }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "market/regime") {
    const ovPack = await loadJsonPack(request, env, SNAPSHOT_MAP["market/overview"]);
    const ov = ovPack?.data || {};
    const vix = typeof ov.vix_level === "number" ? ov.vix_level : null;
    const snapAt = ov.snapshot_generated_at || ov.updated_at || new Date().toISOString();
    const regimeLevel = vix != null ? (vix >= 28 ? "STRESS" : vix >= 20 ? "ELEVATED" : "CALM") : "NEUTRAL";
    return jsonResp(
      {
        vix_regime: {
          available: vix != null,
          vix_level: vix,
          regime: regimeLevel,
          label_zh: vix != null ? (vix >= 28 ? "高波动警戒" : vix >= 20 ? "波动偏升" : "波动温和") : "公开收盘快照",
          summary_zh: vix != null ? `参考 VIX 指数 ${vix.toFixed(2)}（收盘快照口径）` : "当前以公开收盘快照评估市场环境",
          updated_at: snapAt,
        },
        cross_market_liquidity: {
          available: false,
          degraded: true,
          stress_level: "calm",
          stress_count: 0,
          stress_flags: [],
          credit_stress: false,
          dxy_tightening: false,
          carry_unwind: false,
          hyg_ief_ratio: null,
          hyg_ief_1d_pct: null,
          hyg_ief_5d_pct: null,
          dxy_spot: null,
          dxy_1d_pct: null,
          dxy_5d_pct: null,
          usdjpy_spot: null,
          usdjpy_1d_pct: null,
          usdjpy_5d_pct: null,
          badge_zh: "收盘快照模式",
          summary_zh: "公开访问展示核心市场收盘快照，跨市场实时流动性需云端后端开启。",
          updated_at: snapAt,
        },
        defensive_flight: {
          available: false,
          is_alert: false,
          flight_score: null,
          def_mean_pct: null,
          off_mean_pct: null,
          source_mode: "showcase_eod",
          session_code: "CLOSED",
          summary_zh: "未检测到异常防御轮动告警。",
        },
        macro_calendar: {
          available: true,
          degraded: false,
          blackout_active: false,
          upcoming_warning: false,
          blackout_events: [],
          upcoming_events: [],
          next_event: null,
          events: [],
          banner_zh: "当前无高影响宏观事件黑窗",
          evaluated_at: snapAt,
        },
        risk_lock: { locked: false, reason_zh: null, level: "NONE" },
        updated_at: snapAt,
      },
      200,
      edgeHeaders(ovPack?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("market/guards/")) {
    const rawSym = decodeURIComponent(pathStr.slice("market/guards/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = barsPack?.data?.symbols?.[norm];
    if (entry?.bars) {
      return jsonResp(computeEdgeSymbolGuards(entry, entry.bars), 200, edgeHeaders("edge-showcase-compute"));
    }
    return jsonResp(
      {
        symbol: norm || rawSym,
        market: inferSymbolMeta(norm || rawSym).market,
        crash_halt: { halted: false, severity: "NORMAL", label_zh: "暂无急跌保护告警", reason_zh: "该标的未在预置日线包中" },
        split_guard: null,
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("market/sr-anchors/")) {
    const rawSym = decodeURIComponent(pathStr.slice("market/sr-anchors/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const [barsPack, quotesPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.quotes),
    ]);
    const entry = barsPack?.data?.symbols?.[norm];
    const quote = quotesPack?.data?.quotes?.[norm] || null;
    if (entry?.bars) {
      return jsonResp(computeEdgeSrAnchors(entry, entry.bars, quote), 200, edgeHeaders("edge-showcase-compute"));
    }
    return jsonResp(
      { available: false, symbol: norm || rawSym, market: inferSymbolMeta(norm || rawSym).market, trading_date: new Date().toISOString().slice(0, 10), reason: "该标的未在公开预置日线库中" },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/patterns") {
    return jsonResp(EDGE_PATTERN_CATALOG, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/patterns/scan" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const [barsPack, scrPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
    ]);
    return jsonResp(
      computeEdgePatternScan(barsPack?.data, scrPack?.data, body),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/signals/catalog") {
    return jsonResp(getEdgeSignalsCatalogPayload(), 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/signals/scan" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const [barsPack, scrPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
    ]);
    return jsonResp(
      computeEdgeSignalScan(barsPack?.data, scrPack?.data, body),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/signals/backtest" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const [barsPack, scrPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
    ]);
    return jsonResp(
      computeEdgeSignalBacktest(barsPack?.data, scrPack?.data, body),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("orderflow/")) {
    const rawSym = decodeURIComponent(pathStr.slice("orderflow/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const reqInt = (sp.get("interval") || "1d").trim().toLowerCase();
    const wantsIntraday = reqInt === "60m" || reqInt === "1h";
    const [barsPack, intraPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      wantsIntraday ? loadJsonPack(request, env, SHOWCASE_KEYS.barsIntraday) : Promise.resolve(null),
    ]);
    const entry = barsPack?.data?.symbols?.[norm] || null;
    const intraEntry = intraPack?.data?.symbols?.[norm] || null;
    const intraBars = intraEntry?.intervals?.["1h"] || intraEntry?.intervals?.["60m"] || intraEntry?.bars || null;
    return jsonResp(
      computeEdgeOrderflowAnalysis(entry, entry?.bars || [], {
        symbol: norm || rawSym,
        interval: reqInt,
        lookback: Number(sp.get("lookback") || (wantsIntraday ? 180 : 120)),
        anchor: sp.get("anchor") || "session",
        intradayBars: intraBars,
      }),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("market/options/")) {
    const rawSym = decodeURIComponent(pathStr.slice("market/options/".length));
    const norm = normalizeShowcaseSymbol(rawSym);
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    const entry = barsPack?.data?.symbols?.[norm] || null;
    return jsonResp(buildEdgeOptionsFallback(norm || rawSym, entry), 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/factors/catalog") {
    return jsonResp(getEdgeFactorsCatalogPayload(), 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/factors/evaluate" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    const [barsPack, scrPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SHOWCASE_KEYS.screener),
    ]);
    return jsonResp(
      computeEdgeFactorsEvaluate(barsPack?.data, scrPack?.data, body),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/factors/studies") {
    return jsonResp({ count: 0, items: [] }, 200, edgeHeaders("edge-showcase-compute"));
  }
  if (pathStr === "engine/research/trials") {
    return jsonResp(
      { count: 0, total_parameter_trials: 0, polluted_count: 0, failed_or_cancelled_count: 0, items: [] },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/autopilot/daily-brief") {
    const [barsPack, briefPack, apPack, fsPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SNAPSHOT_MAP["reports/daily/latest"]),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/formal-signals"]),
    ]);
    return jsonResp(
      computeEdgeShadowDailyBrief(barsPack?.data, briefPack?.data, apPack?.data, fsPack?.data),
      200,
      edgeHeaders(briefPack?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "signals/weekly-digest") {
    const [barsPack, apPack, ovPack, fsPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]),
      loadJsonPack(request, env, SNAPSHOT_MAP["market/overview"]),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/formal-signals"]),
    ]);
    return jsonResp(
      computeEdgeWeeklyDigest(barsPack?.data, apPack?.data, ovPack?.data, fsPack?.data, sp.get("base_currency") || "CNY"),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/autopilot/monitor-feed") {
    const [barsPack, apPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]),
    ]);
    return jsonResp(
      computeEdgeMonitorFeed(barsPack?.data, apPack?.data, {
        level: sp.get("level") || "ALL",
        include_anomalies: sp.get("include_anomalies") !== "false",
      }),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "signals/calibration") {
    const [barsPack, fsPack] = await Promise.all([
      loadJsonPack(request, env, SHOWCASE_KEYS.bars),
      loadJsonPack(request, env, SNAPSHOT_MAP["engine/formal-signals"]),
    ]);
    return jsonResp(
      computeEdgeSignalCalibration(barsPack?.data, fsPack?.data, {
        days: sp.get("days") ? Number(sp.get("days")) : 180,
        symbol: sp.get("symbol") || undefined,
        source: sp.get("source") || undefined,
        signal_type: sp.get("signal_type") || undefined,
        min_resolved: sp.get("min_resolved") ? Number(sp.get("min_resolved")) : 20,
      }),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/deployments") {
    const apPack = await loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]);
    return jsonResp(
      computeEdgeDeploymentsList(apPack?.data, {
        include_archived: sp.get("include_archived") === "true",
        status: sp.get("status") || undefined,
      }),
      200,
      edgeHeaders(apPack?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/deployments/deviation-audit") {
    const apPack = await loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]);
    return jsonResp(
      computeEdgeDeviationAudit(apPack?.data),
      200,
      edgeHeaders(apPack?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "trading/onchain/assets" && (method === "GET" || method === "HEAD")) {
    return jsonResp(
      listEdgeOnchainAssets({
        chain: sp.get("chain") || undefined,
        symbol: sp.get("symbol") || undefined,
        whitelisted_only: sp.get("whitelisted_only") === "true",
      }),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "trading/onchain/pretrade-check" && method === "POST") {
    const body = await request.json().catch(() => ({}));
    return jsonResp(
      evaluateEdgeDexPretradeRisk(body),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/portfolio/templates") {
    const cat = await loadJsonPack(request, env, SHOWCASE_KEYS.catalog);
    const list = Array.isArray(cat?.data?.strategies) ? cat.data.strategies.slice(0, 6) : [];
    const items = list.map((s, idx) => ({
      template_id: String(s.id || `tpl_${idx + 1}`),
      name_zh: String(s.name_zh || s.name || s.id),
      market: "US",
      family_zh: String(s.category || "趋势/动量"),
      summary_zh: String(s.description_zh || s.description || "经典规则策略模板"),
      universe_ref: "pool:US",
      benchmark_symbol: "SPY",
      initial_capital: 100000,
      max_allowed_dd_pct: 18,
      code_hash: `edge_${idx + 1}`,
      source_code: "",
      params: s.default_params || {},
      risk_overlay: {},
      verdict: "PASS",
      verdict_summary_zh: "公开预置研究模板，支持在策略实验室中直接运行回测验证。",
    }));
    return jsonResp(
      { count: items.length, generated_at: new Date().toISOString(), data_source: "showcase_catalog", correlation_matrix: {}, high_correlation_pairs: [], items },
      200,
      edgeHeaders(cat?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/autopilot/arena") {
    const apPack = await loadJsonPack(request, env, SNAPSHOT_MAP["engine/autopilot/status"]);
    const ap = apPack?.data || {};
    const fleets = Array.isArray(ap.deployments)
      ? ap.deployments
      : Array.isArray(ap.fleets)
        ? ap.fleets
        : [];
    const leaderboard = fleets.map((f, idx) => ({
      ...f,
      id: Number(f.id || f.deployment_id || idx + 1),
      rank: idx + 1,
      fitness_score: Number(f.fitness_score ?? (f.total_return_pct != null ? Math.max(40, Math.min(95, 65 + f.total_return_pct)) : 60)),
      arena_tier: (f.max_drawdown_pct || 0) > 15 ? "WATCH_WARNING" : "PROVING_GROUND",
      arena_tier_label_zh: (f.max_drawdown_pct || 0) > 15 ? "回撤观察中" : "模拟验证中",
      arena_advice_zh: "持续跟踪净值曲线与最大回撤边界",
      drawdown_budget_used_pct: Number(f.max_drawdown_pct || 0),
      open_positions_count: Number(f.open_positions_count || f.positions_count || 0),
      recommended_allocation_pct: fleets.length ? Math.round(100 / fleets.length) : 0,
    }));
    return jsonResp(
      {
        generated_at: ap.snapshot_generated_at || ap.updated_at || new Date().toISOString(),
        total_strategies: leaderboard.length,
        champions_count: leaderboard.filter((x) => x.arena_tier === "CHAMPION_CANDIDATE").length,
        watch_count: leaderboard.filter((x) => x.arena_tier === "WATCH_WARNING").length,
        elimination_candidates_count: 0,
        arena_headline_zh: leaderboard.length
          ? `当前共跟踪 ${leaderboard.length} 组云端模拟策略，统一采用虚拟资金记录。`
          : "当前暂无运行中的模拟策略排行数据。",
        leaderboard,
        consensus_picks: [],
        defensive_cash_parking_signals: [],
        allocation_plan: leaderboard.map((x) => ({
          deployment_id: Number(x.deployment_id || x.id || x.rank),
          name_zh: String(x.name_zh || x.name || `策略 #${x.rank}`),
          arena_tier: x.arena_tier,
          arena_tier_label_zh: x.arena_tier_label_zh,
          fitness_score: x.fitness_score,
          recommended_allocation_pct: x.recommended_allocation_pct,
          reason_zh: "等权观察配比",
        })),
      },
      200,
      edgeHeaders(apPack?.source || "edge-showcase-compute"),
    );
  }
  if (pathStr === "engine/shadow-arena/audit-log") {
    return jsonResp(
      {
        count: 0,
        counts_by_type: {},
        guardrails: {
          scope: "public_readonly",
          scope_label_zh: "公开只读展示模式",
          cooldown_days: 7,
          min_per_market_floor: 1,
          max_active_cap: 12,
          max_corr_threshold: 0.75,
          require_pass_verdict: true,
          require_2x_cost_survival: true,
        },
        items: [],
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("intelligence/company-events/")) {
    const rawSym = decodeURIComponent(pathStr.slice("intelligence/company-events/".length));
    const sym = normalizeShowcaseSymbol(rawSym) || rawSym.toUpperCase();
    const market = inferSymbolMeta(sym).market;
    const officialLinks =
      market === "US"
        ? [{ label_zh: "SEC EDGAR 官方公告库", url: `https://www.sec.gov/edgar/browse/?CIK=${encodeURIComponent(sym)}`, source_tier: "OFFICIAL" }]
        : market === "HK"
          ? [{ label_zh: "港交所披露易", url: "https://www.hkexnews.hk/index_c.htm", source_tier: "OFFICIAL" }]
          : market === "CN"
            ? [{ label_zh: "巨潮资讯官方公告", url: "https://www.cninfo.com.cn/", source_tier: "OFFICIAL" }]
            : [];
    return jsonResp(
      {
        as_of: new Date().toISOString(),
        symbol: sym,
        market,
        cik: null,
        quality_status: "PUBLIC_SNAPSHOT",
        source_tier: "OFFICIAL_PORTAL",
        plain_summary_zh: `${sym} 在公开只读模式下暂不直连交易所公告抓取接口，可通过右侧官方入口查阅原文；管理员登录后将同步完整公告与高管交易流水。`,
        themes: [],
        official_links: officialLinks,
        filings: [],
        insider_transactions: [],
        insider_reading_guide_zh:
          "区分高管公开市场自掏腰包买入（Form 4 Code P）与常规期权/RSU 归属减持（10b5-1 预设减持计划），前者更具基本面参考价值。",
        analyst_consensus: {
          status: "UNAVAILABLE_IN_PUBLIC_MODE",
          consensus_eps: null,
          target_price_mean: null,
          analyst_count: null,
          plain_note_zh: "公开研究模式不提供第三方付费一致预期目标价，避免使用过期或失真估算替代真实财报。",
        },
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr.startsWith("intelligence/short-otc/")) {
    const rawSym = decodeURIComponent(pathStr.slice("intelligence/short-otc/".length));
    const sym = normalizeShowcaseSymbol(rawSym) || rawSym.toUpperCase();
    const market = inferSymbolMeta(sym).market;
    return jsonResp(
      {
        as_of: new Date().toISOString(),
        symbol: sym,
        market,
        applicable: false,
        quality_status: "PUBLIC_SNAPSHOT",
        plain_summary_zh: `${sym} 的半月做空持仓与场外交易周报需连接云端实时抓取服务，公开只读模式暂不展示估算数值。`,
        short_interest: {
          available: false,
          title_zh: "做空总仓位（半月公布）",
          short_percent_of_float: null,
          days_to_cover: null,
          settlement_date: null,
          plain_definition_zh: "交易所每半月披露一次的空头净持仓占流通股比例。",
        },
        short_sale_volume: {
          available: false,
          title_zh: "当日卖空成交占比",
          short_volume_ratio_pct: null,
          trade_date: null,
          is_net_short_opening: false,
          plain_definition_zh: "包含做市商常规流动性对冲成交，不能直接等同于新增净空单。",
        },
        weekly_ats: {
          available: false,
          title_zh: "场外交易周报（延迟 2–4 周）",
          is_realtime_dark_pool: false,
          official_lag_weeks: 2,
          ats_volume_share_pct: null,
          week_ending: null,
          plain_definition_zh: "FINRA ATS 周报存在官方延迟，并非实时暗池大单追踪。",
        },
        anti_misleading_warning_zh:
          "公开渠道不存在“实时机构暗池净流入”数据，任何以当日卖空成交比直接推演主力做空的结论均不可靠。",
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "intelligence/industry-kpis") {
    const rawSym = sp.get("symbol") || "";
    const sym = normalizeShowcaseSymbol(rawSym) || rawSym.toUpperCase();
    return jsonResp(
      {
        as_of: new Date().toISOString(),
        version: "edge-public-v1",
        count: 0,
        plain_summary_zh: sym
          ? `公开只读模式暂未挂载 ${sym} 的实时行业高频景气追踪库，完整行业 KPI 与官方出处可在登录后查阅。`
          : "公开只读模式暂未挂载实时行业高频景气追踪库，完整行业 KPI 与官方出处可在登录后查阅。",
        items: [],
      },
      200,
      edgeHeaders("edge-showcase-compute"),
    );
  }
  if (pathStr === "trading/portfolio/diagnostics") {
    const barsPack = await loadJsonPack(request, env, SHOWCASE_KEYS.bars);
    let body = null;
    if (method === "POST") {
      try {
        body = await request.json();
      } catch {}
    }
    const baseCcy = sp.get("base_currency") || body?.base_currency || "CNY";
    return jsonResp(
      computeEdgePortfolioDiagnostics(barsPack?.data, body, baseCcy),
      200,
      edgeHeaders("edge-showcase-compute"),
    );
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

async function handlePrivateOwnerApi(request, env, url, pathStr, fetchImpl = fetch, verifiedAuth = null) {
  const auth = verifiedAuth || (await verifyCfAccessJwt(request, env, fetchImpl));
  if (!auth.valid) {
    return jsonResp(
      {
        detail: {
          code: "AUTH_REQUIRED",
          message: "该管理操作需要通过 Cloudflare Access 站长身份验证。",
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
    const fwdHeaders = buildSanitizedBackendHeaders(request, env, "admin", {
      accept: isSse ? "text/event-stream" : (request.headers.get("accept") || "application/json"),
    });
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
          respHeaders.set("x-quantpilot-edge-mode", env.OPEN_WEB_MODE === "true" ? "open-owner-live" : "private-owner-live");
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
  if (pathStr === "settings/reachability") return buildPublicReachabilityResponse(request, env);
  if (pathStr === "settings/health") return buildPublicHealthResponse(request, env, true);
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

  // W2/Q06: production compute is backend-only. COMPUTE_REQUIRE_BACKEND is the
  // deployment contract that turns a missing/loopback BACKEND_URL into an explicit
  // 503 instead of silently switching to the legacy showcase engine.
  if (PUBLIC_STATELESS_POST_PATHS.has(pathStr.toLowerCase())) {
    if (
      env.COMPUTE_REQUIRE_BACKEND === "true" &&
      env.PUBLIC_BACKEND_COMPUTE === "false"
    ) {
      return jsonResp(
        {
          detail: {
            code: "COMPUTE_CONFIG_INVALID",
            message:
              "计算路由配置互相冲突：已要求强制后端计算，不能同时关闭公开计算后端路由。",
            retryable: false,
            engine: "python-backend",
          },
        },
        503,
        {
          "cache-control": "no-store",
          "x-quantpilot-engine": "python-backend",
          "x-quantpilot-compute-status": "invalid-config",
        },
      );
    }
  }

  if (
    env.PUBLIC_BACKEND_COMPUTE !== "false" &&
    PUBLIC_STATELESS_POST_PATHS.has(pathStr.toLowerCase())
  ) {
    const rl = checkPublicRateLimit(request, env, pathStr, method);
    if (!rl.allowed) {
      return rateLimitExceededResponse(rl);
    }
    const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
    if (!backendUrl || isLoopbackUrl(backendUrl)) {
      if (env.COMPUTE_REQUIRE_BACKEND === "true") {
        return jsonResp(
          {
            detail: {
              code: "COMPUTE_BACKEND_UNCONFIGURED",
              message: "统一计算引擎地址未配置，本次请求已拒绝在边缘用第二套规则重算。",
              retryable: false,
              engine: "python-backend",
            },
          },
          503,
          {
            "cache-control": "no-store",
            "x-quantpilot-engine": "python-backend",
            "x-quantpilot-compute-status": "unconfigured",
          },
        );
      }
    } else {
      const headers = buildSanitizedBackendHeaders(request, env, "public");
      try {
        const upstream = await fetchImpl(`${backendUrl}/api/${pathStr}${url.search}`, {
          method,
          headers,
          body: method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer(),
          signal: AbortSignal.timeout(25_000),
        });
        const respHeaders = new Headers(upstream.headers);
        respHeaders.set("x-quantpilot-engine", "python-backend");
        respHeaders.set("cache-control", "no-store");
        respHeaders.set("x-quantpilot-compute-status", upstream.ok ? "ok" : "upstream-error");
        if (rl.limit > 0) {
          respHeaders.set("X-RateLimit-Limit", String(rl.limit));
          respHeaders.set("X-RateLimit-Remaining", String(rl.remaining));
        }
        return new Response(upstream.body, { status: upstream.status, headers: respHeaders });
      } catch (error) {
        return jsonResp(
          {
            detail: {
              code: "COMPUTE_BACKEND_UNAVAILABLE",
              message: "统一计算引擎暂不可达，本次请求未使用另一套规则重新计算，请稍后重试。",
              retryable: true,
              engine: "python-backend",
            },
          },
          503,
          {
            "cache-control": "no-store",
            "x-quantpilot-engine": "python-backend",
            "x-quantpilot-compute-status": "unavailable",
          },
        );
      }
    }
  }

  // Open-Web L1/L2 Public Live Read Proxy:
  // Hot homepage snapshots (SNAPSHOT_MAP) check KV first unless ?live=1; all other
  // public read routes proxy live to Railway with sanitized public role & short cache.
  if (
    (method === "GET" || method === "HEAD") &&
    env.PUBLIC_LIVE_READ_PROXY === "true" &&
    isPublicLiveReadPath(pathStr)
  ) {
    const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
    const snapKey = resolveSnapshotKey(pathStr, url.searchParams);
    const forceLive = url.searchParams.get("live") === "1";
    if (snapKey && !forceLive && env.SNAPSHOTS_KV && typeof env.SNAPSHOTS_KV.get === "function") {
      try {
        const kvSnap = await env.SNAPSHOTS_KV.get(snapKey, { type: "json" });
        if (kvSnap && typeof kvSnap === "object" && !Array.isArray(kvSnap)) {
          return jsonResp(tagStaleSnapshot({ ...kvSnap }), 200, {
            "cache-control": "public, max-age=30, s-maxage=60",
            "x-quantpilot-edge-mode": "open-public-kv",
            "x-quantpilot-edge-fallback": "edge-kv-snapshot",
            "x-quantpilot-data-stale": "true",
          });
        }
      } catch {}
    }
    if (backendUrl && !isLoopbackUrl(backendUrl)) {
      const rl = checkPublicRateLimit(request, env, pathStr, method);
      if (!rl.allowed) {
        return rateLimitExceededResponse(rl);
      }
      const headers = buildSanitizedBackendHeaders(request, env, "public", {
        accept: request.headers.get("accept") || "application/json",
      });
      try {
        const upstream = await fetchImpl(`${backendUrl}/api/${pathStr}${url.search}`, {
          method,
          headers,
          signal: AbortSignal.timeout(18_000),
        });
        if (!EDGE_FALLBACK_STATUSES.has(upstream.status)) {
          const respHeaders = new Headers(upstream.headers);
          respHeaders.set("x-quantpilot-engine", "python-backend");
          respHeaders.set("x-quantpilot-edge-mode", "open-public-live");
          respHeaders.set(
            "cache-control",
            upstream.ok ? "public, max-age=30, s-maxage=120" : "no-store",
          );
          if (rl.limit > 0) {
            respHeaders.set("X-RateLimit-Limit", String(rl.limit));
            respHeaders.set("X-RateLimit-Remaining", String(rl.remaining));
          }
          return new Response(upstream.body, { status: upstream.status, headers: respHeaders });
        }
      } catch {}
    }
  }

  // Backend-less edge execution is allowed only for an explicit local/demo
  // configuration. Production sets COMPUTE_REQUIRE_BACKEND=true above.
  const showcaseResp = await handlePublicShowcaseRoute(request, env, url, pathStr, method, fetchImpl);
  if (showcaseResp) return showcaseResp;

  return serveOfflineSnapshot(request, env, pathStr, url.searchParams);
}

export async function handleFetch(request, env, fetchImpl = fetch) {
  const url = new URL(request.url);
  const method = request.method.toUpperCase();
  const isOpenWeb = env.OPEN_WEB_MODE === "true";
  const isPrivateHost =
    !isOpenWeb &&
    Boolean(env.PRIVATE_HOSTNAME) &&
    url.hostname.toLowerCase() === String(env.PRIVATE_HOSTNAME).trim().toLowerCase();

  // Optional canonical domain redirect for non-API page visits from legacy *.workers.dev host
  if (
    isOpenWeb &&
    env.CANONICAL_PUBLIC_ORIGIN &&
    !url.pathname.startsWith("/api/") &&
    url.hostname.toLowerCase().endsWith(".workers.dev")
  ) {
    try {
      const canonical = new URL(String(env.CANONICAL_PUBLIC_ORIGIN).trim());
      if (canonical.protocol === "https:" && canonical.hostname.toLowerCase() !== url.hostname.toLowerCase()) {
        const dest = new URL(`${url.pathname}${url.search}`, canonical.origin);
        const redirHeaders = {
          location: dest.toString(),
          "X-QuantPilot-Version": APP_VERSION,
          "X-QuantPilot-Runtime": "cloudflare-workers-open-redirect",
        };
        if (env.BUILD_SHA) redirHeaders["X-QuantPilot-Build"] = env.BUILD_SHA;
        return new Response(null, { status: 308, headers: redirHeaders });
      }
    } catch {}
  }

  // Owner Admin gate path on unified open-web domain (Cloudflare Access protects /admin*)
  if (isOpenWeb && (url.pathname === "/admin" || url.pathname === "/admin/" || url.pathname.startsWith("/admin/"))) {
    const auth = await verifyCfAccessJwt(request, env, fetchImpl);
    if (!auth.valid) {
      return jsonResp(
        {
          detail: {
            code: "AUTH_REQUIRED",
            message: "站长管理入口需要通过 Cloudflare Access 身份验证。",
            reason: auth.reason,
          },
        },
        401,
        { "cache-control": "no-store" },
      );
    }
    const dest = new URL("/settings?admin=1", url.origin);
    return new Response(null, {
      status: 302,
      headers: {
        location: dest.toString(),
        "cache-control": "no-store",
        "X-QuantPilot-Runtime": "cloudflare-workers-open-admin",
      },
    });
  }

  // Context-preserving 308 redirects for consolidated legacy research/trend URLs (B01 / E03)
  if (url.pathname === "/research" || url.pathname === "/research/") {
    const sym = (url.searchParams.get("symbol") || "NVDA").trim().toUpperCase();
    const dest = new URL(`/stock/${encodeURIComponent(sym)}`, url.origin);
    dest.searchParams.set("tab", "report");
    for (const [k, v] of url.searchParams.entries()) {
      if (k !== "symbol" && k !== "view" && k !== "tab") dest.searchParams.set(k, v);
    }
    return Response.redirect(dest.toString(), 308);
  }
  if (url.pathname === "/trend" || url.pathname === "/trend/") {
    const sym = (url.searchParams.get("symbol") || "NVDA").trim().toUpperCase();
    const dest = new URL(`/stock/${encodeURIComponent(sym)}`, url.origin);
    dest.searchParams.set("tab", "chart");
    for (const [k, v] of url.searchParams.entries()) {
      if (k !== "symbol" && k !== "tab") dest.searchParams.set(k, v);
    }
    return Response.redirect(dest.toString(), 308);
  }
  if (url.pathname === "/predictions" || url.pathname === "/predictions/") {
    const rawSym = (url.searchParams.get("symbol") || "").trim().toUpperCase();
    const view = (url.searchParams.get("view") || "").trim().toLowerCase();
    const tabParam = (url.searchParams.get("tab") || "").trim().toLowerCase();
    if (tabParam === "ml_5y" && !rawSym) {
      return Response.redirect(new URL("/strategy?tab=advanced", url.origin).toString(), 308);
    }
    const sym = rawSym || "NVDA";
    const dest = new URL(`/stock/${encodeURIComponent(sym)}`, url.origin);
    dest.searchParams.set("tab", view === "report" || tabParam === "ml_5y" ? "report" : "quant");
    if (tabParam === "ml_5y") dest.searchParams.set("section", "prob5y");
    return Response.redirect(dest.toString(), 308);
  }

  // Webhook relay (TradingView / Resend delivery receipts -> Railway backend, authenticated by provider secret)
  if (
    url.pathname.startsWith("/api/webhooks/") ||
    url.pathname === "/api/signals/webhook/tradingview" ||
    url.pathname === "/api/qp/signals/webhook/tradingview"
  ) {
    const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
    if (!isLoopbackUrl(backendUrl)) {
      const normalizedWebhookPath = url.pathname.replace(/^\/api\/qp\//, "/api/");
      const target = `${backendUrl}${normalizedWebhookPath}${url.search}`;
      const fwdHeaders = new Headers(request.headers);
      if (env.INTERNAL_SERVICE_SECRET) {
        fwdHeaders.set("X-QuantPilot-Service-Secret", String(env.INTERNAL_SERVICE_SECRET));
      }
      const bodyBuf = method !== "GET" && method !== "HEAD" ? await request.arrayBuffer() : undefined;
      try {
        const upstream = await fetchImpl(target, {
          method,
          headers: fwdHeaders,
          body: bodyBuf,
          signal: AbortSignal.timeout(20_000),
        });
        return new Response(upstream.body, { status: upstream.status, headers: upstream.headers });
      } catch {
        return jsonResp({ detail: { code: "WEBHOOK_UPSTREAM_UNAVAILABLE" } }, 503, { "cache-control": "no-store" });
      }
    }
    return jsonResp({ detail: { code: "WEBHOOK_BACKEND_UNCONFIGURED" } }, 503, { "cache-control": "no-store" });
  }

  if (url.pathname === "/api/internal/snapshots") {
    return handleInternalSnapshotSync(request, env);
  }

  if (url.pathname === "/api/auth/get-session") {
    if (isPrivateHost || isOpenWeb) {
      const hasToken = Boolean(extractCfAccessToken(request));
      if (hasToken) {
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
    if (isOpenWeb) {
      if (extractCfAccessToken(request)) {
        const auth = await verifyCfAccessJwt(request, env, fetchImpl);
        if (auth.valid) {
          return handlePrivateOwnerApi(request, env, url, pathStr, fetchImpl, auth);
        }
      }
      return handlePublicApi(request, env, url, pathStr, fetchImpl);
    }
    if (isPrivateHost) {
      return handlePrivateOwnerApi(request, env, url, pathStr, fetchImpl);
    }
    return handlePublicApi(request, env, url, pathStr, fetchImpl);
  }

  let resp = await env.ASSETS.fetch(request);
  let rewrittenStockSymbol = null;
  if (resp.status === 404 && url.pathname.startsWith("/stock/")) {
    const m = url.pathname.match(/^\/stock\/([^/?#]+)/i);
    if (m && m[1]) {
      try {
        rewrittenStockSymbol = decodeURIComponent(m[1]).trim().toUpperCase();
      } catch {
        rewrittenStockSymbol = m[1].trim().toUpperCase();
      }
    }
    const fallbackUrl = new URL("/stock/NVDA/", request.url);
    resp = await env.ASSETS.fetch(new Request(fallbackUrl.toString(), { method: "GET", headers: request.headers }));
  }

  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("text/html")) {
    const hdrs = new Headers(resp.headers);
    hdrs.set("X-Content-Type-Options", "nosniff");
    hdrs.set("Referrer-Policy", "strict-origin-when-cross-origin");
    hdrs.set("X-Frame-Options", "DENY");
    hdrs.set(
      "X-QuantPilot-Runtime",
      isOpenWeb
        ? "cloudflare-workers-open"
        : isPrivateHost
          ? "cloudflare-workers-private"
          : "cloudflare-workers-public",
    );
    hdrs.set("X-QuantPilot-Version", APP_VERSION);
    if (env.BUILD_SHA) hdrs.set("X-QuantPilot-Build", env.BUILD_SHA);
    if (rewrittenStockSymbol && rewrittenStockSymbol !== "NVDA") {
      // QPR-001 / PA-03: rewrite only the static <title> tag (never touch <link rel="canonical"> or RSC script payloads!)
      const safeSym = escapeHtmlText(rewrittenStockSymbol);
      const html = (await resp.text()).replace(
        /<title>[^<]*<\/title>/i,
        `<title>${safeSym} 个股研究 · QuantPilot AI</title>`,
      );
      hdrs.delete("content-length");
      return new Response(html, { status: 200, headers: hdrs });
    }
    return new Response(resp.body, { status: resp.status, headers: hdrs });
  }
  return resp;
}

const worker = {
  async fetch(request, env) {
    return handleFetch(request, env);
  },
  async scheduled(controller, env) {
    // Authoritative zero-Mac-mini cloud cron trigger (C01 / Section 10).
    // Q02: never fail silently. An unconfigured or failing scheduler must surface as a
    // failed invocation instead of looking like a quiet success.
    const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
    const secret = typeof env.INTERNAL_SERVICE_SECRET === "string" ? env.INTERNAL_SERVICE_SECRET.trim() : "";
    if (!backendUrl || isLoopbackUrl(backendUrl) || !secret) {
      console.error(
        JSON.stringify({
          event: "cloudflare_cron_unconfigured",
          cron: String(controller?.cron || ""),
          has_backend_url: Boolean(backendUrl),
          has_secret: Boolean(secret),
        }),
      );
      throw new Error("CRON_BACKEND_UNCONFIGURED");
    }
    const cron = String(controller?.cron || "");
    const mode = cron === "0 0 * * *" ? "morning_brief" : cron.includes("*/4") ? "intraday_4h" : "market_tick";
    let response;
    try {
      response = await fetch(`${backendUrl}/api/internal/cron/tick`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-QuantPilot-Service-Secret": secret,
          "X-QuantPilot-User-Role": "admin",
        },
        body: JSON.stringify({
          mode,
          cron,
          scheduled_time: controller?.scheduledTime ? new Date(controller.scheduledTime).toISOString() : new Date().toISOString(),
        }),
        signal: AbortSignal.timeout(28_000),
      });
    } catch (error) {
      console.error(JSON.stringify({ event: "cloudflare_cron_request_failed", cron, error: String(error).slice(0, 200) }));
      throw error;
    }
    if (!response.ok) {
      const text = await response.text().catch(() => "");
      console.error(
        JSON.stringify({ event: "cloudflare_cron_rejected", cron, status: response.status, body: text.slice(0, 240) }),
      );
      throw new Error(`CRON_TICK_FAILED_${response.status}`);
    }
    return { ok: true, cron, mode };
  },
};

export default worker;
