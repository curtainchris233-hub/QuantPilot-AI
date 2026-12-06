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
    if [[ -f "$QUANTPILOT_USER_DATA_DIR/.env.local" ]]; then
        set -a
        # shellcheck disable=SC1090
        source "$QUANTPILOT_USER_DATA_DIR/.env.local"
        set +a
    fi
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
    ensure_layout
    load_optional_env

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

cmd_logs() {
    ensure_layout
    tail -n 60 "$LOG_DIR/backend.log" "$LOG_DIR/frontend.log" 2>/dev/null || echo "No logs yet in $LOG_DIR"
}

usage() {
    echo "Usage: $0 {start|stop|status|sync|publish-r2|logs}"
}

subcmd="${1:-start}"
shift || true
case "$subcmd" in
    start) cmd_start "$@" ;;
    stop) cmd_stop "$@" ;;
    status) cmd_status "$@" ;;
    sync) cmd_sync "$@" ;;
    publish-r2) cmd_publish_r2 "$@" ;;
    logs) cmd_logs "$@" ;;
    -h|--help|help) usage ;;
    *) usage >&2; exit 1 ;;
esac
