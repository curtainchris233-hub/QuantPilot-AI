import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { setOfflineRequestMode } from "./apiV2";
import { formatModShortcut } from "./keyboardRegistry";
import { useReplayBarrier, type ResearchTimeframe } from "./ReplayBarrierContext";
import { DEFAULT_SYMBOL, sanitizeSymbolParam, useRouter, type WorkspaceId } from "./router";

export type ThemeMode = "light" | "dark";
export type MarketColorConvention = "us" | "cn";
export type UiDensity = "standard" | "compact";

export interface ResearchTabItem {
  readonly symbol: string;
  readonly pinned?: boolean;
}

export const MAX_OPEN_RESEARCH_TABS = 12;
export const MAX_CLOSED_TABS_STACK = 15;

/**
 * Pure tab normalization: deduplicates sanitized symbols, enforces pinned-leftmost
 * stable ordering, caps total tabs without evicting pinned tabs, and guarantees
 * a fallback tab if provided.
 */
export function normalizeResearchTabs(
  tabs: readonly ResearchTabItem[],
  fallbackSymbol?: string,
): ResearchTabItem[] {
  const seen = new Map<string, boolean>();
  const order: string[] = [];

  for (const raw of tabs) {
    if (!raw || typeof raw.symbol !== "string") continue;
    const sym = sanitizeSymbolParam(raw.symbol, "");
    if (!sym) continue;
    const isPinned = Boolean(raw.pinned);
    if (!seen.has(sym)) {
      seen.set(sym, isPinned);
      order.push(sym);
    } else if (isPinned) {
      seen.set(sym, true);
    }
  }

  if (order.length === 0 && fallbackSymbol) {
    const cleanFallback = sanitizeSymbolParam(fallbackSymbol, DEFAULT_SYMBOL);
    seen.set(cleanFallback, false);
    order.push(cleanFallback);
  }

  const pinned: ResearchTabItem[] = [];
  const unpinned: ResearchTabItem[] = [];
  for (const sym of order) {
    if (seen.get(sym)) {
      pinned.push({ symbol: sym, pinned: true });
    } else {
      unpinned.push({ symbol: sym, pinned: false });
    }
  }

  const combined = [...pinned, ...unpinned];
  if (combined.length <= MAX_OPEN_RESEARCH_TABS) {
    return combined;
  }

  // Keep all pinned tabs first, then most recent unpinned tabs up to cap
  const pinnedCapped = pinned.slice(0, MAX_OPEN_RESEARCH_TABS);
  const remainingSlots = Math.max(0, MAX_OPEN_RESEARCH_TABS - pinnedCapped.length);
  return [...pinnedCapped, ...unpinned.slice(-remainingSlots)];
}

/**
 * Ensure `symbol` exists in open research tabs while preserving pin state and leftmost pin order.
 */
export function upsertResearchTab(
  tabs: readonly ResearchTabItem[],
  symbol: string,
): ResearchTabItem[] {
  const sym = sanitizeSymbolParam(symbol, DEFAULT_SYMBOL);
  const normalized = normalizeResearchTabs(tabs);
  if (normalized.some((t) => t.symbol === sym)) {
    return normalized;
  }
  const next = [...normalized, { symbol: sym, pinned: false }];
  if (next.length <= MAX_OPEN_RESEARCH_TABS) {
    return normalizeResearchTabs(next);
  }
  // Evict the oldest unpinned tab rather than any pinned tab
  const firstUnpinnedIdx = next.findIndex((t) => !t.pinned);
  if (firstUnpinnedIdx >= 0) {
    next.splice(firstUnpinnedIdx, 1);
  }
  return normalizeResearchTabs(next);
}

/**
 * Toggle pin state for a tab and stably sort pinned tabs leftmost.
 */
export function togglePinResearchTab(
  tabs: readonly ResearchTabItem[],
  symbol: string,
): ResearchTabItem[] {
  const sym = sanitizeSymbolParam(symbol, "");
  if (!sym) return normalizeResearchTabs(tabs);
  const normalized = normalizeResearchTabs(tabs);
  let changed = false;
  const updated = normalized.map((t) => {
    if (t.symbol !== sym) return t;
    changed = true;
    return { symbol: t.symbol, pinned: !t.pinned };
  });
  return changed ? normalizeResearchTabs(updated) : normalized;
}

