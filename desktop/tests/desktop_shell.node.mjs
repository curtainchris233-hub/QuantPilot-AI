import assert from "node:assert/strict";
import fs from "node:fs";
import Module from "node:module";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { stageNextStandalone } from "../scripts/stage_next_standalone.mjs";
import { scanDirectoryForHygiene, verifyBuildMetadata } from "../scripts/verify_bundle_hygiene.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_ROOT, "..");

const require = Module.createRequire(import.meta.url);

function loadTypeScriptCompiler() {
  const candidates = [
    path.join(DESKTOP_ROOT, "node_modules", "typescript"),
    path.join(REPO_ROOT, "frontend", "node_modules", "typescript"),
  ];
  for (const cand of candidates) {
    if (fs.existsSync(cand)) {
      return require(cand);
    }
  }
  throw new Error("Unable to locate TypeScript compiler in desktop/node_modules or frontend/node_modules");
}

const ts = loadTypeScriptCompiler();

/**
 * Transpile and load a TypeScript module under desktop/ with optional mocked `electron` module.
 */
function loadDesktopTsModule(relPath, mockElectron = {}) {
  const absPath = path.join(DESKTOP_ROOT, relPath);
  const origLoad = Module._load;
  const origExtTs = Module._extensions[".ts"];

  // Clear previously cached desktop modules to ensure fresh mockElectron bindings
  for (const cacheKey of Object.keys(require.cache)) {
    if (cacheKey.startsWith(DESKTOP_ROOT)) {
      delete require.cache[cacheKey];
    }
  }

  Module._extensions[".ts"] = function compileTs(mod, filename) {
    const src = fs.readFileSync(filename, "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        esModuleInterop: true,
      },
      fileName: filename,
    });
    mod._compile(out.outputText, filename);
  };

  Module._load = function patchedLoad(request, parent, isMain) {
    if (request === "electron") {
      return mockElectron;
    }
    return origLoad.call(this, request, parent, isMain);
  };

  try {
    return require(absPath);
  } finally {
    Module._load = origLoad;
    if (origExtTs) {
      Module._extensions[".ts"] = origExtTs;
    } else {
      delete Module._extensions[".ts"];
    }
  }
}

