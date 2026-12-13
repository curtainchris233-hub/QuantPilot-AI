/**
 * QuantPilot AI 2.0 — Anti-Lookahead Replay Barrier & Multi-Window Sync Context
 *
 * Enforces `available_at_utc <= replayCutoffUtc` across all panes and synchronizes
 * `{ symbol, timeframe, crosshairTsUtc, replayCutoffUtc }` over `BroadcastChannel('qp_terminal_sync_v2')`
 * between Electron primary/secondary chart windows and browser tabs.
 */

import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { DEFAULT_SYMBOL, sanitizeSymbolParam } from "./router";

export type ResearchTimeframe = "15m" | "1h" | "4h" | "1d" | "1w";

export const TERMINAL_SYNC_CHANNEL = "qp_terminal_sync_v2";

export interface TerminalSyncMessage {
  readonly senderId: string;
  readonly kind: "symbol" | "timeframe" | "crosshair" | "replay";
  readonly symbol?: string;
  readonly timeframe?: ResearchTimeframe;
  readonly crosshairTsUtc?: string | null;
  readonly replayActive?: boolean;
  readonly replayCutoffUtc?: string | null;
  readonly sentAtMs: number;
}

export interface ReplayBarrierContextValue {
  readonly activeSymbol: string;
  readonly activeTimeframe: ResearchTimeframe;
  readonly splitMode: boolean;
  readonly replayActive: boolean;
  readonly replayCutoffUtc: string | null;
  readonly crosshairTsUtc: string | null;
  readonly syncSymbol: (symbol: string, broadcast?: boolean) => void;
  readonly syncTimeframe: (tf: ResearchTimeframe, broadcast?: boolean) => void;
  readonly setSplitMode: (split: boolean) => void;
  readonly syncCrosshair: (tsUtc: string | null, broadcast?: boolean) => void;
  readonly enterReplay: (cutoffUtc?: string | null, broadcast?: boolean) => void;
  readonly exitReplay: (broadcast?: boolean) => void;
  readonly toggleReplay: (defaultCutoffUtc?: string | null) => void;
  readonly setReplayCutoffUtc: (cutoffUtc: string | null, broadcast?: boolean) => void;
  readonly stepReplay: (delta: -1 | 1, sortedTimestamps: readonly string[]) => string | null;
}

/**
 * Pure anti-lookahead visibility check (`available_at_utc <= replayCutoffUtc`).
 */
export function isBarVisibleAtCutoff(
  barAvailableAtUtc: string | null | undefined,
  replayCutoffUtc: string | null | undefined,
): boolean {
  if (!replayCutoffUtc) return true;
  if (!barAvailableAtUtc) return false;
  const barMs = Date.parse(barAvailableAtUtc);
  const cutMs = Date.parse(replayCutoffUtc);
  if (!Number.isFinite(barMs) || !Number.isFinite(cutMs)) {
    return barAvailableAtUtc <= replayCutoffUtc;
  }
  return barMs <= cutMs;
}

const ReplayBarrierContext = createContext<ReplayBarrierContextValue | null>(null);

function makeSenderId(): string {
  return `qp_${Math.random().toString(36).slice(2, 10)}_${Date.now().toString(36)}`;
}

