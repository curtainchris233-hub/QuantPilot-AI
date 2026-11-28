import path from "node:path";
import {
  ALLOWED_CHART_INTERVALS,
  ALLOWED_EXPORT_FORMATS,
  type AllowedChartInterval,
  type AllowedExportFormat,
} from "../preload/channels";
import type { BrowserWindow, Shell, WebPreferences } from "electron";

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

/**
 * Hardened Electron BrowserWindow webPreferences enforcing zero Node access in renderer,
 * strict contextIsolation, OS sandbox, and webSecurity.
 */
export function createHardenedWebPreferences(preloadPath: string): WebPreferences {
  return {
    preload: preloadPath,
    nodeIntegration: false,
    contextIsolation: true,
    sandbox: true,
    webSecurity: true,
    allowRunningInsecureContent: false,
    webviewTag: false,
    spellcheck: false,
  };
}

/**
 * Verify that a URL belongs strictly to our own loopback UI origin (http://127.0.0.1:<uiPort>).
 */
export function isAllowedLoopbackUiUrl(rawUrl: string, uiOrigin: string): boolean {
  if (!rawUrl || !uiOrigin) return false;
  try {
    const parsed = new URL(rawUrl);
    const expected = new URL(uiOrigin);
    return (
      parsed.protocol === "http:" &&
      parsed.hostname === "127.0.0.1" &&
      parsed.origin === expected.origin
    );
  } catch {
    return false;
  }
}

/**
 * Verify IPC senderFrame URL comes exclusively from our own local loopback workstation UI.
 * Cloud websites or untrusted subframes never inherit desktop bridge privileges.
 */
export function isTrustedIpcSender(senderUrl: string | undefined | null, uiOrigin: string): boolean {
  if (!senderUrl) return false;
  return isAllowedLoopbackUiUrl(senderUrl, uiOrigin);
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

  const relativePath = `/trend?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&detached=1`;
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
