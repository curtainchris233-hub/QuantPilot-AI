"""Regression & acceptance tests for Full-Cloud & Complexity-Reduction Refactor (Phases A & C)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from backtest.metrics import BacktestMetricsCalculator
from data_gateway.gateway import gateway
from data_gateway.openbb_providers import fetch_cboe_bars, fetch_cboe_quote
from data_gateway.symbols import resolve_symbol_identity
from main import app
from models.market import HistoricalBar
from services.service_connections import (
    check_provider_quota,
    delete_service_connection,
    get_decrypted_provider_credentials,
    list_service_connections,
    record_provider_usage,
    save_service_connection,
)
from trading.vault import CredentialVault

client = TestClient(app)


def test_qpr002_strict_intraday_422_and_multi_tf_persistence(monkeypatch):
    monkeypatch.setattr(gateway, "get_trend_bars", lambda *a, **kw: ([], {"unavailable_reason": "无真实 4h 数据"}))
    r_bars = client.get("/api/market/bars/NVDA?interval=4h&period=3mo")
    assert r_bars.status_code == 422
    detail = r_bars.json()["detail"]
    assert detail["code"] == "INTERVAL_UNAVAILABLE"
    assert detail["requested_interval"] == "4h"
    assert detail["actual_interval"] is None

    # Multi-timeframe persistence: 1d and 4h rows for same symbol/date coexist cleanly
    n1 = gateway._upsert_bars_to_db(
        "NVDA",
        [{"date": "2026-12-01", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}],
        source="test_1d",
        interval="1d",
    )
    n2 = gateway._upsert_bars_to_db(
        "NVDA",
        [{"date": "2026-12-01", "open": 101, "high": 103, "low": 100, "close": 102, "volume": 400}],
        source="test_4h",
        interval="4h",
    )
    assert n1 == 1 and n2 == 1
    daily_bars, _ = gateway._load_bars_from_db("NVDA", interval="1d")
    four_h_bars, _ = gateway._load_bars_from_db("NVDA", interval="4h")
    assert any(b["date"] == "2026-12-01" and b["close"] == 104 for b in daily_bars)
    assert any(b["date"] == "2026-12-01" and b["close"] == 102 for b in four_h_bars)


def test_qpr003_win_rate_hidden_below_10_closed_trades():
    curve = [{"date": f"2026-01-{i+1:02d}", "equity": 100000 + i * 500} for i in range(25)]
    few_trades = [
        {"action": "SELL", "pnl": 200.0, "entry_date": "2026-01-01", "exit_date": "2026-01-02"}
        for _ in range(9)
    ]
    m_small = BacktestMetricsCalculator.calculate(curve, few_trades, initial_capital=100000)
    assert m_small["closed_trade_count"] == 9
    assert m_small["win_rate_sample_sufficient"] is False
    assert m_small["win_rate_pct"] is None
    assert m_small["profit_factor"] is None

    enough_trades = [
        {"action": "SELL", "pnl": 200.0 if i < 6 else -100.0, "entry_date": "2026-01-01", "exit_date": "2026-01-02"}
        for i in range(10)
    ]
    m_ok = BacktestMetricsCalculator.calculate(curve, enough_trades, initial_capital=100000)
    assert m_ok["closed_trade_count"] == 10
    assert m_ok["win_rate_sample_sufficient"] is True
    assert m_ok["win_rate_pct"] == 60.0
    assert m_ok["profit_factor"] == 3.0


def test_qpr013_cboe_djx_scaled_to_full_djia_points(monkeypatch):
    fake_quote_resp = MagicMock()
    fake_quote_resp.status_code = 200
    fake_quote_resp.json.return_value = {
        "data": {
            "name": "Dow Jones Industrial Average",
            "current_price": 507.61,
            "prev_day_close": 511.73,
            "open": 512.0,
            "high": 513.0,
            "low": 506.0,
            "price_change": -4.12,
            "price_change_percent": -0.81,
            "52_week_high": 544.35,
            "52_week_low": 446.67,
            "last_trade_time": "2026-12-04 16:00:00",
        }
    }
    monkeypatch.setattr("data_gateway.openbb_providers.requests.get", lambda *a, **kw: fake_quote_resp)
    ident = resolve_symbol_identity("^DJI")
    q = fetch_cboe_quote(ident)
    assert q["price"] == pytest.approx(50761.0, rel=1e-4)
    assert q["previous_close"] == pytest.approx(51173.0, rel=1e-4)
    assert q["fifty_two_week_high"] == pytest.approx(54435.0, rel=1e-4)

    fake_bars_resp = MagicMock()
    fake_bars_resp.status_code = 200
    fake_bars_resp.json.return_value = {
        "data": [{"date": "2026-12-04", "open": 512.0, "high": 513.0, "low": 506.0, "close": 507.61, "volume": 1000}]
    }
    monkeypatch.setattr("data_gateway.openbb_providers.requests.get", lambda *a, **kw: fake_bars_resp)
    bar_res = fetch_cboe_bars(ident)
    assert bar_res.bars[0]["close"] == pytest.approx(50761.0, rel=1e-4)


def test_c02_aesgcm_service_connection_vault_ssrf_and_quota():
    vault = CredentialVault()
    ct = vault.encrypt_aesgcm_dict({"api_key": "td_secret_12345678"})
    assert ct.startswith("aesgcm:v1:")
    assert "td_secret_12345678" not in ct
    assert vault.decrypt_dict(ct) == {"api_key": "td_secret_12345678"}

    saved = save_service_connection("twelvedata", api_key="td_live_test_99887766", config={"plan": "free"})
    assert saved["configured"] is True
    assert "td_live_test_99887766" not in str(saved)
    assert saved["masked_hint"] and saved["masked_hint"].endswith("7766")
    assert get_decrypted_provider_credentials("twelvedata").get("api_key") == "td_live_test_99887766"

    # SSRF guard rejects localhost/metadata base_url
    with pytest.raises(Exception):
        save_service_connection("llm", api_key="sk-test", config={"base_url": "http://169.254.169.254/latest"})

    # Quota circuit breaker transitions 70% / 85% / 95% / 100%
    record_provider_usage("twelvedata", 680)
    ok_bg, lvl_85 = check_provider_quota("twelvedata", priority="background")
    assert ok_bg is False and lvl_85 in ("THROTTLE_85", "CRITICAL_95", "STOP_100")

    delete_service_connection("twelvedata")
    listed = list_service_connections()
    assert len(listed["providers"]) == 6
    assert "td_live_test_99887766" not in str(listed)


def test_e08_cron_tick_idempotent_deduplication(monkeypatch):
    import uuid

    monkeypatch.setattr(gateway, "get_bars", lambda *a, **kw: [{"date": "2026-12-04", "close": 100.0}])
    uniq_mode = f"market_tick_{uuid.uuid4().hex[:8]}"
    payload = {"mode": uniq_mode, "cron": "5 21 * * 1-5", "scheduled_time": "2026-12-07T00:05:00Z"}
    r1 = client.post("/api/internal/cron/tick", json=payload)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["deduplicated"] is False

    r2 = client.post("/api/internal/cron/tick", json=payload)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["deduplicated"] is True
    assert d2["job_run_id"] == d1["job_run_id"]


def test_ten_year_period_support_across_gateway_and_backtest():
    """Verify 10y period is accepted by gateway PERIOD_SPECS and backtest MAX_PERIOD."""
    from api.backtest import MAX_PERIOD, build_backtest_research_verdict
    from data_gateway.gateway import PERIOD_SPECS

    assert MAX_PERIOD == "10y"
    assert "10y" in PERIOD_SPECS
    assert PERIOD_SPECS["10y"]["years"] == 10
    assert PERIOD_SPECS["10y"]["yahoo_range"] == "10y"
    assert PERIOD_SPECS["10y"]["tencent_count"] >= 2500

    verdict_5y = build_backtest_research_verdict({"trade_count": 4}, period="5y")
    assert "10 年" in verdict_5y["summary_zh"]
    verdict_10y = build_backtest_research_verdict({"trade_count": 4}, period="10y")
    assert "10 年" in verdict_10y["summary_zh"]
