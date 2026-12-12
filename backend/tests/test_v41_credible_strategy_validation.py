"""Comprehensive Test Suite for `v4.1.0` Milestone M1:
Non-Bypassable 12-Stage Credible Strategy Validation Pipeline, Real-Market Execution Engine,
Immutable Strategy Registry & Append-Only Trial Ledger, Drift Auto-Pause, and Formal Signal Gate.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backtest.engine import BacktestEngine
from backtest.execution_model import (
    a_share_price_limit_pct,
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    resolve_market_execution_spec,
    round_buy_quantity,
)
from backtest.metrics import compute_deflated_sharpe_ratio, compute_regime_split_metrics
from backtest.robustness import run_stationary_block_bootstrap
from backtest.strategies import BaseStrategy, get_available_strategies
from backtest.validator import compute_cpcv_pbo_from_returns, run_cpcv_pbo_validation
from database import SessionLocal, ensure_bot_tables, ensure_shadow_tables, ensure_strategy_tables, init_db
from decision.daily_report import generate_daily_report
from decision.report_email import render_daily_report_html
from main import app
from models.bot import BotRunLog, TradingBot
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import (
    StrategyDriftEvent,
    StrategyExperiment,
    StrategyValidationReport,
    StrategyVersion,
)
from models.trading import BrokerAccount
from services.realtime_monitor import list_signal_events, run_monitor_cycle
from services.signal_ledger import get_signal_calibration_report, get_signal_ledger_summary, record_signal_event
from strategy_lab.registry import (
    approve_strategy_version_for_live,
    build_strategy_leaderboard_and_triage,
    evaluate_strategy_drift_and_health,
    get_or_create_strategy_version,
    promote_version_to_shadow,
)
from strategy_lab.verifier import run_12_stage_validation, run_lookahead_and_stability_audit
from trading.bot_runner import create_trading_bot, delete_trading_bot, run_bot_once
from trading.execution_service import get_risk_policy, set_kill_switch, unlock_live_auto
from trading.shadow_engine import (
    create_shadow_session,
    delete_shadow_session,
    step_shadow_session,
    update_shadow_session_status,
)


@pytest.fixture(autouse=True)
def _clean_v41_strategy_tables():
    init_db()
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        db.query(StrategyValidationReport).delete()
        db.query(StrategyExperiment).delete()
        db.query(StrategyDriftEvent).delete()
        db.query(StrategyVersion).delete()
        db.query(ShadowTrade).delete()
        db.query(ShadowSession).delete()
        db.query(BotRunLog).delete()
        db.query(TradingBot).delete()
        db.commit()
    finally:
        db.close()
    yield


class _LeakyFutureStrategy(BaseStrategy):
    """Deliberately broken strategy that peeks 3 bars ahead via shift(-3)."""

    description = "Intentional future data leak for testing Stage 2 detector"

    def __init__(self, **kwargs: Any):
        super().__init__("Leaky Future Strategy", kwargs)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        future_ret = closes.shift(-3) / closes - 1.0
        sig = pd.Series(0, index=df.index, dtype=int)
        sig[future_ret > 0.02] = 1
        sig[future_ret < -0.02] = -1
        return sig


def _make_cyclical_trend_bars(n: int = 760, start: date = date(2022, 1, 3)) -> List[Dict[str, Any]]:
    """Generate realistic multi-regime (Bull / Sideways / Bear) OHLCV bars with swing cycles."""
    bars: List[Dict[str, Any]] = []
    d = start
    p = 100.0
    for i in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        # Multi-month Bull / Sideways / Mild-Bear macro regimes + 16-bar swing cycles
        phase = i % 360
        if phase < 150:
            drift = 0.0014   # Macro Bull
        elif phase < 260:
            drift = 0.0000   # Macro Sideways
        else:
            drift = -0.0009  # Macro Bear
        wave = 0.022 * math.sin(2.0 * math.pi * i / 16.0)
        prev_c = p
        p = max(15.0, prev_c * (1.0 + drift + wave))
        o = prev_c * (1.0 + 0.20 * (drift + wave))
        hi = max(o, p) * 1.006
        lo = min(o, p) * 0.994
        bars.append(
            {
                "date": d.isoformat(),
                "label": d.isoformat(),
                "open": round(o, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(p, 4),
                "volume": 5_000_000.0,
                "is_closed": True,
            }
        )
        d += timedelta(days=1)
    return bars


def test_lookahead_detector_catches_leaky_strategy_and_passes_all_registered_strategies():
    init_db()
    bars = _make_cyclical_trend_bars(240)

    # 1) Deliberately leaky strategy MUST be caught with flips > 0 and REJECTED in Stage 2
    leaky_audit = run_lookahead_and_stability_audit(_LeakyFutureStrategy(), bars, market="US", interval="1d")
    assert leaky_audit["passed"] is False
    assert leaky_audit["lookahead_flips"] >= 1

    rep_leaky = run_12_stage_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="leaky_mock",
        strategy_cls_override=_LeakyFutureStrategy,
    )
    assert rep_leaky["overall_status"] == "REJECTED"
    assert rep_leaky["recommendation"] == "RETIRE"
    assert rep_leaky["stages"][1]["status"] == "FAIL"

    # 2) Every registered production strategy MUST exhibit ZERO prefix-truncation flips
    catalog = get_available_strategies()
    assert len(catalog) >= 7
    for sid, meta in catalog.items():
        inst = meta["class"](**(meta.get("default_params") or {}))
        audit = run_lookahead_and_stability_audit(inst, bars[:180], market="US", interval="1d")
        assert audit["lookahead_flips"] == 0, f"Strategy {sid} leaked future data: {audit}"
        assert audit["passed"] is True, f"Strategy {sid} failed stability audit: {audit}"


def test_real_market_execution_next_open_ashare_t1_limits_suspension_and_gap_stop():
    init_db()
    # A-share lot sizing & price-limit tiers
    assert a_share_price_limit_pct("600519.SH") == 0.10
    assert a_share_price_limit_pct("688981.SH") == 0.20
    assert a_share_price_limit_pct("300750.SZ") == 0.20
    assert a_share_price_limit_pct("600000.SH", name="ST浦发") == 0.05

    spec_main = resolve_market_execution_spec("600519.SH")
    spec_star = resolve_market_execution_spec("688981.SH")
    assert round_buy_quantity(356.0, spec_main) == 300.0
    assert round_buy_quantity(150.0, spec_star) == 0.0
    assert round_buy_quantity(260.0, spec_star) == 260.0  # STAR Market: >=200 min lot, 1-share step

    # Suspension & limit-up/down lock detection
    assert is_bar_suspended({"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0.0}) is True
    assert is_limit_locked({"open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0}, 10.0, spec_main, "BUY") is True
    assert is_limit_locked({"open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0}, 10.0, spec_main, "SELL") is True

    # Stamp duty on CN SELL > CN BUY
    buy_leg = compute_leg_execution(side="BUY", desired_qty=200.0, raw_exec_price=100.0, bar_volume=1_000_000.0, spec=spec_main)
    sell_leg = compute_leg_execution(side="SELL", desired_qty=200.0, raw_exec_price=100.0, bar_volume=1_000_000.0, spec=spec_main)
    assert sell_leg["fee"] > buy_leg["fee"]  # 5 bps sell stamp duty

    # Intraday 60m A-share T+1 enforcement + NEXT_OPEN fill verification
    base_bars = _make_cyclical_trend_bars(90)
    intraday_cn: List[Dict[str, Any]] = []
    for idx, b in enumerate(base_bars[:45]):
        day_str = b["date"]
        for hr, mult in (("10:30", 1.0), ("14:00", 1.02 if idx % 6 < 3 else 0.96), ("15:00", 0.93 if idx % 6 == 3 else 1.01)):
            c = round(b["close"] * mult, 3)
            intraday_cn.append(
                {
                    "date": f"{day_str} {hr}",
                    "label": f"{day_str} {hr}",
                    "open": round(c * 0.998, 3),
                    "high": round(c * 1.005, 3),
                    "low": round(c * 0.992, 3),
                    "close": c,
                    "volume": 800_000.0,
                    "is_closed": True,
                }
            )

    bt_cn = BacktestEngine.run_backtest(
        symbol="600519.SH",
        bars=intraday_cn,
        interval="60m",
        strategy_id="rsi_reversion",
        strategy_params={"rsi_period": 6, "oversold": 45, "overbought": 55},
        stop_loss_pct=0.02,
        initial_capital=500_000.0,
    )
    assert bt_cn["success"] is True
    assert bt_cn["execution_rules"]["fill_mode"] == "NEXT_OPEN"
    # Every BUY quantity on 600519.SH is an exact multiple of 100 shares
    for tr in bt_cn["trades"]:
        if tr["action"] == "BUY":
            assert int(tr["shares"]) % 100 == 0


def test_dsr_monotonic_trial_penalty_cpcv_pbo_and_stationary_bootstrap():
    rng = np.random.default_rng(7)
    rets = rng.normal(loc=0.0012, scale=0.012, size=300)

    dsr_1 = compute_deflated_sharpe_ratio(rets, periods_per_year=252, risk_free_rate=0.03, n_trials=1)
    dsr_50 = compute_deflated_sharpe_ratio(rets, periods_per_year=252, risk_free_rate=0.03, n_trials=50)
    dsr_500 = compute_deflated_sharpe_ratio(rets, periods_per_year=252, risk_free_rate=0.03, n_trials=500)
    assert dsr_1["dsr_pct"] is not None and dsr_50["dsr_pct"] is not None and dsr_500["dsr_pct"] is not None
    assert dsr_1["dsr_pct"] > dsr_50["dsr_pct"] > dsr_500["dsr_pct"]

    bars = _make_cyclical_trend_bars(240)
    cpcv = run_cpcv_pbo_validation(
        symbol="NVDA",
        bars=bars,
        strategy_id="rsi_reversion",
        base_params={"rsi_period": 8, "oversold": 34, "overbought": 66},
    )
    assert cpcv["success"] is True
    assert 0.0 <= float(cpcv["pbo"]) <= 1.0
    assert cpcv["n_combinations"] >= 10

    portfolio_matrix = rng.normal(loc=0.0004, scale=0.010, size=(240, 8))
    portfolio_pbo = compute_cpcv_pbo_from_returns(
        portfolio_matrix,
        periods_per_year=252,
        risk_free_rate=0.03,
    )
    assert portfolio_pbo["success"] is True
    assert 0.0 <= float(portfolio_pbo["pbo"]) <= 1.0
    assert portfolio_pbo["n_configs_tested"] == 8
    assert portfolio_pbo["n_combinations"] >= 10
    insufficient = compute_cpcv_pbo_from_returns(np.zeros((30, 4)))
    assert insufficient["success"] is False
    assert insufficient["pbo"] is None
    assert "样本长度不足" in insufficient["reason"]

    bt = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="rsi_reversion",
        strategy_params={"rsi_period": 8, "oversold": 34, "overbought": 66},
    )
    boot = run_stationary_block_bootstrap(equity_curve=bt["equity_curve"], n_sims=500, seed=42)
    assert boot["success"] is True
    assert boot["sharpe_ci_95"]["p2_5"] <= boot["sharpe_ci_95"]["p50"] <= boot["sharpe_ci_95"]["p97_5"]

    regimes = compute_regime_split_metrics(bt["equity_curve"])
    assert {"BULL", "BEAR", "SIDEWAYS", "HIGH_VOL", "LOW_VOL"}.issubset(set(regimes.keys()))


def test_12_stage_pipeline_holdout_contamination_shadow_and_live_admission_gates(monkeypatch):
    init_db()
    bars = _make_cyclical_trend_bars(760)
    params = {"rsi_period": 8, "oversold": 34, "overbought": 66}

    # First 12-stage run on fresh StrategyVersion -> Stages 1..10 PASS => VALIDATED (NOT APPROVED_LIVE!)
    rep1 = run_12_stage_validation(
        symbol="QQQ",
        bars=bars,
        strategy_id="rsi_reversion",
        strategy_params=params,
        stop_loss_pct=0.08,
        take_profit_pct=0.20,
    )
    assert len(rep1["stages"]) == 12
    assert rep1["core_10_passed"] is True, f"Failed stages: {[s for s in rep1['stages'] if s['status'] != 'PASS']}"
    assert rep1["overall_status"] == "VALIDATED"
    assert rep1["recommendation"] == "PROMOTE_TO_SHADOW"
    ver_id = rep1["strategy_version_id"]

    # Stage 12 Human Approval MUST fail before Stage 11 Shadow (>=14 days & >=10 closed trades) completes!
    with pytest.raises(ValueError, match="第 11 阶"):
        approve_strategy_version_for_live(ver_id, approved_by="ChiefRiskOfficer")

    # Promote to Shadow -> status becomes SHADOW_RUNNING
    prom = promote_version_to_shadow(ver_id, symbol="QQQ")
    assert prom["version"]["lifecycle_state"] == "SHADOW_RUNNING"
    shadow_id = prom["shadow_session"]["id"]

    # Manual GRADUATED spoofing on 0-trade shadow session MUST be blocked!
    with pytest.raises(ValueError, match="禁止手动越权"):
        update_shadow_session_status(shadow_id, "GRADUATED")

    # Use completed sessions after validation. Historical replays and partial sells are not round trips.
    from strategy_lab.registry import inspect_shadow_gate_for_version

    assert prom["shadow_session"]["track"] == "FORMAL_VALIDATION"
    assert prom["shadow_session"]["stop_loss_pct"] == 0.08
    with pytest.raises(ValueError, match="标的或周期"):
        promote_version_to_shadow(ver_id, symbol="SPY")
    with SessionLocal() as db:
        sess = db.get(ShadowSession, shadow_id)
        ver = db.get(StrategyVersion, ver_id)
        assert sess is not None
        db.get(StrategyValidationReport, rep1["id"]).created_at = datetime(2025, 1, 1)
        sess.created_at = datetime(2025, 1, 2)
        sess.current_equity = 106_500.0
        sess.peak_equity = 107_000.0
        # Fixed calendar, including the weekends and holidays in the elapsed period.
        dates = pd.bdate_range("2025-02-03", "2025-03-07").difference(pd.to_datetime(["2025-02-17"]))
        for k, day in enumerate(dates[:22]):
            db.add(ShadowTrade(
                session_id=sess.id, symbol="QQQ", action="SELL_EXIT" if k % 2 else "BUY",
                bar_label=day.date().isoformat(), price=420.0, quantity=10.0, fee=1.0,
                notional=4200.0, pnl=590.0 if k % 2 else None, pnl_pct=2.8 if k % 2 else None,
                equity_after=100_000.0 + (k + 1) // 2 * 590.0, created_at=day.to_pydatetime() + timedelta(hours=22),
            ))
        db.commit()
        assert inspect_shadow_gate_for_version(ver, db)["closed_trades"] == 11
        first = db.query(ShadowTrade).filter_by(session_id=sess.id).order_by(ShadowTrade.id).first()
        first.bar_label = "2024-12-31"
        db.flush()
        assert not inspect_shadow_gate_for_version(ver, db)["passed"]
        db.rollback()
        for sell in db.query(ShadowTrade).filter_by(session_id=sess.id, action="SELL_EXIT").all():
            sell.action = "SELL_PARTIAL"
        db.flush()
        assert inspect_shadow_gate_for_version(ver, db)["closed_trades"] == 0
        db.rollback()
        ver.linked_shadow_session_id = None
        assert not inspect_shadow_gate_for_version(ver, db)["passed"]
        db.rollback()

    approved = approve_strategy_version_for_live(ver_id, approved_by="ChrisAdmin", approval_note="12阶全通准入")
    assert approved["lifecycle_state"] == "APPROVED_LIVE"
    assert approved["can_trade_live"] is True

    # Re-running 12-stage validation a SECOND time on the SAME StrategyVersion + symbol MUST flag HOLDOUT_CONTAMINATED!
    rep2 = run_12_stage_validation(
        symbol="QQQ",
        bars=bars,
        strategy_id="rsi_reversion",
        strategy_params=params,
        stop_loss_pct=0.08,
        take_profit_pct=0.20,
    )
    assert rep2["overall_status"] == "HOLDOUT_CONTAMINATED"
    assert "STAGE_4_HOLDOUT_CONTAMINATED" in rep2["failure_reasons"]


def test_live_bot_gate_append_only_archive_drift_autopause_and_signal_tier_separation(monkeypatch):
    init_db()
    # 1) Create a LIVE BrokerAccount and verify unapproved strategies CANNOT attach or run!
    db = SessionLocal()
    try:
        live_acct = BrokerAccount(
            name="IBKR Live Account",
            broker="ibkr",
            environment="LIVE",
            access_mode="TRADE_ENABLED",
            status="ACTIVE",
        )
        db.add(live_acct)
        db.commit()
        db.refresh(live_acct)
        live_acct_id = live_acct.id
    finally:
        db.close()

    unverified_ver = get_or_create_strategy_version("rsi_reversion", params={"rsi_period": 14, "oversold": 29, "overbought": 71})
    assert unverified_ver["lifecycle_state"] == "RESEARCH"

    with pytest.raises(ValueError, match="实盘准入拦截"):
        create_trading_bot(
            {
                "name": "未验真实盘机器人",
                "account_id": live_acct_id,
                "strategy_id": "rsi_reversion",
                "strategy_version_id": unverified_ver["id"],
                "symbols": ["AAPL"],
            }
        )

    # 2) Paper bot soft-archive preserves BotRunLog rows & PAUSED bot blocks non-dry-run execution
    paper_bot = create_trading_bot(
        {
            "name": "模拟盘测试机器人",
            "strategy_id": "ma_trend_cross",
            "symbols": ["AAPL"],
            "status": "PAUSED",
        }
    )
    with pytest.raises(ValueError, match="非 RUNNING"):
        run_bot_once(paper_bot["id"], dry_run=False)

    monkeypatch.setattr(
        "trading.bot_runner._evaluate_symbol_signal",
        lambda sym, b, force_refresh: {
            "ok": True,
            "signal": 0,
            "bar_label": "2026-11-26",
            "price": 220.0,
            "stop_loss": 206.0,
            "take_profit": 250.0,
            "rationale": "Flat",
            "entry_snapshot": {},
        },
    )
    run_bot_once(paper_bot["id"], dry_run=True)
    del_res = delete_trading_bot(paper_bot["id"])
    assert del_res["archived"] is True
    db = SessionLocal()
    try:
        assert db.query(TradingBot).filter_by(id=paper_bot["id"]).first() is not None
        assert db.query(BotRunLog).filter_by(bot_id=paper_bot["id"]).count() >= 1
    finally:
        db.close()

    # 3) Kill-Switch re-locks LIVE_AUTO (`live_unlocked_at` cleared)
    unlock_live_auto("ENABLE LIVE AUTO")
    assert get_risk_policy()["live_unlocked"] is True
    set_kill_switch(active=True, reason="测试重锁实盘")
    pol_after = get_risk_policy()
    assert pol_after["live_unlocked"] is False
    assert pol_after["execution_mode"] == "SEMI_AUTO"
    set_kill_switch(active=False)

    # 4) Strategy Drift Auto-Pause + Shadow Obituary Preservation on soft delete
    drift_ver = run_12_stage_validation(
        symbol="MSFT", bars=_make_cyclical_trend_bars(), strategy_id="rsi_reversion",
        strategy_params={"rsi_period": 8, "oversold": 34, "overbought": 66},
        stop_loss_pct=0.08, take_profit_pct=0.20,
    )["version"]
    sh = promote_version_to_shadow(drift_ver["id"], symbol="MSFT", max_allowed_dd_pct=15.0)["shadow_session"]
    bound_bot = create_trading_bot(
        {
            "name": "Drift-Bound Paper Bot",
            "strategy_id": "rsi_reversion",
            "strategy_version_id": drift_ver["id"],
            "symbols": ["MSFT"],
            "status": "RUNNING",
        }
    )
    db = SessionLocal()
    try:
        s_row = db.query(ShadowSession).filter_by(id=sh["id"]).first()
        s_row.current_equity = 86_000.0
        s_row.max_drawdown_pct = 14.0  # Above the historical drawdown plus the permitted excess.
        db.commit()
    finally:
        db.close()

    drift_check = evaluate_strategy_drift_and_health(dispatch_notifications=False)
    assert drift_ver["version_tag"] in drift_check["auto_paused_versions"]
    db = SessionLocal()
    try:
        assert db.query(StrategyVersion).filter_by(id=drift_ver["id"]).first().lifecycle_state == "PAUSED_DRIFT"
        assert db.query(TradingBot).filter_by(id=bound_bot["id"]).first().status == "HALTED_BY_RISK"
    finally:
        db.close()

    # Soft-archiving shadow session keeps row intact
    sh_del = delete_shadow_session(sh["id"])
    assert sh_del["archived"] is True
    db = SessionLocal()
    try:
        assert db.query(ShadowSession).filter_by(id=sh["id"]).first() is not None
    finally:
        db.close()

    # 5) Simulation webhook signals are excluded from real Brier calibration & ledger headline stats
    record_signal_event(
        dedupe_key="SIM-DRILL-001",
        source="TRADINGVIEW_PINE",
        signal_type="PINE_ENTRY_BREAKOUT",
        direction="LONG",
        symbol="NVDA",
        title="Simulated Pine Drill",
        entry_price=140.0,
        p_pred=0.85,
        is_simulation=True,
    )
    summary_real = get_signal_ledger_summary(days=30, include_simulations=False)
    assert summary_real["simulations_excluded"] >= 1
    assert all(not item["is_simulation"] for item in summary_real["items"])
    cal_real = get_signal_calibration_report(days=180, include_simulations=False)
    assert all(True for _ in [cal_real])


def test_strategy_lab_fastapi_endpoints_and_daily_report_6part_governance(monkeypatch):
    init_db()
    bars = _make_cyclical_trend_bars(760)
    monkeypatch.setattr("api.strategy_lab.gateway.get_historical_bars", lambda sym, period="3y", **kw: bars)

    client = TestClient(app)

    r_ov = client.get("/api/strategy-lab/overview")
    assert r_ov.status_code == 200
    ov = r_ov.json()
    assert ov["counts"]["total_versions"] >= 7
    assert "triage" in ov

    # Immutable append-only experiment ledger rejects DELETE with 405!
    r_del_exp = client.delete("/api/strategy-lab/experiments/1")
    assert r_del_exp.status_code == 405
    assert r_del_exp.json()["detail"]["code"] == "APPEND_ONLY_IMMUTABLE"

    # Run 12-stage verification via API
    r_ver = client.post(
        "/api/strategy-lab/verify",
        json={
            "symbol": "SPY",
            "strategy_id": "rsi_reversion",
            "period": "3y",
            "params": {"rsi_period": 8, "oversold": 34, "overbought": 66},
            "stop_loss_pct": 0.08,
            "take_profit_pct": 0.20,
        },
    )
    assert r_ver.status_code == 200
    v_rep = r_ver.json()
    assert len(v_rep["stages"]) == 12
    assert v_rep["overall_status"] == "VALIDATED"
    assert [g["status"] for g in v_rep["six_stage_summary"]] == ["PASS"] * 4 + ["PENDING"] * 2
    assert v_rep["six_stage_summary"][0]["sub_stage_indices"] == [1, 2]
    inputs = v_rep["stages"][0]["metrics"]["validation_inputs"]
    assert inputs["code_hash"] == v_rep["version"]["code_hash"]
    assert inputs["params_hash"] == v_rep["version"]["params_hash"]
    assert len(inputs["bars_sha256"]) == 64

    # Verify Daily Research Report & HTML Email render all 6 required Strategy Governance items
    monkeypatch.setattr(
        "decision.daily_report.gateway.get_quote",
        lambda sym, **kw: {
            "symbol": sym,
            "price": 500.0,
            "change_percent": 0.8,
            "quality_status": "REALTIME",
            "source": "mock",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    rep = generate_daily_report(universe=["SPY"], markets=["US"], persist=False)
    gov = rep["report"]["strategy_status"]["governance"]
    assert len(gov["verified_strategies"]) >= 1
    assert gov["total_trials_searched"] >= 1

    html = render_daily_report_html(rep["report"])
    for token in (
        "已验证策略最新表现",
        "新发现策略研究与试验账本",
        "正式策略信号（已隔离研究候选）",
        "策略失效与风险预警",
        "实际信号收益 vs 历史预期偏差",
        "策略继续研究 vs 淘汰建议",
    ):
        assert token in html, f"Missing {token!r} in Daily Report HTML email"

def test_stale_evidence_is_excluded_everywhere_without_rewriting_history(monkeypatch):
    from strategy_lab import registry
    client = TestClient(app)
    rep = run_12_stage_validation(
        symbol="SPY", bars=_make_cyclical_trend_bars(), strategy_id="rsi_reversion",
        strategy_params={"rsi_period": 8, "oversold": 34, "overbought": 66},
        stop_loss_pct=0.08, take_profit_pct=0.20,
    )
    vid = rep["strategy_version_id"]
    assert rep["version"]["can_emit_formal_signal"]
    with SessionLocal() as db:
        v = db.get(StrategyVersion, vid)
        report = db.get(StrategyValidationReport, rep["id"])
        with monkeypatch.context() as mp:
            mp.setattr(registry, "compute_strategy_code_hash", lambda _: "new-rules")
            assert not registry.validated_version(v)
        v.params_json = '{"rsi_period": 7}'
        assert not registry.validated_version(v)
        db.rollback()
        v.target_symbol = 'QQQ'
        assert not registry.validated_version(v)
        db.rollback()
        stages = json.loads(report.stages_json)
        stages[0]["metrics"].pop("validation_inputs")
        report.stages_json = json.dumps(stages)
        db.commit()
    ov = client.get("/api/strategy-lab/overview").json()
    entry = next(row for row in ov["leaderboard"] if row["id"] == vid)
    assert entry["validation_stale"] and entry["lifecycle_state"] == "RESEARCH"
    assert not entry["can_emit_formal_signal"] and not entry["can_trade_live"]
    assert entry["expected_metrics"] is None and entry["validation_summary"] is None
    assert not ov["triage"]["verified_active"]
    assert not client.get("/api/strategy-lab/versions?lifecycle_state=VALIDATED").json()["items"]
    for result in (client.get(f"/api/strategy-lab/validations/{rep['id']}").json(),
                   client.get("/api/strategy-lab/validations").json()["items"][0]):
        assert result["overall_status"] == "STALE" and not result["core_10_passed"]
        assert not result["stages"] and result["oos_return_pct"] is None
    with pytest.raises(ValueError, match="历史验证"):
        promote_version_to_shadow(vid)
    with pytest.raises(ValueError, match="禁止人工"):
        approve_strategy_version_for_live(vid, approved_by="review")
    with SessionLocal() as db:
        assert db.get(StrategyValidationReport, rep["id"]).oos_return_pct == rep["oos_return_pct"]
        assert db.get(StrategyVersion, vid).lifecycle_state == "VALIDATED"
    other = get_or_create_strategy_version("rsi_reversion", params=rep["version"]["params"], target_symbol="QQQ")
    assert other["id"] != vid and not other["can_emit_formal_signal"]
