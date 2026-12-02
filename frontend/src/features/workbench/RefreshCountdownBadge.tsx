"use client";

import { useEffect, useState } from "react";

/**
 * Isolated 1-second auto-refresh countdown pill.
 * Keeps its own timer state so ticking once per second NEVER triggers full re-renders
 * of the surrounding Home Workbench (market pulse, shadow cockpit, watchlist, macro, news).
 */
export function RefreshCountdownBadge({
  rhythm,
  resetNonce,
  onTriggerRefresh,
}: {
  rhythm: number;
  resetNonce: number;
  onTriggerRefresh: () => void;
}) {
  const [countdown, setCountdown] = useState<number>(rhythm || 60);

  useEffect(() => {
    if (rhythm === 0) return;
    let remaining = rhythm;
    setCountdown(remaining);
    const id = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      remaining -= 1;
      if (remaining <= 0) {
        remaining = rhythm;
        setCountdown(rhythm);
        onTriggerRefresh();
      } else {
        setCountdown(remaining);
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [rhythm, resetNonce, onTriggerRefresh]);

  if (rhythm <= 0) return null;

  return (
    <span className="num min-w-[26px] text-center text-[10px] text-muted" aria-live="off">
      {countdown}s
    </span>
  );
}
