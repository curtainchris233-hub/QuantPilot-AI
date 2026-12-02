#!/usr/bin/env bash
# ==============================================================================
# QuantPilot AI — PostgreSQL Automated Backup Script (Hardened)
# - Safe .env reader (never executes shell commands inside .env)
# - Passes Postgres credentials via PG* environment variables (never CLI args)
# - Supports Docker Compose containers (`quantpilot_db_prod` / `quantpilot_db`)
#   or external Supabase `DIRECT_DATABASE_URL` / `DATABASE_URL`
# - Supports optional age or AES-256-CBC (PBKDF2) encryption before R2 upload
# ==============================================================================
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

load_env_file() {
  local env_file="$1"
  [ -f "${env_file}" ] || return 0
  while IFS= read -r raw_line || [ -n "${raw_line}" ]; do
    raw_line="${raw_line%$'\r'}"
    [[ "${raw_line}" =~ ^[[:space:]]*(#|$) ]] && continue
    raw_line="${raw_line#export }"
    if [[ "${raw_line}" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      local key="${BASH_REMATCH[1]}"
      local val="${BASH_REMATCH[2]}"
      if [[ "${val}" =~ ^\"(.*)\"$ ]] || [[ "${val}" =~ ^\'(.*)\'$ ]]; then
        val="${BASH_REMATCH[1]}"
      fi
      if [ -z "${!key+x}" ]; then
        export "${key}=${val}"
      fi
    fi
  done < "${env_file}"
}

load_env_file "${REPO_ROOT}/.env"

BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="${BACKUP_DIR}/quantpilot_${TIMESTAMP}.sql.gz"
TMP_FILE="${BACKUP_FILE}.tmp"
ENCRYPTED_TMP=""

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

cleanup() {
  rm -f "${TMP_FILE}"
  if [ -n "${ENCRYPTED_TMP}" ]; then
    rm -f "${ENCRYPTED_TMP}"
  fi
}
trap cleanup EXIT

dump_via_url_env() {
  local target_url="$1"
  local out_gz="$2"
  BACKUP_PG_URL="${target_url}" BACKUP_OUT_GZ="${out_gz}" python3 - <<'PY'
import gzip
import os
import subprocess
import sys
from urllib.parse import parse_qs, unquote, urlparse

raw_url = os.environ["BACKUP_PG_URL"].strip()
out_path = os.environ["BACKUP_OUT_GZ"]
normalized = raw_url.replace("postgresql+psycopg2://", "postgresql://", 1).replace(
    "postgresql+psycopg://", "postgresql://", 1
)
parsed = urlparse(normalized)
if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
    sys.exit("ERROR: Invalid PostgreSQL URL for pg_dump.")

env = os.environ.copy()
env["PGHOST"] = parsed.hostname
if parsed.port:
    env["PGPORT"] = str(parsed.port)
if parsed.username:
    env["PGUSER"] = unquote(parsed.username)
if parsed.password is not None:
    env["PGPASSWORD"] = unquote(parsed.password)
db_name = parsed.path.lstrip("/")
if db_name:
    env["PGDATABASE"] = unquote(db_name)
query = parse_qs(parsed.query)
if "sslmode" in query and query["sslmode"]:
    env["PGSSLMODE"] = query["sslmode"][0]

proc = subprocess.Popen(
    ["pg_dump", "--no-owner", "--no-acl"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    env=env,
)
assert proc.stdout is not None and proc.stderr is not None
with gzip.open(out_path, "wb", compresslevel=9) as gz_fh:
    while True:
        chunk = proc.stdout.read(65536)
        if not chunk:
            break
        gz_fh.write(chunk)
stderr_text = proc.stderr.read().decode("utf-8", errors="replace").strip()
ret = proc.wait()
if ret != 0:
    sys.exit(f"ERROR: pg_dump failed (exit {ret}): {stderr_text}")
PY
}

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
  dump_via_url_env "${DIRECT_DATABASE_URL}" "${TMP_FILE}"
elif [ -n "${DATABASE_URL:-}" ] && [[ "${DATABASE_URL}" == postgresql* ]] && command -v pg_dump >/dev/null 2>&1; then
  dump_via_url_env "${DATABASE_URL}" "${TMP_FILE}"
else
  echo "ERROR: No running Postgres container (quantpilot_db_prod/quantpilot_db) or pg_dump + DIRECT_DATABASE_URL found." >&2
  exit 1
fi

gzip -t "${TMP_FILE}"
mv "${TMP_FILE}" "${BACKUP_FILE}"
chmod 600 "${BACKUP_FILE}"
echo "Created verified backup: ${BACKUP_FILE} ($(du -h "${BACKUP_FILE}" | cut -f1))"

echo "[2/3] Pruning local backups older than ${RETENTION_DAYS} days..."
find "${BACKUP_DIR}" -type f \( -name 'quantpilot_*.sql.gz' -o -name 'quantpilot_*.sql.gz.age' -o -name 'quantpilot_*.sql.gz.enc' \) -mtime +"${RETENTION_DAYS}" -delete

echo "[3/3] Checking optional Cloudflare R2 off-site upload..."
if [ -n "${R2_ENDPOINT:-}" ] && [ -n "${R2_ACCESS_KEY_ID:-}" ] && [ -n "${R2_SECRET_ACCESS_KEY:-}" ]; then
  UPLOAD_FILE="${BACKUP_FILE}"
  if [ -n "${BACKUP_AGE_RECIPIENT:-}" ] && command -v age >/dev/null 2>&1; then
    ENCRYPTED_TMP="${BACKUP_FILE}.age"
    age -r "${BACKUP_AGE_RECIPIENT}" -o "${ENCRYPTED_TMP}" "${BACKUP_FILE}"
    chmod 600 "${ENCRYPTED_TMP}"
    UPLOAD_FILE="${ENCRYPTED_TMP}"
    echo "Encrypted off-site archive with age."
  elif [ -n "${BACKUP_ENCRYPTION_KEY:-}" ] && command -v openssl >/dev/null 2>&1; then
    ENCRYPTED_TMP="${BACKUP_FILE}.enc"
    openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_ENCRYPTION_KEY -in "${BACKUP_FILE}" -out "${ENCRYPTED_TMP}"
    chmod 600 "${ENCRYPTED_TMP}"
    UPLOAD_FILE="${ENCRYPTED_TMP}"
    echo "Encrypted off-site archive with OpenSSL AES-256-CBC (PBKDF2)."
  elif [ "${REQUIRE_ENCRYPTED_R2_UPLOAD:-false}" = "true" ]; then
    echo "ERROR: REQUIRE_ENCRYPTED_R2_UPLOAD=true but neither BACKUP_AGE_RECIPIENT(+age) nor BACKUP_ENCRYPTION_KEY(+openssl) is configured." >&2
    exit 1
  else
    echo "WARNING: Uploading unencrypted gzip archive to R2. Set BACKUP_AGE_RECIPIENT or BACKUP_ENCRYPTION_KEY for client-side encryption." >&2
  fi

  R2_BUCKET_NAME="${R2_BUCKET:-quantpilot-archive}"
  OBJECT_KEY="backups/$(basename "${UPLOAD_FILE}")"
  if command -v aws >/dev/null 2>&1; then
    AWS_ACCESS_KEY_ID="${R2_ACCESS_KEY_ID}" \
    AWS_SECRET_ACCESS_KEY="${R2_SECRET_ACCESS_KEY}" \
      aws s3 cp "${UPLOAD_FILE}" "s3://${R2_BUCKET_NAME}/${OBJECT_KEY}" --endpoint-url "${R2_ENDPOINT}" --only-show-errors
    echo "Uploaded backup to R2 bucket ${R2_BUCKET_NAME}/${OBJECT_KEY}"
  elif command -v python3 >/dev/null 2>&1 && python3 -c "import boto3" >/dev/null 2>&1; then
    BACKUP_FILE_PATH="${UPLOAD_FILE}" OBJECT_KEY_PATH="${OBJECT_KEY}" R2_BUCKET_NAME="${R2_BUCKET_NAME}" python3 - <<'PY'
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
