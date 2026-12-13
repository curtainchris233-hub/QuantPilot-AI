import fs from "node:fs";
import path from "node:path";
import {
  ALLOWED_CHART_INTERVALS,
  ALLOWED_EXPORT_FORMATS,
  type AllowedChartInterval,
  type AllowedExportFormat,
} from "../preload/channels";
import type {
  BrowserWindow,
  CustomScheme,
  Session,
  Shell,
  WebPreferences,
} from "electron";

export const APP_PROTOCOL_SCHEME = "app";
export const APP_PROTOCOL_HOST = "quantpilot.local";
export const APP_PROTOCOL_ORIGIN = `${APP_PROTOCOL_SCHEME}://${APP_PROTOCOL_HOST}`;
export const LOCAL_SESSION_TOKEN_HEADER = "X-QuantPilot-Local-Token";

export const PRIVILEGED_APP_SCHEME: CustomScheme = Object.freeze({
  scheme: APP_PROTOCOL_SCHEME,
  privileges: Object.freeze({
    standard: true,
    secure: true,
    supportFetchAPI: true,
    corsEnabled: true,
    stream: true,
  }),
});

export const STATIC_MIME_TYPES: Readonly<Record<string, string>> = Object.freeze({
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".cjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".json": "application/json; charset=utf-8",
  ".map": "application/json; charset=utf-8",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".ttf": "font/ttf",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".wasm": "application/wasm",
  ".txt": "text/plain; charset=utf-8",
});

/**
 * Known static asset extensions that should 404 when absent rather than falling back to index.html.
 * Excludes market ticker suffixes such as `.HK`, `.SS`, `.SZ`, `.B` so `/stock/0700.HK` cleanly
 * resolves via SPA fallback.
 */
const STRICT_ASSET_EXTENSIONS = new Set<string>([
  ".js",
  ".mjs",
  ".cjs",
  ".css",
  ".map",
  ".svg",
  ".json",
  ".woff2",
  ".woff",
  ".ttf",
  ".png",
  ".jpg",
  ".jpeg",
  ".webp",
  ".ico",
  ".wasm",
]);

const SYMBOL_REGEX = /^[A-Za-z0-9._-]{1,24}$/;

const SENSITIVE_KEY_FRAGMENTS = [
  "token",
  "secret",
  "password",
  "passwd",
  "api_key",
  "apikey",
  "authorization",
  "cookie",
  "webhook",
  "private_key",
  "access_key",
  "passphrase",
];

const SENSITIVE_VALUE_PATTERNS: RegExp[] = [
  /(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{20,}/g,
  /(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}/g,
  /(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{20,}/g,
  /(?<![A-Za-z0-9_])xox[baprs]-[0-9A-Za-z-]{10,}/g,
  /Bearer\s+[A-Za-z0-9._-]{16,}/gi,
];

export interface HardenedWebPreferencesOptions {
  readonly backgroundThrottling?: boolean;
}

/**
 * Hardened Electron BrowserWindow webPreferences enforcing zero Node access in renderer,
 * strict contextIsolation, OS sandbox, and webSecurity.
 */
export function createHardenedWebPreferences(
  preloadPath: string,
  options?: HardenedWebPreferencesOptions,
): WebPreferences {
  const prefs: WebPreferences = {
    preload: preloadPath,
    nodeIntegration: false,
    contextIsolation: true,
    sandbox: true,
    webSecurity: true,
    allowRunningInsecureContent: false,
    webviewTag: false,
    spellcheck: false,
  };
  if (typeof options?.backgroundThrottling === "boolean") {
    prefs.backgroundThrottling = options.backgroundThrottling;
  }
  return prefs;
}

/**
 * Check whether a URL targets the exact privileged desktop SPA origin `app://quantpilot.local`.
 * Note: Node's WHATWG URL parser yields `origin === "null"` for custom non-special schemes,
 * so we compare protocol, hostname, port, and absence of credentials explicitly.
 */
export function isAppProtocolOrigin(rawUrl: string): boolean {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const parsed = new URL(rawUrl);
    return (
      parsed.protocol === `${APP_PROTOCOL_SCHEME}:` &&
      parsed.hostname === APP_PROTOCOL_HOST &&
      parsed.port === "" &&
      !parsed.username &&
      !parsed.password
    );
  } catch {
    return false;
  }
}

/**
 * Validate an explicit `QP_DESKTOP_FRONTEND_URL` override for local Vite dev HMR.
 * Only allows loopback `http://127.0.0.1:<port>` or `http://localhost:<port>` without credentials.
 */
export function isAllowedDevFrontendUrl(rawUrl: string | undefined | null): string | null {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:") return null;
    if (parsed.hostname !== "127.0.0.1" && parsed.hostname !== "localhost") return null;
    if (parsed.username || parsed.password) return null;
    if (parsed.port) {
      const portNum = Number(parsed.port);
      if (!Number.isInteger(portNum) || portNum < 1 || portNum > 65535) return null;
    }
    return parsed.origin;
  } catch {
    return null;
  }
}

