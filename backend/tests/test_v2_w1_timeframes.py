"""V2.0 W1 / ST-02: 多周期分析必须逐周期独立、只用闭合 K 线、样本不足明确不可用。"""

from datetime import datetime, timedelta

import pytest

from data_gateway.gateway import gateway
from trend import timeframes as tf


def _bars(start: datetime, step: timedelta, count: int, *, rising: bool = True) -> list[dict]:
    out = []
    price = 100.0
    for i in range(count):
        price = price * (1.003 if rising else 0.997)
        out.append(
            {
                "date": (start + step * i).isoformat(),
                "open": round(price * 0.999, 4),
                "high": round(price * 1.01, 4),
                "low": round(price * 0.99, 4),
                "close": round(price, 4),
                "volume": 1_000_000 + i,
                "is_closed": True,
            }
        )
    return out


def _install_bars(monkeypatch, payloads: dict[str, list[dict]]) -> list[dict]:
    calls: list[dict] = []

    def fake_get_historical_bars(symbol, period="1y", interval="1d", force_refresh=False, closed_only=False):
        calls.append(
            {
                "symbol": symbol,
                "period": period,
                "interval": interval,
                "closed_only": closed_only,
            }
        )
        return list(payloads.get(interval, []))

    monkeypatch.setattr(gateway, "get_historical_bars", fake_get_historical_bars)
    return calls


def test_timeframes_are_independent_and_use_closed_bars(monkeypatch):
    calls = _install_bars(
        monkeypatch,
        {
            "1d": _bars(datetime(2026, 1, 2), timedelta(days=1), 140, rising=True),
            "4h": _bars(datetime(2026, 9, 1), timedelta(hours=4), 120, rising=True),
            "1h": _bars(datetime(2026, 10, 1), timedelta(hours=1), 120, rising=False),
        },
    )

    payload = tf.analyze_symbol_timeframes("NVDA")
    by_interval = {item["interval"]: item for item in payload["timeframes"]}

    assert set(by_interval) == {"1d", "4h", "1h"}
    assert by_interval["1d"]["trend"]["state"] == "BULL"
    assert by_interval["4h"]["trend"]["state"] == "BULL"
    assert by_interval["1h"]["trend"]["state"] == "BEAR"
    for item in by_interval.values():
        assert item["available"] is True
        assert item["quality"] == "OK"
        assert item["bars_count"] == 120 or item["bars_count"] == 140
        assert item["last_closed_at"]
        assert item["momentum"]["rsi14"] is not None
        assert item["volatility"]["atr14_pct"] is not None
        assert item["structure"]["label_zh"]
    # 1d 与 1h 的结论不得互相复制（这正是旧页面的缺陷）
    assert by_interval["1d"]["trend"]["label_zh"] != by_interval["1h"]["trend"]["label_zh"]

    by_range = {call["interval"]: call for call in calls}
    assert by_range["1d"]["closed_only"] is True
    assert by_range["4h"]["closed_only"] is True
    assert by_range["1h"]["closed_only"] is True


def test_insufficient_bars_return_unavailable_without_fake_values(monkeypatch):
    _install_bars(
        monkeypatch,
        {
            "1d": _bars(datetime(2026, 1, 2), timedelta(days=1), 140),
            "4h": _bars(datetime(2026, 9, 1), timedelta(hours=4), 120),
            "1h": _bars(datetime(2026, 10, 1), timedelta(hours=1), 20),
        },
    )
    payload = tf.analyze_symbol_timeframes("NVDA")
    one_hour = next(item for item in payload["timeframes"] if item["interval"] == "1h")

    assert one_hour["available"] is False
    assert "样本不足" in one_hour["reason_zh"] or "少于" in one_hour["reason_zh"]
    assert one_hour["bars_count"] == 20
    assert one_hour["close"] is None
    assert one_hour["trend"] == {}
    assert one_hour["momentum"] == {}
    assert one_hour["volatility"] == {}


@pytest.mark.parametrize(
    ("symbol", "reason_keyword"),
    [("0700.HK", "午间休市"), ("600519.SH", "等价于当日一根日线")],
)
def test_hk_and_a_share_4h_are_explicitly_unavailable(monkeypatch, symbol, reason_keyword):
    calls = _install_bars(
        monkeypatch,
        {
            "1d": _bars(datetime(2026, 1, 2), timedelta(days=1), 140),
            "4h": _bars(datetime(2026, 9, 1), timedelta(hours=4), 120),
            "1h": _bars(datetime(2026, 10, 1), timedelta(hours=1), 120),
        },
    )
    payload = tf.analyze_symbol_timeframes(symbol)
    four_hour = next(item for item in payload["timeframes"] if item["interval"] == "4h")

    assert four_hour["available"] is False
    assert reason_keyword in four_hour["reason_zh"]
    assert four_hour["close"] is None
    # 明确不可用的周期不应再去取数
    assert all(call["interval"] != "4h" for call in calls)
