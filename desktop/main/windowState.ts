import fs from "node:fs";
import path from "node:path";
import type { Display, Rectangle, Screen } from "electron";
import { atomicWriteFileSync } from "./runtimeConfig";

export const DEFAULT_WINDOW_WIDTH = 1440;
export const DEFAULT_WINDOW_HEIGHT = 900;
export const MIN_WINDOW_WIDTH = 1024;
export const MIN_WINDOW_HEIGHT = 680;
export const SECONDARY_WINDOW_WIDTH = 1200;
export const SECONDARY_WINDOW_HEIGHT = 780;
export const MAX_SECONDARY_CHART_WINDOWS = 4;
export const SECONDARY_WINDOW_RESTORE_STAGGER_MS = 150;
export const WORKSPACE_STATE_V2_FILENAME = "workspace-state.v2.json";
export const WORKSPACE_STATE_SCHEMA_VERSION = 2;
const MAX_CLOSED_TABS_HISTORY = 20;
const MAX_RESEARCH_TABS = 12;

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

export interface PersistedPrimaryWorkspaceWindow extends PersistedWindowState {
  route?: string;
  navRailMode?: "collapsed_56" | "expanded_184";
}

export interface PersistedSecondaryWindowState {
  windowKey: string;
  symbol: string;
  interval: string;
  linkGroup?: "A" | "B" | "none";
  replayLockBound?: boolean;
  alwaysOnTop?: boolean;
  bounds: Rectangle;
  displayId?: number;
  overlays?: string[];
}

export interface WorkspaceResearchTabState {
  tabId: string;
  kind?: "symbol" | "strategy" | "view";
  route: string;
  title: string;
  pinned?: boolean;
}

export interface WorkspaceClosedTabRecord {
  route: string;
  title: string;
  closedAtUtc: string;
}

export interface WorkspaceNamedLayout {
  layoutId: string;
  name: string;
  panelSplits?: Record<string, number | boolean>;
  splitMode?: string;
  overlays?: string[];
}

export interface WorkspaceUiPreferences {
  theme?: "light" | "dark" | "system";
  marketColors?: "us" | "cn";
  density?: "compact" | "comfortable" | "compact_34";
  privacyMask?: boolean;
  defaultCurrency?: string;
  panelSplits?: Record<string, number | boolean>;
}

export interface WorkspaceStateV2 {
  schemaVersion: 2;
  activePresetId: string;
  savedAtUtc: string;
  primaryWindow: PersistedPrimaryWorkspaceWindow;
  researchTabs: WorkspaceResearchTabState[];
  closedTabsHistory: WorkspaceClosedTabRecord[];
  namedLayouts: WorkspaceNamedLayout[];
  detachedWindows: PersistedSecondaryWindowState[];
  uiPreferences: WorkspaceUiPreferences;
}

export interface WorkspaceStatePatch {
  activePresetId?: string;
  primaryWindow?: Partial<PersistedPrimaryWorkspaceWindow>;
  researchTabs?: WorkspaceResearchTabState[];
  closedTabsHistory?: WorkspaceClosedTabRecord[];
  namedLayouts?: WorkspaceNamedLayout[];
  detachedWindows?: PersistedSecondaryWindowState[];
  uiPreferences?: WorkspaceUiPreferences;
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
  maxSecondaryWindows?: number;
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
 * Validate a relative SPA route string (e.g. `/stock/NVDA?interval=4h`) before saving or loading.
 */
export function sanitizeWorkspaceRoute(rawRoute: unknown): string | undefined {
  if (typeof rawRoute !== "string") return undefined;
  const trimmed = rawRoute.trim();
  if (!trimmed || trimmed.length > 512) return undefined;
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) return undefined;
  if (/[\r\n\0]/.test(trimmed)) return undefined;
  return trimmed;
}

/**
 * Atomic JSON write with explicit fsync (`tmp + fsync + rename`) for crash-safe workspace persistence.
 */
