"""QP-018: loss makers, zero profit, missing data and ETFs cannot look like normal PE."""

from __future__ import annotations

from scoring.financial_semantics import (
    PE_APPLICABLE,
    PE_MISSING,
    PE_NOT_APPLICABLE_ASSET,
    PE_NOT_APPLICABLE_LOSS,
    PE_NOT_APPLICABLE_ZERO_PROFIT,
    classify_pe,
    pe_semantics,
)
from scoring.investment import InvestmentScorer
from scoring.risk import RiskScorer


def _bars(count: int = 80) -> list[dict]:
    bars = []
    price = 100.0
    for index in range(count):
        price *= 1.001
        bars.append(
            {
                "date": f"2026-01-{index + 1:02d}" if index < 31 else f"2026-02-{index - 30:02d}",
                "open": price - 0.2,
                "high": price + 0.5,
                "low": price - 0.6,
                "close": price,
                "volume": 100_000 + index,
            }
        )
    return bars


def test_classify_pe_five_required_samples() -> None:
    status, comparable = classify_pe(24.0, net_income=1_000.0, asset_class="equity")
    assert (status, comparable) == (PE_APPLICABLE, 24.0)

    status, comparable = classify_pe(-18.0, net_income=-500.0, asset_class="equity")
    assert (status, comparable) == (PE_NOT_APPLICABLE_LOSS, None)

    status, comparable = classify_pe(0.0, net_income=0.0, asset_class="equity")
    assert (status, comparable) == (PE_NOT_APPLICABLE_ZERO_PROFIT, None)

    status, comparable = classify_pe(None, net_income=None, asset_class="equity")
    assert (status, comparable) == (PE_MISSING, None)

    status, comparable = classify_pe(12.0, net_income=None, asset_class="etf")
    assert (status, comparable) == (PE_NOT_APPLICABLE_ASSET, None)


def test_investment_score_excludes_negative_pe_from_comparison() -> None:
    result = InvestmentScorer.evaluate(
        "LOSS",
        {"pe_ratio": -37.2},
        fundamentals={
            "asset_class": "equity",
            "pe_ttm": -37.2,
            "net_income": -1_200_000_000.0,
            "gross_margin": 0.32,
            "operating_margin": -0.11,
            "roe": -0.18,
            "revenue_growth_yoy": 0.22,
            "debt_to_equity": 35.0,
            "current_ratio": 1.8,
            "fcf_to_revenue": -0.04,
        },
    )
    provenance = result["provenance"]
    assert provenance["pe_ttm_status"] == PE_NOT_APPLICABLE_LOSS
    assert provenance["pe_ttm_label_zh"] == "不适用（亏损）"
    assert provenance["factor_status"]["valuation"] == "not_applicable"
    assert result["trace"]["weights"]["valuation"] == 0.0
    assert "pe_ttm" not in provenance["measured_inputs"]
    assert any("不适用（亏损）" in item for item in provenance["not_applicable_inputs"])


def test_investment_score_keeps_positive_pe_measurable() -> None:
    result = InvestmentScorer.evaluate(
        "PROFIT",
        {},
        fundamentals={
            "asset_class": "equity",
            "pe_ttm": 22.0,
            "net_income": 2_000_000_000.0,
            "peg_ratio": 1.2,
        },
    )
    assert result["provenance"]["pe_ttm_status"] == PE_APPLICABLE
    assert result["provenance"]["measured_inputs"]["pe_ttm"] == 22.0
    assert result["trace"]["weights"]["valuation"] > 0


def test_risk_score_does_not_turn_loss_into_85_point_valuation_risk() -> None:
    result = RiskScorer.evaluate(
        "LOSS",
        {"pe_ratio": -50.0, "market": "us_equity"},
        _bars(),
        market_vix=18.0,
        fundamentals={
            "asset_class": "equity",
            "pe_ttm": -50.0,
            "net_income": -900_000_000.0,
            "next_earnings_days": 30,
        },
    )
    assert result["breakdown"]["valuation_risk"] == RiskScorer.NEUTRAL_RISK
    assert result["trace"]["weights"]["valuation_risk"] == 0.0
    assert result["provenance"]["pe_ratio"] is None
    assert result["provenance"]["measured_inputs"]["pe_ratio_raw"] == -50.0
    assert result["provenance"]["pe_ttm_status"] == PE_NOT_APPLICABLE_LOSS
    assert not any("PE 缺失" in item for item in result["provenance"]["unavailable_inputs"])


def test_pe_semantics_never_returns_a_negative_comparable_value() -> None:
    for pe_value in (-100.0, -1.0, 0.0):
        meta = pe_semantics(pe_value, net_income=None, asset_class="equity")
        assert meta["pe_ttm_applicable"] is False
        assert meta["pe_ttm_comparable"] is None
