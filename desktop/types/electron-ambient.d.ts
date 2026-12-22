// Ambient fallback type declarations for Electron APIs used by desktop/main and desktop/preload.
// In CI where `electron` is installed in desktop/node_modules, TypeScript resolves the official
// `node_modules/electron/electron.d.ts` first via tsconfig.json `paths` ordering.

export interface Rectangle {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Display {
  id: number;
  bounds: Rectangle;
  workArea: Rectangle;
  scaleFactor: number;
}

export interface WebPreferences {
  preload?: string;
  nodeIntegration?: boolean;
  contextIsolation?: boolean;
  sandbox?: boolean;
  webSecurity?: boolean;
  allowRunningInsecureContent?: boolean;
  webviewTag?: boolean;
  spellcheck?: boolean;
  backgroundThrottling?: boolean;
}

export interface BrowserWindowConstructorOptions {
  width?: number;
  height?: number;
  minWidth?: number;
  minHeight?: number;
  x?: number;
  y?: number;
  title?: string;
  show?: boolean;
  backgroundColor?: string;
  autoHideMenuBar?: boolean;
  webPreferences?: WebPreferences;
}

export interface Event {
  preventDefault(): void;
}

export interface WebFrameMain {
  url: string;
}

export interface IpcMainInvokeEvent {
  sender: WebContents;
  senderFrame: WebFrameMain | null;
}

export interface HandlerDetails {
  url: string;
}

export type WindowOpenHandlerResponse =
  | { action: "deny" }
  | { action: "allow"; overrideBrowserWindowOptions?: BrowserWindowConstructorOptions };

export interface WebContents {
  getURL(): string;
  isDestroyed(): boolean;
  send(channel: string, ...args: unknown[]): void;
  setWindowOpenHandler(handler: (details: HandlerDetails) => WindowOpenHandlerResponse): void;
  on(event: "will-navigate", listener: (event: Event, url: string) => void): this;
  on(event: "will-attach-webview", listener: (event: Event) => void): this;
  on(event: string, listener: (...args: unknown[]) => void): this;
}

export declare class BrowserWindow {
  constructor(options?: BrowserWindowConstructorOptions);
  readonly webContents: WebContents;
  loadURL(url: string): Promise<void>;
  getBounds(): Rectangle;
  setBounds(bounds: Partial<Rectangle>, animate?: boolean): void;
  isMaximized(): boolean;
  isFullScreen(): boolean;
  isMinimized(): boolean;
  isDestroyed(): boolean;
  maximize(): void;
  restore(): void;
  show(): void;
  focus(): void;
  close(): void;
  destroy(): void;
  on(event: string, listener: (...args: unknown[]) => void): this;
  once(event: string, listener: (...args: unknown[]) => void): this;
  static getAllWindows(): BrowserWindow[];
  static getFocusedWindow(): BrowserWindow | null;
}

export interface App {
  readonly isPackaged: boolean;
  setAppUserModelId(id: string): void;
  getVersion(): string;
  getAppPath(): string;
  getPath(name: "userData" | "logs" | "temp" | "home" | "documents" | "downloads"): string;
  requestSingleInstanceLock(): boolean;
  whenReady(): Promise<void>;
  quit(): void;
  exit(exitCode?: number): void;
  on(event: "second-instance", listener: (event: Event, argv: string[], workingDirectory: string) => void): this;
  on(event: "before-quit", listener: (event: Event) => void): this;
  on(event: "will-quit", listener: (event: Event) => void): this;
  on(event: "window-all-closed", listener: () => void): this;
  on(event: "activate", listener: () => void): this;
  on(event: string, listener: (...args: unknown[]) => void): this;
}

export interface Screen {
  getPrimaryDisplay(): Display;
  getAllDisplays(): Display[];
  getDisplayMatching(rect: Rectangle): Display;
  on(event: string, listener: (...args: unknown[]) => void): this;
}

export interface SafeStorage {
  isEncryptionAvailable(): boolean;
  encryptString(plainText: string): Buffer;
  decryptString(encrypted: Buffer): string;
  getSelectedStorageBackend?: () => string;
}

export interface Shell {
  openExternal(url: string): Promise<void>;
}

export interface FileFilter {
  name: string;
  extensions: string[];
}

export interface OpenDialogOptions {
  title?: string;
  defaultPath?: string;
  filters?: FileFilter[];
  properties?: Array<"openFile" | "openDirectory" | "multiSelections" | "showHiddenFiles">;
}

export interface OpenDialogReturnValue {
  canceled: boolean;
  filePaths: string[];
}

export interface SaveDialogOptions {
  title?: string;
  defaultPath?: string;
  filters?: FileFilter[];
}

export interface SaveDialogReturnValue {
  canceled: boolean;
  filePath?: string;
}

export interface MessageBoxOptions {
  type?: "none" | "info" | "error" | "question" | "warning";
  title?: string;
  message: string;
  detail?: string;
  buttons?: string[];
  defaultId?: number;
  cancelId?: number;
  noLink?: boolean;
}

export interface MessageBoxReturnValue {
  response: number;
  checkboxChecked: boolean;
}

export interface Dialog {
  showOpenDialog(
    browserWindow: BrowserWindow,
    options: OpenDialogOptions,
  ): Promise<OpenDialogReturnValue>;
  showOpenDialog(options: OpenDialogOptions): Promise<OpenDialogReturnValue>;
  showSaveDialog(
    browserWindow: BrowserWindow,
    options: SaveDialogOptions,
  ): Promise<SaveDialogReturnValue>;
  showSaveDialog(options: SaveDialogOptions): Promise<SaveDialogReturnValue>;
  showMessageBox(
    browserWindow: BrowserWindow,
    options: MessageBoxOptions,
  ): Promise<MessageBoxReturnValue>;
  showMessageBox(options: MessageBoxOptions): Promise<MessageBoxReturnValue>;
  showErrorBox(title: string, content: string): void;
}

export interface IpcMain {
  handle(
    channel: string,
    listener: (event: IpcMainInvokeEvent, ...args: unknown[]) => unknown | Promise<unknown>,
  ): void;
  removeHandler(channel: string): void;
}

export interface ContextBridge {
  exposeInMainWorld(apiKey: string, api: unknown): void;
}

export interface IpcRenderer {
  invoke(channel: string, ...args: unknown[]): Promise<unknown>;
  on(channel: string, listener: (...args: unknown[]) => void): this;
  removeListener(channel: string, listener: (...args: unknown[]) => void): this;
}

export interface MenuItemConstructorOptions {
  label?: string;
  role?: string;
  type?: "normal" | "separator" | "submenu" | "checkbox" | "radio";
  accelerator?: string;
  submenu?: MenuItemConstructorOptions[];
  click?: (menuItem?: unknown, browserWindow?: BrowserWindow) => void;
  enabled?: boolean;
  visible?: boolean;
}

export interface MenuStatic {
  buildFromTemplate(template: MenuItemConstructorOptions[]): unknown;
  setApplicationMenu(menu: unknown): void;
}

export interface NativeTheme {
  themeSource: "system" | "light" | "dark";
  readonly shouldUseDarkColors: boolean;
}

export interface CustomScheme {
  scheme: string;
  privileges?: {
    standard?: boolean;
    secure?: boolean;
    bypassCSP?: boolean;
    allowServiceWorkers?: boolean;
    supportFetchAPI?: boolean;
    corsEnabled?: boolean;
    stream?: boolean;
  };
}

export interface Protocol {
  registerSchemesAsPrivileged(customSchemes: CustomScheme[]): void;
  handle(scheme: string, handler: (request: Request) => Response | Promise<Response>): void;
  unhandle?(scheme: string): void;
}

export interface OnBeforeSendHeadersListenerDetails {
  url: string;
  method: string;
  requestHeaders: Record<string, string>;
  frame?: WebFrameMain | { url?: string } | null;
  referrer?: string;
  webContents?: WebContents;
  resourceType?: string;
}

export interface BeforeSendResponse {
  cancel?: boolean;
  requestHeaders?: Record<string, string>;
}

export interface OnHeadersReceivedListenerDetails {
  url: string;
  method: string;
  statusCode: number;
  responseHeaders?: Record<string, string[]>;
  resourceType?: string;
  frame?: WebFrameMain | { url?: string } | null;
  referrer?: string;
  webContents?: WebContents;
}

export interface HeadersReceivedResponse {
  cancel?: boolean;
  responseHeaders?: Record<string, string[]>;
}

export interface WebRequest {
  onBeforeSendHeaders(
    filter: { urls: string[] },
    listener:
      | ((
          details: OnBeforeSendHeadersListenerDetails,
          callback: (beforeSendResponse: BeforeSendResponse) => void,
        ) => void)
      | null,
  ): void;
  onHeadersReceived(
    filter: { urls: string[] },
    listener:
      | ((
          details: OnHeadersReceivedListenerDetails,
          callback: (headersReceivedResponse: HeadersReceivedResponse) => void,
        ) => void)
      | null,
  ): void;
}

export interface Session {
  readonly webRequest: WebRequest;
  readonly protocol: Protocol;
}

export interface SessionStatic {
  readonly defaultSession: Session;
  fromPartition(partition: string): Session;
}

export declare const app: App;
export declare const screen: Screen;
export declare const safeStorage: SafeStorage;
export declare const shell: Shell;
export declare const dialog: Dialog;
export declare const ipcMain: IpcMain;
export declare const contextBridge: ContextBridge;
export declare const ipcRenderer: IpcRenderer;
export declare const Menu: MenuStatic;
export declare const nativeTheme: NativeTheme;
export declare const protocol: Protocol;
export declare const session: SessionStatic;
