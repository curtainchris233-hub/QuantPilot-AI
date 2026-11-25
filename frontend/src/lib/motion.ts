"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Reactively tracks the OS/browser "prefers-reduced-motion: reduce" setting
 * so JS-driven animations (rAF number ticks, Recharts, smooth scrolls) obey it identically to CSS.
 */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setReduced(e.matches);
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);

  return reduced;
}

export type PresenceState = "entering" | "open" | "exiting";

/**
 * Interruptible mount + enter + exit lifecycle hook for modals, drawers, and popovers.
 * - Mounts immediately on `open=true`, then promotes `"entering" -> "open"` on double-rAF
 *   so the browser paints the initial transform/opacity before transitioning.
 * - Keeps DOM mounted during `"exiting"` for `exitMs`, and cancels exit smoothly if reopened mid-flight.
 */
export function usePresence(open: boolean, exitMs = 200): { mounted: boolean; state: PresenceState } {
  const reduced = usePrefersReducedMotion();
  const [mounted, setMounted] = useState(open);
  const [state, setState] = useState<PresenceState>(open ? "open" : "exiting");
  const mountedRef = useRef(open);

  useEffect(() => {
    let raf1 = 0;
    let raf2 = 0;
    let timer = 0;

    if (open) {
      const wasMounted = mountedRef.current;
      mountedRef.current = true;
      setMounted(true);
      if (reduced) {
        setState("open");
      } else {
        // If reopening mid-exit, promote directly from current visual transform; otherwise paint "entering" first.
        if (!wasMounted) setState("entering");
        raf1 = window.requestAnimationFrame(() => {
          raf2 = window.requestAnimationFrame(() => {
            setState("open");
          });
        });
      }
    } else if (mountedRef.current) {
      if (reduced || exitMs <= 0) {
        mountedRef.current = false;
        setMounted(false);
        setState("exiting");
      } else {
        setState("exiting");
        timer = window.setTimeout(() => {
          mountedRef.current = false;
          setMounted(false);
        }, exitMs);
      }
    }

    return () => {
      if (raf1) window.cancelAnimationFrame(raf1);
      if (raf2) window.cancelAnimationFrame(raf2);
      if (timer) window.clearTimeout(timer);
    };
  }, [open, exitMs, reduced]);

  return { mounted, state };
}

/**
 * Preserves the last non-null/defined snapshot of modal/drawer payload data so
 * content stays crisp and readable throughout the 200ms exit animation.
 */
export function useLatestDefined<T>(value: T | null | undefined): T | null {
  const ref = useRef<T | null>(value ?? null);
  if (value !== null && value !== undefined) {
    ref.current = value;
  }
  return value ?? ref.current;
}
