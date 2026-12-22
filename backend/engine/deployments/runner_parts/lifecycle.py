"""Formal signal validity, expiry and revocation."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional
from zoneinfo import ZoneInfo

from engine.strategy_verdict import evaluate_version_rows
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion

from .common import _SIGNAL_MARKET_TIMEZONE, _iso_utc, _parse_json, _utcnow_naive
from .deployments import _deployment_config_matches_evidence


def _signal_market_date(market: str, as_of: Optional[datetime]) -> date:
    """Convert the audit instant to the market-local civil date used by daily bars."""
    instant = as_of or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    tz = _SIGNAL_MARKET_TIMEZONE.get(str(market or "US").strip().upper(), ZoneInfo("America/New_York"))
    return instant.astimezone(tz).date()


def _signal_is_usable(row: EngineFormalSignal, local_today: date) -> bool:
    """A signal is usable only while its stated market-local validity date is still open."""
    if str(row.opportunity_status or "").upper() not in ("NEW", "ACTIVE"):
        return False
    try:
        valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
    except (TypeError, ValueError):
        return False
    return valid_until >= local_today


def _deployment_state_allows_formal_signal(
    deployment: Optional[EngineDeployment],
    version: Optional[EngineStrategyVersion],
    signal: EngineFormalSignal,
) -> bool:
    """Archive/stop all signals; pause only after allowing risk-reducing exits."""
    if deployment is None or version is None:
        return False
    if bool(getattr(deployment, "is_archived", False)) or bool(
        getattr(version, "is_archived", False)
    ):
        return False
    status = str(deployment.status or "").upper()
    guardian_state = str(deployment.guardian_state or "").upper()
    action = str(signal.action or "").upper()
    risk_reducing = action in ("EXIT", "REDUCE", "RISK_STOP")

    if status == "STOPPED":
        return False
    if guardian_state == "RETIRED":
        return False
    if guardian_state == "PAUSED_BY_GUARDIAN":
        return risk_reducing
    if status == "PAUSED":
        # A manual pause stops new risk but must not hide already-issued exits.
        return risk_reducing
    if status != "RUNNING":
        return False
    return True


def revoke_invalid_formal_signals(
    session: Any,
    *,
    deployment_id: Optional[int] = None,
) -> int:
    """Revoke still-active formal signals when current server evidence no longer supports them."""
    q = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.classification == "FORMAL",
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")),
    )
    if deployment_id is not None:
        q = q.filter(EngineFormalSignal.deployment_id == int(deployment_id))
    rows = q.all()
    if not rows:
        return 0

    version_ids = {int(row.version_id) for row in rows}
    deployment_ids = {int(row.deployment_id) for row in rows}
    versions = {
        row.id: row
        for row in session.query(EngineStrategyVersion)
        .filter(EngineStrategyVersion.id.in_(sorted(version_ids)))
        .all()
    }
    deployments = {
        row.id: row
        for row in session.query(EngineDeployment)
        .filter(EngineDeployment.id.in_(sorted(deployment_ids)))
        .all()
    }
    evidence_by_version = evaluate_version_rows(versions.values())
    revoked_count = 0
    now = _utcnow_naive()
    for signal in rows:
        version = versions.get(int(signal.version_id))
        deployment = deployments.get(int(signal.deployment_id))
        evidence = evidence_by_version.get(int(signal.version_id), {})
        valid = bool(
            _deployment_state_allows_formal_signal(deployment, version, signal)
            and deployment.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER")
            and evidence.get("formal_eligible")
            and _deployment_config_matches_evidence(deployment, version)
            and str(signal.data_quality or "").upper()
            in {"VERIFIED", "SERVER_MARKET_DATA"}
        )
        if valid:
            continue
        detail = _parse_json(signal.detail_json, {})
        if not isinstance(detail, Mapping):
            detail = {}
        detail = dict(detail)
        detail["evidence_revocation"] = {
            "revoked_at": _iso_utc(now),
            "reason_zh": "当前服务端证据、执行配置或行情来源已不再支持正式信号",
            "evidence_issue": (evidence.get("checks") or {}).get("evidence_issue"),
        }
        signal.opportunity_status = "REVOKED"
        signal.execution_status = "BLOCKED_BY_EVIDENCE"
        signal.detail_json = json.dumps(detail, ensure_ascii=False)
        signal.updated_at = now
        revoked_count += 1
    if revoked_count:
        session.commit()
    return revoked_count


def expire_overdue_signals(
    session: Any,
    *,
    now_utc: Optional[datetime] = None,
    deployment_id: Optional[int] = None,
) -> Dict[str, Any]:
    """S3-C2: persist NEW/ACTIVE -> EXPIRED for signals past their market-local validity.

    The nightly step only expires signals it happens to re-evaluate; this explicit sweep
    guarantees a daily job can expire stale opportunities even when a deployment is paused
    or no market data arrives.
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    q = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE"))
    )
    if deployment_id is not None:
        q = q.filter(EngineFormalSignal.deployment_id == int(deployment_id))
    rows = q.all()
    expired = 0
    by_market: Dict[str, int] = {}
    by_classification: Dict[str, int] = {}
    for row in rows:
        local_today = _signal_market_date(getattr(row, "market", None), now)
        try:
            valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
        except (TypeError, ValueError):
            valid_until = None
        if valid_until is not None and valid_until >= local_today:
            continue
        detail = _parse_json(row.detail_json, {})
        if not isinstance(detail, Mapping):
            detail = {}
        detail = dict(detail)
        detail["expiry_sweep"] = {
            "expired_at": _iso_utc(now),
            "market_local_today": local_today.isoformat(),
            "valid_until_date": str(row.valid_until_date or "")[:10] or None,
            "reason_zh": "有效期已过，由每日信号过期任务统一转为 EXPIRED",
        }
        row.opportunity_status = "EXPIRED"
        row.detail_json = json.dumps(detail, ensure_ascii=False)
        row.updated_at = now.replace(tzinfo=None) if now.tzinfo else now
        expired += 1
        mkey = str(getattr(row, "market", "") or "UNKNOWN").upper()
        ckey = str(getattr(row, "classification", "") or "UNKNOWN").upper()
        by_market[mkey] = by_market.get(mkey, 0) + 1
        by_classification[ckey] = by_classification.get(ckey, 0) + 1
    if expired:
        session.commit()
    remaining = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE"))
    ).count()
    return {
        "scanned": len(rows),
        "expired": expired,
        "remaining_active": int(remaining),
        "by_market": by_market,
        "by_classification": by_classification,
        "coverage_pct": round((expired / len(rows)) * 100.0, 2) if rows else 100.0,
        "as_of_utc": now.astimezone(timezone.utc).isoformat(),
        "policy_zh": "按每条信号所属市场当地交易日判断 valid_until_date；过期即 EXPIRED，历史字段不重写（仅追加 expiry_sweep 明细）。",
    }