export function atomicWriteJsonWithFsyncSync(
  targetPath: string,
  payload: unknown,
  mode: number = 0o600,
): void {
  const parentDir = path.dirname(targetPath);
  fs.mkdirSync(parentDir, { recursive: true });
  const tempPath = `${targetPath}.${process.pid}.${Date.now()}.tmp`;
  const serialized = `${JSON.stringify(payload, null, 2)}\n`;
  const fd = fs.openSync(tempPath, "w", mode);
  try {
    fs.writeFileSync(fd, serialized, "utf8");
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
  fs.renameSync(tempPath, targetPath);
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
  minWidth: number = MIN_WINDOW_WIDTH,
  minHeight: number = MIN_WINDOW_HEIGHT,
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
      minWidth,
      minHeight,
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

  const clamped = clampBoundsToWorkArea(savedRect, targetDisplay.workArea, minWidth, minHeight);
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
  const offset = (existingCount % MAX_SECONDARY_CHART_WINDOWS) * 28;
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
 * Recover visible bounds for up to MAX_SECONDARY_CHART_WINDOWS (4) persisted detached chart windows.
 */
export function recoverDetachedWindowStates(
  detached: readonly PersistedSecondaryWindowState[] | undefined | null,
  screenApi: Pick<Screen, "getPrimaryDisplay" | "getAllDisplays" | "getDisplayMatching">,
): Array<PersistedSecondaryWindowState & { recoveredBounds: RecoveredWindowBounds }> {
  if (!Array.isArray(detached) || detached.length === 0) {
    return [];
  }
  const seen = new Set<string>();
  const out: Array<PersistedSecondaryWindowState & { recoveredBounds: RecoveredWindowBounds }> = [];
  for (const item of detached) {
    if (out.length >= MAX_SECONDARY_CHART_WINDOWS) break;
    if (!item || typeof item.windowKey !== "string" || seen.has(item.windowKey)) continue;
    seen.add(item.windowKey);
    const recoveredBounds = recoverVisibleWindowBounds(
      {
        ...item.bounds,
        isMaximized: false,
        isFullScreen: false,
        displayId: item.displayId,
      },
      screenApi,
      800,
      560,
    );
    out.push({
      ...item,
      bounds: {
        x: recoveredBounds.x,
        y: recoveredBounds.y,
        width: recoveredBounds.width,
        height: recoveredBounds.height,
      },
      displayId: recoveredBounds.displayId,
      recoveredBounds,
    });
  }
  return out;
}

function createDefaultWorkspaceStateV2(): WorkspaceStateV2 {
  return {
    schemaVersion: WORKSPACE_STATE_SCHEMA_VERSION,
    activePresetId: "daily_watch",
    savedAtUtc: new Date().toISOString(),
    primaryWindow: {
      width: DEFAULT_WINDOW_WIDTH,
      height: DEFAULT_WINDOW_HEIGHT,
      isMaximized: false,
      isFullScreen: false,
      route: "/",
      navRailMode: "collapsed_56",
    },
    researchTabs: [],
    closedTabsHistory: [],
    namedLayouts: [],
    detachedWindows: [],
    uiPreferences: {
      theme: "light",
      marketColors: "us",
      density: "compact_34",
      privacyMask: false,
    },
  };
}

function sanitizeDetachedWindows(rawList: unknown): PersistedSecondaryWindowState[] {
  if (!Array.isArray(rawList)) return [];
  const seen = new Set<string>();
  const cleaned: PersistedSecondaryWindowState[] = [];

  for (const entry of rawList) {
    if (cleaned.length >= MAX_SECONDARY_CHART_WINDOWS) break;
    if (!entry || typeof entry !== "object") continue;
    const obj = entry as Record<string, unknown>;
    const rawKey = typeof obj.windowKey === "string" ? obj.windowKey : typeof obj.window_key === "string" ? obj.window_key : "";
    const rawSymbol = typeof obj.symbol === "string" ? obj.symbol.trim().toUpperCase() : "";
    const rawInterval = typeof obj.interval === "string" ? obj.interval.trim().toLowerCase() : "1d";
    const rawBounds = obj.bounds as Partial<Rectangle> | undefined;
    if (!rawSymbol || !isFiniteRect(rawBounds)) continue;
    const windowKey = rawKey || `${rawSymbol}:${rawInterval}`;
    if (seen.has(windowKey)) continue;
    seen.add(windowKey);

    const rawLinkGroup = obj.linkGroup ?? obj.link_group ?? obj.link_group_id;
    const linkGroup =
      rawLinkGroup === "A" || rawLinkGroup === "B" || rawLinkGroup === "none" ? rawLinkGroup : undefined;

    cleaned.push({
      windowKey,
      symbol: rawSymbol,
      interval: rawInterval,
      linkGroup,
      replayLockBound:
        typeof obj.replayLockBound === "boolean"
          ? obj.replayLockBound
          : typeof obj.replay_lock_bound === "boolean"
            ? obj.replay_lock_bound
            : undefined,
      alwaysOnTop:
        typeof obj.alwaysOnTop === "boolean"
          ? obj.alwaysOnTop
          : typeof obj.always_on_top === "boolean"
            ? obj.always_on_top
            : undefined,
      bounds: {
        x: Math.round(rawBounds.x),
        y: Math.round(rawBounds.y),
        width: Math.round(rawBounds.width),
        height: Math.round(rawBounds.height),
      },
      displayId:
        typeof obj.displayId === "number"
          ? obj.displayId
          : typeof obj.display_id === "number"
            ? obj.display_id
            : undefined,
      overlays: Array.isArray(obj.overlays)
        ? obj.overlays.filter((ov): ov is string => typeof ov === "string").slice(0, 16)
        : undefined,
    });
  }

  return cleaned;
}

function sanitizeResearchTabs(rawList: unknown): WorkspaceResearchTabState[] {
  if (!Array.isArray(rawList)) return [];
  const out: WorkspaceResearchTabState[] = [];
  for (const item of rawList) {
    if (out.length >= MAX_RESEARCH_TABS) break;
    if (!item || typeof item !== "object") continue;
    const obj = item as Record<string, unknown>;
    const tabId = typeof obj.tabId === "string" ? obj.tabId : typeof obj.tab_id === "string" ? obj.tab_id : "";
    const route = sanitizeWorkspaceRoute(obj.route);
    const title = typeof obj.title === "string" ? obj.title.trim().slice(0, 80) : "";
    if (!tabId || !route) continue;
    const kind = obj.kind === "symbol" || obj.kind === "strategy" || obj.kind === "view" ? obj.kind : undefined;
    out.push({
      tabId: tabId.slice(0, 64),
      kind,
      route,
      title: title || route,
      pinned: Boolean(obj.pinned),
    });
  }
  return out;
}

function sanitizeClosedTabs(rawList: unknown): WorkspaceClosedTabRecord[] {
  if (!Array.isArray(rawList)) return [];
  const out: WorkspaceClosedTabRecord[] = [];
  for (const item of rawList) {
    if (out.length >= MAX_CLOSED_TABS_HISTORY) break;
    if (!item || typeof item !== "object") continue;
    const obj = item as Record<string, unknown>;
    const route = sanitizeWorkspaceRoute(obj.route);
    if (!route) continue;
    out.push({
      route,
      title: typeof obj.title === "string" ? obj.title.trim().slice(0, 80) : route,
      closedAtUtc:
        typeof obj.closedAtUtc === "string"
          ? obj.closedAtUtc
          : typeof obj.closed_at_utc === "string"
            ? obj.closed_at_utc
            : new Date().toISOString(),
    });
  }
  return out;
}

function sanitizeNamedLayouts(rawList: unknown): WorkspaceNamedLayout[] {
  if (!Array.isArray(rawList)) return [];
  const out: WorkspaceNamedLayout[] = [];
  for (const item of rawList) {
    if (out.length >= 32) break;
    if (!item || typeof item !== "object") continue;
    const obj = item as Record<string, unknown>;
    const layoutId =
      typeof obj.layoutId === "string"
        ? obj.layoutId
        : typeof obj.layout_id === "string"
          ? obj.layout_id
          : "";
    const name = typeof obj.name === "string" ? obj.name.trim().slice(0, 80) : "";
    if (!layoutId || !name) continue;
    out.push({
      layoutId: layoutId.slice(0, 64),
      name,
      panelSplits:
        obj.panelSplits && typeof obj.panelSplits === "object" && !Array.isArray(obj.panelSplits)
          ? (obj.panelSplits as Record<string, number | boolean>)
          : obj.panel_splits && typeof obj.panel_splits === "object" && !Array.isArray(obj.panel_splits)
            ? (obj.panel_splits as Record<string, number | boolean>)
            : undefined,
      splitMode:
        typeof obj.splitMode === "string"
          ? obj.splitMode
          : typeof obj.split_mode === "string"
            ? obj.split_mode
            : undefined,
      overlays: Array.isArray(obj.overlays)
        ? obj.overlays.filter((ov): ov is string => typeof ov === "string").slice(0, 16)
        : undefined,
    });
  }
  return out;
}

function parsePersistedPrimaryWindow(raw: unknown): PersistedPrimaryWorkspaceWindow | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const boundsObj =
    obj.bounds && typeof obj.bounds === "object" ? (obj.bounds as Record<string, unknown>) : obj;
  const width = typeof boundsObj.width === "number" && Number.isFinite(boundsObj.width) ? boundsObj.width : null;
  const height = typeof boundsObj.height === "number" && Number.isFinite(boundsObj.height) ? boundsObj.height : null;
  if (width === null || height === null || width <= 0 || height <= 0) return null;

  const navRail = obj.navRailMode ?? obj.nav_rail_mode;
  return {
    x: typeof boundsObj.x === "number" && Number.isFinite(boundsObj.x) ? boundsObj.x : undefined,
    y: typeof boundsObj.y === "number" && Number.isFinite(boundsObj.y) ? boundsObj.y : undefined,
    width,
    height,
    isMaximized: Boolean(obj.isMaximized ?? obj.is_maximized),
    isFullScreen: Boolean(obj.isFullScreen ?? obj.is_full_screen),
    displayId:
      typeof obj.displayId === "number"
        ? obj.displayId
        : typeof obj.display_id === "number"
          ? obj.display_id
          : undefined,
    updatedAtUtc:
      typeof obj.updatedAtUtc === "string"
        ? obj.updatedAtUtc
        : typeof obj.updated_at_utc === "string"
          ? obj.updated_at_utc
          : undefined,
    route: sanitizeWorkspaceRoute(obj.route),
    navRailMode: navRail === "collapsed_56" || navRail === "expanded_184" ? navRail : undefined,
  };
}

/**
 * Atomic JSON persistence for QuantPilot AI 2.0 `workspace-state.v2.json`
 * (primary window, up to 4 detached secondary chart windows, tabs, layouts, and UI preferences)
 * with transparent lossless upgrade from legacy v1 `window-state.json`.
 */
export class WorkspaceStateStore {
  private readonly v2FilePath: string;
  private readonly legacyV1FilePath?: string;

  constructor(v2FilePath: string, legacyV1FilePath?: string) {
    this.v2FilePath = v2FilePath;
    this.legacyV1FilePath = legacyV1FilePath;
  }

  get filePath(): string {
    return this.v2FilePath;
  }

  load(): WorkspaceStateV2 | null {
    try {
      if (fs.existsSync(this.v2FilePath)) {
        const raw = JSON.parse(fs.readFileSync(this.v2FilePath, "utf8")) as Record<string, unknown>;
        if (!raw || typeof raw !== "object") return null;
        const version = raw.schemaVersion ?? raw.schema_version;
        if (version !== WORKSPACE_STATE_SCHEMA_VERSION) return null;

        const primary =
          parsePersistedPrimaryWindow(raw.primaryWindow ?? raw.primary_window) ??
          createDefaultWorkspaceStateV2().primaryWindow;

        const rawPrefs = (raw.uiPreferences ?? raw.ui_preferences) as Record<string, unknown> | undefined;
        const uiPreferences: WorkspaceUiPreferences = {
          theme:
            rawPrefs?.theme === "light" || rawPrefs?.theme === "dark" || rawPrefs?.theme === "system"
              ? rawPrefs.theme
              : "light",
          marketColors:
            (rawPrefs?.marketColors ?? rawPrefs?.market_colors) === "cn" ? "cn" : "us",
          density:
            rawPrefs?.density === "compact" ||
            rawPrefs?.density === "comfortable" ||
            rawPrefs?.density === "compact_34"
              ? rawPrefs.density
              : "compact_34",
          privacyMask: Boolean(rawPrefs?.privacyMask ?? rawPrefs?.privacy_mask),
          defaultCurrency:
            typeof (rawPrefs?.defaultCurrency ?? rawPrefs?.default_currency) === "string"
              ? String(rawPrefs?.defaultCurrency ?? rawPrefs?.default_currency).slice(0, 8)
              : undefined,
          panelSplits:
            rawPrefs?.panelSplits && typeof rawPrefs.panelSplits === "object" && !Array.isArray(rawPrefs.panelSplits)
              ? (rawPrefs.panelSplits as Record<string, number | boolean>)
              : rawPrefs?.panel_splits &&
                  typeof rawPrefs.panel_splits === "object" &&
                  !Array.isArray(rawPrefs.panel_splits)
                ? (rawPrefs.panel_splits as Record<string, number | boolean>)
                : undefined,
        };

        return {
          schemaVersion: WORKSPACE_STATE_SCHEMA_VERSION,
          activePresetId:
            typeof (raw.activePresetId ?? raw.active_preset_id) === "string"
              ? String(raw.activePresetId ?? raw.active_preset_id).slice(0, 64)
              : "daily_watch",
          savedAtUtc:
            typeof (raw.savedAtUtc ?? raw.saved_at_utc) === "string"
              ? String(raw.savedAtUtc ?? raw.saved_at_utc)
              : new Date().toISOString(),
          primaryWindow: primary,
          researchTabs: sanitizeResearchTabs(raw.researchTabs ?? raw.research_tabs),
          closedTabsHistory: sanitizeClosedTabs(raw.closedTabsHistory ?? raw.closed_tabs_history),
          namedLayouts: sanitizeNamedLayouts(raw.namedLayouts ?? raw.named_layouts),
          detachedWindows: sanitizeDetachedWindows(raw.detachedWindows ?? raw.detached_windows),
          uiPreferences,
        };
      }
    } catch {
      return null;
    }

    // Transparent lossless upgrade from legacy v1 window-state.json when v2 does not exist yet
    if (this.legacyV1FilePath && fs.existsSync(this.legacyV1FilePath)) {
      const legacy = new WindowStateStore(this.legacyV1FilePath).load();
      if (legacy) {
        const base = createDefaultWorkspaceStateV2();
        return {
          ...base,
          primaryWindow: {
            ...base.primaryWindow,
            ...legacy,
          },
        };
      }
    }

    return null;
  }

  save(patch: WorkspaceStatePatch): WorkspaceStateV2 {
    const base = this.load() ?? createDefaultWorkspaceStateV2();
    const mergedPrimary: PersistedPrimaryWorkspaceWindow = {
      ...base.primaryWindow,
      ...(patch.primaryWindow ?? {}),
      route:
        patch.primaryWindow?.route !== undefined
          ? sanitizeWorkspaceRoute(patch.primaryWindow.route) ?? base.primaryWindow.route
          : base.primaryWindow.route,
      updatedAtUtc: new Date().toISOString(),
    };

    const next: WorkspaceStateV2 = {
      schemaVersion: WORKSPACE_STATE_SCHEMA_VERSION,
      activePresetId:
        typeof patch.activePresetId === "string" && patch.activePresetId.trim()
          ? patch.activePresetId.trim().slice(0, 64)
          : base.activePresetId,
      savedAtUtc: new Date().toISOString(),
      primaryWindow: mergedPrimary,
      researchTabs:
        patch.researchTabs !== undefined ? sanitizeResearchTabs(patch.researchTabs) : base.researchTabs,
      closedTabsHistory:
        patch.closedTabsHistory !== undefined
          ? sanitizeClosedTabs(patch.closedTabsHistory)
          : base.closedTabsHistory,
      namedLayouts:
        patch.namedLayouts !== undefined ? sanitizeNamedLayouts(patch.namedLayouts) : base.namedLayouts,
      detachedWindows:
        patch.detachedWindows !== undefined
          ? sanitizeDetachedWindows(patch.detachedWindows)
          : base.detachedWindows.slice(0, MAX_SECONDARY_CHART_WINDOWS),
      uiPreferences: {
        ...base.uiPreferences,
        ...(patch.uiPreferences ?? {}),
      },
    };

    atomicWriteJsonWithFsyncSync(this.v2FilePath, next, 0o600);
    return next;
  }
}

/**
 * Atomic JSON persistence for primary workstation window geometry and display state (v1 compatible).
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
