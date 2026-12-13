/// <reference types="vite/client" />

export interface DesktopRuntimeInfo {
  readonly app_version?: string;
  readonly product_name?: string;
  readonly runtime_mode?: string;
  readonly build_channel?: string;
  readonly build_channel_label?: string;
  readonly signed?: boolean;
  readonly notarized?: boolean;
  readonly auto_update_enabled?: boolean;
  readonly is_packaged?: boolean;
  readonly platform?: string;
  readonly arch?: string;
  readonly electron_version?: string;
  readonly node_version?: string;
  readonly user_data_dir?: string;
  readonly ui_origin?: string;
  readonly api_origin?: string;
  readonly ui_mode?: string;
  readonly backend_ready?: boolean;
  readonly active_window_count?: number;
  readonly max_secondary_windows?: number;
}

export interface DesktopMenuActionEvent {
  readonly action: string;
  readonly route?: string;
  readonly accelerator?: string;
}

export interface QuantPilotDesktopBridge {
  getRuntimeInfo(): Promise<DesktopRuntimeInfo>;
  getWindowState(): Promise<unknown>;
  getWorkspaceState?(): Promise<Record<string, unknown> | null>;
  saveWorkspaceState?(state: Record<string, unknown>): Promise<unknown>;
  openSecondaryChartWindow(symbol: string, interval?: string): Promise<unknown>;
  openSubWindow?(options: {
    symbol: string;
    tf?: string;
    route?: string;
    replayCutoffUtc?: string | null;
  }): Promise<unknown>;
  exportDiagnosticsFile(): Promise<unknown>;
  selectDatasetFile(): Promise<unknown>;
  saveExportFile(payload: {
    suggestedName?: string;
    format: "csv" | "parquet" | "json";
    contentText?: string;
    contentBase64?: string;
  }): Promise<unknown>;
  onMenuAction?(listener: (event: DesktopMenuActionEvent) => void): () => void;
  readonly cloudTokenStore?: {
    getStatus(): Promise<unknown>;
    setToken(token: string, options?: Record<string, unknown>): Promise<unknown>;
    clearToken(): Promise<unknown>;
  };
}

declare global {
  interface Window {
    quantpilotDesktop?: QuantPilotDesktopBridge;
  }
}

export {};
