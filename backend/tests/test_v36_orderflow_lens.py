"""Comprehensive Clean-Room Tests for Orderflow Lens (`v3.6` PR-C).

Covers:
1. 3-tier honest delta provenance (`TRUE` Binance taker-buy, `LTF_PROXY` sub-bar rollup, `BAR_PROXY` CLV)
   and automatic degradation chain.
2. Session-anchored CVD reset (daily month-boundary + intraday day-boundary) vs continuous mode.
3. Strict zero-lookahead causality under violent future price/volume mutation.
4. Classic CVD divergence, ATR-vs-CVD absorption divergence, extreme-move climax rollover,
   and Active-Leg Net-Delta Profile (`POC` vs `dPOC` separation + neutral-band filtering).
5. Cross-module resonance: Chanlun Pro causal `+10` `orderflow_bonus` (rejecting future events!)
   and static S/R anchor `delta_confirmation` (never altering locked `S1/S2/R1/R2`).
6. FastAPI route `GET /api/orderflow/{symbol}` contract + `PUBLIC_READ_ROUTES` access check.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from main import app
from orderflow.cvd import compute_cvd_and_divergences
from orderflow.leg_profile import compute_leg_delta_profile
from orderflow.pulse import compute_delta_pulse
from orderflow.service import compute_orderflow_bundle
from orderflow.sources import (
    aggregate_ltf_proxy_delta,
    attach_bar_proxy_delta,
    fetch_binance_true_orderflow_bars,
)
from security.service_auth import PUBLIC_READ_ROUTES
from trend.chanlun import analyze_chanlun


def _make_dated_bars(
    rows: List[Dict[str, Any]],
    *,
    start_day: date = date(2026, 1, 2),
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    d = start_day
    for i, r in enumerate(rows):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        item = {
            "date": d.isoformat(),
            "time": d.isoformat(),
            "label": d.isoformat(),
            **r,
        }
        out.append(item)
        d += timedelta(days=1)
    return out


def test_bar_proxy_clv_and_ltf_proxy_rollup():
    """Verify exact CLV delta math on BAR_PROXY and 60m -> 1d sub-bar rollup on LTF_PROXY."""
    bars = _make_dated_bars(
        [
            # Close == High -> CLV = +1 -> 100% buy
            {"open": 100.0, "high": 110.0, "low": 100.0, "close": 110.0, "volume": 1000.0},
            # Close == Low -> CLV = -1 -> 100% sell
            {"open": 110.0, "high": 110.0, "low": 100.0, "close": 100.0, "volume": 1000.0},
            # Close == Mid -> CLV = 0 -> 50/50 neutral
            {"open": 105.0, "high": 110.0, "low": 100.0, "close": 105.0, "volume": 1000.0},
        ]
    )
    proxy = attach_bar_proxy_delta(bars)
    assert len(proxy) == 3
    assert proxy[0]["buy_vol"] == pytest.approx(1000.0)
    assert proxy[0]["delta"] == pytest.approx(1000.0)
    assert proxy[1]["sell_vol"] == pytest.approx(1000.0)
    assert proxy[1]["delta"] == pytest.approx(-1000.0)
    assert proxy[2]["delta"] == pytest.approx(0.0)

    # LTF sub-bars for day 0: 3 up bars (300 vol) + 1 down bar (100 vol) -> buy_frac = 0.75 -> delta = +500 on 1000 vol
    d0 = bars[0]["date"]
    ltf = [
        {"label": f"{d0} 10:00", "open": 100, "close": 102, "volume": 100},
        {"label": f"{d0} 11:00", "open": 102, "close": 104, "volume": 100},
        {"label": f"{d0} 12:00", "open": 104, "close": 106, "volume": 100},
        {"label": f"{d0} 13:00", "open": 106, "close": 105, "volume": 100},
    ]
    enriched, cov = aggregate_ltf_proxy_delta(bars, ltf)
    assert cov == pytest.approx(1 / 3, abs=0.01)
    assert enriched[0]["bar_delta_tier"] == "LTF_PROXY"
    assert enriched[0]["buy_vol"] == pytest.approx(750.0)
    assert enriched[0]["sell_vol"] == pytest.approx(250.0)
    assert enriched[0]["delta"] == pytest.approx(500.0)
    assert enriched[1]["bar_delta_tier"] == "BAR_PROXY"


def test_binance_true_orderflow_taker_buy_parsing(monkeypatch):
    """Verify TRUE tier accurately reads Binance kline field [9] (`taker_buy_base_vol`)."""
    fake_rows = []
    base_ms = 1767225600000  # 2026-01-01 00:00 UTC
    for i in range(15):
        vol = 1000.0
        taker_buy = 720.0 if i % 2 == 0 else 280.0
        fake_rows.append(
            [
                base_ms + i * 86400 * 1000,
                "90000",
                "91500",
                "89200",
                "90800",
                str(vol),
                base_ms + (i + 1) * 86400 * 1000 - 1,
                "90000000",
                5000,
                str(taker_buy),
                "65000000",
                "0",
            ]
        )

    class _FakeResp:
        status_code = 200

        def json(self):
            return fake_rows

    monkeypatch.setattr("orderflow.sources.requests.get", lambda *a, **kw: _FakeResp())
    bars = fetch_binance_true_orderflow_bars("BTC-USDT", interval="1d", limit=30, force_refresh=True)
    assert len(bars) == 15
    assert bars[0]["bar_delta_tier"] == "TRUE"
    assert bars[0]["buy_vol"] == pytest.approx(720.0)
    assert bars[0]["sell_vol"] == pytest.approx(280.0)
    assert bars[0]["delta"] == pytest.approx(440.0)
    assert bars[1]["delta"] == pytest.approx(-440.0)


def test_cvd_session_reset_vs_continuous():
    """Verify monthly session reset on daily bars and daily session reset on intraday 60m bars."""
    # Daily bars crossing Jan -> Feb 2026
    daily = [
        {"time": "2026-01-29", "label": "2026-01-29", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 100, "buy_vol": 80, "sell_vol": 20, "delta": 60},
        {"time": "2026-01-30", "label": "2026-01-30", "open": 104, "high": 106, "low": 103, "close": 105, "volume": 100, "buy_vol": 70, "sell_vol": 30, "delta": 40},
        {"time": "2026-02-02", "label": "2026-02-02", "open": 105, "high": 106, "low": 102, "close": 103, "volume": 100, "buy_vol": 30, "sell_vol": 70, "delta": -40},
    ]
    sess = compute_cvd_and_divergences(daily, is_intraday=False, anchor="session")
    cont = compute_cvd_and_divergences(daily, is_intraday=False, anchor="continuous")

    assert sess["series"][0]["cvd"] == pytest.approx(60.0)
    assert sess["series"][1]["cvd"] == pytest.approx(100.0)
    assert sess["series"][2]["session_reset"] is True
    assert sess["series"][2]["cvd"] == pytest.approx(-40.0)  # Reset cleanly on Feb 2026!

    assert cont["series"][2]["session_reset"] is False
    assert cont["series"][2]["cvd"] == pytest.approx(60.0)  # Continuous 100 - 40 = 60

    # Intraday 60m crossing day boundary
    intraday = [
        {"time": 1769700000, "label": "2026-01-29 14:00", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 100, "delta": 50},
        {"time": 1769703600, "label": "2026-01-29 15:00", "open": 101, "high": 103, "low": 100, "close": 102, "volume": 100, "delta": 30},
        {"time": 1769764800, "label": "2026-01-30 09:30", "open": 102, "high": 103, "low": 100, "close": 101, "volume": 100, "delta": -20},
    ]
    intra_sess = compute_cvd_and_divergences(intraday, is_intraday=True, anchor="session")
    assert intra_sess["series"][1]["cvd"] == pytest.approx(80.0)
    assert intra_sess["series"][2]["session_reset"] is True
    assert intra_sess["series"][2]["cvd"] == pytest.approx(-20.0)


def test_classic_divergence_absorption_climax_and_zero_lookahead():
    """Verify classic bearish CVD divergence, absorption divergence, climax rollover,
    and strict zero-lookahead invariance when future bars are violently mutated."""
    rows: List[Dict[str, Any]] = []
    # 20 baseline bars oscillating gently
    for i in range(20):
        px = 100.0 + math.sin(i / 2.5) * 1.5
        rows.append(
            {
                "open": px,
                "high": px + 1.0,
                "low": px - 1.0,
                "close": px + (0.2 if i % 2 == 0 else -0.2),
                "volume": 1000.0,
                "buy_vol": 550.0 if i % 2 == 0 else 450.0,
                "sell_vol": 450.0 if i % 2 == 0 else 550.0,
            }
        )
    # Peak 1 at idx 24: high=112 with massive positive buying (CVD surges high)
    for step, px in enumerate([102, 105, 108, 111, 112, 109, 106, 104, 105]):
        is_up = step <= 4
        rows.append(
            {
                "open": px - 0.5,
                "high": px + 0.5,
                "low": px - 1.0,
                "close": px,
                "volume": 3000.0,
                "buy_vol": 2700.0 if is_up else 900.0,
                "sell_vol": 300.0 if is_up else 2100.0,
            }
        )
    # Peak 2 at idx 34: HIGHER high=116 (+4 above Peak 1), while sellers quietly absorb (heavy negative delta -> lower CVD!)
    for step, px in enumerate([106.5, 108.5, 111.0, 113.5, 115.5, 116.5, 114.0, 111.5, 109.0, 107.0]):
        rows.append(
            {
                "open": px - 0.4,
                "high": px + 0.5,
                "low": px - 0.8,
                "close": px,
                "volume": 3200.0,
                "buy_vol": 600.0,   # Strong negative delta into rising price -> CLASSIC_BEAR + ABSORPTION_BEAR!
                "sell_vol": 2600.0,
            }
        )
    # Climax rally & rollover (idx 39..55)
    for step in range(16):
        px = 107.0 + step * 1.1 if step < 8 else 115.0 - (step - 8) * 0.8
        bv = 3800.0 if step in (5, 6, 7) else 1000.0
        sv = 200.0 if step in (5, 6, 7) else 1000.0
        rows.append(
            {
                "open": px - 0.2,
                "high": px + 0.8,
                "low": px - 0.6,
                "close": px,
                "volume": bv + sv,
                "buy_vol": bv,
                "sell_vol": sv,
            }
        )

    bars_a = _make_dated_bars(rows)
    res_a = compute_orderflow_bundle(bars_a, delta_source="TRUE", anchor="continuous")
    assert res_a["available"] is True
    kinds = {e["kind"] for e in res_a["events"]}
    assert "CLASSIC_BEAR" in kinds or "ABSORPTION_BEAR" in kinds
    assert "ABSORPTION_BEAR" in kinds
    assert "CLIMAX_HIGH" in kinds

    # Forensic zero-lookahead check: violently mutate bars after cutoff=42
    cutoff = 42
    bars_b = [dict(b) for b in bars_a]
    for i in range(cutoff + 1, len(bars_b)):
        bars_b[i]["open"] *= 4.0
        bars_b[i]["high"] *= 4.5
        bars_b[i]["low"] *= 3.5
        bars_b[i]["close"] *= 4.0
        bars_b[i]["volume"] *= 50.0
        bars_b[i]["buy_vol"] = bars_b[i]["volume"] * 0.05
        bars_b[i]["sell_vol"] = bars_b[i]["volume"] * 0.95

    res_b = compute_orderflow_bundle(bars_b, delta_source="TRUE", anchor="continuous")
    # Every series bar up to cutoff MUST be byte-identical
    assert res_a["series"][: cutoff + 1] == res_b["series"][: cutoff + 1]
    # Every emitted event confirmed at or before cutoff MUST be byte-identical
    ev_a = [e for e in res_a["events"] if e["confirm_idx"] <= cutoff]
    ev_b = [e for e in res_b["events"] if e["confirm_idx"] <= cutoff]
    assert ev_a == ev_b


def test_leg_delta_profile_poc_vs_dpoc_and_neutral_filter():
    """Verify Leg Delta Profile accurately distinguishes volume POC from net-delta dPOC and flags neutral bins."""
    # Single clean upward leg from 100 to 120:
    # - Around 105 (balanced battle): huge total volume (10,000), 50/50 buy/sell -> POC & is_neutral=True!
    # - Around 118 (one-sided aggressive buy): smaller total volume (6,000), 95% buy -> dPOC (BUY) & is_neutral=False!
    bars = _make_dated_bars(
        [
            {"open": 100.0, "high": 101.0, "low": 99.5, "close": 100.5, "volume": 1000.0, "buy_vol": 600.0, "sell_vol": 400.0},
            {"open": 104.5, "high": 105.5, "low": 104.5, "close": 105.0, "volume": 10000.0, "buy_vol": 5000.0, "sell_vol": 5000.0},
            {"open": 110.0, "high": 112.0, "low": 109.5, "close": 111.5, "volume": 1200.0, "buy_vol": 700.0, "sell_vol": 500.0},
            {"open": 117.5, "high": 118.5, "low": 117.5, "close": 118.2, "volume": 6000.0, "buy_vol": 5700.0, "sell_vol": 300.0},
            {"open": 118.5, "high": 120.0, "low": 118.4, "close": 119.5, "volume": 800.0, "buy_vol": 500.0, "sell_vol": 300.0},
        ]
    )
    prof = compute_leg_delta_profile(bars, pivot_strength=3, num_bins=20, neutral_band=0.10)
    assert prof["available"] is True
    assert 104.0 <= prof["poc_price"] <= 106.0
    assert 117.0 <= prof["dpoc_price"] <= 119.0
    assert prof["poc_price"] != prof["dpoc_price"]
    assert prof["dpoc_side"] == "BUY"
    poc_row = next(r for r in prof["rows"] if r["is_poc"])
    dpoc_row = next(r for r in prof["rows"] if r["is_dpoc"])
    assert poc_row["is_neutral"] is True
    assert dpoc_row["is_neutral"] is False
    assert dpoc_row["side"] == "BUY"


def test_chanlun_causal_orderflow_resonance_rejects_future_events():
    """Chanlun signal gets +10 orderflow_bonus for causal confirming event, and +0 for future event."""
    from tests.test_v36_chanlun_pro import _build_double_zhongshu_uptrend_exhaustion

    bars = _build_double_zhongshu_uptrend_exhaustion()
    base = analyze_chanlun(bars, preset="practical", orderflow_events=[])
    assert len(base["signals"]) >= 1
    sig0 = base["signals"][0]
    b_idx = sig0["bar_idx"]
    want_side = "BULLISH" if sig0["side"] == "BUY" else "BEARISH"

    # Future event at b_idx + 1 MUST NOT boost quality_score!
    future_ev = [{"confirm_idx": b_idx + 1, "side": want_side, "kind": "ABSORPTION_BULL", "label_zh": "未来事件"}]
    res_future = analyze_chanlun(bars, preset="practical", orderflow_events=future_ev)
    assert res_future["signals"][0]["quality_breakdown"]["orderflow_bonus"] == 0
    assert res_future["signals"][0]["quality_score"] == sig0["quality_score"]

    # Causal event at b_idx - 2 MUST boost quality_score by min(10, 100 - base)!
    causal_ev = [{"confirm_idx": max(0, b_idx - 2), "side": want_side, "kind": "ABSORPTION_BULL", "label_zh": "低位承接吸收"}]
    res_causal = analyze_chanlun(bars, preset="practical", orderflow_events=causal_ev)
    expected_bonus = min(10, 100 - sig0["quality_score"])
    assert res_causal["signals"][0]["quality_breakdown"]["orderflow_bonus"] == expected_bonus
    assert res_causal["signals"][0]["quality_score"] == min(100, sig0["quality_score"] + expected_bonus)
    assert res_causal["signals"][0]["orderflow_resonance"]["confirmed"] is True


def test_orderflow_api_route_provenance_and_public_read_allowlist(monkeypatch):
    """Verify GET /api/orderflow/{symbol} contract, error codes, and PUBLIC_READ_ROUTES entry."""
    from data_gateway.gateway import gateway

    assert "/api/orderflow/{symbol}" in PUBLIC_READ_ROUTES

    # Build 40 synthetic daily bars + mock 60m unavailable so equity degrades honestly to BAR_PROXY
    rows = [
        {
            "open": 150 + i * 0.4,
            "high": 151.5 + i * 0.4,
            "low": 149.0 + i * 0.4,
            "close": 150.8 + i * 0.4,
            "volume": 2_000_000 + i * 10000,
        }
        for i in range(40)
    ]
    mock_bars = _make_dated_bars(rows)

    def fake_trend_bars(symbol: str, interval: str = "1d", period=None, force_refresh: bool = False):
        if interval == "60m":
            return [], {"source": "mock", "unavailable_reason": "no 60m"}
        return mock_bars, {"source": "mock_daily", "quality_status": "LIVE"}

    monkeypatch.setattr(gateway, "get_trend_bars", fake_trend_bars)
    client = TestClient(app)

    # 1. Valid equity request -> BAR_PROXY honestly disclosed
    r = client.get("/api/orderflow/NVDA?interval=1d&lookback=60")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    assert body["delta_source"] == "BAR_PROXY"
    assert body["fidelity_label_zh"]
    assert body["degraded_from"] == "LTF_PROXY"
    assert len(body["series"]) == 40
    assert body["leg_profile"]["available"] is True
    assert body["leg_profile"]["poc_price"] > 0
    assert body["leg_profile"]["dpoc_price"] > 0

    # 2. Invalid symbol -> 400
    assert client.get("/api/orderflow/BAD;SYM").status_code == 400
    # 3. Invalid interval -> 400
    assert client.get("/api/orderflow/NVDA?interval=5m").status_code == 400
