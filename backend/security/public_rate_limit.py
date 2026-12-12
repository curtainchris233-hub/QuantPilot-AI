"""Lightweight per-IP sliding-window rate limiter for public open-web compute routes (RC-08).

Protects shared free/low-tier cloud compute (Railway / Neon / upstream market feeds) when the
main website runs in open-web public mode without a login wall:
- Only enforced for ``viewer_role == "public"`` in ``cloud`` runtime mode (never blocks
  verified ``admin``, ``cron``, or ``local_research``).
- Disabled automatically under pytest unless explicitly forced via
  ``PUBLIC_BACKEND_RATE_LIMIT_ENABLED=true`` so multi-request test suites remain deterministic.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request

WINDOW_SECONDS = 60.0
MAX_TRACKED_KEYS = 4096

HEAVY_PUBLIC_COMPUTE_ROUTES = frozenset(
    {
        "/api/screener/scan",
        "/api/backtest/walk-forward",
        "/api/backtest/batch-validate",
        "/api/backtest/param-heatmap",
        "/api/backtest/monte-carlo",
        "/api/engine/backtest/portfolio",
        "/api/engine/portfolio/backtest",
        "/api/engine/portfolio/validate-matrix",
        "/api/engine/copilot/synthesize",
        "/api/engine/signals/optimize",
        "/api/engine/evolution/run",
    }
)

_LOCK = threading.Lock()
_BUCKETS: Dict[str, Deque[float]] = {}


def reset_public_rate_limit_state() -> None:
    """Clear all in-memory rate-limit buckets (for unit tests)."""
    with _LOCK:
        _BUCKETS.clear()


def _parse_positive_int(raw: Optional[str], fallback: int) -> int:
    try:
        val = int(str(raw or "").strip())
        return val if val > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def is_public_rate_limit_enabled(runtime_mode: str) -> bool:
    override = (os.getenv("PUBLIC_BACKEND_RATE_LIMIT_ENABLED") or "").strip().lower()
    if override in {"1", "true", "yes", "on"}:
        return True
    if override in {"0", "false", "no", "off"}:
        return False
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    return runtime_mode == "cloud"


def _extract_client_ip(request: Request) -> str:
    cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
    if cf_ip:
        return cf_ip
    xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if xff:
        return xff
    if request.client and request.client.host:
        return str(request.client.host).strip()
    return "anonymous"


def enforce_public_compute_rate_limit(
    request: Request,
    route: str,
    runtime_mode: str,
    *,
    now: Optional[float] = None,
) -> None:
    """Enforce per-IP sliding-window RPM cap for public POST compute traffic."""
    if not is_public_rate_limit_enabled(runtime_mode):
        return

    tier = "heavy" if route in HEAVY_PUBLIC_COMPUTE_ROUTES else "compute"
    limit = (
        _parse_positive_int(os.getenv("PUBLIC_BACKEND_HEAVY_RPM"), 12)
        if tier == "heavy"
        else _parse_positive_int(os.getenv("PUBLIC_BACKEND_COMPUTE_RPM"), 30)
    )
    ip = _extract_client_ip(request)
    key = f"{tier}:{ip}"
    ts = float(now if now is not None else time.monotonic())
    cutoff = ts - WINDOW_SECONDS

    with _LOCK:
        q = _BUCKETS.get(key)
        if q is None:
            q = deque()
            _BUCKETS[key] = q
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            oldest = q[0] if q else ts
            retry_after = max(1, int(math.ceil((oldest + WINDOW_SECONDS) - ts)))
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "PUBLIC_RATE_LIMITED",
                    "message": "公开计算请求过于频繁，请稍后重试。",
                    "retry_after_seconds": retry_after,
                    "limit_per_minute": limit,
                    "tier": tier,
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        q.append(ts)
        if len(_BUCKETS) > MAX_TRACKED_KEYS:
            stale_keys = [k for k, dq in _BUCKETS.items() if not dq or dq[-1] <= cutoff]
            for k in stale_keys:
                _BUCKETS.pop(k, None)
