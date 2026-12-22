import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";

export const LOOPBACK_HOST = "127.0.0.1";
export const RUNTIME_MODE_LOCAL_RESEARCH = "local_research";
export const BUILD_CHANNEL_INTERNAL = "INTERNAL_TEST_BUILD";
export const BUILD_CHANNEL_LABEL_INTERNAL = "内部测试包";
export const MIN_LOCAL_SESSION_TOKEN_BYTES = 32;

export interface BuildMetadata {
  readonly product_name: string;
  readonly version: string;
  readonly build_channel: string;
  readonly build_channel_label: string;
  readonly signed: boolean;
  readonly notarized: boolean;
  readonly auto_update_enabled: boolean;
}

export const DEFAULT_UNSIGNED_BUILD_METADATA: BuildMetadata = Object.freeze({
  product_name: "QuantPilot AI",
  version: "2.1.0",
  build_channel: "INTERNAL_TEST_BUILD",
  build_channel_label: "内部测试包",
  signed: false,
  notarized: false,
  auto_update_enabled: false,
});

export interface UserDataLayout {
  readonly root: string;
  readonly stateDir: string;
  readonly marketParquetDir: string;
  readonly logsDir: string;
  readonly backupsDir: string;
  readonly shellLogFile: string;
  readonly windowStateFile: string;
  readonly cloudTokenFile: string;
}

export interface SidecarPorts {
  readonly pythonPort: number;
  readonly uiPort: number;
}

/**
 * Strictly allowlisted OS environment keys forwarded into local child processes.
 * Using an explicit allowlist guarantees host cloud credentials or web-server
 * secrets are never accidentally inherited by the local workstation sidecars.
 */
const ALLOWED_BASE_ENV_KEYS = new Set<string>([
  "PATH",
  "PATHEXT",
  "HOME",
  "USER",
  "USERNAME",
  "USERPROFILE",
  "HOMEDRIVE",
  "HOMEPATH",
  "SYSTEMROOT",
  "WINDIR",
  "COMSPEC",
  "SYSTEMDRIVE",
  "TEMP",
  "TMP",
  "TMPDIR",
  "APPDATA",
  "LOCALAPPDATA",
  "PROGRAMDATA",
  "XDG_CONFIG_HOME",
  "XDG_DATA_HOME",
  "XDG_CACHE_HOME",
  "XDG_RUNTIME_DIR",
  "LANG",
  "LC_ALL",
  "LC_CTYPE",
  "TZ",
  "SSL_CERT_FILE",
  "SSL_CERT_DIR",
  "NODE_EXTRA_CA_CERTS",
  "HTTP_PROXY",
  "HTTPS_PROXY",
  "NO_PROXY",
  "http_proxy",
  "https_proxy",
  "no_proxy",
  "PYTHONIOENCODING",
  "PYTHONUTF8",
]);

/**
 * Mint a per-launch cryptographically random loopback session token (>= 64 hex chars).
 */
export function mintLocalSessionToken(byteLength: number = MIN_LOCAL_SESSION_TOKEN_BYTES): string {
  const safeBytes = Math.max(MIN_LOCAL_SESSION_TOKEN_BYTES, Math.floor(byteLength));
  return crypto.randomBytes(safeBytes).toString("hex");
}

/**
 * Bind an ephemeral TCP port strictly on 127.0.0.1 and release it immediately.
 */
export function allocateLoopbackPort(host: string = LOOPBACK_HOST): Promise<number> {
  if (host !== LOOPBACK_HOST) {
    return Promise.reject(new Error(`LOOPBACK_REQUIRED: refusing non-loopback bind host '${host}'`));
  }
  return new Promise<number>((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once("error", (err) => {
      reject(err);
    });
    server.listen(0, LOOPBACK_HOST, () => {
      const addr = server.address();
      if (!addr || typeof addr === "string" || !addr.port) {
        server.close(() => reject(new Error("FAILED_TO_ALLOCATE_LOOPBACK_PORT")));
        return;
      }
      const allocatedPort = addr.port;
      server.close((closeErr) => {
        if (closeErr) {
          reject(closeErr);
          return;
        }
        resolve(allocatedPort);
      });
    });
  });
}

