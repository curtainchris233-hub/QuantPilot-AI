import React, { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Briefcase,
  CandlestickChart,
  Clock,
  LayoutGrid,
  Menu,
  Moon,
  PanelLeft,
  Search,
  Sun,
  TrendingUp,
} from "lucide-react";
import { fetchJobs } from "@/lib/apiV2";
import { createKeyboardRegistry, formatModShortcut } from "@/lib/keyboardRegistry";
import { useReplayBarrier, type ResearchTimeframe } from "@/lib/ReplayBarrierContext";
import { useRouter, type WorkspaceId } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import { CommandPalette } from "./CommandPalette";
import { DisplayPrefsPopover } from "./DisplayPrefsPopover";
import { ShortcutsModal } from "./ShortcutsModal";
import { TaskAndDataSheet } from "./TaskAndDataSheet";

export interface AppShellProps {
  readonly children: React.ReactNode;
}

const WORKSPACE_TITLES: Readonly<Record<WorkspaceId, string>> = Object.freeze({
  today: "今日简报",
  research: "证券研究",
  strategy: "策略库",
  market: "市场发现",
  portfolio: "机会与复盘",
  settings: "设置与数据源",
});

const TF_SHORTCUT_MAP: Readonly<Record<string, ResearchTimeframe>> = Object.freeze({
  "1": "15m",
  "2": "1h",
  "3": "4h",
  "4": "1d",
  "5": "1w",
});

