import fs from "node:fs";
import path from "node:path";
import type { Dialog, IpcMain, IpcMainInvokeEvent } from "electron";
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
import type { WindowStateSnapshot } from "./windowState";

const MAX_IMPORT_DATASET_BYTES = 100 * 1024 * 1024; // 100 MiB safety ceiling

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
  readonly backend_ready: boolean;
  readonly active_window_count: number;
}

export interface IpcHandlerContext {
  readonly ipcMain: IpcMain;
  readonly dialog: Pick<Dialog, "showOpenDialog" | "showSaveDialog">;
  readonly uiOrigin: string;
  readonly isPackaged: boolean;
  readonly appVersion: string;
  readonly buildMetadata: BuildMetadata;
  readonly userDataLayout: UserDataLayout;
  readonly localSessionToken: string;
  readonly cloudTokenStore: CloudTokenStore;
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

function assertTrustedSender(event: IpcMainInvokeEvent, uiOrigin: string): void {
  const senderUrl = event.senderFrame?.url || event.sender?.getURL?.() || "";
  if (!isTrustedIpcSender(senderUrl, uiOrigin)) {
    throw new Error("IPC_ORIGIN_FORBIDDEN: desktop bridge is restricted to local workstation loopback UI");
  }
}

/**
 * Register strictly allowlisted desktop IPC handlers matching Contract 6 (`window.quantpilotDesktop`).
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
      backend_ready: ctx.isBackendReady(),
      active_window_count: 1 + winState.secondaryWindows.length,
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
}
