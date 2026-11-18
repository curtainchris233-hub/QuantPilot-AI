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

def test_market_overview_structure():
    overview = gateway.get_market_overview()
    assert "indices" in overview
    assert "market_regime" in overview
    assert "vix_level" in overview
