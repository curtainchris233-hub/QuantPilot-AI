import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import Module from "node:module";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { inflateSync } from "node:zlib";

import { resolveSidecarPythonCommand } from "../scripts/stage_sidecar.mjs";
import {
  checkSidecarStage,
  checkWindowsBuilder,
  checkWindowsExe,
  checkWindowsIcon,
} from "../scripts/windows_build_check.mjs";
import {
  scanDirectoryForHygiene,
  verifyBuildMetadata,
  verifyFrontendDistLayout,
} from "../scripts/verify_bundle_hygiene.mjs";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_ROOT, "..");
const REPO_VERSION = fs.readFileSync(path.join(REPO_ROOT, "VERSION"), "utf8").trim();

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

test("Preload exposes strictly allowlisted window.quantpilotDesktop, validates arguments, and sanitizes menu events", async () => {
  const exposed = {};
  const invocations = [];
  const listeners = new Map();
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
      on(channel, fn) {
        const set = listeners.get(channel) || new Set();
        set.add(fn);
        listeners.set(channel, set);
      },
      removeListener(channel, fn) {
        listeners.get(channel)?.delete(fn);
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
      "getWorkspaceState",
      "onMenuAction",
      "openSecondaryChartWindow",
      "openSubWindow",
      "saveExportFile",
      "saveWorkspaceState",
      "selectDatasetFile",
    ].sort(),
  );
  assert.deepEqual(Object.keys(api.cloudTokenStore).sort(), ["clearToken", "getStatus", "setToken"]);

  for (const forbidden of ["ipcRenderer", "fs", "child_process", "shell", "process", "require", "eval", "exec"]) {
    assert.equal(forbidden in api, false);
  }

  await api.getRuntimeInfo();
  await api.getWindowState();
  await api.getWorkspaceState();
  await api.saveWorkspaceState({ activePresetId: "us_short_term" });
  await api.openSecondaryChartWindow("nvda", "4h");
  await api.openSubWindow("nvda", "1d");

  // Electron 35 sandboxed preload (`sandbox: true`) cannot require relative local files at runtime.
  const preloadSrc = fs.readFileSync(path.join(DESKTOP_ROOT, "preload", "index.ts"), "utf8");
  const compiledPreload = ts.transpileModule(preloadSrc, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
      esModuleInterop: true,
    },
    fileName: "preload/index.ts",
  }).outputText;
  assert.equal(
    /require\(["']\.\.?\//.test(compiledPreload),
    false,
    "Sandboxed preload must not emit relative require('./...') calls",
  );
  await api.exportDiagnosticsFile();
  await api.selectDatasetFile();
  await api.saveExportFile({ suggestedName: "nvda.csv", format: "csv", contentText: "date,close\n" });
  await api.cloudTokenStore.getStatus();
  await api.cloudTokenStore.setToken("session_tok_example_value", { cloudOrigin: "https://quantpilot.example" });
  await api.cloudTokenStore.clearToken();

  assert.equal(invocations.length, 12);
  assert.equal(invocations[0].channel, "quantpilot:get-runtime-info");
  assert.equal(invocations[2].channel, "quantpilot:get-workspace-state");
  assert.deepEqual(invocations[3], {
    channel: "quantpilot:save-workspace-state",
    args: [{ activePresetId: "us_short_term" }],
  });
  assert.deepEqual(invocations[4], {
    channel: "quantpilot:open-secondary-chart-window",
    args: [{ symbol: "NVDA", interval: "4h" }],
  });

  // Menu event subscription delivers sanitized frozen payload and cleans up cleanly
  const receivedMenuEvents = [];
  const unsubscribe = api.onMenuAction((evt) => receivedMenuEvents.push(evt));
  assert.equal(listeners.get("quantpilot:menu-action")?.size, 1);
  for (const fn of listeners.get("quantpilot:menu-action")) {
    fn({ sender: "internal_ipc_event_hidden" }, { action: "command-palette:toggle", accelerator: "CommandOrControl+K" });
  }
  assert.equal(receivedMenuEvents.length, 1);
  assert.deepEqual(receivedMenuEvents[0], {
    action: "command-palette:toggle",
    accelerator: "CommandOrControl+K",
  });
  assert.equal(Object.isFrozen(receivedMenuEvents[0]), true);
  unsubscribe();
  assert.equal(listeners.get("quantpilot:menu-action")?.size, 0);

  // Invalid inputs must be rejected synchronously before touching IPC
  assert.throws(() => api.openSecondaryChartWindow("../etc/passwd", "1d"), RangeError);
  assert.throws(() => api.openSecondaryChartWindow("NVDA", "1s"), RangeError);
  assert.throws(() => api.saveExportFile({ format: "exe", contentText: "bad" }), RangeError);
  assert.throws(() => api.cloudTokenStore.setToken("   "), RangeError);
  assert.throws(() => api.saveWorkspaceState([]), TypeError);
  assert.throws(() => api.onMenuAction("not_a_fn"), TypeError);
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

  const meta = rc.loadBuildMetadata(DESKTOP_ROOT);
  assert.equal(meta.build_channel, "INTERNAL_TEST_BUILD");
  assert.equal(meta.build_channel_label, "内部测试包");
  assert.equal(meta.auto_update_enabled, false);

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

    const blocker = path.join(tmpBase, "regular_file_blocker");
    fs.writeFileSync(blocker, "not-a-dir", "utf8");
    assert.throws(() => rc.resolveUserDataLayout(blocker, {}), /USER_DATA_DIR_NOT_DIRECTORY/);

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

test("Windows defaults to local storage while explicit data roots retain priority", (t) => {
  const { resolveDefaultUserDataRoot, resolveUserDataLayout } = loadDesktopTsModule("main/runtimeConfig.ts");
  const roaming = "C:\\Profiles\\Roaming\\QuantPilot AI";
  const env = { LOCALAPPDATA: "  C:\\Profiles\\Local  " };
  assert.equal(resolveDefaultUserDataRoot("win32", roaming, env), "C:\\Profiles\\Local\\QuantPilot AI");
  assert.equal(resolveDefaultUserDataRoot("win32", roaming, {}), roaming);
  assert.equal(resolveDefaultUserDataRoot("win32", roaming, { LOCALAPPDATA: "   " }), roaming);
  for (const platform of ["darwin", "linux"]) {
    assert.equal(resolveDefaultUserDataRoot(platform, "/data/app", env), "/data/app");
  }

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "qp_roots_"));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  const primary = path.join(tmp, "自选 目录");
  const alias = path.join(tmp, "alias");
  for (const [overrides, expected] of [
    [{ QUANTPILOT_USER_DATA_DIR: primary, QP_DATA_DIR: alias }, primary],
    [{ QP_DATA_DIR: alias }, alias],
    [{ QUANTPILOT_USER_DATA_DIR: " ", QP_DATA_DIR: alias }, alias],
  ]) {
    const settings = { ...env, ...overrides };
    const fallback = resolveDefaultUserDataRoot("win32", tmp, settings);
    assert.equal(fallback, tmp);
    assert.equal(resolveUserDataLayout(fallback, settings).root, expected);
  }
});

