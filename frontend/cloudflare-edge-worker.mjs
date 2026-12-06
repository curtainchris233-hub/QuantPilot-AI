/**
 * QuantPilot AI — Cloudflare Workers Dual-Domain Edge Gateway & Static Asset Server.
 *
 * Split-Domain Security Architecture:
 * 1. Public Portal (`*.workers.dev` or any host != `env.PRIVATE_HOSTNAME`):
 *    - Strictly `PUBLIC_READ_ONLY` desensitized mode.
 *    - Serves `/api/qp/session` as public viewer, rejects all mutations and private paths with `401 AUTH_REQUIRED`.
 *    - Reads freshest public snapshots from `env.SNAPSHOTS_KV` (Workers KV) first, falling back to
 *      bundled `env.ASSETS` (`snapshots/edge/*.json`), tagged `STALE`. Never reaches private backend.
 * 2. Private Zero-Trust Owner Portal (`env.PRIVATE_HOSTNAME`, e.g. `qp.16150587.xyz`):
 *    - Protected at Cloudflare Edge by Zero Trust Access (Email OTP / Service Token).
 *    - Cryptographically verifies `Cf-Access-Jwt-Assertion` (or `CF_Authorization` cookie) against
 *      `https://${env.CF_ACCESS_TEAM_DOMAIN}/cdn-cgi/access/certs` (RS256) and checks `aud === env.CF_ACCESS_AUD`.
 *    - Only after verified JWT succeeds: unlocks `/api/qp/session` as `admin` (with `live_channel_enabled: false`)
 *      and forwards `/api/qp/*` to `env.BACKEND_URL` with `X-QuantPilot-Service-Secret` + `X-QuantPilot-User-Role: admin`.
 *    - Gracefully degrades GET requests to KV/static `STALE` snapshot if backend is unreachable.
 */

const APP_VERSION = "4.6.0";
const EDGE_FALLBACK_STATUSES = new Set([502, 503, 504, 521, 522, 523, 524, 530]);
const JWKS_CACHE_TTL_MS = 10 * 60 * 1000;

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

const ALLOWED_SNAPSHOT_KEYS = new Set(Object.values(SNAPSHOT_MAP));

const PRIVATE_PREFIXES = [
  "trading/",
  "trading",
  "settings/credentials",
  "workbench/watchlist/import",
  "workbench/watchlist/groups",
  "account/",
  "admin/",
  "portfolio/",
];

const jwksCache = {
  url: "",
  expiresAt: 0,
  keys: [],
};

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
    headers: {
      "content-type": "application/json; charset=utf-8",
      ...extraHeaders,
    },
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
    if (k === "CF_Authorization") {
      return part.slice(idx + 1).trim();
    }
  }
  return "";
}

async function fetchAccessJwks(teamDomain, fetchImpl = fetch) {
  const cleanDomain = String(teamDomain || "")
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/\/+$/, "");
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
  if (!teamDomain || !expectedAud) {
    return { valid: false, reason: "ACCESS_NOT_CONFIGURED" };
  }
  const token = extractCfAccessToken(request);
  if (!token) {
    return { valid: false, reason: "MISSING_ACCESS_JWT" };
  }
  const parts = token.split(".");
  if (parts.length !== 3) {
    return { valid: false, reason: "MALFORMED_JWT" };
  }
  try {
    const header = decodeBase64UrlJson(parts[0]);
    const payload = decodeBase64UrlJson(parts[1]);
    if (header?.alg !== "RS256") {
      return { valid: false, reason: "UNSUPPORTED_ALG" };
    }
    const nowSec = Math.floor(Date.now() / 1000);
    if (typeof payload?.exp !== "number" || payload.exp <= nowSec) {
      return { valid: false, reason: "TOKEN_EXPIRED" };
    }
    if (typeof payload?.nbf === "number" && payload.nbf > nowSec + 60) {
      return { valid: false, reason: "TOKEN_NOT_YET_VALID" };
    }
    const audList = Array.isArray(payload?.aud) ? payload.aud : [payload?.aud];
    if (!audList.includes(expectedAud)) {
      return { valid: false, reason: "AUD_MISMATCH" };
    }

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
      } catch {
        // Try next candidate JWK
      }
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

async function serveOfflineSnapshot(request, env, pathStr, searchParams) {
  const snapKey = resolveSnapshotKey(pathStr, searchParams);
  if (snapKey) {
    // 1. Prefer dynamic Workers KV snapshot (freshly synced without redeploying Worker)
    if (env.SNAPSHOTS_KV && typeof env.SNAPSHOTS_KV.get === "function") {
      try {
        const kvData = await env.SNAPSHOTS_KV.get(snapKey, "json");
        if (kvData && typeof kvData === "object" && !Array.isArray(kvData)) {
          return jsonResp(tagStaleSnapshot(kvData), 200, {
            "cache-control": "public, max-age=15, s-maxage=30, stale-while-revalidate=120",
            "x-quantpilot-edge-fallback": "edge-kv-snapshot",
            "x-quantpilot-data-stale": "true",
          });
        }
      } catch {
        // Fall through to bundled static asset
      }
    }

    // 2. Fall back to bundled static asset in env.ASSETS
    if (env.ASSETS) {
      try {
        const assetUrl = new URL(`/${snapKey}`, request.url);
        const assetResp = await env.ASSETS.fetch(new Request(assetUrl.toString(), { method: "GET" }));
        if (assetResp.ok) {
          const data = await assetResp.json();
          if (data && typeof data === "object" && !Array.isArray(data)) {
            return jsonResp(tagStaleSnapshot(data), 200, {
              "cache-control": "public, max-age=15, s-maxage=30, stale-while-revalidate=120",
              "x-quantpilot-edge-fallback": "edge-static-snapshot",
              "x-quantpilot-data-stale": "true",
            });
          }
        }
      } catch {
        // Fall through to explicit 503 offline notice
      }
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
  return jsonResp(
    {
      status: "DEGRADED_OFFLINE_SNAPSHOT",
      app_name: "QuantPilot AI",
      version: APP_VERSION,
      app_version: APP_VERSION,
      runtime_mode: "cloud",
      offline_snapshot: true,
      quality_status: "STALE",
      database_connected: false,
      stale_notice_zh: "后端量化引擎当前未连接，云端展示公开脱敏离线快照（只读）。",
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
      "x-quantpilot-edge-fallback": "edge-static-snapshot",
      "x-quantpilot-data-stale": "true",
    },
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
      } catch {
        // Retry once on idempotent GET after short pause to absorb serverless cold wake
      }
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
  if (pathStr === "settings/reachability" || pathStr === "settings/health") {
    return degradedHealthResponse();
  }
  return serveOfflineSnapshot(request, env, pathStr, url.searchParams);
}

async function handlePublicApi(request, env, url, pathStr) {
  const method = request.method.toUpperCase();
  if (pathStr === "session" && (method === "GET" || method === "HEAD")) {
    return jsonResp(cloudPublicSessionPayload(), 200, { "cache-control": "no-store" });
  }
  if (pathStr === "market/stream" && (method === "GET" || method === "HEAD")) {
    return sseCleanEndResponse();
  }
  if (method !== "GET" && method !== "HEAD") {
    return jsonResp(
      { detail: { code: "AUTH_REQUIRED", message: "云端公开访问模式禁止未授权写操作。" } },
      401,
      { "cache-control": "no-store" },
    );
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
  if (pathStr === "settings/reachability" || pathStr === "settings/health") {
    return degradedHealthResponse();
  }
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
    return handlePublicApi(request, env, url, pathStr);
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
