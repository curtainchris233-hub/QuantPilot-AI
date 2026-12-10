"""QP-017: analysis completeness must distinguish applicable gaps from N/A inputs."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Iterable

from api import screener
from scoring.financial_semantics import (
    CORPORATE_FINANCIAL_INPUT_KEYS,
    PE_APPLICABLE,
    PE_NOT_APPLICABLE_LOSS,
)
from scoring.fusion import build_score_cache_key
from scoring.investment import InvestmentScorer
from scoring.risk import RiskScorer
from services import score_cache


def _quote(symbol: str) -> Dict[str, Any]:
    return {
        "price": 100.0,
        "quality_status": "OK",
        "name": symbol,
        "market_cap": 1e12,
        "pe_ratio": 25.0,
        "pb_ratio": 4.0,
    }


def _bars() -> list[Dict[str, Any]]:
    start = date(2026, 1, 1)
    return [
        {
            "date": (start + timedelta(days=idx)).isoformat(),
            "open": 90.0 + idx * 0.1,
            "high": 91.0 + idx * 0.1,
            "low": 89.0 + idx * 0.1,
            "close": 90.5 + idx * 0.1,
            "volume": 1_000_000,
        }
        for idx in range(30)
    ]


def _all_financial_inputs() -> Dict[str, float]:
    return {
        "gross_margin": 0.4,
        "operating_margin": 0.2,
        "roe": 0.18,
        "revenue_growth_yoy": 0.12,
        "earnings_growth_yoy": 0.15,
        "debt_to_equity": 40.0,
        "current_ratio": 1.6,
        "pe_ttm": 25.0,
        "peg_ratio": 1.4,
        "fcf_to_revenue": 0.11,
    }


def _score_payload(
    symbol: str,
    *,
    measured: Dict[str, Any] | None = None,
    composite: float = 50.0,
    pe_ttm_status: str = PE_APPLICABLE,
    pe_ttm_label_zh: str = "适用",
    not_applicable: Iterable[str] = (),
    risk_unavailable: Iterable[str] = (),
    risk_not_applicable: Iterable[str] = (),
    asset_class: str = "equity",
    next_earnings_days: int | None = 12,
) -> Dict[str, Any]:
    measured_inputs = dict(_all_financial_inputs() if measured is None else measured)
    not_applicable_keys = list(not_applicable)
    risk_unavailable_keys = list(risk_unavailable)
    risk_na_keys = list(risk_not_applicable)
    risk_complete = not risk_unavailable_keys
    financial_complete = all(
        measured_inputs.get(key) is not None
        for key in CORPORATE_FINANCIAL_INPUT_KEYS
        if key not in set(not_applicable_keys)
    )
    return {
        "symbol": symbol,
        "investment_score": 60.0,
        "timing_score": 55.0,
        "risk_score": 45.0,
        "composite_score": composite,
        "fundamentals_summary": {
            "market_cap": 1e12,
            "pe_ttm": measured_inputs.get("pe_ttm") if pe_ttm_status == PE_APPLICABLE else None,
            "pb": 4.0,
            "pe_ttm_status": pe_ttm_status,
            "pe_ttm_label_zh": pe_ttm_label_zh,
            "next_earnings_days": next_earnings_days,
            "asset_class": asset_class,
        },
        "data_quality": {
            "inputs_complete": financial_complete and risk_complete,
            "score_status": "OK" if (financial_complete and risk_complete) else "PARTIAL_INPUTS",
        },
        "provenance": {
            "investment": {
                "method": "measured_v2",
                "status": "OK" if financial_complete else "PARTIAL",
                "measured_inputs": measured_inputs,
                "pe_ttm_status": pe_ttm_status,
                "pe_ttm_label_zh": pe_ttm_label_zh,
                "not_applicable_input_keys": not_applicable_keys,
                "not_applicable_inputs": [
                    f"{key}（{pe_ttm_label_zh}）" if key == "pe_ttm" else key
                    for key in not_applicable_keys
                ],
            },
            "risk": {
                "method": "measured_v2",
                "status": "OK" if risk_complete else "PARTIAL",
                "measured_inputs": {
                    "pe_ratio": measured_inputs.get("pe_ttm"),
                    "vix": 17.0,
                    "next_earnings_days": next_earnings_days,
                },
                "unavailable_input_keys": risk_unavailable_keys,
                "not_applicable_input_keys": risk_na_keys,
                "heuristic_components": risk_unavailable_keys,
            },
        },
    }


def _patch_market(monkeypatch, symbols: list[str], *, pool_id: str = "CUSTOM"):
    monkeypatch.setattr(
        screener,
        "_resolve_target_universe",
        lambda _filters: (symbols, pool_id, "测试池"),
    )
    monkeypatch.setattr(screener.gateway, "get_market_overview", lambda: {})
    monkeypatch.setattr(
        screener.gateway,
        "get_quote",
        lambda symbol, *a, **k: {
            **_quote(symbol),
            "quality_status": "OK",
        },
    )
    monkeypatch.setattr(
        screener.gateway,
        "get_bars_with_provenance",
        lambda *a, **k: ([], {}),
    )


def _base_filters(*, complete_only: bool = False) -> Dict[str, Any]:
    return {
        "custom_symbols": ["__IGNORED__"],
        "complete_analysis_only": complete_only,
        "min_investment_score": 0,
        "min_timing_score": 0,
        "max_risk_score": 100,
        "min_composite_score": 0,
        "max_pe": 999,
    }


def test_complete_and_partial_rows_are_ranked_and_filtered_from_real_gaps(monkeypatch):
    _patch_market(monkeypatch, ["AAPL", "MSFT"])

    def fake_evaluate(symbol, *a, **k):
        if symbol == "AAPL":
            return _score_payload(symbol, composite=20.0)
        return _score_payload(
            symbol,
            measured={
                key: value
                for key, value in _all_financial_inputs().items()
                if key in {"gross_margin", "roe", "pe_ttm", "fcf_to_revenue"}
            },
            composite=99.0,
        )

    monkeypatch.setattr(screener.ScoreFusionEngine, "evaluate_symbol", fake_evaluate)
    result = screener.scan_stocks(_base_filters())

    assert result["complete_analysis_count"] == 1
    assert result["partial_analysis_count"] == 1
    assert result["financial_complete_count"] == 1
    assert [row["symbol"] for row in result["all_items"]][0] == "AAPL"
    by_symbol = {row["symbol"]: row for row in result["all_items"]}
    assert by_symbol["AAPL"]["analysis_status"] == "COMPLETE"
    assert by_symbol["AAPL"]["financial_coverage_pct"] == 100.0
    assert by_symbol["MSFT"]["analysis_status"] == "PARTIAL"
    assert by_symbol["MSFT"]["financial_inputs_measured"] == 4
    assert by_symbol["MSFT"]["financial_inputs_expected"] == 10
    assert by_symbol["MSFT"]["financial_coverage_pct"] == 40.0
    assert len(by_symbol["MSFT"]["missing_financial_inputs"]) == 6
    assert by_symbol["MSFT"]["formal_rank_eligible"] is False

    complete_only = screener.scan_stocks(_base_filters(complete_only=True))
    assert [row["symbol"] for row in complete_only["items"]] == ["AAPL"]
    assert complete_only["excluded"]["incomplete_data"] == 1


def test_critical_financial_gap_uses_applicable_denominator_and_dynamic_summary(monkeypatch):
    _patch_market(monkeypatch, ["AAPL"])
    measured = _all_financial_inputs()
    measured.pop("gross_margin")
    measured.pop("roe")
    monkeypatch.setattr(
        screener.ScoreFusionEngine,
        "evaluate_symbol",
        lambda symbol, *a, **k: _score_payload(symbol, measured=measured),
    )

    result = screener.scan_stocks(_base_filters())
    row = result["all_items"][0]
    coverage = result["analysis_coverage"]

    assert row["analysis_status"] == "PARTIAL"
    assert row["financial_inputs_measured"] == 8
    assert row["financial_inputs_expected"] == 10
    assert row["financial_coverage_pct"] == 80.0
    assert row["investment_unavailable_inputs"] == ["gross_margin", "roe"]
    assert "毛利率" in row["investment_unavailable_input_labels_zh"]
    assert coverage["investment_gap_counts"] == {"gross_margin": 1, "roe": 1}
    assert coverage["gap_labels_zh"]["gross_margin"] == "毛利率"
    assert coverage["financial_applicable_inputs_total"] == 10
    assert coverage["financial_applicable_inputs_measured"] == 8


def test_risk_only_gap_makes_analysis_partial_while_financials_remain_complete(monkeypatch):
    _patch_market(monkeypatch, ["AAPL"])
    monkeypatch.setattr(
        screener.ScoreFusionEngine,
        "evaluate_symbol",
        lambda symbol, *a, **k: _score_payload(symbol, risk_unavailable={"systemic_risk"}),
    )

    result = screener.scan_stocks(_base_filters())
    row = result["all_items"][0]

    assert row["analysis_status"] == "PARTIAL"
    assert row["financial_coverage_status"] == "COMPLETE"
    assert row["financial_coverage_pct"] == 100.0
    assert row["missing_financial_inputs"] == []
    assert row["risk_unavailable_inputs"] == ["systemic_risk"]
    assert row["risk_unavailable_input_labels_zh"] == ["市场系统性风险（VIX）"]
    assert result["financial_complete_count"] == 1
    assert result["analysis_coverage"]["risk_complete_count"] == 0
    assert result["analysis_coverage"]["risk_gap_counts"] == {"systemic_risk": 1}


def test_loss_pe_is_not_applicable_and_not_counted_as_missing(monkeypatch):
    _patch_market(monkeypatch, ["LOSS"])
    measured = _all_financial_inputs()
    measured.pop("pe_ttm")
    monkeypatch.setattr(
        screener.ScoreFusionEngine,
        "evaluate_symbol",
        lambda symbol, *a, **k: _score_payload(
            symbol,
            measured=measured,
            pe_ttm_status=PE_NOT_APPLICABLE_LOSS,
            pe_ttm_label_zh="不适用（亏损）",
            not_applicable={"pe_ttm"},
            risk_not_applicable={"valuation_risk"},
        ),
    )

    result = screener.scan_stocks(_base_filters())
    row = result["all_items"][0]

    assert row["pe_ttm_status"] == PE_NOT_APPLICABLE_LOSS
    assert row["pe_ttm_label_zh"] == "不适用（亏损）"
    assert row["not_applicable_inputs"] == ["pe_ttm"]
    assert row["missing_financial_inputs"] == []
    assert row["investment_unavailable_inputs"] == []
    assert row["financial_inputs_expected"] == 9
    assert row["financial_inputs_measured"] == 9
    assert row["financial_coverage_pct"] == 100.0
    assert row["analysis_status"] == "COMPLETE"
    assert result["financial_complete_count"] == 1


def test_etf_asset_override_produces_true_na_denominator_not_fake_100(monkeypatch):
    assert (
        screener._resolve_asset_class_override({}, "QQQ", "us_equity", "CUSTOM") == "etf"
    )
    _patch_market(monkeypatch, ["QQQ"], pool_id="US_ETF")
    observed_asset_class: list[str] = []

    def fake_evaluate(symbol, *a, **k):
        observed_asset_class.append(str(k.get("asset_class_override")))
        return _score_payload(
            symbol,
            measured={},
            asset_class="etf",
            not_applicable=set(CORPORATE_FINANCIAL_INPUT_KEYS),
            risk_not_applicable={"valuation_risk", "event_risk"},
            next_earnings_days=None,
        )

    monkeypatch.setattr(screener.ScoreFusionEngine, "evaluate_symbol", fake_evaluate)
    result = screener.scan_stocks({**_base_filters(), "market": "US_ETF"})
    row = result["all_items"][0]

    assert observed_asset_class == ["etf"]
    assert row["asset_class"] == "etf"
    assert row["valuation_applicable"] is False
    assert row["financial_inputs_expected"] == 0
    assert row["financial_inputs_measured"] == 0
    assert row["financial_coverage_pct"] is None
    assert row["financial_coverage_status"] == "NOT_APPLICABLE"
    assert row["missing_financial_inputs"] == []
    assert set(row["not_applicable_inputs"]) == set(CORPORATE_FINANCIAL_INPUT_KEYS)
    assert row["risk_not_applicable_inputs"] == ["valuation_risk", "event_risk"]
    assert result["analysis_coverage"]["financial_na_count"] == 1
    assert result["analysis_coverage"]["financial_complete_count"] == 0


def test_screener_reuses_only_formula_matched_asset_aware_score_cache(monkeypatch):
    _patch_market(monkeypatch, ["AAPL"])
    runtime_weights = (screener.get_runtime_config() or {}).get("scoring_weights") or {}
    cached = _score_payload("AAPL")
    cached["calculation_trace"] = {
        "cache_key": build_score_cache_key("AAPL", runtime_weights),
    }
    score_cache.put_score("AAPL", cached)

    def unexpected_evaluate(*_args, **_kwargs):
        raise AssertionError("a formula- and asset-matched cache entry must avoid recomputation")

    monkeypatch.setattr(
        screener.ScoreFusionEngine,
        "evaluate_symbol",
        unexpected_evaluate,
    )
    result = screener.scan_stocks(_base_filters())
    assert result["all_items"][0]["symbol"] == "AAPL"

    score_cache.clear()
    mismatched = _score_payload("AAPL", asset_class="etf")
    mismatched["calculation_trace"] = {
        "cache_key": build_score_cache_key("AAPL", runtime_weights),
    }
    score_cache.put_score("AAPL", mismatched)
    calls: list[str] = []

    def evaluate_equity(symbol, *args, **kwargs):
        calls.append(symbol)
        payload = _score_payload(symbol, asset_class="equity")
        payload["calculation_trace"] = {
            "cache_key": build_score_cache_key(symbol, runtime_weights),
        }
        return payload

    monkeypatch.setattr(
        screener.ScoreFusionEngine,
        "evaluate_symbol",
        evaluate_equity,
    )
    result = screener.scan_stocks(_base_filters())
    assert calls == ["AAPL"]
    assert result["all_items"][0]["asset_class"] == "equity"


def test_scoring_layers_mark_etf_corporate_inputs_not_applicable():
    investment = InvestmentScorer.evaluate(
        "QQQ",
        _quote("QQQ"),
        fundamentals={
            "asset_class": "etf",
            **_all_financial_inputs(),
            "next_earnings_days": 5,
        },
    )
    risk = RiskScorer.evaluate(
        "QQQ",
        _quote("QQQ"),
        _bars(),
        market_vix=18.0,
        fundamentals={"asset_class": "etf", "next_earnings_days": 5},
    )

    inv_prov = investment["provenance"]
    risk_prov = risk["provenance"]
    assert inv_prov["status"] == "NOT_APPLICABLE_ASSET"
    assert set(inv_prov["not_applicable_input_keys"]) == set(CORPORATE_FINANCIAL_INPUT_KEYS)
    assert inv_prov["unavailable_input_keys"] == []
    assert risk_prov["status"] == "NOT_APPLICABLE_ASSET"
    assert set(risk_prov["not_applicable_input_keys"]) == {"valuation_risk", "event_risk"}
    assert "event_risk" not in risk_prov["unavailable_input_keys"]
