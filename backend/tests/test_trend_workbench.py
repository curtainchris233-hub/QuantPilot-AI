"""Tests for K-Line Trend Workbench: Chanlun Engine, Anti-Lookahead Replay, Dual-Mode Plan & Delta Monitor."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from database import SessionLocal, ensure_intelligence_tables, ensure_trend_tables
from intelligence.workbench_service import WATCHLIST_ROW_KEY, replace_watchlist
from main import app
from models.setting import AppSetting
from models.trend import TrendAlertEvent, TrendMonitorState
from trend.chanlun import analyze_chanlun
from trend.monitor import WEBHOOK_SETTING_KEY
from trend import service

client = TestClient(app)


def _trading_dates(count: int, start: date = date(2025, 1, 2)) -> List[str]:
    out: List[str] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _make_wave_bars(pivots: List[tuple[int, float]], start_date: date = date(2025, 1, 2)) -> List[Dict[str, Any]]:
    """Interpolate clean OHLCV candles through `(bar_index, price)` waypoints."""
    total = pivots[-1][0] + 1
    dates = _trading_dates(total, start=start_date)
    closes = [0.0] * total
    for (i0, p0), (i1, p1) in zip(pivots[:-1], pivots[1:]):
        span = max(1, i1 - i0)
        for k in range(span + 1):
            closes[i0 + k] = p0 + (p1 - p0) * (k / span)

    bars: List[Dict[str, Any]] = []
    for idx, c in enumerate(closes):
        prev_c = closes[idx - 1] if idx > 0 else c
        o = prev_c + (c - prev_c) * 0.25
        spread = max(0.8, c * 0.012)
        h = max(o, c) + spread * 0.55
        l = min(o, c) - spread * 0.55
        bars.append(
            {
                "time": dates[idx],
                "label": dates[idx],
                "date": dates[idx],
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": 2_000_000.0 + (idx % 7) * 150_000.0,
            }
        )
    return bars


@pytest.fixture(autouse=True)
def _clean_trend_state():
    ensure_intelligence_tables()
    ensure_trend_tables()
    gateway.cache.invalidate_prefix("trend_60m:")
    db = SessionLocal()
    try:
        db.query(TrendMonitorState).delete()
        db.query(TrendAlertEvent).delete()
        db.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).delete()
        db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).delete()
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        db.query(TrendMonitorState).delete()
        db.query(TrendAlertEvent).delete()
        db.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).delete()
        db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).delete()
        db.commit()
    finally:
        db.close()


def test_chanlun_engine_zhongshu_strokes_segments_and_3b_signal():
    # Construct a textbook bullish wave:
    # 0: 80 -> 10: 112 (entry UP) -> 20: 96 (DOWN) -> 30: 110 (UP) -> 40: 98 (DOWN)
    # -> Zhongshu [98, 110] formed!
    # -> 52: 126 (breakout UP above ZG=110) -> 62: 114 (pullback DOWN staying > 110 -> 3B!) -> 72: 132 (UP)
    bars = _make_wave_bars(
        [
            (0, 80.0),
            (10, 112.0),
            (20, 96.0),
            (30, 110.0),
            (40, 98.0),
            (52, 126.0),
            (62, 114.0),
            (72, 132.0),
        ]
    )
    res = analyze_chanlun(bars)
    assert res["insufficient_data"] is False
    assert len(res["fractals"]) >= 6
    assert len(res["strokes"]) >= 6
    assert len(res["segments"]) >= 1
    assert len(res["zhongshu"]) >= 1

    zs = res["zhongshu"][0]
    assert zs["zg"] > zs["zd"]
    assert zs["gg"] >= zs["zg"]
    assert zs["dd"] <= zs["zd"]

    codes = [s["code"] for s in res["signals"]]
    assert "3B" in codes


def test_replay_zero_lookahead_invariant_and_post_outcome_verification(monkeypatch):
    # Base prefix up to bar 64 (right after 3B pullback at bar 62 starts turning up)
    prefix_pivots = [
        (0, 80.0),
        (10, 112.0),
        (20, 96.0),
        (30, 110.0),
        (40, 98.0),
        (52, 125.0),
        (62, 113.0),
    ]
    # Universe A: rallies strongly to 155 after bar 62
    bars_rally = _make_wave_bars([*prefix_pivots, (85, 155.0)])
    # Universe B: crashes violently to 65 after bar 62 (exact same bars[0..62]!)
    bars_crash = _make_wave_bars([*prefix_pivots, (85, 65.0)])
    # Force identical prefix [0..62]
    for i in range(63):
        bars_crash[i] = dict(bars_rally[i])

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": "Test Corp",
            "price": 120.0,
            "currency": "USD",
            "quality_status": QualityStatus.DELAYED,
        },
    )

    active_series = {"bars": bars_rally}
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda sym, interval="1d", period=None, force_refresh=False: (
            list(active_series["bars"]),
            {"source": "mock", "quality_status": QualityStatus.DELAYED, "interval": interval},
        ),
    )

    r_a = client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=62&reveal_outcome=false")
    assert r_a.status_code == 200
    body_a = r_a.json()

    active_series["bars"] = bars_crash
    r_b = client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=62&reveal_outcome=false")
    assert r_b.status_code == 200
    body_b = r_b.json()

    # ZERO-LOOKAHEAD INVARIANT: every Chanlun structure, stage, resonance & plan field at T=62 MUST BE IDENTICAL!
    assert body_a["chanlun"] == body_b["chanlun"]
    assert body_a["primary_stage"] == body_b["primary_stage"]
    assert body_a["plan"] == body_b["plan"]
    assert body_a["replay"]["signal_bookmarks"] == body_b["replay"]["signal_bookmarks"]
    assert all(
        (bookmark["bar_idx"], bookmark["code"]) in {
            (signal["bar_idx"], signal["code"]) for signal in body_a["chanlun"]["signals"]
        }
        for bookmark in body_a["replay"]["signal_bookmarks"]
    )
    assert body_a["replay"]["outcome"] is None
    assert body_a["replay"]["ghost_future_bars"] == []

    # Now reveal outcome on both universes!
    active_series["bars"] = bars_rally
    rev_win = client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=62&reveal_outcome=true").json()
    assert rev_win["replay"]["reveal_outcome"] is True
    assert rev_win["replay"]["outcome"]["status"] in ("HIT_TARGET_1", "HIT_TARGET_2")
    assert len(rev_win["replay"]["ghost_future_bars"]) > 0

    active_series["bars"] = bars_crash
    rev_loss = client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=62&reveal_outcome=true").json()
    assert rev_loss["replay"]["outcome"]["status"] == "HIT_STOP_LOSS"


def test_hourly_replay_keeps_same_session_close_out_of_higher_timeframes(monkeypatch):
    all_days = _make_wave_bars([(0, 80.0), (10, 112.0), (20, 96.0)])
    cutoff_day = all_days[19]["date"]
    hourly = [
        {**bar, "time": f"{bar['date']}T11:30:00", "label": f"{bar['date']} 11:30"}
        for bar in all_days
    ]
    monkeypatch.setattr(gateway, "get_quote", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda symbol, interval, **kwargs: (hourly if interval == "60m" else all_days, {}),
    )
    analyzed_daily_or_coarser = []

    def capture_higher_timeframes(bars, **kwargs):
        if bars and len(bars[-1]["label"]) == 10:
            analyzed_daily_or_coarser.append(bars[-1]["label"])
        return analyze_chanlun(bars, **kwargs)

    monkeypatch.setattr(service, "analyze_chanlun", capture_higher_timeframes)
    result = client.get("/api/trend/analyze/NVDA?interval=60m&cutoff_index=19")
    assert result.status_code == 200
    assert result.json()["replay"]["cutoff_label"] == f"{cutoff_day} 11:30"
    assert analyzed_daily_or_coarser == [all_days[18]["date"]] * 3


def test_dual_mode_bearish_plan_and_ashare_60m_honest_fallback(monkeypatch):
    # Bearish breakdown wave: Zhongshu around [100, 112], then breaks down to 82 and weak bounce to 94 (< ZD=100)
    bear_bars = _make_wave_bars(
        [
            (0, 128.0),
            (10, 98.0),
            (20, 112.0),
            (30, 100.0),
            (40, 111.0),
            (52, 82.0),
            (62, 94.0),
            (70, 86.0),
        ]
    )
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": "贵州茅台",
            "price": 86.0,
            "currency": "CNY",
            "quality_status": QualityStatus.DELAYED,
        },
    )

    def fake_trend_bars(sym, interval="1d", period=None, force_refresh=False):
        if interval == "60m":
            return [], {
                "source": "none",
                "quality_status": QualityStatus.UNAVAILABLE,
                "unavailable_reason": "A 股免费源暂不提供稳定的 60 分钟复权数据",
            }
        return bear_bars, {"source": "mock", "quality_status": QualityStatus.DELAYED, "interval": interval}

    monkeypatch.setattr(gateway, "get_trend_bars", fake_trend_bars)

    # 1. Requesting 60m when intraday bars are unavailable MUST return 422 INTERVAL_UNAVAILABLE (never fake 1d bars: QPR-002)
    res_60m = client.get("/api/trend/analyze/600519.SH?interval=60m&allow_short=false")
    assert res_60m.status_code == 422
    detail_60m = res_60m.json()["detail"]
    assert detail_60m["code"] == "INTERVAL_UNAVAILABLE"
    assert detail_60m["requested_interval"] == "60m"
    assert detail_60m["actual_interval"] is None

    # 1b. On 1d with default allow_short=False, bearish trend avoids buying!
    res_long_only = client.get("/api/trend/analyze/600519.SH?interval=1d&allow_short=false")
    assert res_long_only.status_code == 200
    d_lo = res_long_only.json()
    assert d_lo["effective_interval"] == "1d"
    assert d_lo["plan"]["action"] == "AVOID_OR_REDUCE"
    assert d_lo["plan"]["entry_zone"] is None

    # 2. Enabling allow_short=True generates a structured SHORT_SETUP with stop_loss > entry_zone > target_1
    res_bi = client.get("/api/trend/analyze/600519.SH?interval=1d&allow_short=true")
    assert res_bi.status_code == 200
    plan_bi = res_bi.json()["plan"]
    assert plan_bi["direction"] == "SHORT"
    assert plan_bi["action"] == "SHORT_SETUP"
    assert plan_bi["entry_zone"] is not None
    assert plan_bi["stop_loss"] > plan_bi["entry_zone"][1]
    assert plan_bi["target_1"] < plan_bi["entry_zone"][0]


def test_delta_only_watchlist_alerts_and_webhook_secret_masking(monkeypatch):
    monkeypatch.setattr(
        "security.url_guard._resolve_host_ips",
        lambda host, port: iter(["1.1.1.1"]),
    )
    replace_watchlist(["NVDA"])

    # Configure Feishu webhook and verify URL token masking (INV-07)
    secret_hook = "https://open.feishu.cn/open-apis/bot/v2/hook/secret-token-9988776655"
    r_wh = client.post(
        "/api/settings/webhook",
        json={"provider": "feishu", "url": secret_hook, "enabled": True},
    )
    assert r_wh.status_code == 200
    assert secret_hook not in json.dumps(r_wh.json())
    assert r_wh.json()["webhook"]["enabled"] is True

    r_wh_get = client.get("/api/settings/webhook")
    assert secret_hook not in json.dumps(r_wh_get.json())

    webhook_calls: List[Dict[str, Any]] = []

    class _OkResp:
        status_code = 200

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, json=None, timeout=8.0, **kw: (webhook_calls.append({"url": url, "json": json}) or _OkResp()),
    )

    # Phase 1: Range oscillation inside Zhongshu [98, 110]
    range_bars = _make_wave_bars(
        [
            (0, 82.0),
            (10, 110.0),
            (20, 98.0),
            (30, 109.0),
            (40, 99.0),
            (50, 104.0),
        ]
    )
    current_bars = {"NVDA": range_bars}

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": "NVIDIA",
            "price": current_bars["NVDA"][-1]["close"],
            "currency": "USD",
            "quality_status": QualityStatus.DELAYED,
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda sym, interval="1d", period=None, force_refresh=False: (
            list(current_bars["NVDA"]),
            {"source": "mock", "quality_status": QualityStatus.DELAYED, "interval": interval},
        ),
    )

    # Initial baseline scan -> records state, no fresh 2-bar buy/sell point -> 0 alerts
    s1 = client.post("/api/trend/watchlist/scan", json={"refresh": True}).json()
    assert s1["count"] == 1
    assert s1["new_alerts_count"] == 0

    # Second scan with UNCHANGED K-lines -> MUST emit ZERO alerts ("新变化才提醒")!
    s2 = client.post("/api/trend/watchlist/scan", json={"refresh": True}).json()
    assert s2["new_alerts_count"] == 0
    assert len(webhook_calls) == 0

    # Phase 2: NVDA breaks above Zhongshu ZG (110) to 124!
    breakout_bars = _make_wave_bars(
        [
            (0, 82.0),
            (10, 110.0),
            (20, 98.0),
            (30, 109.0),
            (40, 99.0),
            (52, 124.0),
        ]
    )
    current_bars["NVDA"] = breakout_bars
    s3 = client.post("/api/trend/watchlist/scan", json={"refresh": True}).json()
    assert s3["new_alerts_count"] == 1
    assert s3["unread_alerts_count"] == 1
    assert s3["new_alerts"][0]["change_type"] == "ZHONGSHU_BREAKOUT"
    assert len(webhook_calls) == 1
    assert webhook_calls[0]["url"] == secret_hook

    # Scanning AGAIN at 124 without further structural change -> ZERO duplicate alerts!
    s4 = client.post("/api/trend/watchlist/scan", json={"refresh": True}).json()
    assert s4["new_alerts_count"] == 0
    assert len(webhook_calls) == 1

    # Mark alerts read -> unread_count drops to 0
    r_read = client.post("/api/trend/alerts/mark-read", json={"all": True})
    assert r_read.status_code == 200
    assert r_read.json()["unread_count"] == 0