/**
 * Verify that a URL belongs strictly to our own workstation UI origin:
 * either privileged `app://quantpilot.local` or loopback Vite dev server (`http://127.0.0.1:<port>` / `http://localhost:<port>`).
 */
export function isAllowedLoopbackUiUrl(rawUrl: string, uiOrigin: string): boolean {
  if (!rawUrl || !uiOrigin) return false;
  try {
    const parsed = new URL(rawUrl);
    const expected = new URL(uiOrigin);
    if (parsed.username || parsed.password) return false;

    if (expected.protocol === `${APP_PROTOCOL_SCHEME}:`) {
      return isAppProtocolOrigin(uiOrigin) && isAppProtocolOrigin(rawUrl);
    }

    const expectedHostOk = expected.hostname === "127.0.0.1" || expected.hostname === "localhost";
    const parsedHostOk = parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost";
    return (
      expected.protocol === "http:" &&
      expectedHostOk &&
      parsed.protocol === "http:" &&
      parsedHostOk &&
      parsed.origin === expected.origin
    );
  } catch {
    return false;
  }
}

/**
 * Verify IPC senderFrame URL comes exclusively from our own local desktop workstation UI.
 * Cloud websites or untrusted subframes never inherit desktop bridge privileges.
 */
export function isTrustedIpcSender(senderUrl: string | undefined | null, uiOrigin: string): boolean {
  if (!senderUrl) return false;
  return isAllowedLoopbackUiUrl(senderUrl, uiOrigin);
}

/**
 * Resolve Content-Type header for a static Vite asset file path.
 */
export function getMimeTypeForPath(filePath: string): string {
  const ext = path.extname(filePath).toLowerCase();
  return STATIC_MIME_TYPES[ext] ?? "application/octet-stream";
}

export interface ResolvedStaticAsset {
  readonly filePath: string;
  readonly isSpaFallback: boolean;
  readonly mimeType: string;
}

/**
 * Resolve an `app://quantpilot.local/...` request URL to a concrete file inside `distRoot`
 * with strict path traversal and symlink containment protection plus SPA fallback to `index.html`.
 */
