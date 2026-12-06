/**
 * Cloudflare Edge Tunnel Access Headers & Read-Only Offline Snapshot Fallback (Scheme A).
 *
 * When the local primary workstation is asleep or Cloudflare Named Tunnel returns
 * an origin-unreachable status (502/503/504/521-524/530), public read-only GET
 * endpoints automatically fall back within <=5s to desensitized JSON snapshots
 * (Cloudflare R2 when configured, or static edge snapshot assets bundled with the Worker),
 * always returning truthful snapshot timestamps and STALE markings, never fabricating live data.
 */

export const EDGE_SNAPSHOT_ROUTE_MAP: Readonly<Record<string, string>> = Object.freeze({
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

export function resolveEdgeSnapshotKey(pathStr: string, searchParams?: URLSearchParams): string | null {
  const normalized = pathStr.replace(/^\/+|\/+$/g, "");
  if (normalized === "market/sectors") {
    const rawMarket = (searchParams?.get("market") || "us").trim().toLowerCase();
    const normMarket =
      rawMarket === "a_share" ? "cn" : rawMarket === "hk_equity" ? "hk" : rawMarket === "us_equity" ? "us" : rawMarket;
    return EDGE_SNAPSHOT_ROUTE_MAP[`market/sectors:${normMarket}`] ?? EDGE_SNAPSHOT_ROUTE_MAP["market/sectors"];
  }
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

export function isLoopbackBackendUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "::1";
  } catch {
    return true;
  }
}

export async function tryReadEdgeSnapshotFallback(
  pathStr: string,
  opts?: {
    fetchImpl?: typeof fetch;
    timeoutMs?: number;
    searchParams?: URLSearchParams;
    requestOrigin?: string;
  },
): Promise<{ data: Record<string, unknown>; source: "r2-snapshot" | "edge-static-snapshot" } | null> {
  const key = resolveEdgeSnapshotKey(pathStr, opts?.searchParams);
  if (!key) return null;

  const fetchFn = opts?.fetchImpl ?? fetch;
  const timeoutMs = opts?.timeoutMs ?? 1_500;
  const candidates: Array<{ url: string; source: "r2-snapshot" | "edge-static-snapshot" }> = [];

  const r2BaseUrl = process.env.R2_SNAPSHOT_BASE_URL?.trim().replace(/\/+$/, "");
  if (r2BaseUrl) {
    candidates.push({ url: `${r2BaseUrl}/${key}`, source: "r2-snapshot" });
  }
  const origin = opts?.requestOrigin?.trim().replace(/\/+$/, "");
  if (origin && /^https?:\/\//i.test(origin)) {
    candidates.push({ url: `${origin}/${key}`, source: "edge-static-snapshot" });
  }

  for (const cand of candidates) {
    try {
      const resp = await fetchFn(cand.url, {
        method: "GET",
        headers: { accept: "application/json" },
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!resp.ok) continue;
      const data: unknown = await resp.json();
      if (!data || typeof data !== "object" || Array.isArray(data)) {
        continue;
      }
      const record = { ...(data as Record<string, unknown>) };
      record.edge_snapshot = true;
      record.offline_snapshot = true;
      if (!record.quality_status) record.quality_status = "STALE";
      if (!record.snapshot_status) record.snapshot_status = "STALE_SNAPSHOT";
      if (!record.stale_notice_zh) {
        record.stale_notice_zh = "本地计算服务已断开，当前展示最近一次公开脱敏离线快照。";
      }
      return { data: record, source: cand.source };
    } catch {
      continue;
    }
  }
  return null;
}
