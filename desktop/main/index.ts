import fs from "node:fs";
import path from "node:path";
import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  nativeTheme,
  protocol,
  safeStorage,
  screen,
  session,
  shell,
} from "electron";
import { CloudTokenStore } from "./cloudTokenStore";
import {
  buildApplicationMenuTemplate,
  forwardMenuActionToWindow,
  registerDesktopIpcHandlers,
  type DesktopMenuActionPayload,
} from "./ipcHandlers";
import { DesktopLifecycleController } from "./lifecycle";
import {
  LOOPBACK_HOST,
  allocateLoopbackPort,
  detectLegacyWindowsRoamingDataDir,
  loadBuildMetadata,
  mintLocalSessionToken,
  resolveDefaultUserDataRoot,
  resolveUserDataLayout,
  type BuildMetadata,
  type UserDataLayout,
} from "./runtimeConfig";
import {
  APP_PROTOCOL_SCHEME,
  PRIVILEGED_APP_SCHEME,
  attachDesktopCspHeaders,
  attachLocalApiHeaderInjection,
  attachWindowSecurityGuards,
  buildDesktopCspHeader,
  createAppProtocolHandler,
  createHardenedWebPreferences,
  validateSecondaryChartRequest,
} from "./securityPolicy";
import { SidecarManager } from "./sidecarManager";
import {
  MAX_SECONDARY_CHART_WINDOWS,
  MIN_WINDOW_HEIGHT,
  MIN_WINDOW_WIDTH,
  SECONDARY_WINDOW_RESTORE_STAGGER_MS,
  WORKSPACE_STATE_V2_FILENAME,
  WorkspaceStateStore,
  computeSecondaryWindowBounds,
  recoverDetachedWindowStates,
  recoverVisibleWindowBounds,
  sanitizeWorkspaceRoute,
  type PersistedSecondaryWindowState,
  type RecoveredWindowBounds,
  type WindowStateSnapshot,
  type WorkspaceStateV2,
} from "./windowState";

if (process.platform === "win32") {
  app.setAppUserModelId("com.quantpilot.workstation");
}

// ===========================================================================
// Privileged Custom Scheme Registration (MUST execute synchronously before app.whenReady())
// ===========================================================================
protocol.registerSchemesAsPrivileged([PRIVILEGED_APP_SCHEME]);

const WORKSPACE_SAVE_DEBOUNCE_MS = 300;

interface SecondaryWindowRecord {
  readonly windowKey: string;
  readonly symbol: string;
  readonly interval: string;
  readonly browserWindow: BrowserWindow;
}

let primaryWindow: BrowserWindow | null = null;
let sidecarManager: SidecarManager | null = null;
let lifecycleController: DesktopLifecycleController | null = null;
let workspaceStateStore: WorkspaceStateStore | null = null;
let lastRecoveredBounds: RecoveredWindowBounds | null = null;
let workspaceSaveTimer: ReturnType<typeof setTimeout> | null = null;
const secondaryWindows = new Map<string, SecondaryWindowRecord>();

function resolvePreloadPath(): string {
  return path.join(__dirname, "..", "preload", "index.js");
}

function focusPrimaryWindow(): void {
  if (!primaryWindow || primaryWindow.isDestroyed()) return;
  if (primaryWindow.isMinimized()) {
    primaryWindow.restore();
  }
  primaryWindow.show();
  primaryWindow.focus();
}

function extractCurrentRoute(win: BrowserWindow, uiOrigin: string): string | undefined {
  try {
    const rawUrl = win.webContents.getURL();
    if (!rawUrl || !rawUrl.startsWith(uiOrigin)) return undefined;
    const parsed = new URL(rawUrl);
    return sanitizeWorkspaceRoute(`${parsed.pathname}${parsed.search}`);
  } catch {
    return undefined;
  }
}

function collectDetachedWindowStates(): PersistedSecondaryWindowState[] {
  const result: PersistedSecondaryWindowState[] = [];
  for (const entry of secondaryWindows.values()) {
    if (result.length >= MAX_SECONDARY_CHART_WINDOWS) break;
    if (entry.browserWindow.isDestroyed()) continue;
    const bounds = entry.browserWindow.getBounds();
    const display = screen.getDisplayMatching(bounds);
    result.push({
      windowKey: entry.windowKey,
      symbol: entry.symbol,
      interval: entry.interval,
      bounds,
      displayId: display.id,
    });
  }
  return result;
}

