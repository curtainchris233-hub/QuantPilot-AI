"""Comprehensive Clean-Room Tests for Chanlun Pro (`v3.6` PR-B).

Covers:
1. Golden-case K-line containment merging (向上高高 / 向下低低) & strict 5-merged-bar stroke rules.
2. Preset differentiation (`practical` vs `strict` vs `loose`) & isolated-fractal skipping.
3. Explicit Trend Divergence (趋势背驰) vs Consolidation Divergence (盘整背驰) split.
4. Causal 0–100 signal quality score, breakdown, per-signal `stop_ref`, and `MA60` filter tags.
5. Live pending trigger watch table (`pending[]`) & `PENDING_TRIGGER_NEAR` (`<= 0.5%`) delta alert.
6. Anti-lookahead replay invariance across `practical` and `strict` presets + FastAPI route tests.
7. Randomized walk stress benchmark: 50 seeded paths × 3 presets = 150 runs asserting all invariants.
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from main import app
from trend.chanlun import (
    CHANLUN_PRESETS,
    _detect_fractals,
    _merge_contained_bars,
    analyze_chanlun,
    resolve_chanlun_config,
)
from trend.monitor import _classify_delta, _compute_fingerprint


def _make_bars_from_closes(
    closes: List[float],
    *,
    start_day: date = date(2025, 1, 2),
    spread: float = 0.35,
) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    cur_d = start_day
    prev_c = closes[0]
    for i, c in enumerate(closes):
        while cur_d.weekday() >= 5:
            cur_d += timedelta(days=1)
        o = c - (c - prev_c) * 0.35 if i > 0 else c
        hi = max(o, c) + spread
        lo = max(0.5, min(o, c) - spread)
        bars.append(
            {
                "date": cur_d.isoformat(),
                "time": cur_d.isoformat(),
                "label": cur_d.isoformat(),
                "open": round(o, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(c, 4),
                "volume": 1_000_000 + i * 5000,
            }
        )
        prev_c = c
        cur_d += timedelta(days=1)
    return bars


def _build_double_zhongshu_uptrend_exhaustion() -> List[Dict[str, Any]]:
    """Construct a textbook 2-Zhongshu upward trend ending with a weakening thrust (TREND top divergence).
    Each swing leg spans >= 5 bars so both practical and strict strokes confirm reliably."""
    closes: List[float] = []
    # Initial dip + entry surge into Z1
    closes += [105, 102, 100, 104, 108, 113, 118, 124]
    # Z1 consolidation [114..124]: down, up, down, up
    closes += [122, 119, 117, 115, 114]
    closes += [115.5, 117.5, 119.5, 121.5, 123.5]
    closes += [121.5, 119.5, 117.5, 115.5, 114.5]
    closes += [116, 118, 120, 122, 124]
    # Strong breakout leg from Z1 to Z2 (high MACD momentum)
    closes += [130, 137, 145, 154, 163, 171, 179]
    # Z2 higher non-overlapping Zhongshu [166..178] (zd > Z1.zg => UP_TREND)
    closes += [176, 173, 170, 168, 166]
    closes += [168, 170.5, 173, 175.5, 178]
    closes += [176, 173.5, 171, 168.5, 166.5]
    closes += [168.5, 171, 173.5, 176, 178.5]
    # Weakening final thrust above Z2.GG (new high 182.5 over gentle bars -> smaller MACD area -> TREND 1S)
    closes += [179.2, 179.9, 180.6, 181.3, 182.0, 182.5]
    # Reversal downward to confirm top fractal & exit stroke
    closes += [180.5, 178.5, 176.0, 173.5, 171.0, 169.0]
    return _make_bars_from_closes(closes, spread=0.35)


def _build_single_zhongshu_consolidation_exhaustion() -> List[Dict[str, Any]]:
    """Construct a single-Zhongshu range with a weak breakout thrust -> CONSOLIDATION top divergence."""
    closes: List[float] = []
    closes += [105, 102, 100, 106, 112, 118, 125]
    closes += [123, 120, 118, 116, 114]
    closes += [116, 118.5, 121, 123, 125]
    closes += [123, 120.5, 118, 116, 114.5]
    closes += [116.5, 119, 121.5, 123.5, 125.5]
    # Slow, weak crawl to 127.5 (barely above GG with much weaker MACD than entry surge)
    closes += [125.9, 126.3, 126.7, 127.0, 127.3, 127.6]
    closes += [126.0, 124.0, 122.0, 120.0, 118.0]
    return _make_bars_from_closes(closes, spread=0.35)


def _build_single_zhongshu_breakout_series() -> List[Dict[str, Any]]:
    """Construct a clean single Zhongshu followed by breakout hovering just above ZG (FORMING 3B)."""
    closes: List[float] = []
    # Entry rise into Z1
    closes += [105, 102, 100, 104, 108, 113, 118, 123, 126]
    # Z1 swings between 115 and 126 (each leg >= 5 bars)
    closes += [124, 121, 119, 117, 115]
    closes += [117, 119.5, 122, 124, 126]
    closes += [124, 121.5, 119, 117, 115.5]
    closes += [117.5, 120, 122.5, 125, 127]
    # Breakout well above ZG (126 -> 139) then drifting gently back toward ZG without yet confirming a bottom fractal
    closes += [130, 133, 136, 138, 139, 137, 134, 131]
    return _make_bars_from_closes(closes, spread=0.35)


def test_golden_containment_merging_up_and_down():
    """Verify textbook Chanlun containment rules (向上高高, 向下低低) & raw peak/trough anchors."""
    # Upward containment: bar 0 (10-12), bar 1 (11-15) rises, bar 2 (12-14) is inside bar 1 -> keep high=15, low=12!
    up_bars = [
        {"idx": 0, "high": 12.0, "low": 10.0, "open": 10.5, "close": 11.5},
        {"idx": 1, "high": 15.0, "low": 11.0, "open": 11.5, "close": 14.5},
        {"idx": 2, "high": 14.0, "low": 12.5, "open": 13.8, "close": 13.0},  # contained inside bar 1
        {"idx": 3, "high": 13.5, "low": 10.5, "open": 13.0, "close": 11.0},  # right wing of top fractal
    ]
    merged_up = _merge_contained_bars(up_bars)
    assert len(merged_up) == 3
    # Bar 1 + 2 merged upward: high=max(15,14)=15 (idx 1), low=max(11,12.5)=12.5 (idx 2)
    assert merged_up[1]["high"] == 15.0
    assert merged_up[1]["low"] == 12.5
    assert merged_up[1]["peak_raw_idx"] == 1
    assert merged_up[1]["trough_raw_idx"] == 2
    assert merged_up[1]["merged_count"] == 2

    # Downward containment: bar 0 (18-20), bar 1 (14-17) falls, bar 2 (15-16) inside bar 1 -> keep low=14, high=16!
    dn_bars = [
        {"idx": 0, "high": 20.0, "low": 18.0, "open": 19.5, "close": 18.2},
        {"idx": 1, "high": 17.0, "low": 14.0, "open": 17.0, "close": 14.5},
        {"idx": 2, "high": 16.0, "low": 15.0, "open": 15.2, "close": 15.8},  # contained inside bar 1
        {"idx": 3, "high": 18.5, "low": 15.5, "open": 15.8, "close": 18.0},
    ]
    merged_dn = _merge_contained_bars(dn_bars)
    assert len(merged_dn) == 3
    assert merged_dn[1]["high"] == 16.0
    assert merged_dn[1]["low"] == 14.0
    assert merged_dn[1]["peak_raw_idx"] == 2
    assert merged_dn[1]["trough_raw_idx"] == 1


def test_strict_5bar_stroke_rejects_short_4bar_oscillation():
    """Strict preset requires >= 5 merged bars inclusive (`m_gap >= 4`), whereas practical allows 4 (`m_gap >= 3`)."""
    # Construct a short 4-merged-bar oscillation (bottom at idx 1, top at idx 4 => m_gap=3, raw_gap=3)
    # and a valid 5-merged-bar stroke (bottom at idx 1, top at idx 6 => m_gap=5)
    closes = [
        106, 100, 104, 108, 112,  # bottom @1 -> top @4 (gap=3)
        108, 104, 101,            # quick dip
        105, 110, 116, 122, 128,  # longer rally to top @12
        122, 116, 110, 105, 100, 104, 108,
    ]
    bars = _make_bars_from_closes(closes, spread=0.3)
    res_strict = analyze_chanlun(bars, preset="strict")
    res_loose = analyze_chanlun(bars, preset="loose")

    assert res_strict["preset"] == "strict"
    assert res_strict["diagnostics"]["min_merged_bars"] == 5
    assert res_loose["diagnostics"]["min_merged_bars"] == 3
    # Every confirmed strict stroke must span >= 5 merged bars inclusive
    for st in res_strict["strokes"]:
        if st["confirmed"]:
            assert st["merged_span"] >= 5
    assert res_strict["diagnostics"]["invariants"]["all_passed"] is True
    assert res_loose["diagnostics"]["invariants"]["all_passed"] is True


def test_trend_vs_consolidation_divergence_and_quality_scoring():
    """Verify Trend Divergence on 2-Zhongshu stair-step vs Consolidation Divergence on single range,
    plus causal 0–100 quality score, stop_ref, and MA60 trend filter tags."""
    trend_bars = _build_double_zhongshu_uptrend_exhaustion()
    res_trend = analyze_chanlun(trend_bars, preset="practical")

    assert res_trend["diagnostics"]["invariants"]["all_passed"] is True
    assert len(res_trend["zhongshu"]) >= 2
    assert any(z["relation"] == "UP_TREND" for z in res_trend["zhongshu"])

    # Trend divergence on 2-Zhongshu uptrend
    divs = res_trend["divergences"]
    assert any(d["kind"] == "TREND" and d["side"] == "TOP" for d in divs)

    # Consolidation divergence on single-Zhongshu exhaustion
    cons_bars = _build_single_zhongshu_consolidation_exhaustion()
    res_cons = analyze_chanlun(cons_bars, preset="practical")
    assert len(res_cons["zhongshu"]) == 1
    assert any(d["kind"] == "CONSOLIDATION" and d["side"] == "TOP" for d in res_cons["divergences"])

    # Check signal enrichment on all signals
    assert len(res_trend["signals"]) >= 1
    for sig in res_trend["signals"]:
        assert 0 <= sig["quality_score"] <= 100
        assert sig["quality_tier"] in ("HIGH", "MEDIUM", "LOW")
        bd = sig["quality_breakdown"]
        assert bd["divergence_pts"] + bd["zhongshu_pts"] + bd["trend_pts"] + bd["orderflow_bonus"] == sig["quality_score"]
        assert sig["stop_ref"] > 0
        assert sig["stop_distance_pct"] > 0
        if sig["side"] == "BUY":
            assert sig["stop_ref"] < sig["price"]
        else:
            assert sig["stop_ref"] > sig["price"]

    # Check MA60 filter tags counter-trend signals transparently instead of dropping them
    res_ma = analyze_chanlun(trend_bars, preset="practical", ma_trend_filter=True)
    assert res_ma["diagnostics"]["ma_trend_filter"] is True
    assert len(res_ma["signals"]) == len(res_trend["signals"])
    sell_sigs = [s for s in res_ma["signals"] if s["side"] == "SELL" and s["bar_idx"] >= 60]
    assert len(sell_sigs) >= 1
    assert any("MA60_TREND" in s.get("filtered_by", []) for s in sell_sigs)


def test_pending_triggers_and_proximity_delta_alert():
    """Verify causal pending trigger table and monitor PENDING_TRIGGER_NEAR delta within <= 0.5%."""
    bars = _build_single_zhongshu_breakout_series()
    base = analyze_chanlun(bars, preset="practical")
    assert len(base["zhongshu"]) >= 1
    last_zs = base["zhongshu"][-1]
    zg = last_zs["zg"]

    # Append one final bar whose close sits 0.25% above ZG (still in pullback, not yet triggered 3B)
    near_bars = list(bars)
    last_d = date.fromisoformat(bars[-1]["date"]) + timedelta(days=3)
    while last_d.weekday() >= 5:
        last_d += timedelta(days=1)
    near_close = round(zg * 1.0025, 4)
    near_bars.append(
        {
            "date": last_d.isoformat(),
            "time": last_d.isoformat(),
            "label": last_d.isoformat(),
            "open": round(near_close + 0.5, 4),
            "high": round(near_close + 0.7, 4),
            "low": round(near_close - 0.1, 4),
            "close": near_close,
            "volume": 1_500_000,
        }
    )
    res_near = analyze_chanlun(near_bars, preset="practical")
    pending = res_near["pending"]
    assert len(pending) >= 1
    near_items = [p for p in pending if p["is_near"]]
    assert len(near_items) >= 1
    assert any(p["code"] == "3B" and p["abs_distance_pct"] <= 0.5 for p in near_items)

    # Verify monitor delta classification emits PENDING_TRIGGER_NEAR when entering <= 0.5% zone
    prev_snap = {
        "symbol": "TEST",
        "last_close": round(zg * 1.04, 4),
        "verdict": "BULLISH_ALIGNED",
        "verdict_label": "多周期偏多共振",
        "daily_stage_code": "UP_BREAKOUT",
        "daily_stage_label": "向上离开中枢",
        "latest_signal_key": "",
        "zhongshu_relation": "ABOVE_ZG",
        "plan_action": "WAIT_PULLBACK",
        "plan_action_label": "等待回踩确认",
        "levels_summary": "周线多头 / 日线多头",
        "pending_near": [],
        "pending_near_keys": [],
    }
    curr_snap = {
        **prev_snap,
        "last_close": near_close,
        "pending_near": near_items,
        "pending_near_keys": sorted(f"{p['code']}@{round(float(p['trigger_price']), 2)}" for p in near_items),
    }
    assert _compute_fingerprint(prev_snap) != _compute_fingerprint(curr_snap)
    delta = _classify_delta(prev_snap, curr_snap)
    assert delta is not None
    assert delta["change_type"] == "PENDING_TRIGGER_NEAR"
    assert delta["severity"] == "MEDIUM"


def test_randomized_walk_150_runs_all_structural_invariants_pass():
    """Stress-test 50 deterministic random-walk OHLCV series across all 3 presets (150 runs)."""
    for seed in range(50):
        rng = random.Random(202600 + seed)
        px = 100.0
        bars: List[Dict[str, Any]] = []
        d = date(2024, 1, 2)
        for i in range(180):
            while d.weekday() >= 5:
                d += timedelta(days=1)
            # Combine smooth cyclical wave + noise so fractals/strokes/zhongshu form naturally
            drift = 0.0012 * math.sin(i / 7.5) + rng.gauss(0.0, 0.022)
            nxt = max(5.0, px * (1.0 + drift))
            body_hi = max(px, nxt)
            body_lo = min(px, nxt)
            hi = body_hi * (1.0 + abs(rng.gauss(0.0, 0.009)))
            lo = max(1.0, body_lo * (1.0 - abs(rng.gauss(0.0, 0.009))))
            bars.append(
                {
                    "date": d.isoformat(),
                    "time": d.isoformat(),
                    "label": d.isoformat(),
                    "open": round(px, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(nxt, 4),
                    "volume": 500_000,
                }
            )
            px = nxt
            d += timedelta(days=1)

        for preset in ("practical", "strict", "loose"):
            out = analyze_chanlun(bars, preset=preset)
            diag = out["diagnostics"]
            assert diag["invariants"]["strokes_alternate"] is True, f"seed={seed} preset={preset}"
            assert diag["invariants"]["strokes_chronological"] is True, f"seed={seed} preset={preset}"
            assert diag["invariants"]["zhongshu_valid"] is True, f"seed={seed} preset={preset}"
            assert diag["invariants"]["all_passed"] is True, f"seed={seed} preset={preset}"
            assert diag["forming_strokes_count"] <= 1, f"seed={seed} preset={preset}"
            # Verify strict preset merged span guarantee
            if preset == "strict":
                for st in out["strokes"]:
                    if st["confirmed"]:
                        assert st["merged_span"] >= 5


def test_api_preset_routing_and_strict_replay_zero_lookahead(monkeypatch):
    """Verify `/api/trend/analyze/{symbol}?preset=strict&ma_filter=true`, `/pine?preset=strict`,
    invalid preset HTTP 400, and zero-lookahead replay invariance under both `practical` and `strict`."""
    from data_gateway.gateway import gateway

    base_bars = _build_double_zhongshu_uptrend_exhaustion()
    # Pad prefix so cutoff_index=50 has plenty of history and future
    prefix = _make_bars_from_closes(
        [95, 96, 97, 98, 99, 100, 99, 98, 99, 100],
        start_day=date(2024, 12, 1),
        spread=0.5,
    )
    series_a = prefix + base_bars
    # Make series_b identical through index 55, then wildly diverge afterward
    series_b = [dict(b) for b in series_a]
    for i in range(56, len(series_b)):
        shock = 0.55 if i % 2 == 0 else 1.65
        series_b[i]["open"] = round(series_b[i]["open"] * shock, 4)
        series_b[i]["high"] = round(series_b[i]["high"] * shock * 1.03, 4)
        series_b[i]["low"] = round(series_b[i]["low"] * shock * 0.97, 4)
        series_b[i]["close"] = round(series_b[i]["close"] * shock, 4)

    active = {"bars": series_a}

    def fake_quote(symbol: str, force_refresh: bool = False):
        return {
            "symbol": symbol,
            "name": "Chanlun Pro Test",
            "price": active["bars"][-1]["close"],
            "market": "us_equity",
            "currency": "USD",
        }

    def fake_trend_bars(symbol: str, interval: str = "1d", period=None, force_refresh: bool = False):
        if interval == "60m":
            return [], {"source": "mock", "unavailable_reason": "mock 60m disabled"}
        return active["bars"], {"source": "mock", "quality_status": "LIVE", "fetched_at": "2026-11-26T00:00:00Z"}

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    monkeypatch.setattr(gateway, "get_trend_bars", fake_trend_bars)

    client = TestClient(app)

    # 1. Invalid preset returns HTTP 400
    bad = client.get("/api/trend/analyze/AAPL?preset=invalid_mode")
    assert bad.status_code == 400

    # 2. Zero-lookahead replay invariance for both `practical` and `strict` presets
    for preset in ("practical", "strict"):
        active["bars"] = series_a
        r_a = client.get(f"/api/trend/analyze/AAPL?interval=1d&cutoff_index=55&preset={preset}&ma_filter=true")
        assert r_a.status_code == 200
        body_a = r_a.json()
        assert body_a["preset"] == preset
        assert body_a["ma_trend_filter"] is True
        assert "divergences" in body_a["chanlun"]
        assert "pending" in body_a["chanlun"]
        assert body_a["chanlun"]["diagnostics"]["invariants"]["all_passed"] is True

        active["bars"] = series_b
        r_b = client.get(f"/api/trend/analyze/AAPL?interval=1d&cutoff_index=55&preset={preset}&ma_filter=true")
        assert r_b.status_code == 200
        body_b = r_b.json()

        # Byte-identical Chanlun output despite extreme divergence after cutoff_index=55
        assert body_a["chanlun"] == body_b["chanlun"]
        assert body_a["plan"] == body_b["plan"]

    # 3. Pine export respects `preset=strict`
    active["bars"] = series_a
    r_pine = client.get("/api/trend/AAPL/pine?interval=1d&preset=strict")
    assert r_pine.status_code == 200
    pine_body = r_pine.json()
    assert pine_body["preset"] == "strict"
    assert pine_body["pine_version"] == "v6"
    assert "//@version=6" in pine_body["script"]
