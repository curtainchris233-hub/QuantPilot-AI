import { fetchWorkbenchPulse, type MarketSession } from "@/lib/api";

export const MARKET_SESSION_QUERY_KEY = ["shell", "market-sessions"] as const;
export const MARKET_SESSION_REFRESH_MS = 60_000;

export function extractAuthoritativeMarketSessions(
  pulse: { sessions?: MarketSession[]; all_sessions?: MarketSession[] } | null | undefined,
): MarketSession[] | null {
  const all = Array.isArray(pulse?.all_sessions) ? pulse.all_sessions : [];
  const base = Array.isArray(pulse?.sessions) ? pulse.sessions : [];
  const sessions = all.length > 0 ? all : base;
  return sessions.length > 0 ? sessions : null;
}

export async function fetchAuthoritativeMarketSessions(opts?: {
  signal?: AbortSignal;
}): Promise<MarketSession[]> {
  const pulse = await fetchWorkbenchPulse(false, opts);
  const sessions = extractAuthoritativeMarketSessions(pulse);
  if (!sessions) {
    throw new Error("交易所日历暂未返回可用的真实交易时段。");
  }
  return sessions;
}