function persistWorkspaceStateNow(): void {
  if (workspaceSaveTimer) {
    clearTimeout(workspaceSaveTimer);
    workspaceSaveTimer = null;
  }
  if (!workspaceStateStore || !primaryWindow || primaryWindow.isDestroyed()) return;
  const bounds = primaryWindow.getBounds();
  const display = screen.getDisplayMatching(bounds);
  const currentRoute = sidecarManager ? extractCurrentRoute(primaryWindow, sidecarManager.uiOrigin) : undefined;
  workspaceStateStore.save({
    primaryWindow: {
      x: bounds.x,
      y: bounds.y,
      width: bounds.width,
      height: bounds.height,
      isMaximized: primaryWindow.isMaximized(),
      isFullScreen: primaryWindow.isFullScreen(),
      displayId: display.id,
      ...(currentRoute ? { route: currentRoute } : {}),
    },
    detachedWindows: collectDetachedWindowStates(),
  });
}

function scheduleWorkspaceStateSave(): void {
  if (workspaceSaveTimer) {
    clearTimeout(workspaceSaveTimer);
  }
  workspaceSaveTimer = setTimeout(() => {
    workspaceSaveTimer = null;
    persistWorkspaceStateNow();
  }, WORKSPACE_SAVE_DEBOUNCE_MS);
}

function ensureAllWindowsVisibleOnDisplays(): void {
  if (primaryWindow && !primaryWindow.isDestroyed()) {
    const current = primaryWindow.getBounds();
    const recovered = recoverVisibleWindowBounds(
      {
        ...current,
        isMaximized: primaryWindow.isMaximized(),
        isFullScreen: primaryWindow.isFullScreen(),
      },
      screen,
    );
    lastRecoveredBounds = recovered;
    if (recovered.wasRecoveredFromOffscreen) {
      primaryWindow.setBounds({
        x: recovered.x,
        y: recovered.y,
        width: recovered.width,
        height: recovered.height,
      });
    }
  }

  for (const entry of secondaryWindows.values()) {
    if (entry.browserWindow.isDestroyed()) continue;
    const current = entry.browserWindow.getBounds();
    const recovered = recoverVisibleWindowBounds(
      {
        ...current,
        isMaximized: entry.browserWindow.isMaximized(),
        isFullScreen: entry.browserWindow.isFullScreen(),
      },
      screen,
      800,
      560,
    );
    if (recovered.wasRecoveredFromOffscreen) {
      entry.browserWindow.setBounds({
        x: recovered.x,
        y: recovered.y,
        width: recovered.width,
        height: recovered.height,
      });
    }
  }
}

function closeAllSecondaryChartWindows(): void {
  for (const entry of Array.from(secondaryWindows.values())) {
    if (!entry.browserWindow.isDestroyed()) {
      entry.browserWindow.close();
    }
  }
}

function dispatchMenuActionToActiveWindow(payload: DesktopMenuActionPayload): void {
  if (!sidecarManager) return;
  const focused = BrowserWindow.getFocusedWindow();
  if (focused && forwardMenuActionToWindow(focused, sidecarManager.uiOrigin, payload)) {
    return;
  }
  if (primaryWindow && !primaryWindow.isDestroyed()) {
    forwardMenuActionToWindow(primaryWindow, sidecarManager.uiOrigin, payload);
  }
}

function getWindowStateSnapshot(): WindowStateSnapshot {
  const allDisplays = screen.getAllDisplays();
  const primaryDisp = screen.getPrimaryDisplay();
  const bounds =
    primaryWindow && !primaryWindow.isDestroyed()
      ? primaryWindow.getBounds()
      : lastRecoveredBounds
        ? {
            x: lastRecoveredBounds.x,
            y: lastRecoveredBounds.y,
            width: lastRecoveredBounds.width,
            height: lastRecoveredBounds.height,
          }
        : { ...primaryDisp.workArea };

  const matchedDisplay = screen.getDisplayMatching(bounds) || primaryDisp;
  const secondaryList = Array.from(secondaryWindows.values())
    .filter((entry) => !entry.browserWindow.isDestroyed())
    .map((entry) => ({
      windowKey: entry.windowKey,
      symbol: entry.symbol,
      interval: entry.interval,
      bounds: entry.browserWindow.getBounds(),
    }));

  return {
    primary: {
      bounds,
      isMaximized: Boolean(primaryWindow && !primaryWindow.isDestroyed() && primaryWindow.isMaximized()),
      isFullScreen: Boolean(primaryWindow && !primaryWindow.isDestroyed() && primaryWindow.isFullScreen()),
      displayId: matchedDisplay.id,
      workArea: { ...matchedDisplay.workArea },
      wasRecoveredFromOffscreen: Boolean(lastRecoveredBounds?.wasRecoveredFromOffscreen),
    },
    secondaryWindows: secondaryList,
    displayCount: Math.max(1, allDisplays.length),
    maxSecondaryWindows: MAX_SECONDARY_CHART_WINDOWS,
  };
}

