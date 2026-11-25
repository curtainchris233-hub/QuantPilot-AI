import { toNextJsHandler } from "better-auth/next-js";
import { NextResponse } from "next/server";
import { getAuth, isDbConfigured } from "@/lib/auth";

export const dynamic = "force-dynamic";

function unconfiguredResponse() {
  return NextResponse.json(
    {
      code: "AUTH_UNCONFIGURED",
      message: "账户登录暂不可用。访客仍可浏览公开行情与策略研究。",
    },
    { status: 503 },
  );
}

async function handleAuth(
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
  request: Request,
) {
  if (!isDbConfigured()) {
    return unconfiguredResponse();
  }
  const auth = getAuth();
  if (!auth) {
    return unconfiguredResponse();
  }
  const handlers = toNextJsHandler(auth);
  return handlers[method](request);
}

export async function GET(request: Request) {
  return handleAuth("GET", request);
}

export async function POST(request: Request) {
  return handleAuth("POST", request);
}

export async function PATCH(request: Request) {
  return handleAuth("PATCH", request);
}

export async function PUT(request: Request) {
  return handleAuth("PUT", request);
}

export async function DELETE(request: Request) {
  return handleAuth("DELETE", request);
}
