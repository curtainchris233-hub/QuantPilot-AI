/**
 * Cloudflare Edge Tunnel Access Headers & R2 Read-Only Snapshot Fallback (Scheme A).
 *
 * When the local primary workstation is asleep or Cloudflare Named Tunnel returns
 * an origin-unreachable status (502/503/504/521-524/530), public read-only GET
 * endpoints automatically fall back to desensitized JSON snapshots published to
 * Cloudflare R2, returning truthful snapshot timestamps and never fabricating live data.
 */

export const EDGE_SNAPSHOT_ROUTE_MAP: Readonly<Record<string, string>> = Object.freeze({
  "workbench/bootstrap": "snapshots/edge/workbench_bootstrap.json",
  "workbench/pulse": "snapshots/edge/workbench_pulse.json",
  "market/overview": "snapshots/edge/market_overview.json",
  "engine/autopilot/status": "snapshots/edge/autopilot_status.json",
  "reports/daily/latest": "snapshots/edge/daily_brief_latest.json",
  "intelligence/brief/latest": "snapshots/edge/daily_brief_latest.json",
  "engine/formal-signals": "snapshots/edge/formal_signals.json",
  "signals/formal": "snapshots/edge/formal_signals.json",
});

export const EDGE_FALLBACK_STATUSES: ReadonlySet<number> = new Set([
  502,
  503,
  504,
  521,
  522,
  523,
  524,
  530,
]);

export function resolveEdgeSnapshotKey(pathStr: string): string | null {
  const normalized = pathStr.replace(/^\/+|\/+$/g, "");
  return EDGE_SNAPSHOT_ROUTE_MAP[normalized] ?? null;
}

export function applyCloudflareAccessHeaders(headers: Headers): Headers {
  const clientId = process.env.CF_ACCESS_CLIENT_ID?.trim();
  const clientSecret = process.env.CF_ACCESS_CLIENT_SECRET?.trim();
  if (clientId && clientSecret) {
    headers.set("CF-Access-Client-Id", clientId);
    headers.set("CF-Access-Client-Secret", clientSecret);
  }
  return headers;
}

export async function tryReadEdgeSnapshotFallback(
  pathStr: string,
  opts?: { fetchImpl?: typeof fetch; timeoutMs?: number },
): Promise<Record<string, unknown> | null> {
  const key = resolveEdgeSnapshotKey(pathStr);
  if (!key) return null;

  const baseUrl = process.env.R2_SNAPSHOT_BASE_URL?.trim().replace(/\/+$/, "");
  if (!baseUrl) return null;

  const fetchFn = opts?.fetchImpl ?? fetch;
  const timeoutMs = opts?.timeoutMs ?? 3_000;
  try {
    const resp = await fetchFn(`${baseUrl}/${key}`, {
      method: "GET",
      headers: { accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!resp.ok) return null;
    const data: unknown = await resp.json();
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      return null;
    }
    return data as Record<string, unknown>;
  } catch {
    return null;
  }
}
