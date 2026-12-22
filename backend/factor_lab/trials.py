"""Dataset fingerprints, research trials and holdout pollution checks."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import database
from models.engine_models import EngineResearchTrial

logger = logging.getLogger("engine.factors.analyzer")

HOLDOUT_UNSEAL_POLLUTION_LIMIT = 3


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def compute_dataset_fingerprint(
    universe_ref: str,
    symbols: Sequence[str],
    all_dates: Sequence[str],
) -> str:
    """Compute a deterministic SHA-256 fingerprint of `(universe_ref, sorted(symbols), start, end, count)`."""
    first_d = all_dates[0] if all_dates else ""
    last_d = all_dates[-1] if all_dates else ""
    payload = f"{universe_ref}|{'/'.join(sorted(symbols))}|{first_d}..{last_d}|n={len(all_dates)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def check_holdout_pollution(
    universe_ref: str,
    holdout_start: str,
    holdout_end: str,
    *,
    dataset_fingerprint: Optional[str] = None,
) -> Dict[str, Any]:
    """Query `EngineResearchTrial` to check how many prior runs unsealed this holdout window (C11)."""
    fp_part = f"|{dataset_fingerprint[:12]}" if dataset_fingerprint else ""
    window_key = f"{universe_ref}{fp_part}|{holdout_start}..{holdout_end}"
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        unseal_rows = (
            db.query(EngineResearchTrial)
            .filter(
                EngineResearchTrial.holdout_window_key == window_key,
                EngineResearchTrial.holdout_unsealed.is_(True),
                EngineResearchTrial.status == "SUCCEEDED",
            )
            .all()
        )
        prior_unseals = len(unseal_rows)
        q_tot = db.query(EngineResearchTrial).filter(EngineResearchTrial.universe_ref == universe_ref)
        if dataset_fingerprint:
            q_tot = q_tot.filter(EngineResearchTrial.dataset_fingerprint == dataset_fingerprint)
        total_trials_on_uni = q_tot.all()
        cumulative_trials = sum(max(1, int(r.trials_count or 1)) for r in total_trials_on_uni)
        polluted = prior_unseals >= HOLDOUT_UNSEAL_POLLUTION_LIMIT
        return {
            "holdout_window_key": window_key,
            "prior_holdout_unseals": prior_unseals,
            "pollution_limit": HOLDOUT_UNSEAL_POLLUTION_LIMIT,
            "cumulative_trials_on_universe": cumulative_trials,
            "holdout_polluted": polluted,
            "warning_zh": (
                f"保留集重复解封预警：当前数据集（{universe_ref}，盲测区 {holdout_start} 至 {holdout_end}）此前已被解封检验 {prior_unseals} 次"
                f"（累计尝试 {cumulative_trials} 组参数）。不因修改参数或源码清空污染记录；为防止对同一保留集反复试错，本次最高授予「谨慎观察 (WARN)」。"
                if polluted
                else None
            ),
        }
    finally:
        db.close()


def record_research_trial(
    *,
    run_kind: str,
    name_zh: str,
    kind: str,
    universe_ref: str,
    code_hash: Optional[str] = None,
    dataset_fingerprint: Optional[str] = None,
    holdout_window_key: Optional[str] = None,
    holdout_unsealed: bool = False,
    seed: int = 42,
    trials_count: int = 1,
    cost_multiplier: float = 1.0,
    status: str = "SUCCEEDED",
    verdict: Optional[str] = None,
    holdout_polluted: bool = False,
    summary_zh: Optional[str] = None,
    metrics: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Append an immutable trial record to `EngineResearchTrial` (including failed/cancelled runs)."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        uid = f"trl_{uuid.uuid4().hex[:14]}"
        row = EngineResearchTrial(
            experiment_uid=uid,
            run_kind=str(run_kind or "PORTFOLIO_BACKTEST")[:32],
            name_zh=str(name_zh or "研究实验")[:160],
            kind=str(kind or "dsl_cross_section")[:32],
            code_hash=str(code_hash)[:64] if code_hash else None,
            universe_ref=str(universe_ref or "watchlist:all")[:160],
            dataset_fingerprint=str(dataset_fingerprint)[:64] if dataset_fingerprint else None,
            holdout_window_key=str(holdout_window_key)[:220] if holdout_window_key else None,
            holdout_unsealed=bool(holdout_unsealed),
            seed=int(seed or 42),
            trials_count=max(1, int(trials_count or 1)),
            cost_multiplier=float(cost_multiplier or 1.0),
            status=str(status or "SUCCEEDED")[:24],
            verdict=str(verdict)[:32] if verdict else None,
            holdout_polluted=bool(holdout_polluted),
            summary_zh=summary_zh,
            metrics_json=json.dumps(dict(metrics), ensure_ascii=False) if metrics is not None else None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "experiment_uid": row.experiment_uid,
            "run_kind": row.run_kind,
            "status": row.status,
            "verdict": row.verdict,
            "holdout_polluted": bool(row.holdout_polluted),
            "created_at": _iso_utc(row.created_at),
        }
    except Exception as exc:
        logger.warning("Failed to append EngineResearchTrial: %s", exc)
        db.rollback()
        return {"experiment_uid": None, "status": status}
    finally:
        db.close()


def list_research_trials(
    *,
    universe_ref: Optional[str] = None,
    run_kind: Optional[str] = None,
    limit: int = 80,
) -> Dict[str, Any]:
    """List append-only research trials including failed, cancelled, and polluted runs."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineResearchTrial)
        if universe_ref:
            q = q.filter(EngineResearchTrial.universe_ref == universe_ref.strip())
        if run_kind:
            q = q.filter(EngineResearchTrial.run_kind == run_kind.strip().upper())
        rows = (
            q.order_by(EngineResearchTrial.created_at.desc(), EngineResearchTrial.id.desc())
            .limit(max(1, min(int(limit), 200)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for r in rows:
            try:
                m_obj = json.loads(r.metrics_json) if r.metrics_json else None
            except Exception:
                m_obj = None
            items.append(
                {
                    "id": r.id,
                    "experiment_uid": r.experiment_uid,
                    "run_kind": r.run_kind,
                    "name_zh": r.name_zh,
                    "kind": r.kind,
                    "code_hash": r.code_hash,
                    "universe_ref": r.universe_ref,
                    "dataset_fingerprint": r.dataset_fingerprint,
                    "holdout_window_key": r.holdout_window_key,
                    "holdout_unsealed": bool(r.holdout_unsealed),
                    "seed": r.seed,
                    "trials_count": r.trials_count,
                    "cost_multiplier": r.cost_multiplier,
                    "status": r.status,
                    "verdict": r.verdict,
                    "holdout_polluted": bool(r.holdout_polluted),
                    "summary_zh": r.summary_zh,
                    "metrics": m_obj,
                    "created_at": _iso_utc(r.created_at),
                }
            )
        return {
            "count": len(items),
            "total_parameter_trials": sum(int(x["trials_count"] or 1) for x in items),
            "polluted_count": sum(1 for x in items if x["holdout_polluted"]),
            "failed_or_cancelled_count": sum(1 for x in items if x["status"] in ("FAILED", "CANCELLED")),
            "items": items,
        }
    finally:
        db.close()
