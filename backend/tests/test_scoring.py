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
