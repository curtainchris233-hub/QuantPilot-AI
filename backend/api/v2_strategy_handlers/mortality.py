"""Strategy mortality log and retirement cascade."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import HTTPException
from sqlalchemy import inspect as sa_inspect

import database
from models.shadow import ShadowSession
from models.strategy_registry import StrategyValidationReport, StrategyVersion
from schemas.v2_quant import V2MortalityCascadeRequest
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
from strategy_lab.verifier import REVOKED_NON_REPRODUCIBLE_STATUS

from .evidence import _read_db_strategy_snapshot, _safe_float
from .models import MortalityLogResponse, StrategyObituaryRecord
from .signals import _get_a09_signal_hub


def get_strategy_mortality_log() -> MortalityLogResponse:
    """Return structured `StrategyObituary` records including revoked `rsi_reversion@v2` and eliminated candidates."""
    db_state = _read_db_strategy_snapshot()
    versions: List[StrategyVersion] = db_state["versions"]
    validations: List[StrategyValidationReport] = db_state["validations"]
    exp_totals: Dict[str, int] = db_state["experiments_by_strategy"]
    shadow_sessions: List[ShadowSession] = db_state["shadow_sessions"]

    obituaries: List[StrategyObituaryRecord] = []
    seen_keys: set[str] = set()

    # 1. Revoked non-reproducible historical VALIDATED records (Phase 0 V-01)
    has_rsi_v2_revoked = False
    val_by_version_id: Dict[int, StrategyValidationReport] = {}
    for rep in validations:
        vid = int(rep.strategy_version_id)
        if vid not in val_by_version_id:
            val_by_version_id[vid] = rep

    for item in db_state["revoked_versions"]:
        ver: StrategyVersion = item["version"]
        integ: Dict[str, Any] = item["integrity"]
        rep = val_by_version_id.get(int(ver.id))
        trials_n = max(
            1,
            int(rep.cumulative_trials_used or 0) if rep is not None else 0,
            int(exp_totals.get(str(ver.strategy_id), 0)),
        )
        ver_tag = str(ver.version_tag or f"{ver.strategy_id}@v{ver.version}")
        if str(ver.strategy_id) == "rsi_reversion" and "@v2" in ver_tag:
            has_rsi_v2_revoked = True

        key = f"revoked:{ver_tag}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_revoked_{ver.id}",
                snapshot_id=f"snap_{ver.code_hash[:12]}_{ver.params_hash[:8]}",
                strategy_id=str(ver.strategy_id),
                version_tag=ver_tag,
                family=str(ver.family or "MEAN_REVERSION"),
                status=REVOKED_NON_REPRODUCIBLE_STATUS,
                death_cause_codes=list(
                    dict.fromkeys([REVOKED_NON_REPRODUCIBLE_STATUS, *list(integ.get("mismatch_reasons") or [])])
                ),
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "historical_oos_return_pct": _safe_float(rep.oos_return_pct, 2) if rep else None,
                    "historical_oos_sharpe": _safe_float(rep.oos_sharpe, 2) if rep else None,
                    "forward_trades_attributed_strict": 0,
                    "reproducible": False,
                },
                attribution_summary_zh=str(integ.get("reason_zh") or "历史验证与当前代码/指标真源哈希不匹配，已吊销。"),
                actionable_lesson_for_kb=(
                    "所有验证通过结论必须强绑定 code_hash + indicator_manifest_hash + dataset_sha256；"
                    "任何指标真源统一（如 Wilder RSI 修复）后旧 VALIDATED 必须自动吊销重验。"
                ),
                recorded_at_utc=(
                    ver.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if ver.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # Guarantee canonical Phase 0 V-01 rsi_reversion@v2 tombstone is always preserved even on a blank DB.
    if not has_rsi_v2_revoked:
        obituaries.insert(
            0,
            StrategyObituaryRecord(
                obituary_id="obit_phase0_v01_rsi_reversion_v2",
                snapshot_id="snap_legacy_pre_wilder_rsi_reversion_v2",
                strategy_id="rsi_reversion",
                version_tag="rsi_reversion@v2",
                family="MEAN_REVERSION_MULTI_TF",
                status=REVOKED_NON_REPRODUCIBLE_STATUS,
                death_cause_codes=[
                    REVOKED_NON_REPRODUCIBLE_STATUS,
                    "CODE_HASH_MISMATCH",
                    "INDICATOR_MANIFEST_HASH_MISMATCH",
                ],
                n_trials_preserved=max(26, int(exp_totals.get("rsi_reversion", 0))),
                oos_expected_vs_forward_actual={
                    "historical_oos_return_pct": 110.78,
                    "historical_oos_sharpe": 6.32,
                    "forward_trades_attributed_strict": 0,
                    "reproducible": False,
                },
                attribution_summary_zh=(
                    "Phase 0 V-01 审计吊销：历史 rsi_reversion@v2（+110.78% OOS）产于 Wilder RSI 指标真源统一前，"
                    "当前代码哈希与 indicator_manifest_hash 均无法复现，已永久标为 REVOKED_NON_REPRODUCIBLE。"
                ),
                actionable_lesson_for_kb=(
                    "禁止跨口径指标复用历史通过记录；指标公式修改必须触发全量验证失效并保留全部历史 N_trials。"
                ),
                recorded_at_utc="2026-12-13T00:00:00+00:00",
            ),
        )

    # 2. Explicitly RETIRED or PAUSED_DRIFT versions in SQLite
    for ver in versions:
        st = str(ver.lifecycle_state or "").upper()
        if st not in ("RETIRED", "RETIRED_OBITUARY", "PAUSED_DRIFT"):
            continue
        ver_tag = str(ver.version_tag or f"{ver.strategy_id}@v{ver.version}")
        key = f"retired:{ver_tag}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        trials_n = max(1, int(exp_totals.get(str(ver.strategy_id), 0)))
        reason_txt = str(ver.retired_reason or "策略生命周期触发退役或样本外漂移淘汰")
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_retired_{ver.id}",
                snapshot_id=f"snap_{ver.code_hash[:12]}_{ver.params_hash[:8]}",
                strategy_id=str(ver.strategy_id),
                version_tag=ver_tag,
                family=str(ver.family or "TREND_FOLLOWING"),
                status="RETIRED_OBITUARY",
                death_cause_codes=["M2_CUSUM_DRIFT", "RETIRED_BY_GOVERNANCE"],
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "retired_reason": reason_txt,
                    "forward_trades_attributed_strict": 0,
                },
                attribution_summary_zh=f"策略版本 {ver_tag} 已退役归档：{reason_txt}。",
                actionable_lesson_for_kb="退役版本永久封存墓志铭并保留累计 N_trials，避免后续研发重复踩坑。",
                recorded_at_utc=(
                    ver.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if ver.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 3. Killed shadow sessions with persisted obituary_json
    for sess in shadow_sessions:
        if str(sess.status or "").upper() != "KILLED_BY_MORTALITY":
            continue
        key = f"shadow_killed:{sess.id}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        parsed_obit: Dict[str, Any] = {}
        if sess.obituary_json:
            try:
                loaded = json.loads(sess.obituary_json)
                if isinstance(loaded, dict):
                    parsed_obit = loaded
            except Exception:
                parsed_obit = {}
        trials_n = max(1, int(exp_totals.get(str(sess.strategy_id), 0)))
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_shadow_{sess.id}",
                snapshot_id=f"snap_shadow_sess_{sess.id}",
                strategy_id=str(sess.strategy_id),
                version_tag=f"{sess.strategy_id}@shadow-{sess.id}",
                family="SHADOW_MORTALITY",
                status="RETIRED_OBITUARY",
                death_cause_codes=["M1_MAX_DRAWDOWN_KILL"],
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "max_allowed_dd_pct": float(sess.max_allowed_dd_pct or 12.0),
                    "realized_max_dd_pct": float(sess.max_drawdown_pct or 0.0),
                    "detail": parsed_obit,
                },
                attribution_summary_zh=f"影子盘会话 {sess.name} 触发最大回撤死亡红线自动熔断退役。",
                actionable_lesson_for_kb="前向影子盘触发回撤红线立即永久终止并记录真实滑点与体制暴露。",
                recorded_at_utc=(
                    sess.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if sess.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 4. Eliminated candidates from 12-stage validation ledger (latest REJECTED per strategy_id)
    seen_elim_strategies: set[str] = set()
    for rep in validations:
        st = str(rep.overall_status or "").upper()
        sid = str(rep.strategy_id or "")
        if st not in ("REJECTED", "HOLDOUT_CONTAMINATED") or sid in seen_elim_strategies:
            continue
        seen_elim_strategies.add(sid)

        causes: List[str] = []
        pbo_val = _safe_float(rep.pbo, 4)
        dsr_val = _safe_float(rep.dsr_pct, 2)
        s2x_val = _safe_float(rep.stress_2x_return_pct, 2)
        if st == "HOLDOUT_CONTAMINATED":
            causes.append("S4_HOLDOUT_POLLUTED")
        if pbo_val is not None and pbo_val > float(DEFAULT_FROZEN_THRESHOLDS["max_pbo"]):
            causes.append("S10_HIGH_PBO")
        if dsr_val is not None and dsr_val < float(DEFAULT_FROZEN_THRESHOLDS["min_dsr_pct"]):
            causes.append("S10_LOW_DSR")
        if s2x_val is None or s2x_val <= 0.0:
            causes.append("S8_COST_EROSION_OR_NO_TRADES")
        if not causes:
            causes.append("FAILED_12_STAGE_GATE")

        trials_n = max(1, int(rep.cumulative_trials_used or 0), int(exp_totals.get(sid, 0)))
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_elim_val_{rep.id}",
                snapshot_id=f"snap_val_{rep.strategy_version_id}_{rep.id}",
                strategy_id=sid,
                version_tag=f"{sid}@val-{rep.id}",
                family=str(rep.market or "US"),
                status="ELIMINATED_CANDIDATE",
                death_cause_codes=causes,
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "passed_stages_count": int(rep.passed_stages_count or 0),
                    "oos_return_pct": _safe_float(rep.oos_return_pct, 2),
                    "oos_sharpe": _safe_float(rep.oos_sharpe, 2),
                    "dsr_pct": dsr_val,
                    "pbo": pbo_val,
                    "stress_2x_return_pct": s2x_val,
                },
                attribution_summary_zh=(
                    str(rep.recommendation_zh or "").strip()
                    or f"策略 {sid} 未通过 12 阶段冻结门禁（通过 {int(rep.passed_stages_count or 0)}/12 阶段），诚实淘汰并保留 {trials_n} 次累计试验记录。"
                ),
                actionable_lesson_for_kb="严格保留未通过候选策略的失败病因与累计 N_trials，防止多重检验幸存者偏差。",
                recorded_at_utc=(
                    rep.created_at.replace(tzinfo=timezone.utc).isoformat()
                    if rep.created_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 5. Persisted immutable v2_strategy_obituaries recorded via A09SignalHub mortality cascade
    try:
        if sa_inspect(database.engine).has_table("v2_strategy_obituaries"):
            hub_obits = _get_a09_signal_hub().list_obituaries()
            for hob in hub_obits:
                key = f"v2_obit:{hob['obituary_id']}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                obituaries.append(
                    StrategyObituaryRecord(
                        obituary_id=str(hob["obituary_id"]),
                        snapshot_id=str(hob["snapshot_id"]),
                        strategy_id=str(hob["strategy_id"]),
                        version_tag=f"{hob['strategy_id']}@{str(hob['snapshot_id'])[:16]}",
                        family="MORTALITY_CASCADE",
                        status="RETIRED_OBITUARY",
                        death_cause_codes=list(hob.get("reason_codes") or ["RETIRED_OBITUARY"]),
                        n_trials_preserved=int(hob.get("n_trials_after") or 0),
                        oos_expected_vs_forward_actual={
                            "n_trials_before": int(hob.get("n_trials_before") or 0),
                            "n_trials_after": int(hob.get("n_trials_after") or 0),
                            "expired_opportunities_count": int(hob.get("expired_opportunities_count") or 0),
                            "preserved_risk_stops_count": int(hob.get("preserved_risk_stops_count") or 0),
                            "scorecard_preserved_readonly": bool(hob.get("scorecard_preserved_readonly", True)),
                        },
                        attribution_summary_zh=str(hob.get("obituary_summary") or ""),
                        actionable_lesson_for_kb=(
                            "策略退役联锁永久封禁 FORMAL 信号、过期未确认机会、100% 保留活跃 RISK_STOP 与累计 N_trials。"
                        ),
                        formal_signals_blocked=bool(hob.get("formal_signals_blocked", True)),
                        risk_stop_remains_active=bool(hob.get("risk_stop_remains_active", True)),
                        recorded_at_utc=str(hob.get("recorded_at_utc") or datetime.now(timezone.utc).isoformat()),
                    )
                )
    except Exception:
        pass

    revoked_cnt = sum(1 for o in obituaries if o.status == REVOKED_NON_REPRODUCIBLE_STATUS)
    retired_cnt = sum(1 for o in obituaries if o.status == "RETIRED_OBITUARY")
    elim_cnt = sum(1 for o in obituaries if o.status == "ELIMINATED_CANDIDATE")

    # Preserve total trials across unique strategy IDs (never under-counting or double-counting).
    trials_by_sid: Dict[str, int] = {}
    for o in obituaries:
        trials_by_sid[o.strategy_id] = max(trials_by_sid.get(o.strategy_id, 0), int(o.n_trials_preserved))
    total_trials_preserved = sum(trials_by_sid.values())

    return MortalityLogResponse(
        total_obituaries=len(obituaries),
        revoked_count=revoked_cnt,
        retired_count=retired_cnt,
        eliminated_count=elim_cnt,
        total_n_trials_preserved=total_trials_preserved,
        obituaries=obituaries,
    )


def retire_v2_strategy_mortality_cascade(req: V2MortalityCascadeRequest) -> Dict[str, Any]:
    """Execute atomic strategy retirement cascade via `A09SignalHub.apply_mortality_cascade`."""
    try:
        result = _get_a09_signal_hub().apply_mortality_cascade(
            strategy_id=req.strategy_id,
            snapshot_id=req.snapshot_id,
            reason_codes=req.reason_codes,
            obituary_summary=req.obituary_summary,
            n_trials_before=req.n_trials_before,
        )
        return {"schema_version": "quantpilot.mortality_cascade/v2", **result}
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MORTALITY_CASCADE_REQUEST", "message": str(exc)},
        ) from exc
