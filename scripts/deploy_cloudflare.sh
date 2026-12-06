#!/usr/bin/env bash
set -euo pipefail

# QuantPilot AI Cloudflare Workers deployment script (Scheme A).
# Builds inside an isolated staging directory so repository package.json /
# package-lock.json and offline tsc remain untouched.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="${REPO_ROOT}/frontend"

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" || -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]]; then
  echo "[deploy_cloudflare] Missing CLOUDFLARE_API_TOKEN or CLOUDFLARE_ACCOUNT_ID." >&2
  exit 1
fi

STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/qp-cf-stage.XXXXXX")"
cleanup() {
  rm -rf "${STAGE_DIR}"
}
trap cleanup EXIT

echo "[deploy_cloudflare] Staging frontend into ${STAGE_DIR} ..."
rsync -a \
  --exclude 'node_modules' \
  --exclude '.next' \
  --exclude '.open-next' \
  --exclude 'playwright-report' \
  --exclude 'test-results' \
  "${FRONTEND_DIR}/" "${STAGE_DIR}/"

cat > "${STAGE_DIR}/open-next.config.ts" <<'EOF'
import { defineCloudflareConfig } from "@opennextjs/cloudflare";

export default defineCloudflareConfig({});
EOF

cd "${STAGE_DIR}"
echo "[deploy_cloudflare] Installing frontend dependencies..."
npm ci --prefer-offline --no-audit --no-fund

echo "[deploy_cloudflare] Building OpenNext Cloudflare Worker bundle..."
npx --yes @opennextjs/cloudflare@latest build

echo "[deploy_cloudflare] Deploying Worker via Wrangler..."
npx --yes wrangler@latest deploy

if [[ -n "${CLOUDFLARE_PUBLIC_URL:-}" ]]; then
  BASE_URL="${CLOUDFLARE_PUBLIC_URL%/}"
  echo "[deploy_cloudflare] Probing ${BASE_URL}/login and /api/workbench/bootstrap ..."
  if ! curl -fsS --max-time 15 "${BASE_URL}/login" >/dev/null \
    || ! curl -fsS --max-time 15 "${BASE_URL}/api/workbench/bootstrap" >/dev/null; then
    echo "[deploy_cloudflare] Smoke probe failed! Rolling back Worker deployment..." >&2
    npx --yes wrangler@latest rollback --yes || true
    exit 1
  fi
fi

echo "[deploy_cloudflare] Deployment completed successfully."
