"""Phase B Tests: Zero-Lookahead Chanlun & Confluence Strategies, VaR/CVaR, Walk-Forward, Ledoit-Wolf Risk Parity & Shadow Mortality."""

from __future__ import annotations

import math
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backtest.engine import BacktestEngine
from backtest.strategies import (
    ChanlunStructureStrategy,
    RsiEmaConfluenceStrategy,
    get_available_strategies,
)
from backtest.validator import (
    compute_ledoit_wolf_allocations,
    run_batch_strategy_scan,
    run_walk_forward_validation,
)
from database import SessionLocal, ensure_shadow_tables
from main import app
from models.shadow import ShadowSession, ShadowTrade
from trading.shadow_engine import (
    create_shadow_session,
    find_reusable_shadow_session,
    step_shadow_session,
    update_shadow_session_status,
)


@pytest.fixture(autouse=True)
def _clean_shadow_tables():
    ensure_shadow_tables()
    db = SessionLocal()
    try:
        db.query(ShadowTrade).delete()
        db.query(ShadowSession).delete()
        db.commit()
    finally:
        db.close()
    yield


def _make_wave_bars(n: int = 190, start_price: float = 100.0, amp: float = 12.0, drift: float = 0.25):
    """Deterministic multi-wave OHLCV bars producing clean fractals, strokes, Zhongshu & RSI/EMA swings."""
    bars = []
    d0 = date(2025, 1, 2)
    for i in range(n):
        d = (d0 + timedelta(days=i)).isoformat()
        close = start_price + drift * i + amp * math.sin(i * 0.22) + (amp * 0.4) * math.cos(i * 0.09)
        close = max(5.0, close)
        o = close * (1.0 - 0.004 * math.sin(i))
        h = max(o, close) * 1.015
        l = min(o, close) * 0.985
        bars.append(
            {
                "date": d,
                "label": d,
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(close, 4),
                "volume": 1_000_000 + (i % 7) * 150_000,
            }
        )
    return bars


def test_chanlun_strategy_zero_lookahead_invariance():
    bars = _make_wave_bars(140)
    df_full = pd.DataFrame(bars)
    df_full["date"] = pd.to_datetime(df_full["date"])

    cutoff = 105
    df_prefix = df_full.iloc[:cutoff].copy().reset_index(drop=True)

    strat = ChanlunStructureStrategy(lookback_window=120, signal_fresh_bars=3)
    sig_full = strat.generate_signals(df_full)
    sig_prefix = strat.generate_signals(df_prefix)

    # Strict causality: future bars after `cutoff` MUST NEVER alter any signal at 0..cutoff-1!
    assert list(sig_full.iloc[:cutoff]) == list(sig_prefix)


def test_confluence_strategy_cooldown_trailing_partial_tp_and_var_cvar_crypto():
    bars = _make_wave_bars(180, start_price=40000.0, amp=5500.0, drift=140.0)
    res = BacktestEngine.run_backtest(
        symbol="BTC-USDT",
        bars=bars,
        strategy_id="rsi_ema_confluence",
        initial_capital=100000.0,
        commission_per_trade=5.0,
        slippage_pct=0.0005,
        stop_loss_pct=0.07,
        take_profit_pct=0.22,
        cooldown_bars=5,
        trailing_stop_pct=0.06,
        partial_tp_pct=0.10,
        partial_tp_ratio=0.5,
        closed_bars_only=True,
    )
    assert res["success"] is True
    # S1-B: bars are dated 2025-01-02..2025-06-30 (all sessions closed), so the single
    # closed-bar contract keeps all 180. The previous 179 encoded the old "no flag ->
    # drop the last row" fallback, which deleted a genuinely closed bar; the unclosed-bar
    # contract is covered explicitly in tests/test_s1_closed_bar_parity.py.
    assert res["period"]["bars"] == 180
    m = res["metrics"]
    assert m["periods_per_year"] == 365  # 7x24 crypto annualization
    assert m["var_95_1d_pct"] is not None and m["var_95_1d_pct"] >= 0.0
    assert m["cvar_95_1d_pct"] is not None and m["cvar_95_1d_pct"] >= m["var_95_1d_pct"]
    assert m["drawdown_detail"] is not None
    assert "peak_date" in m["drawdown_detail"] and "recovered" in m["drawdown_detail"]
    assert len(res["trades"]) >= 2  # windowed confluence actually triggers trades (fixing 0-trade issue)


