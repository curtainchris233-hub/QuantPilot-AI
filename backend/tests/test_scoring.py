import pytest
from scoring.investment import InvestmentScorer
from scoring.timing import TimingScorer
from scoring.risk import RiskScorer
from scoring.fusion import ScoreFusionEngine

def test_investment_scorer():
    mock_quote = {"pe_ratio": 22.0, "pb_ratio": 4.5, "market_cap": 800e9}
    res = InvestmentScorer.evaluate("AAPL", mock_quote)
    assert 0 <= res["score"] <= 100
    assert "quality" in res["breakdown"]
    assert "valuation" in res["breakdown"]

def test_timing_scorer():
    mock_bars = [
        {"close": 100 + i * 0.5, "volume": 1000000 + i * 1000}
        for i in range(30)
    ]
    res = TimingScorer.evaluate("TEST", mock_bars)
    assert 0 <= res["score"] <= 100
    assert "trend" in res["breakdown"]

def test_risk_scorer():
    mock_quote = {"pe_ratio": 25.0}
    mock_bars = [{"close": 100.0, "volume": 500000} for _ in range(25)]
    res = RiskScorer.evaluate("TEST", mock_quote, mock_bars, market_vix=18.0)
    assert 0 <= res["score"] <= 100
    assert "volatility" in res["breakdown"]
    assert res["provenance"]["measured_inputs"]["vix"] == 18.0


def test_risk_scorer_missing_vix_uses_neutral_and_discloses():
    mock_quote = {"pe_ratio": 25.0}
    mock_bars = [{"close": 100.0 + i * 0.2, "volume": 500000} for i in range(25)]
    for missing in (None, 0.0, -5.0):
        res = RiskScorer.evaluate("TEST", mock_quote, mock_bars, market_vix=missing)
        assert res["breakdown"]["systemic_risk"] == RiskScorer.NEUTRAL_SYSTEMIC_RISK
        assert res["provenance"]["measured_inputs"]["vix"] is None
        assert "systemic_risk" in res["provenance"]["heuristic_components"]
        assert any("VIX" in item for item in res["provenance"]["unavailable_inputs"])


def test_fusion_uses_persisted_weights_and_null_vix(monkeypatch):
    from data_gateway.gateway import gateway
    from runtime_config import reset_runtime_config, update_runtime_config

    mock_bars = [
        {"date": f"2026-01-{(i % 28) + 1:02d}", "close": 100.0 + i * 0.6, "volume": 1000000}
        for i in range(30)
    ]
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "name": "Test Corp",
            "price": 120.0,
            "change_percent": 1.2,
            "pe_ratio": 18.0,
            "pb_ratio": 2.5,
            "market_cap": 300e9,
            "quality_status": "REALTIME",
            "source": "mock",
            "updated_at": "2026-11-18T10:00:00Z",
        },
    )
    monkeypatch.setattr(gateway, "get_historical_bars", lambda sym, period="6mo": mock_bars)
    monkeypatch.setattr(
        gateway,
        "get_market_overview",
        lambda: {
            "indices": {"^VIX": {"symbol": "^VIX", "price": 0.0, "quality_status": "UNAVAILABLE"}},
            "market_regime": None,
            "vix_level": None,
            "vix_available": False,
        },
    )

    reset_runtime_config()
    try:
        base_res = ScoreFusionEngine.evaluate_symbol("TEST", save_to_db=False)
        assert base_res["data_quality"]["vix_available"] is False
        assert base_res["data_quality"]["vix_level"] is None
        assert base_res["breakdown"]["risk"]["systemic_risk"] == 50.0

        update_runtime_config(
            {"scoring_weights": {"investment_weight": 0.9, "timing_weight": 0.1, "risk_penalty": 0.0}}
        )
        updated_res = ScoreFusionEngine.evaluate_symbol("TEST", save_to_db=False)
        assert updated_res["calculation_trace"]["composite_weights"]["investment_weight"] == 0.9
        assert updated_res["calculation_trace"]["composite_weights"]["risk_penalty"] == 0.0
        assert updated_res["composite_score"] != base_res["composite_score"]
    finally:
        reset_runtime_config()
