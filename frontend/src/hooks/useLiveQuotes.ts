"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchBatchQuotes, type Quote } from "@/lib/api";

export type UseLiveQuotesOptions = {
  /** Poll interval while tab is visible (ms). Defaults to 30s. */
  intervalMs?: number;
  /** Disable polling when false. */
  enabled?: boolean;
};

/**
 * Visibility-aware batch live quote polling hook (OpenStock-inspired).
 * - Batches up to 30 symbols into a single `/api/market/quotes` call.
 * - Pauses automatically when the browser tab is hidden (`document.hidden`).
 * - Refreshes immediately when the user switches back to the tab.
 * - Avoids overlapping requests and cancels cleanly on unmount.
 */
export function useLiveQuotes(
  symbols: string[],
  options: UseLiveQuotesOptions = {},
): {
  quotes: Record<string, Quote>;
  lastUpdatedAt: string | null;
  refreshing: boolean;
  refreshNow: () => Promise<void>;
} {
  const { intervalMs = 30_000, enabled = true } = options;
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const normalizedKey = useMemo(() => {
    const uniq = Array.from(
      new Set(
        symbols
          .map((s) => s.trim().toUpperCase())
          .filter(Boolean)
          .slice(0, 30),
      ),
    );
    return uniq.join(",");
  }, [symbols]);

  const inFlightRef = useRef(false);
  const mountedRef = useRef(true);

  const refreshNow = useCallback(async () => {
    if (!enabled || !normalizedKey || inFlightRef.current) return;
    if (typeof document !== "undefined" && document.hidden) return;
    inFlightRef.current = true;
    setRefreshing(true);
    try {
      const list = normalizedKey.split(",").filter(Boolean);
      const data = await fetchBatchQuotes(list);
      if (!mountedRef.current) return;
      const next: Record<string, Quote> = {};
      for (const q of data) {
        if (q && q.symbol) {
          next[q.symbol.toUpperCase()] = q;
        }
      }
      setQuotes((prev) => ({ ...prev, ...next }));
      setLastUpdatedAt(new Date().toISOString());
    } catch {
      // Keep last known good quotes silently on transient polling error
    } finally {
      inFlightRef.current = false;
      if (mountedRef.current) setRefreshing(false);
    }
  }, [enabled, normalizedKey]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!enabled || !normalizedKey) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        void refreshNow();
      }
    }, Math.max(10_000, intervalMs));

    const onVisibility = () => {
      if (!document.hidden) {
        void refreshNow();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, normalizedKey, intervalMs, refreshNow]);

  return { quotes, lastUpdatedAt, refreshing, refreshNow };
}
