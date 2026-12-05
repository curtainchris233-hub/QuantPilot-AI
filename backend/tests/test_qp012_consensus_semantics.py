"""QP-012: consensus votes must be counted by independent strategy family, not by display name."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import database
from engine.shadow_arena import build_shadow_arena_report
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


def _cleanup(*, version_ids=(), deployment_ids=()):
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep_ids = [int(x) for x in deployment_ids]
        ver_ids = [int(x) for x in version_ids]
        if dep_ids:
            db.query(EngineFormalSignal).filter(EngineFormalSignal.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualOrder).filter(EngineVirtualOrder.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualValuation).filter(EngineVirtualValuation.deployment_id.in_(dep_ids)).delete(
                synchronize_session=False
            )
            db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).delete(synchronize_session=False)
        if ver_ids:
            db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).delete(
                synchronize_session=False
            )
        db.commit()
    finally:
        db.close()


def _version(*, template_id: str, name: str, code_hash: str, tag: str) -> EngineStrategyVersion:
    return EngineStrategyVersion(
        template_id=template_id,
        version_tag=tag,
        name_zh=name,
        kind="dsl_cross_section",
        universe_ref="pool:US",
        benchmark_symbol="QQQ",
        code_hash=code_hash,
        source_code_snapshot='{"order_by":"rank(ret_20d)","top_n":3}',
        params_json="{}",
        verdict="PASS",
        lifecycle_status="PAPER",
        is_archived=False,
    )


def _deployment(*, name: str, version_id: int, equity: float, drawdown: float) -> EngineDeployment:
    return EngineDeployment(
        name_zh=name,
        version_id=version_id,
        mode="VIRTUAL_PAPER",
        universe_ref="pool:US",
        benchmark_symbol="QQQ",
        initial_capital=100000.0,
        cash=equity - 20000.0,
        current_equity=equity,
        peak_equity=equity + 1000.0,
        max_drawdown_pct=drawdown,
        max_allowed_dd_pct=15.0,
        status="RUNNING",
        guardian_state="HEALTHY",
        total_virtual_trades=5,
    )


def _position(*, deployment_id: int, symbol: str, qty: float = 100.0) -> EngineVirtualPosition:
    return EngineVirtualPosition(
        deployment_id=deployment_id,
        symbol=symbol,
        market="US",
        quantity=qty,
        avg_entry_price=100.0,
        last_price=120.0,
        market_value=qty * 120.0,
        unrealized_pnl=qty * 20.0,
    )


def test_qp012_same_family_deduplicated_and_independent_logic_visible():
    database.ensure_engine_tables()
    ver_ids: list[int] = []
    dep_ids: list[int] = []
    run_id = uuid4().hex[:12]
    db = database.SessionLocal()
    try:
        family_a = _version(
            template_id=f"qp012_family_a_{run_id}",
            name="同家族共享版本",
            code_hash=f"qp012-family-a-{run_id}",
            tag="v1",
        )
        logic_b = _version(
            template_id=f"qp012_independent_logic_b_{run_id}",
            name="同名但独立逻辑",
            code_hash=f"qp012-logic-b-{run_id}",
            tag="v1",
        )
        logic_c = _version(
            template_id=f"qp012_independent_logic_c_{run_id}",
            name="同名但独立逻辑",
            code_hash=f"qp012-logic-c-{run_id}",
            tag="v1",
        )
        db.add_all([family_a, logic_b, logic_c])
        db.commit()
        for row in (family_a, logic_b, logic_c):
            db.refresh(row)
            ver_ids.append(row.id)

        d1 = _deployment(name="家族实例一", version_id=family_a.id, equity=110000.0, drawdown=2.0)
        d2 = _deployment(name="家族实例二", version_id=family_a.id, equity=108000.0, drawdown=2.5)
        d3 = _deployment(name="同名独立逻辑实例", version_id=logic_b.id, equity=107000.0, drawdown=3.0)
        d4 = _deployment(name="同名独立逻辑实例", version_id=logic_c.id, equity=106000.0, drawdown=3.5)
        db.add_all([d1, d2, d3, d4])
        db.commit()
        for row in (d1, d2, d3, d4):
            db.refresh(row)
            dep_ids.append(row.id)

        db.add_all(
            [
                _position(deployment_id=d1.id, symbol="QPTFAM"),
                _position(deployment_id=d2.id, symbol="QPTFAM"),
                _position(deployment_id=d3.id, symbol="QPTIND"),
                _position(deployment_id=d4.id, symbol="QPTIND"),
                _position(deployment_id=d1.id, symbol="SGOV"),
            ]
        )
        db.commit()
    finally:
        db.close()

    try:
        arena = build_shadow_arena_report(ensure_fleet=False)
        picks = {row["symbol"]: row for row in arena["consensus_picks"]}

        same_family = picks["QPTFAM"]
        assert same_family["strategies_count"] == 1
        assert same_family["strategy_instance_count"] == 2
        assert same_family["deduplicated_instance_count"] == 1
        assert len({row["strategy_family_id"] for row in same_family["contributions"]}) == 1
        assert len(same_family["contributions"]) == 2

        independent = picks["QPTIND"]
        assert independent["strategies_count"] == 2
        assert independent["strategy_instance_count"] == 2
        assert independent["deduplicated_instance_count"] == 0
        assert len({row["strategy_name_zh"] for row in independent["contributions"]}) == 1
        assert len({row["strategy_family_id"] for row in independent["contributions"]}) == 2
        assert {row["deployment_id"] for row in independent["contributions"]} == {
            dep_ids[2],
            dep_ids[3],
        }

        defensive = {row["symbol"]: row for row in arena["defensive_cash_parking_signals"]}
        assert "SGOV" not in picks
        assert defensive["SGOV"]["status_label_zh"] == "防御性现金停泊，不计入主动多头共振"
        our_sgov = [
            row
            for row in defensive["SGOV"]["contributions"]
            if row["deployment_id"] == dep_ids[0]
        ]
        assert len(our_sgov) == 1
        assert our_sgov[0]["strategy_family_id"] == same_family["contributions"][0]["strategy_family_id"]

        # Repeating the report must not multiply contribution rows or family votes.
        again = build_shadow_arena_report(ensure_fleet=False)
        again_picks = {row["symbol"]: row for row in again["consensus_picks"]}
        assert again_picks["QPTIND"]["strategies_count"] == independent["strategies_count"]
        assert len(again_picks["QPTIND"]["contributions"]) == len(independent["contributions"])
    finally:
        _cleanup(version_ids=ver_ids, deployment_ids=dep_ids)


def test_qp012_duplicate_signal_delivery_keeps_one_instance_vote():
    database.ensure_engine_tables()
    ver_ids: list[int] = []
    dep_ids: list[int] = []
    today = date.today()
    tomorrow = today + timedelta(days=1)
    db = database.SessionLocal()
    try:
        ver = _version(
            template_id="qp012_duplicate_delivery",
            name="重复投递回归策略",
            code_hash="qp012-duplicate-delivery",
            tag="v1",
        )
        db.add(ver)
        db.commit()
        db.refresh(ver)
        ver_ids.append(ver.id)

        dep = _deployment(name="重复投递回归实例", version_id=ver.id, equity=108000.0, drawdown=2.0)
        db.add(dep)
        db.commit()
        db.refresh(dep)
        dep_ids.append(dep.id)

        for idx in (1, 2):
            db.add(
                EngineFormalSignal(
                    signal_uid=f"qp012-dup-{idx}",
                    dedupe_key=f"qp012:dup:{idx}",
                    deployment_id=dep.id,
                    version_id=ver.id,
                    version_tag=ver.version_tag,
                    strategy_name_zh=ver.name_zh,
                    classification="FORMAL",
                    symbol="QPTDUP",
                    symbol_name="QPTDUP",
                    market="US",
                    timeframe="1d",
                    bar_date=today.isoformat(),
                    valid_until_date=tomorrow.isoformat(),
                    action="ENTRY",
                    prev_weight_pct=0.0,
                    target_weight_pct=12.0,
                    reference_price=100.0,
                    price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
                    invalidation_price=94.0,
                    data_quality="VERIFIED",
                    opportunity_status="ACTIVE",
                    execution_status="VIRTUAL_PENDING",
                    delivery_status="NOT_CONFIGURED",
                    outcome_status="PENDING_WINDOW",
                    reason_zh="重复投递回归",
                )
            )
        db.commit()
    finally:
        db.close()

    try:
        arena = build_shadow_arena_report(ensure_fleet=False)
        pick = next(row for row in arena["consensus_picks"] if row["symbol"] == "QPTDUP")
        assert pick["strategies_count"] == 1
        assert pick["strategy_instance_count"] == 1
        assert len(pick["contributions"]) == 1
        assert pick["contributions"][0]["actions"] == ["ENTRY"]
    finally:
        _cleanup(version_ids=ver_ids, deployment_ids=dep_ids)
