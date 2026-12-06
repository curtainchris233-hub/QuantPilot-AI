/**
 * QuantPilot AI — Cloudflare Workers Edge Gateway & Static Asset Server (Scheme A).
 *
 * Serves the pre-rendered Next.js 15 + React 19 UI via Workers Static Assets (`env.ASSETS`)
 * and routes `/api/qp/*` with:
 * - Zero-trust Cloudflare Named Tunnel forwarding when `env.BACKEND_URL` is configured
 * - Strict `< 5s` upstream timeout (`3200ms`) with automatic 4-market desensitized offline
 *   snapshot fallback (`snapshots/edge/*.json`, tagged `STALE`)
 * - Explicit `503 LOCAL_ENGINE_OFFLINE` on uncached live endpoints
 * - Hard `401 AUTH_REQUIRED` rejection on private/account/write endpoints in public cloud mode
 */

const APP_VERSION = "4.6.0";
const EDGE_FALLBACK_STATUSES = new Set([502, 503, 504, 521, 522, 523, 524, 530]);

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

function cloudOfflineCapabilities() {
  return {
    authenticated: false,
    viewer_role: "public",
    access_tier: "PUBLIC_READONLY",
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

async function serveOfflineSnapshot(request, env, pathStr, searchParams) {
  const snapKey = resolveSnapshotKey(pathStr, searchParams);
  if (snapKey && env.ASSETS) {
    try {
      const assetUrl = new URL(`/${snapKey}`, request.url);
      const assetResp = await env.ASSETS.fetch(new Request(assetUrl.toString(), { method: "GET" }));
      if (assetResp.ok) {
        const data = await assetResp.json();
        if (data && typeof data === "object" && !Array.isArray(data)) {
          data.edge_snapshot = true;
          data.offline_snapshot = true;
          data.quality_status = "STALE";
          data.snapshot_status = "STALE_SNAPSHOT";
          if (!data.stale_notice_zh) {
            data.stale_notice_zh = "本地计算服务已断开，当前展示最近一次公开脱敏离线快照。";
          }
          return jsonResp(data, 200, {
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

  return jsonResp(
    {
      detail: {
        code: "LOCAL_ENGINE_OFFLINE",
        message: "本地量化引擎当前未连接，且该接口无可用公开离线快照。",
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

async function handleApiQp(request, env, url) {
  const pathStr = url.pathname.replace(/^\/api\/qp\/?/, "").replace(/\/+$/, "");
  const method = request.method.toUpperCase();

  if (method === "OPTIONS") {
    return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
  }

  // Strict cloud public read-only boundary: reject private paths and all non-GET mutations
  if (method !== "GET" && method !== "HEAD") {
    return jsonResp(
      {
        detail: {
          code: "AUTH_REQUIRED",
          message: "云端公开访问模式禁止未授权写操作。",
        },
      },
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

  // Live tunnel forwarding when BACKEND_URL is a valid non-loopback HTTPS endpoint
  const backendUrl = typeof env.BACKEND_URL === "string" ? env.BACKEND_URL.trim().replace(/\/+$/, "") : "";
  if (!isLoopbackUrl(backendUrl)) {
    try {
      const target = `${backendUrl}/api/${pathStr}${url.search}`;
      const fwdHeaders = new Headers({ accept: request.headers.get("accept") || "application/json" });
      if (env.CF_ACCESS_CLIENT_ID && env.CF_ACCESS_CLIENT_SECRET) {
        fwdHeaders.set("CF-Access-Client-Id", String(env.CF_ACCESS_CLIENT_ID));
        fwdHeaders.set("CF-Access-Client-Secret", String(env.CF_ACCESS_CLIENT_SECRET));
      }
      const upstream = await fetch(target, {
        method,
        headers: fwdHeaders,
        signal: AbortSignal.timeout(3_200),
      });
      if (!EDGE_FALLBACK_STATUSES.has(upstream.status)) {
        const respHeaders = new Headers(upstream.headers);
        respHeaders.set("cache-control", "no-store");
        return new Response(upstream.body, { status: upstream.status, headers: respHeaders });
      }
    } catch {
      // Timeout or tunnel down -> fall through immediately (< 5s) to offline snapshot
    }
  }

  // Truthful cloud read-only status for reachability / health probes
  if (pathStr === "settings/reachability" || pathStr === "settings/health") {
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
        stale_notice_zh: "本地量化引擎当前未连接，云端展示公开脱敏离线快照（只读）。",
        capabilities: cloudOfflineCapabilities(),
        auth_context: {
          runtime_mode: "cloud",
          viewer_role: "public",
          access_tier: "PUBLIC_READONLY",
          capabilities: cloudOfflineCapabilities(),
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

  return serveOfflineSnapshot(request, env, pathStr, url.searchParams);
}

const worker = {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/qp/")) {
      return handleApiQp(request, env, url);
    }

    if (url.pathname === "/api/auth/get-session") {
      return jsonResp({ session: null, user: null }, 200, { "cache-control": "no-store" });
    }

    if (url.pathname.startsWith("/api/")) {
      return jsonResp(
        { detail: { code: "LOCAL_ENGINE_OFFLINE", message: "云端离线只读模式暂不支持该服务端接口。", offline: true } },
        503,
        { "cache-control": "no-store", "x-quantpilot-edge-fallback": "unavailable" },
      );
    }

    // Serve Next.js static assets & pre-rendered routes via Workers Assets binding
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
      hdrs.set("X-QuantPilot-Runtime", "cloudflare-workers-edge");
      return new Response(resp.body, { status: resp.status, headers: hdrs });
    }
    return resp;
  },
};

export default worker;