function isPidAlive(pid) {
  if (!pid || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

test("Preload exposes strictly allowlisted window.quantpilotDesktop and validates arguments", async () => {
  const exposed = {};
  const invocations = [];
  const mockElectron = {
    contextBridge: {
      exposeInMainWorld(key, api) {
        exposed[key] = api;
      },
    },
    ipcRenderer: {
      invoke(channel, ...args) {
        invocations.push({ channel, args });
        return Promise.resolve({ ok: true, channel, args });
      },
    },
  };

  loadDesktopTsModule("preload/index.ts", mockElectron);

  assert.deepEqual(Object.keys(exposed), ["quantpilotDesktop"]);
  const api = exposed.quantpilotDesktop;
  assert.equal(Object.isFrozen(api), true);
  assert.equal(Object.isFrozen(api.cloudTokenStore), true);

  assert.deepEqual(
    Object.keys(api).sort(),
    [
      "cloudTokenStore",
      "exportDiagnosticsFile",
      "getRuntimeInfo",
      "getWindowState",
      "openSecondaryChartWindow",
      "saveExportFile",
      "selectDatasetFile",
    ].sort(),
  );
  assert.deepEqual(Object.keys(api.cloudTokenStore).sort(), ["clearToken", "getStatus", "setToken"]);

  for (const forbidden of ["ipcRenderer", "fs", "child_process", "shell", "process", "require", "eval", "exec"]) {
    assert.equal(forbidden in api, false);
  }

  await api.getRuntimeInfo();
  await api.getWindowState();
  await api.openSecondaryChartWindow("nvda", "4h");
  await api.exportDiagnosticsFile();
  await api.selectDatasetFile();
  await api.saveExportFile({ suggestedName: "nvda.csv", format: "csv", contentText: "date,close\n" });
  await api.cloudTokenStore.getStatus();
  await api.cloudTokenStore.setToken("session_tok_example_value", { cloudOrigin: "https://quantpilot.example" });
  await api.cloudTokenStore.clearToken();

  assert.equal(invocations.length, 9);
  assert.equal(invocations[0].channel, "quantpilot:get-runtime-info");
  assert.deepEqual(invocations[2], {
    channel: "quantpilot:open-secondary-chart-window",
    args: [{ symbol: "NVDA", interval: "4h" }],
  });

  // Invalid inputs must be rejected synchronously before touching IPC
  assert.throws(() => api.openSecondaryChartWindow("../etc/passwd", "1d"), RangeError);
  assert.throws(() => api.openSecondaryChartWindow("NVDA", "1s"), RangeError);
  assert.throws(() => api.saveExportFile({ format: "exe", contentText: "bad" }), RangeError);
  assert.throws(() => api.cloudTokenStore.setToken("   "), RangeError);
});

test("RuntimeConfig mints random tokens, allocates distinct 127.0.0.1 ports, enforces INTERNAL_TEST_BUILD, and supports >200-char CJK userData", async () => {
  const rc = loadDesktopTsModule("main/runtimeConfig.ts");

  const tok1 = rc.mintLocalSessionToken();
  const tok2 = rc.mintLocalSessionToken();
  assert.notEqual(tok1, tok2);
  assert.ok(tok1.length >= 64);
  assert.equal(tok1, tok1.trim());

  const ports = await rc.allocateSidecarPorts();
  assert.ok(ports.pythonPort > 0 && ports.pythonPort <= 65535);
  assert.ok(ports.uiPort > 0 && ports.uiPort <= 65535);
  assert.notEqual(ports.pythonPort, ports.uiPort);
  await assert.rejects(() => rc.allocateLoopbackPort("0.0.0.0"), /LOOPBACK_REQUIRED/);

  // Unsigned build metadata MUST force INTERNAL_TEST_BUILD and auto_update_enabled=false
  const meta = rc.loadBuildMetadata(DESKTOP_ROOT);
  assert.equal(meta.build_channel, "INTERNAL_TEST_BUILD");
  assert.equal(meta.build_channel_label, "内部测试包");
  assert.equal(meta.auto_update_enabled, false);

  // Even a tampered unsigned metadata file trying to enable auto_update_enabled is forced false
  const tmpMetaRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qp_meta_test_"));
  try {
    fs.mkdirSync(path.join(tmpMetaRoot, "build"), { recursive: true });
    fs.writeFileSync(
      path.join(tmpMetaRoot, "build", "build-metadata.json"),
      JSON.stringify({ signed: false, notarized: false, build_channel: "PROD", auto_update_enabled: true }),
      "utf8",
    );
    const forced = rc.loadBuildMetadata(tmpMetaRoot);
    assert.equal(forced.build_channel, "INTERNAL_TEST_BUILD");
    assert.equal(forced.auto_update_enabled, false);
  } finally {
    fs.rmSync(tmpMetaRoot, { recursive: true, force: true });
  }

  // Deep >200-char CJK + space userData path
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "qp_ud_test_"));
  try {
    let deepDir = path.join(tmpBase, "普通用户 量化工作站 数据目录");
    while (deepDir.length <= 210) {
      deepDir = path.join(deepDir, "深层子目录_v45");
    }
    const layout = rc.resolveUserDataLayout(deepDir, {});
    assert.ok(fs.statSync(layout.stateDir).isDirectory());
    assert.ok(fs.statSync(layout.marketParquetDir).isDirectory());
    assert.ok(fs.statSync(layout.logsDir).isDirectory());
    assert.ok(fs.statSync(layout.backupsDir).isDirectory());

    // Regular file as userData dir MUST fail loudly instead of falling back
    const blocker = path.join(tmpBase, "regular_file_blocker");
    fs.writeFileSync(blocker, "not-a-dir", "utf8");
    assert.throws(() => rc.resolveUserDataLayout(blocker, {}), /USER_DATA_DIR_NOT_DIRECTORY/);

    // Sanitized child env uses strict allowlist and drops arbitrary cloud secrets
    const childEnv = rc.buildSanitizedChildEnv(
      { PATH: "/usr/bin", UNRELATED_CLOUD_CRED: "should_not_leak", HOME: "/tmp" },
      { RUNTIME_MODE: "local_research" },
    );
    assert.equal(childEnv.RUNTIME_MODE, "local_research");
    assert.equal(childEnv.PATH, "/usr/bin");
    assert.equal("UNRELATED_CLOUD_CRED" in childEnv, false);
  } finally {
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});

test("SecurityPolicy enforces hardened webPreferences, external URL allowlist, sender origin checks, and redaction", () => {
  const sp = loadDesktopTsModule("main/securityPolicy.ts");

  const prefs = sp.createHardenedWebPreferences("/app/preload/index.js");
  assert.equal(prefs.nodeIntegration, false);
  assert.equal(prefs.contextIsolation, true);
  assert.equal(prefs.sandbox, true);
  assert.equal(prefs.webSecurity, true);
  assert.equal(prefs.allowRunningInsecureContent, false);
  assert.equal(prefs.webviewTag, false);

  const uiOrigin = "http://127.0.0.1:43125";
  assert.equal(sp.isTrustedIpcSender("http://127.0.0.1:43125/trend?symbol=NVDA", uiOrigin), true);
  assert.equal(sp.isTrustedIpcSender("https://evil.example/trend", uiOrigin), false);
  assert.equal(sp.isTrustedIpcSender("http://127.0.0.1:9999/trend", uiOrigin), false);
  assert.equal(sp.isTrustedIpcSender("file:///tmp/index.html", uiOrigin), false);

  assert.equal(sp.sanitizeExternalUrl("https://docs.quantpilot.example/guide"), "https://docs.quantpilot.example/guide");
  assert.equal(sp.sanitizeExternalUrl("javascript:alert(1)"), null);
  assert.equal(sp.sanitizeExternalUrl("file:///etc/passwd"), null);
  assert.equal(sp.sanitizeExternalUrl("data:text/html,<h1>x</h1>"), null);
  assert.equal(sp.sanitizeExternalUrl("https://user:pass@example.com/"), null);

  // Navigation & window-open guards
  const openedExternal = [];
  let windowOpenHandler = null;
  const listeners = {};
  const fakeWin = {
    webContents: {
      setWindowOpenHandler(fn) {
        windowOpenHandler = fn;
      },
      on(evt, fn) {
        listeners[evt] = fn;
      },
    },
  };
  sp.attachWindowSecurityGuards(fakeWin, uiOrigin, {
    openExternal(url) {
      openedExternal.push(url);
      return Promise.resolve();
    },
  });

  assert.deepEqual(windowOpenHandler({ url: "https://example.com/report" }), { action: "deny" });
  assert.deepEqual(windowOpenHandler({ url: "file:///etc/hosts" }), { action: "deny" });
  assert.deepEqual(openedExternal, ["https://example.com/report"]);

  let prevented = false;
  listeners["will-navigate"]({ preventDefault() { prevented = true; } }, "https://attacker.example/phish");
  assert.equal(prevented, true);

  let localPrevented = false;
  listeners["will-navigate"]({ preventDefault() { localPrevented = true; } }, `${uiOrigin}/stock/NVDA`);
  assert.equal(localPrevented, false);

  let webviewPrevented = false;
  listeners["will-attach-webview"]({ preventDefault() { webviewPrevented = true; } });
  assert.equal(webviewPrevented, true);

  // Filename sanitization & diagnostic redaction
  assert.equal(sp.sanitizeExportFilename("../../evil/payload.sh", "csv"), "payload.csv");
  const redacted = sp.redactDiagnosticValue(
    {
      status: "HEALTHY",
      local_session_token: "abc123secretvalue",
      nested: { authorization: "Bearer verylongtoken1234567890", note: "contains my_ephemeral_secret_token_999" },
    },
    ["my_ephemeral_secret_token_999"],
  );
  assert.equal(redacted.local_session_token, "[REDACTED]");
  assert.equal(redacted.nested.authorization, "[REDACTED]");
  assert.equal(redacted.nested.note.includes("my_ephemeral_secret_token_999"), false);
});

test("WindowState recovers off-screen unplugged 4K monitor bounds onto visible 1366x768 workArea", () => {
  const ws = loadDesktopTsModule("main/windowState.ts");

  const laptopDisplay = {
    id: 1,
    bounds: { x: 0, y: 0, width: 1366, height: 768 },
    workArea: { x: 0, y: 24, width: 1366, height: 744 },
    scaleFactor: 1,
  };
  const mockScreen = {
    getPrimaryDisplay: () => laptopDisplay,
    getAllDisplays: () => [laptopDisplay],
    getDisplayMatching: () => laptopDisplay,
  };

  // Saved on an unplugged 4K external monitor to the right (x=3840)
  const recovered = ws.recoverVisibleWindowBounds(
    { x: 3840, y: 120, width: 2560, height: 1440, isMaximized: false, isFullScreen: false },
    mockScreen,
  );
  assert.equal(recovered.wasRecoveredFromOffscreen, true);
  assert.ok(recovered.x >= laptopDisplay.workArea.x);
  assert.ok(recovered.y >= laptopDisplay.workArea.y);
  assert.ok(recovered.width <= laptopDisplay.workArea.width);
  assert.ok(recovered.height <= laptopDisplay.workArea.height);
  assert.ok(recovered.x + recovered.width <= laptopDisplay.workArea.x + laptopDisplay.workArea.width);
  assert.ok(recovered.y + recovered.height <= laptopDisplay.workArea.y + laptopDisplay.workArea.height);

  // Atomic WindowStateStore round-trip
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_winstate_"));
  try {
    const store = new ws.WindowStateStore(path.join(tmpDir, "window-state.json"));
    store.save({ x: 80, y: 60, width: 1200, height: 700, isMaximized: false, isFullScreen: false, displayId: 1 });
    const loaded = store.load();
    assert.equal(loaded.x, 80);
    assert.equal(loaded.width, 1200);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("CloudTokenStore encrypts tokens with Electron safeStorage and fails closed when encryption unavailable", () => {
  const { CloudTokenStore } = loadDesktopTsModule("main/cloudTokenStore.ts");
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_tokenstore_"));
  const tokenFile = path.join(tmpDir, "cloud_token.enc.json");

  try {
    const mockSafeStorage = {
      isEncryptionAvailable: () => true,
      encryptString: (plain) => Buffer.from(`ENC::${Buffer.from(plain, "utf8").toString("hex")}`, "utf8"),
      decryptString: (buf) => {
        const text = buf.toString("utf8");
        assert.ok(text.startsWith("ENC::"));
        return Buffer.from(text.slice(5), "hex").toString("utf8");
      },
      getSelectedStorageBackend: () => "mock_keychain",
    };

    const store = new CloudTokenStore(tokenFile, mockSafeStorage);
    assert.equal(store.getStatus().has_token, false);

    const sampleSecret = "cloud_session_placeholder_value_998877";
    const setRes = store.setToken(sampleSecret, {
      cloudOrigin: "https://quantpilot.example",
      accountHint: "researcher@example.com",
    });
    assert.equal(setRes.ok, true);
    assert.equal(setRes.status.has_token, true);
    assert.equal(setRes.status.cloud_origin, "https://quantpilot.example");

    // Plaintext must NEVER appear on disk or in getStatus()
    const rawOnDisk = fs.readFileSync(tokenFile, "utf8");
    assert.equal(rawOnDisk.includes(sampleSecret), false);
    assert.equal(JSON.stringify(store.getStatus()).includes(sampleSecret), false);

    // Main-process internal decrypt succeeds
    assert.equal(store.readDecryptedToken(), sampleSecret);

    // Clear removes file and resets status
    const clrRes = store.clearToken();
    assert.equal(clrRes.ok, true);
    assert.equal(clrRes.status.has_token, false);
    assert.equal(fs.existsSync(tokenFile), false);

    // Fail-closed when safeStorage encryption is unavailable
    const unavailableStore = new CloudTokenStore(tokenFile, {
      isEncryptionAvailable: () => false,
      encryptString: () => {
        throw new Error("should not be called");
      },
      decryptString: () => {
        throw new Error("should not be called");
      },
    });
    const denied = unavailableStore.setToken(sampleSecret);
    assert.equal(denied.ok, false);
    assert.equal(denied.error_code, "SAFE_STORAGE_UNAVAILABLE");
    assert.equal(fs.existsSync(tokenFile), false);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("IPC handlers enforce senderFrame origin guard and fulfill allowlisted operations", async () => {
  const { registerDesktopIpcHandlers } = loadDesktopIpcAndDeps();
  const { CloudTokenStore } = loadDesktopTsModule("main/cloudTokenStore.ts");
  const rc = loadDesktopTsModule("main/runtimeConfig.ts");

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_ipc_test_"));
  try {
    const layout = rc.resolveUserDataLayout(tmpDir, {});
    const localToken = rc.mintLocalSessionToken();
    const handlers = new Map();
    const mockIpcMain = {
      handle(channel, fn) {
        handlers.set(channel, fn);
      },
      removeHandler(channel) {
        handlers.delete(channel);
      },
    };
    const diagOut = path.join(tmpDir, "diag_export.json");
    const sampleCsv = path.join(tmpDir, "nvda_sample.csv");
    fs.writeFileSync(sampleCsv, "date,open,high,low,close,volume\n2026-01-02,100,105,99,104,1000\n", "utf8");
    const exportOut = path.join(tmpDir, "exported.csv");

    const cloudStore = new CloudTokenStore(layout.cloudTokenFile, {
      isEncryptionAvailable: () => true,
      encryptString: (s) => Buffer.from(s, "utf8"),
      decryptString: (b) => b.toString("utf8"),
    });

    const uiOrigin = "http://127.0.0.1:45123";
    registerDesktopIpcHandlers({
      ipcMain: mockIpcMain,
      dialog: {
        showSaveDialog: async (opts) => ({
          canceled: false,
          filePath: opts.defaultPath.endsWith(".json") ? diagOut : exportOut,
        }),
        showOpenDialog: async () => ({ canceled: false, filePaths: [sampleCsv] }),
      },
      uiOrigin,
      isPackaged: false,
      appVersion: "4.5.0",
      buildMetadata: rc.DEFAULT_UNSIGNED_BUILD_METADATA,
      userDataLayout: layout,
      localSessionToken: localToken,
      cloudTokenStore: cloudStore,
      isBackendReady: () => true,
      getWindowStateSnapshot: () => ({
        primary: {
          bounds: { x: 0, y: 0, width: 1280, height: 800 },
          isMaximized: false,
          isFullScreen: false,
          displayId: 1,
          workArea: { x: 0, y: 0, width: 1440, height: 900 },
          wasRecoveredFromOffscreen: false,
        },
        secondaryWindows: [],
        displayCount: 1,
      }),
      openSecondaryChartWindow: async (symbol, interval) => ({
        ok: true,
        reused: false,
        windowKey: `${symbol}:${interval}`,
        symbol,
        interval,
        url: `${uiOrigin}/trend?symbol=${symbol}&interval=${interval}&detached=1`,
      }),
      fetchLocalDiagnostics: async () => ({
        source_endpoint: "/api/settings/diagnostics/export",
        payload: { ok: true, leaked_token_test: localToken, secret_field: "must_redact" },
      }),
    });

    assert.equal(handlers.size, 9);

    // Untrusted cloud origin MUST be rejected
    const evilEvent = { senderFrame: { url: "https://evil.example/page" } };
    assert.throws(
      () => handlers.get("quantpilot:get-runtime-info")(evilEvent),
      /IPC_ORIGIN_FORBIDDEN/,
    );

    const trustedEvent = { senderFrame: { url: `${uiOrigin}/` } };
    const runtimeInfo = handlers.get("quantpilot:get-runtime-info")(trustedEvent);
    assert.equal(runtimeInfo.runtime_mode, "local_research");
    assert.equal(runtimeInfo.build_channel, "INTERNAL_TEST_BUILD");
    assert.equal(runtimeInfo.build_channel_label, "内部测试包");
    assert.equal(runtimeInfo.auto_update_enabled, false);
    assert.equal(JSON.stringify(runtimeInfo).includes(localToken), false);

    const secRes = await handlers.get("quantpilot:open-secondary-chart-window")(trustedEvent, {
      symbol: "nvda",
      interval: "4h",
    });
    assert.equal(secRes.symbol, "NVDA");
    assert.equal(secRes.interval, "4h");

    const diagRes = await handlers.get("quantpilot:export-diagnostics-file")(trustedEvent);
    assert.equal(diagRes.ok, true);
    const diagText = fs.readFileSync(diagOut, "utf8");
    assert.equal(diagText.includes(localToken), false);
    assert.equal(diagText.includes("must_redact"), false);

    const datasetRes = await handlers.get("quantpilot:select-dataset-file")(trustedEvent);
    assert.equal(datasetRes.canceled, false);
    assert.equal(datasetRes.format, "csv");
    assert.equal(datasetRes.fileName, "nvda_sample.csv");

    const saveRes = await handlers.get("quantpilot:save-export-file")(trustedEvent, {
      suggestedName: "../../bad.csv",
      format: "csv",
      contentText: "date,close\n2026-01-02,104\n",
    });
    assert.equal(saveRes.ok, true);
    assert.ok(fs.existsSync(exportOut));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

function loadDesktopIpcAndDeps() {
  return loadDesktopTsModule("main/ipcHandlers.ts");
}

test("SidecarManager spawns loopback children with ELECTRON_RUN_AS_NODE=1, checks healthz, cancels jobs, and reaps zero orphans", async () => {
  const rc = loadDesktopTsModule("main/runtimeConfig.ts");
  const { SidecarManager } = loadDesktopTsModule("main/sidecarManager.ts");
  const { DesktopLifecycleController } = loadDesktopTsModule("main/lifecycle.ts");

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_sidecar_live_"));
  try {
    const layout = rc.resolveUserDataLayout(tmpDir, {});
    const ports = await rc.allocateSidecarPorts();
    const token = rc.mintLocalSessionToken();

    // Lightweight mock Python sidecar HTTP server on 127.0.0.1:<pythonPort>
    const mockPyScript = path.join(tmpDir, "mock_py_sidecar.js");
    fs.writeFileSync(
      mockPyScript,
      `
const http = require("http");
let cancelled = [];
const srv = http.createServer((req, res) => {
  if (req.url === "/healthz") {
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ status: "HEALTHY" }));
  }
  if (req.url.startsWith("/api/jobs?status=RUNNING")) {
    if (req.headers["x-quantpilot-local-token"] !== process.env.LOCAL_SESSION_TOKEN) {
      res.writeHead(401); return res.end("unauth");
    }
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ items: [{ job_id: "job-live-1", job_type: "backtest", status: "RUNNING" }] }));
  }
  if (req.url.startsWith("/api/jobs?status=QUEUED")) {
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ items: [] }));
  }
  if (req.method === "POST" && req.url === "/api/jobs/job-live-1/cancel") {
    cancelled.push("job-live-1");
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ job_id: "job-live-1", status: "CANCELLED" }));
  }
  res.writeHead(404); res.end("not found");
});
srv.listen(Number(process.env.PORT), "127.0.0.1");
process.on("SIGTERM", () => srv.close(() => process.exit(0)));
`,
      "utf8",
    );

    // Lightweight mock Next standalone server on 127.0.0.1:<uiPort> verifying ELECTRON_RUN_AS_NODE=1
    const mockNextScript = path.join(tmpDir, "mock_next_server.js");
    fs.writeFileSync(
      mockNextScript,
      `
const http = require("http");
if (process.env.ELECTRON_RUN_AS_NODE !== "1") process.exit(42);
if (process.env.HOSTNAME !== "127.0.0.1") process.exit(43);
const srv = http.createServer((req, res) => {
  if (req.url === "/api/qp/session") {
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ runtime_mode: process.env.RUNTIME_MODE, role: "local_owner" }));
  }
  res.writeHead(200); res.end("ok");
});
srv.listen(Number(process.env.PORT), "127.0.0.1");
process.on("SIGTERM", () => srv.close(() => process.exit(0)));
`,
      "utf8",
    );

    const mgr = new SidecarManager({
      appRoot: DESKTOP_ROOT,
      resourcesPath: path.join(DESKTOP_ROOT, "resources"),
      isPackaged: false,
      pythonPort: ports.pythonPort,
      uiPort: ports.uiPort,
      localSessionToken: token,
      userDataLayout: layout,
      pythonCommandOverride: { command: process.execPath, args: [mockPyScript], cwd: tmpDir },
      nextCommandOverride: { command: process.execPath, args: [mockNextScript], cwd: tmpDir },
      startupTimeoutMs: 10_000,
      healthPollIntervalMs: 50,
    });

    const nextEnv = mgr.buildNextStandaloneEnv();
    assert.equal(nextEnv.ELECTRON_RUN_AS_NODE, "1");
    assert.equal(nextEnv.HOSTNAME, "127.0.0.1");
    assert.equal(nextEnv.BACKEND_URL, `http://127.0.0.1:${ports.pythonPort}`);
    assert.equal(nextEnv.INTERNAL_API_BASE_URL, `http://127.0.0.1:${ports.pythonPort}`);

    const pyEnv = mgr.buildPythonEnv();
    assert.equal(pyEnv.RUNTIME_MODE, "local_research");
    assert.equal(pyEnv.ENABLE_SCHEDULER, "false");
    assert.equal(pyEnv.HOST, "127.0.0.1");

    await mgr.startAll();
    assert.equal(mgr.isBackendReady(), true);
    assert.equal(mgr.isUiReady(), true);

    const { pythonPid, nextPid } = mgr.getChildPids();
    assert.ok(isPidAlive(pythonPid));
    assert.ok(isPidAlive(nextPid));

    // Lifecycle check 1: user cancels quit when active job warning appears
    let quitCalled = 0;
    let stateSaved = 0;
    let confirmResponse = false;
    const lifecycle = new DesktopLifecycleController({
      listActiveLocalJobs: () => mgr.listActiveLocalJobs(),
      cancelActiveLocalJobs: (ids) => mgr.cancelActiveLocalJobs(ids),
      abortPendingRequests: () => mgr.abortPendingRequests(),
      persistWindowState: () => {
        stateSaved += 1;
      },
      stopAllChildren: () => mgr.stopAllChildren(2_000),
      confirmQuitWithActiveJobs: async (jobs) => {
        assert.equal(jobs.length, 1);
        assert.equal(jobs[0].job_id, "job-live-1");
        return confirmResponse;
      },
      completeQuit: () => {
        quitCalled += 1;
      },
    });

    let prevented1 = false;
    const cancelOutcome = await lifecycle.handleBeforeQuit({
      preventDefault() {
        prevented1 = true;
      },
    });
    assert.equal(prevented1, true);
    assert.equal(cancelOutcome.action, "cancelled_by_user");
    assert.equal(quitCalled, 0);
    assert.ok(isPidAlive(pythonPid));
    assert.ok(isPidAlive(nextPid));

    // Lifecycle check 2: user confirms quit -> cancels local job, saves window state, reaps 0 orphans
    confirmResponse = true;
    const quitOutcome = await lifecycle.handleBeforeQuit({ preventDefault() {} });
    assert.equal(quitOutcome.action, "shutdown_completed");
    assert.equal(quitOutcome.cancelledJobsCount, 1);
    assert.equal(stateSaved, 1);
    assert.equal(quitCalled, 1);
    assert.equal(isPidAlive(pythonPid), false, "Python sidecar PID must be reaped with zero orphans");
    assert.equal(isPidAlive(nextPid), false, "Next standalone PID must be reaped with zero orphans");

    // Subsequent before-quit passes straight through
    let prevented3 = false;
    const allowOutcome = await lifecycle.handleBeforeQuit({
      preventDefault() {
        prevented3 = true;
      },
    });
    assert.equal(prevented3, false);
    assert.equal(allowOutcome.action, "allowed");
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("stageNextStandalone copies standalone, public, .next/static while stripping .env, .db, vault.key, and .agents", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_stage_next_"));
  try {
    const fakeFrontend = path.join(tmpDir, "frontend");
    const standaloneDir = path.join(fakeFrontend, ".next", "standalone");
    const staticDir = path.join(fakeFrontend, ".next", "static", "chunks");
    const publicDir = path.join(fakeFrontend, "public");
    fs.mkdirSync(standaloneDir, { recursive: true });
    fs.mkdirSync(staticDir, { recursive: true });
    fs.mkdirSync(publicDir, { recursive: true });
    fs.mkdirSync(path.join(standaloneDir, ".agents"), { recursive: true });

    fs.writeFileSync(path.join(standaloneDir, "server.js"), "console.log('standalone');\n", "utf8");
    fs.writeFileSync(path.join(staticDir, "main.js"), "console.log('chunk');\n", "utf8");
    fs.writeFileSync(path.join(publicDir, "favicon.ico"), "ico", "utf8");

    // Plant forbidden artifacts that staging MUST strip
    fs.writeFileSync(path.join(standaloneDir, ".env"), "SECRET=bad\n", "utf8");
    fs.writeFileSync(path.join(standaloneDir, "quantpilot.db"), "sqlite", "utf8");
    fs.writeFileSync(path.join(standaloneDir, "vault.key"), "key", "utf8");
    fs.writeFileSync(path.join(standaloneDir, ".agents", "notes.md"), "internal", "utf8");

    const outDir = path.join(tmpDir, "staged");
    const res = stageNextStandalone({ frontendDir: fakeFrontend, outputDir: outDir, dryRun: false });

    assert.equal(fs.existsSync(path.join(outDir, "server.js")), true);
    assert.equal(fs.existsSync(path.join(outDir, "public", "favicon.ico")), true);
    assert.equal(fs.existsSync(path.join(outDir, ".next", "static", "chunks", "main.js")), true);
    assert.equal(fs.existsSync(path.join(outDir, ".env")), false);
    assert.equal(fs.existsSync(path.join(outDir, "quantpilot.db")), false);
    assert.equal(fs.existsSync(path.join(outDir, "vault.key")), false);
    assert.equal(fs.existsSync(path.join(outDir, ".agents")), false);
    assert.equal(res.manifest.excluded_artifact_count, 4);

    // Hygiene scanner passes cleanly on staged dir
    const cleanScan = scanDirectoryForHygiene(outDir);
    assert.equal(cleanScan.findings.length, 0);

    // Planting a forbidden file causes hygiene scanner to flag it
    fs.writeFileSync(path.join(outDir, ".env.production"), "LEAK=1\n", "utf8");
    const dirtyScan = scanDirectoryForHygiene(outDir);
    assert.ok(dirtyScan.findings.some((f) => f.rule === "env_file"));

    // Build metadata validator passes on repo desktop/build/build-metadata.json
    const metaErrors = verifyBuildMetadata(path.join(DESKTOP_ROOT, "build", "build-metadata.json"));
    assert.deepEqual(metaErrors, []);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
