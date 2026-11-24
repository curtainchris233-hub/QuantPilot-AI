import pytest
from data_gateway.quality import assess_data_quality, QualityStatus
from data_gateway.gateway import gateway

def test_assess_data_quality_valid():
    sample = {
        "price": 150.25,
        "updated_at": "2026-11-18T10:00:00Z"
    }
    status = assess_data_quality(sample)
    assert status in [QualityStatus.REALTIME, QualityStatus.DELAYED, QualityStatus.EOD]

def test_assess_data_quality_invalid_price():
    sample = {
        "price": -10.0
    }
    status = assess_data_quality(sample)
    assert status == QualityStatus.UNAVAILABLE

def test_market_overview_structure(monkeypatch):
    def fake_quote(symbol, force_refresh=False):
        return {
            "symbol": symbol,
            "price": 18.5 if symbol == "^VIX" else 500.0,
            "change_percent": 0.5,
            "quality_status": QualityStatus.DELAYED,
            "updated_at": "2026-11-18T10:00:00Z",
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    overview = gateway.get_market_overview()
    assert "indices" in overview
    assert overview["market_regime"] == "NORMAL"
    assert overview["vix_level"] == 18.5
    assert overview["vix_available"] is True


def test_market_overview_missing_vix_returns_none(monkeypatch):
    def fake_quote(symbol, force_refresh=False):
        if symbol == "^VIX":
            return {
                "symbol": "^VIX",
                "price": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
            }
        return {
            "symbol": symbol,
            "price": 500.0,
            "change_percent": 0.2,
            "quality_status": QualityStatus.DELAYED,
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    overview = gateway.get_market_overview()
    assert overview["vix_available"] is False
    assert overview["vix_level"] is None
    assert overview["market_regime"] is None


def test_market_overview_real_vix_regimes(monkeypatch):
    for vix_val, expected in [(28.5, "HIGH_VOLATILITY"), (12.5, "COMPLACENT"), (19.0, "NORMAL")]:
        monkeypatch.setattr(
            gateway,
            "get_quote",
            lambda sym, force_refresh=False, _v=vix_val: {
                "symbol": sym,
                "price": _v if sym == "^VIX" else 400.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.REALTIME,
            },
        )
        overview = gateway.get_market_overview()
        assert overview["vix_available"] is True
        assert overview["vix_level"] == vix_val
        assert overview["market_regime"] == expected
