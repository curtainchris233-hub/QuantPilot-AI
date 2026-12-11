"""S3-C1 报表口径回归：日报持仓段与周报组合/成交段必须读部署虚拟账本。

只使用临时 SQLite（重绑 database 引擎），不触碰真实数据湖/账本。
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import database
from config import sqlite_url_for_path


@pytest.fixture()
def report_env(tmp_path, monkeypatch):
    orig_url = str(database.engine.url)
    database.rebind_database_engine(sqlite_url_for_path(tmp_path / "s3_reports.db"))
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


def _seed_fleet():
    from database import SessionLocal
    from models.engine_models import (
        EngineDeployment,
        EngineVirtualOrder,
        EngineVirtualPosition,
        EngineVirtualValuation,
    )
    from models.trade import SimulatedAccount

    db = SessionLocal()
    try:
        db.add(SimulatedAccount(base_currency="USD", starting_cash=200000.0, cash=200000.0))
        dep = EngineDeployment(
            id=1,
            name_zh="日报/周报测试部署",
            version_id=1,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="SPY",
            initial_capital=100000.0,
            cash=10000.0,
            current_equity=102000.0,
            peak_equity=102000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.flush()
        db.add(
            EngineVirtualValuation(
                deployment_id=1,
                bar_date="2026-12-09",
                cash=10000.0,
                holdings_value=92000.0,
                equity=102000.0,
                benchmark_equity=100000.0,
                drawdown_pct=0.0,
                holdings_count=1,
            )
        )
        db.add(
            EngineVirtualPosition(
                deployment_id=1,
                symbol="NVDA",
                market="US",
                currency="USD",
                quantity=100.0,
                avg_entry_price=1000.0,
                last_price=920.0,
                market_value=92000.0,
                unrealized_pnl=-8000.0,
            )
        )
        db.add_all(
            [
                EngineVirtualOrder(
                    order_uid="vord_report_1",
                    deployment_id=1,
                    symbol="NVDA",
                    market="US",
                    side="BUY",
                    signal_bar_date="2026-12-01",
                    filled_bar_date="2026-12-02",
                    filled_qty=100.0,
                    fill_price=1000.0,
                    notional=100000.0,
                    fee=10.0,
                    slippage_bps=4.0,
                    status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="vord_report_2",
                    deployment_id=1,
                    symbol="NVDA",
                    market="US",
                    side="SELL",
                    signal_bar_date="2026-12-05",
                    filled_bar_date="2026-12-06",
                    filled_qty=10.0,
                    fill_price=980.0,
                    notional=9800.0,
                    fee=2.0,
                    slippage_bps=4.0,
                    realized_pnl=-200.0,
                    status="FILLED",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()


def test_daily_holding_risks_reads_fleet_ledger(report_env):
    from decision.daily_report import _collect_holding_risks

    _seed_fleet()
    risks, note = _collect_holding_risks({}, datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    assert "部署舰队统一账本" in note
    assert "1 只" in note or "共 1 只" in note
    assert [r["symbol"] for r in risks] == ["NVDA"]
    assert risks[0]["provenance"]["source"].startswith("部署舰队统一账本")


def test_weekly_markdown_uses_fleet_ledger_not_legacy(report_env, monkeypatch):
    from decision import weekly_digest as wd
    from services import deployment_ledger as dl

    _seed_fleet()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(
        dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    )
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})

    pf = wd._collect_portfolio_multi_fx()
    journal = wd._collect_journal_7d(datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    assert pf["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    assert journal["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE

    signals = {
        "long_win_rate_pct": None,
        "defense_effectiveness_pct": None,
        "brier_score": None,
        "tv_webhook_summary": {"total": 0, "go_count": 0, "go_smaller_count": 0, "no_go_count": 0},
        "total_signals_7d": 0,
        "long_total_7d": 0,
        "long_settled_7d": 0,
        "defense_total_7d": 0,
        "defense_settled_7d": 0,
        "t1_wins": 0,
        "t1_losses": 0,
        "downward_scale_factor": None,
    }
    shadow = {"fleet": {}, "single_symbol": {}}
    forward_risk = {
        "imminent_macro_blackout": False,
        "macro_events": [],
        "earnings_7d": [],
        "vix": {"vix_spot": None, "vix_term_ratio": None, "state": "UNAVAILABLE", "hard_brake": False},
        "temperature": {"score": None, "zone_label": "未采样"},
    }
    md = wd._render_digest_markdown(
        period_key="2026-W50",
        week_start="2026-12-07",
        week_end="2026-12-13",
        portfolio_fx=pf,
        journal_7d=journal,
        signals_7d=signals,
        shadow=shadow,
        forward_risk=forward_risk,
    )
    assert "部署虚拟盘统一账本" in md
    assert "1,332,500" not in md
    assert "FILLED 成交" in md
    # CNY NAV must be derived from the deployment ledger (100k USD-equivalent + CNY zero here)
    assert pf["views"]["CNY"]["total_nav"] == round(102000.0 * 7.2, 2)


def test_weekly_has_only_one_fleet_nav_from_deployment_ledger(report_env, monkeypatch):
    from decision import weekly_digest as wd
    from services import deployment_ledger as dl

    _seed_fleet()
    rates = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8, "USDT": 1.0, "USDC": 1.0}
    monkeypatch.setattr(
        dl, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"}
    )
    monkeypatch.setattr(wd, "get_units_per_usd_snapshot", lambda force_refresh=False: {"rates_per_usd": rates, "fx_quality": "STATIC_FALLBACK"})

    pf = wd._collect_portfolio_multi_fx()
    shadow = wd._collect_shadow_mortality()
    fleet = shadow["fleet"]
    assert fleet["status"] == "AVAILABLE"
    assert fleet["ledger_source"] == dl.DEPLOYMENT_LEDGER_SOURCE
    # main table (CNY NAV) and §4 fleet NAV must be the same number from the same FX snapshot
    assert abs(float(fleet["total_equity_cny"]) - float(pf["views"]["CNY"]["total_nav"])) <= 0.01

    journal = wd._collect_journal_7d(datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    signals = {
        "long_win_rate_pct": None, "defense_effectiveness_pct": None, "brier_score": None,
        "tv_webhook_summary": {"total": 0, "go_count": 0, "go_smaller_count": 0, "no_go_count": 0},
        "total_signals_7d": 0, "long_total_7d": 0, "long_settled_7d": 0,
        "defense_total_7d": 0, "defense_settled_7d": 0, "t1_wins": 0, "t1_losses": 0,
        "downward_scale_factor": None,
    }
    forward_risk = {
        "imminent_macro_blackout": False, "macro_events": [], "earnings_7d": [],
        "vix": {"vix_spot": None, "vix_term_ratio": None, "state": "UNAVAILABLE", "hard_brake": False},
        "temperature": {"score": None, "zone_label": "未采样"},
    }
    md = wd._render_digest_markdown(
        period_key="2026-W50", week_start="2026-12-07", week_end="2026-12-13",
        portfolio_fx=pf, journal_7d=journal, signals_7d=signals, shadow=shadow, forward_risk=forward_risk,
    )
    nav = float(pf["views"]["CNY"]["total_nav"])
    nav_text = f"¥{nav:,.2f}"
    assert nav_text in md
    # the old autopilot fallback 7.20/7.80 NAV must never appear as a second fleet NAV
    assert "6,744,656" not in md
    assert md.count(nav_text) >= 2  # §1 main table + §4 fleet line