async function openSecondaryChartWindow(
  uiOrigin: string,
  symbol: string,
  interval: string,
  initialBounds?: { x: number; y: number; width: number; height: number },
): Promise<{
  ok: boolean;
  reused: boolean;
  windowKey: string;
  symbol: string;
  interval: string;
  url: string;
}> {
  const validated = validateSecondaryChartRequest(symbol, interval);
  const existing = secondaryWindows.get(validated.windowKey);
  const targetUrl = `${uiOrigin}${validated.relativePath}`;

  if (existing && !existing.browserWindow.isDestroyed()) {
    if (existing.browserWindow.isMinimized()) {
      existing.browserWindow.restore();
    }
    existing.browserWindow.show();
    existing.browserWindow.focus();
    return {
      ok: true,
      reused: true,
      windowKey: validated.windowKey,
      symbol: validated.symbol,
      interval: validated.interval,
      url: targetUrl,
    };
  }

  if (secondaryWindows.size >= MAX_SECONDARY_CHART_WINDOWS) {
    throw new RangeError(`MAX_SECONDARY_WINDOWS_REACHED: limit is ${MAX_SECONDARY_CHART_WINDOWS}`);
  }

  const baseDisplay =
    primaryWindow && !primaryWindow.isDestroyed()
      ? screen.getDisplayMatching(primaryWindow.getBounds())
      : screen.getPrimaryDisplay();
  const bounds = initialBounds ?? computeSecondaryWindowBounds(baseDisplay.workArea, secondaryWindows.size);

  const chartWin = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    minWidth: 800,
    minHeight: 560,
    title: `QuantPilot AI — ${validated.symbol} (${validated.interval})`,
    show: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0b0f17" : "#f5f5f7",
    autoHideMenuBar: true,
    webPreferences: createHardenedWebPreferences(resolvePreloadPath(), {
      backgroundThrottling: false,
    }),
  });

  attachWindowSecurityGuards(chartWin, uiOrigin, shell);

  secondaryWindows.set(validated.windowKey, {
    windowKey: validated.windowKey,
    symbol: validated.symbol,
    interval: validated.interval,
    browserWindow: chartWin,
  });

  chartWin.once("ready-to-show", () => {
    if (!chartWin.isDestroyed()) {
      chartWin.show();
    }
  });
  chartWin.on("resize", () => scheduleWorkspaceStateSave());
  chartWin.on("move", () => scheduleWorkspaceStateSave());
  chartWin.on("closed", () => {
    secondaryWindows.delete(validated.windowKey);
    persistWorkspaceStateNow();
  });

  await chartWin.loadURL(targetUrl);
  persistWorkspaceStateNow();
  return {
    ok: true,
    reused: false,
    windowKey: validated.windowKey,
    symbol: validated.symbol,
    interval: validated.interval,
    url: targetUrl,
  };
}

async function createPrimaryWindow(
  uiOrigin: string,
  buildMetadata: BuildMetadata,
  savedWorkspace: WorkspaceStateV2 | null,
): Promise<BrowserWindow> {
  const recovered = recoverVisibleWindowBounds(savedWorkspace?.primaryWindow, screen);
  lastRecoveredBounds = recovered;

  const titleSuffix =
    buildMetadata.build_channel === "INTERNAL_TEST_BUILD"
      ? ` [${buildMetadata.build_channel_label}]`
      : "";

  const win = new BrowserWindow({
    x: recovered.x,
    y: recovered.y,
    width: recovered.width,
    height: recovered.height,
    minWidth: MIN_WINDOW_WIDTH,
    minHeight: MIN_WINDOW_HEIGHT,
    title: `${buildMetadata.product_name} v${buildMetadata.version}${titleSuffix}`,
    show: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#0b0f17" : "#f5f5f7",
    autoHideMenuBar: process.platform !== "darwin",
    webPreferences: createHardenedWebPreferences(resolvePreloadPath()),
  });

  attachWindowSecurityGuards(win, uiOrigin, shell);

  win.once("ready-to-show", () => {
    if (win.isDestroyed()) return;
    if (recovered.isMaximized) {
      win.maximize();
    }
    win.show();
  });

  win.on("resize", () => scheduleWorkspaceStateSave());
  win.on("move", () => scheduleWorkspaceStateSave());
  win.on("close", () => persistWorkspaceStateNow());
  win.on("closed", () => {
    primaryWindow = null;
  });

  const safeInitialRoute = sanitizeWorkspaceRoute(savedWorkspace?.primaryWindow?.route);
  const initialUrl = safeInitialRoute && safeInitialRoute !== "/" ? `${uiOrigin}${safeInitialRoute}` : uiOrigin;
  await win.loadURL(initialUrl);
  return win;
}