/**
 * Allocate two distinct available ports on 127.0.0.1 for Python sidecar and Next standalone.
 */
export async function allocateSidecarPorts(): Promise<SidecarPorts> {
  const pythonPort = await allocateLoopbackPort(LOOPBACK_HOST);
  let uiPort = await allocateLoopbackPort(LOOPBACK_HOST);
  let attempts = 0;
  while (uiPort === pythonPort && attempts < 10) {
    uiPort = await allocateLoopbackPort(LOOPBACK_HOST);
    attempts += 1;
  }
  if (uiPort === pythonPort) {
    throw new Error("PORT_COLLISION: unable to allocate distinct loopback ports for sidecars");
  }
  return { pythonPort, uiPort };
}

/**
 * Load build metadata and enforce unsigned build safety invariants:
 * unsigned packages are ALWAYS flagged INTERNAL_TEST_BUILD ("内部测试包")
 * with auto_update_enabled forced to false.
 */
export function loadBuildMetadata(appRoot: string): BuildMetadata {
  const candidates = [
    path.join(appRoot, "build", "build-metadata.json"),
    path.join(appRoot, "..", "build", "build-metadata.json"),
  ];
  let parsed: Partial<BuildMetadata> = {};
  for (const candidate of candidates) {
    try {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        const raw = JSON.parse(fs.readFileSync(candidate, "utf8")) as Partial<BuildMetadata>;
        if (raw && typeof raw === "object") {
          parsed = raw;
          break;
        }
      }
    } catch {
      // Fall back to safe unsigned defaults below
    }
  }

  const isTrustedSignedRelease = parsed.signed === true && parsed.notarized === true;
  if (!isTrustedSignedRelease) {
    return Object.freeze({
      product_name:
        typeof parsed.product_name === "string" && parsed.product_name.trim()
          ? parsed.product_name.trim()
          : DEFAULT_UNSIGNED_BUILD_METADATA.product_name,
      version:
        typeof parsed.version === "string" && parsed.version.trim()
          ? parsed.version.trim()
          : DEFAULT_UNSIGNED_BUILD_METADATA.version,
      build_channel: "INTERNAL_TEST_BUILD",
      build_channel_label: "内部测试包",
      signed: false,
      notarized: false,
      auto_update_enabled: false,
    });
  }

  return Object.freeze({
    product_name:
      typeof parsed.product_name === "string" && parsed.product_name.trim()
        ? parsed.product_name.trim()
        : DEFAULT_UNSIGNED_BUILD_METADATA.product_name,
    version:
      typeof parsed.version === "string" && parsed.version.trim()
        ? parsed.version.trim()
        : DEFAULT_UNSIGNED_BUILD_METADATA.version,
    build_channel:
      typeof parsed.build_channel === "string" && parsed.build_channel.trim()
        ? parsed.build_channel.trim()
        : "SIGNED_RELEASE",
    build_channel_label:
      typeof parsed.build_channel_label === "string" && parsed.build_channel_label.trim()
        ? parsed.build_channel_label.trim()
        : "正式签名版",
    signed: true,
    notarized: true,
    auto_update_enabled: parsed.auto_update_enabled === true,
  });
}

function userDataOverride(env: NodeJS.ProcessEnv): string | undefined {
  return env.QUANTPILOT_USER_DATA_DIR?.trim() || env.QP_DATA_DIR?.trim();
}

/** Keep Windows research data off roaming storage. Explicit paths are applied by resolveUserDataLayout. */
export function resolveDefaultUserDataRoot(
  platform: NodeJS.Platform,
  appUserDataPath: string,
  env: NodeJS.ProcessEnv = process.env,
): string {
  if (platform !== "win32" || userDataOverride(env)) return appUserDataPath;
  const local = env.LOCALAPPDATA?.trim();
  return local ? path.win32.join(local, "QuantPilot AI") : appUserDataPath;
}