/**
 * Reorder tabs via drag-and-drop while strictly preserving the pinned-leftmost invariant.
 */
export function reorderResearchTabs(
  tabs: readonly ResearchTabItem[],
  fromSymbol: string,
  toSymbol: string,
): ResearchTabItem[] {
  const fromSym = sanitizeSymbolParam(fromSymbol, "");
  const toSym = sanitizeSymbolParam(toSymbol, "");
  const normalized = normalizeResearchTabs(tabs);
  if (!fromSym || !toSym || fromSym === toSym) return normalized;

  const fromIdx = normalized.findIndex((t) => t.symbol === fromSym);
  const toIdx = normalized.findIndex((t) => t.symbol === toSym);
  if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return normalized;

  const next = normalized.slice();
  const [moved] = next.splice(fromIdx, 1);
  next.splice(toIdx, 0, moved);
  return normalizeResearchTabs(next);
}

/**
 * Close a research tab with pin protection and LIFO closed-tabs stack tracking (capped at 15).
 */
export function closeResearchTabItem(
  state: {
    readonly tabs: readonly ResearchTabItem[];
    readonly closedStack: readonly string[];
    readonly activeSymbol: string;
  },
  symbol: string,
  options?: { readonly force?: boolean },
): {
  readonly tabs: ResearchTabItem[];
  readonly closedStack: string[];
  readonly nextActiveSymbol: string;
  readonly closed: boolean;
  readonly blockedByPin: boolean;
} {
  const sym = sanitizeSymbolParam(symbol, "");
  const normalized = normalizeResearchTabs(state.tabs, state.activeSymbol);
  const idx = normalized.findIndex((t) => t.symbol === sym);
  if (idx < 0) {
    return {
      tabs: normalized,
      closedStack: state.closedStack.slice(-MAX_CLOSED_TABS_STACK),
      nextActiveSymbol: state.activeSymbol,
      closed: false,
      blockedByPin: false,
    };
  }

  const target = normalized[idx];
  if (target.pinned && !options?.force) {
    return {
      tabs: normalized,
      closedStack: state.closedStack.slice(-MAX_CLOSED_TABS_STACK),
      nextActiveSymbol: state.activeSymbol,
      closed: false,
      blockedByPin: true,
    };
  }

  if (normalized.length <= 1) {
    return {
      tabs: normalized,
      closedStack: state.closedStack.slice(-MAX_CLOSED_TABS_STACK),
      nextActiveSymbol: state.activeSymbol,
      closed: false,
      blockedByPin: false,
    };
  }

  const nextTabs = normalized.filter((t) => t.symbol !== sym);
  const nextClosedStack = [
    ...state.closedStack.filter((s) => s !== sym),
    sym,
  ].slice(-MAX_CLOSED_TABS_STACK);
  const activeClean = sanitizeSymbolParam(state.activeSymbol, DEFAULT_SYMBOL);
  const nextActiveSymbol =
    activeClean === sym
      ? nextTabs[Math.min(idx, nextTabs.length - 1)].symbol
      : activeClean;

  return {
    tabs: nextTabs,
    closedStack: nextClosedStack,
    nextActiveSymbol,
    closed: true,
    blockedByPin: false,
  };
}

/**
 * Reopen the most recently closed research tab (LIFO, skipping any symbol already open).
 */
export function reopenLastClosedResearchTab(state: {
  readonly tabs: readonly ResearchTabItem[];
  readonly closedStack: readonly string[];
}): {
  readonly tabs: ResearchTabItem[];
  readonly closedStack: string[];
  readonly reopenedSymbol: string | null;
} {
  const normalized = normalizeResearchTabs(state.tabs);
  const nextStack = state.closedStack.slice(-MAX_CLOSED_TABS_STACK);
  const openSet = new Set(normalized.map((t) => t.symbol));
  let reopenedSymbol: string | null = null;

  while (nextStack.length > 0) {
    const candidate = sanitizeSymbolParam(nextStack.pop(), "");
    if (candidate && !openSet.has(candidate)) {
      reopenedSymbol = candidate;
      break;
    }
  }

  if (!reopenedSymbol) {
    return {
      tabs: normalized,
      closedStack: nextStack,
      reopenedSymbol: null,
    };
  }

  return {
    tabs: upsertResearchTab(normalized, reopenedSymbol),
    closedStack: nextStack,
    reopenedSymbol,
  };
}