export function resolveStaticAssetPath(
  requestUrl: string,
  distRoot: string,
): ResolvedStaticAsset | null {
  if (!isAppProtocolOrigin(requestUrl) || !distRoot) {
    return null;
  }

  // Inspect raw URL path before WHATWG URL normalization can collapse `..` or `%2e%2e` segments
  const schemePrefix = `${APP_PROTOCOL_ORIGIN}`;
  const rawAfterOrigin = requestUrl.startsWith(schemePrefix)
    ? requestUrl.slice(schemePrefix.length).split(/[?#]/, 1)[0]
    : "";
  if (
    rawAfterOrigin.includes("\\") ||
    rawAfterOrigin.includes("\0") ||
    /%5c/i.test(rawAfterOrigin) ||
    /(?:^|\/)(?:\.|%2e){2}(?:$|\/|%2f)/i.test(rawAfterOrigin)
  ) {
    return null;
  }

  let parsed: URL;
  try {
    parsed = new URL(requestUrl);
  } catch {
    return null;
  }

  let decodedPathname: string;
  try {
    decodedPathname = decodeURIComponent(parsed.pathname || "/");
  } catch {
    return null;
  }

  // Reject raw or decoded traversal/control sequences upfront
  if (
    decodedPathname.includes("\0") ||
    decodedPathname.includes("\\") ||
    parsed.pathname.includes("..") ||
    decodedPathname.split("/").some((segment) => segment === "..")
  ) {
    return null;
  }

  const rootResolved = path.resolve(distRoot);
  if (!fs.existsSync(rootResolved) || !fs.statSync(rootResolved).isDirectory()) {
    return null;
  }
  const rootReal = fs.realpathSync(rootResolved);
  const rootRealPrefix = rootReal.endsWith(path.sep) ? rootReal : `${rootReal}${path.sep}`;
  const rootResolvedPrefix = rootResolved.endsWith(path.sep) ? rootResolved : `${rootResolved}${path.sep}`;

  const relPath = decodedPathname.replace(/^\/+/, "");
  const indexPath = path.join(rootResolved, "index.html");

  if (relPath && !relPath.endsWith("/")) {
    const candidate = path.resolve(rootResolved, relPath);
    if (candidate !== rootResolved && !candidate.startsWith(rootResolvedPrefix)) {
      return null;
    }

    if (fs.existsSync(candidate)) {
      const stat = fs.statSync(candidate);
      if (stat.isFile()) {
        const candidateReal = fs.realpathSync(candidate);
        if (candidateReal !== rootReal && !candidateReal.startsWith(rootRealPrefix)) {
          return null;
        }
        return {
          filePath: candidateReal,
          isSpaFallback: false,
          mimeType: getMimeTypeForPath(candidateReal),
        };
      }
    }

    // Missing concrete asset file (e.g. missing .js/.css/.woff2 or /assets/*) should 404 rather than serve HTML
    const ext = path.extname(relPath).toLowerCase();
    if (relPath.startsWith("assets/") || STRICT_ASSET_EXTENSIONS.has(ext)) {
      return null;
    }
  }

  // SPA client-side route fallback (`/`, `/market`, `/stock/...`, `/strategy`, `/opportunities`, `/portfolio`, `/settings`)
  if (!fs.existsSync(indexPath) || !fs.statSync(indexPath).isFile()) {
    return null;
  }
  const indexReal = fs.realpathSync(indexPath);
  if (!indexReal.startsWith(rootRealPrefix)) {
    return null;
  }
  return {
    filePath: indexReal,
    isSpaFallback: true,
    mimeType: STATIC_MIME_TYPES[".html"],
  };
}

export interface DesktopCspOptions {
  readonly uiOrigin?: string;
  readonly backendPort?: number;
  readonly isDev?: boolean;
}

/**
 * Construct strict Content-Security-Policy header for the QuantPilot AI 2.0 desktop shell.
 * Permits loopback Sidecar HTTP/SSE/WS requests and self/app:// static assets only.
 */
export function buildDesktopCspHeader(options?: DesktopCspOptions): string {
  const scriptSrc = options?.isDev
    ? "script-src 'self' 'unsafe-inline' 'unsafe-eval'"
    : "script-src 'self' 'unsafe-inline'";
  return [
    `default-src 'self' ${APP_PROTOCOL_ORIGIN}`,
    scriptSrc,
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${APP_PROTOCOL_ORIGIN} http://127.0.0.1:* http://localhost:*`,
    `font-src 'self' data: ${APP_PROTOCOL_ORIGIN}`,
    `connect-src 'self' http://127.0.0.1:* http://localhost:* ws://127.0.0.1:* ws://localhost:* ${APP_PROTOCOL_ORIGIN}`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export interface AppProtocolHandlerOptions {
  readonly cspHeader?: string;
}

/**
 * Build an Electron `protocol.handle('app', ...)` request handler serving built Vite SPA assets
 * from `distRoot` with strict path traversal protection, accurate MIME types, and SPA fallback.
 */
export function createAppProtocolHandler(
  distRoot: string,
  options?: AppProtocolHandlerOptions,
): (request: Request) => Promise<Response> {
  const cspHeader = options?.cspHeader ?? buildDesktopCspHeader();

  return async (request: Request): Promise<Response> => {
    const method = (request.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      return new Response("Method Not Allowed", {
        status: 405,
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "x-content-type-options": "nosniff",
        },
      });
    }

    const resolved = resolveStaticAssetPath(request.url, distRoot);
    if (!resolved) {
      return new Response("Not Found", {
        status: 404,
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "x-content-type-options": "nosniff",
        },
      });
    }

    const body = await fs.promises.readFile(resolved.filePath);
    const isHtml = resolved.isSpaFallback || resolved.filePath.toLowerCase().endsWith(".html");
    const headers: Record<string, string> = {
      "content-type": resolved.mimeType,
      "cache-control": isHtml ? "no-cache" : "public, max-age=31536000, immutable",
      "x-content-type-options": "nosniff",
    };
    if (isHtml) {
      headers["content-security-policy"] = cspHeader;
    }

    return new Response(method === "HEAD" ? null : body, {
      status: 200,
      headers,
    });
  };
}

export interface LocalApiHeaderInjectionOptions {
  readonly backendPort: number;
  readonly localSessionToken: string;
  readonly uiOrigin: string;
}

function getCaseInsensitiveHeader(
  headers: Record<string, string>,
  targetLowerName: string,
): string | undefined {
  for (const [key, val] of Object.entries(headers)) {
    if (key.toLowerCase() === targetLowerName) {
      return val;
    }
  }
  return undefined;
}

function deleteCaseInsensitiveHeader<T>(headers: Record<string, T>, targetLowerName: string): void {
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === targetLowerName) {
      delete headers[key];
    }
  }
}

