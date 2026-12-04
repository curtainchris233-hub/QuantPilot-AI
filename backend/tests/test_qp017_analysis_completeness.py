"""QP-017: incomplete financial inputs must be disclosed and cannot improve formal rank."""

from __future__ import annotations

from api import screener


def _score_payload(symbol: str, *, complete: bool, composite: float):
    measured = {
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
    if not complete:
        measured = {k: measured[k] for k in ("gross_margin", "roe", "pe_ttm", "fcf_to_revenue")}
    return {
        "symbol": symbol,
        "investment_score": 60.0,
        "timing_score": 55.0,
        "risk_score": 45.0,
        "composite_score": composite,
        "fundamentals_summary": {"market_cap": 1e12, "pe_ttm": 25.0, "pb": 4.0},
        "data_quality": {
            "inputs_complete": complete,
            "score_status": "OK" if complete else "PARTIAL_INPUTS",
        },
        "provenance": {
            "investment": {
                "method": "measured_v2",
                "status": "OK" if complete else "PARTIAL",
                "measured_inputs": measured,
            },
            "risk": {
                "method": "measured_v2",
                "status": "OK" if complete else "PARTIAL",
                "measured_inputs": {"pe_ratio": 25.0, "vix": 17.0},
            },
        },
    }


def test_incomplete_financials_are_disclosed_and_rank_after_complete_rows(monkeypatch):
    monkeypatch.setattr(
        screener,
        "_resolve_target_universe",
        lambda _filters: (["AAPL", "MSFT"], "CUSTOM", "测试池"),
    )
    monkeypatch.setattr(screener.gateway, "get_market_overview", lambda: {})
    monkeypatch.setattr(
        screener.gateway,
        "get_quote",
        lambda symbol, *a, **k: {
            "price": 100.0,
            "quality_status": "OK",
            "name": symbol,
            "market_cap": 1e12,
            "pe_ratio": 25.0,
            "pb_ratio": 4.0,
        },
    )
    monkeypatch.setattr(
        screener.gateway,
        "get_bars_with_provenance",
        lambda *a, **k: ([], {}),
    )

    def fake_evaluate(symbol, *a, **k):
        if symbol == "AAPL":
            return _score_payload(symbol, complete=True, composite=20.0)
        return _score_payload(symbol, complete=False, composite=99.0)

    monkeypatch.setattr(screener.ScoreFusionEngine, "evaluate_symbol", fake_evaluate)

    result = screener.scan_stocks(
        {
            "custom_symbols": ["AAPL", "MSFT"],
            "min_investment_score": 0,
            "min_timing_score": 0,
            "max_risk_score": 100,
            "min_composite_score": 0,
            "max_pe": 999,
        }
    )

    assert result["total_scanned"] == 2
    assert result["complete_analysis_count"] == 1
    assert result["partial_analysis_count"] == 1
    assert result["financial_complete_count"] == 1
    assert result["analysis_coverage"]["complete_count"] == 1

    # The incomplete but numerically higher row must not outrank the complete row.
    assert [row["symbol"] for row in result["all_items"]][0] == "AAPL"
    by_symbol = {row["symbol"]: row for row in result["all_items"]}
    assert by_symbol["AAPL"]["financial_coverage_pct"] == 100.0
    assert by_symbol["MSFT"]["financial_coverage_pct"] == 40.0
    assert by_symbol["MSFT"]["formal_rank_eligible"] is False
    assert len(by_symbol["MSFT"]["missing_financial_inputs"]) == 6

    complete_only = screener.scan_stocks(
        {
            "custom_symbols": ["AAPL", "MSFT"],
            "complete_analysis_only": True,
            "min_investment_score": 0,
            "min_timing_score": 0,
            "max_risk_score": 100,
            "min_composite_score": 0,
            "max_pe": 999,
        }
    )
    assert [row["symbol"] for row in complete_only["items"]] == ["AAPL"]
    assert complete_only["excluded"]["incomplete_data"] == 1
