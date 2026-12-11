"""S3-C1 统一模拟账本回归：部署虚拟账本优先、孤儿成交隔离、引用完整性与账户归档。

这些测试使用临时 SQLite（重绑 `database` 引擎），不触碰本机真实数据湖/账本。
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import database
from config import sqlite_url_for_path


@pytest.fixture()
def ledger_env(tmp_path, monkeypatch):
    """Isolated DB with deployment virtual ledger + legacy account + broker account."""
    orig_url = str(database.engine.url)
    database.rebind_database_engine(sqlite_url_for_path(tmp_path / "s3_ledger.db"))
    database.init_db()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    static_fx = lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    import services.deployment_ledger as _dl
    import decision.weekly_digest as _wd

    monkeypatch.setattr(_dl, "get_units_per_usd_snapshot", static_fx)
    monkeypatch.setattr(_wd, "get_units_per_usd_snapshot", static_fx)
    try:
        yield
    finally:
        database.rebind_database_engine(orig_url)


def _seed_ledger():
    from database import SessionLocal
    from models.engine_models import (
        EngineDeployment,
        EngineVirtualOrder,
        EngineVirtualPosition,
        EngineVirtualValuation,
    )
    from models.trade import PortfolioHolding, SimulatedAccount
    from models.trading import BrokerAccount, ExecutionFill, ExecutionOrder

    db = SessionLocal()
    try:
        # Legacy account that must NOT be the report primary anymore.
        legacy_acct = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        if legacy_acct is None:
            db.add(SimulatedAccount(base_currency="USD", starting_cash=200000.0, cash=200000.0))
        else:
            legacy_acct.base_currency = "USD"
            legacy_acct.starting_cash = 200000.0
            legacy_acct.cash = 200000.0
        db.add(
            PortfolioHolding(
                symbol="LEGACY",
                currency="USD",
                quantity=1.0,
                avg_cost=1.0,
                current_price=1.0,
                market_value=1.0,
                unrealized_pnl=0.0,
                pnl_percent=0.0,
            )
        )

        dep_us = EngineDeployment(
            id=1,
            name_zh="美股测试部署",
            version_id=1,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="SPY",
            initial_capital=100000.0,
            cash=5000.0,
            current_equity=102000.0,
            peak_equity=102000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        dep_cn = EngineDeployment(
            id=2,
            name_zh="A股测试部署",
            version_id=2,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:CN",
            benchmark_symbol="510300.SH",
            initial_capital=500000.0,
            cash=400000.0,
            current_equity=505000.0,
            peak_equity=505000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add_all([dep_us, dep_cn])
        db.flush()

        db.add_all(
            [
                EngineVirtualValuation(
                    deployment_id=1,
                    bar_date="2026-12-09",
                    cash=5000.0,
                    holdings_value=97000.0,
                    equity=102000.0,
                    benchmark_equity=99000.0,
                    drawdown_pct=0.0,
                    holdings_count=1,
                ),
                EngineVirtualValuation(
                    deployment_id=2,
                    bar_date="2026-12-09",
                    cash=400000.0,
                    holdings_value=105000.0,
                    equity=505000.0,
                    benchmark_equity=500000.0,
                    drawdown_pct=0.0,
                    holdings_count=1,
                ),
                EngineVirtualPosition(
                    deployment_id=1,
                    symbol="NVDA",
                    market="US",
                    currency="USD",
                    quantity=100.0,
                    avg_entry_price=900.0,
                    last_price=970.0,
                    market_value=97000.0,
                    unrealized_pnl=7000.0,
                ),
                EngineVirtualPosition(
                    deployment_id=2,
                    symbol="600900.SH",
                    market="CN",
                    currency="CNY",
                    quantity=3500.0,
                    avg_entry_price=30.0,
                    last_price=30.0,
                    market_value=105000.0,
                    unrealized_pnl=0.0,
                ),
                EngineVirtualOrder(
                    order_uid="vord_s3c1_1",
                    deployment_id=1,
                    symbol="NVDA",
                    market="US",
                    side="BUY",
                    signal_bar_date="2026-12-01",
                    filled_bar_date="2026-12-02",
                    filled_qty=100.0,
                    fill_price=900.0,
                    notional=90000.0,
                    fee=9.0,
                    slippage_bps=5.0,
                    status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="vord_s3c1_2",
                    deployment_id=1,
                    symbol="NVDA",
                    market="US",
                    side="SELL",
                    signal_bar_date="2026-12-05",
                    filled_bar_date="2026-12-06",
                    filled_qty=20.0,
                    fill_price=970.0,
                    notional=19400.0,
                    fee=2.0,
                    slippage_bps=3.0,
                    realized_pnl=1400.0,
                    status="FILLED",
                ),
            ]
        )

        # Broker account with one valid order+fill and one orphan fill.
        acct = BrokerAccount(
            id=1,
            name="测试券商账户",
            broker="okx",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            credentials_encrypted=None,
            config_json="{}",
            status="ACTIVE",
            is_default=False,
        )
        db.add(acct)
        db.flush()
        order = ExecutionOrder(
            id=1,
            client_order_id="QP-S3C1-1",
            account_id=1,
            broker="okx",
            environment="PAPER",
            symbol="NVDA",
            market="us_equity",
            side="BUY",
            quantity=10.0,
            reference_price=100.0,
            filled_qty=10.0,
            status="FILLED",
        )
        db.add(order)
        db.flush()
        db.add_all(
            [
                ExecutionFill(
                    order_id=1,
                    account_id=1,
                    broker="okx",
                    client_order_id="QP-S3C1-1",
                    venue_fill_id="fill-valid-1",
                    symbol="NVDA",
                    side="BUY",
                    fill_qty=10.0,
                    fill_price=100.0,
                    fee=1.0,
                ),
                ExecutionFill(
                    order_id=999,
                    account_id=1,
                    broker="okx",
                    client_order_id="QP-MISSING",
                    venue_fill_id="fill-orphan-1",
                    symbol="NVDA",
                    side="BUY",
                    fill_qty=5.0,
                    fill_price=101.0,
                    fee=1.0,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()


def test_fleet_ledger_is_the_primary_simulated_book(ledger_env):
    from services.deployment_ledger import DEPLOYMENT_LEDGER_SOURCE, get_fleet_ledger

    _seed_ledger()
    ledger = get_fleet_ledger()
    assert ledger["source"] == DEPLOYMENT_LEDGER_SOURCE
    assert ledger["available"] is True
    assert ledger["deployments_count"] == 2
    assert ledger["position_rows_count"] == 2
    assert ledger["non_zero_positions_count"] == 2
    assert ledger["orders"]["filled_total"] == 2
    assert ledger["legacy_simulated_account"]["status"] == "READONLY_DEPRECATED"
    # Natural-currency totals are kept; CNY/USD/HKD views are converted.
    assert ledger["views"]["USD"]["equity"] > 0
    assert ledger["views"]["CNY"]["equity"] > 0


def test_weekly_portfolio_and_journal_read_fleet_not_legacy(ledger_env, monkeypatch):
    from decision import weekly_digest as wd
    from services import deployment_ledger as dl

    _seed_ledger()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(
        dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    )
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})

    pf = wd._collect_portfolio_multi_fx()
    assert pf["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert pf["fleet"]["deployments_count"] == 2
    assert pf["fleet"]["position_rows_count"] == 2
    assert pf["views"]["CNY"]["total_nav"] > 0
    assert pf["views"]["CNY"]["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE

    journal = wd._collect_journal_7d(datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    assert journal["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert journal["filled_orders_total"] == 2
    assert journal["closed_roundtrips_total"] == 1
    assert journal["realized_pnl_total"] == 10080.0
    assert journal["realized_pnl_total_native"] == 1400.0


def test_orphan_fill_is_isolated_and_not_counted(ledger_env):
    from trading import execution_service as es

    _seed_ledger()
    result = es.reconcile_execution_fills(apply=True)
    assert result["total"] == 2
    assert result["valid"] == 1
    assert result["orphans"] == 1

    listed = es.list_execution_fills(limit=10)
    assert listed["count"] == 1
    assert listed["orphan_count"] == 1
    assert listed["items"][0]["venue_fill_id"] == "fill-valid-1"

    with_orphans = es.list_execution_fills(limit=10, include_orphans=True)
    assert with_orphans["count"] == 2
    assert {o["orphan_reason"] for o in with_orphans["orphans"]} == {"ORDER_MISSING"}

    integrity = es.verify_execution_referential_integrity()
    assert integrity["ok"] is True
    assert integrity["isolated_orphan_count"] == 1
    assert integrity["orphan_marked_count"] == 1


def test_delete_account_archives_history_and_creates_no_new_orphan(ledger_env):
    from database import SessionLocal
    from models.trading import BrokerAccount, ExecutionFill
    from trading import execution_service as es

    _seed_ledger()
    # A second non-default account to delete (the seeded one is also non-default).
    result = es.delete_broker_account(1)
    assert result["deleted"] is True
    assert result.get("archived") is True

    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=1).first()
        assert acct is not None and acct.status == "ARCHIVED"
        # history is preserved; fill->order reference remains resolvable
        assert db.query(ExecutionFill).count() == 2
    finally:
        db.close()

    es.reconcile_execution_fills(apply=True)
    integrity = es.verify_execution_referential_integrity()
    assert integrity["ok"] is True

    accounts = es.list_broker_accounts()
    assert all(item["id"] != 1 for item in accounts["accounts"])


def test_legacy_simulated_account_is_readonly_and_not_primary(ledger_env, monkeypatch):
    from decision import weekly_digest as wd
    from services import deployment_ledger as dl

    _seed_ledger()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(
        dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    )
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})

    from database import SessionLocal
    from models.trade import SimulatedAccount

    db = SessionLocal()
    try:
        before = float(db.query(SimulatedAccount).first().cash)
    finally:
        db.close()

    pf = wd._collect_portfolio_multi_fx()
    assert pf["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert pf["legacy_simulated_account"]["status"] == "READONLY_DEPRECATED"

    db = SessionLocal()
    try:
        after = float(db.query(SimulatedAccount).first().cash)
        assert after == before == 200000.0
    finally:
        db.close()


def test_aggregated_portfolio_headline_reads_fleet_and_labels_broker_legacy(ledger_env, monkeypatch):
    from services import deployment_ledger as dl
    from trading import execution_service as es

    _seed_ledger()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(
        dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    )
    payload = es.get_aggregated_portfolio()
    assert payload["ledger_primary"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert payload["deployment_ledger"]["deployments_count"] == 2
    assert payload["deployment_ledger"]["position_rows_count"] == 2
    assert payload["deployment_ledger"]["orders"]["filled_total"] == 2
    # Headline totals are the fleet; legacy broker totals are explicitly separated/read-only.
    assert payload["totals_by_currency"]["USD"]["total_equity"] > 0
    assert payload["shadow_fleet"]["total_equity_cny"] == payload["deployment_ledger"]["views"]["CNY"]["equity"]
    assert payload["shadow_fleet"]["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert payload["broker_ledger"]["status"] == "LEGACY_READONLY"
    broker_usd = payload["broker_ledger"]["totals_by_currency"]["USD"]["total_equity"]
    fleet_usd = payload["totals_by_currency"]["USD"]["total_equity"]
    assert broker_usd != fleet_usd  # 两套账本显式分开，headline 是舰队


def _seed_mixed_currency():
    from database import SessionLocal
    from models.engine_models import EngineDeployment, EngineVirtualOrder

    db = SessionLocal()
    try:
        db.add_all(
            [
                EngineDeployment(
                    id=11, name_zh="US", version_id=11, mode="VIRTUAL_PAPER", universe_ref="pool:US",
                    benchmark_symbol="SPY", initial_capital=100000.0, cash=100000.0,
                    current_equity=100000.0, peak_equity=100000.0, status="RUNNING", guardian_state="HEALTHY",
                ),
                EngineDeployment(
                    id=12, name_zh="CN", version_id=12, mode="VIRTUAL_PAPER", universe_ref="pool:CN",
                    benchmark_symbol="510300.SH", initial_capital=100000.0, cash=100000.0,
                    current_equity=100000.0, peak_equity=100000.0, status="RUNNING", guardian_state="HEALTHY",
                ),
                EngineDeployment(
                    id=13, name_zh="HK", version_id=13, mode="VIRTUAL_PAPER", universe_ref="pool:HK",
                    benchmark_symbol="2800.HK", initial_capital=100000.0, cash=100000.0,
                    current_equity=100000.0, peak_equity=100000.0, status="RUNNING", guardian_state="HEALTHY",
                ),
            ]
        )
        db.add_all(
            [
                EngineVirtualOrder(
                    order_uid="mix_us_sell", deployment_id=11, symbol="NVDA", market="US", side="SELL",
                    signal_bar_date="2026-12-01", filled_bar_date="2026-12-02", filled_qty=1.0,
                    fill_price=110.0, notional=110.0, fee=1.0, realized_pnl=100.0, status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="mix_cn_sell", deployment_id=12, symbol="600900.SH", market="CN", side="SELL",
                    signal_bar_date="2026-12-01", filled_bar_date="2026-12-02", filled_qty=10.0,
                    fill_price=30.0, notional=300.0, fee=7.2, realized_pnl=720.0, status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="mix_hk_sell", deployment_id=13, symbol="0700.HK", market="HK", side="SELL",
                    signal_bar_date="2026-12-01", filled_bar_date="2026-12-02", filled_qty=1.0,
                    fill_price=400.0, notional=400.0, fee=0.78, realized_pnl=78.0, status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="mix_cash_reject", deployment_id=11, symbol="NVDA", market="US", side="BUY",
                    signal_bar_date="2026-12-03", filled_bar_date="2026-12-03", filled_qty=0.0,
                    fill_price=110.0, notional=0.0, fee=0.0, status="REJECTED_CASH",
                ),
                EngineVirtualOrder(
                    order_uid="mix_risk_reject", deployment_id=12, symbol="600900.SH", market="CN", side="BUY",
                    signal_bar_date="2026-12-03", filled_bar_date="2026-12-03", filled_qty=0.0,
                    fill_price=30.0, notional=0.0, fee=0.0, status="REJECTED_RISK_GUARD",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()


def test_fleet_ledger_converts_mixed_currency_realized_and_fees(ledger_env, monkeypatch):
    from decision import weekly_digest as wd
    from services import deployment_ledger as dl

    _seed_mixed_currency()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})

    ledger = dl.get_fleet_ledger()
    assert ledger["orders"]["base_currency"] == "CNY"
    assert ledger["orders"]["realized_pnl"] == 1512.0
    assert ledger["orders"]["fees"] == 15.12
    assert ledger["orders"]["native"]["realized_pnl"] == 898.0
    assert ledger["orders"]["native"]["fees"] == 8.98
    assert ledger["orders"]["risk_rejected_total"] == 1
    assert ledger["orders"]["cash_rejected_total"] == 1
    assert ledger["views"]["CNY"]["realized_pnl"] == 1512.0
    assert ledger["views"]["CNY"]["fees"] == 15.12
    assert ledger["views"]["USD"]["realized_pnl"] == 210.0
    assert ledger["views"]["USD"]["fees"] == 2.1

    pf = wd._collect_portfolio_multi_fx()
    journal = wd._collect_journal_7d(datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    # One CNY realized value across ledger / portfolio fleet / journal.
    assert pf["fleet"]["realized_pnl"] == journal["realized_pnl_total"] == ledger["views"]["CNY"]["realized_pnl"]
    assert pf["fleet"]["realized_pnl_native"] == journal["realized_pnl_total_native"] == 898.0
    assert journal["base_currency"] == "CNY"
    assert journal["risk_rejected_count"] == 1
    assert journal["cash_rejected_count"] == 1


def test_weekly_risk_rejected_excludes_cash_rejections(ledger_env, monkeypatch):
    from database import SessionLocal
    from decision import weekly_digest as wd
    from models.engine_models import EngineVirtualOrder

    _seed_ledger()
    db = SessionLocal()
    try:
        db.add(
            EngineVirtualOrder(
                order_uid="cash_only_reject", deployment_id=1, symbol="NVDA", market="US", side="BUY",
                signal_bar_date="2026-12-03", filled_bar_date="2026-12-03", filled_qty=0.0,
                fill_price=900.0, notional=0.0, fee=0.0, status="REJECTED_CASH",
            )
        )
        db.commit()
    finally:
        db.close()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})
    journal = wd._collect_journal_7d(datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    assert journal["risk_rejected_count"] == 0
    assert journal["cash_rejected_count"] == 1
