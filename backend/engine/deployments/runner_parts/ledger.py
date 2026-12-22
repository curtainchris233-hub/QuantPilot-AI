"""Formal signal ledger queries and filtering."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

import database
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion

from . import _runner, lifecycle
from .lifecycle import _signal_market_date
from .signals import serialize_formal_signal


def list_formal_signals_ledger(
    *,
    classification: Optional[str] = None,
    opportunity_status: Optional[str] = None,
    market: Optional[str] = None,
    symbol: Optional[str] = None,
    before_or_on_date: Optional[str] = None,
    deployment_id: Optional[int] = None,
    actions: Optional[str] = None,
    offset: int = 0,
    limit: int = 80,
    as_of: Optional[datetime] = None,
    db: Any = None,
    preloaded_vers: Optional[Dict[int, Any]] = None,
    preloaded_deps: Optional[Dict[int, Any]] = None,
) -> Dict[str, Any]:
    """Query the single authoritative V5.3 Strategy Signal Ledger with posterior outcome stats."""
    database.ensure_engine_tables()
    owns_session = db is None
    session = database.SessionLocal() if owns_session else db
    try:
        _runner(lifecycle).revoke_invalid_formal_signals(
            session,
            deployment_id=int(deployment_id) if deployment_id is not None else None,
        )
        base_q = session.query(EngineFormalSignal)
        if classification and classification.upper() != "ALL":
            base_q = base_q.filter(EngineFormalSignal.classification == classification.strip().upper())
        if market and market.upper() != "ALL":
            base_q = base_q.filter(EngineFormalSignal.market == market.strip().upper())
        if symbol and symbol.strip():
            base_q = base_q.filter(EngineFormalSignal.symbol == symbol.strip().upper())
        if before_or_on_date and before_or_on_date.strip():
            base_q = base_q.filter(EngineFormalSignal.bar_date <= before_or_on_date.strip()[:10])
        if deployment_id is not None:
            base_q = base_q.filter(EngineFormalSignal.deployment_id == int(deployment_id))

        q = base_q
        if actions and actions.strip().upper() != "ALL":
            wanted = [a.strip().upper() for a in actions.split(",") if a.strip()]
            if wanted:
                q = q.filter(EngineFormalSignal.action.in_(wanted))
        if opportunity_status and opportunity_status.upper() != "ALL":
            if opportunity_status.upper() == "ACTIVE_OR_NEW":
                q = q.filter(EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")))
            else:
                q = q.filter(EngineFormalSignal.opportunity_status == opportunity_status.strip().upper())

        from sqlalchemy import func as _sa_func

        filtered_total_count = int(q.count())
        eff_offset = max(0, int(offset or 0))
        rows = (
            q.order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .offset(eff_offset)
            .limit(limit)
            .all()
        )
        scope_groups = (
            base_q.with_entities(
                EngineFormalSignal.market,
                EngineFormalSignal.opportunity_status,
                EngineFormalSignal.bar_date,
                EngineFormalSignal.valid_until_date,
                EngineFormalSignal.classification,
                _sa_func.count(EngineFormalSignal.id),
            )
            .group_by(
                EngineFormalSignal.market,
                EngineFormalSignal.opportunity_status,
                EngineFormalSignal.bar_date,
                EngineFormalSignal.valid_until_date,
                EngineFormalSignal.classification,
            )
            .all()
        )

        ver_ids = list({r.version_id for r in rows})
        dep_ids = list({r.deployment_id for r in rows})
        if preloaded_vers is not None:
            vers = dict(preloaded_vers)
            missing_v = [vid for vid in ver_ids if vid not in vers]
            if missing_v:
                for v in session.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(missing_v)).all():
                    vers[v.id] = v
        else:
            vers = (
                {v.id: v for v in session.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
                if ver_ids
                else {}
            )
        if preloaded_deps is not None:
            deps = dict(preloaded_deps)
            missing_d = [did for did in dep_ids if did not in deps]
            if missing_d:
                for d in session.query(EngineDeployment).filter(EngineDeployment.id.in_(missing_d)).all():
                    deps[d.id] = d
        else:
            deps = (
                {d.id: d for d in session.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).all()}
                if dep_ids
                else {}
            )

        # Aggregate lifecycle counts over the same classification/market/symbol scope as
        # the list. Opportunity-status filtering is intentionally excluded so tab badges stay
        # stable and can be compared with the unfiltered lifecycle ledger.
        lifecycle_counts = {"NEW": 0, "ACTIVE": 0, "EXPIRED": 0, "SUPERSEDED": 0, "REVOKED": 0}
        formal_active = 0
        research_active = 0
        new_today = 0
        usable_now = 0
        stale_active = 0
        scope_total_count = 0
        for g_market, g_status, g_bar_date, g_valid_until, g_cls, g_cnt_raw in scope_groups:
            cnt = int(g_cnt_raw or 0)
            scope_total_count += cnt
            local_today = _signal_market_date(g_market, as_of)
            status = str(g_status or "").upper()
            if status in lifecycle_counts:
                lifecycle_counts[status] += cnt
            bar_date = str(g_bar_date or "")[:10]
            try:
                valid_until = date.fromisoformat(str(g_valid_until or "")[:10])
            except (TypeError, ValueError):
                valid_until = None
            usable = status in ("NEW", "ACTIVE") and valid_until is not None and valid_until >= local_today
            if usable:
                usable_now += cnt
                if bar_date == local_today.isoformat():
                    new_today += cnt
                if g_cls == "FORMAL":
                    formal_active += cnt
                elif g_cls == "RESEARCH_OBSERVE":
                    research_active += cnt
            elif status in ("NEW", "ACTIVE") and (valid_until is None or valid_until < local_today):
                stale_active += cnt

        lifecycle_counts["EXPIRED"] += stale_active
        expiry_counts = {
            "ACTIVE_OR_NEW": formal_active + research_active,
            "NEW": lifecycle_counts["NEW"],
            "ACTIVE": lifecycle_counts["ACTIVE"],
            "EXPIRED": lifecycle_counts["EXPIRED"],
            "SUPERSEDED": lifecycle_counts["SUPERSEDED"],
            "REVOKED": lifecycle_counts["REVOKED"],
        }

        # Posterior 5D / 20D empirical win-rate on evaluated rows
        eval_5d = [float(r.ret_5d_pct) for r in rows if r.ret_5d_pct is not None]
        eval_20d = [float(r.ret_20d_pct) for r in rows if r.ret_20d_pct is not None]
        win_5d = round((sum(1 for x in eval_5d if x > 0) / len(eval_5d)) * 100.0, 1) if eval_5d else None
        win_20d = round((sum(1 for x in eval_20d if x > 0) / len(eval_20d)) * 100.0, 1) if eval_20d else None

        items = [serialize_formal_signal(r, vers.get(r.version_id), deps.get(r.deployment_id)) for r in rows]
        return {
            "count": len(items),
            "total_count": filtered_total_count,
            "offset": eff_offset,
            "limit": int(limit),
            "has_more": eff_offset + len(items) < filtered_total_count,
            "scope_total_count": int(scope_total_count),
            "formal_active_count": int(formal_active),
            "research_active_count": int(research_active),
            "today_new_count": int(new_today),
            "valid_now_count": int(usable_now),
            "expired_count": int(expiry_counts["EXPIRED"]),
            "lifecycle_counts": expiry_counts,
            "status_counts": lifecycle_counts,
            "stale_active_reclassified_expired": int(stale_active),
            "as_of": (as_of or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
            "timezone_policy_zh": "按每条信号所属市场的交易日历日期判断今日新增与有效期；加密按 UTC 24×7。",
            "posterior_stats": {
                "evaluated_5d_count": len(eval_5d),
                "win_rate_5d_pct": win_5d,
                "avg_ret_5d_pct": round(sum(eval_5d) / len(eval_5d), 2) if eval_5d else None,
                "evaluated_20d_count": len(eval_20d),
                "win_rate_20d_pct": win_20d,
                "avg_ret_20d_pct": round(sum(eval_20d) / len(eval_20d), 2) if eval_20d else None,
            },
            "items": items,
        }
    finally:
        if owns_session:
            session.close()
