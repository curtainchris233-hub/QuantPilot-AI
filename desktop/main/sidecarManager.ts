import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import {
  LOOPBACK_HOST,
  RUNTIME_MODE_LOCAL_RESEARCH,
  buildSanitizedChildEnv,
  type UserDataLayout,
} from "./runtimeConfig";
import { redactSensitiveString } from "./securityPolicy";

export interface SidecarStartOptions {
  readonly appRoot: string;
  readonly resourcesPath: string;
  readonly isPackaged: boolean;
  readonly pythonPort: number;
  readonly uiPort: number;
  readonly localSessionToken: string;
  readonly userDataLayout: UserDataLayout;
  readonly nodeExecutable?: string;
  readonly pythonCommandOverride?: { command: string; args: string[]; cwd: string };
  readonly nextCommandOverride?: { command: string; args: string[]; cwd: string };
  readonly startupTimeoutMs?: number;
  readonly healthPollIntervalMs?: number;
}

export interface ActiveLocalJobSummary {
  readonly job_id: string;
  readonly job_type: string;
  readonly status: string;
  readonly stage?: string;
}

export interface StopChildrenReport {
  readonly nextStopped: boolean;
  readonly pythonStopped: boolean;
  readonly forcedKillCount: number;
}

const DEFAULT_STARTUP_TIMEOUT_MS = 45_000;
const DEFAULT_HEALTH_POLL_INTERVAL_MS = 250;
const DEFAULT_GRACE_SHUTDOWN_MS = 4_000;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function appendRedactedLog(logFile: string, prefix: string, rawChunk: string, secretToken: string): void {
  try {
    const clean = redactSensitiveString(rawChunk, [secretToken]).trimEnd();
    if (!clean) return;
    const timestamp = new Date().toISOString();
    const lines = clean
      .split(/\r?\n/)
      .map((line) => `${timestamp} [${prefix}] ${line}\n`)
      .join("");
    fs.appendFileSync(logFile, lines, { encoding: "utf8", mode: 0o600 });
  } catch {
    // Logging errors must never crash desktop lifecycle
  }
}

/**
 * Resolve the executable command for the local Python research sidecar.
 * Packaged builds execute the PyInstaller one-dir `quantpilot-local-api` bundle;
 * unpacked dev runs fall back to `backend/.venv` running `desktop/scripts/sidecar_entrypoint.py`.
 */
export function resolvePythonSidecarCommand(options: {
  appRoot: string;
  resourcesPath: string;
  isPackaged: boolean;
  pythonPort: number;
  userDataDir: string;
}): { command: string; args: string[]; cwd: string } {
  const exeName = process.platform === "win32" ? "quantpilot-local-api.exe" : "quantpilot-local-api";

  if (options.isPackaged) {
    const sidecarDir = path.join(options.resourcesPath, "python-sidecar");
    const bundledExe = path.join(sidecarDir, exeName);
    if (!fs.existsSync(bundledExe)) {
      throw new Error(`MISSING_PYTHON_SIDECAR: expected bundled sidecar at '${bundledExe}'`);
    }
    return {
      command: bundledExe,
      args: [
        "--host",
        LOOPBACK_HOST,
        "--port",
        String(options.pythonPort),
        "--user-data-dir",
        options.userDataDir,
      ],
      cwd: sidecarDir,
    };
  }

  const repoRoot = path.resolve(options.appRoot, "..");
  const backendDir = path.join(repoRoot, "backend");
  const entryScript = path.join(options.appRoot, "scripts", "sidecar_entrypoint.py");

  const venvCandidates =
    process.platform === "win32"
      ? [path.join(backendDir, ".venv", "Scripts", "python.exe"), "python"]
      : [path.join(backendDir, ".venv", "bin", "python"), "python3"];

  const pythonBin =
    venvCandidates.find((cand) => cand === "python" || cand === "python3" || fs.existsSync(cand)) ||
    venvCandidates[venvCandidates.length - 1];

  return {
    command: pythonBin,
    args: [
      entryScript,
      "--host",
      LOOPBACK_HOST,
      "--port",
      String(options.pythonPort),
      "--user-data-dir",
      options.userDataDir,
    ],
    cwd: backendDir,
  };
}