export interface WorkspacePreset {
  readonly id: string;
  readonly label: string;
  readonly workspace: WorkspaceId;
  readonly symbol?: string;
  readonly tf?: ResearchTimeframe;
  readonly split?: boolean;
  readonly density?: UiDensity;
  readonly theme?: ThemeMode;
  readonly builtin?: boolean;
}

export interface ToastNotice {
  readonly id: number;
  readonly message: string;
  readonly tone: "neutral" | "positive" | "warn";
}

export const BUILTIN_WORKSPACE_PRESETS: readonly WorkspacePreset[] = Object.freeze([
  {
    id: "morning_brief",
    label: "盘前简报",
    workspace: "today",
    density: "standard",
    builtin: true,
  },
  {
    id: "deep_chart",
    label: "深度看图 (1d+4h)",
    workspace: "research",
    symbol: "NVDA",
    tf: "1d",
    split: true,
    density: "compact",
    builtin: true,
  },
  {
    id: "strategy_audit",
    label: "策略五维对比",
    workspace: "strategy",
    density: "standard",
    builtin: true,
  },
  {
    id: "night_review",
    label: "深色复盘",
    workspace: "portfolio",
    theme: "dark",
    density: "compact",
    builtin: true,
  },
]);

const STORAGE_KEY = "qp_workbench_prefs_v2";

interface PersistedPrefs {
  theme: ThemeMode;
  marketColors: MarketColorConvention;
  density: UiDensity;
  offlineMode: boolean;
  sidebarCollapsed: boolean;
  activeSymbol: string;
  customPresets: WorkspacePreset[];
  openTabs: ResearchTabItem[];
  closedTabsStack: string[];
}

function loadStoredPrefs(): PersistedPrefs {
  const defaults: PersistedPrefs = {
    theme: "light",
    marketColors: "us",
    density: "standard",
    offlineMode: false,
    sidebarCollapsed: false,
    activeSymbol: DEFAULT_SYMBOL,
    customPresets: [],
    openTabs: [{ symbol: DEFAULT_SYMBOL, pinned: false }],
    closedTabsStack: [],
  };
  if (typeof window === "undefined" || !window.localStorage) return defaults;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw) as Partial<PersistedPrefs>;
    const activeSym =
      typeof parsed.activeSymbol === "string" && parsed.activeSymbol
        ? sanitizeSymbolParam(parsed.activeSymbol, DEFAULT_SYMBOL)
        : DEFAULT_SYMBOL;
    const storedTabs = Array.isArray(parsed.openTabs)
      ? normalizeResearchTabs(parsed.openTabs, activeSym)
      : normalizeResearchTabs([{ symbol: activeSym, pinned: false }], activeSym);
    const storedClosed = Array.isArray(parsed.closedTabsStack)
      ? parsed.closedTabsStack
          .filter((s): s is string => typeof s === "string")
          .map((s) => sanitizeSymbolParam(s, ""))
          .filter(Boolean)
          .slice(-MAX_CLOSED_TABS_STACK)
      : [];
    return {
      theme: parsed.theme === "dark" ? "dark" : "light",
      marketColors: parsed.marketColors === "cn" ? "cn" : "us",
      density: parsed.density === "compact" ? "compact" : "standard",
      offlineMode: Boolean(parsed.offlineMode),
      sidebarCollapsed: Boolean(parsed.sidebarCollapsed),
      activeSymbol: activeSym,
      customPresets: Array.isArray(parsed.customPresets) ? parsed.customPresets.slice(0, 12) : [],
      openTabs: storedTabs,
      closedTabsStack: storedClosed,
    };
  } catch {
    return defaults;
  }
}

