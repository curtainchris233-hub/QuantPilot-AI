import { NextRequest, NextResponse } from "next/server";
import { getServerSession, isAdminSession } from "@/lib/auth";
import { checkRateLimit } from "@/lib/redis";

export const dynamic = "force-dynamic";

const ALLOWED_PREFIXES = new Set([
  "workbench",
  "alerts",
  "intelligence",
  "trend",
  "trading",
  "research",
  "market",
  "scoring",
  "signals",
  "backtest",
  "screener",
  "settings",
]);

// Stateless read-only compute POSTs allowed for public demo visitors (still rate-limited).
const PUBLIC_READONLY_POST_PATHS = [
  "screener/scan",
  "backtest/run",
  "scoring/custom-evaluate",
];

function isPublicReadonlyPost(pathStr: string): boolean {
  if (PUBLIC_READONLY_POST_PATHS.includes(pathStr)) return true;
  if (pathStr.startsWith("signals/generate-plan/")) return true;
  return false;
}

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
  if (!ALLOWED_PREFIXES.has(rootSegment)) {
    return NextResponse.json(
      { detail: { code: "FORBIDDEN_PREFIX", message: "不支持的后端路由前缀。" } },
      { status: 404 },
    );
  }

  const pathStr = path.join("/");
  const method = req.method.toUpperCase();
  const scope = req.nextUrl.searchParams.get("scope")?.toUpperCase();
  const forceRegen = req.nextUrl.searchParams.get("force_regenerate")?.toLowerCase() === "true";

  const session = await getServerSession(req.headers);
  const admin = isAdminSession(session);

  const requiresAdmin =
    scope === "PRIVATE_OWNER" ||
    (pathStr === "signals/daily-brief" && forceRegen) ||
    method === "PUT" ||
    method === "PATCH" ||
    method === "DELETE" ||
    (method === "POST" && !isPublicReadonlyPost(pathStr));

  if (requiresAdmin && !admin) {
    return NextResponse.json(
      {
        detail: {
          code: "UNAUTHORIZED",
          message: "该操作或私有账户视角需要管理员登录后才能执行。",
        },
      },
      { status: 401 },
    );
  }

  if (!admin) {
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
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  if (serviceSecret) {
    forwardHeaders.set("X-QuantPilot-Service-Secret", serviceSecret);
  }

  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer().catch(() => undefined);

  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body: body && body.byteLength > 0 ? body : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(45_000),
    });

    const respBody = await upstream.arrayBuffer();
    const respHeaders = new Headers();
    const respContentType = upstream.headers.get("content-type");
    if (respContentType) {
      respHeaders.set("content-type", respContentType);
    }
    respHeaders.set("cache-control", "no-store");

    return new NextResponse(respBody, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch (err) {
    return NextResponse.json(
      {
        detail: {
          code: "BACKEND_UNREACHABLE",
          message:
            err instanceof Error
              ? `量化引擎连接失败：${err.message}`
              : "量化引擎服务不可达，请确认后端已启动。",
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
