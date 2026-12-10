"""QP-020: signal lifecycle counts use market-local dates and cannot double-write history."""

from __future__ import annotations

from datetime import datetime, timezone

import database
from engine.deployments.deployment_runner import list_formal_signals_ledger
from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion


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


def test_qp020_market_local_lifecycle_counts_and_idempotent_history(monkeypatch):
    # This fixture isolates market-local lifecycle arithmetic. Evidence revocation has its
    # own dedicated regression and should not change which dates this test is measuring.
    monkeypatch.setattr(
        "engine.deployments.deployment_runner.revoke_invalid_formal_signals",
        lambda *_args, **_kwargs: 0,
    )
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
            "ACTIVE": 3,
            "EXPIRED": 2,
            "SUPERSEDED": 0,
            "REVOKED": 0,
        }
        assert result["status_counts"] == {
            "NEW": 1,
            "ACTIVE": 3,
            "EXPIRED": 2,
            "SUPERSEDED": 0,
            "REVOKED": 0,
        }
        assert result["formal_active_count"] == 2
        assert result["research_active_count"] == 1

        # Filtering one tab changes the rows, not the stable lifecycle badges.
        active_only = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ACTIVE_OR_NEW",
            deployment_id=deployment_id,
            limit=200,
            as_of=AS_OF,
        )
        assert active_only["count"] == 4
        assert active_only["lifecycle_counts"] == result["lifecycle_counts"]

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
        finally:
            db.close()
    finally:
        _cleanup(version_id, deployment_id)


def test_qp020_ledger_server_side_pagination_and_action_filter(monkeypatch):
    """SIG-02：分页与总数由后端统一，前端不得只对已加载 200 条切片。"""
    monkeypatch.setattr(
        "engine.deployments.deployment_runner.revoke_invalid_formal_signals",
        lambda *_args, **_kwargs: 0,
    )
    version_id, deployment_id = _seed()
    try:
        page1 = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            offset=0,
            limit=2,
            as_of=AS_OF,
        )
        page2 = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            offset=2,
            limit=2,
            as_of=AS_OF,
        )
        assert page1["total_count"] == 5
        assert page1["scope_total_count"] == 5
        assert page1["offset"] == 0 and page1["limit"] == 2 and page1["has_more"] is True
        assert len(page1["items"]) == 2 and len(page2["items"]) == 2
        ids1 = {int(item["id"]) for item in page1["items"]}
        ids2 = {int(item["id"]) for item in page2["items"]}
        assert ids1.isdisjoint(ids2)

        entry_only = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            actions="ENTRY",
            limit=50,
            as_of=AS_OF,
        )
        assert entry_only["total_count"] == 5
        risk_only = list_formal_signals_ledger(
            classification="ALL",
            opportunity_status="ALL",
            deployment_id=deployment_id,
            actions="RISK_STOP",
            limit=50,
            as_of=AS_OF,
        )
        assert risk_only["total_count"] == 0
        assert risk_only["items"] == []
    finally:
        _cleanup(version_id, deployment_id)