function applyDomWorkbenchAttrs(
  theme: ThemeMode,
  marketColors: MarketColorConvention,
  density: UiDensity,
): void {
  if (typeof document === "undefined") return;
  const html = document.documentElement;
  html.dataset.theme = theme;
  html.setAttribute("data-theme", theme);
  html.classList.toggle("dark", theme === "dark");
  html.style.colorScheme = theme;
  html.setAttribute("data-color-scheme", marketColors);
  html.setAttribute("data-density", density);
}

function writeStoredPrefsSync(patch: Partial<PersistedPrefs>): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    const current = loadStoredPrefs();
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...current, ...patch }));
  } catch {
    // Ignore quota errors
  }
}

export interface WorkbenchContextValue {
  readonly theme: ThemeMode;
  readonly setTheme: (mode: ThemeMode) => void;
  readonly toggleTheme: () => void;

  readonly marketColors: MarketColorConvention;
  readonly setMarketColors: (conv: MarketColorConvention) => void;

  readonly density: UiDensity;
  readonly setDensity: (density: UiDensity) => void;

  readonly offlineMode: boolean;
  readonly setOfflineMode: (offline: boolean) => void;
  readonly toggleOfflineMode: () => void;

  readonly sidebarCollapsed: boolean;
  readonly sidebarUserPinned: boolean;
  readonly toggleSidebar: () => void;
  readonly mobileNavOpen: boolean;
  readonly setMobileNavOpen: (open: boolean) => void;

  readonly watchlistCollapsed: boolean;
  readonly toggleWatchlist: () => void;
  readonly inspectorCollapsed: boolean;
  readonly toggleInspector: () => void;
  readonly researchFullscreen: boolean;
  readonly setResearchFullscreen: (full: boolean) => void;
  readonly toggleResearchFullscreen: () => void;

  readonly activeSymbol: string;
  readonly setActiveSymbol: (sym: string) => void;

  readonly openTabs: readonly ResearchTabItem[];
  readonly closedTabsStack: readonly string[];
  readonly openResearchTab: (symbol: string) => void;
  readonly closeResearchTab: (symbol: string, opts?: { readonly fromShortcut?: boolean }) => boolean;
  readonly reopenLastClosedTab: () => string | null;
  readonly reorderTabs: (fromSymbol: string, toSymbol: string) => void;
  readonly togglePinTab: (symbol: string) => void;

  readonly savedPresets: WorkspacePreset[];
  readonly saveCurrentAsPreset: (label?: string) => WorkspacePreset;
  readonly applyPreset: (presetId: string) => void;

  readonly taskSheetOpen: boolean;
  readonly setTaskSheetOpen: (open: boolean) => void;
  readonly toggleTaskSheet: () => void;

  readonly cmdPaletteOpen: boolean;
  readonly setCmdPaletteOpen: (open: boolean) => void;
  readonly toggleCmdPalette: () => void;

  readonly shortcutsOpen: boolean;
  readonly setShortcutsOpen: (open: boolean) => void;
  readonly toggleShortcuts: () => void;

  readonly unreadDeltaCount: number;
  readonly setUnreadDeltaCount: (count: number) => void;
  readonly activeJobCount: number;
  readonly setActiveJobCount: (count: number) => void;

  readonly toast: ToastNotice | null;
  readonly showToast: (message: string, tone?: ToastNotice["tone"]) => void;
  readonly dismissToast: () => void;
}

const WorkbenchContext = createContext<WorkbenchContextValue | null>(null);

