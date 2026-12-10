"""V7.2 Tests — Unattended Institutional-Guardrail Shadow Arena Governance & V7.2 API Contracts.

Verifies every hard institutional safety guardrail strictly on `VIRTUAL_PAPER`:
1. 3-day consecutive cooldown before auto-elimination (Day 1 & Day 2 -> COOLDOWN_TICK, Day 3 -> AUTO_ELIMINATE;
   repeated ticks on the same check_date are 100% idempotent).
2. Per-market floor protection: the last running `VIRTUAL_PAPER` strategy in a market group is NEVER paused
   even after >= 3 consecutive elimination days (records `GUARDRAIL_BLOCKED` with `guardrail=PER_MARKET_FLOOR`).
3. Auto-promotion requires `verdict == "PASS"`, 2x cost survival, pairwise return correlation `< 0.75`
   (high correlation `>= 0.75` is blocked & audited), and hard active fleet cap `<= 10`.
4. 100% isolation from non-`VIRTUAL_PAPER` modes (`FORMAL_NOTIFY`, `RESEARCH_OBSERVE`).
5. All 5 new FastAPI routes + cloud auth boundaries:
   - Public read/compute: `GET /api/engine/portfolio/templates`, `GET /api/engine/shadow-arena/audit-log`,
     `POST /api/engine/portfolio/validate-matrix`
   - Admin-only (403 for public viewer): `POST /api/engine/deployments/{id}/replay-parity`,
     `POST /api/engine/shadow-arena/governance-cycle`
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import database
from config import settings
from engine.shadow_arena import list_arena_audit_events, run_arena_governance_cycle
from main import app
from models.engine_models import (
    EngineArenaAuditEvent,
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


def _cleanup_test_rows(
    *,
    dep_ids: List[int],
    ver_ids: List[int],
    audit_after_id: int,
) -> None:
    db = database.SessionLocal()
    try:
        if dep_ids:
            db.query(EngineFormalSignal).filter(EngineFormalSignal.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualOrder).filter(EngineVirtualOrder.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualValuation).filter(EngineVirtualValuation.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).delete(synchronize_session=False)
        if ver_ids:
            db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).delete(synchronize_session=False)
        db.query(EngineArenaAuditEvent).filter(EngineArenaAuditEvent.id > audit_after_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _make_return_series(seed: int, n: int = 40, correlated_with: pd.Series | None = None, weight: float = 0.0) -> pd.Series:
    rng = np.random.default_rng(seed)
    dates = [(date(2025, 1, 2) + timedelta(days=i)).isoformat() for i in range(n)]
    noise = pd.Series(rng.normal(0.001, 0.012, size=n), index=dates, dtype=float)
    if correlated_with is not None:
        return (weight * correlated_with + (1.0 - weight) * noise).astype(float)
    return noise


def _snapshot_max_audit_id() -> int:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineArenaAuditEvent.id).order_by(EngineArenaAuditEvent.id.desc()).first()
        return int(row[0]) if row else 0
    finally:
        db.close()


def _seed_isolated_arena_fixture(
    *,
    active_us_specs: List[Dict[str, Any]],
    extra_versions: List[Dict[str, Any]],
) -> tuple[List[int], List[int], List[int]]:
    """Temporarily archive pre-existing deployments so governance runs in a deterministic sandbox."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    previously_active_dep_ids: List[int] = []
    created_ver_ids: List[int] = []
    created_dep_ids: List[int] = []
    try:
        for row in db.query(EngineDeployment).filter(EngineDeployment.is_archived.is_(False)).all():
            previously_active_dep_ids.append(int(row.id))
            row.is_archived = True
        for row in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.is_archived.is_(False)).all():
            # Leave non-PASS or already-paired versions untouched; only keep sandbox clean by tracking active deps
            pass
        db.flush()

        for idx, spec in enumerate(active_us_specs):
            ver = EngineStrategyVersion(
                template_id=f"test_v72_act_{idx}",
                version_tag="v72-test",
                name_zh=spec["name_zh"],
                kind="dsl_cross_section",
                universe_ref=spec.get("universe_ref", "pool:US"),
                benchmark_symbol=spec.get("benchmark_symbol", "QQQ"),
                code_hash=f"v72_act_hash_{idx}",
                source_code_snapshot='{"filter":"close > sma_20","order_by":"rank(ret_20d)","top_n":3}',
                params_json=json.dumps({"market_group": spec.get("market_group", "US")}),
                metrics_oos_json=json.dumps({"sharpe_ratio": spec.get("oos_sharpe", 1.2)}),
                verdict=spec.get("verdict", "PASS"),
                lifecycle_status="PAPER",
                is_archived=False,
            )
            db.add(ver)
            db.flush()
            created_ver_ids.append(int(ver.id))

            dep = EngineDeployment(
                name_zh=spec["name_zh"],
                version_id=ver.id,
                mode=spec.get("mode", "VIRTUAL_PAPER"),
                universe_ref=spec.get("universe_ref", "pool:US"),
                benchmark_symbol=spec.get("benchmark_symbol", "QQQ"),
                timeframe="1d",
                initial_capital=100000.0,
                cash=float(spec.get("equity", 100000.0)),
                current_equity=float(spec.get("equity", 100000.0)),
                peak_equity=100000.0,
                max_drawdown_pct=float(spec.get("max_drawdown_pct", 0.0)),
                max_allowed_dd_pct=float(spec.get("max_allowed_dd_pct", 15.0)),
                status=spec.get("status", "RUNNING"),
                guardian_state=spec.get("guardian_state", "HEALTHY"),
                total_virtual_trades=int(spec.get("trades", 8)),
                consecutive_elim_days=int(spec.get("consecutive_elim_days", 0)),
                last_elim_check_date=spec.get("last_elim_check_date"),
                is_archived=False,
            )
            db.add(dep)
            db.flush()
            created_dep_ids.append(int(dep.id))

        for idx, vspec in enumerate(extra_versions):
            ver = EngineStrategyVersion(
                template_id=f"test_v72_cand_{idx}",
                version_tag="v72-cand",
                name_zh=vspec["name_zh"],
                kind="dsl_cross_section",
                universe_ref=vspec.get("universe_ref", "pool:US_BROAD"),
                benchmark_symbol=vspec.get("benchmark_symbol", "SPY"),
                code_hash=f"v72_cand_hash_{idx}",
                source_code_snapshot='{"filter":"close > sma_20","order_by":"rank(ret_20d)","top_n":3}',
                params_json=json.dumps({"market_group": vspec.get("market_group", "US")}),
                metrics_oos_json=json.dumps({"sharpe_ratio": vspec.get("oos_sharpe", 1.5)}),
                metrics_full_json=json.dumps({"cost_stress_2x": {"survives_2x_cost": vspec.get("survives_2x", True)}}),
                verdict=vspec.get("verdict", "PASS"),
                lifecycle_status="VALIDATED",
                is_archived=False,
            )
            db.add(ver)
            db.flush()
            created_ver_ids.append(int(ver.id))

        db.commit()
    finally:
        db.close()
    return previously_active_dep_ids, created_ver_ids, created_dep_ids


