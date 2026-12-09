"""PO3 结构位检测：价位必须来自真实 K 线，摆动点不重绘，扫单只报事实。"""

from __future__ import annotations

from datetime import date, timedelta

from services.po3_levels import (
    MIN_BARS,
    _confirmed_pivots,
    compute_po3_levels,
)


def _bars(n: int = 45) -> list[dict]:
    out = []
    start = date(2026, 1, 1)
    for i in range(n):
        day = (start + timedelta(days=i)).isoformat()
        out.append(
            {
                "date": day,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1000.0,
            }
        )
    return out


def _first_index(bars: list[dict], price: float, kind: str) -> int | None:
    for i, bar in enumerate(bars):
        if kind == "high" and bar["high"] == price:
            return i
        if kind == "low" and bar["low"] == price:
            return i
    return None


def test_insufficient_history_fails_closed():
    result = compute_po3_levels("TEST", _bars(MIN_BARS - 1))
    assert result["available"] is False
    assert result["levels"] == []
    assert "不足" in result["reason"]


def test_levels_come_from_real_bars_and_include_pools_and_sweeps():
    bars = _bars(45)
    # 两个等高摆动高点：110.0 与 110.2（差值在 ATR 容差内）
    for idx, high in ((15, 110.0), (25, 110.2)):
        bars[idx]["high"] = high
        bars[idx]["close"] = 104.0
        bars[idx]["open"] = 103.0
        for j in (idx - 2, idx - 1, idx + 1, idx + 2):
            bars[j]["high"] = max(bars[j]["high"], 105.0)
    # 一个摆动低点
    bars[20]["low"] = 90.0
    bars[20]["close"] = 96.0
    bars[20]["open"] = 97.0
    for j in (18, 19, 21, 22):
        bars[j]["low"] = min(bars[j]["low"], 95.0)
    # 上破 110.2 后收回：买侧流动性被扫
    bars[30]["high"] = 111.5
    bars[30]["close"] = 108.0
    bars[30]["open"] = 109.0

    result = compute_po3_levels("TEST", bars)
    assert result["available"] is True
    assert result["bars_used"] == 45
    assert result["disclaimer_zh"]
    assert "不是预测" in result["disclaimer_zh"]

    kinds = {level["kind"] for level in result["levels"]}
    assert {"PREV_DAY_HIGH", "PREV_DAY_LOW", "PREV_DAY_CLOSE", "SWING_HIGH", "SWING_LOW"} <= kinds
    # 等高点应被归成流动性池，并且真实价格在 K 线里存在
    eq = [level for level in result["levels"] if level["kind"] == "EQUAL_HIGHS"]
    if eq:  # 容差随 ATR 变化，存在就检查来源
        highs = {bar["high"] for bar in bars}
        assert any(abs(level["price"] - h) < 0.5 for level in eq for h in highs)

    sweeps = result["recent_sweeps"]
    assert any(item.get("sweep_direction") == "BEARISH" for item in sweeps)
    assert all(item.get("swept_at") for item in sweeps)
    # 所有价位都必须能在真实 K 线里找到来源（收盘价来自 close，其余来自 high/low）
    for level in result["levels"]:
        if level["kind"] == "PREV_DAY_CLOSE":
            assert any(abs(level["price"] - bar["close"]) <= 0.05 for bar in bars), level
            continue
        near_high = any(abs(level["price"] - bar["high"]) <= 0.05 for bar in bars)
        near_low = any(abs(level["price"] - bar["low"]) <= 0.05 for bar in bars)
        assert near_high or near_low, level


def test_confirmed_pivots_do_not_repaint_the_last_bar():
    bars = _bars(40)
    bars[-1]["high"] = 300.0  # 最后一根即使很高，右侧没有确认根，不能算摆动高点
    highs, _lows = _confirmed_pivots(bars, k=2)
    assert all(point["index"] <= len(bars) - 1 - 2 for point in highs)
    assert all(point["index"] != len(bars) - 1 for point in highs)


