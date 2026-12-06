import { NextRequest, NextResponse } from "next/server";
import { getServerSession, isAdminSession } from "@/lib/auth";
import { checkDailyBudget, checkRateLimit } from "@/lib/redis";
import {
  closedAccessCapabilities,
  resolveAccessCapabilities,
  type NormalizedAccessCapabilities,
} from "@/lib/accessCapabilities";
import {
  applyCloudflareAccessHeaders,
  EDGE_FALLBACK_STATUSES,
  isLoopbackBackendUrl,
  tryReadEdgeSnapshotFallback,
} from "@/lib/edgeSnapshots";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

const ALLOWED_PREFIXES = new Set([
  "workbench",
  "alerts",
  "intelligence",
  "predictions",
  "orderflow",
  "trend",
  "trading",
  "research",
  "market",
  "scoring",
  "signals",
  "backtest",
  "screener",
  "settings",
  "reports",
  "monitor",
  "strategy-lab",
  "jobs",
  "sync",
  "engine",
  "search",
  "securities",
]);

type ServerRuntimeMode = "local_research" | "cloud" | "development";

type CapabilityProbeResult = {
  ok: boolean;
  capabilities: unknown;
  missing: boolean;
};

const MIN_LOCAL_SESSION_TOKEN_LENGTH = 32;
const LOOPBACK_ORIGIN_RE = /^http:\/\/(127\.0\.0\.1|localhost)(?::([1-9]\d{0,4}))?$/;

function isValidLocalSessionToken(token: string | undefined): token is string {
  return Boolean(
    token &&
      token === token.trim() &&
      token.length >= MIN_LOCAL_SESSION_TOKEN_LENGTH,
  );
}

function isValidLoopbackOrigin(origin: string | null): boolean {
  if (origin === null) return true;
  if (origin !== origin.trim() || origin.includes("\n") || origin.includes("\r")) {
    return false;
  }
  const m = LOOPBACK_ORIGIN_RE.exec(origin);
  if (!m) return false;
  if (m[2] !== undefined) {
    const port = Number(m[2]);
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      return false;
    }
  }
  return true;
}

function resolveServerRuntimeMode(): ServerRuntimeMode {
  const rawMode = (process.env.RUNTIME_MODE || "").trim().toLowerCase().replace(/-/g, "_");
  if (rawMode === "local_research") return "local_research";
  if (rawMode === "cloud" || rawMode === "production" || rawMode === "prod") return "cloud";
  if (rawMode === "development" || rawMode === "dev" || rawMode === "local_dev") {
    return "development";
  }
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  const rawLocalToken = process.env.LOCAL_SESSION_TOKEN;
  if (!serviceSecret && isValidLocalSessionToken(rawLocalToken)) return "local_research";
  if (serviceSecret || process.env.NODE_ENV === "production") return "cloud";
  return "development";
}

function getClientIp(req: NextRequest): string {
  // SEC-05: Prefer Cloudflare's trusted edge header, then Vercel's header & x-real-ip;
  // fall back to the rightmost (proxy-appended) x-forwarded-for entry.
  const cfIp = req.headers.get("cf-connecting-ip")?.trim();
  if (cfIp) return cfIp;
  const vercelFwd = req.headers.get("x-vercel-forwarded-for");
  if (vercelFwd) {
    const parts = vercelFwd.split(",").map((s) => s.trim()).filter(Boolean);
    if (parts.length > 0) return parts[parts.length - 1];
  }
  const realIp = req.headers.get("x-real-ip")?.trim();
  if (realIp) return realIp;
  const fwd = req.headers.get("x-forwarded-for");
  if (fwd) {
    const parts = fwd.split(",").map((s) => s.trim()).filter(Boolean);
    if (parts.length > 0) return parts[parts.length - 1];
  }
  return "127.0.0.1";
}

