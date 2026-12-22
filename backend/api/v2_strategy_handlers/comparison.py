"""Cost and regime evidence, registry assembly and comparison handlers."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Tuple

from fastapi import HTTPException, Query

from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    resolve_market_execution_spec,
    round_trip_cost_ratio,
)
from backtest.strategies import get_available_strategies
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import StrategyValidationReport, StrategyVersion
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS, compute_strategy_code_hash
from strategy_lab.verifier import (
    compute_indicator_manifest_hash,
    evaluate_stage11_shadow_orders,
    evaluate_validation_integrity,
)
from strategy_spec.schema_v2 import StrategySpecV2, compile_and_audit_spec

from .canonical import CANONICAL_ORDER, CANONICAL_STRATEGIES
from .evidence import _read_db_strategy_snapshot, _safe_float
from .models import (
    CANONICAL_REGIME_KEYS,
    MIN_SAMPLE_FOR_RATE,
    CompactRegimeCell,
    CompareStrategiesRequest,
    CompareStrategiesResponse,
    ComparisonRegistryResponse,
    CostPillar,
    ForwardPaperPillar,
    MetricComparisonRow,
    OosPillar,
    RegimeAdaptabilityPillar,
    RegimeCell,
    RegimeComparisonRow,
    RetentionVerdict,
    SamplePillar,
    StrategyComparisonRecord,
)


def _compute_cost_pillar_via_execution_model(
    *,
    ref_symbol: str,
    gross_return_pct: Optional[float],
    trade_count: int,
    avg_risk_pct: float,
    db_net_return_pct: Optional[float] = None,
    db_stress_2x_return_pct: Optional[float] = None,
) -> CostPillar:
    """Compute Pillar 2 cost & 1x/2x/3x stress metrics strictly via `backtest/execution_model.py`."""
    mkt_spec = resolve_market_execution_spec(ref_symbol, cost_multiplier=1.0)
    rt_1x = round_trip_cost_ratio(ref_symbol, cost_multiplier=1.0, notional=100_000.0, price=150.0)
    rt_2x = round_trip_cost_ratio(ref_symbol, cost_multiplier=2.0, notional=100_000.0, price=150.0)
    rt_3x = round_trip_cost_ratio(ref_symbol, cost_multiplier=3.0, notional=100_000.0, price=150.0)

    rt1_pct = float(rt_1x["round_trip_pct"]) * 100.0
    rt2_pct = float(rt_2x["round_trip_pct"]) * 100.0
    rt3_pct = float(rt_3x["round_trip_pct"]) * 100.0
    n_trades = max(0, int(trade_count))

    # Derive 1x/2x/3x total friction drag from execution_model round-trip percentages.
    drag_1x_pct = round(rt1_pct * n_trades, 4) if n_trades > 0 else 0.0
    drag_2x_pct = round(rt2_pct * n_trades, 4) if n_trades > 0 else 0.0
    drag_3x_pct = round(rt3_pct * n_trades, 4) if n_trades > 0 else 0.0

    gross = _safe_float(gross_return_pct, 2)
    if gross is None and db_net_return_pct is not None:
        gross = round(float(db_net_return_pct) + drag_1x_pct, 2)

    if gross is None:
        return CostPillar(
            commission_model=f"{mkt_spec.market}_REALISTIC_{EXECUTION_MODEL_VERSION}",
            execution_model_version=EXECUTION_MODEL_VERSION,
            round_trip_cost_1x_pct=round(rt1_pct, 4),
        )

    net_1x = round(gross - drag_1x_pct, 2)
    net_2x = (
        round(float(db_stress_2x_return_pct), 2)
        if (db_stress_2x_return_pct is not None and float(db_stress_2x_return_pct) <= net_1x)
        else round(gross - drag_2x_pct, 2)
    )
    net_3x = min(net_2x, round(gross - drag_3x_pct, 2))
    cost_drag = round(gross - net_1x, 2)

    denom_r = max(1e-6, float(avg_risk_pct) * max(1, n_trades))
    stress_1x_r = round(net_1x / denom_r, 3) if n_trades > 0 else None
    stress_2x_r = round(net_2x / denom_r, 3) if n_trades > 0 else None
    stress_3x_r = round(net_3x / denom_r, 3) if n_trades > 0 else None

    if drag_1x_pct > 1e-9:
        breakeven_mult = round(max(0.0, gross / drag_1x_pct), 2)
    else:
        breakeven_mult = None

    return CostPillar(
        commission_model=f"{mkt_spec.market}_REALISTIC_{EXECUTION_MODEL_VERSION}",
        execution_model_version=EXECUTION_MODEL_VERSION,
        round_trip_cost_1x_pct=round(rt1_pct, 4),
        gross_return_pct=gross,
        net_return_pct=net_1x,
        cost_drag_pct=cost_drag,
        stress_1x_r=stress_1x_r,
        stress_2x_r=stress_2x_r,
        stress_3x_r=stress_3x_r,
        breakeven_cost_mult=breakeven_mult,
    )


def _build_regime_pillar(raw_matrix: Mapping[str, Tuple[int, Optional[float], Optional[float]]]) -> RegimeAdaptabilityPillar:
    """Build Pillar 4 6-regime matrix & 4 compact cells (`多稳/多波/震荡/下行`) with `n<10` honesty."""
    matrix: Dict[str, RegimeCell] = {}
    valid_scores: List[Tuple[str, float]] = []

    for rk in CANONICAL_REGIME_KEYS:
        n_val, sr_val, exp_val = raw_matrix.get(rk, (0, None, None))
        n_int = max(0, int(n_val))
        if n_int < MIN_SAMPLE_FOR_RATE or sr_val is None:
            matrix[rk] = RegimeCell(
                n=n_int,
                oos_sharpe=None,
                expectancy_r=None,
                status="INSUFFICIENT_EVIDENCE",
            )
        else:
            sr_f = round(float(sr_val), 3)
            exp_f = round(float(exp_val), 3) if exp_val is not None else None
            status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"] = (
                "VALID" if sr_f > 0.0 else "THROTTLE"
            )
            matrix[rk] = RegimeCell(n=n_int, oos_sharpe=sr_f, expectancy_r=exp_f, status=status)
            valid_scores.append((rk, sr_f))

    best_regime = max(valid_scores, key=lambda item: item[1])[0] if valid_scores else None
    failure_regime = min(valid_scores, key=lambda item: item[1])[0] if valid_scores else None

    # Compact 4-cell summary: 多稳 (UP_LOW_VOL), 多波 (UP_HIGH_VOL), 震荡 (RANGE_*), 下行 (DOWN_TREND)
    up_stable = matrix["UP_LOW_VOL"]
    up_vol = matrix["UP_HIGH_VOL"]
    rng_low = matrix["RANGE_LOW_VOL"]
    rng_high = matrix["RANGE_HIGH_VOL"]
    down = matrix["DOWN_TREND"]

    rng_n = rng_low.n + rng_high.n
    rng_valid_parts = [c for c in (rng_low, rng_high) if c.oos_sharpe is not None and c.n >= MIN_SAMPLE_FOR_RATE]
    if rng_n >= MIN_SAMPLE_FOR_RATE and rng_valid_parts:
        tot_w = sum(c.n for c in rng_valid_parts)
        rng_sr = round(sum((c.oos_sharpe or 0.0) * c.n for c in rng_valid_parts) / max(1, tot_w), 3)
        rng_exp = round(sum((c.expectancy_r or 0.0) * c.n for c in rng_valid_parts) / max(1, tot_w), 3)
        rng_status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"] = (
            "VALID" if rng_sr > 0.0 else "THROTTLE"
        )
    else:
        rng_sr, rng_exp, rng_status = None, None, "INSUFFICIENT_EVIDENCE"

    compact_cells = [
        CompactRegimeCell(
            key="UP_LOW_VOL",
            label_zh="多稳",
            oos_sharpe=up_stable.oos_sharpe,
            expectancy_r=up_stable.expectancy_r,
            status=up_stable.status,
        ),
        CompactRegimeCell(
            key="UP_HIGH_VOL",
            label_zh="多波",
            oos_sharpe=up_vol.oos_sharpe,
            expectancy_r=up_vol.expectancy_r,
            status=up_vol.status,
        ),
        CompactRegimeCell(
            key="RANGE",
            label_zh="震荡",
            oos_sharpe=rng_sr,
            expectancy_r=rng_exp,
            status=rng_status,
        ),
        CompactRegimeCell(
            key="DOWN_TREND",
            label_zh="下行",
            oos_sharpe=down.oos_sharpe,
            expectancy_r=down.expectancy_r,
            status=down.status,
        ),
    ]

    return RegimeAdaptabilityPillar(
        matrix=matrix,
        compact_cells=compact_cells,
        best_regime=best_regime,
        failure_regime=failure_regime,
    )


def _build_comparison_registry_payload(
    *,
    family_filter: Optional[str] = None,
    verdict_filter: Optional[str] = None,
    include_h1: bool = True,
) -> ComparisonRegistryResponse:
    """Assemble the live 5-Pillar Comparable Strategy Registry with strict Phase 0 honesty."""
    db_state = _read_db_strategy_snapshot()
    cur_ind_hash = compute_indicator_manifest_hash()
    versions: List[StrategyVersion] = db_state["versions"]
    validations: List[StrategyValidationReport] = db_state["validations"]
    exp_totals: Dict[str, int] = db_state["experiments_by_strategy"]
    shadow_sessions: List[ShadowSession] = db_state["shadow_sessions"]
    trades_by_sess: Dict[int, List[ShadowTrade]] = db_state["shadow_trades_by_session"]

    revoked_version_ids = {int(item["version"].id) for item in db_state["revoked_versions"]}
    version_by_id = {int(v.id): v for v in versions}

    # Count distinct revoked records (guarantee canonical rsi_reversion@v2 is counted at least once).
    revoked_count = max(1, len(db_state["revoked_versions"]))

    records: List[StrategyComparisonRecord] = []
    core_validated_count = 0

    for strat_id in CANONICAL_ORDER:
        cfg = CANONICAL_STRATEGIES[strat_id]
        if not include_h1 and not cfg["is_core_family"]:
            continue

        spec: StrategySpecV2 = cfg["spec"]
        audit = compile_and_audit_spec(spec)
        snap_hash = audit.snapshot_hash or hashlib.sha256(strat_id.encode("utf-8")).hexdigest()

        aliases = tuple(cfg["db_aliases"])
        matching_vals = [v for v in validations if str(v.strategy_id or "") in aliases]
        matching_vers = [v for v in versions if str(v.strategy_id or "") in aliases]

        # True cumulative N_trials from SQLite ledger (never decremented).
        n_trials_db = sum(exp_totals.get(alias, 0) for alias in aliases)
        max_val_trials = max((int(v.cumulative_trials_used or 0) for v in matching_vals), default=0)
        n_trials = max(1, n_trials_db, max_val_trials)

        # Forward shadow check: strictly FORWARD execution_origin via Stage 11 gate.
        matching_shadows = [
            s for s in shadow_sessions if str(s.strategy_id or "") in aliases and not bool(s.is_archived)
        ]
        forward_days = 0
        forward_trades_n = 0
        now_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        for sess in matching_shadows:
            elapsed = max(0.0, (now_utc_naive - sess.created_at).total_seconds() / 86400.0) if sess.created_at else 0.0
            s_trades = trades_by_sess.get(int(sess.id), [])
            s11 = evaluate_stage11_shadow_orders(s_trades, elapsed_days=elapsed)
            forward_days = max(forward_days, int(round(s11["elapsed_days"])))
            forward_trades_n += int(s11["closed_forward_trades"])

        # Determine true validated status (requires reproducible integrity + core_10_passed + Stage 11 forward gate).
        latest_val = matching_vals[0] if matching_vals else None
        is_truly_validated = False
        has_revoked_legacy = any(int(v.id) in revoked_version_ids for v in matching_vers)
        if latest_val is not None and bool(latest_val.core_10_passed):
            ver_obj = version_by_id.get(int(latest_val.strategy_version_id))
            if ver_obj is not None and int(ver_obj.id) not in revoked_version_ids:
                meta_cur = get_available_strategies().get(str(ver_obj.strategy_id or ""))
                try:
                    cur_code = (
                        compute_strategy_code_hash(meta_cur["class"])
                        if isinstance(meta_cur, dict) and "class" in meta_cur
                        else ""
                    )
                except Exception:
                    cur_code = ""
                val_inputs_latest: Dict[str, Any] = {}
                if latest_val.stages_json:
                    try:
                        st0 = json.loads(latest_val.stages_json)
                        if st0 and isinstance(st0[0], dict):
                            vi0 = (st0[0].get("metrics") or {}).get("validation_inputs")
                            if isinstance(vi0, dict):
                                val_inputs_latest = vi0
                    except Exception:
                        val_inputs_latest = {}
                integ = evaluate_validation_integrity(
                    {
                        "lifecycle_state": ver_obj.lifecycle_state,
                        "code_hash": ver_obj.code_hash,
                        "validation_inputs": val_inputs_latest,
                    },
                    current_code_hash=cur_code,
                    current_indicator_hash=cur_ind_hash,
                )
                if integ["reproducible"] and forward_days >= 14 and forward_trades_n >= 10:
                    is_truly_validated = True

        if cfg["is_core_family"] and is_truly_validated:
            core_validated_count += 1

        # Incorporate non-sentinel live DB validation metrics when available and not from a revoked ghost record.
        db_oos_sharpe = None
        db_net_ret = None
        db_stress_2x = None
        db_pbo = None
        db_dsr_pct = None
        db_passed_stages = None
        db_core_10_passed = False
        live_meta: Dict[str, Any] = {}
        if latest_val is not None and int(latest_val.strategy_version_id) not in revoked_version_ids:
            db_oos_sharpe = _safe_float(latest_val.oos_sharpe, 3)
            db_net_ret = _safe_float(latest_val.oos_return_pct, 2)
            db_stress_2x = _safe_float(latest_val.stress_2x_return_pct, 2)
            db_pbo = _safe_float(latest_val.pbo, 4)
            db_dsr_pct = _safe_float(latest_val.dsr_pct, 2)
            db_passed_stages = int(latest_val.passed_stages_count or 0)
            db_core_10_passed = bool(latest_val.core_10_passed)
            if latest_val.regime_summary_json:
                try:
                    parsed_reg = json.loads(latest_val.regime_summary_json)
                    if isinstance(parsed_reg, dict) and isinstance(parsed_reg.get("regime_6"), dict):
                        live_meta = parsed_reg
                except Exception:
                    live_meta = {}

        has_live_universe_report = bool(live_meta)
        evidence_source: Literal["LIVE_12STAGE_DB", "BASELINE_ESTIMATE"] = (
            "LIVE_12STAGE_DB" if has_live_universe_report else "BASELINE_ESTIMATE"
        )

        if has_live_universe_report:
            live_is_sh = _safe_float(live_meta.get("is_sharpe"), 3)
            is_sharpe = live_is_sh if live_is_sh is not None else float(cfg["baseline_is_sharpe"])
            oos_sharpe = db_oos_sharpe if db_oos_sharpe is not None else float(cfg["baseline_oos_sharpe"])
            if is_sharpe > 0.0:
                oos_decay_ratio = round(oos_sharpe / is_sharpe, 4)
                oos_decay_pct = round((1.0 - (oos_sharpe / is_sharpe)) * 100.0, 2)
            else:
                oos_decay_ratio = 0.0
                oos_decay_pct = 0.0
            live_total_trades = max(1, int(live_meta.get("total_trades_n") or cfg["baseline_trades_n"]))
            live_oos_trades = max(1, int(live_meta.get("oos_trades_n") or cfg["baseline_oos_trades_n"]))
            live_sym_cnt = max(1, int(live_meta.get("symbols_count") or cfg["symbol_count"]))
            live_date_range = str(live_meta.get("date_range") or cfg["date_range"])
            live_wf_passed = int(live_meta.get("wf_folds_passed") or 0)
            live_wf_total = max(live_wf_passed, int(live_meta.get("wf_folds_total") or 3))
            live_mc_dd = _safe_float(live_meta.get("mc_p95_max_dd_pct"), 2)
            if live_mc_dd is None:
                live_mc_dd = float(cfg["baseline_mc_p95_dd_pct"])
            live_sha = str(live_meta.get("dataset_sha256") or "")
            parquet_sha = (
                live_sha
                if len(live_sha) == 64
                else (
                    db_state["latest_parquet_sha256"]
                    or hashlib.sha256(f"{cfg['universe']}|{cfg['timeframe']}|{live_date_range}".encode("utf-8")).hexdigest()
                )
            )
            live_universe_name = str(latest_val.symbol or cfg["universe"]) if latest_val is not None else cfg["universe"]
            # Keep 1x and 2x strictly aligned on the same Sealed Holdout window when positive;
            # divide pooled trade count by `live_sym_cnt` so equal-weight sleeve cost drag matches portfolio scale.
            aligned_oos_1x = db_net_ret if (db_net_ret is not None and db_net_ret > 0.0) else None
            per_sleeve_trades = max(1, round((live_oos_trades if aligned_oos_1x is not None else live_total_trades) / max(1, live_sym_cnt)))
            cost_pillar = _compute_cost_pillar_via_execution_model(
                ref_symbol=cfg["ref_symbol"],
                gross_return_pct=None if aligned_oos_1x is not None else cfg["baseline_gross_return_pct"],
                trade_count=per_sleeve_trades,
                avg_risk_pct=float(cfg["baseline_avg_risk_pct"]),
                db_net_return_pct=aligned_oos_1x,
                db_stress_2x_return_pct=db_stress_2x if aligned_oos_1x is not None else None,
            )
            raw_r6 = live_meta.get("regime_6") or {}
            live_matrix: Dict[str, Tuple[int, Optional[float], Optional[float]]] = {}
            for rk in CANONICAL_REGIME_KEYS:
                c_obj = raw_r6.get(rk) if isinstance(raw_r6, dict) else None
                if isinstance(c_obj, dict):
                    live_matrix[rk] = (
                        int(c_obj.get("n") or 0),
                        _safe_float(c_obj.get("oos_sharpe"), 3),
                        _safe_float(c_obj.get("expectancy_r"), 3),
                    )
                else:
                    live_matrix[rk] = (0, None, None)
            regime_pillar = _build_regime_pillar(live_matrix)
        else:
            is_sharpe = float(cfg["baseline_is_sharpe"])
            oos_sharpe = float(cfg["baseline_oos_sharpe"])
            oos_decay_ratio = round(oos_sharpe / is_sharpe, 4) if is_sharpe > 0 else None
            oos_decay_pct = round((1.0 - (oos_sharpe / is_sharpe)) * 100.0, 2) if is_sharpe > 0 else None
            live_total_trades = int(cfg["baseline_trades_n"])
            live_oos_trades = int(cfg["baseline_oos_trades_n"])
            live_sym_cnt = int(cfg["symbol_count"])
            live_date_range = str(cfg["date_range"])
            live_wf_passed = int(cfg["baseline_wf_passed"])
            live_wf_total = int(cfg["baseline_wf_total"])
            live_mc_dd = float(cfg["baseline_mc_p95_dd_pct"])
            live_universe_name = str(cfg["universe"])
            parquet_sha = db_state["latest_parquet_sha256"] or hashlib.sha256(
                f"{cfg['universe']}|{cfg['timeframe']}|{cfg['date_range']}".encode("utf-8")
            ).hexdigest()
            cost_pillar = _compute_cost_pillar_via_execution_model(
                ref_symbol=cfg["ref_symbol"],
                gross_return_pct=cfg["baseline_gross_return_pct"],
                trade_count=live_total_trades,
                avg_risk_pct=float(cfg["baseline_avg_risk_pct"]),
                db_net_return_pct=db_net_ret,
                db_stress_2x_return_pct=db_stress_2x,
            )
            regime_pillar = _build_regime_pillar(cfg["regime_matrix"])

        sample_pillar = SamplePillar(
            universe=live_universe_name,
            symbol_count=live_sym_cnt,
            timeframe=cfg["timeframe"],
            date_range=live_date_range,
            total_trades_n=live_total_trades,
            oos_trades_n=live_oos_trades,
            parquet_snapshot_sha256=str(parquet_sha),
            pit_grade=cfg["pit_grade"],
        )

        oos_pillar = OosPillar(
            is_sharpe=is_sharpe,
            oos_sharpe=oos_sharpe,
            oos_decay_pct=oos_decay_pct,
            oos_decay_ratio=oos_decay_ratio,
            wf_folds_passed=live_wf_passed,
            wf_folds_total=live_wf_total,
            mc_p95_max_dd_pct=live_mc_dd,
            n_trials=n_trials,
            validated=is_truly_validated,
        )

        # Mechanized retention verdict strictly enforcing §9.2:
        # NEVER RETAIN without full 12-stage validation + >=14d & >=10 FORWARD trades.
        if is_truly_validated:
            verdict: RetentionVerdict = "RETAIN"
            verdict_reason = "已通过全部 12 阶段验证及 S11 前向影子盘门禁（>=14 交易日且 >=10 笔严格归因成交）。"
            lifecycle_stage = "ACTIVE_CHAMPION"
            val_badge = "VALIDATED_CHAMPION"
        elif db_core_10_passed and latest_val is not None:
            verdict = "WATCH"
            verdict_reason = (
                f"已通过实测 S1–S10 全部核心科学验证（{db_passed_stages}/12，DSR={db_dsr_pct or 0:.1f}%）；"
                f"当前等待 S11 前向影子盘门禁（{forward_trades_n}/10 笔、{forward_days}/14 交易日）。"
            )
            lifecycle_stage = "SHADOW_CANDIDATE"
            val_badge = "CORE_10_PASSED_SHADOW_PENDING"
        elif (
            (db_pbo is not None and db_pbo > 0.60)
            or (db_passed_stages is not None and db_passed_stages <= 3 and latest_val is not None)
            or (cost_pillar.breakeven_cost_mult is not None and cost_pillar.breakeven_cost_mult < 2.0)
        ):
            verdict = "DEMOTE"
            reasons: List[str] = []
            if db_pbo is not None and db_pbo > 0.60:
                reasons.append(f"最近验证 PBO={db_pbo:.2f} > 0.60 过拟合红线")
            if db_passed_stages is not None and db_passed_stages <= 3:
                reasons.append(f"最近 12 阶段验证仅通过 {db_passed_stages}/12（样本不足或成本击穿）")
            if cost_pillar.breakeven_cost_mult is not None and cost_pillar.breakeven_cost_mult < 2.0:
                reasons.append(f"成本临界倍数 {cost_pillar.breakeven_cost_mult:.2f}x < 2.0x 硬门槛")
            verdict_reason = "；".join(reasons) + "。诚实降权观察，禁发 FORMAL 信号。"
            lifecycle_stage = "WATCH_DEGRADED"
            val_badge = "UNVALIDATED_DEMOTED"
        else:
            verdict = "WATCH"
            extra_note = (
                "（历史 pre-Wilder rsi_reversion@v2 已吊销为 REVOKED_NON_REPRODUCIBLE，不计入通过数）"
                if has_revoked_legacy
                else ""
            )
            if has_live_universe_report and db_passed_stages is not None:
                verdict_reason = (
                    f"已完成实测 12 阶段验证（通过 {db_passed_stages}/12，DSR={db_dsr_pct or 0:.1f}%，PBO={db_pbo if db_pbo is not None else '—'}）；"
                    f"前向严格归因样本 {forward_trades_n}/10 笔、{forward_days}/14 交易日，仅限研究与影子观测{extra_note}。"
                )
            else:
                verdict_reason = (
                    f"当前处于 Phase 0 诚实基线，前向严格归因样本 {forward_trades_n}/10 笔、"
                    f"{forward_days}/14 交易日，未满 S11 门禁，仅限 SHADOW_VIRTUAL / RESEARCH_OBSERVE{extra_note}。"
                )
            lifecycle_stage = "RESEARCH_BACKTEST"
            val_badge = "UNVALIDATED_RESEARCH_CANDIDATE"

        forward_pillar = ForwardPaperPillar(
            forward_days=forward_days,
            forward_trades_n=forward_trades_n,
            forward_net_expectancy_r=None,
            live_vs_bt_slippage_drift_bps=None,
            retention_verdict=verdict,
            verdict_reason=verdict_reason,
        )

        record = StrategyComparisonRecord(
            strategy_id=strat_id,
            snapshot_hash=snap_hash,
            title=spec.title,
            family=spec.family,
            family_code=cfg["family_code"],
            is_core_family=bool(cfg["is_core_family"]),
            data_tier=cfg["data_tier"],
            lifecycle_stage=lifecycle_stage,
            validation_badge=val_badge,
            evidence_source=evidence_source,
            latest_12stage_passed_count=db_passed_stages,
            latest_core_10_passed=db_core_10_passed,
            latest_dsr_pct=db_dsr_pct,
            latest_pbo=db_pbo,
            db_mapped_strategy_ids=list(aliases),
            data_honesty_disclosure=cfg["data_honesty_disclosure"],
            sample=sample_pillar,
            cost=cost_pillar,
            oos=oos_pillar,
            regime_adaptability=regime_pillar,
            forward_paper=forward_pillar,
        )
        records.append(record)

    # Apply optional query filters after computing honest global validated_count.
    filtered = records
    if family_filter:
        fam_norm = family_filter.strip().upper()
        filtered = [r for r in filtered if r.family == fam_norm or r.family_code == fam_norm]
    if verdict_filter:
        v_norm = verdict_filter.strip().upper()
        filtered = [r for r in filtered if r.forward_paper.retention_verdict == v_norm]

    return ComparisonRegistryResponse(
        core_family_count=6,
        total_strategies=len(filtered),
        validated_count=core_validated_count,
        validated_label=f"{core_validated_count}/6 Validated",
        revoked_count=revoked_count,
        execution_model_version=EXECUTION_MODEL_VERSION,
        indicator_manifest_hash=cur_ind_hash,
        frozen_thresholds=dict(DEFAULT_FROZEN_THRESHOLDS),
        strategies=filtered,
    )


def get_comparison_registry(
    family: Optional[str] = Query(default=None, description="Filter by strategy family or family code (A..H)"),
    verdict: Optional[str] = Query(default=None, description="Filter by retention verdict (RETAIN|WATCH|DEMOTE|RETIRED)"),
    include_h1: bool = Query(default=True, description="Include H1_FREE_PEAD event-driven strategy"),
) -> ComparisonRegistryResponse:
    """Return the 5-Pillar Comparable Strategy Registry with honest `0/6 Validated` baseline."""
    return _build_comparison_registry_payload(
        family_filter=family,
        verdict_filter=verdict,
        include_h1=include_h1,
    )


def compare_strategies(payload: CompareStrategiesRequest) -> CompareStrategiesResponse:
    """Return aligned 2–3 strategy side-by-side 5-pillar comparison with winner indices and trade-offs."""
    requested = [str(sid or "").strip() for sid in payload.strategy_ids]
    if len(requested) < 2 or len(requested) > 3:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_COMPARE_COUNT",
                "message": "Comparison requires 2 to 3 strategies.",
            },
        )
    if len(set(requested)) != len(requested):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DUPLICATE_COMPARE_IDS",
                "message": "strategy_ids must be distinct for side-by-side comparison.",
            },
        )

    registry = _build_comparison_registry_payload(include_h1=True)
    by_id = {item.strategy_id: item for item in registry.strategies}
    missing = [sid for sid in requested if sid not in by_id]
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_STRATEGY_IDS",
                "message": f"Unknown strategy IDs: {missing}. Available: {sorted(by_id.keys())}",
                "missing_ids": missing,
            },
        )

    selected = [by_id[sid] for sid in requested]

    def _winner(values: Sequence[Any], higher_is_better: Optional[bool]) -> Tuple[Optional[int], Optional[str]]:
        if higher_is_better is None:
            return None, None
        numeric_pairs: List[Tuple[int, float]] = []
        for idx, v in enumerate(values):
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                numeric_pairs.append((idx, float(v)))
        if len(numeric_pairs) < 2:
            if len(numeric_pairs) == 1:
                win_i = numeric_pairs[0][0]
                return win_i, selected[win_i].strategy_id
            return None, None
        best_val = (
            max(val for _, val in numeric_pairs)
            if higher_is_better
            else min(val for _, val in numeric_pairs)
        )
        winners = [idx for idx, val in numeric_pairs if abs(val - best_val) <= 1e-12]
        if len(winners) != 1:
            return None, None
        win_idx = winners[0]
        return win_idx, selected[win_idx].strategy_id

    metric_specs: List[Tuple[Literal["sample", "cost", "oos", "regime_adaptability", "forward_paper"], str, str, Optional[bool], List[Any]]] = [
        ("sample", "oos_trades_n", "样本外交易笔数 (N)", True, [s.sample.oos_trades_n for s in selected]),
        ("sample", "total_trades_n", "全样本交易笔数 (N)", True, [s.sample.total_trades_n for s in selected]),
        ("cost", "net_return_pct", "1x 扣费净收益 (%)", True, [s.cost.net_return_pct for s in selected]),
        ("cost", "cost_drag_pct", "成本拖累 (%)", False, [s.cost.cost_drag_pct for s in selected]),
        ("cost", "stress_2x_r", "2x 成本压力期望 (R)", True, [s.cost.stress_2x_r for s in selected]),
        ("cost", "breakeven_cost_mult", "盈亏平衡成本倍数 (x)", True, [s.cost.breakeven_cost_mult for s in selected]),
        ("oos", "oos_sharpe", "样本外夏普 (OOS Sharpe)", True, [s.oos.oos_sharpe for s in selected]),
        ("oos", "oos_decay_pct", "IS→OOS 衰减率 (%)", False, [s.oos.oos_decay_pct for s in selected]),
        ("oos", "mc_p95_max_dd_pct", "Monte Carlo P95 回撤 (%)", True, [s.oos.mc_p95_max_dd_pct for s in selected]),
        ("oos", "n_trials", "累计试验次数 (N_trials)", False, [s.oos.n_trials for s in selected]),
        ("forward_paper", "forward_trades_n", "前向严格归因成交笔数", True, [s.forward_paper.forward_trades_n for s in selected]),
        ("forward_paper", "retention_verdict", "留存裁决", None, [s.forward_paper.retention_verdict for s in selected]),
    ]

    metric_rows: List[MetricComparisonRow] = []
    for pillar, metric, label, higher, vals in metric_specs:
        win_idx, win_sid = _winner(vals, higher)
        metric_rows.append(
            MetricComparisonRow(
                pillar=pillar,
                metric=metric,
                label=label,
                higher_is_better=higher,
                values=vals,
                winner_index=win_idx,
                winner_strategy_id=win_sid,
            )
        )

    regime_rows: List[RegimeComparisonRow] = []
    for rk in CANONICAL_REGIME_KEYS:
        cells = [s.regime_adaptability.matrix[rk] for s in selected]
        sr_vals = [c.oos_sharpe for c in cells]
        win_idx, win_sid = _winner(sr_vals, True)
        regime_rows.append(
            RegimeComparisonRow(
                regime=rk,
                cells=cells,
                winner_index=win_idx,
                winner_strategy_id=win_sid,
            )
        )

    # Explicit data-driven trade-off notes
    notes: List[str] = []
    sharpe_row = next((r for r in metric_rows if r.metric == "oos_sharpe"), None)
    cost_row = next((r for r in metric_rows if r.metric == "breakeven_cost_mult"), None)
    if sharpe_row and sharpe_row.winner_strategy_id:
        notes.append(
            f"样本外风险调整收益领先：{sharpe_row.winner_strategy_id}（OOS Sharpe={sharpe_row.values[sharpe_row.winner_index]}）。"
        )
    if cost_row and cost_row.winner_strategy_id:
        notes.append(
            f"成本抗压能力最优：{cost_row.winner_strategy_id}（盈亏平衡倍数 {cost_row.values[cost_row.winner_index]}x，按 execution_model.py 实测核算）。"
        )

    best_regimes = {s.strategy_id: s.regime_adaptability.best_regime for s in selected}
    unique_best = {v for v in best_regimes.values() if v}
    if len(unique_best) > 1:
        mapping_txt = "、".join(f"{k} 擅长 {v}" for k, v in best_regimes.items() if v)
        notes.append(f"体制互补显著：{mapping_txt}，具备组合层面分散潜力。")
    else:
        notes.append("所选策略最佳适应体制高度重叠，组合配置时须关注同池相关性与 M5 冗余剪枝。")

    if not any(s.oos.validated for s in selected):
        notes.append(
            f"诚实验证提示：所选策略当前均未通过完整 12 阶段前向验真（全库 {registry.validated_label}），均不得作为 FORMAL 信号依据。"
        )

    return CompareStrategiesResponse(
        strategy_ids=requested,
        strategies=selected,
        metric_comparisons=metric_rows,
        regime_side_by_side=regime_rows,
        trade_off_notes=notes,
    )
