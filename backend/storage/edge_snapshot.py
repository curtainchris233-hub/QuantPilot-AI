"""Public edge snapshot builder and Cloudflare R2 publisher (Scheme A).

Exports strictly public-safe, desensitized payloads under `snapshots/edge/*.json`
so the Cloudflare Workers edge layer can serve instant read-only snapshots when
the local workstation / Cloudflare Named Tunnel is offline.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from storage.r2_client import R2StorageClient, r2_client

logger = logging.getLogger(__name__)

EDGE_SNAPSHOT_KEYS: Dict[str, str] = {
    "workbench/bootstrap": "snapshots/edge/workbench_bootstrap.json",
    "workbench/pulse": "snapshots/edge/workbench_pulse.json",
    "market/overview": "snapshots/edge/market_overview.json",
    "market/sectors:us": "snapshots/edge/sector_heatmap_us.json",
    "market/sectors:hk": "snapshots/edge/sector_heatmap_hk.json",
    "market/sectors:cn": "snapshots/edge/sector_heatmap_cn.json",
    "market/sectors:crypto": "snapshots/edge/sector_heatmap_crypto.json",
    "engine/autopilot/status": "snapshots/edge/autopilot_status.json",
    "reports/daily/latest": "snapshots/edge/daily_brief_latest.json",
    "engine/formal-signals": "snapshots/edge/formal_signals.json",
}

_FORBIDDEN_PRIVATE_KEYS = frozenset(
    {
        "recipients",
        "alert_email_to",
        "daily_report_recipients",
        "api_key",
        "secret",
        "password",
        "smtp_password",
        "resend_api_key",
        "local_session_token",
        "holdings",
        "orders",
        "watchlist",
        "watchlist_groups",
        "private_accounts",
        "broker_accounts",
        "local_path",
    }
)


def assert_no_private_data_in_snapshot(payload: Any) -> None:
    """Hard privacy guard ensuring public snapshots never contain private keys."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            if str(k).strip().lower() in _FORBIDDEN_PRIVATE_KEYS:
                raise ValueError(f"Forbidden private field detected in public snapshot: {k}")
            assert_no_private_data_in_snapshot(v)
    elif isinstance(payload, list):
        for item in payload:
            assert_no_private_data_in_snapshot(item)


