import fs from "node:fs";
import path from "node:path";
import type {
  BrowserWindow,
  Dialog,
  IpcMain,
  IpcMainInvokeEvent,
  MenuItemConstructorOptions,
} from "electron";
import {
  ALLOWED_EXPORT_FORMATS,
  IPC_CHANNELS,
  type AllowedExportFormat,
  type CloudTokenSetOptions,
  type SaveExportFilePayload,
} from "../preload/channels";
import type { CloudTokenStore } from "./cloudTokenStore";
import { atomicWriteFileSync, type BuildMetadata, type UserDataLayout } from "./runtimeConfig";
import {
  isTrustedIpcSender,
  redactDiagnosticValue,
  sanitizeExportFilename,
  validateSecondaryChartRequest,
} from "./securityPolicy";
import type { DesktopUiMode } from "./sidecarManager";
import {
  MAX_SECONDARY_CHART_WINDOWS,
  type WindowStateSnapshot,
  type WorkspaceStatePatch,
  type WorkspaceStateStore,
} from "./windowState";

const MAX_IMPORT_DATASET_BYTES = 100 * 1024 * 1024; // 100 MiB safety ceiling

export const DESKTOP_V2_IPC_CHANNELS = Object.freeze({
  GET_WORKSPACE_STATE: "quantpilot:get-workspace-state",
  SAVE_WORKSPACE_STATE: "quantpilot:save-workspace-state",
  MENU_ACTION: "quantpilot:menu-action",
} as const);

export interface DesktopMenuActionPayload {
  readonly action: string;
  readonly route?: string;
  readonly accelerator?: string;
}

export interface DesktopRuntimeInfo {
  readonly app_version: string;
  readonly product_name: string;
  readonly runtime_mode: "local_research";
  readonly build_channel: string;
  readonly build_channel_label: string;
  readonly signed: boolean;
  readonly notarized: boolean;
  readonly auto_update_enabled: boolean;
  readonly is_packaged: boolean;
  readonly platform: NodeJS.Platform;
  readonly arch: string;
  readonly electron_version: string;
  readonly node_version: string;
  readonly user_data_dir: string;
  readonly ui_origin: string;
  readonly api_origin?: string;
  readonly ui_mode?: DesktopUiMode;
  readonly backend_ready: boolean;
  readonly active_window_count: number;
  readonly max_secondary_windows: number;
}

export interface IpcHandlerContext {
  readonly ipcMain: IpcMain;
  readonly dialog: Pick<Dialog, "showOpenDialog" | "showSaveDialog">;
  readonly uiOrigin: string;
  readonly pythonOrigin?: string;
  readonly uiMode?: DesktopUiMode;
  readonly isPackaged: boolean;
  readonly appVersion: string;
  readonly buildMetadata: BuildMetadata;
  readonly userDataLayout: UserDataLayout;
  readonly localSessionToken: string;
  readonly cloudTokenStore: CloudTokenStore;
  readonly workspaceStateStore?: WorkspaceStateStore;
  readonly isBackendReady: () => boolean;
  readonly getWindowStateSnapshot: () => WindowStateSnapshot;
  readonly openSecondaryChartWindow: (symbol: string, interval: string) => Promise<{
    ok: boolean;
    reused: boolean;
    windowKey: string;
    symbol: string;
    interval: string;
    url: string;
  }>;
  readonly fetchLocalDiagnostics: () => Promise<Record<string, unknown>>;
}

export interface ApplicationMenuOptions {
  readonly platform?: NodeJS.Platform;
  readonly productName?: string;
  readonly isPackaged?: boolean;
  readonly dispatchAction: (payload: DesktopMenuActionPayload) => void;
  readonly onRecoverWindows?: () => void;
  readonly onFocusPrimaryWindow?: () => void;
  readonly onCloseSecondaryWindows?: () => void;
}

function assertTrustedSender(event: IpcMainInvokeEvent, uiOrigin: string): void {
  const senderUrl = event.senderFrame?.url || event.sender?.getURL?.() || "";
  if (!isTrustedIpcSender(senderUrl, uiOrigin)) {
    throw new Error("IPC_ORIGIN_FORBIDDEN: desktop bridge is restricted to local workstation loopback UI");
  }
}

/**
 * Forward a native menu accelerator event to a trusted workstation BrowserWindow via allowlisted IPC.
 */
