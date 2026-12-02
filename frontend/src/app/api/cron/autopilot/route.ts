import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const maxDuration = 60;

/**
 * Vercel Daily Cron Handler (`0 0 * * *` -> 08:00 BJT).
 * Wakes the live FastAPI engine (`POST /api/engine/autopilot/cron-tick`) to step the
 * 50/30/20 Autonomous Shadow Fleet and dispatch the 08:00 BJT Action Brief via Resend.
 */
export async function GET(req: NextRequest) {
  const cronSecret = process.env.CRON_SECRET?.trim();
  if (cronSecret) {
    const authHeader = req.headers.get("authorization");
    if (authHeader !== `Bearer ${cronSecret}`) {
      return NextResponse.json(
        { ok: false, error: "CRON_UNAUTHORIZED" },
        { status: 401 },
      );
    }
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
    "X-QuantPilot-User-Role": "public",
  });
  const serviceSecret = process.env.INTERNAL_SERVICE_SECRET?.trim();
  if (serviceSecret) {
    headers.set("X-QuantPilot-Service-Secret", serviceSecret);
  }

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
