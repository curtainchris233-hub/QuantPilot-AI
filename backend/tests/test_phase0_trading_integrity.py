"""Phase 0 trading integrity regressions.

Covers the four defects fixed in the Phase 0 audit follow-up:

* P0-1  Risk context must mark holdings to the freshest trustworthy price; when no
        trustworthy price exists it must fail closed instead of reusing a fill price.
* P1-3  Shadow (forward paper) fills must use NEXT_OPEN: signal on the decision bar
        close, fill at the next execution bar open - never the signal bar's own close.
* P1-4  Commission consistency: BUY commission joins the cost basis, so realized PnL
        equals the cash change (same convention as journal.py round-trip net).
* P0-3  Real-money auto trading stays structurally disabled.

Every test runs on a throwaway SQLite database, asserts on real ORM rows, and only
stubs the external data gateway (a network boundary, not the logic under test).
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database
from database import SessionLocal
from main import app
from models.shadow import ShadowSession, ShadowTrade
from models.trade import PortfolioHolding
from models.trading import BrokerAccount, RiskPolicy, StrategyPosition
from trading import execution_service
from trading.brokers.base import OrderRequest
from trading.brokers.local_paper import LocalPaperAdapter
from trading.risk_guard import LIVE_UNLOCK_PHRASE, RiskGuard
from trading.shadow_engine import create_shadow_session, step_shadow_session

# ---------------------------------------------------------------------------
# Test harness: temp DB + controllable market data boundary
# ---------------------------------------------------------------------------

MARKET = {"prices": {}, "unavailable": False}


def _quote(symbol, force_refresh=False):
    if MARKET["unavailable"]:
        return None
    px = MARKET["prices"].get(str(symbol).strip().upper())
    if not px:
        return None
    return {
        "symbol": symbol,
        "canonical_symbol": symbol,
        "price": float(px),
        "quality_status": "REALTIME",
        "status": "OK",
    }


def _bars(symbol, period=None, interval=None, closed_only=None, **kwargs):
    if MARKET["unavailable"]:
        return []
    px = MARKET["prices"].get(str(symbol).strip().upper())
    if not px:
        return []
    return [
        {
            "date": f"2026-11-{day:02d}",
            "open": float(px),
            "high": float(px),
            "low": float(px),
            "close": float(px),
            "volume": 1_000_000.0,
            "is_closed": True,
        }
        for day in range(1, 21)
    ]


@pytest.fixture()
def trading_db(monkeypatch, tmp_path):
    """Isolated SQLite DB so tests never touch backend/data/quantpilot.db."""
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "phase0_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'phase0.sqlite3'}")
    database.init_db()
    database.ensure_shadow_tables()
    MARKET["prices"] = {}
    MARKET["unavailable"] = False
    monkeypatch.setattr(execution_service.gateway, "get_quote", _quote)
    monkeypatch.setattr(execution_service.gateway, "get_historical_bars", _bars)
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        MARKET["prices"] = {}
        MARKET["unavailable"] = False
        execution_service.set_adapter_http_client_factory(None)
        database.rebind_database_engine(old_url)


def _local_account(db) -> BrokerAccount:
    acct = db.query(BrokerAccount).filter_by(broker="local_paper").order_by(BrokerAccount.id.asc()).first()
    assert acct is not None, "local_paper account was not seeded"
    return acct


def _submit(client, **overrides):
    payload = {
        "symbol": "AAPL",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 10,
        "limit_price": 100.0,
        "reference_price": 100.0,
        "stop_loss_price": 90.0,
        "take_profit_price": 120.0,
    }
    payload.update(overrides)
    response = client.post("/api/trading/orders/intent", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _check_items(risk_dict, rule):
    return [c for c in (risk_dict.get("checks") or []) if c.get("rule") == rule]


# ---------------------------------------------------------------------------
# P0-1  Mark-to-market + circuit breakers
# ---------------------------------------------------------------------------


def test_p0_risk_equity_tracks_market_and_loss_breakers_trip(trading_db):
    """A real -50% move must move the equity the risk engine sees, and trip the breakers."""
    client = trading_db
    client.get("/api/trading/accounts")  # seed default broker account + policy
    MARKET["prices"] = {"AAPL": 100.0}

    buy = _submit(
        client,
        quantity=200,
        limit_price=100.0,
        reference_price=100.0,
        stop_loss_price=99.0,
        take_profit_price=140.0,
        client_order_id="P0-MTM-BUY",
    )
    assert buy["order"]["status"] == "FILLED", buy["order"]

    db = SessionLocal()
    try:
        acct = _local_account(db)
        baseline = execution_service._load_account_risk_context(db, acct, "AAPL")
        # Unified execution_model US commission: max($1, 20,000 * 0.0002) = $4.00
        # 100,000 cash - 20,000 notional - 4 commission + 20,000 mark = 99,996.00
        assert baseline["current_equity"] == pytest.approx(99_996.0, abs=0.01)
        assert baseline["current_equity"] - (79_996.0 + 200 * 100.0) == pytest.approx(0.0, abs=0.01)
        assert baseline["equity_unreliable"] is False
        day_start_equity = baseline["day_start_equity"]

        MARKET["prices"] = {"AAPL": 50.0}  # 100 -> 50, a real -50% market move
        crashed = execution_service._load_account_risk_context(db, acct, "AAPL")

        # Holdings re-marked 200 x 50 = 10,000 on top of 79,996 cash.
        assert crashed["current_equity"] == pytest.approx(89_996.0, abs=0.01)
        assert crashed["holdings_mark_value"] == pytest.approx(10_000.0, abs=0.01)
        assert crashed["equity_unreliable"] is False
        assert crashed["mark_prices"]["AAPL"]["price"] == pytest.approx(50.0)
        # The old (buggy) behaviour would still report the fill-time mark.
        assert crashed["current_equity"] < baseline["current_equity"] - 9_000
        assert day_start_equity == pytest.approx(100_000.0, abs=0.01)

        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        assert policy is not None
        evaluation = RiskGuard.evaluate(
            order_req=OrderRequest(
                client_order_id="P0-MTM-PROBE",
                symbol="AAPL",
                market="us_equity",
                side="BUY",
                order_type="LIMIT",
                quantity=1,
                reference_price=50.0,
                limit_price=50.0,
                stop_loss_price=47.5,
                take_profit_price=60.0,
                currency="USD",
            ),
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=execution_service._serialize_policy(policy),
            current_equity=crashed["current_equity"],
            existing_symbol_qty=crashed["existing_qty"],
            existing_symbol_value=crashed["existing_val"],
            total_holdings_value=crashed["total_holdings_value"],
            day_start_equity=crashed["day_start_equity"],
            peak_equity=crashed["peak_equity"],
            held_symbols=crashed["held_symbols"],
        )
        daily_loss = _check_items(evaluation.to_dict(), "daily_loss_circuit_breaker")
        assert daily_loss and daily_loss[0]["passed"] is False, evaluation.summary
        assert evaluation.allowed is False
        assert evaluation.auto_trigger_kill_switch is True
    finally:
        db.close()

    # End-to-end: the same -50% state must reject a new opening order through the API.
    blocked = _submit(
        client,
        quantity=1,
        limit_price=50.0,
        reference_price=50.0,
        stop_loss_price=47.5,
        take_profit_price=60.0,
        client_order_id="P0-MTM-BLOCKED",
    )
    assert blocked["order"]["status"] == "RISK_REJECTED", blocked["order"]
    assert _check_items(blocked["risk_evaluation"], "daily_loss_circuit_breaker")[0]["passed"] is False


def test_p0_local_paper_positions_are_repriced_not_fill_prices(trading_db):
    """fetch_positions must return the live mark and persist it, not the fill price."""
    client = trading_db
    client.get("/api/trading/accounts")
    MARKET["prices"] = {"AAPL": 100.0}
    _submit(client, quantity=10, limit_price=100.0, reference_price=100.0, client_order_id="P0-MARK-BUY")

    MARKET["prices"] = {"AAPL": 50.0}
    positions = LocalPaperAdapter().fetch_positions()
    assert len(positions) == 1
    pos = positions[0]
    assert pos.market_price == pytest.approx(50.0)
    assert pos.market_value == pytest.approx(500.0, abs=0.01)
    assert pos.unrealized_pnl < 0
    assert pos.price_stale is False
    assert pos.price_source and pos.price_source.startswith("QUOTE")

    db = SessionLocal()
    try:
        holding = db.query(PortfolioHolding).filter_by(symbol="AAPL").one()
        assert holding.current_price == pytest.approx(50.0)
        assert holding.market_value == pytest.approx(500.0, abs=0.01)
        assert holding.price_updated_at is not None
    finally:
        db.close()


def test_p0_unpriced_holding_fails_closed_for_new_exposure(trading_db):
    """No trustworthy price => equity is untrustworthy => new exposure is refused."""
    client = trading_db
    client.get("/api/trading/accounts")
    MARKET["prices"] = {"AAPL": 100.0}
    _submit(client, quantity=10, limit_price=100.0, reference_price=100.0, stop_loss_price=95.0, client_order_id="P0-UNPRICED-BUY")

    MARKET["unavailable"] = True
    db = SessionLocal()
    try:
        acct = _local_account(db)
        ctx = execution_service._load_account_risk_context(db, acct, "AAPL")
        assert ctx["equity_unreliable"] is True
        assert "AAPL" in ctx["unpriced_symbols"]

        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        policy_dict = execution_service._serialize_policy(policy)
        common = dict(
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=policy_dict,
            current_equity=ctx["current_equity"],
            existing_symbol_qty=ctx["existing_qty"],
            existing_symbol_value=ctx["existing_val"],
            total_holdings_value=ctx["total_holdings_value"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            held_symbols=ctx["held_symbols"],
            prices_unreliable=ctx["equity_unreliable"],
        )
        opening = RiskGuard.evaluate(
            order_req=OrderRequest(
                client_order_id="P0-UNPRICED-OPEN",
                symbol="AAPL",
                market="us_equity",
                side="BUY",
                order_type="LIMIT",
                quantity=10,
                reference_price=100.0,
                limit_price=100.0,
                stop_loss_price=95.0,
                take_profit_price=120.0,
                currency="USD",
            ),
            **common,
        )
        freshness = _check_items(opening.to_dict(), "market_data_freshness")
        assert freshness and freshness[0]["passed"] is False
        assert opening.allowed is False

        closing = RiskGuard.evaluate(
            order_req=OrderRequest(
                client_order_id="P0-UNPRICED-CLOSE",
                symbol="AAPL",
                market="us_equity",
                side="SELL",
                order_type="LIMIT",
                quantity=10,
                reference_price=100.0,
                limit_price=100.0,
                currency="USD",
            ),
            **{**common, "existing_symbol_qty": 10.0},
        )
        assert _check_items(closing.to_dict(), "market_data_freshness")[0]["passed"] is True
        assert closing.allowed is True
    finally:
        db.close()


# ---------------------------------------------------------------------------
# P1-3  Shadow engine NEXT_OPEN fills
# ---------------------------------------------------------------------------


def _shadow_bars(n: int = 70, premium: float = 50.0) -> list[dict]:
    """Deterministic bar series: down-trend then up-trend, open always close+premium.

    The constant open premium makes "filled at the open" and "filled at the close"
    numerically unambiguous.
    """
    bars: list[dict] = []
    day = date(2025, 1, 2)
    price = 300.0
    for i in range(n):
        if i < 30:
            price -= 2.0
        else:
            price += 4.0
        label = day.isoformat()
        close = round(price, 4)
        bars.append(
            {
                "date": label,
                "label": label,
                "open": round(close + premium, 4),
                "high": round(close + premium + 5.0, 4),
                "low": round(close - 5.0, 4),
                "close": close,
                "volume": 1_000_000.0,
            }
        )
        day += timedelta(days=1)
    return bars


def _strategy_signal(strategy_id: str, bars: list[dict]) -> int:
    """Recompute the strategy signal exactly like the engine does (no mocking)."""
    from backtest.strategies import get_available_strategies
    from strategy_lab.indicators import normalize_market_code, periods_per_year_for

    meta = get_available_strategies()[strategy_id]
    strategy = meta["class"](**meta["default_params"])
    df = pd.DataFrame(
        [
            {
                "date": str(b["label"]),
                "open": float(b["open"]),
                "high": float(b["high"]),
                "low": float(b["low"]),
                "close": float(b["close"]),
                "volume": float(b["volume"]),
            }
            for b in bars
        ]
    )
    mkt = normalize_market_code("AAPL", "us_equity")
    df.attrs["market"] = mkt
    df.attrs["interval"] = "1d"
    df.attrs["periods_per_year"] = periods_per_year_for(mkt, "1d")
    series = strategy.generate_signals(df)
    return int(series.iloc[-1]) if len(series) else 0


def _run_until_first_buy(sid: int, bars: list[dict]) -> tuple[dict, list[dict]]:
    for end_idx in range(36, len(bars) + 1):
        prefix = bars[:end_idx]
        result = step_shadow_session(sid, bars_override=prefix)
        buys = [t for t in result["session"]["trades"] if t["action"] == "BUY"]
        if buys:
            return buys[0], prefix
    raise AssertionError("shadow session never produced a BUY signal")


def test_p1_shadow_entry_fills_at_next_bar_open_not_signal_bar_close(trading_db):
    bars = _shadow_bars()
    session = create_shadow_session(
        {
            "name": "P1 NEXT_OPEN 影子盘",
            "symbol": "AAPL",
            "strategy_id": "ma_trend_cross",
            "interval": "1d",
            "initial_capital": 100000.0,
            "stop_loss_pct": 0.5,
            "take_profit_pct": 0.9,
            "max_allowed_dd_pct": 40.0,
            # closed_bars_only=False => eval_bars == bars_override, so the
            # execution bar is exactly the last provided bar.
            "closed_bars_only": False,
        }
    )
    fill, prefix = _run_until_first_buy(session["id"], bars)

    labels = [b["label"] for b in bars]
    fill_idx = labels.index(fill["bar_label"])
    fill_bar = bars[fill_idx]
    signal_bar = bars[fill_idx - 1]

    # Independent US fixture: open plus base slippage and square-root impact.
    from math import sqrt

    participation = fill["quantity"] / fill_bar["volume"]
    expected = fill_bar["open"] * (1 + 0.0005 + 0.0007 * sqrt(participation))
    assert fill["price"] == pytest.approx(round(expected, 4), abs=1e-8)
    assert fill["fee"] == pytest.approx(round(max(1.0, expected * fill["quantity"] * 0.0002), 4))
    # 2) Never at the signal bar's own close (the old look-ahead bug).
    assert fill["price"] != pytest.approx(signal_bar["close"], rel=1e-6)
    assert fill["price"] > fill_bar["close"]  # open premium makes this structural

    # 3) The signal really came from the previous bar's close (verified with the
    #    real strategy over the exact same bar prefix, no mocking).
    assert _strategy_signal("ma_trend_cross", prefix[:-1]) == 1
    assert _strategy_signal("ma_trend_cross", prefix[:-2]) != 1


def test_p1_shadow_round_trip_pnl_is_net_of_both_commissions(trading_db):
    bars = _shadow_bars()
    session = create_shadow_session(
        {
            "name": "P1 影子盘双边费用",
            "symbol": "AAPL",
            "strategy_id": "ma_trend_cross",
            "interval": "1d",
            "initial_capital": 100000.0,
            "stop_loss_pct": 0.5,
            "take_profit_pct": 0.01,
            "max_allowed_dd_pct": 40.0,
            "closed_bars_only": False,
        }
    )
    sid = session["id"]
    closed_round_trip = None
    for end_idx in range(36, len(bars) + 1):
        result = step_shadow_session(sid, bars_override=bars[:end_idx])
        trades = result["session"]["trades"]
        exits = [t for t in trades if t["action"] in ("SELL_EXIT", "SELL_STOP", "SELL_PARTIAL")]
        if exits:
            closed_round_trip = result["session"]
            break
    assert closed_round_trip is not None, "shadow session never closed a position"

    db = SessionLocal()
    try:
        rows = db.query(ShadowTrade).filter_by(session_id=sid).order_by(ShadowTrade.id.asc()).all()
    finally:
        db.close()
    buy = next(r for r in rows if r.action == "BUY")
    sell = next(r for r in rows if r.action in ("SELL_EXIT", "SELL_STOP", "SELL_PARTIAL"))

    # Cost basis must include the BUY commission: (notional + fee) / qty.
    expected_avg = (float(buy.notional) + float(buy.fee)) / float(buy.quantity)
    expected_pnl = (float(sell.price) - expected_avg) * float(sell.quantity) - float(sell.fee)
    assert float(sell.pnl) == pytest.approx(expected_pnl, abs=0.02)
    # Omitting the entry fee is exactly the old bug: it overstated PnL by buy.fee.
    assert float(sell.pnl) < (float(sell.price) - float(buy.price)) * float(sell.quantity) - float(sell.fee)

    # Round-trip identity: realised PnL equals the actual cash change.
    cash_delta = float(closed_round_trip["cash"]) - float(session["initial_capital"])
    assert sum(float(r.pnl or 0.0) for r in rows) == pytest.approx(cash_delta, abs=0.05)
    assert float(closed_round_trip["position_qty"]) == 0.0


# ---------------------------------------------------------------------------
# P1-4  StrategyPosition attribution cost basis includes the BUY commission
# ---------------------------------------------------------------------------


def test_p1_strategy_position_round_trip_nets_buy_commission(trading_db):
    client = trading_db
    client.get("/api/trading/accounts")
    MARKET["prices"] = {"AAPL": 100.0}
    first = _submit(
        client,
        quantity=10,
        limit_price=100.0,
        reference_price=100.0,
        strategy_id="ma_trend_cross",
        strategy_version_id=7,
        client_order_id="P1-STRAT-BUY",
    )
    assert first["order"]["status"] == "FILLED"

    db = SessionLocal()
    try:
        pos = db.query(StrategyPosition).filter_by(strategy_id="ma_trend_cross", strategy_version_id=7).one()
        # 10 x 100 + 1.00 commission -> 100.10 per share
        assert float(pos.avg_entry_price) == pytest.approx(100.10, abs=1e-6)
        assert float(pos.quantity) == pytest.approx(10.0)
    finally:
        db.close()

    MARKET["prices"] = {"AAPL": 110.0}
    second = _submit(
        client,
        side="SELL",
        quantity=10,
        limit_price=110.0,
        reference_price=110.0,
        stop_loss_price=None,
        take_profit_price=None,
        strategy_id="ma_trend_cross",
        strategy_version_id=7,
        client_order_id="P1-STRAT-SELL",
    )
    assert second["order"]["status"] == "FILLED"

    db = SessionLocal()
    try:
        pos = db.query(StrategyPosition).filter_by(strategy_id="ma_trend_cross", strategy_version_id=7).one()
        assert float(pos.quantity) == pytest.approx(0.0)
        # (110 - 100.10) * 10 - (1.00 sell commission + 1100 * 0.0000278 SEC fee) = 97.9694
        expected_sell_fee = 1.0 + 1100.0 * 0.0000278
        assert float(pos.realized_pnl) == pytest.approx(99.0 - expected_sell_fee, abs=0.01)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# P0-3  Real-money auto trading stays off
# ---------------------------------------------------------------------------


def test_p0_live_auto_trading_remains_structurally_disabled(trading_db):
    client = trading_db
    client.get("/api/trading/accounts")

    db = SessionLocal()
    try:
        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        assert policy is not None
        assert policy.execution_mode == "READ_ONLY_PAPER"
        assert policy.live_unlocked_at is None
        assert policy.kill_switch_active is False
        live_accounts = db.query(BrokerAccount).filter(BrokerAccount.environment == "LIVE").count()
        assert live_accounts == 0
    finally:
        db.close()

    # LIVE + READ_ONLY_PAPER must be refused by the three-tier gate itself.
    db = SessionLocal()
    try:
        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        evaluation = RiskGuard.evaluate(
            order_req=OrderRequest(
                client_order_id="P0-LIVE-GATE",
                symbol="AAPL",
                market="us_equity",
                side="BUY",
                order_type="LIMIT",
                quantity=1,
                reference_price=100.0,
                limit_price=100.0,
                stop_loss_price=95.0,
                take_profit_price=120.0,
                currency="USD",
            ),
            account_broker="local_paper",
            account_environment="LIVE",
            account_access_mode="TRADE_ENABLED",
            policy=execution_service._serialize_policy(policy),
            current_equity=100000.0,
        )
    finally:
        db.close()
    gate = _check_items(evaluation.to_dict(), "execution_mode_gate")
    assert gate and gate[0]["passed"] is False
    assert evaluation.allowed is False

    # The unlock phrase is still mandatory.
    assert client.post("/api/trading/unlock-live", json={"confirmation_phrase": "wrong"}).status_code == 400
    assert client.post(
        "/api/trading/unlock-live", json={"confirmation_phrase": LIVE_UNLOCK_PHRASE}
    ).status_code == 200


def _shadow_entry_window():
    bars = _shadow_bars()
    end = next(i for i in range(36, len(bars)) if _strategy_signal("ma_trend_cross", bars[:i-1]) == 1)
    return bars[:end]


@pytest.mark.parametrize("symbol,volume,locked", [("AAPL", 0, False), ("600519.SH", 1000000, True)])
def test_shadow_blocks_suspended_and_limit_up_buys(trading_db, symbol, volume, locked):
    bars = _shadow_entry_window()
    bars[-1]["volume"] = volume
    if locked:
        price = round(bars[-2]["close"] * 1.1, 2)
        bars[-1].update(open=price, high=price, low=price, close=price)
    sid = create_shadow_session({"symbol": symbol, "strategy_id": "ma_trend_cross",
                                 "closed_bars_only": False})["id"]
    state = step_shadow_session(sid, bars_override=bars)["session"]
    assert state["last_signal"] == 1
    assert state["trades"] == []
    assert state["cash"] == 100000


def test_shadow_partial_exit_keeps_unfilled_position_and_cash(trading_db):
    bars = _shadow_entry_window()
    sid = create_shadow_session({"symbol": "AAPL", "strategy_id": "ma_trend_cross",
                                 "closed_bars_only": False, "stop_loss_pct": 0.02,
                                 "max_allowed_dd_pct": 40})["id"]
    before = step_shadow_session(sid, bars_override=bars)["session"]
    assert before["position_qty"] > 10
    bars.append({**bars[-1], "date": "2025-04-01", "label": "2025-04-01", "volume": 200})
    after = step_shadow_session(sid, bars_override=bars)["session"]
    sale = after["trades"][-1]
    assert sale["action"] == "SELL_PARTIAL"
    assert sale["quantity"] == 10
    assert after["position_qty"] == before["position_qty"] - 10
    assert after["avg_entry_price"] == before["avg_entry_price"]
    assert after["cash"] == pytest.approx(before["cash"] + sale["notional"] - sale["fee"], abs=0.02)
    again = step_shadow_session(sid, bars_override=bars)["session"]
    assert again["trades"] == after["trades"]


def test_shadow_cn_board_lot_and_next_day_exit(trading_db):
    bars = _shadow_entry_window()
    sid = create_shadow_session({"symbol": "600519.SH", "strategy_id": "ma_trend_cross",
                                 "interval": "60m", "closed_bars_only": False,
                                 "stop_loss_pct": 0.02, "max_allowed_dd_pct": 40})["id"]
    day = bars[-1]["date"]
    bars[-1]["label"] = f"{day} 10:30"
    before = step_shadow_session(sid, bars_override=bars)["session"]
    assert before["position_qty"] > 0 and before["position_qty"] % 100 == 0
    bars.append({**bars[-1], "label": f"{day} 11:30"})
    same_day = step_shadow_session(sid, bars_override=bars)["session"]
    assert same_day["position_qty"] == before["position_qty"]
    bars.append({**bars[-1], "date": "2025-04-01", "label": "2025-04-01 10:30"})
    after = step_shadow_session(sid, bars_override=bars)["session"]
    assert after["position_qty"] == 0
    assert after["trades"][-1]["action"] == "SELL_STOP"
