import React, { useCallback, useLayoutEffect, useRef, useState } from "react";
import { rubberband, clampPaneWidths } from "./paneWidths";

export function usePaneLayout(watchlistCollapsed: boolean, inspectorCollapsed: boolean) {
  // Layout & splitter refs/state
  const layoutRef = useRef<HTMLDivElement | null>(null);
  const watchlistElRef = useRef<HTMLElement | null>(null);
  const inspectorElRef = useRef<HTMLElement | null>(null);
  const [watchlistW, setWatchlistW] = useState<number>(228);
  const [inspectorW, setInspectorW] = useState<number>(288);
  const [draggingSide, setDraggingSide] = useState<"watchlist" | "inspector" | null>(null);

  // Enforce >= 58% of layout width AND >= 56% of viewport width when window resizes or panes toggle
  const syncClampedWidths = useCallback(() => {
    const layoutW = layoutRef.current?.getBoundingClientRect().width ?? 0;
    if (layoutW < 900) return;
    const clamped = clampPaneWidths({
      containerWidth: layoutW,
      viewportWidth: typeof window !== "undefined" ? window.innerWidth : layoutW,
      watchlistWidth: watchlistW,
      inspectorWidth: inspectorW,
      watchlistCollapsed,
      inspectorCollapsed,
      minCenterRatio: 0.58,
    });
    if (clamped.watchlistWidth !== watchlistW) setWatchlistW(clamped.watchlistWidth);
    if (clamped.inspectorWidth !== inspectorW) setInspectorW(clamped.inspectorWidth);
  }, [watchlistW, inspectorW, watchlistCollapsed, inspectorCollapsed]);

  useLayoutEffect(() => {
    syncClampedWidths();
    window.addEventListener("resize", syncClampedWidths);
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined" && layoutRef.current) {
      ro = new ResizeObserver(() => syncClampedWidths());
      ro.observe(layoutRef.current);
    }
    return () => {
      window.removeEventListener("resize", syncClampedWidths);
      ro?.disconnect();
    };
  }, [syncClampedWidths]);

  // True 1:1 Pointer Capture Splitter handler with Apple rubberband(overshoot, 180, 0.55)
  const startSplitterDrag = useCallback(
    (side: "watchlist" | "inspector") => (e: React.PointerEvent<HTMLDivElement>) => {
      const handle = e.currentTarget;
      const panel = side === "watchlist" ? watchlistElRef.current : inspectorElRef.current;
      const layoutEl = layoutRef.current;
      if (!panel || !layoutEl) return;

      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      setDraggingSide(side);

      const startX = e.clientX;
      const startW = panel.getBoundingClientRect().width;
      const containerW = layoutEl.getBoundingClientRect().width;
      const minW = side === "watchlist" ? 184 : 248;
      const hardMax = side === "watchlist" ? 300 : 380;
      const otherActiveW =
        side === "watchlist"
          ? inspectorCollapsed
            ? 0
            : inspectorW
          : watchlistCollapsed
            ? 0
            : watchlistW;
      const minCenterPx = Math.max(
        Math.ceil(containerW * 0.58),
        typeof window !== "undefined" ? Math.ceil(window.innerWidth * 0.56) : 0,
      );
      const maxAllowedByCenter = Math.floor(containerW - minCenterPx - 4 - otherActiveW);
      const maxW = Math.max(minW, Math.min(hardMax, maxAllowedByCenter));

      panel.style.transition = "none";
      let latestClamped = Math.round(startW);

      const onMove = (ev: PointerEvent) => {
        const dx = ev.clientX - startX;
        const rawW = side === "watchlist" ? startW + dx : startW - dx;

        if (rawW < minW) {
          const damped = rubberband(rawW - minW, 180, 0.55);
          latestClamped = minW;
          panel.style.width = `${minW}px`;
          panel.style.flexBasis = `${minW}px`;
          panel.style.transform = `translateX(${(side === "watchlist" ? damped : -damped) * 0.45}px)`;
        } else if (rawW > maxW) {
          const damped = rubberband(rawW - maxW, 180, 0.55);
          latestClamped = maxW;
          panel.style.width = `${maxW}px`;
          panel.style.flexBasis = `${maxW}px`;
          panel.style.transform = `translateX(${(side === "watchlist" ? damped : -damped) * 0.45}px)`;
        } else {
          latestClamped = Math.round(rawW);
          panel.style.width = `${latestClamped}px`;
          panel.style.flexBasis = `${latestClamped}px`;
          panel.style.transform = "translateX(0px)";
        }
      };

      const onEnd = (ev: PointerEvent) => {
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onEnd);
        handle.removeEventListener("pointercancel", onEnd);
        try {
          handle.releasePointerCapture(ev.pointerId);
        } catch {
          // Ignore if already released
        }
        setDraggingSide(null);
        panel.style.transition = "transform 260ms var(--ease-out)";
        panel.style.transform = "translateX(0px)";
        if (side === "watchlist") setWatchlistW(latestClamped);
        else setInspectorW(latestClamped);
        window.setTimeout(() => {
          panel.style.transition = "";
        }, 270);
      };

      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onEnd);
      handle.addEventListener("pointercancel", onEnd);
    },
    [inspectorCollapsed, inspectorW, watchlistCollapsed, watchlistW],
  );

  return {
    layoutRef,
    watchlistElRef,
    inspectorElRef,
    watchlistW,
    inspectorW,
    draggingSide,
    startSplitterDrag,
  };
}
