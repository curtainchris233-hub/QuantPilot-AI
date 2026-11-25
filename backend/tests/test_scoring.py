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
        "get_bars_with_provenance",
        lambda sym, period="2y", interval="1d", force_refresh=False: (
            mock_bars,
            {"source": "mock", "quality_status": "EOD"},
        ),
    )
    monkeypatch.setattr(
        gateway,
        "get_fundamentals",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "pe_ttm": 18.0,
            "peg_ratio": 1.1,
            "roe": 0.35,
            "gross_margin": 0.65,
            "operating_margin": 0.32,
            "revenue_growth_yoy": 0.28,
            "earnings_growth_yoy": 0.30,
            "debt_to_equity": 40.0,
            "current_ratio": 2.2,
            "fcf_to_revenue": 0.25,
            "next_earnings_days": 20,
            "provenance": {"source": "mock", "quality_status": "REALTIME"},
        },
    )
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
        assert base_res["provenance"]["investment"]["method"] == "measured_v2"
        assert "consensus" in base_res
        assert "valuation_digestion" in base_res

        update_runtime_config(
            {"scoring_weights": {"investment_weight": 0.9, "timing_weight": 0.1, "risk_penalty": 0.0}}
        )
        updated_res = ScoreFusionEngine.evaluate_symbol("TEST", save_to_db=False)
        assert updated_res["calculation_trace"]["composite_weights"]["investment_weight"] == 0.9
        assert updated_res["calculation_trace"]["composite_weights"]["risk_penalty"] == 0.0
        assert updated_res["composite_score"] != base_res["composite_score"]
    finally:
        reset_runtime_config()


def test_indicators_flat_price_rsi_and_scale_invariance():
    from scoring.indicators import compute_technical_indicators

    # Flat prices -> RSI must be 50.0, never 100.0
    flat_bars = [
        {"date": f"2026-01-{(i % 28) + 1:02d}", "open": 50.0, "high": 50.0, "low": 50.0, "close": 50.0, "volume": 1000.0}
        for i in range(30)
    ]
    flat = compute_technical_indicators(flat_bars)
    assert flat["rsi_14"] == 50.0
    assert flat["max_drawdown_252d"] == 0.0
    assert flat["dist_from_52w_high"] == 0.0

    # Short bars (< 20) -> zero synthetic defaults
    short = compute_technical_indicators(flat_bars[:5])
    assert short["insufficient_data"] is True
    assert short["rsi_14"] is None
    assert short["atr_pct"] is None
    assert short["annual_volatility_60d"] is None
    assert short["volume_ratio_20d"] is None

    # Scale invariance on normalized MACD: $2 vs $2000
    base = [
        {
            "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
            "open": 2.0 * (1.003 ** i),
            "high": 2.02 * (1.003 ** i),
            "low": 1.98 * (1.003 ** i),
            "close": 2.0 * (1.003 ** i),
            "volume": 500_000.0,
        }
        for i in range(70)
    ]
    scaled = [
        {**b, "open": b["open"] * 1000, "high": b["high"] * 1000, "low": b["low"] * 1000, "close": b["close"] * 1000}
        for b in base
    ]
    ind_a = compute_technical_indicators(base)
    ind_b = compute_technical_indicators(scaled)
    assert ind_a["macd_hist_pct"] == pytest.approx(ind_b["macd_hist_pct"], abs=1e-5)
    assert ind_a["macd_bullish"] == ind_b["macd_bullish"]
    tim_a = TimingScorer.evaluate("A", base, indicators=ind_a)
    tim_b = TimingScorer.evaluate("B", scaled, indicators=ind_b)
    assert tim_a["score"] == pytest.approx(tim_b["score"], abs=0.01)


def test_investment_scorer_measured_v2_full_and_missing():
    full_fund = {
        "gross_margin": 0.70, "operating_margin": 0.42, "roe": 0.45,
        "revenue_growth_yoy": 0.35, "earnings_growth_yoy": 0.40,
        "debt_to_equity": 30.0, "current_ratio": 2.6,
        "pe_ttm": 22.0, "peg_ratio": 0.9, "fcf_to_revenue": 0.30,
    }
    full = InvestmentScorer.evaluate("FULL", {}, fundamentals=full_fund)
    assert full["provenance"]["method"] == "measured_v2"
    assert full["provenance"]["heuristic_components"] == []
    assert full["provenance"]["unavailable_inputs"] == []
    assert all(st == "measured" for st in full["provenance"]["factor_status"].values())
    assert full["score"] > 80.0

    # Earnings-only growth works standalone (SC-2)
    earn_only = InvestmentScorer.evaluate("EO", {}, fundamentals={"earnings_growth_yoy": 0.30})
    assert earn_only["provenance"]["factor_status"]["growth"] == "partial"
    assert earn_only["breakdown"]["growth"] > 70.0

    # All missing -> neutral 50.0, every factor unavailable
    empty = InvestmentScorer.evaluate("NONE", {}, fundamentals={})
    assert empty["score"] == 50.0
    assert all(st == "unavailable" for st in empty["provenance"]["factor_status"].values())
    assert len(empty["provenance"]["unavailable_inputs"]) >= 10