/**
 * Resolve Next.js standalone `server.js` entrypoint for packaged or dev mode.
 */
export function resolveNextStandaloneServer(options: {
  appRoot: string;
  resourcesPath: string;
  isPackaged: boolean;
}): { serverScript: string; cwd: string } {
  const repoRoot = path.resolve(options.appRoot, "..");
  const candidateRoots = options.isPackaged
    ? [path.join(options.resourcesPath, "next-standalone")]
    : [
        path.join(options.appRoot, "resources", "next-standalone"),
        path.join(repoRoot, "frontend", ".next", "standalone"),
      ];

  for (const root of candidateRoots) {
    const flatServer = path.join(root, "server.js");
    if (fs.existsSync(flatServer)) {
      return { serverScript: flatServer, cwd: root };
    }
    const nestedServer = path.join(root, "frontend", "server.js");
    if (fs.existsSync(nestedServer)) {
      return { serverScript: nestedServer, cwd: path.dirname(nestedServer) };
    }
  }

  throw new Error(
    `MISSING_NEXT_STANDALONE: unable to locate Next.js standalone server.js in ${candidateRoots.join(", ")}`,
  );
}

/**
 * Gracefully terminate a spawned child process (and its process group) with SIGTERM -> SIGKILL escalation,
 * ensuring zero orphan processes survive desktop shutdown.
 */