def _strip_private_fields(obj: Any) -> Any:
    """Recursively remove known private credential/recipient fields before public R2 export."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).strip().lower() in _FORBIDDEN_PRIVATE_KEYS:
                continue
            cleaned[k] = _strip_private_fields(v)
        return cleaned
    if isinstance(obj, list):
        return [_strip_private_fields(item) for item in obj]
    return obj


def _safe_public_daily_brief_summary() -> Dict[str, Any]:
    try:
        from services.report_delivery import get_daily_report_detail, list_daily_reports

        listing = list_daily_reports(limit=1, offset=0)
        items = listing.get("items") if isinstance(listing, dict) else []
        if not items:
            return {"available": False, "items": []}
        latest = items[0]
        date_str = str(latest.get("report_date") or latest.get("date") or "").strip()
        detail = get_daily_report_detail(date_str) if date_str else None
        if isinstance(detail, dict):
            summary = {
                "available": True,
                "report_date": date_str,
                "title": detail.get("title") or latest.get("title"),
                "generated_at": detail.get("generated_at") or latest.get("generated_at"),
                "summary_markdown": str(detail.get("markdown") or "")[:4000],
                "delivery_status": "IN_APP_ONLY",
            }
            return _strip_private_fields(summary)
        return {"available": True, "report_date": date_str, "title": latest.get("title")}
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public daily brief summary unavailable for edge snapshot: %s", exc)
        return {"available": False, "items": []}


def _safe_public_formal_signals(limit: int = 20) -> Dict[str, Any]:
    try:
        from engine.deployments.deployment_runner import list_formal_signals_ledger

        payload = list_formal_signals_ledger(limit=limit)
        if isinstance(payload, dict):
            return _strip_private_fields(payload)
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public formal signals unavailable for edge snapshot: %s", exc)
    return {"items": [], "count": 0}


def _safe_public_autopilot_status() -> Dict[str, Any]:
    try:
        from engine.autopilot import get_shadow_autopilot_status

        payload = get_shadow_autopilot_status(ensure_fleet=False)
        if isinstance(payload, dict):
            sanitized = _strip_private_fields(payload)
            if isinstance(sanitized.get("email_status"), dict):
                sanitized["email_status"] = {
                    "configured": bool(sanitized["email_status"].get("configured")),
                    "delivery_mode": "IN_APP_SNAPSHOT",
                }
            return sanitized
    except (RuntimeError, ValueError, KeyError, ImportError, OSError) as exc:
        logger.debug("Public autopilot status unavailable for edge snapshot: %s", exc)
    return {"deployments": [], "available": False}


def build_public_workbench_bootstrap(refresh: bool = False) -> Dict[str, Any]:
    """Build a single aggregated public-safe workbench payload to minimize edge invocations."""
    from data_gateway.gateway import gateway
    from intelligence.workbench_service import get_workbench_pulse

    now_iso = datetime.now(timezone.utc).isoformat()
    pulse = _strip_private_fields(get_workbench_pulse(refresh=refresh, public_only=True))
    overview = _strip_private_fields(gateway.get_market_overview())
    autopilot = _safe_public_autopilot_status()
    daily_brief = _safe_public_daily_brief_summary()
    formal_signals = _safe_public_formal_signals(limit=20)

    return {
        "as_of": now_iso,
        "generated_at": now_iso,
        "edge_snapshot": False,
        "source_mode": "LIVE_AGGREGATED",
        "workbench_pulse": pulse,
        "market_overview": overview,
        "autopilot_status": autopilot,
        "daily_brief_latest": daily_brief,
        "formal_signals": formal_signals,
    }


def publish_edge_snapshots_to_r2(
    storage: Optional[R2StorageClient] = None,
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Publish desensitized public snapshots to Cloudflare R2 (or local r2_local fallback)."""
    client = storage or r2_client
    generated_at = datetime.now(timezone.utc).isoformat()
    bootstrap = build_public_workbench_bootstrap(refresh=refresh)

    def _mark_snapshot(payload: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(_strip_private_fields(payload))
        out["edge_snapshot"] = True
        out["offline_snapshot"] = True
        out["snapshot_status"] = "STALE_SNAPSHOT"
        out["quality_status"] = "STALE"
        out["stale_notice_zh"] = "本地计算服务已断开，当前展示最近一次公开市场快照，数据可能已过期。"
        out["snapshot_generated_at"] = generated_at
        assert_no_private_data_in_snapshot(out)
        return out

    sector_snapshots: Dict[str, Dict[str, Any]] = {}
    try:
        from api.market import get_sector_heatmap

        for mkt in ("us", "hk", "cn", "crypto"):
            sector_snapshots[EDGE_SNAPSHOT_KEYS[f"market/sectors:{mkt}"]] = _mark_snapshot(
                get_sector_heatmap(period="1d", refresh=refresh, market=mkt)
            )
    except Exception as exc:
        logger.debug("Public per-market sector snapshot skipped: %s", exc)

    artifacts: Dict[str, Dict[str, Any]] = {
        EDGE_SNAPSHOT_KEYS["workbench/bootstrap"]: _mark_snapshot(
            {**bootstrap, "source_mode": "EDGE_R2_SNAPSHOT"}
        ),
        EDGE_SNAPSHOT_KEYS["workbench/pulse"]: _mark_snapshot(
            bootstrap.get("workbench_pulse") or {}
        ),
        EDGE_SNAPSHOT_KEYS["market/overview"]: _mark_snapshot(
            bootstrap.get("market_overview") or {}
        ),
        EDGE_SNAPSHOT_KEYS["engine/autopilot/status"]: _mark_snapshot(
            bootstrap.get("autopilot_status") or {}
        ),
        EDGE_SNAPSHOT_KEYS["reports/daily/latest"]: _mark_snapshot(
            bootstrap.get("daily_brief_latest") or {}
        ),
        EDGE_SNAPSHOT_KEYS["engine/formal-signals"]: _mark_snapshot(
            bootstrap.get("formal_signals") or {}
        ),
        **sector_snapshots,
    }

    written: List[Dict[str, Any]] = []
    for key, body in artifacts.items():
        meta = client.put_json(key, body)
        written.append(meta)

    return {
        "status": "OK",
        "backend": client.backend_name,
        "generated_at": generated_at,
        "count": len(written),
        "keys": [item.get("key") for item in written],
        "artifacts": written,
    }
