"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Quote } from "@/lib/api";

export type UseQuoteStreamOptions = {
  enabled?: boolean;
  intervalSeconds?: number;
  maxEvents?: number;
};

type SseQuotesBurst = {
  seq: number;
  max_events: number;
  as_of: string;
  quotes: Quote[];
};

/**
 * Lightweight serverless-safe SSE quote stream hook (`/api/qp/market/stream`).
 * - Connects via native `EventSource` for up to 12 symbols at a time.
 * - Each server burst runs bounded (`maxEvents * intervalSeconds` ~ 24s) and emits
 *   `event: end`, where this hook cleanly closes and re-opens the next burst without
 *   hitting serverless 504 timeouts or browser error noise.
 * - Automatically pauses when `document.hidden` (`visibilitychange`) and resumes on focus.
 * - Gracefully degrades (`degraded = true`, `connected = false`) after repeated errors.
 */
export function useQuoteStream(
  symbols: string[],
  options: UseQuoteStreamOptions = {},
): {
  quotes: Record<string, Quote>;
  connected: boolean;
  degraded: boolean;
  lastEventAt: string | null;
} {
  const { enabled = true, intervalSeconds = 4, maxEvents = 6 } = options;
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [connected, setConnected] = useState(false);
  const [degraded, setDegraded] = useState(false);
  const [lastEventAt, setLastEventAt] = useState<string | null>(null);

  const symbolsKey = useMemo(() => {
    const uniq = Array.from(
      new Set(
        symbols
          .map((s) => (s || "").trim().toUpperCase())
          .filter((s) => s && !s.startsWith("^"))
          .slice(0, 12),
      ),
    );
    return uniq.join(",");
  }, [symbols]);

  const errorCountRef = useRef(0);

  useEffect(() => {
    if (!enabled || !symbolsKey || typeof window === "undefined" || typeof EventSource === "undefined") {
      setConnected(false);
      return;
    }

    let disposed = false;
    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;

    const clearTimer = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const closeSource = () => {
      if (es) {
        es.close();
        es = null;
      }
    };

    const connect = () => {
      clearTimer();
      closeSource();
      if (disposed || document.hidden) {
        setConnected(false);
        return;
      }

      const qs = new URLSearchParams({
        symbols: symbolsKey,
        interval: String(intervalSeconds),
        max_events: String(maxEvents),
      });
      const source = new EventSource(`/api/qp/market/stream?${qs.toString()}`);
      es = source;

      source.addEventListener("quotes", (ev) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse((ev as MessageEvent).data) as SseQuotesBurst;
          errorCountRef.current = 0;
          setConnected(true);
          setDegraded(false);
          if (parsed.as_of) setLastEventAt(parsed.as_of);
          if (Array.isArray(parsed.quotes) && parsed.quotes.length > 0) {
            setQuotes((prev) => {
              const next = { ...prev };
              for (const q of parsed.quotes) {
                if (q && q.symbol && q.quality_status !== "UNAVAILABLE" && typeof q.price === "number" && q.price > 0) {
                  next[q.symbol.toUpperCase()] = q;
                }
              }
              return next;
            });
          }
        } catch {
          /* ignore malformed frame */
        }
      });

      source.addEventListener("end", () => {
        closeSource();
        if (disposed || document.hidden) return;
        // Cleanly cycle into next bounded burst after 1.5s
        reconnectTimer = window.setTimeout(connect, 1500);
      });

      source.onerror = () => {
        closeSource();
        if (disposed) return;
        setConnected(false);
        errorCountRef.current += 1;
        if (errorCountRef.current >= 3) {
          setDegraded(true);
          return;
        }
        const backoffMs = Math.min(20_000, 3500 * errorCountRef.current);
        reconnectTimer = window.setTimeout(connect, backoffMs);
      };
    };

    errorCountRef.current = 0;
    setDegraded(false);
    connect();

    const onVisibilityChange = () => {
      if (document.hidden) {
        clearTimer();
        closeSource();
        setConnected(false);
      } else if (!disposed && errorCountRef.current < 3) {
        connect();
      }
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", onVisibilityChange);
      clearTimer();
      closeSource();
    };
  }, [enabled, symbolsKey, intervalSeconds, maxEvents]);

  return { quotes, connected, degraded, lastEventAt };
}
