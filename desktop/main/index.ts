import path from "node:path";
import { app, BrowserWindow, dialog, ipcMain, safeStorage, screen, shell } from "electron";
import { CloudTokenStore } from "./cloudTokenStore";
import { registerDesktopIpcHandlers } from "./ipcHandlers";
import { DesktopLifecycleController } from "./lifecycle";
import {
  allocateSidecarPorts,
  loadBuildMetadata,
  mintLocalSessionToken,
  resolveUserDataLayout,
  type BuildMetadata,
  type UserDataLayout,
} from "./runtimeConfig";
import {
  attachWindowSecurityGuards,
  createHardenedWebPreferences,
  validateSecondaryChartRequest,
} from "./securityPolicy";
import { SidecarManager } from "./sidecarManager";
import {
  MIN_WINDOW_HEIGHT,
  MIN_WINDOW_WIDTH,
  WindowStateStore,
  computeSecondaryWindowBounds,
  recoverVisibleWindowBounds,
  type RecoveredWindowBounds,
  type WindowStateSnapshot,
} from "./windowState";

const MAX_SECONDARY_CHART_WINDOWS = 6;

interface SecondaryWindowRecord {
  readonly windowKey: string;
  readonly symbol: string;
  readonly interval: string;
  readonly browserWindow: BrowserWindow;
}

let primaryWindow: BrowserWindow | null = null;
let sidecarManager: SidecarManager | null = null;
let lifecycleController: DesktopLifecycleController | null = null;
let windowStateStore: WindowStateStore | null = null;
let lastRecoveredBounds: RecoveredWindowBounds | null = null;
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

function persistPrimaryWindowState(): void {
  if (!windowStateStore || !primaryWindow || primaryWindow.isDestroyed()) return;
  const bounds = primaryWindow.getBounds();
  const display = screen.getDisplayMatching(bounds);
  windowStateStore.save({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    isMaximized: primaryWindow.isMaximized(),
    isFullScreen: primaryWindow.isFullScreen(),
    displayId: display.id,
  });
}

function ensurePrimaryWindowVisibleOnDisplays(): void {
  if (!primaryWindow || primaryWindow.isDestroyed()) return;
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
  };
}

async function openSecondaryChartWindow(
  uiOrigin: string,
  symbol: string,
  interval: string,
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
  const bounds = computeSecondaryWindowBounds(baseDisplay.workArea, secondaryWindows.size);

  const chartWin = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    minWidth: 800,
    minHeight: 560,
    title: `QuantPilot AI — ${validated.symbol} (${validated.interval})`,
    show: false,
    backgroundColor: "#0c1220",
    autoHideMenuBar: true,
    webPreferences: createHardenedWebPreferences(resolvePreloadPath()),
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
  chartWin.on("closed", () => {
    secondaryWindows.delete(validated.windowKey);
  });

  await chartWin.loadURL(targetUrl);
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
  store: WindowStateStore,
): Promise<BrowserWindow> {
  const saved = store.load();
  const recovered = recoverVisibleWindowBounds(saved, screen);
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
    backgroundColor: "#0c1220",
    autoHideMenuBar: true,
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

  win.on("resize", () => persistPrimaryWindowState());
  win.on("move", () => persistPrimaryWindowState());
  win.on("close", () => persistPrimaryWindowState());
  win.on("closed", () => {
    primaryWindow = null;
  });

  await win.loadURL(uiOrigin);
  return win;
}

async function bootstrapDesktopWorkstation(): Promise<void> {
  const appRoot = app.getAppPath();
  const buildMetadata = loadBuildMetadata(appRoot);
  const userDataLayout: UserDataLayout = resolveUserDataLayout(app.getPath("userData"), process.env);
  const localSessionToken = mintLocalSessionToken(32);
  const ports = await allocateSidecarPorts();

  windowStateStore = new WindowStateStore(userDataLayout.windowStateFile);
  const cloudTokenStore = new CloudTokenStore(userDataLayout.cloudTokenFile, safeStorage);

  const electronProcess = process as NodeJS.Process & { resourcesPath?: string };
  sidecarManager = new SidecarManager({
    appRoot,
    resourcesPath: electronProcess.resourcesPath || path.join(appRoot, "resources"),
    isPackaged: app.isPackaged,
    pythonPort: ports.pythonPort,
    uiPort: ports.uiPort,
    localSessionToken,
    userDataLayout,
  });

  lifecycleController = new DesktopLifecycleController({
    listActiveLocalJobs: () => sidecarManager!.listActiveLocalJobs(),
    cancelActiveLocalJobs: (jobIds) => sidecarManager!.cancelActiveLocalJobs(jobIds),
    abortPendingRequests: () => sidecarManager?.abortPendingRequests(),
    persistWindowState: () => persistPrimaryWindowState(),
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
    isPackaged: app.isPackaged,
    appVersion: app.getVersion() || buildMetadata.version,
    buildMetadata,
    userDataLayout,
    localSessionToken,
    cloudTokenStore,
    isBackendReady: () => Boolean(sidecarManager?.isBackendReady()),
    getWindowStateSnapshot,
    openSecondaryChartWindow: (symbol, interval) =>
      openSecondaryChartWindow(sidecarManager!.uiOrigin, symbol, interval),
    fetchLocalDiagnostics: () => sidecarManager!.fetchLocalDiagnostics(),
  });

  await sidecarManager.startAll();
  primaryWindow = await createPrimaryWindow(sidecarManager.uiOrigin, buildMetadata, windowStateStore);

  screen.on("display-removed", () => ensurePrimaryWindowVisibleOnDisplays());
  screen.on("display-metrics-changed", () => ensurePrimaryWindowVisibleOnDisplays());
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
