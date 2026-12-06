#!/usr/bin/env bash
set -euo pipefail

# QuantPilot AI — Local-First Workstation Launcher (Scheme A)
# Keeps all personal databases, 724 watchlists, TDX archives, and session tokens
# outside the git repository under QUANTPILOT_USER_DATA_DIR (default: ~/.quantpilot).

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$REPO_ROOT/backend"
FRONTEND_DIR="$REPO_ROOT/frontend"
PYTHON_BIN="${QP_PYTHON_BIN:-$BACKEND_DIR/.venv/bin/python}"

export QUANTPILOT_USER_DATA_DIR="${QUANTPILOT_USER_DATA_DIR:-$HOME/.quantpilot}"
export RUNTIME_MODE="${RUNTIME_MODE:-local_research}"
export ENVIRONMENT="${ENVIRONMENT:-development}"
export QUANTPILOT_DATA_ENV="${QUANTPILOT_DATA_ENV:-research}"
export QUANTPILOT_DATA_PROFILE="${QUANTPILOT_DATA_PROFILE:-toolkits_v2}"
export ENABLE_SCHEDULER="${ENABLE_SCHEDULER:-false}"
export HOST="${HOST:-127.0.0.1}"
export PORT="${PORT:-8000}"
export FRONTEND_PORT="${FRONTEND_PORT:-3000}"
export BACKEND_URL="${BACKEND_URL:-http://127.0.0.1:${PORT}}"

RUN_DIR="$QUANTPILOT_USER_DATA_DIR/run"
LOG_DIR="$QUANTPILOT_USER_DATA_DIR/logs"
TOKEN_FILE="$QUANTPILOT_USER_DATA_DIR/.local_session_token"

ensure_layout() {
    mkdir -p "$RUN_DIR" "$LOG_DIR" "$QUANTPILOT_USER_DATA_DIR/backups" "$QUANTPILOT_USER_DATA_DIR/tdx_packages"
    if [[ ! -f "$TOKEN_FILE" ]]; then
        if command -v openssl >/dev/null 2>&1; then
            openssl rand -hex 32 > "$TOKEN_FILE"
        elif [[ -x "$PYTHON_BIN" ]]; then
            "$PYTHON_BIN" -c 'import secrets; print(secrets.token_hex(32))' > "$TOKEN_FILE"
        else
            python3 -c 'import secrets; print(secrets.token_hex(32))' > "$TOKEN_FILE"
        fi
        chmod 600 "$TOKEN_FILE"
    fi
    export LOCAL_SESSION_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
}

load_optional_env() {
    for env_candidate in "$QUANTPILOT_USER_DATA_DIR/.env" "$QUANTPILOT_USER_DATA_DIR/.env.local"; do
        if [[ -f "$env_candidate" ]]; then
            set -a
            # shellcheck disable=SC1090
            source "$env_candidate"
            set +a
        fi
    done
}

resolve_local_or_neon_db() {
    local requested_mode="${1:-${QP_DB_MODE:-auto}}"
    if [[ "$requested_mode" == "local" ]]; then
        unset DATABASE_URL
        export QP_ACTIVE_DB_MODE="local_sqlite"
        return 0
    fi
    if [[ -n "${NEON_DATABASE_URL:-}" ]]; then
        if "$PYTHON_BIN" - "$NEON_DATABASE_URL" <<'PY' >/dev/null 2>&1
import socket, sys
from urllib.parse import urlsplit
p = urlsplit(sys.argv[1])
host = p.hostname
port = p.port or 5432
if not host:
    sys.exit(1)
with socket.create_connection((host, port), timeout=3.0):
    pass
PY
        then
            export DATABASE_URL="$NEON_DATABASE_URL"
            export QP_ACTIVE_DB_MODE="neon_postgresql"
            echo "Database : Neon PostgreSQL 17 (shared cloud-local live DB)"
            return 0
        else
            if [[ "$requested_mode" == "neon" ]]; then
                echo "Warning: --db neon requested, but Neon endpoint is unreachable; falling back to local SQLite." >&2
            else
                echo "Notice: Neon endpoint unreachable offline; automatically falling back to local SQLite." >&2
            fi
        fi
    fi
    unset DATABASE_URL
    export QP_ACTIVE_DB_MODE="local_sqlite"
    echo "Database : Local SQLite ($QUANTPILOT_USER_DATA_DIR/state/quantpilot_local.db)"
}

