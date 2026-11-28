#!/usr/bin/env node
/**
 * Verifies desktop build/staged directories contain zero `.env`, database, key, `.agents`,
 * or embedded secret artifacts, and validates unsigned INTERNAL_TEST_BUILD metadata.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, "..");

const FORBIDDEN_DIRS = new Set([".agents"]);
const TEXT_SCAN_EXTS = new Set([".json", ".yml", ".yaml", ".js", ".cjs", ".mjs", ".ts", ".txt", ".cfg", ".ini"]);

const SECRET_PATTERNS = [
  { name: "llm_key", rx: /(?<![A-Za-z0-9_-])sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{20,}/ },
  { name: "github_token", rx: /(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{20,}/ },
  { name: "resend_key", rx: /(?<![A-Za-z0-9_])re_[A-Za-z0-9_]{20,}/ },
  { name: "slack_token", rx: /(?<![A-Za-z0-9_])xox[baprs]-[0-9A-Za-z-]{10,}/ },
  {
    name: "discord_webhook",
    rx: /https?:\/\/(?:ptb\.|canary\.)?discord(?:app)?\.com\/api\/webhooks\/[0-9]{15,25}\/[A-Za-z0-9_-]{20,}/,
  },
];

const PLACEHOLDERS = ["your_", "your-", "example", "placeholder", "dummy", "fake", "mock", "xxxx", "<", ">"];

function isPlaceholder(hit) {
  const lower = hit.toLowerCase();
  return PLACEHOLDERS.some((p) => lower.includes(p));
}

function isForbiddenFileName(name) {
  const lower = name.toLowerCase();
  if (lower === ".env" || (lower.startsWith(".env.") && lower !== ".env.example")) return "env_file";
  if (
    lower.endsWith(".db") ||
    lower.endsWith(".db-wal") ||
    lower.endsWith(".db-shm") ||
    lower.endsWith(".sqlite") ||
    lower.endsWith(".sqlite3")
  ) {
    return "database_artifact";
  }
  if (lower === "vault.key" || lower.endsWith(".pem") || lower.endsWith(".key")) return "key_material";
  return null;
}

export function scanDirectoryForHygiene(targetDir) {
  const findings = [];
  if (!fs.existsSync(targetDir)) {
    return { scannedFiles: 0, findings };
  }
  let scannedFiles = 0;

  function walk(dir) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const fullPath = path.join(dir, entry.name);
      const relPath = path.relative(targetDir, fullPath).replace(/\\/g, "/");
      if (entry.isDirectory()) {
        if (FORBIDDEN_DIRS.has(entry.name.toLowerCase())) {
          findings.push({ path: relPath, rule: "forbidden_directory" });
          continue;
        }
        if (entry.name === "node_modules") {
          continue;
        }
        walk(fullPath);
        continue;
      }
      if (!entry.isFile()) continue;
      scannedFiles += 1;
      const isPublicCertifiBundle =
        entry.name.toLowerCase() === "cacert.pem" && relPath.toLowerCase().includes("certifi/");
      const forbiddenRule = isPublicCertifiBundle ? null : isForbiddenFileName(entry.name);
      if (forbiddenRule) {
        findings.push({ path: relPath, rule: forbiddenRule });
        continue;
      }
      const ext = path.extname(entry.name).toLowerCase();
      if (TEXT_SCAN_EXTS.has(ext)) {
        const stat = fs.statSync(fullPath);
        if (stat.size <= 2 * 1024 * 1024) {
          const text = fs.readFileSync(fullPath, "utf8");
          for (const pat of SECRET_PATTERNS) {
            const match = pat.rx.exec(text);
            if (match && !isPlaceholder(match[0])) {
              findings.push({ path: relPath, rule: pat.name });
            }
          }
        }
      }
    }
  }

  walk(targetDir);
  return { scannedFiles, findings };
}

export function verifyBuildMetadata(metadataPath) {
  if (!fs.existsSync(metadataPath)) {
    return [`Missing build metadata file: ${metadataPath}`];
  }
  const meta = JSON.parse(fs.readFileSync(metadataPath, "utf8"));
  const errors = [];
  if (meta.signed !== true || meta.notarized !== true) {
    if (meta.build_channel !== "INTERNAL_TEST_BUILD") {
      errors.push(`Unsigned build must set build_channel='INTERNAL_TEST_BUILD', got '${meta.build_channel}'`);
    }
    if (meta.auto_update_enabled !== false) {
      errors.push(`Unsigned build must set auto_update_enabled=false, got '${meta.auto_update_enabled}'`);
    }
  }
  return errors;
}

function parseArgs(argv) {
  const targets = [];
  let metadataPath = path.join(DESKTOP_ROOT, "build", "build-metadata.json");
  let help = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--help" || arg === "-h") {
      help = true;
    } else if (arg === "--target" && argv[i + 1]) {
      targets.push(path.resolve(argv[++i]));
    } else if (arg === "--metadata" && argv[i + 1]) {
      metadataPath = path.resolve(argv[++i]);
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }
  if (targets.length === 0) {
    targets.push(
      path.join(DESKTOP_ROOT, "resources"),
      path.join(DESKTOP_ROOT, "build"),
      path.join(DESKTOP_ROOT, "dist"),
    );
  }
  return { targets, metadataPath, help };
}

function main() {
  const { targets, metadataPath, help } = parseArgs(process.argv.slice(2));
  if (help) {
    console.log("Usage: node desktop/scripts/verify_bundle_hygiene.mjs [--target <dir>] [--metadata <path>]");
    return;
  }

  const allFindings = [];
  let totalScanned = 0;
  for (const dir of targets) {
    const res = scanDirectoryForHygiene(dir);
    totalScanned += res.scannedFiles;
    for (const f of res.findings) {
      allFindings.push({ target: dir, ...f });
    }
  }
  const metaErrors = verifyBuildMetadata(metadataPath);
  const ok = allFindings.length === 0 && metaErrors.length === 0;
  const report = {
    ok,
    scanned_files: totalScanned,
    findings: allFindings,
    metadata_errors: metaErrors,
  };
  console.log(JSON.stringify(report, null, 2));
  if (!ok) {
    process.exit(1);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  try {
    main();
  } catch (err) {
    console.error(`ERROR: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
}