test("Windows probes a distinct, non-empty roaming directory without modifying it", (t) => {
  const { detectLegacyWindowsRoamingDataDir: detect } = loadDesktopTsModule("main/runtimeConfig.ts");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "qp_legacy_"));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  const old = path.join(tmp, "Roaming");
  const local = path.join(tmp, "Local");
  const absent = { exists: false, legacyPath: null };
  assert.deepEqual(detect("win32", old, local), absent);
  assert.equal(fs.existsSync(old), false);
  fs.mkdirSync(old);
  assert.deepEqual(detect("win32", old, local), absent);
  const state = path.join(old, "state");
  fs.mkdirSync(state);
  assert.deepEqual(detect("win32", old, local), { exists: true, legacyPath: old });
  const data = path.join(state, "existing.txt");
  fs.writeFileSync(data, "原始数据");
  assert.deepEqual(detect("win32", old, old), absent);
  assert.deepEqual(detect("win32", old, old.toUpperCase() + "\\"), absent);
  assert.deepEqual(detect("linux", old, local), absent);
  assert.deepEqual(detect("win32", old, local), { exists: true, legacyPath: old });
  assert.equal(fs.readFileSync(data, "utf8"), "原始数据");
  assert.deepEqual(fs.readdirSync(old), ["state"]);
  assert.equal(fs.existsSync(local), false);
});

test("Sidecar staging selects the platform venv before the system interpreter", () => {
  for (const [platform, desktop, python, fallback] of [
    ["win32", "C:\\Dev Space\\desktop", "C:\\Dev Space\\backend\\.venv\\Scripts\\python.exe", "python"],
    ["darwin", "/dev space/desktop", "/dev space/backend/.venv/bin/python", "python3"],
    ["linux", "/repo/desktop", "/repo/backend/.venv/bin/python", "python3"],
  ]) {
    assert.equal(resolveSidecarPythonCommand(platform, desktop, (file) => file === python), python);
    assert.equal(resolveSidecarPythonCommand(platform, desktop, () => false), fallback);
  }
  const pkg = JSON.parse(fs.readFileSync(path.join(DESKTOP_ROOT, "package.json"), "utf8"));
  assert.equal(pkg.scripts["stage:sidecar"], "node scripts/stage_sidecar.mjs");
});