def test_sweep_detection_labels_bullish_and_bearish_correctly():
    bars = _bars(45)
    # 下方摆动低点 90，随后跌破 90 又收回：卖侧流动性被扫（看多）
    bars[20]["low"] = 90.0
    bars[20]["close"] = 96.0
    for j in (18, 19, 21, 22):
        bars[j]["low"] = min(bars[j]["low"], 95.0)
    bars[32]["low"] = 89.0
    bars[32]["close"] = 95.0
    result = compute_po3_levels("TEST", bars)
    sweeps = result["recent_sweeps"]
    assert any(item.get("sweep_direction") == "BULLISH" for item in sweeps), sweeps


def _hour(day: str, clock: str, o: float, h: float, l: float, c: float) -> dict:
    return {"date": f"{day} {clock}", "open": o, "high": h, "low": l, "close": c, "volume": 100.0}


def test_equity_session_extracts_opening_range_and_prior_high_sweep():
    from services.po3_levels import compute_po3_session

    bars = [
        _hour("2026-12-07", "09:30", 100, 105, 99, 104),
        _hour("2026-12-07", "10:30", 104, 110, 103, 108),
        _hour("2026-12-07", "15:30", 108, 109, 90, 95),
        _hour("2026-12-08", "09:30", 96, 100, 95, 99),
        _hour("2026-12-08", "10:30", 99, 112, 98, 108),  # 上破前日高 110 后收回
    ]
    result = compute_po3_session("TEST", bars, market="us_equity")
    assert result["available"] is True
    assert result["prior_session_high"] == 110.0
    assert result["prior_session_low"] == 90.0
    assert result["opening_range"] == {"high": 100.0, "low": 95.0}
    kinds = {level["kind"] for level in result["levels"]}
    assert {"SESSION_OPEN_HIGH", "SESSION_OPEN_LOW"} <= kinds
    assert any(
        sweep["direction"] == "BEARISH" and sweep["level_kind"] == "PRIOR_SESSION_HIGH"
        for sweep in result["sweeps"]
    )


def test_crypto_session_uses_new_york_time_for_midnight_and_asia_range():
    from services.po3_levels import compute_po3_session

    # 2026-07 为 EDT（UTC-4）：UTC 04:00 = 纽约 00:00；前一日 20:00-24:00 ET = UTC 00:00-04:00
    bars = [
        _hour("2026-06-30", "05:00", 118, 130, 105, 125),
        _hour("2026-06-30", "12:00", 125, 128, 115, 120),
        # 前一日纽约晚间（亚洲区间）
        _hour("2026-07-01", "00:00", 115, 120, 112, 118),
        _hour("2026-07-01", "01:00", 118, 119, 110, 116),
        _hour("2026-07-01", "03:00", 116, 118, 113, 115),
        # 当前纽约交易日：午夜开盘 + 扫前日高
        _hour("2026-07-01", "04:00", 115, 118, 114, 117),
        _hour("2026-07-01", "05:00", 117, 132, 116, 128),
    ]
    result = compute_po3_session("BTC-USDT", bars, market="crypto")
    assert result["available"] is True
    assert result["midnight_open"] == 115.0
    assert result["asia_range"] == {"high": 120.0, "low": 110.0}
    assert result["prior_session_high"] == 130.0
    assert any(sweep["direction"] == "BEARISH" for sweep in result["sweeps"])


def test_intraday_prior_session_overrides_the_last_daily_bar_for_prev_day_levels():
    from services.po3_levels import compute_po3_levels

    bars = _bars(45)
    bars[-1]["high"] = 120.0  # 今日自己的高点，不应冒充"前一交易日高"
    session = {
        "available": True,
        "prior_session_high": 110.0,
        "prior_session_low": 90.0,
        "prior_session_date": bars[-2]["date"],
    }
    result = compute_po3_levels("TEST", bars, session=session)
    pdh = next(level for level in result["levels"] if level["kind"] == "PREV_DAY_HIGH")
    pdl = next(level for level in result["levels"] if level["kind"] == "PREV_DAY_LOW")
    assert pdh["price"] == 110.0
    assert pdl["price"] == 90.0
    assert "前一交易日" in pdh["label_zh"]