export async function terminateChildProcess(
  child: ChildProcess | null,
  graceTimeoutMs: number = DEFAULT_GRACE_SHUTDOWN_MS,
): Promise<{ stopped: boolean; forcedKill: boolean }> {
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    return { stopped: true, forcedKill: false };
  }

  const pid = child.pid;
  const waitExit = new Promise<boolean>((resolve) => {
    let settled = false;
    const done = () => {
      if (!settled) {
        settled = true;
        resolve(true);
      }
    };
    child.once("exit", done);
    child.once("close", done);
  });

  const sendSignal = (signal: NodeJS.Signals) => {
    if (process.platform !== "win32" && typeof pid === "number" && pid > 0) {
      try {
        process.kill(-pid, signal);
        return;
      } catch {
        // Fall through to direct child.kill when child is not a process group leader
      }
    }
    try {
      child.kill(signal);
    } catch {
      // Child already exited
    }
  };

  sendSignal("SIGTERM");

  const exitedGracefully = await Promise.race([
    waitExit,
    sleep(graceTimeoutMs).then(() => false),
  ]);

  if (exitedGracefully || child.exitCode !== null || child.signalCode !== null) {
    return { stopped: true, forcedKill: false };
  }

  // Escalate to hard kill (process tree on Windows, SIGKILL on POSIX) to guarantee zero orphans
  if (process.platform === "win32" && typeof pid === "number" && pid > 0) {
    try {
      const killer = spawn("taskkill", ["/PID", String(pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
      await new Promise<void>((resolve) => {
        killer.once("exit", () => resolve());
        killer.once("error", () => resolve());
        setTimeout(resolve, 2_000);
      });
    } catch {
      sendSignal("SIGKILL");
    }
  } else {
    sendSignal("SIGKILL");
  }

  const exitedAfterForce = await Promise.race([
    waitExit,
    sleep(2_000).then(() => false),
  ]);
  return {
    stopped: exitedAfterForce || child.exitCode !== null || child.signalCode !== null,
    forcedKill: true,
  };
}

/**
 * Supervises the local Python research sidecar and Next.js standalone server on strictly loopback ports.
 */
export class SidecarManager {
  private readonly options: SidecarStartOptions;
  private pythonProc: ChildProcess | null = null;
  private nextProc: ChildProcess | null = null;
  private backendReady: boolean = false;
  private uiReady: boolean = false;
  private stopPromise: Promise<StopChildrenReport> | null = null;
  private readonly activeControllers = new Set<AbortController>();
  private lastStartupError: string | null = null;

  constructor(options: SidecarStartOptions) {
    this.options = options;
  }

  get pythonOrigin(): string {
    return `http://${LOOPBACK_HOST}:${this.options.pythonPort}`;
  }

  get uiOrigin(): string {
    return `http://${LOOPBACK_HOST}:${this.options.uiPort}`;
  }

  isBackendReady(): boolean {
    return this.backendReady;
  }

  isUiReady(): boolean {
    return this.uiReady;
  }

  getLastStartupError(): string | null {
    return this.lastStartupError;
  }

  getChildPids(): { pythonPid: number | null; nextPid: number | null } {
    return {
      pythonPid: this.pythonProc?.pid ?? null,
      nextPid: this.nextProc?.pid ?? null,
    };
  }

  buildPythonEnv(): NodeJS.ProcessEnv {
    return buildSanitizedChildEnv(process.env, {
      RUNTIME_MODE: RUNTIME_MODE_LOCAL_RESEARCH,
      ENABLE_SCHEDULER: "false",
      DEBUG: "false",
      HOST: LOOPBACK_HOST,
      PORT: String(this.options.pythonPort),
      QUANTPILOT_USER_DATA_DIR: this.options.userDataLayout.root,
      LOCAL_SESSION_TOKEN: this.options.localSessionToken,
      PYTHONUTF8: "1",
      PYTHONIOENCODING: "utf-8",
    });
  }

  buildNextStandaloneEnv(): NodeJS.ProcessEnv {
    return buildSanitizedChildEnv(process.env, {
      ELECTRON_RUN_AS_NODE: "1",
      NODE_ENV: "production",
      HOSTNAME: LOOPBACK_HOST,
      PORT: String(this.options.uiPort),
      RUNTIME_MODE: RUNTIME_MODE_LOCAL_RESEARCH,
      BACKEND_URL: this.pythonOrigin,
      INTERNAL_API_BASE_URL: this.pythonOrigin,
      LOCAL_SESSION_TOKEN: this.options.localSessionToken,
      QUANTPILOT_USER_DATA_DIR: this.options.userDataLayout.root,
      NEXT_TELEMETRY_DISABLED: "1",
    });
  }

  private async fetchWithTrackedAbort(url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
    const controller = new AbortController();
    this.activeControllers.add(controller);
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await fetch(url, { ...init, signal: controller.signal });
    } finally {
      clearTimeout(timer);
      this.activeControllers.delete(controller);
    }
  }

  abortPendingRequests(): void {
    for (const ctrl of this.activeControllers) {
      try {
        ctrl.abort();
      } catch {
        // Ignore abort errors
      }
    }
    this.activeControllers.clear();
  }

  private attachProcessLogging(proc: ChildProcess, tag: string): void {
    const logFile = this.options.userDataLayout.shellLogFile;
    proc.stdout?.on("data", (buf: Buffer) => {
      appendRedactedLog(logFile, `${tag}:stdout`, buf.toString("utf8"), this.options.localSessionToken);
    });
    proc.stderr?.on("data", (buf: Buffer) => {
      appendRedactedLog(logFile, `${tag}:stderr`, buf.toString("utf8"), this.options.localSessionToken);
    });
  }

  async startPythonSidecar(): Promise<void> {
    const spec =
      this.options.pythonCommandOverride ??
      resolvePythonSidecarCommand({
        appRoot: this.options.appRoot,
        resourcesPath: this.options.resourcesPath,
        isPackaged: this.options.isPackaged,
        pythonPort: this.options.pythonPort,
        userDataDir: this.options.userDataLayout.root,
      });

    const child = spawn(spec.command, spec.args, {
      cwd: spec.cwd,
      env: this.buildPythonEnv(),
      stdio: ["ignore", "pipe", "pipe"],
      detached: process.platform !== "win32",
      windowsHide: true,
    });
    this.pythonProc = child;
    this.attachProcessLogging(child, "python-sidecar");

    let earlyExitDetail: string | null = null;
    child.once("exit", (code, signal) => {
      this.backendReady = false;
      earlyExitDetail = `Python sidecar exited prematurely (code=${String(code)}, signal=${String(signal)})`;
    });

    const timeoutMs = this.options.startupTimeoutMs ?? DEFAULT_STARTUP_TIMEOUT_MS;
    const pollMs = this.options.healthPollIntervalMs ?? DEFAULT_HEALTH_POLL_INTERVAL_MS;
    const deadline = Date.now() + timeoutMs;

    while (Date.now() < deadline) {
      if (earlyExitDetail) {
        this.lastStartupError = earlyExitDetail;
        throw new Error(earlyExitDetail);
      }
      try {
        const resp = await this.fetchWithTrackedAbort(`${this.pythonOrigin}/healthz`, { method: "GET" }, 2_000);
        if (resp.status === 200) {
          const body = (await resp.json().catch(() => ({}))) as { status?: string };
          if (body.status === "HEALTHY") {
            this.backendReady = true;
            return;
          }
          this.lastStartupError = `Local engine reported non-healthy status: ${JSON.stringify(body)}`;
        } else {
          this.lastStartupError = `Local engine /healthz returned HTTP ${resp.status}`;
        }
      } catch (err) {
        this.lastStartupError = err instanceof Error ? err.message : String(err);
      }
      await sleep(pollMs);
    }

    const msg = `PYTHON_SIDECAR_TIMEOUT: local research service did not become HEALTHY within ${timeoutMs}ms (${this.lastStartupError ?? "no response"})`;
    this.lastStartupError = msg;
    throw new Error(msg);
  }

  async startNextStandalone(): Promise<void> {
    let command: string;
    let args: string[];
    let cwd: string;

    if (this.options.nextCommandOverride) {
      command = this.options.nextCommandOverride.command;
      args = this.options.nextCommandOverride.args;
      cwd = this.options.nextCommandOverride.cwd;
    } else {
      const resolved = resolveNextStandaloneServer({
        appRoot: this.options.appRoot,
        resourcesPath: this.options.resourcesPath,
        isPackaged: this.options.isPackaged,
      });
      command = this.options.nodeExecutable || process.execPath;
      args = [resolved.serverScript];
      cwd = resolved.cwd;
    }

    const child = spawn(command, args, {
      cwd,
      env: this.buildNextStandaloneEnv(),
      stdio: ["ignore", "pipe", "pipe"],
      detached: process.platform !== "win32",
      windowsHide: true,
    });
    this.nextProc = child;
    this.attachProcessLogging(child, "next-standalone");

    let earlyExitDetail: string | null = null;
    child.once("exit", (code, signal) => {
      this.uiReady = false;
      earlyExitDetail = `Next standalone UI server exited prematurely (code=${String(code)}, signal=${String(signal)})`;
    });

    const timeoutMs = this.options.startupTimeoutMs ?? DEFAULT_STARTUP_TIMEOUT_MS;
    const pollMs = this.options.healthPollIntervalMs ?? DEFAULT_HEALTH_POLL_INTERVAL_MS;
    const deadline = Date.now() + timeoutMs;

    while (Date.now() < deadline) {
      if (earlyExitDetail) {
        this.lastStartupError = earlyExitDetail;
        throw new Error(earlyExitDetail);
      }
      try {
        const resp = await this.fetchWithTrackedAbort(
          `${this.uiOrigin}/api/qp/session`,
          { method: "GET", headers: { Origin: this.uiOrigin } },
          2_000,
        );
        if (resp.status === 200) {
          const body = (await resp.json().catch(() => ({}))) as { runtime_mode?: string };
          if (body.runtime_mode === RUNTIME_MODE_LOCAL_RESEARCH) {
            this.uiReady = true;
            return;
          }
          this.lastStartupError = `Next standalone session returned unexpected runtime_mode: ${JSON.stringify(body)}`;
        }
      } catch (err) {
        this.lastStartupError = err instanceof Error ? err.message : String(err);
      }
      await sleep(pollMs);
    }

    const msg = `NEXT_STANDALONE_TIMEOUT: local UI server did not become ready within ${timeoutMs}ms (${this.lastStartupError ?? "no response"})`;
    this.lastStartupError = msg;
    throw new Error(msg);
  }

  async startAll(): Promise<void> {
    try {
      await this.startPythonSidecar();
      await this.startNextStandalone();
    } catch (err) {
      await this.stopAllChildren();
      throw err;
    }
  }

  /**
   * Query active RUNNING/QUEUED local research jobs so shutdown can warn and cleanly cancel them.
   */
  async listActiveLocalJobs(): Promise<ActiveLocalJobSummary[]> {
    if (!this.backendReady) return [];
    const results: ActiveLocalJobSummary[] = [];
    for (const statusFilter of ["RUNNING", "QUEUED"] as const) {
      try {
        const resp = await this.fetchWithTrackedAbort(
          `${this.pythonOrigin}/api/jobs?status=${statusFilter}&limit=50`,
          {
            method: "GET",
            headers: {
              "X-QuantPilot-Local-Token": this.options.localSessionToken,
              Origin: this.uiOrigin,
            },
          },
          2_500,
        );
        if (!resp.ok) continue;
        const body = (await resp.json().catch(() => ({}))) as {
          items?: Array<{ job_id?: string; job_type?: string; status?: string; stage?: string }>;
        };
        for (const item of body.items || []) {
          if (item && typeof item.job_id === "string") {
            results.push({
              job_id: item.job_id,
              job_type: String(item.job_type || "research_job"),
              status: String(item.status || statusFilter),
              stage: typeof item.stage === "string" ? item.stage : undefined,
            });
          }
        }
      } catch {
        // Ignore transient probe errors during shutdown
      }
    }
    return results;
  }

  /**
   * Cooperatively cancel active local research jobs prior to shutting down the Python sidecar.
   */
  async cancelActiveLocalJobs(jobIds: readonly string[]): Promise<number> {
    if (!this.backendReady || jobIds.length === 0) return 0;
    let cancelled = 0;
    for (const jobId of jobIds) {
      try {
        const resp = await this.fetchWithTrackedAbort(
          `${this.pythonOrigin}/api/jobs/${encodeURIComponent(jobId)}/cancel`,
          {
            method: "POST",
            headers: {
              "X-QuantPilot-Local-Token": this.options.localSessionToken,
              Origin: this.uiOrigin,
            },
          },
          3_000,
        );
        if (resp.ok) {
          cancelled += 1;
        }
      } catch {
        // Continue cancelling remaining jobs
      }
    }
    return cancelled;
  }

  /**
   * Fetch redacted local backend diagnostics for exportDiagnosticsFile().
   */
  async fetchLocalDiagnostics(): Promise<Record<string, unknown>> {
    const headers = {
      "X-QuantPilot-Local-Token": this.options.localSessionToken,
      Origin: this.uiOrigin,
    };
    for (const endpoint of ["/api/settings/diagnostics/export", "/api/settings/health"]) {
      try {
        const resp = await this.fetchWithTrackedAbort(
          `${this.pythonOrigin}${endpoint}`,
          { method: "GET", headers },
          5_000,
        );
        if (resp.ok) {
          const data = (await resp.json().catch(() => ({}))) as Record<string, unknown>;
          return { source_endpoint: endpoint, payload: data };
        }
      } catch {
        // Fall back to next endpoint
      }
    }
    return {
      source_endpoint: "unavailable",
      payload: {
        backend_ready: this.backendReady,
        last_startup_error: this.lastStartupError,
      },
    };
  }

  /**
   * Idempotently stop Next standalone first, then Python sidecar, ensuring zero orphan processes.
   */
  async stopAllChildren(graceTimeoutMs: number = DEFAULT_GRACE_SHUTDOWN_MS): Promise<StopChildrenReport> {
    if (this.stopPromise) {
      return this.stopPromise;
    }

    this.stopPromise = (async () => {
      this.abortPendingRequests();
      const nextResult = await terminateChildProcess(this.nextProc, graceTimeoutMs);
      this.nextProc = null;
      this.uiReady = false;

      const pyResult = await terminateChildProcess(this.pythonProc, graceTimeoutMs);
      this.pythonProc = null;
      this.backendReady = false;

      return {
        nextStopped: nextResult.stopped,
        pythonStopped: pyResult.stopped,
        forcedKillCount: (nextResult.forcedKill ? 1 : 0) + (pyResult.forcedKill ? 1 : 0),
      };
    })();

    return this.stopPromise;
  }
}