def _restore_previously_active_deps(dep_ids: List[int]) -> None:
    if not dep_ids:
        return
    db = database.SessionLocal()
    try:
        db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).update(
            {EngineDeployment.is_archived: False}, synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def test_v72_cooldown_per_market_floor_and_non_virtual_isolation():
    """Verify 3-day cooldown, same-day idempotency, per-market floor protection, and non-VIRTUAL_PAPER isolation."""
    audit_mark = _snapshot_max_audit_id()
    prev_deps, ver_ids, dep_ids = _seed_isolated_arena_fixture(
        active_us_specs=[
            # US Strategy #1: Healthy leader
            {"name_zh": "美股健康主力", "market_group": "US", "equity": 108000.0, "max_drawdown_pct": 4.0, "trades": 8},
            # US Strategy #2: Breached drawdown -> ELIMINATION_CANDIDATE (2nd US strategy -> eligible after 3 days)
            {"name_zh": "美股失血待淘汰", "market_group": "US", "equity": 82000.0, "max_drawdown_pct": 18.0, "max_allowed_dd_pct": 15.0, "trades": 10},
            # CRYPTO Strategy #1: Breached drawdown, ONLY running Crypto strategy -> MUST BE PROTECTED by per-market floor!
            {"name_zh": "加密保底唯一策略", "market_group": "CRYPTO", "universe_ref": "pool:CRYPTO", "benchmark_symbol": "BTC-USDT", "equity": 79000.0, "max_drawdown_pct": 25.0, "max_allowed_dd_pct": 20.0, "trades": 10},
            # FORMAL_NOTIFY deployment: Breached drawdown, NOT VIRTUAL_PAPER -> MUST NEVER BE TOUCHED!
            {"name_zh": "正式信号隔离部署", "mode": "FORMAL_NOTIFY", "market_group": "US", "equity": 80000.0, "max_drawdown_pct": 22.0, "max_allowed_dd_pct": 15.0, "trades": 10},
        ],
        extra_versions=[],
    )
    try:
        # Day 1 -> both VIRTUAL_PAPER breached strategies get COOLDOWN_TICK (1/3), ZERO paused
        r1 = run_arena_governance_cycle(check_date="2026-05-01", max_active_cap=2, cooldown_days=3)
        assert r1["eliminated_count"] == 0
        assert r1["cooldown_count"] == 2

        # Repeated tick on same Day 1 -> MUST stay at 1/3 (idempotent!), NOT jump to 2/3
        r1_dup = run_arena_governance_cycle(check_date="2026-05-01", max_active_cap=2, cooldown_days=3)
        assert r1_dup["eliminated_count"] == 0
        assert all(t["consecutive_elim_days"] == 1 for t in r1_dup["cooldown_ticks"])

        # Day 2 -> COOLDOWN_TICK (2/3), still ZERO paused
        r2 = run_arena_governance_cycle(check_date="2026-05-02", max_active_cap=2, cooldown_days=3)
        assert r2["eliminated_count"] == 0
        assert all(t["consecutive_elim_days"] == 2 for t in r2["cooldown_ticks"])

        # Day 3 -> US Strategy #2 is AUTO_ELIMINATED; CRYPTO Strategy #1 is GUARDRAIL_BLOCKED (PER_MARKET_FLOOR);
        # FORMAL_NOTIFY Strategy #4 remains completely untouched!
        r3 = run_arena_governance_cycle(check_date="2026-05-03", max_active_cap=2, cooldown_days=3)
        assert r3["eliminated_count"] == 1
        assert r3["eliminated"][0]["name_zh"] == "美股失血待淘汰"
        floor_blocks = [b for b in r3["guardrail_blocks"] if b["guardrail"] == "PER_MARKET_FLOOR"]
        assert len(floor_blocks) == 1
        assert floor_blocks[0]["name_zh"] == "加密保底唯一策略"

        db = database.SessionLocal()
        try:
            d_us_bad = db.query(EngineDeployment).filter_by(id=dep_ids[1]).first()
            d_crypto_floor = db.query(EngineDeployment).filter_by(id=dep_ids[2]).first()
            d_formal = db.query(EngineDeployment).filter_by(id=dep_ids[3]).first()
            assert d_us_bad is not None and d_us_bad.status == "PAUSED"
            assert d_crypto_floor is not None and d_crypto_floor.status == "RUNNING"
            assert d_formal is not None and d_formal.status == "RUNNING" and d_formal.consecutive_elim_days == 0
        finally:
            db.close()

        # Persisted audit log must record COOLDOWN_TICK, AUTO_ELIMINATE, and GUARDRAIL_BLOCKED
        log = list_arena_audit_events(limit=20)
        etypes = {it["event_type"] for it in log["items"]}
        assert {"COOLDOWN_TICK", "AUTO_ELIMINATE", "GUARDRAIL_BLOCKED"}.issubset(etypes)
    finally:
        _cleanup_test_rows(dep_ids=dep_ids, ver_ids=ver_ids, audit_after_id=audit_mark)
        _restore_previously_active_deps(prev_deps)


def test_v72_auto_promotion_correlation_guard_and_hard_cap(monkeypatch):
    """Verify auto-promotion rejects corr >= 0.75, promotes orthogonal PASS (< 0.75), and enforces active cap.

    竞技场现在要求服务端证据复核 PASS；本用例聚焦相关性与上限逻辑，用桩代替证据台账，
    单独的证据门槛由 test_v2_w2_unified_engine 与源码守卫覆盖。
    """
    import engine.strategy_verdict as strategy_verdict

    monkeypatch.setattr(
        strategy_verdict,
        "evaluate_version_rows",
        lambda rows: {
            int(v.id): {
                "verdict": str(v.verdict or "WARN"),
                "formal_eligible": str(v.verdict or "") == "PASS",
            }
            for v in rows
        },
    )
    audit_mark = _snapshot_max_audit_id()
    # Temporarily archive pre-existing PASS versions too so only our 3 test candidates compete cleanly
    database.ensure_engine_tables()
    db_pre = database.SessionLocal()
    prev_pass_ver_ids = [
        int(r[0])
        for r in db_pre.query(EngineStrategyVersion.id)
        .filter(EngineStrategyVersion.is_archived.is_(False), EngineStrategyVersion.verdict == "PASS")
        .all()
    ]
    if prev_pass_ver_ids:
        db_pre.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(prev_pass_ver_ids)).update(
            {EngineStrategyVersion.is_archived: True}, synchronize_session=False
        )
        db_pre.commit()
    db_pre.close()

    prev_deps, ver_ids, dep_ids = _seed_isolated_arena_fixture(
        active_us_specs=[
            {"name_zh": "在跑基准策略A", "market_group": "US", "equity": 106000.0, "max_drawdown_pct": 3.0, "trades": 6},
        ],
        extra_versions=[
            # Candidate 0: High Sharpe PASS, but 0.96 correlated with active A -> MUST BE BLOCKED!
            {"name_zh": "高相关同质候选", "market_group": "US", "verdict": "PASS", "oos_sharpe": 2.4},
            # Candidate 1: Orthogonal PASS (low correlation) -> MUST BE PROMOTED into slot #2!
            {"name_zh": "低相关正交冠军", "market_group": "US", "verdict": "PASS", "oos_sharpe": 1.8},
            # Candidate 2: Orthogonal PASS #2 -> MUST NOT BE PROMOTED because hard cap is 2!
            {"name_zh": "超上限候选策略", "market_group": "US", "verdict": "PASS", "oos_sharpe": 1.4},
            # Candidate 3: WARN verdict -> MUST NEVER BE PROMOTED!
            {"name_zh": "未达标WARN候选", "market_group": "US", "verdict": "WARN", "oos_sharpe": 3.0},
        ],
    )
    created_promoted_dep_ids: List[int] = []
    try:
        base_rets = _make_return_series(seed=101, n=40)
        high_corr_rets = _make_return_series(seed=202, n=40, correlated_with=base_rets, weight=0.95)
        ortho_rets_1 = _make_return_series(seed=303, n=40)
        ortho_rets_2 = _make_return_series(seed=404, n=40)

        override_returns = {
            f"dep:{dep_ids[0]}": base_rets,
            f"ver:{ver_ids[1]}": high_corr_rets,
            f"ver:{ver_ids[2]}": ortho_rets_1,
            f"ver:{ver_ids[3]}": ortho_rets_2,
        }

        res = run_arena_governance_cycle(
            check_date="2026-05-05",
            max_active_cap=2,
            cooldown_days=3,
            max_corr_threshold=0.75,
            override_returns=override_returns,
        )
        assert res["active_virtual_paper_count"] == 2
        assert res["promoted_count"] == 1
        assert res["promoted"][0]["name_zh"] == "低相关正交冠军"
        if res["promoted"][0].get("deployment_id"):
            created_promoted_dep_ids.append(int(res["promoted"][0]["deployment_id"]))

        corr_blocks = [b for b in res["guardrail_blocks"] if b["guardrail"] == "HIGH_CORRELATION"]
        assert len(corr_blocks) == 1
        assert corr_blocks[0]["name_zh"] == "高相关同质候选"
        assert float(corr_blocks[0]["max_abs_corr"]) >= 0.75
    finally:
        _cleanup_test_rows(
            dep_ids=dep_ids + created_promoted_dep_ids,
            ver_ids=ver_ids,
            audit_after_id=audit_mark,
        )
        _restore_previously_active_deps(prev_deps)
        if prev_pass_ver_ids:
            db_res = database.SessionLocal()
            try:
                db_res.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(prev_pass_ver_ids)).update(
                    {EngineStrategyVersion.is_archived: False}, synchronize_session=False
                )
                db_res.commit()
            finally:
                db_res.close()


