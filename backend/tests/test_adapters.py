"""Legacy scoring arithmetic and local-only provider and broker boundaries."""

import math

from scoring.legacy_rules import calculate_valuation_digestion, evaluate_consensus


def test_local_valuation_digestion_zero_sentinel():
    # PE > anchor with positive growth -> log formula
    res = calculate_valuation_digestion(pe_ttm=50.0, growth_rate=0.25, anchor_pe=25.0)
    assert res["digestion_years"] == round(math.log(2.0) / math.log(1.25), 2)
    assert res["peg"] == 2.0
    assert res["status"] == "FAIR"

    # 0 < PE <= anchor -> REAL 0.0 digestion years (not None!)
    zero_res = calculate_valuation_digestion(pe_ttm=20.0, growth_rate=0.15, anchor_pe=25.0)
    assert zero_res["digestion_years"] == 0.0
    assert zero_res["peg"] == 1.33
    assert zero_res["status"] == "FAIR"

    # Missing or non-positive PE -> UNAVAILABLE, never 99.0 / 999.0
    for bad_pe in (None, 0.0, -15.0, float("nan")):
        unavail = calculate_valuation_digestion(pe_ttm=bad_pe, growth_rate=0.20)
        assert unavail["digestion_years"] is None
        assert unavail["peg"] is None
        assert unavail["status"] == "UNAVAILABLE"

    # Premium PE without positive growth -> UNAVAILABLE, never fabricated 0.15 growth or 99.0 years
    no_growth = calculate_valuation_digestion(pe_ttm=45.0, growth_rate=None)
    assert no_growth["digestion_years"] is None
    assert no_growth["peg"] is None
    assert no_growth["status"] == "UNAVAILABLE"

    neg_growth = calculate_valuation_digestion(pe_ttm=45.0, growth_rate=-0.10)
    assert neg_growth["digestion_years"] is None
    assert neg_growth["peg"] is None
    assert neg_growth["status"] == "UNAVAILABLE"


def test_local_providers_and_brokers_reflect_implemented_capabilities():
    from data_gateway import providers
    from trading.brokers.registry import ADAPTER_CLASSES, BROKER_CATALOG

    chains = providers.MARKET_BAR_PROVIDERS
    for market in ("us_equity", "hk_equity", "a_share"):
        assert {"tencent", "yahoo_v8", "yfinance"} <= set(chains[market])
    assert "stooq" in chains["us_equity"]
    for name in ("yahoo_v8", "yfinance", "tencent", "stooq"):
        assert callable(getattr(providers, f"fetch_{name}_bars"))
    assert all(b["broker"] in ADAPTER_CLASSES for b in BROKER_CATALOG)
    paper = next(b for b in BROKER_CATALOG if b["broker"] == "local_paper")
    assert paper["environments"] == ["PAPER"]
    for broker in BROKER_CATALOG:
        if "LIVE" in broker["environments"]:
            if broker["broker"] == "ibkr":
                assert "gateway_url" in {field["key"] for field in broker["config_fields"]}
            else:
                assert any(field["required"] for field in broker["credential_fields"])


def test_local_consensus_bounds_and_missing_inputs():

    # Empty / None inputs -> 0.0 modifiers, all schools explicitly unavailable
    empty = evaluate_consensus(None, None)
    assert empty["investment_modifier"] == 0.0
    assert empty["timing_modifier"] == 0.0
    assert empty["timing_status"] == "unavailable"
    assert len(empty["school_votes"]) == 3
    assert all(v["status"] == "unavailable" and v["stance"] == "unavailable" for v in empty["school_votes"])

    # Strong bullish inputs -> positive bounded modifiers
    bull = evaluate_consensus(
        {
            "roe": 0.40, "fcf_to_revenue": 0.30, "pe_ttm": 18.0,
            "revenue_growth_yoy": 0.35, "earnings_growth_yoy": 0.45, "peg_ratio": 0.9,
            "gross_margin": 0.65, "operating_margin": 0.35, "debt_to_equity": 25.0, "current_ratio": 2.8,
        },
        {
            "ma20_above_ma60": True, "return_20d": 0.12, "rsi_14": 58.0,
            "volume_ratio_20d": 1.3, "macd_bullish": True,
        },
    )
    assert 0.0 < bull["investment_modifier"] <= 5.0
    assert 0.0 < bull["timing_modifier"] <= 3.0
    assert all(v["status"] == "measured" for v in bull["school_votes"])

    # Strong bearish inputs -> negative bounded modifiers
    bear = evaluate_consensus(
        {
            "roe": -0.05, "fcf_to_revenue": -0.10, "pe_ttm": 110.0,
            "revenue_growth_yoy": -0.20, "earnings_growth_yoy": -0.30, "peg_ratio": 5.0,
            "gross_margin": 0.10, "operating_margin": -0.05, "debt_to_equity": 300.0, "current_ratio": 0.5,
        },
        {
            "ma20_above_ma60": False, "return_20d": -0.12, "rsi_14": 84.0,
            "volume_ratio_20d": 0.7, "macd_bullish": False,
        },
    )
    assert -5.0 <= bear["investment_modifier"] < 0.0
    assert -3.0 <= bear["timing_modifier"] < 0.0


def test_adapter_discovery_cannot_be_reenabled_by_environment(monkeypatch, tmp_path):
    from config import Settings

    for key in ("ADAPTERS_VR_PATH", "ADAPTERS_VT_PATH", "ADAPTERS_UZI_PATH"):
        monkeypatch.setenv(key, str(tmp_path))
    assert not any(key.startswith("ADAPTERS_") for key in Settings(_env_file=None).model_dump())