export function WorkbenchProvider({ children }: { children: React.ReactNode }) {
  const { route, navigate, openWorkspace, openSymbol } = useRouter();
  const replay = useReplayBarrier();

  const initial = useMemo(() => {
    const prefs = loadStoredPrefs();
    applyDomWorkbenchAttrs(prefs.theme, prefs.marketColors, prefs.density);
    return prefs;
  }, []);

  const [theme, setThemeState] = useState<ThemeMode>(initial.theme);
  const [marketColors, setMarketColorsState] = useState<MarketColorConvention>(initial.marketColors);
  const [density, setDensityState] = useState<UiDensity>(initial.density);
  const [offlineMode, setOfflineModeState] = useState<boolean>(initial.offlineMode);
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(initial.sidebarCollapsed);
  const [sidebarUserPinned, setSidebarUserPinned] = useState<boolean>(false);
  const [mobileNavOpen, setMobileNavOpen] = useState<boolean>(false);

  const [watchlistCollapsed, setWatchlistCollapsed] = useState<boolean>(false);
  const [inspectorCollapsed, setInspectorCollapsed] = useState<boolean>(false);
  const [researchFullscreen, setResearchFullscreen] = useState<boolean>(false);

  const [customPresets, setCustomPresets] = useState<WorkspacePreset[]>(initial.customPresets);
  const [openTabs, setOpenTabs] = useState<ResearchTabItem[]>(() =>
    route.workspace === "research" && route.symbol
      ? upsertResearchTab(initial.openTabs, route.symbol)
      : initial.openTabs,
  );
  const [closedTabsStack, setClosedTabsStack] = useState<string[]>(initial.closedTabsStack);
  const openTabsRef = useRef<ResearchTabItem[]>(openTabs);
  openTabsRef.current = openTabs;
  const closedTabsStackRef = useRef<string[]>(closedTabsStack);
  closedTabsStackRef.current = closedTabsStack;
  const [taskSheetOpen, setTaskSheetOpen] = useState<boolean>(false);
  const [cmdPaletteOpen, setCmdPaletteOpen] = useState<boolean>(false);
  const [shortcutsOpen, setShortcutsOpen] = useState<boolean>(false);
  const [unreadDeltaCount, setUnreadDeltaCount] = useState<number>(0);
  const [activeJobCount, setActiveJobCount] = useState<number>(0);

  const [toast, setToast] = useState<ToastNotice | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const toastCounterRef = useRef<number>(0);
  const userToggledThemeRef = useRef<boolean>(false);

  // Sync activeSymbol & research tabs from route when entering /stock/:symbol
  useEffect(() => {
    if (route.workspace === "research" && route.symbol) {
      replay.syncSymbol(route.symbol, false);
      setOpenTabs((prev) => {
        const next = upsertResearchTab(prev, route.symbol);
        openTabsRef.current = next;
        return next;
      });
      if (route.query.replay_cutoff_utc) {
        replay.setReplayCutoffUtc(route.query.replay_cutoff_utc, false);
      }
      const tf = route.query.tf;
      if (tf === "15m" || tf === "1h" || tf === "4h" || tf === "1d" || tf === "1w") {
        replay.syncTimeframe(tf, false);
      }
    }
  }, [route.workspace, route.symbol, route.query.replay_cutoff_utc, route.query.tf, replay.syncSymbol, replay.setReplayCutoffUtc, replay.syncTimeframe]);

  // Apply root DOM attributes synchronously before paint for zero-FOUC theme, polarity, and density
  useLayoutEffect(() => {
    applyDomWorkbenchAttrs(theme, marketColors, density);
  }, [theme, marketColors, density]);

  useEffect(() => {
    setOfflineRequestMode(offlineMode);
  }, [offlineMode]);

  // Hydrate persisted presets/prefs from Electron WorkspaceStateStore if running in Desktop shell
  useEffect(() => {
    const bridge = typeof window !== "undefined" ? window.quantpilotDesktop : undefined;
    if (!bridge?.getWorkspaceState) return;
    let cancelled = false;
    bridge
      .getWorkspaceState()
      .then((ws) => {
        if (cancelled || !ws || typeof ws !== "object") return;
        const prefs = (ws as Record<string, unknown>).workbenchPrefs as Partial<PersistedPrefs> | undefined;
        if (!prefs) return;
        if (!userToggledThemeRef.current && (prefs.theme === "dark" || prefs.theme === "light")) {
          applyDomWorkbenchAttrs(prefs.theme, marketColors, density);
          setThemeState(prefs.theme);
        }
        if (prefs.marketColors === "cn" || prefs.marketColors === "us") setMarketColorsState(prefs.marketColors);
        if (prefs.density === "compact" || prefs.density === "standard") setDensityState(prefs.density);
        if (Array.isArray(prefs.customPresets)) {
          setCustomPresets(prefs.customPresets.slice(0, 12));
        }
        if (Array.isArray(prefs.openTabs) && prefs.openTabs.length > 0) {
          setOpenTabs((prev) => {
            const hydrated = normalizeResearchTabs(prefs.openTabs!, replay.activeSymbol);
            const merged = prev.reduce((acc, item) => upsertResearchTab(acc, item.symbol), hydrated);
            openTabsRef.current = merged;
            return merged;
          });
        }
        if (Array.isArray(prefs.closedTabsStack)) {
          const cleaned = prefs.closedTabsStack
            .filter((s): s is string => typeof s === "string")
            .map((s) => sanitizeSymbolParam(s, ""))
            .filter(Boolean)
            .slice(-MAX_CLOSED_TABS_STACK);
          closedTabsStackRef.current = cleaned;
          setClosedTabsStack(cleaned);
        }
      })
      .catch(() => {
        // Ignore IPC fallback errors in non-Electron context
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Persist preferences to localStorage + Electron saveWorkspaceState (debounced)
  useEffect(() => {
    const payload: PersistedPrefs = {
      theme,
      marketColors,
      density,
      offlineMode,
      sidebarCollapsed,
      activeSymbol: replay.activeSymbol,
      customPresets,
      openTabs,
      closedTabsStack,
    };
    if (typeof window !== "undefined" && window.localStorage) {
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
      } catch {
        // Ignore quota errors
      }
    }
    const bridge = typeof window !== "undefined" ? window.quantpilotDesktop : undefined;
    if (bridge?.saveWorkspaceState) {
      const timer = setTimeout(() => {
        bridge.saveWorkspaceState?.({ workbenchPrefs: payload }).catch(() => {});
      }, 320);
      return () => clearTimeout(timer);
    }
  }, [theme, marketColors, density, offlineMode, sidebarCollapsed, replay.activeSymbol, customPresets, openTabs, closedTabsStack]);

  const dismissToast = useCallback(() => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
      toastTimerRef.current = null;
    }
    setToast(null);
  }, []);

  // Max 1 non-blocking toast, auto-dismiss cleanly
  const showToast = useCallback((message: string, tone: ToastNotice["tone"] = "neutral") => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
    }
    toastCounterRef.current += 1;
    setToast({ id: toastCounterRef.current, message, tone });
    toastTimerRef.current = setTimeout(
      () => {
        toastTimerRef.current = null;
        setToast(null);
      },
      tone === "warn" ? 3800 : 2400,
    );
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  const setTheme = useCallback(
    (mode: ThemeMode) => {
      userToggledThemeRef.current = true;
      applyDomWorkbenchAttrs(mode, marketColors, density);
      writeStoredPrefsSync({ theme: mode });
      setThemeState(mode);
    },
    [marketColors, density],
  );
  const toggleTheme = useCallback(() => {
    userToggledThemeRef.current = true;
    setThemeState((prev) => {
      const next: ThemeMode = prev === "light" ? "dark" : "light";
      applyDomWorkbenchAttrs(next, marketColors, density);
      writeStoredPrefsSync({ theme: next });
      return next;
    });
  }, [marketColors, density]);

  const setMarketColors = useCallback((conv: MarketColorConvention) => setMarketColorsState(conv), []);
  const setDensity = useCallback((d: UiDensity) => setDensityState(d), []);

  const setOfflineMode = useCallback(
    (offline: boolean) => {
      setOfflineModeState(offline);
      showToast(
        offline ? "已切换至离线研究模式（联网拉取自动排队）" : "已恢复本机离线就绪状态",
        offline ? "warn" : "positive",
      );
    },
    [showToast],
  );

  const toggleOfflineMode = useCallback(() => {
    setOfflineMode(!offlineMode);
  }, [offlineMode, setOfflineMode]);

  const toggleSidebar = useCallback(() => {
    setSidebarUserPinned(true);
    setSidebarCollapsed((prev) => !prev);
  }, []);

  const toggleWatchlist = useCallback(() => setWatchlistCollapsed((prev) => !prev), []);
  const toggleInspector = useCallback(() => setInspectorCollapsed((prev) => !prev), []);
  const toggleResearchFullscreen = useCallback(() => setResearchFullscreen((prev) => !prev), []);

  const setActiveSymbol = useCallback(
    (sym: string) => {
      replay.syncSymbol(sym, true);
    },
    [replay],
  );

  const openResearchTab = useCallback(
    (sym: string) => {
      const clean = sanitizeSymbolParam(sym, DEFAULT_SYMBOL);
      const next = upsertResearchTab(openTabsRef.current, clean);
      openTabsRef.current = next;
      setOpenTabs(next);
      openSymbol(clean);
    },
    [openSymbol],
  );

  const closeResearchTab = useCallback(
    (sym: string, opts?: { readonly fromShortcut?: boolean }): boolean => {
      const currentActive = route.workspace === "research" && route.symbol ? route.symbol : replay.activeSymbol;
      const result = closeResearchTabItem(
        {
          tabs: openTabsRef.current,
          closedStack: closedTabsStackRef.current,
          activeSymbol: currentActive,
        },
        sym,
      );
      if (result.blockedByPin) {
        const clean = sanitizeSymbolParam(sym, currentActive);
        showToast(`标签 ${clean} 已固定，取消固定后方可关闭`, "warn");
        return false;
      }
      if (!result.closed) {
        return false;
      }
      openTabsRef.current = result.tabs;
      closedTabsStackRef.current = result.closedStack;
      setOpenTabs(result.tabs);
      setClosedTabsStack(result.closedStack);
      if (result.nextActiveSymbol !== currentActive) {
        openSymbol(result.nextActiveSymbol);
      }
      if (opts?.fromShortcut) {
        const clean = sanitizeSymbolParam(sym, currentActive);
        showToast(`已关闭标签 ${clean}（按 ${formatModShortcut("Shift+T")} 可恢复）`, "neutral");
      }
      return true;
    },
    [route.workspace, route.symbol, replay.activeSymbol, openSymbol, showToast],
  );

  const reopenLastClosedTab = useCallback((): string | null => {
    const result = reopenLastClosedResearchTab({
      tabs: openTabsRef.current,
      closedStack: closedTabsStackRef.current,
    });
    openTabsRef.current = result.tabs;
    closedTabsStackRef.current = result.closedStack;
    setOpenTabs(result.tabs);
    setClosedTabsStack(result.closedStack);
    if (result.reopenedSymbol) {
      openSymbol(result.reopenedSymbol);
    }
    return result.reopenedSymbol;
  }, [openSymbol]);

  const reorderTabs = useCallback((fromSymbol: string, toSymbol: string) => {
    setOpenTabs((prev) => {
      const next = reorderResearchTabs(prev, fromSymbol, toSymbol);
      openTabsRef.current = next;
      return next;
    });
  }, []);

  const togglePinTab = useCallback((sym: string) => {
    setOpenTabs((prev) => {
      const next = togglePinResearchTab(prev, sym);
      openTabsRef.current = next;
      return next;
    });
  }, []);

  const savedPresets = useMemo<WorkspacePreset[]>(
    () => [...BUILTIN_WORKSPACE_PRESETS, ...customPresets],
    [customPresets],
  );

  const saveCurrentAsPreset = useCallback(
    (label?: string): WorkspacePreset => {
      const idx = customPresets.length + 1;
      const preset: WorkspacePreset = {
        id: `custom_${Date.now().toString(36)}`,
        label: label?.trim() || `自定义 ${idx} (${replay.activeSymbol})`,
        workspace: route.workspace,
        symbol: replay.activeSymbol,
        tf: replay.activeTimeframe,
        split: replay.splitMode,
        density,
        theme,
      };
      setCustomPresets((prev) => [...prev.slice(-11), preset]);
      showToast(`已保存工作区预设「${preset.label}」`, "positive");
      return preset;
    },
    [customPresets.length, replay.activeSymbol, replay.activeTimeframe, replay.splitMode, route.workspace, density, theme, showToast],
  );

  const applyPreset = useCallback(
    (presetId: string) => {
      const found = savedPresets.find((p) => p.id === presetId);
      if (!found) return;
      if (found.density) setDensityState(found.density);
      if (found.theme) setTheme(found.theme);
      if (found.symbol) replay.syncSymbol(found.symbol, true);
      if (found.tf) replay.syncTimeframe(found.tf, true);
      if (found.split !== undefined) replay.setSplitMode(found.split);
      openWorkspace(found.workspace, { symbol: found.symbol ?? replay.activeSymbol });
      showToast(`已切换至「${found.label}」`);
    },
    [savedPresets, replay, openWorkspace, setTheme, showToast],
  );

  const toggleTaskSheet = useCallback(() => setTaskSheetOpen((prev) => !prev), []);
  const toggleCmdPalette = useCallback(() => setCmdPaletteOpen((prev) => !prev), []);
  const toggleShortcuts = useCallback(() => setShortcutsOpen((prev) => !prev), []);

  // Wire native Electron macOS/Win/Linux menu actions directly into shell state
  useEffect(() => {
    const bridge = typeof window !== "undefined" ? window.quantpilotDesktop : undefined;
    if (!bridge?.onMenuAction) return;
    return bridge.onMenuAction((evt) => {
      switch (evt.action) {
        case "command-palette:toggle":
          setCmdPaletteOpen((prev) => !prev);
          break;
        case "view:toggle-nav-rail":
          toggleSidebar();
          break;
        case "view:toggle-inspector":
          toggleInspector();
          break;
        case "navigate:settings":
          navigate("/settings");
          break;
        case "navigate:workspace":
          if (evt.route) navigate(evt.route);
          break;
        case "workspace:save-layout":
          saveCurrentAsPreset();
          break;
        default:
          break;
      }
    });
  }, [navigate, toggleSidebar, toggleInspector, saveCurrentAsPreset]);

  const value = useMemo<WorkbenchContextValue>(
    () => ({
      theme,
      setTheme,
      toggleTheme,
      marketColors,
      setMarketColors,
      density,
      setDensity,
      offlineMode,
      setOfflineMode,
      toggleOfflineMode,
      sidebarCollapsed,
      sidebarUserPinned,
      toggleSidebar,
      mobileNavOpen,
      setMobileNavOpen,
      watchlistCollapsed,
      toggleWatchlist,
      inspectorCollapsed,
      toggleInspector,
      researchFullscreen,
      setResearchFullscreen,
      toggleResearchFullscreen,
      activeSymbol: replay.activeSymbol,
      setActiveSymbol,
      openTabs,
      closedTabsStack,
      openResearchTab,
      closeResearchTab,
      reopenLastClosedTab,
      reorderTabs,
      togglePinTab,
      savedPresets,
      saveCurrentAsPreset,
      applyPreset,
      taskSheetOpen,
      setTaskSheetOpen,
      toggleTaskSheet,
      cmdPaletteOpen,
      setCmdPaletteOpen,
      toggleCmdPalette,
      shortcutsOpen,
      setShortcutsOpen,
      toggleShortcuts,
      unreadDeltaCount,
      setUnreadDeltaCount,
      activeJobCount,
      setActiveJobCount,
      toast,
      showToast,
      dismissToast,
    }),
    [
      theme,
      setTheme,
      toggleTheme,
      marketColors,
      setMarketColors,
      density,
      setDensity,
      offlineMode,
      setOfflineMode,
      toggleOfflineMode,
      sidebarCollapsed,
      sidebarUserPinned,
      toggleSidebar,
      mobileNavOpen,
      watchlistCollapsed,
      toggleWatchlist,
      inspectorCollapsed,
      toggleInspector,
      researchFullscreen,
      toggleResearchFullscreen,
      replay.activeSymbol,
      setActiveSymbol,
      openTabs,
      closedTabsStack,
      openResearchTab,
      closeResearchTab,
      reopenLastClosedTab,
      reorderTabs,
      togglePinTab,
      savedPresets,
      saveCurrentAsPreset,
      applyPreset,
      taskSheetOpen,
      toggleTaskSheet,
      cmdPaletteOpen,
      toggleCmdPalette,
      shortcutsOpen,
      toggleShortcuts,
      unreadDeltaCount,
      activeJobCount,
      toast,
      showToast,
      dismissToast,
    ],
  );

  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
}

export function useWorkbench(): WorkbenchContextValue {
  const ctx = useContext(WorkbenchContext);
  if (!ctx) {
    throw new Error("useWorkbench must be used inside <WorkbenchProvider>");
  }
  return ctx;
}
