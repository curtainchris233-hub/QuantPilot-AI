from typing import Dict, Any, List

METHOD = "heuristic_v1"

# Sub-scores that are NOT computed from a real reported fundamental value.
# They are proxies derived from valuation multiples and market cap. The UI must
# label them as heuristic, never as measured ROE / growth / FCF.
HEURISTIC_COMPONENTS = ["quality", "profitability", "growth", "health", "cash_flow"]


class InvestmentScorer:
    """
    Computes an Investment Value Score (0 - 100).

    IMPORTANT — data provenance:
      real   -> pe_ratio, pb_ratio, market_cap (from the quote endpoint)
      proxy  -> quality / profitability / growth / health / cash_flow
                (derived from market cap and valuation buckets, NOT from
                reported income statement or cash-flow statements)

    The numeric score is kept for ranking purposes only. Every consumer must
    read `provenance` and present the score as an experimental heuristic rather
    than as a measured fundamental rating.
    """

    DEFAULT_WEIGHTS = {
        "quality": 0.20,
        "profitability": 0.20,
        "growth": 0.20,
        "health": 0.15,
        "valuation": 0.15,
        "cash_flow": 0.10,
    }

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        quote: Dict[str, Any],
        custom_weights: Dict[str, float] = None,
    ) -> Dict[str, Any]:
        weights = custom_weights or cls.DEFAULT_WEIGHTS

        pe_raw = quote.get("pe_ratio")
        pb_raw = quote.get("pb_ratio")
        cap_raw = quote.get("market_cap")

        pe = float(pe_raw) if pe_raw else 25.0
        pb = float(pb_raw) if pb_raw else 3.0
        mkt_cap = float(cap_raw) if cap_raw else 10e9

        # 1. Quality: market-cap bucket proxy (real input, proxy mapping)
        if mkt_cap > 200e9:
            quality_score = 92.0
        elif mkt_cap > 50e9:
            quality_score = 82.0
        elif mkt_cap > 10e9:
            quality_score = 72.0
        else:
            quality_score = 60.0

        # 2. Profitability: PE bucket proxy
        profitability_score = 80.0
        if pe > 0 and pe < 20:
            profitability_score = 88.0
        elif pe >= 45:
            profitability_score = 68.0

        # 3. Growth: no reported growth data available -> flat neutral proxy.
        #    Previously hard-coded by ticker, which was fabricated, so it is now
        #    explicitly a neutral placeholder.
        growth_score = 60.0

        # 4. Financial health: no balance-sheet data -> neutral proxy
        health_score = 60.0

        # 5. Valuation: real PE based
        if pe <= 0:
            valuation_score = 30.0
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

        # 6. Cash flow: no cash-flow statement -> neutral proxy
        cash_flow_score = 60.0

        sub_scores = {
            "quality": quality_score,
            "profitability": profitability_score,
            "growth": growth_score,
            "health": health_score,
            "valuation": valuation_score,
            "cash_flow": cash_flow_score,
        }

        total_weight = sum(weights.values())
        final_score = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        has_real_valuation = bool(pe_raw) or bool(pb_raw)
        assumptions: List[str] = []
        if not pe_raw:
            assumptions.append("PE 缺失，使用 25 倍中性假设")
        if not pb_raw:
            assumptions.append("PB 缺失，使用 3 倍中性假设")
        if not cap_raw:
            assumptions.append("市值缺失，使用 100 亿美元中性假设")
        assumptions.append("成长性、财务健康度、现金流质量暂无财报数据，按中性 60 分处理")

        trace = {
            "symbol": symbol,
            "method": METHOD,
            "pe_used": round(pe, 2),
            "pb_used": round(pb, 2),
            "market_cap_used": mkt_cap,
            "formula": "Sum(sub_score * weight) / Total_Weight",
            "components": sub_scores,
            "weights": weights,
            "heuristic_components": HEURISTIC_COMPONENTS,
        }

        return {
            "score": round(final_score, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": METHOD,
                "measured_inputs": {
                    "pe_ratio": pe_raw if pe_raw else None,
                    "pb_ratio": pb_raw if pb_raw else None,
                    "market_cap": cap_raw if cap_raw else None,
                },
                "measured_component": "valuation" if has_real_valuation else None,
                "heuristic_components": HEURISTIC_COMPONENTS,
                "assumptions": assumptions,
                "limitations": "成长性、盈利能力、财务健康度、现金流质量未接入财报数据，仅由估值倍数与市值代理，不可作为基本面结论。",
            },
        }
