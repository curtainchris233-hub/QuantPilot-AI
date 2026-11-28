import fs from "node:fs";
import type { Display, Rectangle, Screen } from "electron";
import { atomicWriteFileSync } from "./runtimeConfig";

export const DEFAULT_WINDOW_WIDTH = 1440;
export const DEFAULT_WINDOW_HEIGHT = 900;
export const MIN_WINDOW_WIDTH = 1024;
export const MIN_WINDOW_HEIGHT = 680;
export const SECONDARY_WINDOW_WIDTH = 1200;
export const SECONDARY_WINDOW_HEIGHT = 780;

export interface PersistedWindowState {
  x?: number;
  y?: number;
  width: number;
  height: number;
  isMaximized: boolean;
  isFullScreen: boolean;
  displayId?: number;
  updatedAtUtc?: string;
}

export interface RecoveredWindowBounds {
  x: number;
  y: number;
  width: number;
  height: number;
  isMaximized: boolean;
  isFullScreen: boolean;
  wasRecoveredFromOffscreen: boolean;
  displayId: number;
  workArea: Rectangle;
}

export interface WindowStateSnapshot {
  primary: {
    bounds: Rectangle;
    isMaximized: boolean;
    isFullScreen: boolean;
    displayId: number;
    workArea: Rectangle;
    wasRecoveredFromOffscreen: boolean;
  };
  secondaryWindows: Array<{
    windowKey: string;
    symbol: string;
    interval: string;
    bounds: Rectangle;
  }>;
  displayCount: number;
}

function isFiniteRect<T extends Partial<Rectangle>>(rect: T | undefined | null): rect is T & Rectangle {
  if (!rect) return false;
  return (
    typeof rect.x === "number" &&
    Number.isFinite(rect.x) &&
    typeof rect.y === "number" &&
    Number.isFinite(rect.y) &&
    typeof rect.width === "number" &&
    Number.isFinite(rect.width) &&
    rect.width > 0 &&
    typeof rect.height === "number" &&
    Number.isFinite(rect.height) &&
    rect.height > 0
  );
}

/**
 * Compute overlapping area between two rectangles.
 */
export function intersectionArea(a: Rectangle, b: Rectangle): number {
  const xOverlap = Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x));
  const yOverlap = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  return xOverlap * yOverlap;
}

/**
 * Clamp window dimensions and coordinates strictly inside a visible display workArea.
 */
export function clampBoundsToWorkArea(
  candidate: Partial<Rectangle>,
  workArea: Rectangle,
  minWidth: number = MIN_WINDOW_WIDTH,
  minHeight: number = MIN_WINDOW_HEIGHT,
): Rectangle {
  const effMinW = Math.min(minWidth, Math.max(320, workArea.width));
  const effMinH = Math.min(minHeight, Math.max(240, workArea.height));

  const rawW =
    typeof candidate.width === "number" && Number.isFinite(candidate.width)
      ? Math.round(candidate.width)
      : DEFAULT_WINDOW_WIDTH;
  const rawH =
    typeof candidate.height === "number" && Number.isFinite(candidate.height)
      ? Math.round(candidate.height)
      : DEFAULT_WINDOW_HEIGHT;

  const width = Math.max(effMinW, Math.min(rawW, workArea.width));
  const height = Math.max(effMinH, Math.min(rawH, workArea.height));

  const maxX = workArea.x + Math.max(0, workArea.width - width);
  const maxY = workArea.y + Math.max(0, workArea.height - height);

  const centeredX = workArea.x + Math.floor((workArea.width - width) / 2);
  const centeredY = workArea.y + Math.floor((workArea.height - height) / 2);

  const rawX =
    typeof candidate.x === "number" && Number.isFinite(candidate.x)
      ? Math.round(candidate.x)
      : centeredX;
  const rawY =
    typeof candidate.y === "number" && Number.isFinite(candidate.y)
      ? Math.round(candidate.y)
      : centeredY;

  const x = Math.max(workArea.x, Math.min(rawX, maxX));
  const y = Math.max(workArea.y, Math.min(rawY, maxY));

  return { x, y, width, height };
}

/**
 * Recover visible window bounds across multi-monitor / unplugged 4K display transitions (EC04).
 * Uses screen.getAllDisplays() and screen.getDisplayMatching() against each display's workArea.
 */
