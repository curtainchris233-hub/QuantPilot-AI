"""Factor study requests, execution and saved experiments."""

from __future__ import annotations

import json
import uuid
from typing import Any, Callable, Dict, List, Mapping, Optional

import database
from engine.factors.catalog import FACTOR_META_BY_ID
from engine.portfolio_backtester import prepare_portfolio_data
from engine.universe_resolver import resolve_universe
from models.engine_models import EngineFactorExperiment

from .ic_analyzer import evaluate_factors_cross_section
from .trials import _iso_utc, compute_dataset_fingerprint, record_research_trial


def execute_factor_study_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 45,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve universe/bars, run cross-sectional factor study, log trial, and optionally save study."""
    from engine.portfolio_runner import _fetch_bars_parallel

    raw_fids = payload.get("factor_ids") or ["ret_20d", "volatility_20d", "cmf_20"]
    if isinstance(raw_fids, str):
        raw_fids = [x.strip() for x in raw_fids.split(",") if x.strip()]
    factor_ids = [str(f).strip() for f in raw_fids if str(f).strip() in FACTOR_META_BY_ID][:8]
    if not factor_ids:
        raise ValueError("请至少选择 1 个有效因子（如 ret_20d、volatility_20d、cmf_20）。")

    universe_ref_in = str(payload.get("universe_ref") or payload.get("universe") or "group:00｜核心投资池").strip()
    period = str(payload.get("period") or "2y").strip().lower()
    if period not in ("6mo", "1y", "2y", "3y", "5y", "10y"):
        period = "2y"
    max_syms = max(3, min(int(payload.get("max_symbols") or max_symbols_cap), max_symbols_cap))
    custom_syms = payload.get("custom_symbols") or payload.get("symbols")
    if isinstance(custom_syms, str):
        custom_syms = [s.strip() for s in custom_syms.replace(";", ",").split(",") if s.strip()]

    bars_override = payload.get("bars_by_symbol")
    if isinstance(bars_override, Mapping) and bars_override:
        bars_map = {str(k).strip().upper(): list(v) for k, v in bars_override.items() if v}
        norm_ref = universe_ref_in
        label_zh = str(payload.get("universe_label_zh") or f"自定义数据池 ({len(bars_map)} 只)")
    else:
        syms, norm_ref, label_zh, _ = resolve_universe(
            universe_ref=universe_ref_in,
            custom_symbols=custom_syms if isinstance(custom_syms, list) else None,
            max_symbols=max_syms,
        )
        if not syms:
            raise ValueError(f"标的池「{label_zh}」为空，无法运行因子检验。")
        if progress_cb is not None:
            progress_cb(0, 3, "FETCHING_MARKET_DATA")
        if cancel_check is not None and cancel_check():
            raise InterruptedError("FACTOR_STUDY_CANCELLED")
        bars_map = _fetch_bars_parallel(syms, period=period)

    if not bars_map:
        raise ValueError("未能获取到足够的历史日线数据，请检查行情连接或切换其他分组。")

    prepared = prepare_portfolio_data(
        bars_map,
        min_bars_per_symbol=int(payload.get("min_bars_per_symbol") or 25),
    )
    if progress_cb is not None:
        progress_cb(1, 3, "EVALUATING_FACTORS")

    report = evaluate_factors_cross_section(
        prepared,
        factor_ids=factor_ids,
        universe_ref=norm_ref,
        universe_label_zh=label_zh,
        primary_horizon=int(payload.get("primary_horizon") or 5),
        quantiles=int(payload.get("quantiles") or 5),
        rebalance_days=int(payload.get("rebalance_days") or 5),
        min_cross_section=int(payload.get("min_cross_section") or 4),
        start_date=payload.get("start_date"),
        end_date=payload.get("end_date"),
        pit_fundamentals_by_symbol=payload.get("pit_fundamentals_by_symbol")
        if isinstance(payload.get("pit_fundamentals_by_symbol"), Mapping)
        else None,
    )

    ds_fp = compute_dataset_fingerprint(norm_ref, sorted(prepared.ohlcv_by_symbol.keys()), prepared.all_dates)
    study_name = str(payload.get("name_zh") or "").strip() or f"{label_zh} · {len(factor_ids)}因子检验"
    trial_rec = record_research_trial(
        run_kind="FACTOR_STUDY",
        name_zh=study_name,
        kind="factor_lab",
        universe_ref=norm_ref,
        dataset_fingerprint=ds_fp,
        trials_count=len(factor_ids),
        status="SUCCEEDED",
        verdict=report["lifecycle_state"],
        summary_zh=report["summary_plain_zh"],
        metrics={
            "factors": [
                {
                    "factor_id": f["factor_id"],
                    "mean_ic_aligned": f["mean_ic_aligned"],
                    "ic_ir": f["ic_ir"],
                    "lifecycle_state": f["lifecycle_state"],
                }
                for f in report["factors"]
            ]
        },
    )
    report["trial_uid"] = trial_rec.get("experiment_uid")

    if bool(payload.get("save_study", False)):
        saved = _save_factor_experiment_row(study_name, report)
        report["saved_experiment_id"] = saved["id"]
        report["experiment_uid"] = saved["experiment_uid"]

    if progress_cb is not None:
        progress_cb(3, 3, "COMPLETED")
    return report


def _save_factor_experiment_row(name_zh: str, report: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        uid = f"fexp_{uuid.uuid4().hex[:12]}"
        fids = [f["factor_id"] for f in (report.get("factors") or [])]
        row = EngineFactorExperiment(
            experiment_uid=uid,
            name_zh=name_zh[:160],
            universe_ref=str(report.get("universe_ref") or "")[:160],
            universe_label_zh=str(report.get("universe_label_zh") or "")[:160],
            factor_ids_json=json.dumps(fids, ensure_ascii=False),
            primary_horizon=int(report.get("primary_horizon") or 5),
            quantiles=int(report.get("quantiles_requested") or 5),
            rebalance_days=int(report.get("rebalance_days") or 5),
            start_date=report.get("start_date"),
            end_date=report.get("end_date"),
            symbols_evaluated=int(report.get("symbols_evaluated") or 0),
            lifecycle_state=str(report.get("lifecycle_state") or "WATCH")[:32],
            summary_plain_zh=str(report.get("summary_plain_zh") or ""),
            report_json=json.dumps(dict(report), ensure_ascii=False),
            draft_dsl_json=json.dumps(report["suggested_dsl_draft"], ensure_ascii=False)
            if report.get("suggested_dsl_draft")
            else None,
            is_archived=False,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {"id": row.id, "experiment_uid": row.experiment_uid}
    finally:
        db.close()


def list_saved_factor_studies(limit: int = 30) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        rows = (
            db.query(EngineFactorExperiment)
            .filter(EngineFactorExperiment.is_archived == False)  # noqa: E712
            .order_by(EngineFactorExperiment.created_at.desc(), EngineFactorExperiment.id.desc())
            .limit(max(1, min(int(limit), 100)))
            .all()
        )
        items: List[Dict[str, Any]] = []
        for r in rows:
            try:
                fids = json.loads(r.factor_ids_json or "[]")
            except Exception:
                fids = []
            try:
                draft = json.loads(r.draft_dsl_json) if r.draft_dsl_json else None
            except Exception:
                draft = None
            items.append(
                {
                    "id": r.id,
                    "experiment_uid": r.experiment_uid,
                    "name_zh": r.name_zh,
                    "universe_ref": r.universe_ref,
                    "universe_label_zh": r.universe_label_zh,
                    "factor_ids": fids,
                    "primary_horizon": r.primary_horizon,
                    "quantiles": r.quantiles,
                    "rebalance_days": r.rebalance_days,
                    "start_date": r.start_date,
                    "end_date": r.end_date,
                    "symbols_evaluated": r.symbols_evaluated,
                    "lifecycle_state": r.lifecycle_state,
                    "summary_plain_zh": r.summary_plain_zh,
                    "suggested_dsl_draft": draft,
                    "created_at": _iso_utc(r.created_at),
                }
            )
        return {"count": len(items), "items": items}
    finally:
        db.close()


def delete_saved_factor_study(study_id: int) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineFactorExperiment).filter(EngineFactorExperiment.id == int(study_id)).first()
        if row is None:
            raise LookupError("未找到该因子研究记录。")
        row.is_archived = True
        db.commit()
        return {"deleted": True, "id": int(study_id)}
    finally:
        db.close()
