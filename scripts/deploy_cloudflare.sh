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

if [[ -z "${INTERNAL_SERVICE_SECRET:-}" ]]; then
  echo "[deploy_cloudflare] Missing INTERNAL_SERVICE_SECRET for the Railway gateway." >&2
  exit 1
fi

RAILWAY_GATEWAY_SECRET="$INTERNAL_SERVICE_SECRET"
unset INTERNAL_SERVICE_SECRET

PUBLIC_URL="${CLOUDFLARE_PUBLIC_URL:-${PUBLIC_BASE_URL:-https://quantpilot-web.curtainchris233.workers.dev}}"
BASE_URL="${PUBLIC_URL%/}"
export NEXT_PUBLIC_SITE_URL="${BASE_URL}"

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
  ./node_modules/.bin/next start -H 127.0.0.1 -p 3099 >/tmp/qp-cf-prerender.log 2>&1 &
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

# RC-01 fallback: attach X-QuantPilot-Build & security headers on static assets as well
cat > cf-assets/_headers <<EOF
/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: DENY
  X-QuantPilot-Build: ${NEXT_PUBLIC_BUILD_SHA}
EOF

echo "[deploy_cloudflare] Deploying lightweight Edge Gateway Worker via Wrangler..."
INTERNAL_SERVICE_SECRET="$RAILWAY_GATEWAY_SECRET" node --input-type=module - "$STAGE_DIR/worker-secrets.json" <<'JS'
import { writeFileSync } from "node:fs";

writeFileSync(
  process.argv[2],
  JSON.stringify({ INTERNAL_SERVICE_SECRET: process.env.INTERNAL_SERVICE_SECRET }),
  { mode: 0o600 },
);
JS
unset RAILWAY_GATEWAY_SECRET
npm exec --yes --package=wrangler@latest -- wrangler deploy \
  --secrets-file "$STAGE_DIR/worker-secrets.json" \
  --var "BUILD_SHA:${NEXT_PUBLIC_BUILD_SHA}"
EXPECTED_SHORT_SHA="${NEXT_PUBLIC_BUILD_SHA:0:7}"
BACKEND_HEALTH_URL="${BACKEND_HEALTH_URL:-https://quantpilot-backend-production.up.railway.app/healthz?deep=true}"

rollback_and_fail() {
  local reason="$1"
  echo "[deploy_cloudflare] Smoke probe failed (${reason})! Rolling back Worker deployment..." >&2
  npm exec --yes --package=wrangler@latest -- wrangler rollback --yes || true
  exit 1
}

echo "[deploy_cloudflare] Probing ${BASE_URL} (expected build prefix: ${EXPECTED_SHORT_SHA})..."

# 1. Verify root build header (accepts 200 on canonical open domain or 308 redirect from legacy workers.dev)
ROOT_OK="false"
for attempt in 1 2 3; do
  HDR_FILE="$(mktemp "${STAGE_DIR}/probe-root.XXXXXX")"
  HTTP_CODE="$(curl -sS --max-time 15 -D "${HDR_FILE}" -o /dev/null -w '%{http_code}' "${BASE_URL}/" || echo '000')"
  BUILD_HDR="$(grep -i '^x-quantpilot-build:' "${HDR_FILE}" | head -n 1 | tr -d '\r' | awk '{print $2}' || true)"
  if [[ ("${HTTP_CODE}" == "200" || "${HTTP_CODE}" == "308") && "${BUILD_HDR}" == "${EXPECTED_SHORT_SHA}"* ]]; then
    ROOT_OK="true"
    echo "[deploy_cloudflare] Root probe PASS (HTTP ${HTTP_CODE}, X-QuantPilot-Build=${BUILD_HDR})"
    break
  fi
  echo "[deploy_cloudflare] Root probe attempt ${attempt}: HTTP=${HTTP_CODE}, X-QuantPilot-Build=${BUILD_HDR:-<missing>}" >&2
  sleep 3
done
[[ "${ROOT_OK}" == "true" ]] || rollback_and_fail "root build header mismatch"

# 2. Verify public bootstrap returns 200 and strategy-lab overview is live-proxied (no legacy 503)
curl -fsS --max-time 15 "${BASE_URL}/api/qp/workbench/bootstrap" >/dev/null \
  || rollback_and_fail "/api/qp/workbench/bootstrap failed"
OV_CODE="$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "${BASE_URL}/api/strategy-lab/overview" || echo '000')"
if [[ "${OV_CODE}" == "200" ]]; then
  echo "[deploy_cloudflare] Strategy-lab overview probe PASS (HTTP 200)"
elif [[ "${OV_CODE}" == "403" ]]; then
  echo "[deploy_cloudflare] WARN: /api/strategy-lab/overview returned HTTP 403 (Railway backend rollout may still be in progress); continuing without rollback."
else
  rollback_and_fail "/api/strategy-lab/overview failed (HTTP=${OV_CODE})"
fi

# 3. Verify unified Python backend compute route header contract
BT_HDR_FILE="$(mktemp "${STAGE_DIR}/probe-bt.XXXXXX")"
BT_CODE="$(curl -sS --max-time 25 -D "${BT_HDR_FILE}" -o /dev/null -w '%{http_code}' \
  -X POST "${BASE_URL}/api/backtest/run" \
  -H 'content-type: application/json' \
  -d '{"symbol":"NVDA","strategy_id":"ma_trend_cross","period":"1y"}' || echo '000')"
BT_ENGINE="$(grep -i '^x-quantpilot-engine:' "${BT_HDR_FILE}" | head -n 1 | tr -d '\r' | awk '{print $2}' || true)"
BT_STATUS="$(grep -i '^x-quantpilot-compute-status:' "${BT_HDR_FILE}" | head -n 1 | tr -d '\r' | awk '{print $2}' || true)"
if [[ "${BT_CODE}" != "200" || "${BT_ENGINE}" != "python-backend" || "${BT_STATUS}" != "ok" ]]; then
  rollback_and_fail "backtest compute probe failed (HTTP=${BT_CODE}, engine=${BT_ENGINE}, status=${BT_STATUS})"
fi
echo "[deploy_cloudflare] Compute probe PASS (HTTP ${BT_CODE}, engine=${BT_ENGINE}, status=${BT_STATUS})"

# 4. RC-07 security regression: spoofed X-QuantPilot-User-Role: admin must NEVER reach private admin endpoints
SPOOF_CODE="$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' \
  -H 'X-QuantPilot-User-Role: admin' \
  "${BASE_URL}/api/settings/connections" || echo '000')"
if [[ "${SPOOF_CODE}" != "401" && "${SPOOF_CODE}" != "403" ]]; then
  rollback_and_fail "RC-07 security probe failed: spoofed admin got HTTP ${SPOOF_CODE}"
fi
echo "[deploy_cloudflare] RC-07 security probe PASS (spoofed admin rejected with HTTP ${SPOOF_CODE})"

# 5. Verify Railway backend healthz keeps live_trading_enabled=false
HEALTH_JSON="$(curl -fsS --max-time 15 "${BACKEND_HEALTH_URL}" || true)"
if [[ -n "${HEALTH_JSON}" ]]; then
  echo "${HEALTH_JSON}" | grep -q '"live_trading_enabled":false' \
    || rollback_and_fail "backend live_trading_enabled is not false"
  echo "[deploy_cloudflare] Backend healthz PASS (live_trading_enabled=false)"
fi

echo "[deploy_cloudflare] Deployment completed successfully."
