import pytest
from fastapi import HTTPException

from api import screener


def test_sync_screener_rejects_large_market_pool_with_actionable_async_error():
    with pytest.raises(HTTPException) as exc_info:
        screener.scan_stocks({"market": "US_CANDIDATE"})

    exc = exc_info.value
    assert exc.status_code == 409
    assert exc.detail["code"] == "ASYNC_SCAN_REQUIRED"
    assert exc.detail["symbol_count"] > screener.SYNC_SCAN_MAX_SYMBOLS
    assert exc.detail["job_type"] == "screener_scan"


def test_sync_screener_still_accepts_core_pool(monkeypatch):
    def fake_execute(filters):
        return {"filters": filters}

    monkeypatch.setattr(screener, "execute_screener_scan", fake_execute)

    result = screener.scan_stocks({"market": "US"})

    assert result["filters"]["market"] == "US"