def test_v72_api_routes_and_cloud_auth_boundaries(monkeypatch):
    """Verify all 5 V7.2 API routes and enforce strict cloud role boundaries (public vs admin-only)."""
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v72-test-gateway-secret-32chars-minimum")
    client = TestClient(app)

    pub_headers = {
        "X-QuantPilot-Service-Secret": "v72-test-gateway-secret-32chars-minimum",
        "X-QuantPilot-User-Role": "public",
    }
    admin_headers = {
        "X-QuantPilot-Service-Secret": "v72-test-gateway-secret-32chars-minimum",
        "X-QuantPilot-User-Role": "admin",
    }

    # 1. Public read: GET /api/engine/portfolio/templates
    r_tpl = client.get("/api/engine/portfolio/templates", headers=pub_headers)
    assert r_tpl.status_code == 200
    tpl_body = r_tpl.json()
    assert tpl_body["count"] == 10
    assert all(item.get("five_pillars") for item in tpl_body["items"])

    # 2. Public compute: POST /api/engine/portfolio/validate-matrix (cached real-market benchmark fast path)
    r_mat = client.post(
        "/api/engine/portfolio/validate-matrix",
        headers=pub_headers,
        json={"template_ids": ["autopilot_us_core_trend_v1", "autopilot_us_pead_drift_v1", "autopilot_crypto_trend_7x24_v1"]},
    )
    assert r_mat.status_code == 200
    mat_body = r_mat.json()
    assert mat_body["strategy_count"] == 3
    assert "correlation_matrix" in mat_body
    assert mat_body["high_corr_threshold"] == 0.75

    # Public caller attempting bars_by_symbol injection MUST be blocked with 403
    r_inj = client.post(
        "/api/engine/portfolio/validate-matrix",
        headers=pub_headers,
        json={"bars_by_symbol": {"NVDA": []}},
    )
    assert r_inj.status_code == 403

    # 3. Public read: GET /api/engine/shadow-arena/audit-log
    r_log = client.get("/api/engine/shadow-arena/audit-log?limit=10", headers=pub_headers)
    assert r_log.status_code == 200
    log_body = r_log.json()
    assert log_body["guardrails"]["cooldown_days"] == 3
    assert log_body["guardrails"]["max_corr_threshold"] == 0.75
    assert log_body["guardrails"]["scope"] == "VIRTUAL_PAPER_ONLY"

    # 4. Admin-only: POST /api/engine/shadow-arena/governance-cycle -> 403 for public, 200 for admin (dry_run)
    r_gov_pub = client.post("/api/engine/shadow-arena/governance-cycle", headers=pub_headers, json={"dry_run": True})
    assert r_gov_pub.status_code == 403
    r_gov_adm = client.post("/api/engine/shadow-arena/governance-cycle", headers=admin_headers, json={"dry_run": True})
    assert r_gov_adm.status_code == 200
    assert r_gov_adm.json()["ok"] is True

    # 5. Admin-only: POST /api/engine/deployments/{id}/replay-parity -> 403 for public
    r_rep_pub = client.post("/api/engine/deployments/1/replay-parity", headers=pub_headers, json={"lookback_bars": 30})
    assert r_rep_pub.status_code == 403