function restoreSecondaryWindowsStaggered(uiOrigin: string, savedWorkspace: WorkspaceStateV2 | null): void {
  const recoveredList = recoverDetachedWindowStates(savedWorkspace?.detachedWindows, screen);
  recoveredList.forEach((entry, idx) => {
    const delayMs = (idx + 1) * SECONDARY_WINDOW_RESTORE_STAGGER_MS;
    setTimeout(() => {
      if (!primaryWindow || primaryWindow.isDestroyed()) return;
      void openSecondaryChartWindow(uiOrigin, entry.symbol, entry.interval, {
        x: entry.recoveredBounds.x,
        y: entry.recoveredBounds.y,
        width: entry.recoveredBounds.width,
        height: entry.recoveredBounds.height,
      }).catch(() => {
        // Never allow secondary chart window restore failure to disrupt primary workstation
      });
    }, delayMs);
  });
}

async function bootstrapDesktopWorkstation(): Promise<void> {
  const appRoot = app.getAppPath();
  const buildMetadata = loadBuildMetadata(appRoot);
  const appUserDataPath = app.getPath("userData");
  const defaultRoot = resolveDefaultUserDataRoot(process.platform, appUserDataPath, process.env);
  const userDataLayout: UserDataLayout = resolveUserDataLayout(defaultRoot, process.env);
  const legacy = detectLegacyWindowsRoamingDataDir(process.platform, appUserDataPath, userDataLayout.root);
  if (legacy.exists) {
    try {
      fs.appendFileSync(
        userDataLayout.shellLogFile,
        `${new Date().toISOString()} [desktop] 检测到旧数据目录，未删除或移动其中的内容。` +
          "如需切回，请将 QUANTPILOT_USER_DATA_DIR 设为旧目录路径并重启应用。\n",
        { encoding: "utf8", mode: 0o600 },
      );
    } catch {
      // A diagnostic write must not prevent startup.
    }
  }
  const localSessionToken = mintLocalSessionToken(32);
  const pythonPort = await allocateLoopbackPort(LOOPBACK_HOST);

  const workspaceStateV2Path = path.join(userDataLayout.stateDir, WORKSPACE_STATE_V2_FILENAME);
  workspaceStateStore = new WorkspaceStateStore(workspaceStateV2Path, userDataLayout.windowStateFile);
  const cloudTokenStore = new CloudTokenStore(userDataLayout.cloudTokenFile, safeStorage);

  const electronProcess = process as NodeJS.Process & { resourcesPath?: string };
  const frontendUrlOverride = (process.env.QP_DESKTOP_FRONTEND_URL || "").trim() || null;

  sidecarManager = new SidecarManager({
    appRoot,
    resourcesPath: electronProcess.resourcesPath || path.join(appRoot, "resources"),
    isPackaged: app.isPackaged,
    pythonPort,
    localSessionToken,
    userDataLayout,
    frontendUrlOverride,
  });

  sidecarManager.verifyFrontendAssetsReady();
  if (sidecarManager.uiMode === "vite_app_protocol" && sidecarManager.frontendDistDir) {
    const cspHeader = buildDesktopCspHeader({
      uiOrigin: sidecarManager.uiOrigin,
      backendPort: pythonPort,
      isDev: !app.isPackaged,
    });
    protocol.handle(
      APP_PROTOCOL_SCHEME,
      createAppProtocolHandler(sidecarManager.frontendDistDir, { cspHeader }),
    );
  }

  // Transparent main-process X-QuantPilot-Local-Token injection & strict CSP enforcement
  attachLocalApiHeaderInjection(session.defaultSession, {
    backendPort: pythonPort,
    localSessionToken,
    uiOrigin: sidecarManager.uiOrigin,
  });
  attachDesktopCspHeaders(session.defaultSession, {
    uiOrigin: sidecarManager.uiOrigin,
    backendPort: pythonPort,
    isDev: sidecarManager.uiMode === "dev_server",
  });

  // Native macOS/cross-platform application menu forwarding accelerators cleanly via IPC
  const appMenuTemplate = buildApplicationMenuTemplate({
    platform: process.platform,
    productName: buildMetadata.product_name,
    isPackaged: app.isPackaged,
    dispatchAction: (payload) => dispatchMenuActionToActiveWindow(payload),
    onRecoverWindows: () => ensureAllWindowsVisibleOnDisplays(),
    onFocusPrimaryWindow: () => focusPrimaryWindow(),
    onCloseSecondaryWindows: () => closeAllSecondaryChartWindows(),
  });
  Menu.setApplicationMenu(Menu.buildFromTemplate(appMenuTemplate));

  lifecycleController = new DesktopLifecycleController({
    listActiveLocalJobs: () => sidecarManager!.listActiveLocalJobs(),
    cancelActiveLocalJobs: (jobIds) => sidecarManager!.cancelActiveLocalJobs(jobIds),
    abortPendingRequests: () => sidecarManager?.abortPendingRequests(),
    persistWindowState: () => persistWorkspaceStateNow(),
    stopAllChildren: () => sidecarManager!.stopAllChildren(),
    confirmQuitWithActiveJobs: async (jobs) => {
      const boxOpts = {
        type: "warning" as const,
        title: "本地研究任务仍在运行",
        message: `当前有 ${jobs.length} 个本地研究任务正在执行，确定要退出桌面端吗？`,
        detail:
          "选择「取消任务并退出」将安全中断本地研究任务并清理子进程（不影响已部署的云端监测或日报服务）。",
        buttons: ["保持运行", "取消任务并退出"],
        defaultId: 0,
        cancelId: 0,
        noLink: true,
      };
      const res = primaryWindow
        ? await dialog.showMessageBox(primaryWindow, boxOpts)
        : await dialog.showMessageBox(boxOpts);
      return res.response === 1;
    },
    completeQuit: () => {
      app.quit();
    },
  });

  registerDesktopIpcHandlers({
    ipcMain,
    dialog,
    uiOrigin: sidecarManager.uiOrigin,
    pythonOrigin: sidecarManager.pythonOrigin,
    uiMode: sidecarManager.uiMode,
    isPackaged: app.isPackaged,
    appVersion: app.getVersion() || buildMetadata.version,
    buildMetadata,
    userDataLayout,
    localSessionToken,
    cloudTokenStore,
    workspaceStateStore,
    isBackendReady: () => Boolean(sidecarManager?.isBackendReady()),
    getWindowStateSnapshot,
    openSecondaryChartWindow: (symbol, interval) =>
      openSecondaryChartWindow(sidecarManager!.uiOrigin, symbol, interval),
    fetchLocalDiagnostics: () => sidecarManager!.fetchLocalDiagnostics(),
  });

  await sidecarManager.startAll();

  const savedWorkspace = workspaceStateStore.load();
  primaryWindow = await createPrimaryWindow(sidecarManager.uiOrigin, buildMetadata, savedWorkspace);
  restoreSecondaryWindowsStaggered(sidecarManager.uiOrigin, savedWorkspace);

  screen.on("display-removed", () => ensureAllWindowsVisibleOnDisplays());
  screen.on("display-metrics-changed", () => ensureAllWindowsVisibleOnDisplays());
}

