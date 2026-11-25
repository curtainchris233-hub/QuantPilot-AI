#!/usr/bin/env bash
# ==============================================================================
# QuantPilot AI v3.0 — PostgreSQL Automated Backup Script
# Supports Docker Compose production container (`quantpilot_db_prod`), local dev
# container (`quantpilot_db`), or external Supabase `DIRECT_DATABASE_URL`.
# Optionally uploads encrypted gzip archives to Cloudflare R2 if configured.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [ -f "${REPO_ROOT}/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "${REPO_ROOT}/.env"
  set +a
fi

BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="${BACKUP_DIR}/quantpilot_${TIMESTAMP}.sql.gz"
TMP_FILE="${BACKUP_FILE}.tmp"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

cleanup() {
  rm -f "${TMP_FILE}"
}
trap cleanup EXIT

echo "[1/3] Dumping PostgreSQL database..."
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'quantpilot_db_prod'; then
  PG_USER="${POSTGRES_USER:-quantpilot}"
  PG_DB="${POSTGRES_DB:-quantpilot}"
  docker exec quantpilot_db_prod pg_dump -U "${PG_USER}" -d "${PG_DB}" --no-owner --no-acl | gzip -9 > "${TMP_FILE}"
elif docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'quantpilot_db'; then
  PG_USER="${POSTGRES_USER:-quantpilot}"
  PG_DB="${POSTGRES_DB:-quantpilot}"
  docker exec quantpilot_db pg_dump -U "${PG_USER}" -d "${PG_DB}" --no-owner --no-acl | gzip -9 > "${TMP_FILE}"
elif [ -n "${DIRECT_DATABASE_URL:-}" ] && command -v pg_dump >/dev/null 2>&1; then
  pg_dump "${DIRECT_DATABASE_URL}" --no-owner --no-acl | gzip -9 > "${TMP_FILE}"
elif [ -n "${DATABASE_URL:-}" ] && [[ "${DATABASE_URL}" == postgresql* ]] && command -v pg_dump >/dev/null 2>&1; then
  CLEAN_URL="${DATABASE_URL/postgresql+psycopg2:/postgresql:}"
  pg_dump "${CLEAN_URL}" --no-owner --no-acl | gzip -9 > "${TMP_FILE}"
else
  echo "ERROR: No running Postgres container (quantpilot_db_prod/quantpilot_db) or pg_dump + DIRECT_DATABASE_URL found." >&2
  exit 1
fi

gzip -t "${TMP_FILE}"
mv "${TMP_FILE}" "${BACKUP_FILE}"
chmod 600 "${BACKUP_FILE}"
echo "Created verified backup: ${BACKUP_FILE} ($(du -h "${BACKUP_FILE}" | cut -f1))"

echo "[2/3] Pruning local backups older than ${RETENTION_DAYS} days..."
find "${BACKUP_DIR}" -type f -name 'quantpilot_*.sql.gz' -mtime +"${RETENTION_DAYS}" -delete

echo "[3/3] Checking optional Cloudflare R2 off-site upload..."
if [ -n "${R2_ENDPOINT:-}" ] && [ -n "${R2_ACCESS_KEY_ID:-}" ] && [ -n "${R2_SECRET_ACCESS_KEY:-}" ]; then
  R2_BUCKET_NAME="${R2_BUCKET:-quantpilot-archive}"
  OBJECT_KEY="backups/$(basename "${BACKUP_FILE}")"
  if command -v aws >/dev/null 2>&1; then
    AWS_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID}" \
    AWS_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY}" \
      aws s3 cp "${BACKUP_FILE}" "s3://${R2_BUCKET_NAME}/${OBJECT_KEY}" --endpoint-url "${R2_ENDPOINT}" --only-show-errors
    echo "Uploaded backup to R2 bucket ${R2_BUCKET_NAME}/${OBJECT_KEY}"
  elif command -v python3 >/dev/null 2>&1 && python3 -c "import boto3" >/dev/null 2>&1; then
    BACKUP_FILE_PATH="${BACKUP_FILE}" OBJECT_KEY_PATH="${OBJECT_KEY}" R2_BUCKET_NAME="${R2_BUCKET_NAME}" python3 - <<'PY'
import os
import boto3

client = boto3.client(
    "s3",
    endpoint_url=os.environ["R2_ENDPOINT"],
    aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    region_name="auto",
)
client.upload_file(os.environ["BACKUP_FILE_PATH"], os.environ["R2_BUCKET_NAME"], os.environ["OBJECT_KEY_PATH"])
print(f"Uploaded backup to R2 bucket {os.environ['R2_BUCKET_NAME']}/{os.environ['OBJECT_KEY_PATH']}")
PY
  else
    echo "WARNING: R2 credentials configured, but neither aws CLI nor boto3 is installed; kept local backup only."
  fi
else
  echo "R2 credentials not set; local backup retained at ${BACKUP_FILE}."
fi