export const AppShell: React.FC<AppShellProps> = ({ children }) => {
  const { route, openWorkspace, openSymbol } = useRouter();
  const replay = useReplayBarrier();
  const {
    theme,
    toggleTheme,
    offlineMode,
    toggleOfflineMode,
    sidebarCollapsed,
    sidebarUserPinned,
    toggleSidebar,
    mobileNavOpen,
    setMobileNavOpen,
    toggleWatchlist,
    toggleInspector,
    researchFullscreen,
    setResearchFullscreen,
    toggleResearchFullscreen,
    activeSymbol,
    openTabs,
    closeResearchTab,
    reopenLastClosedTab,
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
    activeJobCount,
    setActiveJobCount,
    toast,
    showToast,
  } = useWorkbench();

  const [prefsOpen, setPrefsOpen] = useState(false);
  const prefsTriggerRef = useRef<HTMLButtonElement | null>(null);

  const isResearch = route.workspace === "research";

  // Auto-compact outer sidebar to 56px icon rail on /stock/:symbol unless user pinned it
  const isSidebarRail = sidebarUserPinned ? sidebarCollapsed : isResearch || sidebarCollapsed;

  // Lightweight background job count poll for serene topbar activity badge
  const jobsBadgeQuery = useQuery({
    queryKey: ["v2-jobs-badge"],
    queryFn: ({ signal }) => fetchJobs({ limit: 20 }, signal),
    refetchInterval: offlineMode ? false : 15_000,
    staleTime: 10_000,
    retry: false,
  });

  useEffect(() => {
    const active = jobsBadgeQuery.data?.data?.active_count;
    if (typeof active === "number") {
      setActiveJobCount(active);
    }
  }, [jobsBadgeQuery.data, setActiveJobCount]);

  // Zero-conflict global keyboard registry binding
  const registry = useMemo(() => createKeyboardRegistry(), []);

  useEffect(() => {
    registry.clear();

    registry.register({
      id: "cmd-palette-mod-k",
      combo: "mod+k",
      scope: "global",
      description: "打开或关闭命令面板",
      allowInInput: true,
      handler: () => {
        setPrefsOpen(false);
        toggleCmdPalette();
      },
    });

    registry.register({
      id: "cmd-palette-slash",
      combo: "/",
      scope: "global",
      description: "打开命令面板",
      handler: () => {
        setPrefsOpen(false);
        setCmdPaletteOpen(true);
      },
    });

    registry.register({
      id: "sidebar-toggle",
      combo: "mod+\\",
      scope: "global",
      description: "收起或展开侧栏",
      allowInInput: true,
      handler: () => toggleSidebar(),
    });

    registry.register({
      id: "settings-comma",
      combo: "mod+,",
      scope: "global",
      description: "打开设置与数据源",
      allowInInput: true,
      handler: () => openWorkspace("settings"),
    });

    const wsOrder: WorkspaceId[] = ["today", "research", "strategy", "market", "portfolio", "settings"];
    wsOrder.forEach((ws, idx) => {
      registry.register({
        id: `ws-switch-${idx + 1}`,
        combo: `mod+${idx + 1}`,
        scope: "global",
        description: `切换至${WORKSPACE_TITLES[ws]}`,
        allowInInput: true,
        handler: () => {
          setMobileNavOpen(false);
          if (ws === "research") openSymbol(activeSymbol);
          else openWorkspace(ws);
        },
      });
    });

    registry.register({
      id: "reopen-closed-tab",
      combo: "Mod+Shift+T",
      scope: "global",
      description: "重新打开最近关闭的研究标签",
      allowInInput: true,
      handler: () => {
        const reopened = reopenLastClosedTab();
        if (reopened) {
          showToast(`已恢复研究标签 ${reopened} (${formatModShortcut("Shift+T")})`, "positive");
        } else {
          showToast("暂无可恢复的已关闭研究标签", "neutral");
        }
      },
    });

    registry.register({
      id: "shortcuts-modal",
      combo: "?",
      scope: "global",
      description: "打开键盘快捷键速查",
      handler: () => {
        setPrefsOpen(false);
        toggleShortcuts();
      },
    });

    registry.register({
      id: "escape-dismiss",
      combo: "escape",
      scope: "global",
      description: "关闭当前弹层或退出全屏",
      allowInInput: true,
      handler: () => {
        if (cmdPaletteOpen) {
          setCmdPaletteOpen(false);
        } else if (shortcutsOpen) {
          setShortcutsOpen(false);
        } else if (prefsOpen) {
          setPrefsOpen(false);
        } else if (taskSheetOpen) {
          setTaskSheetOpen(false);
        } else if (mobileNavOpen) {
          setMobileNavOpen(false);
        } else if (researchFullscreen) {
          setResearchFullscreen(false);
        }
      },
    });

    // Research-scoped shortcuts
    registry.register({
      id: "research-watchlist-toggle",
      combo: "mod+[",
      scope: "research",
      description: "收起或展开左侧自选列表",
      allowInInput: true,
      handler: () => toggleWatchlist(),
    });

    registry.register({
      id: "research-inspector-toggle",
      combo: "mod+]",
      scope: "research",
      description: "收起或展开右侧深度检视面板",
      allowInInput: true,
      handler: () => toggleInspector(),
    });

    registry.register({
      id: "research-close-tab",
      combo: "mod+w",
      scope: "research",
      description: "关闭当前未固定研究标签",
      allowInInput: true,
      when: () => {
        const curSym = route.symbol || activeSymbol;
        const curTab = openTabs.find((t) => t.symbol === curSym);
        return Boolean(curTab?.pinned) || openTabs.length > 1;
      },
      handler: () => {
        const curSym = route.symbol || activeSymbol;
        closeResearchTab(curSym, { fromShortcut: true });
      },
    });

    Object.entries(TF_SHORTCUT_MAP).forEach(([key, tf]) => {
      registry.register({
        id: `research-tf-${tf}`,
        combo: key,
        scope: "research",
        description: `切换周期至 ${tf}`,
        handler: () => {
          replay.setSplitMode(false);
          replay.syncTimeframe(tf, true);
        },
      });
    });

    registry.register({
      id: "research-replay-toggle",
      combo: "r",
      scope: "research",
      description: "开启或退出防前视历史回放",
      handler: () => replay.toggleReplay(),
    });

    registry.register({
      id: "research-fullscreen-toggle",
      combo: "f",
      scope: "research",
      description: "切换 K 线专注全屏模式",
      handler: () => toggleResearchFullscreen(),
    });

    registry.register({
      id: "research-replay-step-back",
      combo: "arrowleft",
      scope: "research",
      description: "回放后退一根 K 线",
      when: () => replay.replayActive,
      handler: () => {
        window.dispatchEvent(new CustomEvent("qp:replay-step", { detail: { delta: -1 } }));
      },
    });

    registry.register({
      id: "research-replay-step-forward",
      combo: "arrowright",
      scope: "research",
      description: "回放前进一根 K 线",
      when: () => replay.replayActive,
      handler: () => {
        window.dispatchEvent(new CustomEvent("qp:replay-step", { detail: { delta: 1 } }));
      },
    });
  }, [
    registry,
    route.symbol,
    activeSymbol,
    openTabs,
    closeResearchTab,
    reopenLastClosedTab,
    showToast,
    cmdPaletteOpen,
    shortcutsOpen,
    prefsOpen,
    taskSheetOpen,
    mobileNavOpen,
    researchFullscreen,
    replay,
    toggleCmdPalette,
    setCmdPaletteOpen,
    toggleSidebar,
    openWorkspace,
    openSymbol,
    setMobileNavOpen,
    toggleShortcuts,
    setShortcutsOpen,
    setTaskSheetOpen,
    setResearchFullscreen,
    toggleWatchlist,
    toggleInspector,
    toggleResearchFullscreen,
  ]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      // While Spotlight palette is open, let the palette handle arrows/enter/esc except ⌘K
      if (cmdPaletteOpen && !((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k")) {
        return;
      }
      registry.dispatch(e, route.workspace);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [registry, route.workspace, cmdPaletteOpen]);

  const handleNavClick = (ws: WorkspaceId) => {
    setMobileNavOpen(false);
    if (ws === "research") {
      openSymbol(activeSymbol);
    } else if (ws === "portfolio") {
      openWorkspace("portfolio", { portfolioTab: "opportunities" });
    } else {
      openWorkspace(ws);
    }
  };

  const frameClasses = [
    "app-frame",
    isResearch ? "is-research" : "",
    isSidebarRail ? "sidebar-rail" : "",
    mobileNavOpen ? "mobile-nav-open" : "",
    taskSheetOpen ? "sheet-pushed" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <>
      <div id="appFrame" className={frameClasses}>
        {/* Mobile Sidebar Scrim */}
        <div
          className={`scrim scrim-sidebar ${mobileNavOpen ? "is-open" : ""}`}
          aria-hidden={!mobileNavOpen}
          onClick={() => setMobileNavOpen(false)}
        />

        {/* Left Translucent macOS Sidebar (184px -> 56px icon rail on /stock/:symbol) */}
        <aside className="sidebar" aria-label="主导航">
          <div className="sidebar-top">
            <div className="traffic-lights" aria-hidden="true">
              <span className="tl tl-close" />
              <span className="tl tl-min" />
              <span className="tl tl-max" />
            </div>
            <span className="brand-wordmark">QuantPilot</span>
            <button
              type="button"
              className="icon-btn sidebar-collapse-btn"
              title={`收起 / 展开侧栏 (${formatModShortcut("\\")})`}
              aria-label="收起或展开侧栏"
              onClick={toggleSidebar}
            >
              <PanelLeft size={15} strokeWidth={1.5} />
            </button>
          </div>

          <nav className="sidebar-nav">
            <div className="nav-group">
              <div className="nav-group-label">工作台</div>

              <button
                type="button"
                className={`nav-item ${route.workspace === "today" ? "active" : ""}`}
                title={`今日简报 (${formatModShortcut("1")})`}
                onClick={() => handleNavClick("today")}
              >
                <span className="nav-icon" aria-hidden="true">
                  <Clock size={15} strokeWidth={1.6} />
                </span>
                <span className="nav-label">今日简报</span>
                {unreadDeltaCount > 0 ? <span className="nav-count">{unreadDeltaCount}</span> : null}
              </button>

              <button
                type="button"
                className={`nav-item ${route.workspace === "research" ? "active" : ""}`}
                title={`证券研究 (${formatModShortcut("2")})`}
                onClick={() => handleNavClick("research")}
              >
                <span className="nav-icon" aria-hidden="true">
                  <CandlestickChart size={15} strokeWidth={1.6} />
                </span>
                <span className="nav-label">证券研究</span>
              </button>

              <button
                type="button"
                className={`nav-item ${route.workspace === "strategy" ? "active" : ""}`}
                title={`策略库 (${formatModShortcut("3")})`}
                onClick={() => handleNavClick("strategy")}
              >
                <span className="nav-icon" aria-hidden="true">
                  <TrendingUp size={15} strokeWidth={1.6} />
                </span>
                <span className="nav-label">策略库</span>
              </button>
            </div>

            <div className="nav-divider" role="separator" />

            <div className="nav-group">
              <div className="nav-group-label">更多</div>

              <button
                type="button"
                className={`nav-item ${route.workspace === "market" ? "active" : ""}`}
                title={`市场发现 (${formatModShortcut("4")})`}
                onClick={() => handleNavClick("market")}
              >
                <span className="nav-icon" aria-hidden="true">
                  <LayoutGrid size={15} strokeWidth={1.6} />
                </span>
                <span className="nav-label">市场发现</span>
              </button>

              <button
                type="button"
                className={`nav-item ${route.workspace === "portfolio" ? "active" : ""}`}
                title={`机会与复盘 (${formatModShortcut("5")})`}
                onClick={() => handleNavClick("portfolio")}
              >
                <span className="nav-icon" aria-hidden="true">
                  <Briefcase size={15} strokeWidth={1.6} />
                </span>
                <span className="nav-label">机会与复盘</span>
              </button>
            </div>
          </nav>

          <div className="sidebar-footer">
            <button
              type="button"
              className="sidebar-status-row"
              title="点击切换离线研究模式：本机 Parquet 行情、Wilder 指标、历史回放与本地模型均支持零联网运行"
              onClick={toggleOfflineMode}
            >
              <span
                className={`status-dot ${offlineMode ? "status-dot-warn" : "status-dot-ok"}`}
                aria-hidden="true"
              />
              <span className="nav-label">{offlineMode ? "离线研究模式" : "本机离线就绪"}</span>
            </button>

            <button
              type="button"
              className={`nav-item nav-item-quiet ${route.workspace === "settings" ? "active" : ""}`}
              title={`设置与数据源 (${formatModShortcut("6")})`}
              onClick={() => handleNavClick("settings")}
            >
              <span className="nav-icon" aria-hidden="true">
                {/* Classic 6-tooth Apple cog icon */}
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                  <circle cx="8" cy="8" r="2.1" stroke="currentColor" strokeWidth="1.3" />
                  <path
                    d="M6.7 2.2H9.3L9.7 3.7C10.1 3.9 10.5 4.1 10.8 4.4L12.3 3.9L13.6 6.1L12.4 7.2C12.5 7.5 12.5 7.7 12.5 8C12.5 8.3 12.5 8.5 12.4 8.8L13.6 9.9L12.3 12.1L10.8 11.6C10.5 11.9 10.1 12.1 9.7 12.3L9.3 13.8H6.7L6.3 12.3C5.9 12.1 5.5 11.9 5.2 11.6L3.7 12.1L2.4 9.9L3.6 8.8C3.5 8.5 3.5 8.3 3.5 8C3.5 7.7 3.5 7.5 3.6 7.2L2.4 6.1L3.7 3.9L5.2 4.4C5.5 4.1 5.9 3.9 6.3 3.7L6.7 2.2Z"
                    stroke="currentColor"
                    strokeWidth="1.25"
                    strokeLinejoin="round"
                  />
                </svg>
              </span>
              <span className="nav-label">设置与数据源</span>
            </button>
          </div>
        </aside>

        {/* Main Workspace Shell */}
        <div className="workspace-shell">
          {/* Floating 44px Translucent Topbar — ONLY 3 serene clusters */}
          <header className="topbar" role="banner">
            <div className="topbar-left">
              <button
                type="button"
                className="icon-btn mobile-only"
                aria-label="打开导航"
                onClick={() => setMobileNavOpen(!mobileNavOpen)}
              >
                <Menu size={17} strokeWidth={1.6} />
              </button>
              <div className="topbar-title">
                {isResearch ? (
                  <>
                    <span>证券研究</span>
                    <span className="crumb-muted"> · {route.symbol || activeSymbol}</span>
                    {replay.replayActive ? (
                      <span
                        className="delta-pill delta-warn"
                        style={{ marginLeft: 8, fontSize: 10.5 }}
                      >
                        防前视回放
                      </span>
                    ) : null}
                  </>
                ) : (
                  WORKSPACE_TITLES[route.workspace]
                )}
              </div>
            </div>

            <div className="topbar-center">
              <button
                type="button"
                className="spotlight-trigger"
                onClick={() => {
                  setPrefsOpen(false);
                  setCmdPaletteOpen(true);
                }}
              >
                <Search size={14} strokeWidth={1.6} aria-hidden="true" />
                <span className="spotlight-placeholder">搜索标的、策略或命令…</span>
                <kbd className="kbd-hint" aria-hidden="true">{formatModShortcut("K")}</kbd>
              </button>
            </div>

            <div className="topbar-right">
              <button
                type="button"
                className={`icon-btn topbar-task-btn ${taskSheetOpen ? "is-active" : ""}`}
                title="本地任务与数据中心"
                aria-label={
                  activeJobCount > 0
                    ? `打开本地任务与数据中心（${activeJobCount} 项进行中）`
                    : "打开本地任务与数据中心"
                }
                onClick={() => {
                  setPrefsOpen(false);
                  toggleTaskSheet();
                }}
              >
                <Activity size={16} strokeWidth={1.55} aria-hidden="true" />
                {activeJobCount > 0 ? <span className="micro-badge">{activeJobCount}</span> : null}
              </button>

              <button
                ref={prefsTriggerRef}
                type="button"
                className={`icon-btn ${prefsOpen ? "is-active" : ""}`}
                title="显示偏好与工作区预设 (Aa)"
                aria-label="显示偏好与工作区预设"
                aria-haspopup="dialog"
                aria-expanded={prefsOpen}
                onClick={() => setPrefsOpen((prev) => !prev)}
              >
                <span aria-hidden="true" style={{ fontSize: 12.5, fontWeight: 600, letterSpacing: "-0.02em" }}>
                  Aa
                </span>
              </button>

              <button
                id="btnTheme"
                type="button"
                className="icon-btn"
                title={theme === "dark" ? "切换至浅色主题" : "切换至深色主题"}
                aria-label={theme === "dark" ? "切换至浅色主题" : "切换至深色主题"}
                aria-pressed={theme === "dark"}
                data-theme-mode={theme}
                onClick={toggleTheme}
              >
                {theme === "dark" ? (
                  <Sun size={16} strokeWidth={1.55} />
                ) : (
                  <Moon size={16} strokeWidth={1.55} />
                )}
              </button>
            </div>
          </header>

          {/* Subtle scroll-edge fade directly beneath floating topbar */}
          <div className="topbar-edge-fade" aria-hidden="true" />

          {/* Main Stage */}
          <main className="main-stage" role="main">
            {children}
          </main>
        </div>
      </div>

      {/* Origin-Aware Display Preferences Popover */}
      <DisplayPrefsPopover
        open={prefsOpen}
        anchorEl={prefsTriggerRef.current}
        onClose={() => setPrefsOpen(false)}
      />

      {/* Right Slide-Over Sheet: 本地任务与数据中心 */}
      <TaskAndDataSheet open={taskSheetOpen} onClose={() => setTaskSheetOpen(false)} />

      {/* 0ms Instant Spotlight Command Palette (⌘K) */}
      <CommandPalette open={cmdPaletteOpen} onClose={() => setCmdPaletteOpen(false)} />

      {/* Centered Keyboard Shortcuts Modal (?) */}
      <ShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />

      {/* Max 1 non-blocking Toast (z-index 58, strictly below popovers & modals) */}
      <div className="toast-stack toast-host" aria-live="polite" aria-atomic="true">
        {toast ? (
          <div key={toast.id} className="toast-item toast is-shown">
            <span
              className={`status-dot toast-dot ${
                toast.tone === "positive"
                  ? "status-dot-ok"
                  : toast.tone === "warn"
                    ? "status-dot-warn"
                    : "status-dot-accent"
              }`}
              aria-hidden="true"
            />
            <span className="toast-msg">{toast.message}</span>
          </div>
        ) : null}
      </div>
    </>
  );
};
