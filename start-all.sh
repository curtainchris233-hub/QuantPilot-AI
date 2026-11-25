#!/usr/bin/env bash
set -e

echo "=========================================================="
echo "   Starting QuantPilot AI v3.3 (Dual Mode Development)    "
echo "=========================================================="

echo "[1/2] Starting FastAPI Backend on http://127.0.0.1:8000..."
(cd backend && python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload) &
BACKEND_PID=$!

echo "[2/2] Starting Next.js Frontend on http://localhost:3000..."
(cd frontend && npm run dev) &
FRONTEND_PID=$!

trap "kill $BACKEND_PID $FRONTEND_PID" EXIT
wait