is_running() {
    local pid_file="$1"
    if [[ -f "$pid_file" ]]; then
        local pid
        pid="$(cat "$pid_file" 2>/dev/null || true)"
        if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
    fi
    return 1
}

stop_service() {
    local name="$1"
    local pid_file="$RUN_DIR/${name}.pid"
    if is_running "$pid_file"; then
        local pid
        pid="$(cat "$pid_file")"
        kill "$pid" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.5
        done
        kill -9 "$pid" 2>/dev/null || true
        echo "Stopped $name (PID $pid)"
    fi
    rm -f "$pid_file"
}

cmd_start() {
    local db_mode="${QP_DB_MODE:-auto}"
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --db)
                db_mode="${2:-auto}"
                shift 2
                ;;
            --db=*)
                db_mode="${1#--db=}"
                shift
                ;;
            *)
                shift
                ;;
        esac
    done

    ensure_layout
    load_optional_env
    resolve_local_or_neon_db "$db_mode"

    if [[ ! -x "$PYTHON_BIN" ]]; then
        echo "Error: Python venv not found at $PYTHON_BIN" >&2
        echo "Run: (cd backend && python3.12 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt)" >&2
        exit 1
    fi

    if is_running "$RUN_DIR/backend.pid"; then
        echo "Backend already running (PID $(cat "$RUN_DIR/backend.pid"))"
    else
        echo "Starting FastAPI backend on http://127.0.0.1:${PORT} (data dir: $QUANTPILOT_USER_DATA_DIR, profile: $QUANTPILOT_DATA_PROFILE)..."
        (
            cd "$BACKEND_DIR"
            nohup "$PYTHON_BIN" -m uvicorn main:app --host "$HOST" --port "$PORT" \
                >> "$LOG_DIR/backend.log" 2>&1 &
            echo $! > "$RUN_DIR/backend.pid"
        )
    fi

    if is_running "$RUN_DIR/frontend.pid"; then
        echo "Frontend already running (PID $(cat "$RUN_DIR/frontend.pid"))"
    else
        echo "Starting Next.js frontend on http://127.0.0.1:${FRONTEND_PORT}..."
        (
            cd "$FRONTEND_DIR"
            if [[ -f ".next/standalone/server.js" ]]; then
                nohup env PORT="$FRONTEND_PORT" HOSTNAME="127.0.0.1" node .next/standalone/server.js \
                    >> "$LOG_DIR/frontend.log" 2>&1 &
            elif [[ -f ".next/BUILD_ID" && "${QP_LOCAL_DEV_MODE:-false}" != "true" ]]; then
                nohup npx next start -H 127.0.0.1 -p "$FRONTEND_PORT" \
                    >> "$LOG_DIR/frontend.log" 2>&1 &
            else
                nohup npm run dev -- --hostname 127.0.0.1 --port "$FRONTEND_PORT" \
                    >> "$LOG_DIR/frontend.log" 2>&1 &
            fi
            echo $! > "$RUN_DIR/frontend.pid"
        )
    fi

    if [[ -n "${CLOUDFLARED_TUNNEL_TOKEN:-}" ]]; then
        if is_running "$RUN_DIR/cloudflared.pid"; then
            echo "Cloudflare Tunnel already running (PID $(cat "$RUN_DIR/cloudflared.pid"))"
        elif command -v cloudflared >/dev/null 2>&1; then
            echo "Starting Cloudflare Named Tunnel (cloudflared)..."
            nohup cloudflared tunnel --no-autoupdate run --token "$CLOUDFLARED_TUNNEL_TOKEN" \
                >> "$LOG_DIR/cloudflared.log" 2>&1 &
            echo $! > "$RUN_DIR/cloudflared.pid"
        else
            echo "Warning: CLOUDFLARED_TUNNEL_TOKEN is set but cloudflared binary was not found in PATH." >&2
        fi
    fi

    echo "QuantPilot AI local workstation ready:"
    echo "  Web UI : http://127.0.0.1:${FRONTEND_PORT}"
    echo "  API    : http://127.0.0.1:${PORT}/healthz"
    echo "  Logs   : $LOG_DIR"
}

