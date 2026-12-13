import { contextBridge, ipcRenderer } from "electron";
import type {
  AllowedChartInterval,
  AllowedExportFormat,
  CloudTokenSetOptions,
  QuantPilotDesktopBridge,
  SaveExportFilePayload,
} from "./channels";

/**
 * Electron 35 sandboxed preload scripts (`sandbox: true`) cannot dynamically load
 * relative local modules at runtime. Keep all allowlisted runtime constants self-contained
 * here and cross-checked against `preload/channels.ts` in `desktop/tests/desktop_shell.node.mjs`.
 */
const IPC_CHANNELS = Object.freeze({
  GET_RUNTIME_INFO: "quantpilot:get-runtime-info",
  GET_WINDOW_STATE: "quantpilot:get-window-state",
  OPEN_SECONDARY_CHART_WINDOW: "quantpilot:open-secondary-chart-window",
  EXPORT_DIAGNOSTICS_FILE: "quantpilot:export-diagnostics-file",
  SELECT_DATASET_FILE: "quantpilot:select-dataset-file",
  SAVE_EXPORT_FILE: "quantpilot:save-export-file",
  CLOUD_TOKEN_GET_STATUS: "quantpilot:cloud-token:get-status",
  CLOUD_TOKEN_SET: "quantpilot:cloud-token:set",
  CLOUD_TOKEN_CLEAR: "quantpilot:cloud-token:clear",
} as const);

const ALLOWED_CHART_INTERVALS = Object.freeze([
  "1d",
  "4h",
  "240m",
  "1h",
  "60m",
  "15m",
  "1wk",
  "1mo",
] as const);

const ALLOWED_EXPORT_FORMATS = Object.freeze(["csv", "parquet", "json"] as const);

const V2_IPC_CHANNELS = Object.freeze({
  GET_WORKSPACE_STATE: "quantpilot:get-workspace-state",
  SAVE_WORKSPACE_STATE: "quantpilot:save-workspace-state",
  MENU_ACTION: "quantpilot:menu-action",
} as const);

const SYMBOL_PATTERN = /^[A-Za-z0-9._-]{1,24}$/;
const MAX_EXPORT_PAYLOAD_CHARS = 32 * 1024 * 1024; // 32 MiB ceiling for IPC export payload
const MAX_WORKSPACE_STATE_CHARS = 512 * 1024; // 512 KiB safety ceiling for workspace state JSON
const MAX_TOKEN_LENGTH = 8192;

export interface DesktopMenuActionEvent {
  readonly action: string;
  readonly route?: string;
  readonly accelerator?: string;
}

export interface QuantPilotDesktopBridgeV2 extends QuantPilotDesktopBridge {
  getWorkspaceState(): Promise<unknown>;
  saveWorkspaceState(state: Record<string, unknown>): Promise<unknown>;
  openSubWindow(symbol: string, interval?: string): Promise<unknown>;
  onMenuAction(listener: (event: DesktopMenuActionEvent) => void): () => void;
}

function assertValidSymbol(symbol: unknown): string {
  if (typeof symbol !== "string") {
    throw new TypeError("INVALID_SYMBOL: symbol must be a string");
  }
  const normalized = symbol.trim().toUpperCase();
  if (!SYMBOL_PATTERN.test(normalized)) {
    throw new RangeError("INVALID_SYMBOL: unsupported ticker symbol format");
  }
  return normalized;
}

function assertValidInterval(interval: unknown): AllowedChartInterval {
  if (interval === undefined || interval === null || interval === "") {
    return "1d";
  }
  if (typeof interval !== "string") {
    throw new TypeError("INVALID_INTERVAL: interval must be a string");
  }
  const normalized = interval.trim().toLowerCase();
  if (!(ALLOWED_CHART_INTERVALS as readonly string[]).includes(normalized)) {
    throw new RangeError(`INVALID_INTERVAL: unsupported interval '${normalized}'`);
  }
  return normalized as AllowedChartInterval;
}

function assertValidExportPayload(payload: unknown): SaveExportFilePayload {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new TypeError("INVALID_EXPORT_PAYLOAD: payload must be a plain object");
  }
  const raw = payload as Record<string, unknown>;
  const fmtRaw = typeof raw.format === "string" ? raw.format.trim().toLowerCase() : "";
  if (!(ALLOWED_EXPORT_FORMATS as readonly string[]).includes(fmtRaw)) {
    throw new RangeError(`INVALID_EXPORT_FORMAT: unsupported format '${fmtRaw}'`);
  }

  const hasText = typeof raw.contentText === "string";
  const hasBase64 = typeof raw.contentBase64 === "string";
  if (!hasText && !hasBase64) {
    throw new TypeError("INVALID_EXPORT_PAYLOAD: contentText or contentBase64 is required");
  }
  if (hasText && (raw.contentText as string).length > MAX_EXPORT_PAYLOAD_CHARS) {
    throw new RangeError("EXPORT_PAYLOAD_TOO_LARGE");
  }
  if (hasBase64 && (raw.contentBase64 as string).length > MAX_EXPORT_PAYLOAD_CHARS) {
    throw new RangeError("EXPORT_PAYLOAD_TOO_LARGE");
  }

  const sanitized: SaveExportFilePayload = {
    format: fmtRaw as AllowedExportFormat,
  };
  if (typeof raw.suggestedName === "string" && raw.suggestedName.trim()) {
    sanitized.suggestedName = raw.suggestedName.trim().slice(0, 128);
  }
  if (hasText) {
    sanitized.contentText = raw.contentText as string;
  }
  if (hasBase64) {
    sanitized.contentBase64 = raw.contentBase64 as string;
  }
  return sanitized;
}

