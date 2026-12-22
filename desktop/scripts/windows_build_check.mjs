#!/usr/bin/env node
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

const scriptPath = fileURLToPath(import.meta.url);
const sizes = [16, 24, 32, 48, 64, 128, 256];

export function checkWindowsIcon(ico) {
  const directoryEnd = 6 + 16 * sizes.length;
  assert.ok(Buffer.isBuffer(ico) && ico.length >= directoryEnd, "Truncated build/icon.ico");
  assert.ok(ico.readUInt16LE(0) === 0 && ico.readUInt16LE(2) === 1, "Invalid ICO header");
  assert.equal(ico.readUInt16LE(4), sizes.length, "Expected seven ICO frames");

  for (const [index, size] of sizes.entries()) {
    const entry = 6 + 16 * index;
    const label = `build/icon.ico frame ${size}x${size}`;
    assert.equal(ico[entry] || 256, size, `${label}: invalid directory width`);
    assert.equal(ico[entry + 1] || 256, size, `${label}: invalid directory height`);
    assert.equal(ico[entry + 3], 0, `${label}: invalid reserved byte`);
    const length = ico.readUInt32LE(entry + 8);
    const offset = ico.readUInt32LE(entry + 12);
    assert.ok(offset >= directoryEnd && length >= 45 && offset + length <= ico.length, `${label}: invalid bounds`);
    const png = ico.subarray(offset, offset + length);
    assert.equal(png.toString("hex", 0, 8), "89504e470d0a1a0a", `${label}: invalid PNG signature`);
    assert.ok(png.readUInt32BE(8) === 13 && png.toString("latin1", 12, 16) === "IHDR", `${label}: invalid IHDR`);
    assert.equal(png.readUInt32BE(16), size, `${label}: invalid PNG width`);
    assert.equal(png.readUInt32BE(20), size, `${label}: invalid PNG height`);
    assert.equal(png.toString("hex", length - 12), "0000000049454e44ae426082", `${label}: missing IEND`);
  }
}

// Read only direct scalar fields in the builder's two-space block mappings.
// A comment, another platform or a nested target cannot satisfy a missing lock.
export function checkWindowsBuilder(yaml) {
  const fields = new Map();
  let section;
  for (const raw of yaml.split(/\r?\n/)) {
    const line = raw.replace(/(?:^|\s)#.*$/, "").trimEnd();
    if (!line) continue;
    if (!/^\s/.test(line)) section = /^(\w+):$/.exec(line)?.[1];
    const field = /^  (\w+):(?: +(.+))?$/.exec(line);
    if (!section || !field) continue;
    const name = `${section}.${field[1]}`;
    assert.ok(!fields.has(name), `Duplicate builder field ${name}`);
    fields.set(name, field[2]);
  }
  for (const [name, value] of Object.entries({
    "win.icon": "build/icon.ico",
    "win.signAndEditExecutable": "true",
    "win.signExecutable": "false",
    "win.verifyUpdateCodeSignature": "true",
    "extraMetadata.build_channel": "INTERNAL_TEST_BUILD",
    "extraMetadata.build_channel_label": "内部测试包",
    "extraMetadata.auto_update_enabled": "false",
    "nsis.deleteAppDataOnUninstall": "false",
  })) {
    assert.equal(fields.get(name), value, `Set ${name} to ${value} in build/electron-builder.yml`);
  }
  assert.match(fields.get("win.artifactName") ?? "", /-INTERNAL_TEST_BUILD\.\$\{ext\}"?$/,
    "win.artifactName must end with -INTERNAL_TEST_BUILD.${ext}");
}

export function checkSidecarStage(pkg) {
  const command = pkg?.scripts?.["stage:sidecar"];
  assert.ok(typeof command === "string" && command.trim(), "Missing stage:sidecar script");
  assert.doesNotMatch(command, /\bsh(?:\.exe)?["']?\s+-c\b/i, "stage:sidecar must run without sh -c on Windows");
}

export function checkWindowsExe(filename, size, siblings) {
  assert.ok(/\.exe$/i.test(filename) && size > 0, "Expected a non-empty .exe file");
  for (const name of siblings) {
    assert.doesNotMatch(name, /^(?:\.env(?:\..*)?|vault\.key)$|\.db(?:-wal|-shm)?$/i, "Private file beside .exe");
  }
}

function main() {
  const { values } = parseArgs({ options: { "check-exe": { type: "string" } } });
  const root = path.resolve(path.dirname(scriptPath), "..");
  checkWindowsIcon(fs.readFileSync(path.join(root, "build", "icon.ico")));
  checkWindowsBuilder(fs.readFileSync(path.join(root, "build", "electron-builder.yml"), "utf8"));
  checkSidecarStage(JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8")));
  if (values["check-exe"] !== undefined) {
    const exe = path.resolve(values["check-exe"]);
    const stat = fs.statSync(exe);
    assert.ok(stat.isFile(), "--check-exe must point to a file");
    checkWindowsExe(path.basename(exe), stat.size, fs.readdirSync(path.dirname(exe)));
  }
  console.log("Windows build checks passed");
}

if (process.argv[1] && path.relative(scriptPath, process.argv[1]) === "") {
  main();
}