cmd_stop() {
    ensure_layout
    stop_service "cloudflared"
    stop_service "frontend"
    stop_service "backend"
}

cmd_status() {
    ensure_layout
    for svc in backend frontend cloudflared; do
        local pf="$RUN_DIR/${svc}.pid"
        if is_running "$pf"; then
            echo "$svc: RUNNING (PID $(cat "$pf"))"
        else
            echo "$svc: STOPPED"
        fi
    done
    echo "Data dir : $QUANTPILOT_USER_DATA_DIR"
    echo "Profile  : $QUANTPILOT_DATA_PROFILE"
}

cmd_sync() {
    ensure_layout
    load_optional_env
    (cd "$BACKEND_DIR" && "$PYTHON_BIN" worker.py --mode sync "$@")
}

cmd_publish_r2() {
    ensure_layout
    load_optional_env
    (cd "$BACKEND_DIR" && "$PYTHON_BIN" worker.py --mode publish-r2-snapshot "$@")
}

cmd_backup() {
    ensure_layout
    load_optional_env
    "$PYTHON_BIN" - "$QUANTPILOT_USER_DATA_DIR" <<'PY'
import hashlib, json, os, sqlite3, sys
from datetime import datetime, timezone

data_dir = sys.argv[1]
candidates = [
    os.path.join(data_dir, "state", "quantpilot_local.db"),
    os.path.join(data_dir, "quantpilot.db"),
]
db_path = next((p for p in candidates if os.path.isfile(p)), "")
if not db_path:
    print(json.dumps({"ok": False, "error": "DATABASE_NOT_FOUND"}))
    sys.exit(1)

ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
backup_dir = os.path.join(data_dir, "backups")
os.makedirs(backup_dir, exist_ok=True)
dest = os.path.join(backup_dir, f"quantpilot-{ts}.db")

src = sqlite3.connect(db_path)
dst = sqlite3.connect(dest)
try:
    src.backup(dst)
    dst.commit()
finally:
    dst.close()
    src.close()
os.chmod(dest, 0o600)

h = hashlib.sha256()
with open(dest, "rb") as f:
    for chunk in iter(lambda: f.read(65536), b""):
        h.update(chunk)
sha = h.hexdigest()

conn = sqlite3.connect(dest)
try:
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
    counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
finally:
    conn.close()

manifest = {
    "ok": integrity == "ok",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "backup_file": os.path.basename(dest),
    "size_bytes": os.path.getsize(dest),
    "sha256": sha,
    "integrity_check": integrity,
    "table_count": len(tables),
    "total_rows": sum(counts.values()),
}
with open(dest + ".manifest.json", "w", encoding="utf-8") as mf:
    json.dump(manifest, mf, ensure_ascii=False, indent=2)
os.chmod(dest + ".manifest.json", 0o600)
print(json.dumps(manifest, ensure_ascii=False))
PY
}