export function forwardMenuActionToWindow(
  win: Pick<BrowserWindow, "isDestroyed" | "webContents"> | null | undefined,
  uiOrigin: string,
  payload: DesktopMenuActionPayload,
): boolean {
  if (!win || win.isDestroyed()) return false;
  const wc = win.webContents;
  if (!wc || (typeof wc.isDestroyed === "function" && wc.isDestroyed())) return false;
  const currentUrl = typeof wc.getURL === "function" ? wc.getURL() : "";
  if (!isTrustedIpcSender(currentUrl, uiOrigin)) {
    return false;
  }
  wc.send(DESKTOP_V2_IPC_CHANNELS.MENU_ACTION, Object.freeze({ ...payload }));
  return true;
}

/**
 * Build the QuantPilot AI 2.0 native application menu template (`File / Edit / View / Research / Strategy / Window`)
 * with macOS/cross-platform accelerators (`⌘K`, `⌘1–6`, `⌘\`, `⌘,`) dispatching clean IPC actions to renderer.
 */
export function buildApplicationMenuTemplate(
  options: ApplicationMenuOptions,
): MenuItemConstructorOptions[] {
  const platform = options.platform ?? process.platform;
  const isMac = platform === "darwin";
  const productName = options.productName || "QuantPilot AI";
  const dispatch = (action: string, route?: string, accelerator?: string) => {
    const payload: DesktopMenuActionPayload = {
      action,
      ...(route !== undefined ? { route } : {}),
      ...(accelerator !== undefined ? { accelerator } : {}),
    };
    options.dispatchAction(payload);
  };

  const template: MenuItemConstructorOptions[] = [];

  if (isMac) {
    template.push({
      label: productName,
      submenu: [
        { role: "about" },
        { type: "separator" },
        {
          label: "Settings…",
          accelerator: "CommandOrControl+,",
          click: () => dispatch("navigate:settings", "/settings", "CommandOrControl+,"),
        },
        { type: "separator" },
        { role: "services" },
        { type: "separator" },
        { role: "hide" },
        { role: "hideOthers" },
        { role: "unhide" },
        { type: "separator" },
        { role: "quit" },
      ],
    });
  }

  const fileSubmenu: MenuItemConstructorOptions[] = [
    {
      label: "New Research Tab",
      accelerator: "CommandOrControl+T",
      click: () => dispatch("tab:new", undefined, "CommandOrControl+T"),
    },
    {
      label: "Reopen Closed Tab",
      accelerator: "CommandOrControl+Shift+T",
      click: () => dispatch("tab:reopen-closed", undefined, "CommandOrControl+Shift+T"),
    },
    { type: "separator" },
    {
      label: "Save Workspace Layout",
      accelerator: "CommandOrControl+S",
      click: () => dispatch("workspace:save-layout", undefined, "CommandOrControl+S"),
    },
    {
      label: "Import Local Dataset…",
      accelerator: "CommandOrControl+I",
      click: () => dispatch("dataset:import", undefined, "CommandOrControl+I"),
    },
    {
      label: "Export Redacted Diagnostics…",
      click: () => dispatch("diagnostics:export"),
    },
  ];
  if (!isMac) {
    fileSubmenu.push(
      { type: "separator" },
      {
        label: "Settings…",
        accelerator: "CommandOrControl+,",
        click: () => dispatch("navigate:settings", "/settings", "CommandOrControl+,"),
      },
    );
  }
  fileSubmenu.push({ type: "separator" }, { role: isMac ? "close" : "quit" });

  template.push({
    label: "File",
    submenu: fileSubmenu,
  });

  template.push({
    label: "Edit",
    submenu: [
      { role: "undo" },
      { role: "redo" },
      { type: "separator" },
      { role: "cut" },
      { role: "copy" },
      { role: "paste" },
      { role: "selectAll" },
    ],
  });

  const viewSubmenu: MenuItemConstructorOptions[] = [
    {
      label: "Command Palette & Global Search",
      accelerator: "CommandOrControl+K",
      click: () => dispatch("command-palette:toggle", undefined, "CommandOrControl+K"),
    },
    {
      label: "Toggle Navigation Rail",
      accelerator: "CommandOrControl+\\",
      click: () => dispatch("view:toggle-nav-rail", undefined, "CommandOrControl+\\"),
    },
    {
      label: "Toggle Right Inspector",
      accelerator: "CommandOrControl+Shift+\\",
      click: () => dispatch("view:toggle-inspector", undefined, "CommandOrControl+Shift+\\"),
    },
    {
      label: "Toggle Bottom Dock",
      accelerator: "CommandOrControl+J",
      click: () => dispatch("view:toggle-bottom-dock", undefined, "CommandOrControl+J"),
    },
    {
      label: "Toggle Privacy Mask",
      accelerator: "CommandOrControl+Shift+P",
      click: () => dispatch("view:toggle-privacy-mask", undefined, "CommandOrControl+Shift+P"),
    },
    { type: "separator" },
    {
      label: "1 · Today & Overview",
      accelerator: "CommandOrControl+1",
      click: () => dispatch("navigate:workspace", "/", "CommandOrControl+1"),
    },
    {
      label: "2 · Market & Screener",
      accelerator: "CommandOrControl+2",
      click: () => dispatch("navigate:workspace", "/market", "CommandOrControl+2"),
    },
    {
      label: "3 · Stock Research",
      accelerator: "CommandOrControl+3",
      click: () => dispatch("navigate:workspace", "/stock", "CommandOrControl+3"),
    },
    {
      label: "4 · Strategy Lab",
      accelerator: "CommandOrControl+4",
      click: () => dispatch("navigate:workspace", "/strategy", "CommandOrControl+4"),
    },
    {
      label: "5 · Opportunities & Signals",
      accelerator: "CommandOrControl+5",
      click: () => dispatch("navigate:workspace", "/opportunities", "CommandOrControl+5"),
    },
    {
      label: "6 · Portfolio & Ledger",
      accelerator: "CommandOrControl+6",
      click: () => dispatch("navigate:workspace", "/portfolio", "CommandOrControl+6"),
    },
    { type: "separator" },
    { role: "reload" },
    { role: "togglefullscreen" },
  ];
  if (!options.isPackaged) {
    viewSubmenu.push({ role: "toggleDevTools" });
  }

  template.push({
    label: "View",
    submenu: viewSubmenu,
  });

  template.push({
    label: "Research",
    submenu: [
      {
        label: "Toggle Historical Replay Mode",
        accelerator: "CommandOrControl+Shift+R",
        click: () => dispatch("research:toggle-replay", undefined, "CommandOrControl+Shift+R"),
      },
      {
        label: "Detach Secondary Chart Window",
        accelerator: "CommandOrControl+Shift+D",
        click: () => dispatch("research:detach-chart", undefined, "CommandOrControl+Shift+D"),
      },
      { type: "separator" },
      {
        label: "Local Data Manager",
        click: () => dispatch("navigate:data-manager", "/settings?section=storage"),
      },
      {
        label: "Sync Incremental Market Data",
        click: () => dispatch("market:sync-incremental"),
      },
    ],
  });

  template.push({
    label: "Strategy",
    submenu: [
      {
        label: "New Strategy",
        accelerator: "CommandOrControl+Shift+N",
        click: () => dispatch("strategy:new", "/strategy", "CommandOrControl+Shift+N"),
      },
      {
        label: "Run Active Verification",
        accelerator: "CommandOrControl+Shift+B",
        click: () => dispatch("strategy:run-verification", undefined, "CommandOrControl+Shift+B"),
      },
      { type: "separator" },
      {
        label: "Strategy Comparison Library",
        click: () => dispatch("navigate:strategy-library", "/strategy"),
      },
    ],
  });

  template.push({
    label: "Window",
    submenu: [
      { role: "minimize" },
      { role: "zoom" },
      { type: "separator" },
      {
        label: "Focus Primary Window",
        click: () => {
          options.onFocusPrimaryWindow?.();
        },
      },
      {
        label: "Recover All Windows to Visible Displays",
        click: () => {
          options.onRecoverWindows?.();
          dispatch("window:recovered");
        },
      },
      {
        label: "Close All Secondary Chart Windows",
        click: () => {
          options.onCloseSecondaryWindows?.();
        },
      },
    ],
  });

  return template;
}

