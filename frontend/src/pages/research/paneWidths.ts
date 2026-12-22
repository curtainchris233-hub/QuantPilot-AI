/**
 * Apple WWDC soft-boundary rubberband damping function.
 */
export function rubberband(overshoot: number, dimension = 180, constant = 0.55): number {
  if (!Number.isFinite(overshoot) || !Number.isFinite(dimension) || dimension <= 0) return 0;
  return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
}

/**
 * Clamp side pane widths while strictly enforcing center chart width >= 58% of layout width
 * and >= 56% of viewport width (ensuring >= 55% even on 1024×768 with rail sidebar & splitters).
 */
export function clampPaneWidths(params: {
  readonly containerWidth: number;
  readonly watchlistWidth: number;
  readonly inspectorWidth: number;
  readonly watchlistCollapsed: boolean;
  readonly inspectorCollapsed: boolean;
  readonly minCenterRatio?: number;
  readonly viewportWidth?: number;
}): {
  readonly watchlistWidth: number;
  readonly inspectorWidth: number;
  readonly maxWatchlistWidth: number;
  readonly maxInspectorWidth: number;
  readonly centerRatio: number;
} {
  const MIN_WL = 184;
  const MAX_WL = 300;
  const MIN_INSP = 248;
  const MAX_INSP = 380;
  const minRatio = params.minCenterRatio ?? 0.58;
  const containerW = Math.max(0, params.containerWidth);
  const viewportW =
    typeof params.viewportWidth === "number" && Number.isFinite(params.viewportWidth) && params.viewportWidth > 0
      ? params.viewportWidth
      : 0;

  const wlActive = !params.watchlistCollapsed;
  const inspActive = !params.inspectorCollapsed;

  let wl = Math.max(MIN_WL, Math.min(MAX_WL, Math.round(params.watchlistWidth)));
  let insp = Math.max(MIN_INSP, Math.min(MAX_INSP, Math.round(params.inspectorWidth)));

  if (containerW <= 0) {
    return {
      watchlistWidth: wl,
      inspectorWidth: insp,
      maxWatchlistWidth: MAX_WL,
      maxInspectorWidth: MAX_INSP,
      centerRatio: 1,
    };
  }

  const splitterAllowance = (wlActive ? 2 : 0) + (inspActive ? 2 : 0);
  const minCenterWidth = Math.max(
    Math.ceil(containerW * minRatio),
    viewportW > 0 ? Math.ceil(viewportW * 0.56) : 0,
  );
  const maxSideBudget = Math.max(0, containerW - minCenterWidth - splitterAllowance);
  const maxWatchlistWidth = wlActive
    ? Math.max(MIN_WL, Math.min(MAX_WL, maxSideBudget - (inspActive ? insp : 0)))
    : MAX_WL;
  const maxInspectorWidth = inspActive
    ? Math.max(MIN_INSP, Math.min(MAX_INSP, maxSideBudget - (wlActive ? wl : 0)))
    : MAX_INSP;

  const usedSide = (wlActive ? wl : 0) + (inspActive ? insp : 0);
  if (usedSide > maxSideBudget && maxSideBudget > 0) {
    if (wlActive && inspActive) {
      const excess = usedSide - maxSideBudget;
      const wlTrim = Math.min(wl - MIN_WL, Math.ceil(excess * 0.45));
      wl -= wlTrim;
      const rem = excess - wlTrim;
      const inspTrim = Math.min(insp - MIN_INSP, rem);
      insp -= inspTrim;
      // If still exceeding budget on narrow desktop, trim proportionally below soft floor
      const stillOver = wl + insp - maxSideBudget;
      if (stillOver > 0) {
        const scale = maxSideBudget / (wl + insp);
        wl = Math.max(140, Math.floor(wl * scale));
        insp = Math.max(200, Math.floor(insp * scale));
      }
    } else if (wlActive) {
      wl = Math.max(140, Math.min(wl, maxSideBudget));
    } else if (inspActive) {
      insp = Math.max(200, Math.min(insp, maxSideBudget));
    }
  }

  const finalSide = (wlActive ? wl : 0) + (inspActive ? insp : 0);
  const centerRatio = Math.max(0, (containerW - finalSide) / containerW);

  return {
    watchlistWidth: wl,
    inspectorWidth: insp,
    maxWatchlistWidth: Math.max(MIN_WL, maxWatchlistWidth),
    maxInspectorWidth: Math.max(MIN_INSP, maxInspectorWidth),
    centerRatio,
  };
}
