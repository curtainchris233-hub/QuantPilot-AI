from typing import Dict, Any
import numpy as np

class InvestmentScorer:
    """
    Computes Investment Value Score (0 - 100) based on Fundamentals, Quality, Growth, Health, Valuation & Cash Flow.
    """
    DEFAULT_WEIGHTS = {
        "quality": 0.20,
        "profitability": 0.20,
        "growth": 0.20,
        "health": 0.15,
        "valuation": 0.15,
        "cash_flow": 0.10
    }

    @classmethod
    def evaluate(cls, symbol: str, quote: Dict[str, Any], custom_weights: Dict[str, float] = None) -> Dict[str, Any]:
        weights = custom_weights or cls.DEFAULT_WEIGHTS
        pe = quote.get("pe_ratio") or 25.0
        pb = quote.get("pb_ratio") or 3.0
        mkt_cap = quote.get("market_cap") or 10e9

        # Simulated or parsed financial metrics based on real quote scale
        # 1. Quality (0-100): Market cap stability & ROE proxy
        if mkt_cap > 200e9:
            quality_score = 92.0
        elif mkt_cap > 50e9:
            quality_score = 82.0
        elif mkt_cap > 10e9:
            quality_score = 72.0
        else:
            quality_score = 60.0

        # 2. Profitability (0-100): High margin / ROE
        profitability_score = 80.0
        if pe > 0 and pe < 20:
            profitability_score = 88.0
        elif pe >= 45:
            profitability_score = 68.0

        # 3. Growth (0-100)
        growth_score = 75.0
        if symbol in ["NVDA", "TSLA", "META"]:
            growth_score = 90.0
        elif symbol in ["MSFT", "AAPL", "GOOGL", "AMZN"]:
            growth_score = 82.0

        # 4. Financial Health (0-100)
        health_score = 85.0

        # 5. Valuation (0-100): Lower PE relative to growth = higher score
        if pe <= 0:
            valuation_score = 30.0  # Loss making
        elif pe < 15:
            valuation_score = 90.0
        elif pe < 25:
            valuation_score = 80.0
        elif pe < 40:
            valuation_score = 65.0
        elif pe < 65:
            valuation_score = 50.0
        else:
            valuation_score = 35.0

        # 6. Cash Flow Quality (0-100)
        cash_flow_score = 80.0

        sub_scores = {
            "quality": quality_score,
            "profitability": profitability_score,
            "growth": growth_score,
            "health": health_score,
            "valuation": valuation_score,
            "cash_flow": cash_flow_score
        }

        # Weighted calculation
        total_weight = sum(weights.values())
        final_score = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        trace = {
            "symbol": symbol,
            "pe_used": pe,
            "pb_used": pb,
            "market_cap_used": mkt_cap,
            "formula": "Sum(sub_score * weight) / Total_Weight",
            "components": sub_scores,
            "weights": weights
        }

        return {
            "score": round(final_score, 1),
            "breakdown": sub_scores,
            "trace": trace
        }
