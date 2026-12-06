import crypto from "crypto";
import { NextRequest, NextResponse } from "next/server";
import { applyCloudflareAccessHeaders } from "@/lib/edgeSnapshots";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

const MIN_CRON_SECRET_LENGTH = 24;

function constantTimeBearerMatch(authHeader: string | null, expectedSecret: string): boolean {
  if (!authHeader) return false;
  const prefix = "Bearer ";
  if (!authHeader.startsWith(prefix)) return false;
  const provided = authHeader.slice(prefix.length).trim();
  if (!provided) return false;
  const a = crypto.createHash("sha256").update(provided, "utf8").digest();
  const b = crypto.createHash("sha256").update(expectedSecret, "utf8").digest();
  return crypto.timingSafeEqual(a, b);
}

/**
 * Vercel Daily Cron Handler (`0 0 * * *` -> 08:00 BJT).
 * Strictly Fail-Closed:
 * - Returns HTTP 503 if `CRON_SECRET` is unset or shorter than 24 characters.
 * - Verifies `Authorization: Bearer <CRON_SECRET>` using constant-time digest comparison (HTTP 401 on mismatch).
 * - Authenticates to the FastAPI engine with dedicated least-privilege `X-QuantPilot-User-Role: cron`.
 */
export async function GET(req: NextRequest) {
  const cronSecret = process.env.CRON_SECRET?.trim() || "";
  if (cronSecret.length < MIN_CRON_SECRET_LENGTH) {
    return NextResponse.json(
      {
        ok: false,
        error: "CRON_SECRET_NOT_CONFIGURED",
        message: "服务端尚未配置长度不少于 24 位的 CRON_SECRET，定时任务入口已按安全策略默认关闭。",
      },
      { status: 503, headers: { "cache-control": "no-store" } },
    );
  }

  if (!constantTimeBearerMatch(req.headers.get("authorization"), cronSecret)) {
    return NextResponse.json(
      { ok: false, error: "CRON_UNAUTHORIZED" },
      { status: 401, headers: { "cache-control": "no-store" } },
    );
  }

  const modeParam = req.nextUrl.searchParams.get("mode")?.trim().toLowerCase();
  const mode =
    modeParam === "autopilot" || modeParam === "if_stale"
      ? modeParam
      : "morning_brief";

  const backendBase = (
    process.env.BACKEND_URL ||
    process.env.INTERNAL_API_BASE_URL ||
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");

  const headers = new Headers({
    "content-type": "application/json",
    "X-QuantPilot-User-Role": "cron",
  });
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  if (serviceSecret) {
    headers.set("X-QuantPilot-Service-Secret", serviceSecret);
  }
  applyCloudflareAccessHeaders(headers);

  try {
    const resp = await fetch(`${backendBase}/api/engine/autopilot/cron-tick`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        mode,
        dispatch_email: true,
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(55_000),
    });
    const data = await resp.json().catch(() => ({}));
    return NextResponse.json(
      {
        ok: resp.ok,
        status: resp.status,
        triggered_mode: mode,
        result: data,
      },
      {
        status: resp.ok ? 200 : 502,
        headers: { "cache-control": "no-store" },
      },
    );
  } catch {
    return NextResponse.json(
      {
        ok: false,
        error: "ENGINE_CRON_UNREACHABLE",
      },
      {
        status: 502,
        headers: { "cache-control": "no-store" },
      },
    );
  }
}
