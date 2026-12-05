"""Unit tests for unified adapters (`VibeResearchAdapter`, `VibeTradingAdapter`, `UziSkillAdapter`)."""

import math
import pytest

from adapters import (
    AdaptersDetector,
    UziSkillAdapter,
    VibeResearchAdapter,
    VibeTradingAdapter,
)
from trading.brokers.registry import ADAPTER_CLASSES, BROKER_CATALOG


def test_vibe_research_valuation_digestion_zero_sentinel():
    # PE > anchor with positive growth -> log formula
    res = VibeResearchAdapter.calculate_valuation_digestion(pe_ttm=50.0, growth_rate=0.25, anchor_pe=25.0)
    assert res["digestion_years"] == round(math.log(2.0) / math.log(1.25), 2)
    assert res["peg"] == 2.0
    assert res["status"] == "FAIR"

    # 0 < PE <= anchor -> REAL 0.0 digestion years (not None!)
    zero_res = VibeResearchAdapter.calculate_valuation_digestion(pe_ttm=20.0, growth_rate=0.15, anchor_pe=25.0)
    assert zero_res["digestion_years"] == 0.0
    assert zero_res["peg"] == 1.33
    assert zero_res["status"] == "FAIR"

    # Missing or non-positive PE -> UNAVAILABLE, never 99.0 / 999.0
    for bad_pe in (None, 0.0, -15.0, float("nan")):
        unavail = VibeResearchAdapter.calculate_valuation_digestion(pe_ttm=bad_pe, growth_rate=0.20)
        assert unavail["digestion_years"] is None
        assert unavail["peg"] is None
        assert unavail["status"] == "UNAVAILABLE"

    # Premium PE without positive growth -> UNAVAILABLE, never fabricated 0.15 growth or 99.0 years
    no_growth = VibeResearchAdapter.calculate_valuation_digestion(pe_ttm=45.0, growth_rate=None)
    assert no_growth["digestion_years"] is None
    assert no_growth["peg"] is None
    assert no_growth["status"] == "UNAVAILABLE"

    neg_growth = VibeResearchAdapter.calculate_valuation_digestion(pe_ttm=45.0, growth_rate=-0.10)
    assert neg_growth["digestion_years"] is None
    assert neg_growth["peg"] is None
    assert neg_growth["status"] == "UNAVAILABLE"


def test_vibe_trading_adapter_honest_chains_no_vaporware():
    adapter = VibeTradingAdapter()
    chains = adapter.get_fallback_chains()
    assert set(chains.keys()) == {"us_equity", "hk_equity", "a_share"}
    all_providers = {p for chain in chains.values() for p in chain}
    assert {"yahoo_v8", "yfinance", "tencent", "stooq", "local_db"}.issubset(all_providers)
    for vaporware in ("finnhub", "polygon", "akshare", "tushare", "tiingo", "fmp", "alphavantage"):
        assert vaporware not in all_providers

    availability = adapter.get_available_fallback_chains()
    assert set(availability) == set(chains)
    assert all(items == [] for items in availability.values())
    status = adapter.status()
    assert status["fallback_chains_semantics"] == "REGISTERED_ORDER_NOT_LIVE_AVAILABILITY"
    assert "不代表允许请求" in status["authorization_notice_zh"]
    for market, items in status["fallback_chain_status"].items():
        assert [item["provider"] for item in items] == chains[market]
        assert all(item["fallback_allowed"] is False for item in items)
        assert all(item["production_network_allowed"] is False for item in items)

    brokers = adapter.get_brokers()
    registered_ids = set(ADAPTER_CLASSES)
    catalog_ids = {str(item["broker"]) for item in BROKER_CATALOG}
    catalog_by_id = {str(item["broker"]): item for item in BROKER_CATALOG}
    assert registered_ids == catalog_ids
    assert {b["id"] for b in brokers} == registered_ids
    assert all(b["registered"] is True for b in brokers)
    assert all(b["status"] == ("ACTIVE" if b["id"] == "local_paper" else "ADAPTER_READY") for b in brokers)
    for broker in brokers:
        environments = {
            str(env).strip().upper()
            for env in catalog_by_id[broker["id"]]["environments"]
        }
        assert broker["live"] is ("LIVE" in environments)
        assert broker["paper"] is bool(environments & {"PAPER", "TESTNET"})
        assert broker["requires_mandate"] is broker["live"]
    assert len(brokers) == len(ADAPTER_CLASSES) == status["broker_connectors_count"]
    assert any(b["id"] == "local_paper" and b["paper"] is True and b["live"] is False for b in brokers)
    assert all(b["requires_mandate"] is True for b in brokers if b["live"])
    assert not any(b["id"] in {"alpaca", "futu", "tiger"} for b in brokers)
    assert not any(
        b.get("status") == "ADAPTER_READY" or b.get("live") is True
        for b in brokers
        if b["id"] not in registered_ids
    )
    unimplemented = adapter.get_unimplemented_brokers()
    assert {b["id"] for b in unimplemented} == {"alpaca", "futu", "tiger"}
    assert all(b["status"] == "NOT_IMPLEMENTED" and b["live"] is False for b in unimplemented)
    assert all(b["registered"] is False for b in unimplemented)
    assert status["broker_connectors_semantics"] == "REGISTERED_ADAPTERS_ONLY"
    assert status["unimplemented_broker_connectors_count"] == len(unimplemented)
    assert "未实现券商固定标记 NOT_IMPLEMENTED" in status["broker_connectors_notice_zh"]


def test_uzi_skill_consensus_bounds_and_missing_inputs():
    adapter = UziSkillAdapter()

    # Empty / None inputs -> 0.0 modifiers, all schools explicitly unavailable
    empty = adapter.evaluate_consensus(None, None)
    assert empty["investment_modifier"] == 0.0
    assert empty["timing_modifier"] == 0.0
    assert empty["timing_status"] == "unavailable"
    assert len(empty["school_votes"]) == 3
    assert all(v["status"] == "unavailable" and v["stance"] == "unavailable" for v in empty["school_votes"])

    # Strong bullish inputs -> positive bounded modifiers
    bull = adapter.evaluate_consensus(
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
    bear = adapter.evaluate_consensus(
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


def test_adapters_detector_preserves_contract_with_additive_metadata():
    detected = AdaptersDetector.detect_all()
    assert set(detected.keys()) == {"vibe_research", "vibe_trading", "uzi_skill"}
    for info in detected.values():
        assert isinstance(info["available"], bool)
        assert info["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}
        assert info["mode"] in {"upstream_mounted", "standalone_builtin"}
        assert isinstance(info["version"], str) and info["version"]
        assert isinstance(info["capabilities"], list) and len(info["capabilities"]) >= 1
