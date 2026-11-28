import { NextRequest, NextResponse } from "next/server";
import { getServerSession, isAdminSession } from "@/lib/auth";
import { checkRateLimit } from "@/lib/redis";

export const dynamic = "force-dynamic";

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
]);

function getClientIp(req: NextRequest): string {
  const fwd = req.headers.get("x-forwarded-for");
  if (fwd) {
    const first = fwd.split(",")[0]?.trim();
    if (first) return first;
  }
  return req.headers.get("x-real-ip")?.trim() || "127.0.0.1";
}

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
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
  if (rootSegment === "session" && path.length === 1 && req.method.toUpperCase() === "GET") {
    const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
    const session = serviceSecret ? await getServerSession(req.headers) : null;
    const admin = isAdminSession(session);
    if (serviceSecret) {
      return NextResponse.json(
        {
          gateway_auth_enabled: true,
          role: admin ? "admin" : "public",
          can_access_private: admin,
          can_mutate: admin,
          access_tier: admin ? "ADMIN" : "PUBLIC_READ_ONLY",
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

    // Local dev mode without frontend INTERNAL_SERVICE_SECRET: verify if backend enforces gateway auth
    const backendBase = (
      process.env.BACKEND_URL ||
      process.env.INTERNAL_API_BASE_URL ||
      "http://127.0.0.1:8000"
    ).replace(/\/+$/, "");
    try {
      const probe = await fetch(`${backendBase}/api/settings/reachability`, {
        cache: "no-store",
        signal: AbortSignal.timeout(3_000),
      });
      if (probe.ok) {
        const data = (await probe.json()) as {
          gateway_auth_enabled?: boolean;
          viewer_role?: string;
        };
        const backendAuth = Boolean(data.gateway_auth_enabled);
        const canPriv = !backendAuth || data.viewer_role === "admin";
        return NextResponse.json(
          {
            gateway_auth_enabled: backendAuth,
            role: canPriv ? (backendAuth ? "admin" : "local_owner") : "public",
            can_access_private: canPriv,
            can_mutate: canPriv,
            access_tier: !backendAuth ? "LOCAL_DEV" : canPriv ? "ADMIN" : "PUBLIC_READ_ONLY",
            user: null,
          },
          { headers: { "cache-control": "no-store" } },
        );
      }
    } catch {
      /* backend offline — fall back to local_owner capabilities so real offline state surfaces cleanly */
    }
    return NextResponse.json(
      {
        gateway_auth_enabled: false,
        role: "local_owner",
        can_access_private: true,
        can_mutate: true,
        access_tier: "LOCAL_DEV",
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
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  const session = serviceSecret ? await getServerSession(req.headers) : null;
  const admin = isAdminSession(session);

  if (admin && method !== "GET" && method !== "HEAD") {
    const site = process.env.BETTER_AUTH_URL?.trim() || req.nextUrl.origin;
    if (req.headers.get("origin") !== new URL(site).origin) {
      return NextResponse.json(
        { detail: { code: "ORIGIN_REQUIRED", message: "请从 QuantPilot 网页提交操作。" } },
        { status: 403 },
      );
    }
  }

  if (serviceSecret && !admin) {
    const rl = await checkRateLimit(`ip:${getClientIp(req)}`, {
      prefix: "qp:bff:public",
      limit: 60,
      window: "1 m",
    });
    if (!rl.success) {
      return NextResponse.json(
        {
          detail: {
            code: "RATE_LIMITED",
            message: "公开访问频率过高，请稍后重试。",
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

  const backendBase = (
    process.env.BACKEND_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
  const targetUrl = `${backendBase}/api/${pathStr}${req.nextUrl.search}`;

  const forwardHeaders = new Headers();
  const contentType = req.headers.get("content-type");
  if (contentType) forwardHeaders.set("content-type", contentType);
  const accept = req.headers.get("accept");
  if (accept) forwardHeaders.set("accept", accept);

  // Strip any client-supplied internal headers and attach authoritative BFF credentials.
  forwardHeaders.set("X-QuantPilot-User-Role", admin ? "admin" : "public");
  if (serviceSecret) {
    forwardHeaders.set("X-QuantPilot-Service-Secret", serviceSecret);
  }

  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer().catch(() => undefined);

  try {
    const isSseRoute =
      (req.headers.get("accept") || "").includes("text/event-stream") ||
      (path[0] === "market" && path[1] === "stream");
    const isLongRoute =
      (path[0] === "reports" && path[1] === "daily" && path[2] === "generate") ||
      (path[0] === "monitor" && path[1] === "scan") ||
      (path[0] === "strategy-lab" && (path[1] === "verify" || path[1] === "arena" || path[1] === "rd"));
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(isSseRoute ? 36_000 : isLongRoute ? 90_000 : 45_000),
    });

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
    respHeaders.set("cache-control", "no-store");

    return new NextResponse([204, 205, 304].includes(upstream.status) ? null : respBody, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch {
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
