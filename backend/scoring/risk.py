from typing import Dict, Any, List
import numpy as np


class RiskScorer:
    """
    Computes Risk Score (0 - 100). Higher score indicates GREATER risk.

    Real inputs: bars (volatility, drawdown), PE (valuation risk),
    VIX (systemic risk).
    Not available: earnings calendar, so `event_risk` is a neutral constant and
    must be shown as "未接入" rather than as a measured event risk.
    """

    DEFAULT_WEIGHTS = {
        "volatility": 0.25,
        "max_drawdown": 0.25,
        "valuation_risk": 0.20,
        "event_risk": 0.15,
        "systemic_risk": 0.15,
    }

    NEUTRAL_EVENT_RISK = 50.0

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        quote: Dict[str, Any],
        bars: List[Dict[str, Any]],
        market_vix: float = 18.0,
        custom_weights: Dict[str, float] = None,
    ) -> Dict[str, Any]:
        weights = custom_weights or cls.DEFAULT_WEIGHTS
        pe_raw = quote.get("pe_ratio")
        pe = float(pe_raw) if pe_raw else 25.0

        ann_vol = None
        max_dd = None
        if bars and len(bars) >= 20:
            closes = [b["close"] for b in bars]
            returns = np.diff(closes) / np.array(closes[:-1])
            ann_vol = float(np.std(returns) * np.sqrt(252))

            cum = np.maximum.accumulate(closes)
            drawdowns = (np.array(cum) - np.array(closes)) / np.array(cum)
            max_dd = float(np.max(drawdowns))

        vol_available = ann_vol is not None
        dd_available = max_dd is not None

        # Neutral 50 when the input series is missing, and say so afterwards.
        vol_risk = min(98.0, max(15.0, (ann_vol / 0.50) * 100.0)) if vol_available else 50.0
        dd_risk = min(98.0, max(15.0, (max_dd / 0.30) * 100.0)) if dd_available else 50.0

        if pe <= 0:
            val_risk = 85.0
        elif pe > 60:
            val_risk = 85.0
        elif pe > 35:
            val_risk = 65.0
        elif pe > 20:
            val_risk = 45.0
        else:
            val_risk = 25.0

        # Earnings calendar is not integrated.
        event_risk = cls.NEUTRAL_EVENT_RISK

        sys_risk = min(98.0, max(15.0, (market_vix / 35.0) * 100.0))

        sub_scores = {
            "volatility": vol_risk,
            "max_drawdown": dd_risk,
            "valuation_risk": val_risk,
            "event_risk": event_risk,
            "systemic_risk": sys_risk,
        }

        total_weight = sum(weights.values())
        final_risk = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        unavailable = []
        if not vol_available:
            unavailable.append("波动率（历史数据不足 20 根）")
        if not dd_available:
            unavailable.append("最大回撤（历史数据不足 20 根）")
        if not pe_raw:
            unavailable.append("PE 估值风险（PE 缺失，按 25 倍中性处理）")
        unavailable.append("财报事件风险（未接入财报日历，按中性 50 分处理）")

        trace = {
            "annualized_volatility": round(ann_vol * 100, 2) if vol_available else None,
            "max_drawdown_observed": round(max_dd * 100, 2) if dd_available else None,
            "pe_ratio": pe,
            "vix_benchmark": market_vix,
            "components": sub_scores,
            "weights": weights,
        }

        return {
            "score": round(final_risk, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": "rule_v1",
                "measured_inputs": {
                    "bars_count": len(bars) if bars else 0,
                    "pe_ratio": pe_raw,
                    "vix": market_vix,
                },
                "heuristic_components": ["event_risk"],
                "unavailable_inputs": unavailable,
                "limitations": "财报事件风险与行业集中度未接入；波动率与最大回撤基于最近 6 个月日线，样本较短。",
            },
        }