export function recoverVisibleWindowBounds(
  saved: Partial<PersistedWindowState> | null | undefined,
  screenApi: Pick<Screen, "getPrimaryDisplay" | "getAllDisplays" | "getDisplayMatching">,
): RecoveredWindowBounds {
  const primaryDisplay = screenApi.getPrimaryDisplay();
  const allDisplays: Display[] = screenApi.getAllDisplays();
  const availableDisplays = allDisplays.length > 0 ? allDisplays : [primaryDisplay];

  if (!saved || !isFiniteRect(saved)) {
    const clamped = clampBoundsToWorkArea(
      {
        width: saved?.width ?? DEFAULT_WINDOW_WIDTH,
        height: saved?.height ?? DEFAULT_WINDOW_HEIGHT,
      },
      primaryDisplay.workArea,
    );
    return {
      ...clamped,
      isMaximized: Boolean(saved?.isMaximized),
      isFullScreen: Boolean(saved?.isFullScreen),
      wasRecoveredFromOffscreen: false,
      displayId: primaryDisplay.id,
      workArea: { ...primaryDisplay.workArea },
    };
  }

  const savedRect: Rectangle = {
    x: saved.x,
    y: saved.y,
    width: saved.width,
    height: saved.height,
  };
  const savedArea = Math.max(1, savedRect.width * savedRect.height);

  // Find the display with the greatest visible intersection area
  let bestDisplay: Display = primaryDisplay;
  let bestOverlap = 0;
  for (const disp of availableDisplays) {
    const overlap = intersectionArea(savedRect, disp.workArea);
    if (overlap > bestOverlap) {
      bestOverlap = overlap;
      bestDisplay = disp;
    }
  }

  const visibleRatio = bestOverlap / savedArea;
  let targetDisplay = bestDisplay;
  let wasRecoveredFromOffscreen = false;

  if (bestOverlap <= 0 || visibleRatio < 0.5) {
    wasRecoveredFromOffscreen = true;
    try {
      const matched = screenApi.getDisplayMatching(savedRect);
      if (matched && availableDisplays.some((d) => d.id === matched.id)) {
        targetDisplay = matched;
      } else {
        targetDisplay = primaryDisplay;
      }
    } catch {
      targetDisplay = primaryDisplay;
    }
  }

  const clamped = clampBoundsToWorkArea(savedRect, targetDisplay.workArea);
  if (
    clamped.x !== Math.round(savedRect.x) ||
    clamped.y !== Math.round(savedRect.y) ||
    clamped.width !== Math.round(savedRect.width) ||
    clamped.height !== Math.round(savedRect.height)
  ) {
    wasRecoveredFromOffscreen = true;
  }

  return {
    ...clamped,
    isMaximized: Boolean(saved.isMaximized),
    isFullScreen: Boolean(saved.isFullScreen),
    wasRecoveredFromOffscreen,
    displayId: targetDisplay.id,
    workArea: { ...targetDisplay.workArea },
  };
}

/**
 * Compute staggered visible bounds for a tear-off secondary chart window inside target workArea.
 */
export function computeSecondaryWindowBounds(
  workArea: Rectangle,
  existingCount: number,
): Rectangle {
  const offset = (existingCount % 6) * 28;
  return clampBoundsToWorkArea(
    {
      x: workArea.x + 64 + offset,
      y: workArea.y + 48 + offset,
      width: Math.min(SECONDARY_WINDOW_WIDTH, workArea.width),
      height: Math.min(SECONDARY_WINDOW_HEIGHT, workArea.height),
    },
    workArea,
    800,
    560,
  );
}

/**
 * Atomic JSON persistence for primary workstation window geometry and display state.
 */
export class WindowStateStore {
  private readonly stateFilePath: string;

  constructor(stateFilePath: string) {
    this.stateFilePath = stateFilePath;
  }

  load(): PersistedWindowState | null {
    try {
      if (!fs.existsSync(this.stateFilePath)) {
        return null;
      }
      const raw = JSON.parse(fs.readFileSync(this.stateFilePath, "utf8")) as Partial<PersistedWindowState>;
      if (!raw || typeof raw !== "object") return null;
      if (typeof raw.width !== "number" || typeof raw.height !== "number") return null;
      return {
        x: typeof raw.x === "number" ? raw.x : undefined,
        y: typeof raw.y === "number" ? raw.y : undefined,
        width: raw.width,
        height: raw.height,
        isMaximized: Boolean(raw.isMaximized),
        isFullScreen: Boolean(raw.isFullScreen),
        displayId: typeof raw.displayId === "number" ? raw.displayId : undefined,
        updatedAtUtc: typeof raw.updatedAtUtc === "string" ? raw.updatedAtUtc : undefined,
      };
    } catch {
      return null;
    }
  }

  save(state: PersistedWindowState): void {
    const payload: PersistedWindowState = {
      ...state,
      updatedAtUtc: new Date().toISOString(),
    };
    atomicWriteFileSync(this.stateFilePath, JSON.stringify(payload, null, 2), 0o600);
  }
}
