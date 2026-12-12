#!/usr/bin/env bash
set -euo pipefail

# QuantPilot AI Cloudflare Workers deployment script (Free-Tier Native Static Assets + Edge Gateway).
# Pre-renders the Next.js 15 routes into `cf-assets/` and deploys the lightweight (~4 KB gzip)
# `cloudflare-edge-worker.mjs` so deployments stay well within Cloudflare Workers Free Tier limits.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="${REPO_ROOT}/frontend"

if [[ -z "${CLOUDFLARE_API_TOKEN:-}" || -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]]; then
  echo "[deploy_cloudflare] Missing CLOUDFLARE_API_TOKEN or CLOUDFLARE_ACCOUNT_ID." >&2
  exit 1
fi

STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/qp-cf-stage.XXXXXX")"
SERVER_PID=""
cleanup() {
  if [[ -n "${SERVER_PID}" ]]; then
    kill "${SERVER_PID}" 2>/dev/null || true
  fi
  rm -rf "${STAGE_DIR}"
}
trap cleanup EXIT

echo "[deploy_cloudflare] Staging frontend into ${STAGE_DIR} ..."
rsync -a \
  --exclude 'node_modules' \
  --exclude '.next' \
  --exclude '.open-next' \
  --exclude 'cf-assets' \
  --exclude 'playwright-report' \
  --exclude 'test-results' \
  "${FRONTEND_DIR}/" "${STAGE_DIR}/"

cd "${STAGE_DIR}"
echo "[deploy_cloudflare] Installing frontend dependencies..."
npm ci --prefer-offline --no-audit --no-fund

# SET-04：把实际提交写入前端构建，供设置页与后端 /healthz 对照。
export NEXT_PUBLIC_BUILD_SHA="${GITHUB_SHA:-${GIT_COMMIT_SHA:-local}}"

echo "[deploy_cloudflare] Building Next.js production bundle (NEXT_PUBLIC_BUILD_SHA=${NEXT_PUBLIC_BUILD_SHA})..."
NEXT_PUBLIC_RUNTIME_MODE=cloud RUNTIME_MODE=cloud npm run build

echo "[deploy_cloudflare] Pre-rendering static HTML routes into cf-assets/ ..."
mkdir -p cf-assets/_next/static
cp -R .next/static/* cf-assets/_next/static/
cp -R public/* cf-assets/

NEXT_PUBLIC_RUNTIME_MODE=cloud RUNTIME_MODE=cloud PORT=3099 HOSTNAME=127.0.0.1 \
  npx next start -H 127.0.0.1 -p 3099 >/tmp/qp-cf-prerender.log 2>&1 &
SERVER_PID=$!

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:3099/ >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

ROUTES=("/" "/screener" "/trend" "/predictions" "/strategy" "/signals" "/trading" "/settings" "/research" "/login" "/privacy" "/terms" "/stock/NVDA")
for route in "${ROUTES[@]}"; do
  if [[ "${route}" == "/" ]]; then
    dest="cf-assets/index.html"
  else
    mkdir -p "cf-assets${route}"
    dest="cf-assets${route}/index.html"
  fi
  curl -fsS --max-time 20 "http://127.0.0.1:3099${route}" -o "${dest}"
done

kill "${SERVER_PID}" 2>/dev/null || true
SERVER_PID=""

echo "[deploy_cloudflare] Deploying lightweight Edge Gateway Worker via Wrangler..."
npx --yes wrangler@latest deploy --var "BUILD_SHA:${NEXT_PUBLIC_BUILD_SHA}"

PUBLIC_URL="${CLOUDFLARE_PUBLIC_URL:-${PUBLIC_BASE_URL:-}}"
if [[ -n "${PUBLIC_URL}" ]]; then
  BASE_URL="${PUBLIC_URL%/}"
  echo "[deploy_cloudflare] Probing ${BASE_URL}/login and /api/qp/workbench/bootstrap ..."
  if ! curl -fsS --max-time 15 "${BASE_URL}/login" >/dev/null \
    || ! curl -fsS --max-time 15 "${BASE_URL}/api/qp/workbench/bootstrap" >/dev/null; then
    echo "[deploy_cloudflare] Smoke probe failed! Rolling back Worker deployment..." >&2
    npx --yes wrangler@latest rollback --yes || true
    exit 1
  fi
fi

echo "[deploy_cloudflare] Deployment completed successfully."
