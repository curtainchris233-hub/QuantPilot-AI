"""QP-020: signal lifecycle counts use market-local dates and cannot double-write history."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from datetime import timedelta

import database
from engine.deployments.deployment_runner import list_formal_signals_ledger, step_deployment
from engine.dsl_compiler import compile_strategy_dsl
from engine.param_parser import compute_code_hash
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


AS_OF = datetime(2026, 12, 4, 23, 30, tzinfo=timezone.utc)


def _cleanup(version_id: int, deployment_id: int) -> None:
    db = database.SessionLocal()
    try:
        db.query(EngineFormalSignal).filter_by(deployment_id=deployment_id).delete(synchronize_session=False)
        db.query(EngineDeployment).filter_by(id=deployment_id).delete(synchronize_session=False)
        db.query(EngineStrategyVersion).filter_by(id=version_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _seed() -> tuple[int, int]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        version = EngineStrategyVersion(
            template_id="qp020_lifecycle",
            version_tag="QP020-20261204",
            name_zh="QP-020 生命周期测试策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash="qp020-lifecycle-fixture-v1",
            source_code_snapshot='{"order_by":"rank(ret_20d)","top_n":3}',
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
            is_archived=False,
        )
        db.add(version)
        db.flush()
        deployment = EngineDeployment(
            name_zh="QP-020 生命周期测试影子盘",
            version_id=version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            initial_capital=100000.0,
            cash=100000.0,
            current_equity=100000.0,
            peak_equity=100000.0,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=15.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(deployment)
        db.flush()

        def signal(
            suffix: str,
            *,
            market: str,
            bar_date: str,
            valid_until: str,
            status: str,
            classification: str = "FORMAL",
        ) -> EngineFormalSignal:
            return EngineFormalSignal(
                signal_uid=f"qp020-{suffix}",
                dedupe_key=f"qp020:{deployment.id}:{suffix}",
                deployment_id=deployment.id,
                version_id=version.id,
                version_tag=version.version_tag,
                strategy_name_zh=version.name_zh,
                classification=classification,
                symbol=f"QP020{suffix.upper()}",
                symbol_name=f"QP020 {suffix}",
                market=market,
                timeframe="1d",
                bar_date=bar_date,
                valid_until_date=valid_until,
                action="ENTRY",
                prev_weight_pct=0.0,
                target_weight_pct=10.0,
                reference_price=100.0,
                price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
                invalidation_price=95.0,
                data_quality="VERIFIED",
                opportunity_status=status,
                execution_status="NOT_REQUESTED",
                delivery_status="NOT_CONFIGURED",
                outcome_status="PENDING_WINDOW",
                reason_zh="QP-020 deterministic lifecycle fixture",
            )

        db.add_all(
            [
                signal("A", market="US", bar_date="2026-12-04", valid_until="2026-12-05", status="ACTIVE"),
                signal("B", market="HK", bar_date="2026-12-04", valid_until="2026-12-04", status="ACTIVE"),
                signal(
                    "C",
                    market="CN",
                    bar_date="2026-12-05",
                    valid_until="2026-12-06",
                    status="NEW",
                    classification="RESEARCH_OBSERVE",
                ),
                signal("D", market="US", bar_date="2026-12-02", valid_until="2026-12-07", status="ACTIVE"),
                signal(
                    "E",
                    market="US",
                    bar_date="2026-12-03",
                    valid_until="2026-12-08",
                    status="EXPIRED",
                    classification="RESEARCH_OBSERVE",
                ),
            ]
        )
        db.commit()
        return int(version.id), int(deployment.id)
    finally:
        db.close()


def test_qp020_market_local_lifecycle_counts_filter_and_labels_share_one_boundary():
    version_id, deployment_id = _seed()
    try:
        result = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )

        # At 23:30 UTC it is still Dec 4 in New York but already Dec 5 in Hong Kong/Shanghai.
        assert result["scope_total_count"] == 5
        assert result["today_new_count"] == 2
        assert result["valid_now_count"] == 3
        assert result["expired_count"] == 2
        assert result["stale_active_reclassified_expired"] == 1
        assert result["lifecycle_counts"] == {
            "ACTIVE_OR_NEW": 3,
            "NEW": 1,
            "ACTIVE": 2,
            "EXPIRED": 2,
            "SUPERSEDED": 0,
            "REVOKED": 0,
        }
        assert result["status_counts"] == {
            "NEW": 1,
            "ACTIVE": 2,
            "EXPIRED": 2,
            "SUPERSEDED": 0,
            "REVOKED": 0,
        }
        assert result["formal_active_count"] == 2
        assert result["research_active_count"] == 1

        # Filtering one tab changes the rows, not the stable lifecycle badges. The
        # returned status is the effective market-local status used by both the
        # filter and the frontend label, while the stored row remains untouched.
        active_only = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ACTIVE_OR_NEW",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert active_only["count"] == 3
        assert active_only["count"] == active_only["lifecycle_counts"]["ACTIVE_OR_NEW"]
        assert active_only["lifecycle_counts"] == result["lifecycle_counts"]
        assert [item["symbol"] for item in active_only["items"]] == [
            "QP020C",
            "QP020A",
            "QP020D",
        ]
        assert {item["symbol"]: item["opportunity_status"] for item in active_only["items"]} == {
            "QP020A": "ACTIVE",
            "QP020C": "NEW",
            "QP020D": "ACTIVE",
        }

        active_tab = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ACTIVE",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert active_tab["count"] == active_tab["lifecycle_counts"]["ACTIVE"] == 2
        assert {item["symbol"] for item in active_tab["items"]} == {"QP020A", "QP020D"}

        new_tab = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="NEW",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert new_tab["count"] == new_tab["lifecycle_counts"]["NEW"] == 1
        assert [item["symbol"] for item in new_tab["items"]] == ["QP020C"]

        expired_tab = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="EXPIRED",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert expired_tab["count"] == expired_tab["lifecycle_counts"]["EXPIRED"] == 2
        assert {item["symbol"] for item in expired_tab["items"]} == {"QP020B", "QP020E"}
        stored_b = next(
            item for item in result["items"] if item["symbol"] == "QP020B"
        )
        assert stored_b["opportunity_status"] == "EXPIRED"

        db = database.SessionLocal()
        try:
            before = db.query(EngineFormalSignal).filter_by(deployment_id=deployment_id).count()
            first = db.query(EngineFormalSignal).filter_by(dedupe_key=f"qp020:{deployment_id}:A").one()
            first_id = first.id
            first_triggered_at = first.created_at
            db.commit()
        finally:
            db.close()

        repeat = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert repeat["scope_total_count"] == before == 5

        db = database.SessionLocal()
        try:
            row = db.query(EngineFormalSignal).filter_by(dedupe_key=f"qp020:{deployment_id}:A").one()
            assert row.id == first_id
            assert row.created_at == first_triggered_at
            stored_b = (
                db.query(EngineFormalSignal)
                .filter_by(dedupe_key=f"qp020:{deployment_id}:B")
                .one()
            )
            assert stored_b.opportunity_status == "ACTIVE"
        finally:
            db.close()

        # The reported production shape: every stored NEW/ACTIVE row is past its
        # market-local validity date. Counts and the expanded list must both be 0.
        db = database.SessionLocal()
        try:
            db.query(EngineFormalSignal).filter(
                EngineFormalSignal.deployment_id == deployment_id,
                EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")),
            ).update(
                {EngineFormalSignal.valid_until_date: "2026-12-03"},
                synchronize_session=False,
            )
            db.commit()
        finally:
            db.close()

        stale_only = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ACTIVE_OR_NEW",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert stale_only["count"] == 0
        assert stale_only["items"] == []
        assert stale_only["lifecycle_counts"]["ACTIVE_OR_NEW"] == 0
        assert stale_only["lifecycle_counts"]["NEW"] == 0
        assert stale_only["lifecycle_counts"]["ACTIVE"] == 0
        assert stale_only["lifecycle_counts"]["EXPIRED"] == 5
        assert stale_only["formal_active_count"] == 0
        assert stale_only["research_active_count"] == 0
    finally:
        _cleanup(version_id, deployment_id)


def test_qp020_expired_pending_order_is_cancelled_without_fake_fill():
    start = datetime(2026, 1, 5)
    bars = []
    price = 100.0
    cursor = start
    while len(bars) < 30:
        if cursor.weekday() < 5:
            open_price = price
            close_price = price * 1.002
            bars.append(
                {
                    "date": cursor.date().isoformat(),
                    "open": open_price,
                    "high": max(open_price, close_price) * 1.004,
                    "low": min(open_price, close_price) * 0.996,
                    "close": close_price,
                    "volume": 1_000_000.0,
                }
            )
            price = close_price
        cursor += timedelta(days=1)

    signal_date = bars[-2]["date"]
    expiry_date = bars[-2]["date"]
    execution_date = bars[-1]["date"]
    source = json.dumps(
        {
            "name_zh": "QP-020 过期挂单回归策略",
            "rebalance": "weekly",
            "top_n": 1,
            "weight_scheme": "equal",
            "filter": "close > 1",
            "order_by": "rank(ret_5d)",
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    compile_strategy_dsl(source)
    code_hash = compute_code_hash(source)

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        version = EngineStrategyVersion(
            template_id=f"qp020_expiry_{code_hash[:10]}",
            version_tag="QP020-EXPIRY-20261205",
            name_zh="QP-020 过期挂单回归策略",
            kind="dsl_cross_section",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            code_hash=code_hash,
            source_code_snapshot=source,
            params_json="{}",
            verdict="PASS",
            lifecycle_status="PAPER",
            is_archived=False,
        )
        db.add(version)
        db.flush()
        deployment = EngineDeployment(
            name_zh="QP-020 过期挂单回归影子盘",
            version_id=version.id,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            initial_capital=100_000.0,
            cash=100_000.0,
            current_equity=100_000.0,
            peak_equity=100_000.0,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=15.0,
            status="RUNNING",
            guardian_state="HEALTHY",
            last_watermark_date=signal_date,
        )
        db.add(deployment)
        db.flush()
        signal = EngineFormalSignal(
            signal_uid=f"qp020-expiry-{deployment.id}",
            dedupe_key=f"qp020:expiry:{deployment.id}",
            deployment_id=deployment.id,
            version_id=version.id,
            version_tag=version.version_tag,
            strategy_name_zh=version.name_zh,
            classification="FORMAL",
            symbol="AAA",
            symbol_name="QP020 AAA",
            market="US",
            timeframe="1d",
            bar_date=signal_date,
            valid_until_date=expiry_date,
            action="ENTRY",
            prev_weight_pct=0.0,
            target_weight_pct=10.0,
            reference_price=100.0,
            price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price=95.0,
            data_quality="VERIFIED",
            opportunity_status="ACTIVE",
            execution_status="VIRTUAL_PENDING",
            delivery_status="NOT_CONFIGURED",
            outcome_status="PENDING_WINDOW",
            reason_zh="QP-020 expired pending order integration fixture",
        )
        db.add(signal)
        db.flush()
        order = EngineVirtualOrder(
            order_uid=f"qp020-expiry-order-{deployment.id}",
            deployment_id=deployment.id,
            signal_id=signal.id,
            symbol="AAA",
            market="US",
            side="BUY",
            signal_bar_date=signal_date,
            target_weight_pct=10.0,
            reference_close_price=100.0,
            status="PENDING_NEXT_OPEN",
        )
        db.add(order)
        db.commit()
        version_id = int(version.id)
        deployment_id = int(deployment.id)
        signal_id = int(signal.id)
        order_id = int(order.id)
    finally:
        db.close()

    try:
        result = step_deployment(
            deployment_id,
            bars_by_symbol={"AAA": bars},
            benchmark_bars=bars,
            lookback_bars=1,
            enforce_freshness=False,
        )
        assert result["filled_virtual_orders"] == 0

        db = database.SessionLocal()
        try:
            refreshed_order = db.query(EngineVirtualOrder).filter_by(id=order_id).one()
            refreshed_signal = db.query(EngineFormalSignal).filter_by(id=signal_id).one()
            refreshed_deployment = db.query(EngineDeployment).filter_by(id=deployment_id).one()
            assert refreshed_order.status == "CANCELLED_EXPIRED"
            assert refreshed_order.filled_bar_date == execution_date
            assert refreshed_order.filled_qty == 0
            assert refreshed_order.notional == 0
            assert "已过期" in (refreshed_order.reason_zh or "")
            assert refreshed_signal.execution_status == "VIRTUAL_EXPIRED"
            assert refreshed_signal.opportunity_status == "EXPIRED"
            assert refreshed_deployment.cash == 100_000.0
            assert (
                db.query(EngineVirtualPosition)
                .filter_by(deployment_id=deployment_id)
                .count()
                == 0
            )
        finally:
            db.close()
    finally:
        db = database.SessionLocal()
        try:
            db.query(EngineVirtualOrder).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualPosition).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineVirtualValuation).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineFormalSignal).filter_by(deployment_id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineDeployment).filter_by(id=deployment_id).delete(
                synchronize_session=False
            )
            db.query(EngineStrategyVersion).filter_by(id=version_id).delete(
                synchronize_session=False
            )
            db.commit()
        finally:
            db.close()