test("Windows ICO directory indexes seven complete PNG images of the declared dimensions", () => {
  const ico = fs.readFileSync(path.join(DESKTOP_ROOT, "build", "icon.ico"));
  const sizes = [16, 24, 32, 48, 64, 128, 256];
  assert.equal(ico.readUInt16LE(0), 0);
  assert.equal(ico.readUInt16LE(2), 1);
  assert.equal(ico.readUInt16LE(4), sizes.length);
  let nextOffset = 6 + sizes.length * 16;
  for (const [index, size] of sizes.entries()) {
    const entry = 6 + index * 16;
    const dim = size === 256 ? 0 : size;
    assert.deepEqual([...ico.subarray(entry, entry + 4)], [dim, dim, 0, 0]);
    assert.equal(ico.readUInt16LE(entry + 4), 1);
    assert.equal(ico.readUInt16LE(entry + 6), 32);
    const bytes = ico.readUInt32LE(entry + 8);
    const offset = ico.readUInt32LE(entry + 12);
    assert.equal(offset, nextOffset);
    nextOffset += bytes;
    assert.ok(nextOffset <= ico.length);
    const png = ico.subarray(offset, nextOffset);
    assert.equal(png.subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
    assert.equal(png.readUInt32BE(8), 13);
    assert.equal(png.toString("ascii", 12, 16), "IHDR");
    assert.equal(png.readUInt32BE(16), size);
    assert.equal(png.readUInt32BE(20), size);
    assert.deepEqual([...png.subarray(24, 29)], [8, 6, 0, 0, 0]);
    assert.equal(png.subarray(-12).toString("hex"), "0000000049454e44ae426082");
    const chunks = [];
    for (let pos = 8; pos < png.length; ) {
      const length = png.readUInt32BE(pos);
      assert.ok(pos + length + 12 <= png.length);
      if (png.toString("ascii", pos + 4, pos + 8) === "IDAT") {
        chunks.push(png.subarray(pos + 8, pos + 8 + length));
      }
      pos += length + 12;
    }
    assert.equal(inflateSync(Buffer.concat(chunks)).length, size * (1 + size * 4));
  }
  assert.equal(nextOffset, ico.length);
});

test("Windows builder and early Electron startup share the workstation identity and keep test build locks", () => {
  const config = fs.readFileSync(path.join(DESKTOP_ROOT, "build", "electron-builder.yml"), "utf8");
  const win = config.match(/^win:\r?\n((?:[ \t]+[^\r\n]+\r?\n)+)/m)?.[1] ?? "";
  assert.match(win, /^  icon: build\/icon\.ico\r?$/m);
  assert.match(win, /^  signAndEditExecutable: true\r?$/m);
  assert.match(win, /^  signExecutable: false\r?$/m);
  assert.match(win, /^  verifyUpdateCodeSignature: true\r?$/m);
  assert.match(win, /^  artifactName: .*INTERNAL_TEST_BUILD/m);
  assert.match(config, /^  build_channel: INTERNAL_TEST_BUILD\r?$/m);
  assert.match(config, /^  build_channel_label: 内部测试包\r?$/m);
  assert.match(config, /^  auto_update_enabled: false\r?$/m);
  const metadata = JSON.parse(fs.readFileSync(path.join(DESKTOP_ROOT, "build", "build-metadata.json"), "utf8"));
  assert.equal(metadata.signed, false);
  assert.equal(metadata.build_channel, "INTERNAL_TEST_BUILD");
  assert.equal(metadata.build_channel_label, "内部测试包");
  assert.equal(metadata.auto_update_enabled, false);
  const workflow = fs.readFileSync(path.join(REPO_ROOT, ".github/workflows/desktop_packaging.yml"), "utf8");
  assert.match(workflow, /^  CSC_IDENTITY_AUTO_DISCOVERY: "false"\r?$/m);
  assert.doesNotMatch(workflow, /sign_windows\.ps1/);
  const id = "com.quantpilot.workstation";
  assert.equal(config.match(/^appId: (\S+)/m)?.[1], id);
  const calls = [];
  loadDesktopTsModule("main/index.ts", {
    protocol: { registerSchemesAsPrivileged() {} },
    app: {
      setAppUserModelId(value) { calls.push(value); },
      requestSingleInstanceLock() { calls.push("lock"); return false; },
      quit() {},
    },
  });
  assert.deepEqual(calls, process.platform === "win32" ? [id, "lock"] : ["lock"]);
});

test("Windows launcher uses UTF-8 and the loopback development ports", () => {
  const script = new TextDecoder("utf-8", { fatal: true }).decode(fs.readFileSync(path.join(REPO_ROOT, "start-all.ps1")));
  assert.doesNotMatch(script, /v3\.5|Next\.js|3000/i);
  assert.match(script, /uvicorn main:app --host 127\.0\.0\.1 --port 8000/);
  assert.match(script, /http:\/\/127\.0\.0\.1:5173\//);
  assert.match(script, /\$env:ENABLE_SCHEDULER\s*=\s*['"]false['"]/);
  assert.match(script, /\$env:RUNTIME_MODE\s*=\s*['"]local_research['"]/);
});

test("Windows build check rejects corrupt ICO directories and PNG frames, including 256px", () => {
  const ico = fs.readFileSync(path.join(DESKTOP_ROOT, "build", "icon.ico"));
  checkWindowsIcon(ico);
  const last = 6 + 6 * 16;
  const png = ico.readUInt32LE(last + 12);
  for (const offset of [0, 2, 4, 6, last + 1, last + 3, last + 15, png, png + 12, png + 19, png + 23]) {
    const damaged = Buffer.from(ico);
    damaged[offset] ^= 1;
    assert.throws(() => checkWindowsIcon(damaged), /ICO|icon\.ico/);
  }
  assert.throws(() => checkWindowsIcon(ico.subarray(0, 5)), /Truncated/);
  assert.throws(() => checkWindowsIcon(ico.subarray(0, -1)), /bounds/);
});

test("Windows builder requires the locks in their own sections and portable sidecar staging", () => {
  const yaml = fs.readFileSync(path.join(DESKTOP_ROOT, "build", "electron-builder.yml"), "utf8");
  checkWindowsBuilder(yaml);
  for (const [field, value, invalid] of [
    ["icon", "build/icon.ico", "icon.png"],
    ["signAndEditExecutable", "true", "false"],
    ["signExecutable", "false", "true"],
    ["verifyUpdateCodeSignature", "true", "false"],
    ["build_channel", "INTERNAL_TEST_BUILD", "PUBLIC"],
    ["build_channel_label", "内部测试包", "正式签名版"],
    ["auto_update_enabled", "false", "true"],
    ["deleteAppDataOnUninstall", "false", "true"],
  ]) {
    const line = field + ": " + value;
    const edited = yaml.replace(line, field + ": " + invalid);
    assert.throws(() => checkWindowsBuilder(edited + "\nother:\n  " + line), new RegExp(field));
    assert.throws(() => checkWindowsBuilder(yaml.replace(line, "# " + line)), new RegExp(field));
  }
  assert.throws(
    () => checkWindowsBuilder(yaml.replace("auto_update_enabled: false", 'auto_update_enabled: "false"')),
    /auto_update_enabled/,
  );
  assert.throws(() => checkWindowsBuilder(yaml.replace(/-win-([^\r\n]+)-INTERNAL_TEST_BUILD/, "-win-$1")), /artifactName/);
  checkSidecarStage({ scripts: { "stage:sidecar": "node scripts/stage_sidecar.mjs" } });
  assert.throws(() => checkSidecarStage({ scripts: {} }), /stage:sidecar/);
  assert.throws(() => checkSidecarStage({ scripts: { "stage:sidecar": '/bin/sh  -c "python build.py"' } }), /sh -c/);
});

test("Windows executable check requires a nonempty file and rejects private siblings", (t) => {
  checkWindowsExe("service.EXE", 1, ["_internal", "service.EXE"]);
  assert.throws(() => checkWindowsExe("service.dll", 1, []), /non-empty/);
  assert.throws(() => checkWindowsExe("service.exe", 0, []), /non-empty/);
  for (const name of [".env", ".ENV.local", "research.db", "research.DB-wal", "VAULT.KEY"]) {
    assert.throws(() => checkWindowsExe("service.exe", 1, [name]), /Private file/);
  }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "qp exe check "));
  t.after(() => fs.rmSync(dir, { force: true, recursive: true }));
  const exe = path.join(dir, "sidecar.exe");
  const verify = () => spawnSync(process.execPath, ["desktop/scripts/windows_build_check.mjs", "--check-exe", exe], {
    cwd: REPO_ROOT, encoding: "utf8",
  });
  assert.equal(verify().status, 1);
  fs.writeFileSync(exe, "test");
  assert.equal(verify().status, 0);
  fs.writeFileSync(path.join(dir, "vault.key"), "");
  assert.equal(verify().status, 1);
});

const smokeScript = path.join(DESKTOP_ROOT, "scripts", "windows_smoke_verify.ps1");
const signingScript = path.join(DESKTOP_ROOT, "scripts", "sign_windows.ps1");

test("Windows signing is plan-only and never discloses environment values or modifies the target", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "qp signing "));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^(?:WIN_CSC_|AZURE_TRUSTED_SIGNING_)/i.test(key)));
  const target = "demo file.exe";
  const run = (settings, ...args) => spawnSync("pwsh", [
    "-NoProfile", "-NonInteractive", "-File", signingScript, "-TargetPath", target, ...args,
  ], { cwd: dir, encoding: "utf8", env: { ...env, ...settings } });
  const plan = run({}, "-DryRun", "-TimestampUrl", "https://example.org/timestamp");
  if (plan.error?.code === "ENOENT" && process.platform !== "win32") return t.skip("PowerShell is not installed");
  assert.ifError(plan.error);
  assert.equal(plan.status, 0, plan.stderr);
  assert.match(plan.stdout, /signtool\.exe sign \/fd SHA256 \/tr 'https:\/\/example\.org\/timestamp' \/td SHA256/);
  assert.match(plan.stdout, /\/f \$env:WIN_CSC_LINK \/p \$env:WIN_CSC_KEY_PASSWORD/);
  assert.match(plan.stdout, /\/dlib \$env:AZURE_TRUSTED_SIGNING_DLIB_PATH \/dmdf \$env:AZURE_TRUSTED_SIGNING_METADATA_PATH/);
  assert.match(plan.stdout, /signtool\.exe verify \/pa \/all \/tw \/v 'demo file\.exe'/);
  assert.deepEqual(fs.readdirSync(dir), []);
  const missing = run({});
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /WIN_CSC_LINK.*WIN_CSC_KEY_PASSWORD.*AZURE_TRUSTED_SIGNING/);
  assert.match(missing.stderr, /-DryRun/);

  fs.writeFileSync(path.join(dir, target), "untouched");
  const marker = "must-not-appear-in-output";
  const settings = { WIN_CSC_LINK: marker, WIN_CSC_KEY_PASSWORD: marker,
    AZURE_TRUSTED_SIGNING_DLIB_PATH: marker, AZURE_TRUSTED_SIGNING_METADATA_PATH: marker };
  for (const preview of [true, false]) {
    const result = run(settings, ...(preview ? ["-DryRun"] : []));
    assert.equal(result.status, preview ? 0 : 1);
    assert.ok(!(result.stdout + result.stderr).includes(marker));
  }
  assert.equal(fs.readFileSync(path.join(dir, target), "utf8"), "untouched");
});