def test_walk_forward_and_ledoit_wolf_risk_parity():
    bars_low_vol = _make_wave_bars(240, start_price=100.0, amp=3.0, drift=0.15)
    bars_high_vol = _make_wave_bars(240, start_price=100.0, amp=22.0, drift=0.20)
    # Give high-vol series independent phase & higher variance
    rng = np.random.default_rng(42)
    for b in bars_high_vol:
        shock = 1.0 + float(rng.normal(0.0, 0.035))
        b["close"] = round(max(10.0, b["close"] * shock), 4)
        b["high"] = round(max(b["open"], b["close"]) * 1.02, 4)
        b["low"] = round(min(b["open"], b["close"]) * 0.98, 4)

    wf = run_walk_forward_validation(
        symbol="NVDA",
        bars=bars_low_vol,
        strategy_id="chanlun_structure",
        n_splits=3,
    )
    assert wf["success"] is True
    assert wf["summary"]["folds_count"] >= 2
    assert wf["verdict"] in ("EXPECTANCY_PASS", "OVERFIT_WARN", "NEGATIVE_EXPECTANCY", "INSUFFICIENT_TRADES")

    alloc = compute_ledoit_wolf_allocations({"LOWVOL": bars_low_vol, "HIGHVOL": bars_high_vol})
    assert alloc is not None
    rp_weights = alloc["risk_parity"]["weights"]
    rp_shares = alloc["risk_parity"]["risk_shares"]
    assert sum(rp_weights.values()) == pytest.approx(100.0, abs=0.2)
    # Low-volatility asset MUST get strictly higher capital weight under Risk Parity
    assert rp_weights["LOWVOL"] > rp_weights["HIGHVOL"]
    # Risk contributions MUST equalize closely (~50% / ~50%)
    assert abs(rp_shares["LOWVOL"] - rp_shares["HIGHVOL"]) < 3.0

    batch = run_batch_strategy_scan(
        symbol_bars={"LOWVOL": bars_low_vol, "HIGHVOL": bars_high_vol},
        strategy_id="ma_trend_cross",
    )
    assert batch["succeeded_count"] == 2
    assert batch["portfolio_allocation"] is not None


def test_shadow_session_reuses_identical_active_configuration_only():
    payload = {
        "name": "重复提交测试",
        "symbol": "AAPL",
        "strategy_id": "ma_trend_cross",
        "interval": "1d",
        "initial_capital": 100000.0,
        "stop_loss_pct": 0.06,
        "take_profit_pct": 0.15,
        "trailing_stop_pct": 0.05,
        "partial_tp_pct": 0.08,
        "cooldown_bars": 3,
        "closed_bars_only": True,
        "max_allowed_dd_pct": 12.0,
        "min_graduation_trades": 5,
        "strategy_params": {"fast": 20, "slow": 60},
    }
    first = create_shadow_session(payload)

    same = find_reusable_shadow_session(
        {
            **payload,
            "name": "双击产生的第二个名称",
            "strategy_params": {"slow": 60, "fast": 20},
        }
    )
    assert same is not None
    assert same["id"] == first["id"]
    assert same["status"] == "RUNNING"

    assert (
        find_reusable_shadow_session(
            {**payload, "stop_loss_pct": 0.07}
        )
        is None
    )
    assert (
        find_reusable_shadow_session(
            {**payload, "reuse_existing": False}
        )
        is None
    )


