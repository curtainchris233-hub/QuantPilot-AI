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
CF_TOKEN="$CLOUDFLARE_API_TOKEN"
CF_ACCOUNT="$CLOUDFLARE_ACCOUNT_ID"
HEAD_TOKEN="${GH_TOKEN:-}"
unset INTERNAL_SERVICE_SECRET CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID GH_TOKEN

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
  --exclude '.env*' \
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
export NEXT_PUBLIC_BUILD_SHA="${GITHUB_SHA:-${GIT_COMMIT_SHA:-$(git -C "$REPO_ROOT" rev-parse HEAD)}}"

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
VERIFY=("$REPO_ROOT/scripts/verify_release.py" "$NEXT_PUBLIC_BUILD_SHA")
CHECK_MAIN=()
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
  CHECK_MAIN+=(--check-main)
fi
GH_TOKEN="$HEAD_TOKEN" python3 "${VERIFY[@]}" "${CHECK_MAIN[@]}" --wait 45
unset HEAD_TOKEN

export CLOUDFLARE_API_TOKEN="$CF_TOKEN" CLOUDFLARE_ACCOUNT_ID="$CF_ACCOUNT"
WRANGLER=(npm exec --yes --package=wrangler@4.173.1 -- wrangler)
"${WRANGLER[@]}" deploy \
  --secrets-file "$STAGE_DIR/worker-secrets.json" \
  --var "BUILD_SHA:${NEXT_PUBLIC_BUILD_SHA}"

if ! python3 "${VERIFY[@]}" --site "$BASE_URL" --wait 90; then
  echo "::error::Production verification failed. Checking whether this Worker is still current."
  current_build="$(curl -fsS --max-time 15 -D - -o /dev/null "$BASE_URL/" |
    tr -d '\r' | awk 'tolower($1)=="x-quantpilot-build:" {print $2}')"
  if [[ "$current_build" == "$NEXT_PUBLIC_BUILD_SHA" ]]; then
    "${WRANGLER[@]}" rollback --yes
    echo "::warning::Rolled back the Worker only. Verify the Railway version separately."
  else
    echo "::error::Cannot confirm Worker ownership. Inspect both versions before rollback."
  fi
  exit 1
fi
echo "[deploy_cloudflare] Deployment completed successfully."