function isTargetBackendLoopbackUrl(rawUrl: string, backendPort: number): boolean {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:") return false;
    if (parsed.hostname !== "127.0.0.1" && parsed.hostname !== "localhost") return false;
    return Number(parsed.port) === backendPort;
  } catch {
    return false;
  }
}

/**
 * Transparently inject `X-QuantPilot-Local-Token` on loopback Python Sidecar requests originating
 * from `app://quantpilot.local` or the configured local Vite dev server, keeping the raw token
 * strictly confined to the Electron main process.
 */
export function attachLocalApiHeaderInjection(
  ses: Pick<Session, "webRequest">,
  options: LocalApiHeaderInjectionOptions,
): void {
  const filter = {
    urls: [
      `http://127.0.0.1:${options.backendPort}/*`,
      `http://localhost:${options.backendPort}/*`,
    ],
  };

  ses.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
    const requestHeaders: Record<string, string> = { ...(details.requestHeaders || {}) };
    // Always strip any pre-existing token header first to avoid duplicate-header 401 rejections
    deleteCaseInsensitiveHeader(requestHeaders, LOCAL_SESSION_TOKEN_HEADER.toLowerCase());

    if (!isTargetBackendLoopbackUrl(details.url, options.backendPort)) {
      callback({ requestHeaders });
      return;
    }

    const explicitOrigin = getCaseInsensitiveHeader(requestHeaders, "origin");
    let trustedInitiator = false;
    if (explicitOrigin !== undefined) {
      trustedInitiator = isAllowedLoopbackUiUrl(explicitOrigin, options.uiOrigin);
    } else if (details.frame?.url) {
      trustedInitiator = isAllowedLoopbackUiUrl(details.frame.url, options.uiOrigin);
    } else if (details.referrer) {
      trustedInitiator = isAllowedLoopbackUiUrl(details.referrer, options.uiOrigin);
    } else if (typeof details.webContents?.getURL === "function") {
      trustedInitiator = isAllowedLoopbackUiUrl(details.webContents.getURL(), options.uiOrigin);
    }

    if (trustedInitiator) {
      requestHeaders[LOCAL_SESSION_TOKEN_HEADER] = options.localSessionToken;
    }

    callback({ requestHeaders });
  });
}

/**
 * Attach Content-Security-Policy response headers onto workstation UI document responses.
 */
export function attachDesktopCspHeaders(
  ses: Pick<Session, "webRequest">,
  options: { uiOrigin: string; backendPort?: number; isDev?: boolean },
): void {
  const cspValue = buildDesktopCspHeader(options);
  const filter = {
    urls: [`${options.uiOrigin}/*`],
  };

  ses.webRequest.onHeadersReceived(filter, (details, callback) => {
    const responseHeaders: Record<string, string[]> = { ...(details.responseHeaders || {}) };
    if (details.resourceType === "mainFrame" || details.resourceType === "subFrame") {
      deleteCaseInsensitiveHeader(responseHeaders, "content-security-policy");
      responseHeaders["Content-Security-Policy"] = [cspValue];
    }
    callback({ responseHeaders });
  });
}

/**
 * Validate external URLs before handing off to OS browser via shell.openExternal.
 * Strictly allows only https: and http: schemes with no embedded credentials.
 */
export function sanitizeExternalUrl(rawUrl: string): string | null {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 2048) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
      return null;
    }
    if (parsed.username || parsed.password) {
      return null;
    }
    if (!parsed.hostname) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export interface ValidatedSecondaryChartRequest {
  readonly symbol: string;
  readonly interval: AllowedChartInterval;
  readonly windowKey: string;
  readonly relativePath: string;
}

/**
 * Validate and normalize parameters for tear-off secondary chart windows.
 */