export function detectLegacyWindowsRoamingDataDir(
  platform: NodeJS.Platform,
  appUserDataPath: string,
  resolvedRoot: string,
): { exists: boolean; legacyPath: string | null } {
  const absent = { exists: false, legacyPath: null };
  if (platform !== "win32") return absent;
  if (path.win32.resolve(appUserDataPath).toLowerCase() === path.win32.resolve(resolvedRoot).toLowerCase()) {
    return absent;
  }
  try {
    if (fs.readdirSync(appUserDataPath).length > 0) {
      return { exists: true, legacyPath: appUserDataPath };
    }
  } catch {
    // A missing or inaccessible legacy directory must not block startup.
  }
  return absent;
}

/**
 * Resolve and initialize the OS user-data directory layout (supporting spaces, CJK, and >200-char paths).
 * Never falls back silently to the application installation directory if the target is unwritable.
 */
export function resolveUserDataLayout(
  defaultUserDataPath: string,
  env: NodeJS.ProcessEnv = process.env,
): UserDataLayout {
  const rootPath = path.resolve(userDataOverride(env) || defaultUserDataPath);

  if (fs.existsSync(rootPath) && !fs.statSync(rootPath).isDirectory()) {
    throw new Error(
      `USER_DATA_DIR_NOT_DIRECTORY: '${rootPath}' exists as a regular file. ` +
        "Refusing to fall back to the installation directory.",
    );
  }

  const stateDir = path.join(rootPath, "state");
  const marketParquetDir = path.join(rootPath, "market_parquet");
  const logsDir = path.join(rootPath, "logs");
  const backupsDir = path.join(rootPath, "backups");

  for (const dirPath of [rootPath, stateDir, marketParquetDir, logsDir, backupsDir]) {
    fs.mkdirSync(dirPath, { recursive: true });
  }

  // Verify write permission without touching the installation directory
  const probeFile = path.join(stateDir, `.qp_write_probe_${process.pid}_${Date.now()}`);
  try {
    fs.writeFileSync(probeFile, "ok", { encoding: "utf8", mode: 0o600 });
  } finally {
    try {
      if (fs.existsSync(probeFile)) {
        fs.unlinkSync(probeFile);
      }
    } catch {
      // Ignore probe cleanup error
    }
  }

  return Object.freeze({
    root: rootPath,
    stateDir,
    marketParquetDir,
    logsDir,
    backupsDir,
    shellLogFile: path.join(logsDir, "desktop_shell.log"),
    windowStateFile: path.join(stateDir, "window-state.json"),
    cloudTokenFile: path.join(stateDir, "cloud_token.enc.json"),
  });
}

/**
 * Construct a minimal allowlisted child-process environment so no unrelated
 * host secrets leak into the local Python research sidecar or Next standalone server.
 */
export function buildSanitizedChildEnv(
  baseEnv: NodeJS.ProcessEnv,
  overrides: Record<string, string>,
): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(baseEnv)) {
    if (value === undefined) continue;
    if (ALLOWED_BASE_ENV_KEYS.has(key) || ALLOWED_BASE_ENV_KEYS.has(key.toUpperCase())) {
      env[key] = value;
    }
  }
  for (const [key, value] of Object.entries(overrides)) {
    env[key] = value;
  }
  return env;
}

/**
 * Write UTF-8 text atomically via temp file + rename to protect local metadata against mid-write crashes.
 */
export function atomicWriteFileSync(targetPath: string, content: string, mode: number = 0o600): void {
  const parentDir = path.dirname(targetPath);
  fs.mkdirSync(parentDir, { recursive: true });
  const tempPath = `${targetPath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tempPath, content, { encoding: "utf8", mode });
  fs.renameSync(tempPath, targetPath);
}