export function ReplayBarrierProvider({
  children,
  initialSymbol = DEFAULT_SYMBOL,
  initialTimeframe = "1d",
  initialReplayCutoffUtc = null,
}: {
  children: React.ReactNode;
  initialSymbol?: string;
  initialTimeframe?: ResearchTimeframe;
  initialReplayCutoffUtc?: string | null;
}) {
  const senderIdRef = useRef<string>(makeSenderId());
  const channelRef = useRef<BroadcastChannel | null>(null);

  const [activeSymbol, setActiveSymbol] = useState<string>(() =>
    sanitizeSymbolParam(initialSymbol, DEFAULT_SYMBOL),
  );
  const [activeTimeframe, setActiveTimeframe] = useState<ResearchTimeframe>(initialTimeframe);
  const [splitMode, setSplitMode] = useState<boolean>(false);
  const [replayCutoffUtc, setReplayCutoffState] = useState<string | null>(initialReplayCutoffUtc);
  const [replayActive, setReplayActive] = useState<boolean>(Boolean(initialReplayCutoffUtc));
  const [crosshairTsUtc, setCrosshairState] = useState<string | null>(null);

  const postSync = useCallback((msg: Omit<TerminalSyncMessage, "senderId" | "sentAtMs">) => {
    const ch = channelRef.current;
    if (!ch) return;
    try {
      const payload: TerminalSyncMessage = {
        ...msg,
        senderId: senderIdRef.current,
        sentAtMs: Date.now(),
      };
      ch.postMessage(payload);
    } catch {
      // Channel closed or unavailable
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") {
      return;
    }
    const ch = new BroadcastChannel(TERMINAL_SYNC_CHANNEL);
    channelRef.current = ch;

    ch.onmessage = (event: MessageEvent<TerminalSyncMessage>) => {
      const msg = event.data;
      if (!msg || typeof msg !== "object" || msg.senderId === senderIdRef.current) return;
      if (msg.kind === "symbol" && typeof msg.symbol === "string") {
        setActiveSymbol(sanitizeSymbolParam(msg.symbol, DEFAULT_SYMBOL));
      } else if (msg.kind === "timeframe" && msg.timeframe) {
        setActiveTimeframe(msg.timeframe);
      } else if (msg.kind === "crosshair") {
        setCrosshairState(msg.crosshairTsUtc ?? null);
      } else if (msg.kind === "replay") {
        setReplayActive(Boolean(msg.replayActive));
        setReplayCutoffState(msg.replayCutoffUtc ?? null);
      }
    };

    return () => {
      ch.close();
      channelRef.current = null;
    };
  }, []);

  const syncSymbol = useCallback(
    (symbol: string, broadcast = true) => {
      const clean = sanitizeSymbolParam(symbol, DEFAULT_SYMBOL);
      setActiveSymbol(clean);
      if (broadcast) {
        postSync({ kind: "symbol", symbol: clean });
      }
    },
    [postSync],
  );

  const syncTimeframe = useCallback(
    (tf: ResearchTimeframe, broadcast = true) => {
      setActiveTimeframe(tf);
      if (broadcast) {
        postSync({ kind: "timeframe", timeframe: tf });
      }
    },
    [postSync],
  );

  const syncCrosshair = useCallback(
    (tsUtc: string | null, broadcast = true) => {
      setCrosshairState(tsUtc);
      if (broadcast) {
        postSync({ kind: "crosshair", crosshairTsUtc: tsUtc });
      }
    },
    [postSync],
  );

  const setReplayCutoffUtc = useCallback(
    (cutoffUtc: string | null, broadcast = true) => {
      setReplayCutoffState(cutoffUtc);
      const active = Boolean(cutoffUtc);
      setReplayActive(active);
      if (broadcast) {
        postSync({ kind: "replay", replayActive: active, replayCutoffUtc: cutoffUtc });
      }
    },
    [postSync],
  );

  const enterReplay = useCallback(
    (cutoffUtc?: string | null, broadcast = true) => {
      const resolvedCutoff = cutoffUtc ?? replayCutoffUtc ?? null;
      setReplayActive(true);
      setReplayCutoffState(resolvedCutoff);
      if (broadcast) {
        postSync({ kind: "replay", replayActive: true, replayCutoffUtc: resolvedCutoff });
      }
    },
    [postSync, replayCutoffUtc],
  );

  const exitReplay = useCallback(
    (broadcast = true) => {
      setReplayActive(false);
      setReplayCutoffState(null);
      if (broadcast) {
        postSync({ kind: "replay", replayActive: false, replayCutoffUtc: null });
      }
    },
    [postSync],
  );

  const toggleReplay = useCallback(
    (defaultCutoffUtc?: string | null) => {
      if (replayActive) {
        exitReplay(true);
      } else {
        enterReplay(defaultCutoffUtc ?? null, true);
      }
    },
    [enterReplay, exitReplay, replayActive],
  );

  const stepReplay = useCallback(
    (delta: -1 | 1, sortedTimestamps: readonly string[]): string | null => {
      if (!sortedTimestamps.length) return null;
      let idx = sortedTimestamps.length - 1;
      if (replayCutoffUtc) {
        const exact = sortedTimestamps.indexOf(replayCutoffUtc);
        if (exact >= 0) {
          idx = exact;
        } else {
          idx = sortedTimestamps.findIndex((ts) => ts > replayCutoffUtc) - 1;
          if (idx < 0) idx = sortedTimestamps.length - 1;
        }
      }
      const nextIdx = Math.max(0, Math.min(sortedTimestamps.length - 1, idx + delta));
      const nextCutoff = sortedTimestamps[nextIdx];
      setReplayCutoffUtc(nextCutoff, true);
      return nextCutoff;
    },
    [replayCutoffUtc, setReplayCutoffUtc],
  );

  const value = useMemo<ReplayBarrierContextValue>(
    () => ({
      activeSymbol,
      activeTimeframe,
      splitMode,
      replayActive,
      replayCutoffUtc,
      crosshairTsUtc,
      syncSymbol,
      syncTimeframe,
      setSplitMode,
      syncCrosshair,
      enterReplay,
      exitReplay,
      toggleReplay,
      setReplayCutoffUtc,
      stepReplay,
    }),
    [
      activeSymbol,
      activeTimeframe,
      splitMode,
      replayActive,
      replayCutoffUtc,
      crosshairTsUtc,
      syncSymbol,
      syncTimeframe,
      syncCrosshair,
      enterReplay,
      exitReplay,
      toggleReplay,
      setReplayCutoffUtc,
      stepReplay,
    ],
  );

  return <ReplayBarrierContext.Provider value={value}>{children}</ReplayBarrierContext.Provider>;
}

export function useReplayBarrier(): ReplayBarrierContextValue {
  const ctx = useContext(ReplayBarrierContext);
  if (!ctx) {
    throw new Error("useReplayBarrier must be used inside <ReplayBarrierProvider>");
  }
  return ctx;
}
