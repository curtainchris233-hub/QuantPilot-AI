"""Stage 4 Test Suite: 6 Core Research Families, Causality (A11), 1/3/5 Holding Horizons,
Multi-Timeframe (`1d` vs `4h` vs `1d+4h`) Causal Confirmation, and Explicit Long/Short Separation.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import strategy_lab as lab_api
from backtest.engine import BacktestEngine
from backtest.strategies import (
    CORE_6_RESEARCH_FAMILIES,
    BaseStrategy,
    HierarchicalTimeframeConfirmStrategy,
    MaTrendCrossStrategy,
    PriceVolumeResonanceStrategy,
    RsiReversionStrategy,
    ShortTermMomentumStrategy,
    StructureSweepReclaimStrategy,
    VolatilitySqueezeBreakoutStrategy,
    get_available_strategies,
    list_core_research_families,
)
from database import init_db
from engine.signals.signal_backtester import DEFAULT_HORIZONS, summarize_signal_events
from main import app
from strategy_lab.family_arena import (
    run_6_family_benchmark_arena,
    run_8_family_benchmark_arena,
    run_horizon_comparison,
    run_timeframe_comparison,
)
from strategy_lab.verifier import run_lookahead_and_stability_audit

REPO_ROOT = Path(__file__).resolve().parents[2]
NVDA_1D_PARQUET = (
    REPO_ROOT
    / "backend"
    / "data"
    / "r2_local"
    / "market_parquet"
    / "_snapshots"
    / "US_NMS_NVDA__1d__yahoo_v8__raw__v2-5265a7eff0bf.parquet"
)
NVDA_4H_PARQUET = (
    REPO_ROOT
    / "backend"
    / "data"
    / "r2_local"
    / "market_parquet"
    / "_snapshots"
    / "US_NMS_NVDA__4h__yahoo_v8__raw__v2-f4a29502e808.parquet"
)

CORE_6_STRATEGY_IDS = [
    "ma_trend_cross",
    "short_term_momentum",
    "squeeze_volatility_breakout",
    "rsi_reversion",
    "structure_sweep_reclaim",
    "price_volume_resonance",
]


def _load_parquet_bars_readonly(path: Path) -> List[Dict[str, Any]]:
    df = pd.read_parquet(path)
    records: List[Dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        records.append(
            {
                "date": str(row["date"]),
                "label": str(row["date"]),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row.get("volume") or 0.0),
                "available_at_utc": row.get("available_at_utc"),
                "bar_end_utc": row.get("bar_end_utc"),
                "is_closed": bool(row.get("closed", True)),
                "closed": bool(row.get("closed", True)),
            }
        )
    return records


def _make_synthetic_daily_bars(n: int = 320, seed: int = 101) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    day = datetime(2024, 1, 2, tzinfo=timezone.utc).date()
    price = 100.0
    bars: List[Dict[str, Any]] = []
    for i in range(n):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        cyc = 0.016 * math.sin(2.0 * math.pi * i / 28.0)
        shock = float(rng.normal(0.0005, 0.011))
        open_p = max(5.0, price * (1.0 + 0.35 * shock))
        close_p = max(5.0, price * (1.0 + cyc + shock))
        wick_up = abs(float(rng.normal(0.006, 0.003)))
        wick_dn = abs(float(rng.normal(0.006, 0.003)))
        high_p = max(open_p, close_p) * (1.0 + wick_up)
        low_p = min(open_p, close_p) * (1.0 - wick_dn)
        vol = 3_000_000.0 * (1.0 + 0.8 * abs(cyc) * 40.0 + abs(shock) * 18.0)
        iso = day.isoformat()
        bars.append(
            {
                "date": iso,
                "label": iso,
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
                "volume": round(vol, 2),
                "available_at_utc": f"{iso}T21:00:00Z",
                "bar_end_utc": f"{iso}T21:00:00Z",
                "is_closed": True,
                "closed": True,
            }
        )
        price = close_p
        day += timedelta(days=1)
    return bars


def _make_synthetic_4h_bars(n: int = 280, seed: int = 202) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    day = datetime(2024, 6, 3, tzinfo=timezone.utc).date()
    price = 110.0
    bars: List[Dict[str, Any]] = []
    idx = 0
    while len(bars) < n:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        iso = day.isoformat()
        for hour, minute, avail_utc, bmins in (
            (9, 30, f"{iso}T17:30:00Z", 240),
            (13, 30, f"{iso}T21:00:00Z", 150),
        ):
            if len(bars) >= n:
                break
            cyc = 0.012 * math.sin(2.0 * math.pi * idx / 18.0)
            shock = float(rng.normal(0.0002, 0.008))
            open_p = max(5.0, price * (1.0 + 0.25 * shock))
            close_p = max(5.0, price * (1.0 + cyc + shock))
            high_p = max(open_p, close_p) * (1.0 + abs(float(rng.normal(0.004, 0.002))))
            low_p = min(open_p, close_p) * (1.0 - abs(float(rng.normal(0.004, 0.002))))
            vol = 1_200_000.0 * (1.0 + 0.6 * abs(cyc) * 40.0)
            lbl = f"{iso} {hour:02d}:{minute:02d}"
            bars.append(
                {
                    "date": lbl,
                    "label": lbl,
                    "open": round(open_p, 4),
                    "high": round(high_p, 4),
                    "low": round(low_p, 4),
                    "close": round(close_p, 4),
                    "volume": round(vol, 2),
                    "bar_minutes": bmins,
                    "available_at_utc": avail_utc,
                    "bar_end_utc": avail_utc,
                    "is_closed": True,
                    "closed": True,
                }
            )
            price = close_p
            idx += 1
        day += timedelta(days=1)
    return bars


def test_all_6_core_families_registered_executable_and_ablation_capable():
    catalog = get_available_strategies()
    core_fams = list_core_research_families()
    assert len(CORE_6_RESEARCH_FAMILIES) == 6
    assert len(core_fams) == 6
    assert [f["primary_strategy_id"] for f in core_fams] == CORE_6_STRATEGY_IDS

    bars = _make_synthetic_daily_bars(280, seed=42)
    df = pd.DataFrame(bars)
    for sid in CORE_6_STRATEGY_IDS:
        assert sid in catalog
        spec = catalog[sid]
        res = BacktestEngine.run_backtest(
            symbol="NVDA",
            bars=bars,
            interval="1d",
            strategy_id=sid,
            initial_capital=100_000.0,
        )
        assert res["success"] is True, f"{sid} failed: {res.get('gate_error')}"
        assert res["position_mode"] == "LONG_ONLY"
        assert res["execution_rules"]["position_mode"] == "LONG_ONLY"
        assert "LONG_ONLY" in res["short_research_note_zh"]
        assert len(res["equity_curve"]) == len(bars)

    # Ablation verification:
    # 1) MaTrendCross use_trend_filter toggle
    s_tf_on = MaTrendCrossStrategy(fast_period=5, slow_period=15, trend_period=80, use_trend_filter=True).generate_signals(df)
    s_tf_off = MaTrendCrossStrategy(fast_period=5, slow_period=15, trend_period=80, use_trend_filter=False).generate_signals(df)
    assert int((s_tf_off == 1).sum()) >= int((s_tf_on == 1).sum())

    # 2) ShortTermMomentum 3-day & 5-day + exclude_overnight_gap toggle
    s_mom3 = ShortTermMomentumStrategy(mom_period=3, exclude_overnight_gap=False).generate_signals(df)
    s_mom5 = ShortTermMomentumStrategy(mom_period=5, exclude_overnight_gap=False).generate_signals(df)
    s_mom5_nogap = ShortTermMomentumStrategy(mom_period=5, exclude_overnight_gap=True).generate_signals(df)
    assert len(s_mom3) == len(df) and len(s_mom5) == len(df) and len(s_mom5_nogap) == len(df)
    assert int((s_mom3 != 0).sum()) > 0
    assert int((s_mom5 != 0).sum()) > 0

    # 3) VolatilitySqueezeBreakout ablation params
    s_sq_strict = VolatilitySqueezeBreakoutStrategy(require_squeeze=True, require_volume_confirm=True).generate_signals(df)
    s_sq_open = VolatilitySqueezeBreakoutStrategy(require_squeeze=False, require_volume_confirm=False).generate_signals(df)
    assert int((s_sq_open == 1).sum()) >= int((s_sq_strict == 1).sum())

    # 4) RsiReversion require_reclaim ablation param
    s_rsi_dip = RsiReversionStrategy(rsi_period=14, oversold=40.0, overbought=65.0, require_reclaim=False).generate_signals(df)
    s_rsi_rec = RsiReversionStrategy(rsi_period=14, oversold=40.0, overbought=65.0, require_reclaim=True).generate_signals(df)
    assert len(s_rsi_dip) == len(df) and len(s_rsi_rec) == len(df)

    # 5) Signal backtester DEFAULT_HORIZONS includes 3-day horizon
    assert 3 in DEFAULT_HORIZONS
    assert DEFAULT_HORIZONS == (1, 3, 5, 10, 20)
    summary = summarize_signal_events(
        [
            {
                "symbol": "NVDA",
                "signal_date": f"2025-01-{i + 1:02d}",
                "returns": {"1d": 0.5, "3d": 1.1, "5d": 1.4, "10d": 2.0, "20d": 3.0},
                "mfe_10d_pct": 3.0,
                "mae_10d_pct": -1.0,
            }
            for i in range(12)
        ],
        primary_horizon=3,
    )
    assert "3d" in summary["horizons"]
    assert summary["horizons"]["3d"]["sample_count"] == 12


def test_strict_causality_appending_50_future_bars_zero_signal_drift_all_6_families():
    base_bars = _make_synthetic_daily_bars(220, seed=77)
    future_50 = _make_synthetic_daily_bars(50, seed=999)
    # Shift future dates strictly after base_bars and inject extreme future moves
    last_dt = datetime.fromisoformat(base_bars[-1]["date"]).date()
    ext_bars = list(base_bars)
    for k, fb in enumerate(future_50):
        last_dt += timedelta(days=1)
        while last_dt.weekday() >= 5:
            last_dt += timedelta(days=1)
        mult = 2.4 if k % 2 == 0 else 0.45
        iso = last_dt.isoformat()
        ext_bars.append(
            {
                **fb,
                "date": iso,
                "label": iso,
                "open": round(fb["open"] * mult, 4),
                "high": round(fb["high"] * mult * 1.05, 4),
                "low": round(fb["low"] * mult * 0.92, 4),
                "close": round(fb["close"] * mult, 4),
                "volume": fb["volume"] * 4.0,
            }
        )

    df_base = pd.DataFrame(base_bars)
    df_ext = pd.DataFrame(ext_bars)
    catalog = get_available_strategies()

    for sid in CORE_6_STRATEGY_IDS:
        spec = catalog[sid]
        strat = spec["class"](**dict(spec["default_params"]))
        sig_base = strat.generate_signals(df_base).to_numpy()
        sig_ext = strat.generate_signals(df_ext).to_numpy()
        drift = int(np.sum(sig_base != sig_ext[: len(base_bars)]))
        assert drift == 0, f"{sid} had {drift} prior signal flips after appending 50 future bars!"

        audit = run_lookahead_and_stability_audit(strat, ext_bars[:210], market="US", interval="1d")
        assert audit["lookahead_flips"] == 0, f"{sid} failed prefix-truncation lookahead audit: {audit}"
        assert audit["passed"] is True, f"{sid} failed warmup/causality audit: {audit}"

    # Explicit unit proof for StructureSweepReclaim: sweeps prior 10-bar low and reclaims on bar 30
    rows = []
    d = datetime(2025, 1, 2).date()
    for i in range(60):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o, h, l, c = 100.0, 102.0, 99.0, 100.5
        if i == 30:
            # Sweep strictly below prior 10-bar low (99.0) to 96.5 and reclaim close above 99.0
            o, h, l, c = 98.2, 101.2, 96.5, 100.8
        rows.append(
            {
                "date": d.isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 2_000_000.0,
            }
        )
        d += timedelta(days=1)
    sw_df = pd.DataFrame(rows)
    sw_strat = StructureSweepReclaimStrategy(lookback=10, reclaim_window=1, atr_period=14, require_bullish_close=True)
    sw_sig = sw_strat.generate_signals(sw_df)
    assert int(sw_sig.iloc[30]) == 1

    # Appending a crash right after bar 30 must NEVER change bar 30's signal
    sw_df_crash = sw_df.copy()
    sw_df_crash.loc[31:, ["open", "high", "low", "close"]] = 40.0
    sw_sig_crash = sw_strat.generate_signals(sw_df_crash)
    assert np.array_equal(sw_sig.to_numpy()[:31], sw_sig_crash.to_numpy()[:31])


def test_holding_horizon_1_3_5_strictly_bounds_trade_duration_and_api_endpoint():
    init_db()
    bars = _make_synthetic_daily_bars(240, seed=55)

    for h in (1, 3, 5):
        bt = BacktestEngine.run_backtest(
            symbol="NVDA",
            bars=bars,
            interval="1d",
            strategy_id="short_term_momentum",
            strategy_params={"mom_period": 3, "entry_z": 0.45, "exit_z": -1.5},
            stop_loss_pct=None,
            take_profit_pct=None,
            holding_horizon_bars=h,
        )
        assert bt["success"] is True
        assert bt["execution_rules"]["holding_horizon_bars"] == h
        closed = [t for t in bt["trades"] if t.get("pnl") is not None]
        assert len(closed) >= 3, f"Expected >=3 trades for horizon={h}, got {len(closed)}"
        for tr in closed:
            assert tr["bars_held"] is not None
            assert int(tr["bars_held"]) <= h, f"Trade held {tr['bars_held']} > horizon {h}: {tr}"
        assert any(tr.get("exit_reason") == "HOLDING_HORIZON_EXIT" for tr in closed)

    cmp_res = run_horizon_comparison(
        symbol="NVDA",
        bars=bars,
        strategy_id="short_term_momentum",
        horizons=[1, 3, 5],
        interval="1d",
    )
    keys = [r["horizon_key"] for r in cmp_res["comparisons"]]
    assert keys == ["rule_exit", "1bar", "3bar", "5bar"]
    for row in cmp_res["comparisons"]:
        assert row["success"] is True
        if row["holding_horizon_bars"] is not None and row["max_observed_bars_held"] is not None:
            assert row["max_observed_bars_held"] <= row["holding_horizon_bars"]

    # FastAPI endpoint test for POST /api/strategy-lab/horizon-compare
    client = TestClient(app)
    with patch.object(lab_api.gateway, "get_historical_bars", return_value=bars):
        resp = client.post(
            "/api/strategy-lab/horizon-compare",
            json={"symbol": "NVDA", "strategy_id": "short_term_momentum", "interval": "1d", "horizons": [1, 3, 5]},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert [c["horizon_key"] for c in data["comparisons"]] == ["rule_exit", "1bar", "3bar", "5bar"]

        bad = client.post(
            "/api/strategy-lab/horizon-compare",
            json={"symbol": "NVDA", "strategy_id": "short_term_momentum", "interval": "15m"},
        )
        assert bad.status_code == 422
        assert bad.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"


def test_long_only_vs_long_short_4_state_accounting_reconciles_to_the_penny():
    bars = _make_synthetic_daily_bars(160, seed=19)

    class _AlternatingLongShortStrategy(BaseStrategy):
        def __init__(self):
            super().__init__("Alternating Test", {})

        def generate_signals(self, df: pd.DataFrame) -> pd.Series:
            sig = pd.Series(0, index=df.index, dtype=int)
            sig.iloc[20] = 1   # OPEN_LONG at bar 21 open
            sig.iloc[32] = -1  # CLOSE_LONG + OPEN_SHORT at bar 33 open
            sig.iloc[45] = 1   # CLOSE_SHORT + OPEN_LONG at bar 46 open
            sig.iloc[58] = -1  # CLOSE_LONG + OPEN_SHORT at bar 59 open
            sig.iloc[70] = 1   # CLOSE_SHORT + OPEN_LONG at bar 71 open
            sig.iloc[82] = -1  # CLOSE_LONG (+ OPEN_SHORT in LONG_SHORT)
            return sig

    # 1) LONG_ONLY mode (default)
    bt_long = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_instance=_AlternatingLongShortStrategy(),
        stop_loss_pct=None,
        take_profit_pct=None,
        allow_short=False,
    )
    assert bt_long["success"] is True
    assert bt_long["position_mode"] == "LONG_ONLY"
    long_actions = {t["action"] for t in bt_long["trades"]}
    assert long_actions == {"BUY", "SELL"}

    # 2) LONG_SHORT mode (explicit 4-state semantics + borrow fee accounting)
    bt_ls = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_instance=_AlternatingLongShortStrategy(),
        stop_loss_pct=None,
        take_profit_pct=None,
        holding_horizon_bars=8,  # Ensures clean horizon exits without open short at end
        allow_short=True,
        short_borrow_annual_rate=0.03,
    )
    assert bt_ls["success"] is True
    assert bt_ls["position_mode"] == "LONG_SHORT"
    assert bt_ls["execution_rules"]["allow_short"] is True
    ls_actions = [t["action"] for t in bt_ls["trades"]]
    assert {"OPEN_LONG", "CLOSE_LONG", "OPEN_SHORT", "CLOSE_SHORT"}.issubset(set(ls_actions))

    # Reconcile cash & realized PnL across EVERY leg!
    # Notice: when flat between round trips, cash(after close) - cash(before open) == trade["pnl"]
    cash_before_open = 100_000.0
    cum_realized_pnl = 0.0
    for tr in bt_ls["trades"]:
        act = tr["action"]
        if act in ("OPEN_LONG", "OPEN_SHORT"):
            if act == "OPEN_LONG":
                expected_cash = cash_before_open - float(tr["amount"]) - float(tr["commission"])
            else:
                expected_cash = cash_before_open + float(tr["amount"]) - float(tr["commission"])
            assert float(tr["cash_after"]) == pytest.approx(expected_cash, abs=0.05)
        elif act in ("CLOSE_LONG", "CLOSE_SHORT"):
            pnl = float(tr["pnl"])
            cum_realized_pnl += pnl
            expected_flat_cash = cash_before_open + pnl
            assert float(tr["cash_after"]) == pytest.approx(expected_flat_cash, abs=0.10)
            if act == "CLOSE_SHORT":
                assert float(tr.get("borrow_fee") or 0.0) > 0.0
            cash_before_open = float(tr["cash_after"])

    final_eq = float(bt_ls["equity_curve"][-1]["equity"])
    assert bt_ls["metrics"]["open_position_at_end"] is False
    assert final_eq == pytest.approx(100_000.0 + cum_realized_pnl, abs=0.50)

    # Also verify POST /api/backtest/run accepts holding_horizon_bars & allow_short
    client = TestClient(app)
    with patch("api.backtest._fetch_backtest_bars", return_value=bars):
        r = client.post(
            "/api/backtest/run",
            json={
                "symbol": "NVDA",
                "strategy_id": "short_term_momentum",
                "interval": "1d",
                "holding_horizon_bars": 5,
                "allow_short": True,
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["position_mode"] == "LONG_SHORT"
        assert body["execution_rules"]["holding_horizon_bars"] == 5
        assert body["execution_rules"]["allow_short"] is True


def test_1d_4h_hierarchical_confirmation_causal_zero_same_day_lookahead_and_api():
    init_db()
    bars_1d = _make_synthetic_daily_bars(240, seed=31)
    bars_4h = _make_synthetic_4h_bars(260, seed=32)

    # 1) Mutating the SAME-DAY 1d bar (available at 21:00Z) MUST NOT alter that day's 09:30 4h bar (17:30Z)!
    target_4h_idx = None
    for idx, b4 in enumerate(bars_4h):
        if idx >= 80 and "09:30" in b4["date"]:
            dkey = b4["date"][:10]
            if any(bd["date"] == dkey for bd in bars_1d):
                target_4h_idx = idx
                break
    assert target_4h_idx is not None
    target_day = bars_4h[target_4h_idx]["date"][:10]

    base_strat = ShortTermMomentumStrategy(mom_period=3, entry_z=0.35)
    df_4h = pd.DataFrame(bars_4h)
    hier_orig = HierarchicalTimeframeConfirmStrategy(base_strat, bars_1d, daily_trend_ma=10, daily_slow_ma=20)
    sig_orig = hier_orig.generate_signals(df_4h)
    assert hier_orig.last_alignment_stats["alignment_mode"] == "AVAILABLE_AT_UTC"

    # Crash same-day AND all future 1d bars violently
    bars_1d_mut = [dict(b) for b in bars_1d]
    for b in bars_1d_mut:
        if b["date"] >= target_day:
            b["open"] = b["open"] * 0.15
            b["high"] = b["high"] * 0.15
            b["low"] = b["low"] * 0.15
            b["close"] = b["close"] * 0.15
    hier_mut = HierarchicalTimeframeConfirmStrategy(base_strat, bars_1d_mut, daily_trend_ma=10, daily_slow_ma=20)
    sig_mut = hier_mut.generate_signals(df_4h)
    # Every 4h bar up through target_4h_idx (09:30 bar on target_day, closed at 17:30Z < 21:00Z) MUST be identical!
    assert np.array_equal(sig_orig.to_numpy()[: target_4h_idx + 1], sig_mut.to_numpy()[: target_4h_idx + 1])

    # 2) Direct timeframe comparison helper
    tf_cmp = run_timeframe_comparison(
        symbol="NVDA",
        strategy_id="short_term_momentum",
        bars_1d=bars_1d,
        bars_4h=bars_4h,
        timeframes=["1d", "4h", "1d+4h"],
    )
    assert [r["timeframe"] for r in tf_cmp["comparisons"]] == ["1d", "4h", "1d+4h"]
    row_hier = next(r for r in tf_cmp["comparisons"] if r["timeframe"] == "1d+4h")
    assert row_hier["success"] is True
    assert row_hier["causality_lookahead_flips"] == 0
    assert row_hier["alignment_stats"]["alignment_mode"] == "AVAILABLE_AT_UTC"

    # 3) FastAPI endpoints: /timeframe-compare & /core-arena/run + 422 rejection for invalid intervals
    client = TestClient(app)

    def _fake_fetch(symbol: str, *, interval: str, period: str, **kw):
        if interval == "1d":
            return bars_1d
        if interval == "4h":
            return bars_4h
        return []

    with patch.object(lab_api, "_fetch_lab_bars", side_effect=_fake_fetch):
        r_tf = client.post(
            "/api/strategy-lab/timeframe-compare",
            json={"symbol": "NVDA", "strategy_id": "rsi_reversion", "timeframes": ["1d", "4h", "1d+4h"]},
        )
        assert r_tf.status_code == 200, r_tf.text
        assert [c["timeframe"] for c in r_tf.json()["comparisons"]] == ["1d", "4h", "1d+4h"]

        r_tf_bad = client.post(
            "/api/strategy-lab/timeframe-compare",
            json={"symbol": "NVDA", "strategy_id": "rsi_reversion", "timeframes": ["1d", "15m"]},
        )
        assert r_tf_bad.status_code == 422
        assert r_tf_bad.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"

        r_core_bad = client.post(
            "/api/strategy-lab/core-arena/run",
            json={"symbol": "NVDA", "interval": "1wk"},
        )
        assert r_core_bad.status_code == 422
        assert r_core_bad.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"


@pytest.mark.skipif(
    not (NVDA_1D_PARQUET.exists() and NVDA_4H_PARQUET.exists()),
    reason="Local NVDA 1d/4h parquet snapshots not present",
)
def test_real_nvda_parquet_all_6_families_1d_4h_and_1d_4h_arena():
    init_db()
    nvda_1d = _load_parquet_bars_readonly(NVDA_1D_PARQUET)
    nvda_4h = _load_parquet_bars_readonly(NVDA_4H_PARQUET)
    assert len(nvda_1d) >= 250
    assert len(nvda_4h) >= 240

    # 1) All 6 core families run cleanly on real NVDA 1d and 4h bars with ZERO lookahead flips
    catalog = get_available_strategies()
    for sid in CORE_6_STRATEGY_IDS:
        bt_1d = BacktestEngine.run_backtest(symbol="NVDA", bars=nvda_1d, interval="1d", strategy_id=sid)
        bt_4h = BacktestEngine.run_backtest(symbol="NVDA", bars=nvda_4h, interval="4h", strategy_id=sid)
        assert bt_1d["success"] is True, f"NVDA 1d failed for {sid}: {bt_1d.get('gate_error')}"
        assert bt_4h["success"] is True, f"NVDA 4h failed for {sid}: {bt_4h.get('gate_error')}"
        inst = catalog[sid]["class"](**dict(catalog[sid]["default_params"]))
        audit_1d = run_lookahead_and_stability_audit(inst, nvda_1d[-260:], market="US", interval="1d")
        assert audit_1d["lookahead_flips"] == 0, f"NVDA 1d lookahead on {sid}: {audit_1d}"

    # 2) Core 6-family benchmark arena on real NVDA 1d, 4h, and 1d+4h (honestly reports validated + eliminated!)
    arena_1d = run_6_family_benchmark_arena(symbol="NVDA", bars=nvda_1d[-500:], interval="1d")
    assert arena_1d["families_total"] == 6
    assert arena_1d["validated_count"] + arena_1d["eliminated_count"] + arena_1d["not_applicable_count"] == 6
    assert {r["strategy_id"] for r in arena_1d["leaderboard"]} == set(CORE_6_STRATEGY_IDS)

    arena_4h = run_6_family_benchmark_arena(symbol="NVDA", bars=nvda_4h, interval="4h")
    assert arena_4h["families_total"] == 6
    assert {r["strategy_id"] for r in arena_4h["leaderboard"]} == set(CORE_6_STRATEGY_IDS)

    arena_1d4h = run_6_family_benchmark_arena(
        symbol="NVDA",
        bars=nvda_4h,
        daily_bars=nvda_1d,
        interval="1d+4h",
    )
    assert arena_1d4h["families_total"] == 6
    assert arena_1d4h["interval"] == "1d+4h"
    for row in arena_1d4h["leaderboard"]:
        assert row["causality_audit"]["lookahead_flips"] == 0
        assert row["alignment_stats"]["alignment_mode"] == "AVAILABLE_AT_UTC"

    # 3) Full 8-family arena ALSO exposes core_6_families covering all 6 core research families
    arena_8 = run_8_family_benchmark_arena(symbol="NVDA", bars=nvda_1d[-500:], interval="1d")
    assert arena_8["families_total"] == 8
    assert len(arena_8["core_6_families"]) == 6
    assert {r["strategy_id"] for r in arena_8["core_6_families"]} == set(CORE_6_STRATEGY_IDS)