export function validateSecondaryChartRequest(
  rawSymbol: unknown,
  rawInterval?: unknown,
): ValidatedSecondaryChartRequest {
  if (typeof rawSymbol !== "string") {
    throw new TypeError("INVALID_SYMBOL: symbol must be a string");
  }
  const symbol = rawSymbol.trim().toUpperCase();
  if (!SYMBOL_REGEX.test(symbol)) {
    throw new RangeError("INVALID_SYMBOL: ticker contains disallowed characters");
  }

  let interval: AllowedChartInterval = "1d";
  if (rawInterval !== undefined && rawInterval !== null && rawInterval !== "") {
    if (typeof rawInterval !== "string") {
      throw new TypeError("INVALID_INTERVAL: interval must be a string");
    }
    const normIv = rawInterval.trim().toLowerCase();
    if (!(ALLOWED_CHART_INTERVALS as readonly string[]).includes(normIv)) {
      throw new RangeError(`INVALID_INTERVAL: '${normIv}' is not allowlisted`);
    }
    interval = normIv as AllowedChartInterval;
  }

  const relativePath = `/stock/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}&detached=1`;
  return Object.freeze({
    symbol,
    interval,
    windowKey: `${symbol}:${interval}`,
    relativePath,
  });
}

/**
 * Sanitize an export filename to prevent directory traversal and enforce the allowlisted extension.
 */
export function sanitizeExportFilename(rawName: unknown, format: AllowedExportFormat): string {
  if (!(ALLOWED_EXPORT_FORMATS as readonly string[]).includes(format)) {
    throw new RangeError(`INVALID_EXPORT_FORMAT: '${String(format)}'`);
  }
  const base = typeof rawName === "string" ? path.basename(rawName.replace(/\\/g, "/")) : "";
  const cleaned = base
    .replace(/[^A-Za-z0-9._\-\u4e00-\u9fff]/g, "_")
    .replace(/^\.+/, "")
    .slice(0, 96);
  const expectedExt = `.${format}`;
  const stem = cleaned
    ? cleaned.toLowerCase().endsWith(expectedExt)
      ? cleaned.slice(0, -expectedExt.length)
      : cleaned.replace(/\.[A-Za-z0-9]{1,8}$/, "")
    : "quantpilot_export";
  const finalStem = stem.replace(/^\.+/, "") || "quantpilot_export";
  return `${finalStem}${expectedExt}`;
}

/**
 * Redact sensitive patterns from free-form text strings (logs or diagnostic payloads).
 */
export function redactSensitiveString(input: string, extraSecrets: readonly string[] = []): string {
  let out = input;
  for (const secret of extraSecrets) {
    if (secret && secret.length >= 8) {
      out = out.split(secret).join("[REDACTED]");
    }
  }
  for (const rx of SENSITIVE_VALUE_PATTERNS) {
    out = out.replace(rx, "[REDACTED]");
  }
  return out;
}

/**
 * Recursively redact sensitive keys and token values inside diagnostic JSON structures.
 */
export function redactDiagnosticValue(
  value: unknown,
  extraSecrets: readonly string[] = [],
  depth: number = 0,
): unknown {
  if (depth > 16) return "[TRUNCATED]";
  if (typeof value === "string") {
    return redactSensitiveString(value, extraSecrets);
  }
  if (Array.isArray(value)) {
    return value.map((item) => redactDiagnosticValue(item, extraSecrets, depth + 1));
  }
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      const lowerKey = k.toLowerCase();
      if (SENSITIVE_KEY_FRAGMENTS.some((frag) => lowerKey.includes(frag))) {
        out[k] = "[REDACTED]";
      } else {
        out[k] = redactDiagnosticValue(v, extraSecrets, depth + 1);
      }
    }
    return out;
  }
  return value;
}

/**
 * Attach navigation, webview, and external-link guards onto a hardened Electron BrowserWindow.
 */
export function attachWindowSecurityGuards(
  win: Pick<BrowserWindow, "webContents">,
  uiOrigin: string,
  shellApi: Pick<Shell, "openExternal">,
): void {
  win.webContents.setWindowOpenHandler(({ url }) => {
    const safeExternal = sanitizeExternalUrl(url);
    if (safeExternal && !isAllowedLoopbackUiUrl(safeExternal, uiOrigin)) {
      void shellApi.openExternal(safeExternal).catch(() => {
        // Ignore OS handler failures cleanly
      });
    }
    return { action: "deny" };
  });

  win.webContents.on("will-navigate", (event, targetUrl) => {
    if (isAllowedLoopbackUiUrl(targetUrl, uiOrigin)) {
      return;
    }
    event.preventDefault();
    const safeExternal = sanitizeExternalUrl(targetUrl);
    if (safeExternal) {
      void shellApi.openExternal(safeExternal).catch(() => {
        // Ignore OS handler failures cleanly
      });
    }
  });

  win.webContents.on("will-attach-webview", (event) => {
    event.preventDefault();
  });
}