test("Windows smoke uses an isolated install, kills only its parent before measuring, and checks retained data", () => {
  const source = new TextDecoder("utf-8", { fatal: true }).decode(fs.readFileSync(smokeScript));
  assert.doesNotMatch(source, /\b[a-z]:[\\/]|\/(?:Users|home)\//i);
  assert.match(source, /Join-Path \$installDir 'QuantPilot AI\.exe'/);
  assert.match(source, /Join-Path \$installDir 'resources\\python-sidecar\\quantpilot-local-api\.exe'/);
  assert.match(source, /-ArgumentList "\/S", "\/D=\$installDir"/);
  assert.match(source, /\$env:QUANTPILOT_USER_DATA_DIR = \$dataDir/);
  assert.match(source, /state\\smoke_keep\.txt/);
  assert.match(source, /userdata_preserved_after_uninstall = \[IO\.File\]::Exists\(\$sentinel\)/);
  assert.match(source, /\$info\.ExecutablePath -eq \$installedSidecar -and \$info\.ParentProcessId -eq \$appProc\.Id/);
  assert.match(source, /\$appProc\.Path -ne \$appExe/);
  assert.match(source, /\$proc\.Path -eq \$exe/);
  assert.doesNotMatch(source, /taskkill/i);
  assert.deepEqual(source.match(/\bStop-Process\b[^\r\n]*/gi), [
    "Stop-Process -Id $appProc.Id -Force",
    "Stop-Process -InputObject $proc -Force",
  ]);
  const observation = source.slice(source.indexOf("Stop-Process -Id"), source.indexOf("function Stop-InstalledProcesses"));
  assert.match(observation, /Get-InstalledProcess \$installedSidecar/);
  assert.match(observation, /\$report\.orphan_exit_ms -gt 3000/);
  assert.doesNotMatch(observation, /Stop-InstalledProcesses/);
});

test("PowerShell parses both Windows scripts and rejects a mismatched or unreadable installed icon", (t) => {
  const probe = `
    $ErrorActionPreference = 'Stop'
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($env:QP_SMOKE_SCRIPT, [ref]$null, [ref]$errors)
    if ($errors) { throw ($errors -join ' ') }
    $null = [System.Management.Automation.Language.Parser]::ParseFile($env:QP_SIGN_SCRIPT, [ref]$null, [ref]$errors)
    if ($errors) { throw ($errors -join ' ') }
    $gate = $ast.Find({ param($node) $node -is [System.Management.Automation.Language.AssignmentStatementAst] -and $node.Left.Extent.Text -eq '$report.passed' }, $true)
    $check = [scriptblock]::Create($gate.Extent.Text)
    $report = @{ errors = @(); self_check_ok = $true; install_ok = $true; sidecar_spawned = $true;
      orphan_count_after_3s = 0; uninstall_ok = $true; userdata_preserved_after_uninstall = $true;
      installer_unsigned = $true; exe_unsigned = $true; exe_metadata_matches_build = $true;
      exe_icon_extracted_ok = $true; exe_icon_matches_build = $true }
    . $check
    if (!$report.passed) { throw 'Valid smoke rejected' }
    foreach ($field in 'exe_icon_matches_build','exe_icon_extracted_ok','installer_unsigned','exe_unsigned','exe_metadata_matches_build') {
      foreach ($invalid in $false, $null) {
        $report[$field] = $invalid
        . $check
        if ($report.passed) { throw "Smoke accepted invalid $field" }
      }
      $report[$field] = $true
    }
    if ($env:OS -ne 'Windows_NT') { exit 0 }
    $fn = $ast.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Get-InstalledProcess' }, $true)
    . ([scriptblock]::Create($fn.Extent.Text))
    $exe = (Get-Process -Id $PID).Path
    $other = Join-Path (Join-Path (Split-Path $exe) 'other') (Split-Path $exe -Leaf)
    if ($PID -notin (Get-InstalledProcess $exe).Id) { throw 'Current process not found by path' }
    if (Get-InstalledProcess $other) { throw 'Different executable path matched' }
  `;
  for (const shell of process.platform === "win32" ? ["pwsh", "powershell"] : ["pwsh"]) {
    const result = spawnSync(shell, ["-NoProfile", "-NonInteractive", "-Command", probe], {
      encoding: "utf8", env: { ...process.env, QP_SMOKE_SCRIPT: smokeScript, QP_SIGN_SCRIPT: signingScript },
    });
    if (result.error?.code === "ENOENT" && process.platform !== "win32") return t.skip("PowerShell is not installed");
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr || result.stdout);
  }
});

test("A missing sidecar fails smoke and writes a UTF-8 report without claiming zero orphans", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "qp smoke report "));
  t.after(() => fs.rmSync(dir, { force: true, recursive: true }));
  const reportPath = path.join(dir, "release", "report.json");
  const result = spawnSync("pwsh", [
    "-NoProfile", "-NonInteractive", "-File", smokeScript,
    "-SidecarExe", path.join(dir, "missing.exe"),
    "-InstallerExe", path.join(dir, "missing-installer.exe"),
    "-ReportPath", reportPath,
  ], { encoding: "utf8" });
  if (result.error?.code === "ENOENT" && process.platform !== "win32") return t.skip("PowerShell is not installed");
  assert.ifError(result.error);
  assert.equal(result.status, 1);
  const report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
  assert.equal(report.passed, false);
  assert.equal(report.self_check_ok, false);
  assert.equal(report.install_ok, false);
  assert.equal(report.exe_icon_matches_build, null);
  assert.equal(report.exe_metadata_matches_build, null);
  assert.equal(report.exe_unsigned, null);
  assert.equal(report.installer_unsigned, null);
  assert.equal(report.orphan_exit_ms, null);
  assert.equal(report.orphan_count_after_3s, null);
  assert.match(report.errors[0], process.platform === "win32" ? /Missing sidecar/ : /Windows is required/);
});

