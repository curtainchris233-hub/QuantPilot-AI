"""Investment Value Scorer — `measured_v2`.

Computes the Investment Value Score (0 - 100) from real financial statement and
valuation metrics returned by `gateway.get_fundamentals(symbol)`:
  - quality       (20%): Gross Margin & Operating Margin
  - profitability (20%): Return on Equity (ROE)
  - growth        (20%): Revenue YoY & Earnings YoY (supports either individually — SC-2)
  - health        (15%): Debt-to-Equity & Current Ratio
  - valuation     (15%): Trailing PE & PEG Ratio
  - cash_flow     (10%): Free Cash Flow / Revenue

Strict data-honesty contract (SC-4, H4, H5, INV-03):
- Never substitutes market-cap or PE buckets for missing financial statements.
- Missing metrics fall back explicitly to neutral 50.0, are listed in
  `provenance.unavailable_inputs` and `provenance.assumptions`, and mark the
  corresponding `factor_status` entry as `"partial"` or `"unavailable"`.
- `provenance.heuristic_components` is ALWAYS empty (`[]`) in `measured_v2`.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from scoring.financial_semantics import (
    CORPORATE_FINANCIAL_INPUT_KEYS,
    CORPORATE_FINANCIAL_INPUT_LABELS_ZH,
    NON_CORPORATE_ASSET_CLASSES,
    PE_APPLICABLE,
    PE_MISSING,
    pe_semantics,
)

METHOD = "measured_v2"
NEUTRAL_SCORE = 50.0


def _finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(val))), 2)


def _linear_map(
    val: Optional[float],
    x0: float,
    x1: float,
    y0: float = 15.0,
    y1: float = 95.0,
    default: float = NEUTRAL_SCORE,
) -> float:
    if val is None or x1 == x0:
        return default
    t = (val - x0) / (x1 - x0)
    t = max(0.0, min(1.0, t))
    return _clamp(y0 + t * (y1 - y0))


class InvestmentScorer:
    """Computes Investment Value Score (0 - 100) under `measured_v2`."""

    DEFAULT_WEIGHTS: Dict[str, float] = {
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
        quote: Optional[Dict[str, Any]],
        custom_weights: Optional[Dict[str, float]] = None,
        fundamentals: Optional[Dict[str, Any]] = None,
        uzi_modifier: float = 0.0,
        as_of_utc: Optional[str] = None,
    ) -> Dict[str, Any]:
        weights = {**cls.DEFAULT_WEIGHTS, **(custom_weights or {})}
        q = quote if isinstance(quote, dict) else {}
        f = fundamentals if isinstance(fundamentals, dict) else {}
        f_prov = f.get("provenance") if isinstance(f.get("provenance"), dict) else {}
        block_live_valuation = bool(
            f.get("pit_filtered")
            or f_prov.get("pit_filtered")
            or f.get("as_of_utc")
            or f_prov.get("as_of_utc")
            or (as_of_utc is not None and str(as_of_utc).strip() != "")
        )

        gm = _finite(f.get("gross_margin"))
        om = _finite(f.get("operating_margin"))
        roe = _finite(f.get("roe"))
        rev_g = _finite(f.get("revenue_growth_yoy"))
        earn_g = _finite(f.get("earnings_growth_yoy"))
        net_income = _finite(f.get("net_income"))
        dte = _finite(f.get("debt_to_equity"))
        cr = _finite(f.get("current_ratio"))
        pe_ttm = _finite(f.get("pe_ttm"))
        if pe_ttm is None and not block_live_valuation:
            pe_ttm = _finite(q.get("pe_ratio"))
        pe_meta = pe_semantics(
            pe_ttm,
            net_income=net_income,
            asset_class=f.get("asset_class") or f.get("market") or q.get("market"),
        )
        comparable_pe = pe_meta["pe_ttm_comparable"]
        peg = _finite(f.get("peg_ratio"))
        fcf_rev = _finite(f.get("fcf_to_revenue"))
        pb = _finite(f.get("pb"))
        if pb is None and not block_live_valuation:
            pb = _finite(q.get("pb_ratio"))
        mkt_cap = _finite(f.get("market_cap"))
        if mkt_cap is None and not block_live_valuation:
            mkt_cap = _finite(q.get("market_cap"))

        measured_inputs: Dict[str, Any] = {}
        unavailable_inputs: List[str] = []
        not_applicable_inputs: List[str] = []
        not_applicable_input_keys: List[str] = []
        assumptions: List[str] = []
        factor_status: Dict[str, str] = {}

        def _rec(name: str, val: Optional[float], label: str) -> None:
            if val is not None:
                measured_inputs[name] = round(val, 4)
            else:
                unavailable_inputs.append(f"{name}（{label}缺失）")

        # 1. Quality: Gross Margin & Operating Margin
        _rec("gross_margin", gm, "毛利率")
        _rec("operating_margin", om, "营业利润率")
        if gm is not None and om is not None:
            quality_score = _clamp(
                0.55 * _linear_map(gm, 0.15, 0.65, 25.0, 95.0)
                + 0.45 * _linear_map(om, 0.05, 0.35, 25.0, 95.0)
            )
            factor_status["quality"] = "measured"
        elif gm is not None:
            quality_score = _linear_map(gm, 0.15, 0.65, 25.0, 95.0)
            factor_status["quality"] = "partial"
            assumptions.append("营业利润率缺失，基本面质量仅按毛利率计算")
        elif om is not None:
            quality_score = _linear_map(om, 0.05, 0.35, 25.0, 95.0)
            factor_status["quality"] = "partial"
            assumptions.append("毛利率缺失，基本面质量仅按营业利润率计算")
        else:
            quality_score = NEUTRAL_SCORE
            factor_status["quality"] = "unavailable"
            assumptions.append("毛利率与营业利润率均缺失，基本面质量按中性 50 分处理")

        # 2. Profitability: ROE
        _rec("roe", roe, "净资产收益率")
        if roe is not None:
            profitability_score = _linear_map(roe, 0.03, 0.30, 20.0, 96.0)
            factor_status["profitability"] = "measured"
        else:
            profitability_score = NEUTRAL_SCORE
            factor_status["profitability"] = "unavailable"
            assumptions.append("ROE 缺失，盈利能力按中性 50 分处理")

        # 3. Growth: Revenue YoY & Earnings YoY (SC-2: either metric works standalone)
        _rec("revenue_growth_yoy", rev_g, "营收同比增速")
        _rec("earnings_growth_yoy", earn_g, "利润同比增速")
        if rev_g is not None and earn_g is not None:
            growth_score = _clamp(
                0.60 * _linear_map(rev_g, -0.05, 0.30, 20.0, 96.0)
                + 0.40 * _linear_map(earn_g, -0.10, 0.35, 20.0, 96.0)
            )
            factor_status["growth"] = "measured"
        elif rev_g is not None:
            growth_score = _linear_map(rev_g, -0.05, 0.30, 20.0, 96.0)
            factor_status["growth"] = "partial"
            assumptions.append("利润同比增速缺失，成长能力仅按营收同比计算")
        elif earn_g is not None:
            growth_score = _linear_map(earn_g, -0.10, 0.35, 20.0, 96.0)
            factor_status["growth"] = "partial"
            assumptions.append("营收同比增速缺失，成长能力仅按利润同比计算")
        else:
            growth_score = NEUTRAL_SCORE
            factor_status["growth"] = "unavailable"
            assumptions.append("营收与利润同比增速均缺失，成长能力按中性 50 分处理")

        # 4. Financial Health: Debt/Equity & Current Ratio
        _rec("debt_to_equity", dte, "资产负债比")
        _rec("current_ratio", cr, "流动比率")
        if dte is not None and cr is not None:
            dte_sub = _linear_map(dte, 220.0, 15.0, 20.0, 95.0)
            cr_sub = _linear_map(cr, 0.7, 2.5, 25.0, 92.0)
            health_score = _clamp(0.65 * dte_sub + 0.35 * cr_sub)
            factor_status["health"] = "measured"
        elif dte is not None:
            health_score = _linear_map(dte, 220.0, 15.0, 20.0, 95.0)
            factor_status["health"] = "partial"
            assumptions.append("流动比率缺失，财务健康度仅按资产负债比计算")
        elif cr is not None:
            health_score = _linear_map(cr, 0.7, 2.5, 25.0, 92.0)
            factor_status["health"] = "partial"
            assumptions.append("资产负债比缺失，财务健康度仅按流动比率计算")
        else:
            health_score = NEUTRAL_SCORE
            factor_status["health"] = "unavailable"
            assumptions.append("资产负债比与流动比率均缺失，财务健康度按中性 50 分处理")

        # 5. Valuation: PE(TTM) & PEG
        if pe_meta["pe_ttm_status"] == PE_APPLICABLE:
            _rec("pe_ttm", comparable_pe, "滚动市盈率")
        elif pe_meta["pe_ttm_status"] == PE_MISSING:
            _rec("pe_ttm", None, "滚动市盈率")
        elif pe_meta["pe_ttm_status"] != PE_MISSING:
            not_applicable_inputs.append(f"pe_ttm（{pe_meta['pe_ttm_label_zh']}）")
            not_applicable_input_keys.append("pe_ttm")
        _rec("peg_ratio", peg if peg is not None and peg > 0 else None, "PEG 估值比率")
        if comparable_pe is not None:
            pe_sub = _linear_map(comparable_pe, 55.0, 12.0, 22.0, 92.0)
        else:
            pe_sub = None
        if peg is not None and peg > 0:
            peg_sub = _linear_map(peg, 3.0, 0.8, 25.0, 95.0)
        else:
            peg_sub = None

        if pe_meta["pe_ttm_status"] not in (PE_APPLICABLE, PE_MISSING):
            valuation_score = NEUTRAL_SCORE
            factor_status["valuation"] = "not_applicable"
            assumptions.append(
                f"市盈率{pe_meta['pe_ttm_label_zh']}，不参与估值比较；估值维度权重归零并从总分重分配"
            )
        elif pe_sub is not None and peg_sub is not None:
            valuation_score = _clamp(0.60 * pe_sub + 0.40 * peg_sub)
            factor_status["valuation"] = "measured"
        elif pe_sub is not None:
            valuation_score = pe_sub
            factor_status["valuation"] = "partial"
            assumptions.append("PEG 缺失，估值合理性仅按 PE(TTM) 计算")
        elif peg_sub is not None:
            valuation_score = peg_sub
            factor_status["valuation"] = "partial"
            assumptions.append("PE(TTM) 缺失，估值合理性仅按 PEG 计算")
        else:
            valuation_score = NEUTRAL_SCORE
            factor_status["valuation"] = "unavailable"
            assumptions.append(
                "PE(TTM) 缺失且 PEG 不可用，估值合理性按中性 50 分处理"
                if pe_meta["pe_ttm_status"] != PE_MISSING
                else "PE(TTM) 与 PEG 均缺失，估值合理性按中性 50 分处理"
            )

        # 6. Cash Flow Quality: FCF / Revenue
        _rec("fcf_to_revenue", fcf_rev, "自由现金流/营收")
        if fcf_rev is not None:
            cash_flow_score = _linear_map(fcf_rev, -0.02, 0.25, 20.0, 96.0)
            factor_status["cash_flow"] = "measured"
        else:
            cash_flow_score = NEUTRAL_SCORE
            factor_status["cash_flow"] = "unavailable"
            assumptions.append("自由现金流/营收缺失，现金流质量按中性 50 分处理")

        # Optional supplemental measured fields (never added to unavailable_inputs)
        if pb is not None and pb > 0:
            measured_inputs["pb_ratio"] = round(pb, 4)
            measured_inputs["pb"] = round(pb, 4)
        if mkt_cap is not None and mkt_cap > 0:
            measured_inputs["market_cap"] = mkt_cap

        asset_class = str(f.get("asset_class") or f.get("market") or q.get("market") or "").lower()
        is_crypto = asset_class == "crypto" or (
            "-" in str(symbol or "")
            and str(symbol or "").upper().endswith(("-USDT", "-USDC", "-USD", "-BTC"))
        )
        is_non_corporate = is_crypto or asset_class in NON_CORPORATE_ASSET_CLASSES
        if is_non_corporate:
            na_factors = {k: "not_applicable" for k in cls.DEFAULT_WEIGHTS}
            na_sub = {k: NEUTRAL_SCORE for k in cls.DEFAULT_WEIGHTS}
            na_keys = list(CORPORATE_FINANCIAL_INPUT_KEYS)
            asset_label = "加密现货" if is_crypto else "ETF、指数或基金"
            return {
                "score": NEUTRAL_SCORE,
                "breakdown": na_sub,
                "trace": {
                    "symbol": symbol,
                    "method": METHOD,
                    "base_score": NEUTRAL_SCORE,
                    "uzi_modifier": 0.0,
                    "formula": (
                        "NOT_APPLICABLE_CRYPTO (corporate accounting metrics N/A)"
                        if is_crypto
                        else "NOT_APPLICABLE_ASSET (corporate accounting metrics N/A)"
                    ),
                    "components": na_sub,
                    "factor_status": na_factors,
                    "weights": {k: 0.0 for k in na_sub},
                    "asset_class": asset_class or ("crypto" if is_crypto else "unknown"),
                    **pe_meta,
                    "fundamentals_source": "crypto_spot_profile" if is_crypto else "non_corporate_asset_profile",
                },
                "provenance": {
                    "method": METHOD,
                    "status": "NOT_APPLICABLE_CRYPTO" if is_crypto else "NOT_APPLICABLE_ASSET",
                    "measured_inputs": measured_inputs,
                    "measured_factor_count": 0,
                    "factor_status": na_factors,
                    "heuristic_components": [],
                    "unavailable_inputs": [],
                    "unavailable_input_keys": [],
                    "not_applicable_inputs": [
                        f"{key}（{CORPORATE_FINANCIAL_INPUT_LABELS_ZH[key]}，不适用）" for key in na_keys
                    ],
                    "not_applicable_input_keys": na_keys,
                    "assumptions": [
                        f"{asset_label}资产没有可比的上市公司财报指标（PE/PB/ROE/营收/现金流均标为 N/A）"
                    ],
                    "limitations": (
                        "加密现货不适用股票财报估值模型（PE/PB/ROE），请结合交易时机、波动回撤风险及链上/现货流动性综合判断。"
                        if is_crypto
                        else "该资产不是单一经营公司，本次不套用公司财报估值模型；请结合跟踪标的构成、价格趋势与风险指标判断。"
                    ),
                    **pe_meta,
                },
            }

        sub_scores: Dict[str, float] = {
            "quality": quality_score,
            "profitability": profitability_score,
            "growth": growth_score,
            "health": health_score,
            "valuation": valuation_score,
            "cash_flow": cash_flow_score,
        }

        total_weight = sum(
            weights[k]
            for k in sub_scores
            if factor_status.get(k) != "not_applicable"
        )
        if total_weight <= 0:
            total_weight = 1.0
        base_score = (
            sum(
                sub_scores[k] * weights[k]
                for k in sub_scores
                if factor_status.get(k) != "not_applicable"
            )
            / total_weight
        )

        clamped_mod = max(-5.0, min(5.0, float(uzi_modifier or 0.0)))
        final_score = max(0.0, min(100.0, base_score + clamped_mod))

        measured_count = sum(1 for st in factor_status.values() if st == "measured")
        unavailable_count = sum(1 for st in factor_status.values() if st == "unavailable")
        if unavailable_count == len(factor_status):
            prov_status = "UNAVAILABLE_FUNDAMENTALS"
            limitations = "当前未获取到任何实测财报基本面指标，投资价值 6 项子分均按中性 50 分处理，不构成基本面结论。"
        elif unavailable_inputs:
            prov_status = "PARTIAL"
            limitations = (
                f"投资价值评分基于真实财报指标（{METHOD}），部分缺失子项已按中性 50 分降级并在 unavailable_inputs 显式披露。"
            )
        else:
            prov_status = "OK"
            limitations = "投资价值评分全部 6 个维度均由真实财报与估值指标实测计算（measured_v2）；财报数据可能存在季度披露滞后。"

        trace = {
            "symbol": symbol,
            "method": METHOD,
            "base_score": round(base_score, 2),
            "uzi_modifier": round(clamped_mod, 2),
            "formula": "Clamp(Sum(sub_score * weight) / Total_Weight + uzi_modifier, 0, 100)",
            "components": sub_scores,
            "factor_status": factor_status,
            "weights": {
                k: (0.0 if factor_status.get(k) == "not_applicable" else weights[k])
                for k in sub_scores
            },
            **pe_meta,
            "fundamentals_source": (f.get("provenance") or {}).get("source") if isinstance(f.get("provenance"), dict) else None,
        }

        return {
            "score": round(final_score, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": METHOD,
                "status": prov_status,
                "measured_inputs": measured_inputs,
                "measured_factor_count": measured_count,
                "factor_status": factor_status,
                "heuristic_components": [],
                "unavailable_inputs": unavailable_inputs,
                "unavailable_input_keys": [
                    key for key in CORPORATE_FINANCIAL_INPUT_KEYS
                    if measured_inputs.get(key) is None and key not in not_applicable_input_keys
                ],
                "not_applicable_inputs": not_applicable_inputs,
                "not_applicable_input_keys": not_applicable_input_keys,
                "assumptions": assumptions,
                "limitations": limitations,
                **pe_meta,
            },
        }
