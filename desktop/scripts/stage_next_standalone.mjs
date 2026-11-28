#!/usr/bin/env node
/**
 * Stages the Next.js 15 `output: "standalone"` bundle together with `frontend/public`
 * and `frontend/.next/static` into `desktop/resources/next-standalone/` for Electron packaging.
 *
 * Explicitly strips `.env*`, SQLite `.db*`, `vault.key`, `.pem`/`.key`, and `.agents/` files
 * so zero runtime secrets or database artifacts can ever enter the packaged desktop installer.
 */

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_ROOT, "..");

const FORBIDDEN_DIR_NAMES = new Set([".agents", ".git", "__pycache__"]);

function isForbiddenArtifact(entryName) {
  const lower = entryName.toLowerCase();
  if (FORBIDDEN_DIR_NAMES.has(lower)) return true;
  if (lower === ".env" || (lower.startsWith(".env.") && lower !== ".env.example")) return true;
  if (
    lower.endsWith(".db") ||
    lower.endsWith(".db-wal") ||
    lower.endsWith(".db-shm") ||
    lower.endsWith(".sqlite") ||
    lower.endsWith(".sqlite3")
  ) {
    return true;
  }
  if (lower === "vault.key" || lower.endsWith(".pem") || lower.endsWith(".key")) return true;
  return false;
}

function parseArgs(argv) {
  const opts = {
    frontendDir: path.join(REPO_ROOT, "frontend"),
    outputDir: path.join(DESKTOP_ROOT, "resources", "next-standalone"),
    dryRun: false,
    help: false,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--help" || arg === "-h") {
      opts.help = true;
    } else if (arg === "--dry-run") {
      opts.dryRun = true;
    } else if (arg === "--frontend-dir" && argv[i + 1]) {
      opts.frontendDir = path.resolve(argv[++i]);
    } else if (arg === "--output-dir" && argv[i + 1]) {
      opts.outputDir = path.resolve(argv[++i]);
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }
  return opts;
}

function copyFilteredTree(srcDir, dstDir, stats) {
  if (!fs.existsSync(srcDir)) return;
  fs.mkdirSync(dstDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    if (isForbiddenArtifact(entry.name)) {
      stats.excluded.push(path.join(srcDir, entry.name));
      continue;
    }
    const srcPath = path.join(srcDir, entry.name);
    const dstPath = path.join(dstDir, entry.name);
    if (entry.isSymbolicLink()) {
      const linkTarget = fs.readlinkSync(srcPath);
      if (fs.existsSync(dstPath)) {
        fs.rmSync(dstPath, { recursive: true, force: true });
      }
      fs.symlinkSync(linkTarget, dstPath);
      stats.files += 1;
    } else if (entry.isDirectory()) {
      copyFilteredTree(srcPath, dstPath, stats);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, dstPath);
      stats.files += 1;
    }
  }
}

function sha256File(filePath) {
  const hash = crypto.createHash("sha256");
  hash.update(fs.readFileSync(filePath));
  return hash.digest("hex");
}

function resolveStandaloneServerSubdir(standaloneDir) {
  if (fs.existsSync(path.join(standaloneDir, "server.js"))) {
    return "";
  }
  if (fs.existsSync(path.join(standaloneDir, "frontend", "server.js"))) {
    return "frontend";
  }
  return null;
}

export function stageNextStandalone(opts) {
  const standaloneSrc = path.join(opts.frontendDir, ".next", "standalone");
  const staticSrc = path.join(opts.frontendDir, ".next", "static");
  const publicSrc = path.join(opts.frontendDir, "public");

  if (!fs.existsSync(standaloneSrc) || !fs.statSync(standaloneSrc).isDirectory()) {
    throw new Error(
      `Missing Next.js standalone build directory at '${standaloneSrc}'. Run 'npm run build' in frontend/ first.`,
    );
  }
  const serverSubdir = resolveStandaloneServerSubdir(standaloneSrc);
  if (serverSubdir === null) {
    throw new Error(`Missing server.js inside Next.js standalone output '${standaloneSrc}'.`);
  }
  if (!fs.existsSync(staticSrc) || !fs.statSync(staticSrc).isDirectory()) {
    throw new Error(`Missing frontend/.next/static at '${staticSrc}'.`);
  }
  if (!fs.existsSync(publicSrc) || !fs.statSync(publicSrc).isDirectory()) {
    throw new Error(`Missing frontend/public at '${publicSrc}'.`);
  }

  const targetAppDir = serverSubdir ? path.join(opts.outputDir, serverSubdir) : opts.outputDir;
  const plan = {
    dry_run: Boolean(opts.dryRun),
    standalone_src: standaloneSrc,
    public_src: publicSrc,
    static_src: staticSrc,
    output_dir: opts.outputDir,
    server_entry: path.join(targetAppDir, "server.js"),
    public_dst: path.join(targetAppDir, "public"),
    static_dst: path.join(targetAppDir, ".next", "static"),
  };

  if (opts.dryRun) {
    return plan;
  }

  fs.rmSync(opts.outputDir, { recursive: true, force: true });
  fs.mkdirSync(opts.outputDir, { recursive: true });

  const stats = { files: 0, excluded: [] };
  copyFilteredTree(standaloneSrc, opts.outputDir, stats);
  copyFilteredTree(publicSrc, plan.public_dst, stats);
  copyFilteredTree(staticSrc, plan.static_dst, stats);

  if (!fs.existsSync(plan.server_entry)) {
    throw new Error(`Staged server.js missing at '${plan.server_entry}'`);
  }
  if (!fs.existsSync(plan.public_dst)) {
    throw new Error(`Staged public directory missing at '${plan.public_dst}'`);
  }
  if (!fs.existsSync(plan.static_dst)) {
    throw new Error(`Staged .next/static directory missing at '${plan.static_dst}'`);
  }

  const manifest = {
    staged_at_utc: new Date().toISOString(),
    server_relative_path: path.relative(opts.outputDir, plan.server_entry).replace(/\\/g, "/"),
    server_sha256: sha256File(plan.server_entry),
    has_public: true,
    has_static: true,
    staged_file_count: stats.files,
    excluded_artifact_count: stats.excluded.length,
  };
  fs.writeFileSync(
    path.join(opts.outputDir, "staging-manifest.json"),
    JSON.stringify(manifest, null, 2),
    "utf8",
  );
  return { ...plan, manifest };
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help) {
    console.log(
      [
        "Usage: node desktop/scripts/stage_next_standalone.mjs [options]",
        "",
        "Copies frontend/.next/standalone, frontend/public, and frontend/.next/static",
        "into desktop/resources/next-standalone while excluding secrets and DB files.",
        "",
        "Options:",
        "  --frontend-dir <path>  Path to frontend directory (default: ../frontend)",
        "  --output-dir <path>    Destination staging dir (default: desktop/resources/next-standalone)",
        "  --dry-run              Validate inputs and print staging plan without copying",
        "  --help                 Show this help message",
      ].join("\n"),
    );
    return;
  }
  const result = stageNextStandalone(opts);
  console.log(JSON.stringify(result, null, 2));
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  try {
    main();
  } catch (err) {
    console.error(`ERROR: ${err instanceof Error ? err.message : String(err)}`);
    process.exit(1);
  }
}