/**
 * Register strictly allowlisted desktop IPC handlers matching Contract 6 (`window.quantpilotDesktop`)
 * plus QuantPilot AI 2.0 atomic `workspace-state.v2.json` persistence channels.
 */
export function registerDesktopIpcHandlers(ctx: IpcHandlerContext): void {
  const getRuntimeInfoPayload = (): DesktopRuntimeInfo => {
    const winState = ctx.getWindowStateSnapshot();
    return {
      app_version: ctx.appVersion || ctx.buildMetadata.version,
      product_name: ctx.buildMetadata.product_name,
      runtime_mode: "local_research",
      build_channel: ctx.buildMetadata.build_channel,
      build_channel_label: ctx.buildMetadata.build_channel_label,
      signed: ctx.buildMetadata.signed,
      notarized: ctx.buildMetadata.notarized,
      auto_update_enabled: ctx.buildMetadata.auto_update_enabled,
      is_packaged: ctx.isPackaged,
      platform: process.platform,
      arch: process.arch,
      electron_version: process.versions.electron || "unknown",
      node_version: process.versions.node,
      user_data_dir: ctx.userDataLayout.root,
      ui_origin: ctx.uiOrigin,
      ...(ctx.pythonOrigin ? { api_origin: ctx.pythonOrigin } : {}),
      ...(ctx.uiMode ? { ui_mode: ctx.uiMode } : {}),
      backend_ready: ctx.isBackendReady(),
      active_window_count: 1 + winState.secondaryWindows.length,
      max_secondary_windows: MAX_SECONDARY_CHART_WINDOWS,
    };
  };

  ctx.ipcMain.handle(IPC_CHANNELS.GET_RUNTIME_INFO, (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    return getRuntimeInfoPayload();
  });

  ctx.ipcMain.handle(IPC_CHANNELS.GET_WINDOW_STATE, (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    return ctx.getWindowStateSnapshot();
  });

  ctx.ipcMain.handle(IPC_CHANNELS.OPEN_SECONDARY_CHART_WINDOW, async (event, rawArgs) => {
    assertTrustedSender(event, ctx.uiOrigin);
    const args = (rawArgs && typeof rawArgs === "object" ? rawArgs : {}) as {
      symbol?: unknown;
      interval?: unknown;
    };
    const validated = validateSecondaryChartRequest(args.symbol, args.interval);
    return ctx.openSecondaryChartWindow(validated.symbol, validated.interval);
  });

  ctx.ipcMain.handle(IPC_CHANNELS.EXPORT_DIAGNOSTICS_FILE, async (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    const backendDiag = await ctx.fetchLocalDiagnostics();
    const rawBundle = {
      exported_at_utc: new Date().toISOString(),
      desktop_runtime: getRuntimeInfoPayload(),
      cloud_token_status: ctx.cloudTokenStore.getStatus(),
      backend_diagnostics: backendDiag,
    };
    const redacted = redactDiagnosticValue(rawBundle, [ctx.localSessionToken]);
    const serialized = JSON.stringify(redacted, null, 2);

    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    const saveRes = await ctx.dialog.showSaveDialog({
      title: "Export QuantPilot Diagnostics",
      defaultPath: `quantpilot-diagnostics-${stamp}.json`,
      filters: [{ name: "JSON Diagnostics", extensions: ["json"] }],
    });
    if (saveRes.canceled || !saveRes.filePath) {
      return { ok: false, canceled: true, filePath: null, byteLength: 0 };
    }
    atomicWriteFileSync(saveRes.filePath, serialized, 0o600);
    return {
      ok: true,
      canceled: false,
      filePath: saveRes.filePath,
      byteLength: Buffer.byteLength(serialized, "utf8"),
    };
  });

  ctx.ipcMain.handle(IPC_CHANNELS.SELECT_DATASET_FILE, async (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    const openRes = await ctx.dialog.showOpenDialog({
      title: "Select Local Research Dataset (CSV or Parquet)",
      properties: ["openFile"],
      filters: [
        { name: "Research Datasets", extensions: ["csv", "parquet"] },
        { name: "CSV Files", extensions: ["csv"] },
        { name: "Parquet Files", extensions: ["parquet"] },
      ],
    });
    if (openRes.canceled || !openRes.filePaths || openRes.filePaths.length === 0) {
      return { canceled: true, fileName: null, format: null, sizeBytes: 0, contentBase64: null };
    }
    const chosenPath = openRes.filePaths[0];
    const ext = path.extname(chosenPath).toLowerCase().replace(/^\./, "");
    if (ext !== "csv" && ext !== "parquet") {
      throw new RangeError("INVALID_DATASET_EXTENSION: only .csv and .parquet files are permitted");
    }
    const stat = fs.statSync(chosenPath);
    if (!stat.isFile()) {
      throw new RangeError("INVALID_DATASET_FILE: selection is not a regular file");
    }
    if (stat.size > MAX_IMPORT_DATASET_BYTES) {
      throw new RangeError("DATASET_FILE_TOO_LARGE: file exceeds 100 MiB safety limit");
    }
    const content = fs.readFileSync(chosenPath);
    return {
      canceled: false,
      fileName: path.basename(chosenPath),
      format: ext,
      sizeBytes: stat.size,
      contentBase64: content.toString("base64"),
    };
  });

  ctx.ipcMain.handle(IPC_CHANNELS.SAVE_EXPORT_FILE, async (event, rawPayload) => {
    assertTrustedSender(event, ctx.uiOrigin);
    if (!rawPayload || typeof rawPayload !== "object" || Array.isArray(rawPayload)) {
      throw new TypeError("INVALID_EXPORT_PAYLOAD");
    }
    const payload = rawPayload as Partial<SaveExportFilePayload>;
    const format = typeof payload.format === "string" ? payload.format.trim().toLowerCase() : "";
    if (!(ALLOWED_EXPORT_FORMATS as readonly string[]).includes(format)) {
      throw new RangeError(`INVALID_EXPORT_FORMAT: '${format}'`);
    }
    const safeFormat = format as AllowedExportFormat;
    const suggestedName = sanitizeExportFilename(payload.suggestedName, safeFormat);

    const bytes =
      typeof payload.contentBase64 === "string"
        ? Buffer.from(payload.contentBase64, "base64")
        : typeof payload.contentText === "string"
          ? Buffer.from(payload.contentText, "utf8")
          : null;
    if (!bytes) {
      throw new TypeError("INVALID_EXPORT_PAYLOAD: contentText or contentBase64 is required");
    }

    const saveRes = await ctx.dialog.showSaveDialog({
      title: "Save QuantPilot Export",
      defaultPath: suggestedName,
      filters: [{ name: `${safeFormat.toUpperCase()} File`, extensions: [safeFormat] }],
    });
    if (saveRes.canceled || !saveRes.filePath) {
      return { ok: false, canceled: true, filePath: null, byteLength: 0 };
    }
    const parentDir = path.dirname(saveRes.filePath);
    fs.mkdirSync(parentDir, { recursive: true });
    const tempPath = `${saveRes.filePath}.${process.pid}.${Date.now()}.tmp`;
    fs.writeFileSync(tempPath, bytes, { mode: 0o600 });
    fs.renameSync(tempPath, saveRes.filePath);

    return {
      ok: true,
      canceled: false,
      filePath: saveRes.filePath,
      byteLength: bytes.byteLength,
    };
  });

  ctx.ipcMain.handle(IPC_CHANNELS.CLOUD_TOKEN_GET_STATUS, (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    return ctx.cloudTokenStore.getStatus();
  });

  ctx.ipcMain.handle(IPC_CHANNELS.CLOUD_TOKEN_SET, (event, rawArgs) => {
    assertTrustedSender(event, ctx.uiOrigin);
    const args = (rawArgs && typeof rawArgs === "object" ? rawArgs : {}) as {
      token?: unknown;
      options?: CloudTokenSetOptions;
    };
    if (typeof args.token !== "string") {
      throw new TypeError("INVALID_CLOUD_TOKEN");
    }
    return ctx.cloudTokenStore.setToken(args.token, args.options);
  });

  ctx.ipcMain.handle(IPC_CHANNELS.CLOUD_TOKEN_CLEAR, (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    return ctx.cloudTokenStore.clearToken();
  });

  ctx.ipcMain.handle(DESKTOP_V2_IPC_CHANNELS.GET_WORKSPACE_STATE, (event) => {
    assertTrustedSender(event, ctx.uiOrigin);
    return ctx.workspaceStateStore ? ctx.workspaceStateStore.load() : null;
  });

  ctx.ipcMain.handle(DESKTOP_V2_IPC_CHANNELS.SAVE_WORKSPACE_STATE, (event, rawPayload) => {
    assertTrustedSender(event, ctx.uiOrigin);
    if (!rawPayload || typeof rawPayload !== "object" || Array.isArray(rawPayload)) {
      throw new TypeError("INVALID_WORKSPACE_STATE: payload must be a plain object");
    }
    if (!ctx.workspaceStateStore) {
      return { ok: false, error_code: "WORKSPACE_STATE_STORE_UNAVAILABLE", state: null };
    }
    const saved = ctx.workspaceStateStore.save(rawPayload as WorkspaceStatePatch);
    return { ok: true, state: saved };
  });
}