function backendBaseUrl(): string {
  return (
    process.env.BACKEND_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
}

async function probeBackendCapabilities(headers: Headers): Promise<CapabilityProbeResult> {
  const base = backendBaseUrl();
  if (resolveServerRuntimeMode() === "cloud" && isLoopbackBackendUrl(base)) {
    return { ok: false, capabilities: null, missing: false };
  }
  try {
    const probeHeaders = applyCloudflareAccessHeaders(new Headers(headers));
    const probe = await fetch(`${base}/api/settings/reachability`, {
      headers: probeHeaders,
      cache: "no-store",
      signal: AbortSignal.timeout(2_500),
    });
    if (!probe.ok) {
      return { ok: false, capabilities: null, missing: false };
    }
    const data = (await probe.json()) as { capabilities?: unknown };
    return {
      ok: true,
      capabilities: data.capabilities,
      missing: !data.capabilities || typeof data.capabilities !== "object",
    };
  } catch {
    return { ok: false, capabilities: null, missing: false };
  }
}

function accessFields(
  raw: unknown,
  opts: {
    role: "admin" | "local_owner" | "public";
    authenticated: boolean;
    probeMissing?: boolean;
    probeFailed?: boolean;
  },
): NormalizedAccessCapabilities {
  const record =
    raw && typeof raw === "object" && !Array.isArray(raw)
      ? { ...(raw as Record<string, unknown>) }
      : {};
  const resolved = resolveAccessCapabilities(record, {
    role: opts.role,
    authenticated: opts.authenticated,
  });
  if (resolved.canExecuteLive) return resolved;
  if (opts.probeMissing) {
    return { ...resolved, liveRestrictionReason: "CAPABILITIES_MISSING" };
  }
  if (opts.probeFailed) {
    return {
      ...resolved,
      liveRestrictionReason: "BACKEND_CAPABILITIES_UNVERIFIED",
    };
  }
  return resolved;
}

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const runtimeMode = resolveServerRuntimeMode();
  if (runtimeMode === "local_research" && req.headers.has("origin")) {
    if (!isValidLoopbackOrigin(req.headers.get("origin"))) {
      return NextResponse.json(
        { detail: "ORIGIN_FORBIDDEN", code: "ORIGIN_FORBIDDEN" },
        { status: 403 },
      );
    }
  }

  const { path } = await context.params;
  if (!Array.isArray(path) || path.length === 0) {
    return NextResponse.json(
      { detail: { code: "INVALID_PATH", message: "缺少目标 API 路径。" } },
      { status: 400 },
    );
  }

  for (const seg of path) {
    if (!seg || seg === "." || seg === ".." || seg.includes("\\") || seg.includes("/")) {
      return NextResponse.json(
        { detail: { code: "INVALID_PATH", message: "非法 API 路径。" } },
        { status: 400 },
      );
    }
  }

  const rootSegment = path[0];
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  const rawLocalSessionToken = process.env.LOCAL_SESSION_TOKEN;
  const hasValidLocalToken = isValidLocalSessionToken(rawLocalSessionToken);
  const localSessionToken = hasValidLocalToken ? rawLocalSessionToken : "";

  if (rootSegment === "session" && path.length === 1 && req.method.toUpperCase() === "GET") {
    if (runtimeMode === "local_research") {
      const probeHeaders = new Headers({ "X-QuantPilot-User-Role": "local_owner" });
      if (hasValidLocalToken) {
        probeHeaders.set("X-QuantPilot-Local-Token", localSessionToken);
      }
      const probe = await probeBackendCapabilities(probeHeaders);
      const backendCapabilities = accessFields(probe.capabilities, {
        role: "local_owner",
        authenticated: hasValidLocalToken,
        probeMissing: probe.ok && probe.missing,
        probeFailed: !probe.ok,
      });
      // Local research is a hard isolation boundary. Management capabilities may
      // be reported by the backend, but a live channel can never be opened here.
      const localCapabilities: NormalizedAccessCapabilities = {
        ...backendCapabilities,
        liveChannelEnabled: false,
        canExecuteLive: false,
        canSubmitLiveOrder: false,
        liveRestrictionReason:
          backendCapabilities.liveRestrictionReason || "LOCAL_RESEARCH_LIVE_ISOLATED",
      };
      return NextResponse.json(
        {
          authenticated: hasValidLocalToken,
          gateway_auth_enabled: false,
          role: "local_owner",
          access_tier: "LOCAL_RESEARCH",
          runtime_mode: "local_research",
          can_access_private: hasValidLocalToken,
          can_mutate: hasValidLocalToken,
          can_mutate_local_research: hasValidLocalToken,
          can_manage_cloud: localCapabilities.canManageCloud,
          can_manage_paper_account: localCapabilities.canManagePaperAccount,
          live_channel_enabled: localCapabilities.liveChannelEnabled,
          can_execute_live: localCapabilities.canExecuteLive,
          can_submit_live_order: localCapabilities.canSubmitLiveOrder,
          requires_second_confirmation: localCapabilities.requiresSecondConfirmation,
          live_restriction_reason: localCapabilities.liveRestrictionReason,
          user: null,
        },
        { headers: { "cache-control": "no-store" } },
      );
    }

    const session = serviceSecret ? await getServerSession(req.headers) : null;
    const admin = isAdminSession(session);
    if (serviceSecret) {
      const probeHeaders = new Headers({
        "X-QuantPilot-User-Role": admin ? "admin" : "public",
        "X-QuantPilot-Service-Secret": serviceSecret,
      });
      if (hasValidLocalToken) {
        probeHeaders.set("X-QuantPilot-Local-Token", localSessionToken);
      }
      const probe = await probeBackendCapabilities(probeHeaders);
      const sessionCapabilities = accessFields(probe.capabilities, {
        role: admin ? "admin" : "public",
        authenticated: admin,
        probeMissing: probe.ok && probe.missing,
        probeFailed: !probe.ok,
      });
      return NextResponse.json(
        {
          authenticated: admin,
          gateway_auth_enabled: true,
          role: admin ? "admin" : "public",
          access_tier: admin ? "ADMIN" : "PUBLIC_READ_ONLY",
          runtime_mode: "cloud",
          can_access_private: admin,
          can_mutate: admin,
          can_mutate_local_research: admin,
          can_manage_cloud: sessionCapabilities.canManageCloud,
          can_manage_paper_account: sessionCapabilities.canManagePaperAccount,
          live_channel_enabled: sessionCapabilities.liveChannelEnabled,
          can_execute_live: sessionCapabilities.canExecuteLive,
          can_submit_live_order: sessionCapabilities.canSubmitLiveOrder,
          requires_second_confirmation: sessionCapabilities.requiresSecondConfirmation,
          live_restriction_reason: sessionCapabilities.liveRestrictionReason,
          user: session?.user
            ? {
                name: session.user.name,
                email: session.user.email,
                role: session.user.role || "user",
              }
            : null,
        },
        { headers: { "cache-control": "no-store" } },
      );
    }

    // Local dev mode without frontend INTERNAL_SERVICE_SECRET: verify if backend enforces gateway or local auth
    const backendBase = (
      backendBaseUrl()
    );
    try {
      const probeHeaders = new Headers();
      if (hasValidLocalToken) {
        probeHeaders.set("X-QuantPilot-Local-Token", localSessionToken);
      }
      const probe = await fetch(`${backendBase}/api/settings/reachability`, {
        headers: probeHeaders,
        cache: "no-store",
        signal: AbortSignal.timeout(3_000),
      });
      if (probe.ok) {
        const data = (await probe.json()) as {
          gateway_auth_enabled?: boolean;
          viewer_role?: string;
          runtime_mode?: string;
          access_tier?: string;
          capabilities?: unknown;
        };
        if (data.runtime_mode === "local_research" || data.viewer_role === "local_owner") {
          const backendCapabilities = accessFields(data.capabilities, {
            role: "local_owner",
            authenticated: true,
            probeMissing: !data.capabilities,
          });
          const localCapabilities: NormalizedAccessCapabilities = {
            ...backendCapabilities,
            liveChannelEnabled: false,
            canExecuteLive: false,
            canSubmitLiveOrder: false,
            liveRestrictionReason:
              backendCapabilities.liveRestrictionReason || "LOCAL_RESEARCH_LIVE_ISOLATED",
          };
          return NextResponse.json(
            {
              authenticated: true,
              gateway_auth_enabled: false,
              role: "local_owner",
              access_tier: "LOCAL_RESEARCH",
              runtime_mode: "local_research",
              can_access_private: true,
              can_mutate: true,
              can_mutate_local_research: true,
              can_manage_cloud: localCapabilities.canManageCloud,
              can_manage_paper_account: localCapabilities.canManagePaperAccount,
              live_channel_enabled: localCapabilities.liveChannelEnabled,
              can_execute_live: localCapabilities.canExecuteLive,
              can_submit_live_order: localCapabilities.canSubmitLiveOrder,
              requires_second_confirmation: localCapabilities.requiresSecondConfirmation,
              live_restriction_reason: localCapabilities.liveRestrictionReason,
              user: null,
            },
            { headers: { "cache-control": "no-store" } },
          );
        }
        const backendAuth = Boolean(data.gateway_auth_enabled);
        const canPriv = !backendAuth || data.viewer_role === "admin";
        const role = canPriv ? (backendAuth ? "admin" : "local_owner") : "public";
        const sessionCapabilities = accessFields(data.capabilities, {
          role,
          authenticated: canPriv,
          probeMissing: !data.capabilities,
        });
        return NextResponse.json(
          {
            authenticated: canPriv,
            gateway_auth_enabled: backendAuth,
            role,
            access_tier: !backendAuth ? "LOCAL_DEV" : canPriv ? "ADMIN" : "PUBLIC_READ_ONLY",
            runtime_mode: data.runtime_mode || (backendAuth ? "cloud" : "development"),
            can_access_private: canPriv,
            can_mutate: canPriv,
            can_mutate_local_research: canPriv,
            can_manage_cloud: sessionCapabilities.canManageCloud,
            can_manage_paper_account: sessionCapabilities.canManagePaperAccount,
            live_channel_enabled: sessionCapabilities.liveChannelEnabled,
            can_execute_live: sessionCapabilities.canExecuteLive,
            can_submit_live_order: sessionCapabilities.canSubmitLiveOrder,
            requires_second_confirmation: sessionCapabilities.requiresSecondConfirmation,
            live_restriction_reason: sessionCapabilities.liveRestrictionReason,
            user: null,
          },
          { headers: { "cache-control": "no-store" } },
        );
      }
    } catch {
      /* backend offline — fall back safely per configured runtimeMode */
    }
    if (runtimeMode === "cloud") {
      return NextResponse.json(
        {
          authenticated: false,
          gateway_auth_enabled: true,
          role: "public",
          access_tier: "PUBLIC_READ_ONLY",
          runtime_mode: "cloud",
          can_access_private: false,
          can_mutate: false,
          can_mutate_local_research: false,
          can_execute_live: false,
          can_manage_cloud: false,
          can_manage_paper_account: false,
          live_channel_enabled: false,
          can_submit_live_order: false,
          requires_second_confirmation: true,
          live_restriction_reason: "BACKEND_CAPABILITIES_UNVERIFIED",
          user: null,
        },
        { headers: { "cache-control": "no-store" } },
      );
    }
    const fallback = closedAccessCapabilities("BACKEND_CAPABILITIES_UNVERIFIED");
    return NextResponse.json(
      {
        authenticated: true,
        gateway_auth_enabled: false,
        role: "local_owner",
        access_tier: "LOCAL_DEV",
        runtime_mode: "development",
        can_access_private: true,
        can_mutate: true,
        can_mutate_local_research: true,
        can_manage_cloud: fallback.canManageCloud,
        can_manage_paper_account: fallback.canManagePaperAccount,
        live_channel_enabled: fallback.liveChannelEnabled,
        can_execute_live: fallback.canExecuteLive,
        can_submit_live_order: fallback.canSubmitLiveOrder,
        requires_second_confirmation: fallback.requiresSecondConfirmation,
        live_restriction_reason: fallback.liveRestrictionReason,
        user: null,
      },
      { headers: { "cache-control": "no-store" } },
    );
  }

  if (!ALLOWED_PREFIXES.has(rootSegment)) {
    return NextResponse.json(
      { detail: { code: "FORBIDDEN_PREFIX", message: "不支持的后端路由前缀。" } },
      { status: 404 },
    );
  }

  const pathStr = path.map(encodeURIComponent).join("/");
  const method = req.method.toUpperCase();
  const session =
    runtimeMode !== "local_research" && serviceSecret
      ? await getServerSession(req.headers)
      : null;
  const admin = isAdminSession(session);

  if (runtimeMode !== "local_research" && admin && method !== "GET" && method !== "HEAD") {
    const site = process.env.BETTER_AUTH_URL?.trim() || req.nextUrl.origin;
    if (req.headers.get("origin") !== new URL(site).origin) {
      return NextResponse.json(
        { detail: { code: "ORIGIN_REQUIRED", message: "请从 QuantPilot 网页提交操作。" } },
        { status: 403 },
      );
    }
  }

  if (runtimeMode !== "local_research" && serviceSecret && !admin) {
    const clientIp = getClientIp(req);
    const isMutatingOrCompute = method !== "GET" && method !== "HEAD";
    const isPublicLlmRoute =
      method === "POST" &&
      (pathStr === "engine/copilot/synthesize" || pathStr === "intelligence/analyze-event");

    if (isPublicLlmRoute) {
      const llmRl = await checkRateLimit(`ip:${clientIp}`, {
        prefix: "qp:bff:public-llm",
        limit: 5,
        window: "1 d",
        failClosed: true,
      });
      if (!llmRl.success) {
        return NextResponse.json(
          {
            detail: {
              code: "LLM_RATE_LIMITED",
              message: "今日公开 AI 合成/事件分析体验次数已达上限（5 次/日），登录管理员账号可解除限制。",
            },
          },
          {
            status: 429,
            headers: {
              "X-RateLimit-Limit": String(llmRl.limit),
              "X-RateLimit-Remaining": String(llmRl.remaining),
            },
          },
        );
      }
      const dailyBudgetCap = Number(process.env.PUBLIC_LLM_DAILY_BUDGET || "50") || 50;
      const budget = await checkDailyBudget("public-llm", dailyBudgetCap, { failClosed: true });
      if (!budget.allowed) {
        return NextResponse.json(
          {
            detail: {
              code: "PUBLIC_LLM_BUDGET_EXCEEDED",
              message: "今日全站公开 AI 体验额度已用尽，请明日再试或使用规则模式。",
            },
          },
          { status: 429 },
        );
      }
    }

    const rl = await checkRateLimit(`ip:${clientIp}`, {
      prefix: isMutatingOrCompute ? "qp:bff:public-compute" : "qp:bff:public",
      limit: isMutatingOrCompute ? 10 : 60,
      window: "1 m",
      failClosed: isMutatingOrCompute,
    });
    if (!rl.success) {
      return NextResponse.json(
        {
          detail: {
            code: "RATE_LIMITED",
            message: isMutatingOrCompute
              ? "公开计算请求过于频繁（上限 10 次/分钟），请稍后再试。"
              : "公开访问频率过高，请稍后重试。",
          },
        },
        {
          status: 429,
          headers: {
            "X-RateLimit-Limit": String(rl.limit),
            "X-RateLimit-Remaining": String(rl.remaining),
          },
        },
      );
    }
  }

  const backendBase = backendBaseUrl();
  const targetUrl = `${backendBase}/api/${pathStr}${req.nextUrl.search}`;

  const forwardHeaders = new Headers();
  const contentType = req.headers.get("content-type");
  if (contentType) forwardHeaders.set("content-type", contentType);
  const accept = req.headers.get("accept");
  if (accept) forwardHeaders.set("accept", accept);
  const inboundReqId = req.headers.get("x-request-id")?.trim();
  if (inboundReqId && inboundReqId.length <= 128 && !/[\r\n]/.test(inboundReqId)) {
    forwardHeaders.set("x-request-id", inboundReqId);
  }

  // Strip any client-supplied internal headers and attach authoritative server-side credentials.
  if (runtimeMode === "local_research") {
    forwardHeaders.set("X-QuantPilot-User-Role", "local_owner");
    if (req.headers.has("origin")) {
      const reqOrigin = req.headers.get("origin");
      if (reqOrigin !== null) {
        forwardHeaders.set("origin", reqOrigin);
      }
    }
    if (hasValidLocalToken) {
      forwardHeaders.set("X-QuantPilot-Local-Token", localSessionToken);
    }
  } else {
    forwardHeaders.set("X-QuantPilot-User-Role", admin ? "admin" : "public");
    if (serviceSecret) {
      forwardHeaders.set("X-QuantPilot-Service-Secret", serviceSecret);
    }
    if (hasValidLocalToken) {
      forwardHeaders.set("X-QuantPilot-Local-Token", localSessionToken);
    }
  }
  applyCloudflareAccessHeaders(forwardHeaders);

  const canUseEdgeSnapshotFallback =
    runtimeMode === "cloud" && method === "GET" && !admin;
  const cloudBackendDisconnected =
    runtimeMode === "cloud" && isLoopbackBackendUrl(backendBase);

  const respondEdgeOffline = async () => {
    if (canUseEdgeSnapshotFallback) {
      const snap = await tryReadEdgeSnapshotFallback(pathStr, {
        searchParams: req.nextUrl.searchParams,
        requestOrigin: req.nextUrl.origin,
      });
      if (snap) {
        return NextResponse.json(snap.data, {
          status: 200,
          headers: {
            "cache-control": "public, max-age=15, s-maxage=30, stale-while-revalidate=120",
            "x-quantpilot-edge-fallback": snap.source,
            "x-quantpilot-data-stale": "true",
          },
        });
      }
    }
    return NextResponse.json(
      {
        detail: {
          code: "LOCAL_ENGINE_OFFLINE",
          message: "本地量化引擎当前未连接，且该接口无可用公开离线快照。",
          offline: true,
          market: req.nextUrl.searchParams.get("market") || undefined,
        },
      },
      {
        status: 503,
        headers: {
          "cache-control": "no-store",
          "x-quantpilot-edge-fallback": "unavailable",
        },
      },
    );
  };

  if (cloudBackendDisconnected) {
    return respondEdgeOffline();
  }

  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer().catch(() => undefined);

  try {
    const isSseRoute =
      (req.headers.get("accept") || "").includes("text/event-stream") ||
      (path[0] === "market" && path[1] === "stream");
    const isLongRoute =
      path[0] === "jobs" ||
      (path[0] === "reports" && path[1] === "daily" && path[2] === "generate") ||
      (path[0] === "monitor" && path[1] === "scan") ||
      (path[0] === "engine" &&
        (path[1] === "autopilot" ||
          path[1] === "copilot" ||
          path[1] === "quant-analysis" ||
          path[1] === "deployments" ||
          path[1] === "backtest" ||
          path[1] === "evolution" ||
          path[1] === "factors")) ||
      (path[0] === "strategy-lab" && (path[1] === "verify" || path[1] === "arena" || path[1] === "rd"));
    const upstreamTimeoutMs =
      runtimeMode === "cloud" && canUseEdgeSnapshotFallback && !isSseRoute && !isLongRoute
        ? 3_200
        : isSseRoute
          ? 36_000
          : isLongRoute
            ? 90_000
            : 45_000;
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(upstreamTimeoutMs),
    });

    if (canUseEdgeSnapshotFallback && EDGE_FALLBACK_STATUSES.has(upstream.status)) {
      return respondEdgeOffline();
    }

    const respContentType = upstream.headers.get("content-type") || "";
    if (respContentType.includes("text/event-stream") && upstream.body) {
      return new NextResponse(upstream.body, {
        status: upstream.status,
        headers: {
          "content-type": respContentType,
          "cache-control": "no-cache, no-transform",
          connection: "keep-alive",
          "x-accel-buffering": "no",
        },
      });
    }

    const respBody = await upstream.arrayBuffer();
    const respHeaders = new Headers();
    if (respContentType) {
      respHeaders.set("content-type", respContentType);
    }
    for (const hdrName of ["x-request-id", "x-trace-id", "content-disposition"]) {
      const val = upstream.headers.get(hdrName);
      if (val) respHeaders.set(hdrName, val);
    }
    respHeaders.set("cache-control", "no-store");

    return new NextResponse([204, 205, 304].includes(upstream.status) ? null : respBody, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch {
    if (runtimeMode === "cloud") {
      return respondEdgeOffline();
    }
    return NextResponse.json(
      {
        detail: {
          code: "BACKEND_UNREACHABLE",
          message: "量化引擎暂不可达，请稍后重试。",
        },
      },
      { status: 502 },
    );
  }
}

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}

export async function POST(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}

export async function PUT(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}

export async function PATCH(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}

export async function DELETE(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  return proxyRequest(req, ctx);
}

export async function OPTIONS(req: NextRequest, _ctx: { params: Promise<{ path: string[] }> }) {
  const runtimeMode = resolveServerRuntimeMode();
  if (runtimeMode === "local_research" && req.headers.has("origin")) {
    if (!isValidLoopbackOrigin(req.headers.get("origin"))) {
      return NextResponse.json(
        { detail: "ORIGIN_FORBIDDEN", code: "ORIGIN_FORBIDDEN" },
        { status: 403 },
      );
    }
  }
  return new NextResponse(null, {
    status: 204,
    headers: { "cache-control": "no-store" },
  });
}