cmd_restore_verify() {
    ensure_layout
    load_optional_env
    "$PYTHON_BIN" - "$QUANTPILOT_USER_DATA_DIR" <<'PY'
import glob, hashlib, json, os, shutil, sqlite3, sys, tempfile

data_dir = sys.argv[1]
candidates = [
    os.path.join(data_dir, "state", "quantpilot_local.db"),
    os.path.join(data_dir, "quantpilot.db"),
]
live_db = next((p for p in candidates if os.path.isfile(p)), candidates[0])
backups = sorted(glob.glob(os.path.join(data_dir, "backups", "quantpilot-*.db")))
if not backups:
    print(json.dumps({"ok": False, "error": "NO_BACKUP_FOUND"}))
    sys.exit(1)

latest = backups[-1]
manifest_path = latest + ".manifest.json"
expected_sha = None
if os.path.isfile(manifest_path):
    with open(manifest_path, "r", encoding="utf-8") as mf:
        expected_sha = json.load(mf).get("sha256")

h = hashlib.sha256()
with open(latest, "rb") as f:
    for chunk in iter(lambda: f.read(65536), b""):
        h.update(chunk)
actual_sha = h.hexdigest()
sha_match = (expected_sha is None) or (actual_sha == expected_sha)

tmp_dir = tempfile.mkdtemp(prefix="qp-restore-verify-")
try:
    restored = os.path.join(tmp_dir, "restored.db")
    shutil.copy2(latest, restored)
    rc = sqlite3.connect(restored)
    try:
        integrity = rc.execute("PRAGMA integrity_check").fetchone()[0]
        r_tables = [r[0] for r in rc.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
        r_counts = {t: rc.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in r_tables}
    finally:
        rc.close()

    live_match = True
    live_diff = {}
    if os.path.isfile(live_db):
        lc = sqlite3.connect(live_db)
        try:
            l_tables = [r[0] for r in lc.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
            l_counts = {t: lc.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in l_tables}
            for t in set(r_tables) | set(l_tables):
                if r_counts.get(t) != l_counts.get(t):
                    live_match = False
                    live_diff[t] = {"backup": r_counts.get(t), "live": l_counts.get(t)}
        finally:
            lc.close()

    out = {
        "ok": integrity == "ok" and sha_match and live_match,
        "backup_file": os.path.basename(latest),
        "sha256_match": sha_match,
        "integrity_check": integrity,
        "restored_table_count": len(r_tables),
        "restored_total_rows": sum(r_counts.values()),
        "live_table_counts_match": live_match,
        "diff": live_diff,
    }
    print(json.dumps(out, ensure_ascii=False))
    if not out["ok"]:
        sys.exit(1)
finally:
    shutil.rmtree(tmp_dir, ignore_errors=True)
PY
}

cmd_sync_neon() {
    ensure_layout
    load_optional_env
    if [[ -z "${NEON_DATABASE_URL:-}" ]]; then
        echo "Error: NEON_DATABASE_URL is not configured in $QUANTPILOT_USER_DATA_DIR/.env" >&2
        exit 1
    fi
    local xlsx_file="${1:-$QUANTPILOT_USER_DATA_DIR/longbridge_watchlist_2026-11-29.xlsx}"
    if [[ ! -f "$xlsx_file" ]]; then
        echo "Error: Watchlist file not found at $xlsx_file" >&2
        exit 1
    fi
    echo "Syncing local watchlist into Neon PostgreSQL 17..."
    (
        cd "$BACKEND_DIR"
        DATABASE_URL="$NEON_DATABASE_URL" "$PYTHON_BIN" - "$xlsx_file" <<'PY'
import json, pathlib, sys
import database
from intelligence.workbench_service import import_watchlist_from_payload, parse_longbridge_watchlist_xlsx_bytes

xlsx_path = pathlib.Path(sys.argv[1])
database.init_db()
parsed = parse_longbridge_watchlist_xlsx_bytes(xlsx_path.read_bytes(), source_filename=xlsx_path.name)
res = import_watchlist_from_payload(parsed, actor="qp_local_sync_neon")
print(json.dumps({
    "ok": True,
    "dialect": database.engine.dialect.name,
    "status": res.get("status"),
    "total_items": (res.get("counts") or {}).get("total"),
    "net_added": (res.get("watchlist") or {}).get("net_added"),
    "custom_groups": (res.get("groups") or {}).get("custom_groups_synced"),
}, ensure_ascii=False))
PY
    )
}

cmd_logs() {
    ensure_layout
    tail -n 60 "$LOG_DIR/backend.log" "$LOG_DIR/frontend.log" 2>/dev/null || echo "No logs yet in $LOG_DIR"
}

usage() {
    echo "Usage: $0 {start [--db auto|neon|local]|stop|status|sync|sync-neon|publish-r2|backup|restore-verify|logs}"
}

subcmd="${1:-start}"
shift || true
case "$subcmd" in
    start) cmd_start "$@" ;;
    stop) cmd_stop "$@" ;;
    status) cmd_status "$@" ;;
    sync) cmd_sync "$@" ;;
    sync-neon) cmd_sync_neon "$@" ;;
    publish-r2) cmd_publish_r2 "$@" ;;
    backup) cmd_backup "$@" ;;
    restore-verify) cmd_restore_verify "$@" ;;
    logs) cmd_logs "$@" ;;
    -h|--help|help) usage ;;
    *) usage >&2; exit 1 ;;
esac
