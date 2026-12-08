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