def test_shadow_session_lifecycle_and_non_negotiable_mortality_obituary():
    # Create session with strict 8% mortality ceiling
    sess = create_shadow_session(
        {
            "name": "BTC 缠论影子盘淘汰测试",
            "symbol": "BTC-USDT",
            "strategy_id": "ma_trend_cross",
            "interval": "1d",
            "initial_capital": 50000.0,
            "stop_loss_pct": 0.15,  # wider stop so mortality ceiling triggers clearly
            "max_allowed_dd_pct": 8.0,
            "closed_bars_only": False,
        }
    )
    sid = sess["id"]
    assert sess["status"] == "RUNNING"

    # Build a gentle uptrend that triggers MA fast>slow cross BUY, then crashes -20%
    d0 = date(2025, 1, 1)
    bars = []
    for i in range(60):
        # Downtrend -> uptrend -> cross BUY around bar 46 -> sharp crash after bar 50
        if i < 30:
            p = 120.0 - i * 0.7
        elif i < 48:
            p = 99.0 + (i - 30) * 1.6
        else:
            p = 127.8 - (i - 47) * 5.0
        d = (d0 + timedelta(days=i)).isoformat()
        bars.append({"date": d, "label": d, "open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume": 100000})

    killed = False
    last_res = None
    for end_idx in range(36, len(bars) + 1):
        last_res = step_shadow_session(sid, bars_override=bars[:end_idx])
        if last_res.get("killed_by_mortality"):
            killed = True
            break

    assert killed is True
    assert last_res is not None
    dead_sess = last_res["session"]
    assert dead_sess["status"] == "KILLED_BY_MORTALITY"
    assert dead_sess["obituary"] is not None
    assert "淘汰线" in dead_sess["obituary"]["cause_of_death"]
    assert dead_sess["position_qty"] == 0.0

    # Mortality Engineering Rule #8: dead strategies CANNOT be resurrected!
    with pytest.raises(ValueError, match="不可复活"):
        update_shadow_session_status(sid, "RUNNING")


def test_backtest_and_shadow_api_endpoints(monkeypatch):
    bars = _make_wave_bars(200)
    monkeypatch.setattr("api.backtest.gateway.get_historical_bars", lambda sym, period="1y", **kw: bars)

    client = TestClient(app)

    r_strats = client.get("/api/backtest/strategies")
    assert r_strats.status_code == 200
    ids = {s["id"] for s in r_strats.json()}
    assert "chanlun_structure" in ids and "rsi_ema_confluence" in ids

    r_wf = client.post(
        "/api/backtest/walk-forward",
        json={"symbol": "NVDA", "strategy_id": "chanlun_structure", "period": "2y", "n_splits": 3},
    )
    assert r_wf.status_code == 200
    assert r_wf.json()["success"] is True

    r_batch = client.post(
        "/api/backtest/batch-validate",
        json={"symbols": ["NVDA", "AAPL"], "strategy_id": "rsi_ema_confluence", "period": "1y"},
    )
    assert r_batch.status_code == 200
    assert r_batch.json()["succeeded_count"] == 2

    # Shadow session CRUD API
    r_create = client.post(
        "/api/trading/shadow/sessions",
        json={"symbol": "NVDA", "strategy_id": "chanlun_structure", "interval": "1d", "max_allowed_dd_pct": 12.0},
    )
    assert r_create.status_code == 200
    sid = r_create.json()["session"]["id"]
    r_duplicate = client.post(
        "/api/trading/shadow/sessions",
        json={"symbol": "NVDA", "strategy_id": "chanlun_structure", "interval": "1d", "max_allowed_dd_pct": 12.0},
    )
    assert r_duplicate.status_code == 200
    assert r_duplicate.json()["status"] == "EXISTING"
    assert r_duplicate.json()["session"]["id"] == sid

    r_list = client.get("/api/trading/shadow/sessions")
    assert r_list.status_code == 200
    assert r_list.json()["running_count"] == 1

    r_pause = client.patch(f"/api/trading/shadow/sessions/{sid}", json={"status": "PAUSED"})
    assert r_pause.status_code == 200
    assert r_pause.json()["session"]["status"] == "PAUSED"

    r_del = client.delete(f"/api/trading/shadow/sessions/{sid}")
    assert r_del.status_code == 200