// ===========================================================================
// Single-Instance Lock Guard (MUST execute before spawning any sidecars)
// ===========================================================================
const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    focusPrimaryWindow();
  });

  app.on("before-quit", (event) => {
    if (!lifecycleController) return;
    void lifecycleController.handleBeforeQuit(event);
  });

  app.on("will-quit", () => {
    if (sidecarManager && !lifecycleController?.isShutdownComplete()) {
      void sidecarManager.stopAllChildren();
    }
  });

  app.on("window-all-closed", () => {
    if (process.platform !== "darwin") {
      app.quit();
    }
  });

  app.on("activate", () => {
    if (primaryWindow && !primaryWindow.isDestroyed()) {
      focusPrimaryWindow();
    }
  });

  for (const sig of ["SIGINT", "SIGTERM"] as const) {
    process.on(sig, () => {
      if (lifecycleController) {
        void lifecycleController.handleSignalShutdown().finally(() => app.exit(0));
      } else {
        app.exit(0);
      }
    });
  }

  void app
    .whenReady()
    .then(() => bootstrapDesktopWorkstation())
    .catch((err) => {
      const detail = err instanceof Error ? err.message : String(err);
      dialog.showErrorBox(
        "QuantPilot AI 本地研究服务启动失败",
        `本地量化引擎未能完成初始化，请查看用户数据目录 logs/desktop_shell.log 获取诊断信息。\n\n原因：${detail}`,
      );
      if (sidecarManager) {
        void sidecarManager.stopAllChildren().finally(() => app.exit(1));
      } else {
        app.exit(1);
      }
    });
}