function assertValidWorkspaceStatePatch(state: unknown): Record<string, unknown> {
  if (!state || typeof state !== "object" || Array.isArray(state)) {
    throw new TypeError("INVALID_WORKSPACE_STATE: state must be a plain object");
  }
  const serialized = JSON.stringify(state);
  if (serialized.length > MAX_WORKSPACE_STATE_CHARS) {
    throw new RangeError("WORKSPACE_STATE_TOO_LARGE");
  }
  return JSON.parse(serialized) as Record<string, unknown>;
}

function assertValidCloudToken(token: unknown): string {
  if (typeof token !== "string") {
    throw new TypeError("INVALID_CLOUD_TOKEN: token must be a string");
  }
  const trimmed = token.trim();
  if (!trimmed || trimmed.length > MAX_TOKEN_LENGTH) {
    throw new RangeError("INVALID_CLOUD_TOKEN: token length out of bounds");
  }
  return trimmed;
}

function sanitizeCloudTokenOptions(options: unknown): CloudTokenSetOptions | undefined {
  if (options === undefined || options === null) {
    return undefined;
  }
  if (typeof options !== "object" || Array.isArray(options)) {
    throw new TypeError("INVALID_TOKEN_OPTIONS: options must be a plain object");
  }
  const raw = options as Record<string, unknown>;
  const cleaned: CloudTokenSetOptions = {};
  if (typeof raw.cloudOrigin === "string" && raw.cloudOrigin.trim()) {
    cleaned.cloudOrigin = raw.cloudOrigin.trim().slice(0, 256);
  }
  if (typeof raw.accountHint === "string" && raw.accountHint.trim()) {
    cleaned.accountHint = raw.accountHint.trim().slice(0, 128);
  }
  if (typeof raw.expiresAtUtc === "string" && raw.expiresAtUtc.trim()) {
    cleaned.expiresAtUtc = raw.expiresAtUtc.trim().slice(0, 64);
  }
  return cleaned;
}

const cloudTokenStore = Object.freeze({
  getStatus(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.CLOUD_TOKEN_GET_STATUS);
  },
  setToken(token: string, options?: CloudTokenSetOptions): Promise<unknown> {
    const validToken = assertValidCloudToken(token);
    const validOptions = sanitizeCloudTokenOptions(options);
    return ipcRenderer.invoke(IPC_CHANNELS.CLOUD_TOKEN_SET, {
      token: validToken,
      options: validOptions,
    });
  },
  clearToken(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.CLOUD_TOKEN_CLEAR);
  },
});

const quantpilotDesktop: QuantPilotDesktopBridgeV2 = Object.freeze({
  getRuntimeInfo(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.GET_RUNTIME_INFO);
  },
  getWindowState(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.GET_WINDOW_STATE);
  },
  getWorkspaceState(): Promise<unknown> {
    return ipcRenderer.invoke(V2_IPC_CHANNELS.GET_WORKSPACE_STATE);
  },
  saveWorkspaceState(state: Record<string, unknown>): Promise<unknown> {
    const safePatch = assertValidWorkspaceStatePatch(state);
    return ipcRenderer.invoke(V2_IPC_CHANNELS.SAVE_WORKSPACE_STATE, safePatch);
  },
  openSecondaryChartWindow(symbol: string, interval?: string): Promise<unknown> {
    const validSymbol = assertValidSymbol(symbol);
    const validInterval = assertValidInterval(interval);
    return ipcRenderer.invoke(IPC_CHANNELS.OPEN_SECONDARY_CHART_WINDOW, {
      symbol: validSymbol,
      interval: validInterval,
    });
  },
  openSubWindow(symbol: string, interval?: string): Promise<unknown> {
    const validSymbol = assertValidSymbol(symbol);
    const validInterval = assertValidInterval(interval);
    return ipcRenderer.invoke(IPC_CHANNELS.OPEN_SECONDARY_CHART_WINDOW, {
      symbol: validSymbol,
      interval: validInterval,
    });
  },
  exportDiagnosticsFile(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.EXPORT_DIAGNOSTICS_FILE);
  },
  selectDatasetFile(): Promise<unknown> {
    return ipcRenderer.invoke(IPC_CHANNELS.SELECT_DATASET_FILE);
  },
  saveExportFile(payload: SaveExportFilePayload): Promise<unknown> {
    const validPayload = assertValidExportPayload(payload);
    return ipcRenderer.invoke(IPC_CHANNELS.SAVE_EXPORT_FILE, validPayload);
  },
  onMenuAction(listener: (event: DesktopMenuActionEvent) => void): () => void {
    if (typeof listener !== "function") {
      throw new TypeError("INVALID_MENU_LISTENER: listener must be a function");
    }
    const wrapped = (_ipcEvent: unknown, rawPayload: unknown) => {
      if (!rawPayload || typeof rawPayload !== "object") return;
      const obj = rawPayload as Record<string, unknown>;
      if (typeof obj.action !== "string" || !obj.action) return;
      const sanitized: DesktopMenuActionEvent = Object.freeze({
        action: obj.action,
        ...(typeof obj.route === "string" ? { route: obj.route } : {}),
        ...(typeof obj.accelerator === "string" ? { accelerator: obj.accelerator } : {}),
      });
      listener(sanitized);
    };
    ipcRenderer.on(V2_IPC_CHANNELS.MENU_ACTION, wrapped);
    return () => {
      ipcRenderer.removeListener(V2_IPC_CHANNELS.MENU_ACTION, wrapped);
    };
  },
  cloudTokenStore,
});

contextBridge.exposeInMainWorld("quantpilotDesktop", quantpilotDesktop);