test("SecurityPolicy enforces app://quantpilot.local protocol, path-traversal guard, CSP, and transparent token injection", async () => {
  const sp = loadDesktopTsModule("main/securityPolicy.ts");

  const prefs = sp.createHardenedWebPreferences("/app/preload/index.js");
  assert.equal(prefs.nodeIntegration, false);
  assert.equal(prefs.contextIsolation, true);
  assert.equal(prefs.sandbox, true);
  assert.equal(prefs.webSecurity, true);
  assert.equal(prefs.allowRunningInsecureContent, false);
  assert.equal(prefs.webviewTag, false);

  const secondaryPrefs = sp.createHardenedWebPreferences("/app/preload/index.js", {
    backgroundThrottling: false,
  });
  assert.equal(secondaryPrefs.sandbox, true);
  assert.equal(secondaryPrefs.backgroundThrottling, false);

  // Privileged app://quantpilot.local scheme descriptor
  assert.equal(sp.PRIVILEGED_APP_SCHEME.scheme, "app");
  assert.equal(sp.PRIVILEGED_APP_SCHEME.privileges.standard, true);
  assert.equal(sp.PRIVILEGED_APP_SCHEME.privileges.secure, true);
  assert.equal(sp.PRIVILEGED_APP_SCHEME.privileges.supportFetchAPI, true);
  assert.equal(sp.PRIVILEGED_APP_SCHEME.privileges.corsEnabled, true);
  assert.equal(sp.PRIVILEGED_APP_SCHEME.privileges.stream, true);

  // Origin allowlist covers app://quantpilot.local and explicit local dev loopback, blocking spoofs
  const appOrigin = "app://quantpilot.local";
  assert.equal(sp.isTrustedIpcSender("app://quantpilot.local/stock/NVDA?interval=4h", appOrigin), true);
  assert.equal(sp.isTrustedIpcSender("app://evil.example/stock/NVDA", appOrigin), false);
  assert.equal(sp.isTrustedIpcSender("app://quantpilot.local:9999/stock/NVDA", appOrigin), false);
  assert.equal(sp.isTrustedIpcSender("https://evil.example/trend", appOrigin), false);
  assert.equal(sp.isTrustedIpcSender("file:///tmp/index.html", appOrigin), false);

  const devOrigin = "http://127.0.0.1:5173";
  assert.equal(sp.isTrustedIpcSender("http://127.0.0.1:5173/market", devOrigin), true);
  assert.equal(sp.isTrustedIpcSender("http://127.0.0.1:9999/market", devOrigin), false);
  assert.equal(sp.isTrustedIpcSender("app://quantpilot.local/market", devOrigin), false);
  assert.equal(sp.isAllowedDevFrontendUrl("http://127.0.0.1:5173/"), "http://127.0.0.1:5173");
  assert.equal(sp.isAllowedDevFrontendUrl("http://localhost:5173"), "http://localhost:5173");
  assert.equal(sp.isAllowedDevFrontendUrl("https://evil.example"), null);

  // Static Vite asset serving via app://quantpilot.local + MIME types + SPA fallback + traversal guard
  const tmpDist = fs.mkdtempSync(path.join(os.tmpdir(), "qp_vite_dist_"));
  const outsideSecret = path.join(os.tmpdir(), `qp_outside_${Date.now()}.txt`);
  try {
    fs.writeFileSync(outsideSecret, "TOP_SECRET", "utf8");
    fs.mkdirSync(path.join(tmpDist, "assets"), { recursive: true });
    fs.writeFileSync(path.join(tmpDist, "index.html"), "<!doctype html><html><body>QP2</body></html>", "utf8");
    fs.writeFileSync(path.join(tmpDist, "assets", "main.js"), "console.log('qp2');", "utf8");
    fs.writeFileSync(path.join(tmpDist, "assets", "app.css"), "body{margin:0}", "utf8");
    fs.writeFileSync(path.join(tmpDist, "logo.svg"), "<svg></svg>", "utf8");
    fs.writeFileSync(path.join(tmpDist, "manifest.json"), '{"name":"qp"}', "utf8");
    fs.writeFileSync(path.join(tmpDist, "font.woff2"), Buffer.from([0x77, 0x4f, 0x46, 0x32]));
    fs.writeFileSync(path.join(tmpDist, "icon.png"), Buffer.from([0x89, 0x50, 0x4e, 0x47]));

    const handler = sp.createAppProtocolHandler(tmpDist);

    const jsResp = await handler(new Request("app://quantpilot.local/assets/main.js"));
    assert.equal(jsResp.status, 200);
    assert.equal(jsResp.headers.get("content-type"), "application/javascript; charset=utf-8");

    const cssResp = await handler(new Request("app://quantpilot.local/assets/app.css"));
    assert.equal(cssResp.headers.get("content-type"), "text/css; charset=utf-8");
    assert.equal((await handler(new Request("app://quantpilot.local/logo.svg"))).headers.get("content-type"), "image/svg+xml");
    assert.equal(
      (await handler(new Request("app://quantpilot.local/manifest.json"))).headers.get("content-type"),
      "application/json; charset=utf-8",
    );
    assert.equal((await handler(new Request("app://quantpilot.local/font.woff2"))).headers.get("content-type"), "font/woff2");
    assert.equal((await handler(new Request("app://quantpilot.local/icon.png"))).headers.get("content-type"), "image/png");

    // SPA client routes (including dotted tickers like 0700.HK and BRK.B) fall back to index.html with CSP
    for (const route of [
      "/",
      "/market",
      "/stock/NVDA?interval=4h",
      "/stock/0700.HK",
      "/stock/BRK.B",
      "/strategy",
      "/opportunities",
      "/portfolio",
      "/settings",
    ]) {
      const spaResp = await handler(new Request(`app://quantpilot.local${route}`));
      assert.equal(spaResp.status, 200, `Expected 200 SPA fallback for ${route}`);
      assert.equal(spaResp.headers.get("content-type"), "text/html; charset=utf-8");
      assert.ok(spaResp.headers.get("content-security-policy")?.includes("connect-src 'self' http://127.0.0.1:* http://localhost:* ws://127.0.0.1:*"));
    }

    // Missing concrete static assets return 404 (not index.html)
    const missingJs = await handler(new Request("app://quantpilot.local/assets/does-not-exist.js"));
    assert.equal(missingJs.status, 404);

    // Path traversal & symlink escapes MUST be rejected (both raw unnormalized and percent-encoded)
    assert.equal(sp.resolveStaticAssetPath("app://quantpilot.local/../../../etc/passwd", tmpDist), null);
    assert.equal(sp.resolveStaticAssetPath("app://quantpilot.local/%2e%2e/%2e%2e/etc/passwd", tmpDist), null);
    assert.equal((await handler({ url: "app://quantpilot.local/../../../etc/passwd", method: "GET" })).status, 404);
    assert.equal((await handler({ url: "app://quantpilot.local/%2e%2e/%2e%2e/etc/passwd", method: "GET" })).status, 404);
    assert.equal((await handler(new Request("app://quantpilot.local/%2e%2e%2fsecret.txt"))).status, 404);
    assert.equal((await handler(new Request("app://quantpilot.local/assets/..%2f..%2fsecret.txt"))).status, 404);
    assert.equal((await handler(new Request("app://evil.example/index.html"))).status, 404);
    assert.equal((await handler(new Request("app://quantpilot.local/assets/main.js", { method: "POST" }))).status, 405);

    const escapeLink = path.join(tmpDist, "escape.txt");
    fs.symlinkSync(outsideSecret, escapeLink);
    assert.equal((await handler(new Request("app://quantpilot.local/escape.txt"))).status, 404);
  } finally {
    fs.rmSync(tmpDist, { recursive: true, force: true });
    fs.rmSync(outsideSecret, { force: true });
  }

  // Transparent X-QuantPilot-Local-Token injection via onBeforeSendHeaders & CSP via onHeadersReceived
  let capturedBeforeSendFilter = null;
  let capturedBeforeSendHandler = null;
  let capturedHeadersReceivedFilter = null;
  let capturedHeadersReceivedHandler = null;
  const mockSession = {
    webRequest: {
      onBeforeSendHeaders(filter, fn) {
        capturedBeforeSendFilter = filter;
        capturedBeforeSendHandler = fn;
      },
      onHeadersReceived(filter, fn) {
        capturedHeadersReceivedFilter = filter;
        capturedHeadersReceivedHandler = fn;
      },
    },
  };

  const secretToken = "qp_test_ephemeral_token_0123456789abcdef0123456789abcdef";
  sp.attachLocalApiHeaderInjection(mockSession, {
    backendPort: 48123,
    localSessionToken: secretToken,
    uiOrigin: appOrigin,
  });
  sp.attachDesktopCspHeaders(mockSession, {
    uiOrigin: appOrigin,
    backendPort: 48123,
    isDev: false,
  });

  assert.deepEqual(capturedBeforeSendFilter, {
    urls: ["http://127.0.0.1:48123/*", "http://localhost:48123/*"],
  });
  assert.deepEqual(capturedHeadersReceivedFilter, {
    urls: ["app://quantpilot.local/*"],
  });

  // Trusted app://quantpilot.local request receives token and deduplicates lowercase variant
  let injectedResult = null;
  capturedBeforeSendHandler(
    {
      url: "http://127.0.0.1:48123/api/market/bars/NVDA",
      requestHeaders: {
        Origin: "app://quantpilot.local",
        "x-quantpilot-local-token": "stale_duplicate",
      },
      referrer: "app://quantpilot.local/stock/NVDA",
    },
    (res) => {
      injectedResult = res;
    },
  );
  assert.equal(injectedResult.requestHeaders["X-QuantPilot-Local-Token"], secretToken);
  assert.equal("x-quantpilot-local-token" in injectedResult.requestHeaders, false);

  // Trusted localhost target also receives token
  let localhostResult = null;
  capturedBeforeSendHandler(
    {
      url: "http://localhost:48123/api/jobs",
      requestHeaders: { Origin: "app://quantpilot.local" },
      referrer: "",
    },
    (res) => {
      localhostResult = res;
    },
  );
  assert.equal(localhostResult.requestHeaders["X-QuantPilot-Local-Token"], secretToken);

  // Untrusted external origin MUST NOT receive token (and any spoofed header is stripped)
  let untrustedResult = null;
  capturedBeforeSendHandler(
    {
      url: "http://127.0.0.1:48123/api/settings/health",
      requestHeaders: {
        Origin: "https://evil.example",
        "X-QuantPilot-Local-Token": "spoofed_value",
      },
      referrer: "https://evil.example/attack",
    },
    (res) => {
      untrustedResult = res;
    },
  );
  assert.equal("X-QuantPilot-Local-Token" in untrustedResult.requestHeaders, false);

  // CSP injected onto mainFrame document response
  let cspResult = null;
  capturedHeadersReceivedHandler(
    {
      url: "app://quantpilot.local/market",
      resourceType: "mainFrame",
      responseHeaders: {},
    },
    (res) => {
      cspResult = res;
    },
  );
  assert.ok(
    cspResult.responseHeaders["Content-Security-Policy"][0].includes(
      "connect-src 'self' http://127.0.0.1:* http://localhost:* ws://127.0.0.1:*",
    ),
  );

  // External URL sanitization & navigation guards with app://quantpilot.local
  assert.equal(sp.sanitizeExternalUrl("https://docs.quantpilot.example/guide"), "https://docs.quantpilot.example/guide");
  assert.equal(sp.sanitizeExternalUrl("javascript:alert(1)"), null);
  assert.equal(sp.sanitizeExternalUrl("file:///etc/passwd"), null);
  assert.equal(sp.sanitizeExternalUrl("data:text/html,<h1>x</h1>"), null);
  assert.equal(sp.sanitizeExternalUrl("https://user:pass@example.com/"), null);

  const openedExternal = [];
  let windowOpenHandler = null;
  const navListeners = {};
  const fakeWin = {
    webContents: {
      setWindowOpenHandler(fn) {
        windowOpenHandler = fn;
      },
      on(evt, fn) {
        navListeners[evt] = fn;
      },
    },
  };
  sp.attachWindowSecurityGuards(fakeWin, appOrigin, {
    openExternal(url) {
      openedExternal.push(url);
      return Promise.resolve();
    },
  });

  assert.deepEqual(windowOpenHandler({ url: "https://example.com/report" }), { action: "deny" });
  assert.deepEqual(windowOpenHandler({ url: "file:///etc/hosts" }), { action: "deny" });
  assert.deepEqual(openedExternal, ["https://example.com/report"]);

  let preventedEvil = false;
  navListeners["will-navigate"]({ preventDefault() { preventedEvil = true; } }, "https://attacker.example/phish");
  assert.equal(preventedEvil, true);

  let preventedSpoofApp = false;
  navListeners["will-navigate"]({ preventDefault() { preventedSpoofApp = true; } }, "app://evil.example/phish");
  assert.equal(preventedSpoofApp, true);

  let preventedLocalApp = false;
  navListeners["will-navigate"]({ preventDefault() { preventedLocalApp = true; } }, "app://quantpilot.local/stock/NVDA");
  assert.equal(preventedLocalApp, false);

  let webviewPrevented = false;
  navListeners["will-attach-webview"]({ preventDefault() { webviewPrevented = true; } });
  assert.equal(webviewPrevented, true);

  // Secondary chart request normalization uses canonical /stock/:symbol route
  const secReq = sp.validateSecondaryChartRequest("nvda", "4h");
  assert.equal(secReq.relativePath, "/stock/NVDA?interval=4h&detached=1");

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

test("WindowState caps secondary windows at 4, persists workspace-state.v2.json atomically, migrates v1, and recovers offscreen displays", () => {
  const ws = loadDesktopTsModule("main/windowState.ts");

  assert.equal(ws.MAX_SECONDARY_CHART_WINDOWS, 4);
  assert.equal(ws.WORKSPACE_STATE_V2_FILENAME, "workspace-state.v2.json");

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

  // Detached secondary windows recover offscreen bounds and cap strictly at 4
  const sixDetached = ["NVDA", "AAPL", "MSFT", "AVGO", "META", "TSLA"].map((sym, i) => ({
    windowKey: `${sym}:1d`,
    symbol: sym,
    interval: "1d",
    bounds: { x: 4000 + i * 20, y: 100, width: 1200, height: 780 },
    displayId: 99,
  }));
  const recoveredDetached = ws.recoverDetachedWindowStates(sixDetached, mockScreen);
  assert.equal(recoveredDetached.length, 4);
  for (const win of recoveredDetached) {
    assert.equal(win.recoveredBounds.wasRecoveredFromOffscreen, true);
    assert.ok(win.bounds.x + win.bounds.width <= laptopDisplay.workArea.x + laptopDisplay.workArea.width);
  }

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_winstate_"));
  try {
    // Legacy v1 window-state.json upgrades transparently into WorkspaceStateStore when v2 is absent
    const legacyV1Path = path.join(tmpDir, "window-state.json");
    const v2Path = path.join(tmpDir, ws.WORKSPACE_STATE_V2_FILENAME);
    const v1Store = new ws.WindowStateStore(legacyV1Path);
    v1Store.save({ x: 80, y: 60, width: 1200, height: 700, isMaximized: false, isFullScreen: false, displayId: 1 });

    const v2Store = new ws.WorkspaceStateStore(v2Path, legacyV1Path);
    const migrated = v2Store.load();
    assert.equal(migrated.schemaVersion, 2);
    assert.equal(migrated.primaryWindow.x, 80);
    assert.equal(migrated.primaryWindow.width, 1200);

    // Atomic save to workspace-state.v2.json enforces max 4 detached windows and sanitizes unsafe routes
    const saved = v2Store.save({
      activePresetId: "semi_industry",
      primaryWindow: { x: 100, y: 50, width: 1440, height: 900, route: "/stock/NVDA?interval=4h" },
      detachedWindows: sixDetached,
      uiPreferences: { theme: "dark", marketColors: "us", privacyMask: true },
    });
    assert.equal(saved.schemaVersion, 2);
    assert.equal(saved.detachedWindows.length, 4);
    assert.equal(fs.existsSync(v2Path), true);

    const reloaded = v2Store.load();
    assert.equal(reloaded.activePresetId, "semi_industry");
    assert.equal(reloaded.primaryWindow.route, "/stock/NVDA?interval=4h");
    assert.equal(reloaded.detachedWindows.length, 4);
    assert.equal(reloaded.uiPreferences.theme, "dark");
    assert.equal(reloaded.uiPreferences.privacyMask, true);

    // Unsafe protocol-relative route is rejected
    assert.equal(ws.sanitizeWorkspaceRoute("//evil.example/steal"), undefined);
    assert.equal(ws.sanitizeWorkspaceRoute("https://evil.example"), undefined);
    assert.equal(ws.sanitizeWorkspaceRoute("/market?tab=watchlist"), "/market?tab=watchlist");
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

    const rawOnDisk = fs.readFileSync(tokenFile, "utf8");
    assert.equal(rawOnDisk.includes(sampleSecret), false);
    assert.equal(JSON.stringify(store.getStatus()).includes(sampleSecret), false);
    assert.equal(store.readDecryptedToken(), sampleSecret);

    const clrRes = store.clearToken();
    assert.equal(clrRes.ok, true);
    assert.equal(clrRes.status.has_token, false);
    assert.equal(fs.existsSync(tokenFile), false);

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

test("IPC handlers enforce app:// origin guard, persist workspace-state.v2.json, and wire macOS menu accelerators", async () => {
  const ipcMod = loadDesktopTsModule("main/ipcHandlers.ts");
  const { CloudTokenStore } = loadDesktopTsModule("main/cloudTokenStore.ts");
  const rc = loadDesktopTsModule("main/runtimeConfig.ts");
  const ws = loadDesktopTsModule("main/windowState.ts");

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
    const workspaceStore = new ws.WorkspaceStateStore(
      path.join(layout.stateDir, ws.WORKSPACE_STATE_V2_FILENAME),
      layout.windowStateFile,
    );

    const uiOrigin = "app://quantpilot.local";
    const pythonOrigin = "http://127.0.0.1:45123";
    ipcMod.registerDesktopIpcHandlers({
      ipcMain: mockIpcMain,
      dialog: {
        showSaveDialog: async (opts) => ({
          canceled: false,
          filePath: opts.defaultPath.endsWith(".json") ? diagOut : exportOut,
        }),
        showOpenDialog: async () => ({ canceled: false, filePaths: [sampleCsv] }),
      },
      uiOrigin,
      pythonOrigin,
      uiMode: "vite_app_protocol",
      isPackaged: false,
      appVersion: REPO_VERSION,
      buildMetadata: rc.DEFAULT_UNSIGNED_BUILD_METADATA,
      userDataLayout: layout,
      localSessionToken: localToken,
      cloudTokenStore: cloudStore,
      workspaceStateStore: workspaceStore,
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
        maxSecondaryWindows: 4,
      }),
      openSecondaryChartWindow: async (symbol, interval) => ({
        ok: true,
        reused: false,
        windowKey: `${symbol}:${interval}`,
        symbol,
        interval,
        url: `${uiOrigin}/stock/${symbol}?interval=${interval}&detached=1`,
      }),
      fetchLocalDiagnostics: async () => ({
        source_endpoint: "/api/settings/diagnostics/export",
        payload: { ok: true, leaked_token_test: localToken, secret_field: "must_redact" },
      }),
    });

    assert.equal(handlers.size, 11);

    // Untrusted cloud origin MUST be rejected
    const evilEvent = { senderFrame: { url: "https://evil.example/page" } };
    assert.throws(() => handlers.get("quantpilot:get-runtime-info")(evilEvent), /IPC_ORIGIN_FORBIDDEN/);
    assert.throws(() => handlers.get("quantpilot:get-workspace-state")(evilEvent), /IPC_ORIGIN_FORBIDDEN/);

    const trustedEvent = { senderFrame: { url: `${uiOrigin}/stock/NVDA` } };
    const runtimeInfo = handlers.get("quantpilot:get-runtime-info")(trustedEvent);
    assert.equal(runtimeInfo.app_version, REPO_VERSION);
    assert.equal(runtimeInfo.runtime_mode, "local_research");
    assert.equal(runtimeInfo.ui_origin, uiOrigin);
    assert.equal(runtimeInfo.api_origin, pythonOrigin);
    assert.equal(runtimeInfo.ui_mode, "vite_app_protocol");
    assert.equal(runtimeInfo.max_secondary_windows, 4);
    assert.equal(runtimeInfo.build_channel, "INTERNAL_TEST_BUILD");
    assert.equal(runtimeInfo.build_channel_label, "内部测试包");
    assert.equal(runtimeInfo.auto_update_enabled, false);
    assert.equal(JSON.stringify(runtimeInfo).includes(localToken), false);

    // Workspace state v2 IPC round-trip
    const saveWsRes = handlers.get("quantpilot:save-workspace-state")(trustedEvent, {
      activePresetId: "strategy_dev",
      primaryWindow: { width: 1440, height: 900, route: "/strategy" },
    });
    assert.equal(saveWsRes.ok, true);
    assert.equal(saveWsRes.state.schemaVersion, 2);
    const loadedWs = handlers.get("quantpilot:get-workspace-state")(trustedEvent);
    assert.equal(loadedWs.activePresetId, "strategy_dev");
    assert.equal(loadedWs.primaryWindow.route, "/strategy");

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

    // Native macOS application menu template covers File / View / Research / Strategy / Window & key accelerators
    const sentToRenderer = [];
    const mockWin = {
      isDestroyed: () => false,
      webContents: {
        isDestroyed: () => false,
        getURL: () => "app://quantpilot.local/market",
        send(channel, payload) {
          sentToRenderer.push({ channel, payload });
        },
      },
    };
    let recoverCalled = 0;
    const menuTemplate = ipcMod.buildApplicationMenuTemplate({
      platform: "darwin",
      productName: "QuantPilot AI",
      isPackaged: true,
      dispatchAction: (payload) => ipcMod.forwardMenuActionToWindow(mockWin, uiOrigin, payload),
      onRecoverWindows: () => {
        recoverCalled += 1;
      },
    });
    const topLabels = menuTemplate.map((item) => item.label);
    for (const requiredMenu of ["QuantPilot AI", "File", "Edit", "View", "Research", "Strategy", "Window"]) {
      assert.ok(topLabels.includes(requiredMenu), `Missing top-level menu: ${requiredMenu}`);
    }

    const allSubItems = menuTemplate.flatMap((m) => (Array.isArray(m.submenu) ? m.submenu : []));
    const accelerators = allSubItems.map((item) => item.accelerator).filter(Boolean);
    assert.equal(new Set(accelerators).size, accelerators.length, "Duplicate menu accelerator detected");
    for (const expectedAccel of [
      "CommandOrControl+K",
      "CommandOrControl+1",
      "CommandOrControl+2",
      "CommandOrControl+3",
      "CommandOrControl+4",
      "CommandOrControl+5",
      "CommandOrControl+6",
      "CommandOrControl+\\",
      "CommandOrControl+,",
    ]) {
      assert.ok(accelerators.includes(expectedAccel), `Missing accelerator: ${expectedAccel}`);
    }

    // Clicking menu items forwards clean IPC events to trusted window only
    const cmdKItem = allSubItems.find((item) => item.accelerator === "CommandOrControl+K");
    const ws4Item = allSubItems.find((item) => item.accelerator === "CommandOrControl+4");
    const settingsItem = allSubItems.find((item) => item.accelerator === "CommandOrControl+,");
    const recoverItem = allSubItems.find((item) => item.label === "Recover All Windows to Visible Displays");
    cmdKItem.click();
    ws4Item.click();
    settingsItem.click();
    recoverItem.click();

    assert.equal(recoverCalled, 1);
    assert.equal(sentToRenderer.length, 4);
    assert.deepEqual(sentToRenderer[0], {
      channel: "quantpilot:menu-action",
      payload: { action: "command-palette:toggle", accelerator: "CommandOrControl+K" },
    });
    assert.deepEqual(sentToRenderer[1], {
      channel: "quantpilot:menu-action",
      payload: { action: "navigate:workspace", route: "/strategy", accelerator: "CommandOrControl+4" },
    });
    assert.deepEqual(sentToRenderer[2], {
      channel: "quantpilot:menu-action",
      payload: { action: "navigate:settings", route: "/settings", accelerator: "CommandOrControl+," },
    });

    // Never forward menu action to an untrusted window URL
    const evilWin = {
      isDestroyed: () => false,
      webContents: {
        isDestroyed: () => false,
        getURL: () => "https://evil.example/",
        send() {
          throw new Error("must not send to untrusted origin");
        },
      },
    };
    assert.equal(ipcMod.forwardMenuActionToWindow(evilWin, uiOrigin, { action: "command-palette:toggle" }), false);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test("SidecarManager serves Vite dist via app://quantpilot.local with zero Next.js subprocess, supports dev URL override, and reaps zero orphans", async () => {
  const rc = loadDesktopTsModule("main/runtimeConfig.ts");
  const { SidecarManager, resolveDesktopUiTarget, resolvePythonSidecarCommand } = loadDesktopTsModule(
    "main/sidecarManager.ts",
  );
  const { DesktopLifecycleController } = loadDesktopTsModule("main/lifecycle.ts");

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_sidecar_live_"));
  try {
    const layout = rc.resolveUserDataLayout(tmpDir, {});
    const pythonPort = await rc.allocateLoopbackPort("127.0.0.1");
    const token = rc.mintLocalSessionToken();

    // Synthetic built Vite dist/ directory
    const fakeViteDist = path.join(tmpDir, "frontend-dist");
    fs.mkdirSync(fakeViteDist, { recursive: true });
    fs.writeFileSync(path.join(fakeViteDist, "index.html"), "<!doctype html><div id='root'></div>", "utf8");

    // Verify dev Vite HMR override works ONLY for loopback in non-packaged builds
    const devTarget = resolveDesktopUiTarget({
      appRoot: DESKTOP_ROOT,
      resourcesPath: path.join(DESKTOP_ROOT, "resources"),
      isPackaged: false,
      frontendUrlOverride: "http://127.0.0.1:5173",
    });
    assert.equal(devTarget.mode, "dev_server");
    assert.equal(devTarget.uiOrigin, "http://127.0.0.1:5173");
    assert.equal(devTarget.frontendDistDir, null);

    assert.throws(
      () =>
        resolveDesktopUiTarget({
          appRoot: DESKTOP_ROOT,
          resourcesPath: path.join(DESKTOP_ROOT, "resources"),
          isPackaged: false,
          frontendUrlOverride: "https://remote.evil.example",
        }),
      /INVALID_FRONTEND_URL/,
    );
    assert.throws(
      () =>
        resolveDesktopUiTarget({
          appRoot: DESKTOP_ROOT,
          resourcesPath: path.join(DESKTOP_ROOT, "resources"),
          isPackaged: true,
          frontendUrlOverride: "http://127.0.0.1:5173",
        }),
      /DEV_FRONTEND_URL_FORBIDDEN_IN_PACKAGED_BUILD/,
    );

    // Lightweight mock Python sidecar HTTP server on 127.0.0.1:<pythonPort>
    const mockPyScript = path.join(tmpDir, "mock_py_sidecar.js");
    fs.writeFileSync(
      mockPyScript,
      `
const http = require("http");
const srv = http.createServer((req, res) => {
  if (req.url === "/healthz") {
    res.writeHead(200, { "content-type": "application/json" });
    return res.end(JSON.stringify({ status: "HEALTHY" }));
  }
  if (req.headers["origin"] !== "app://quantpilot.local") {
    res.writeHead(403); return res.end("origin forbidden");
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

    const mgr = new SidecarManager({
      appRoot: DESKTOP_ROOT,
      resourcesPath: path.join(DESKTOP_ROOT, "resources"),
      isPackaged: false,
      pythonPort,
      localSessionToken: token,
      userDataLayout: layout,
      frontendDistDirOverride: fakeViteDist,
      pythonCommandOverride: { command: process.execPath, args: [mockPyScript], cwd: tmpDir },
      startupTimeoutMs: 10_000,
      healthPollIntervalMs: 50,
    });

    assert.equal(mgr.uiMode, "vite_app_protocol");
    assert.equal(mgr.uiOrigin, "app://quantpilot.local");
    assert.equal(mgr.frontendDistDir, path.resolve(fakeViteDist));

    const resolvedPyCmd = resolvePythonSidecarCommand({
      appRoot: DESKTOP_ROOT,
      resourcesPath: path.join(DESKTOP_ROOT, "resources"),
      isPackaged: false,
      pythonPort,
      userDataDir: layout.root,
    });
    const parentPidIdx = resolvedPyCmd.args.indexOf("--parent-pid");
    assert.ok(parentPidIdx !== -1, "resolvePythonSidecarCommand must pass --parent-pid for zero-orphan watchdog");
    assert.equal(resolvedPyCmd.args[parentPidIdx + 1], String(process.pid));

    const pyEnv = mgr.buildPythonEnv();
    assert.equal(pyEnv.RUNTIME_MODE, "local_research");
    assert.equal(pyEnv.ENABLE_SCHEDULER, "false");
    assert.equal(pyEnv.HOST, "127.0.0.1");
    assert.equal("ELECTRON_RUN_AS_NODE" in pyEnv, false);

    await mgr.startAll();
    assert.equal(mgr.isBackendReady(), true);
    assert.equal(mgr.isUiReady(), true);

    const { pythonPid, nextPid } = mgr.getChildPids();
    assert.ok(isPidAlive(pythonPid));
    assert.equal(nextPid, null, "ADR-01 forbids spawning a Next.js Node subprocess");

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

    // Lifecycle check 2: user confirms quit -> cancels local job, saves workspace state, reaps 0 orphans
    confirmResponse = true;
    const quitOutcome = await lifecycle.handleBeforeQuit({ preventDefault() {} });
    assert.equal(quitOutcome.action, "shutdown_completed");
    assert.equal(quitOutcome.cancelledJobsCount, 1);
    assert.equal(stateSaved, 1);
    assert.equal(quitCalled, 1);
    assert.equal(isPidAlive(pythonPid), false, "Python sidecar PID must be reaped with zero orphans");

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

test("verifyFrontendDistLayout and scanDirectoryForHygiene enforce clean Vite SPA bundle and unsigned build metadata", () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "qp_hygiene_v2_"));
  try {
    const cleanDist = path.join(tmpDir, "frontend-dist");
    fs.mkdirSync(path.join(cleanDist, "assets"), { recursive: true });
    fs.writeFileSync(path.join(cleanDist, "index.html"), "<!doctype html><html></html>", "utf8");
    fs.writeFileSync(path.join(cleanDist, "assets", "index.js"), "export const v = 2;\n", "utf8");

    const okLayout = verifyFrontendDistLayout(cleanDist);
    assert.equal(okLayout.ok, true);
    assert.deepEqual(okLayout.findings, []);

    const cleanScan = scanDirectoryForHygiene(cleanDist);
    assert.equal(cleanScan.findings.length, 0);

    // Planting forbidden Next.js / secret / DB artifacts MUST fail hygiene checks
    fs.mkdirSync(path.join(cleanDist, "node_modules"), { recursive: true });
    fs.mkdirSync(path.join(cleanDist, ".next"), { recursive: true });
    fs.writeFileSync(path.join(cleanDist, "server.js"), "console.log('legacy');", "utf8");
    fs.writeFileSync(path.join(cleanDist, ".env.production"), "LEAK=1\n", "utf8");

    const dirtyLayout = verifyFrontendDistLayout(cleanDist);
    assert.equal(dirtyLayout.ok, false);
    const rules = new Set(dirtyLayout.findings.map((f) => f.rule));
    assert.ok(rules.has("forbidden_frontend_dir:node_modules"));
    assert.ok(rules.has("forbidden_frontend_dir:.next"));
    assert.ok(rules.has("forbidden_next_server_entry"));
    assert.ok(rules.has("env_file"));

    const dirtyScan = scanDirectoryForHygiene(cleanDist);
    assert.ok(dirtyScan.findings.some((f) => f.rule === "env_file"));

    const metaErrors = verifyBuildMetadata(path.join(DESKTOP_ROOT, "build", "build-metadata.json"));
    assert.deepEqual(metaErrors, []);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
