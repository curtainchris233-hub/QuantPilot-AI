/**
 * Strictly allowlisted IPC channels shared between Electron main and preload.
 * Renderer code never receives raw ipcRenderer access or dynamic channel routing.
 */
export const IPC_CHANNELS = Object.freeze({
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

export type AllowedIpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];

export const ALLOWED_CHART_INTERVALS = Object.freeze([
  "1d",
  "4h",
  "240m",
  "1h",
  "60m",
  "15m",
  "1wk",
  "1mo",
] as const);

export type AllowedChartInterval = (typeof ALLOWED_CHART_INTERVALS)[number];

export const ALLOWED_EXPORT_FORMATS = Object.freeze(["csv", "parquet", "json"] as const);
export type AllowedExportFormat = (typeof ALLOWED_EXPORT_FORMATS)[number];

export interface SaveExportFilePayload {
  suggestedName?: string;
  format: AllowedExportFormat;
  contentText?: string;
  contentBase64?: string;
}

export interface CloudTokenSetOptions {
  cloudOrigin?: string;
  accountHint?: string;
  expiresAtUtc?: string;
}

export interface QuantPilotDesktopBridge {
  getRuntimeInfo(): Promise<unknown>;
  getWindowState(): Promise<unknown>;
  openSecondaryChartWindow(symbol: string, interval?: string): Promise<unknown>;
  exportDiagnosticsFile(): Promise<unknown>;
  selectDatasetFile(): Promise<unknown>;
  saveExportFile(payload: SaveExportFilePayload): Promise<unknown>;
  readonly cloudTokenStore: {
    getStatus(): Promise<unknown>;
    setToken(token: string, options?: CloudTokenSetOptions): Promise<unknown>;
    clearToken(): Promise<unknown>;
  };
}
