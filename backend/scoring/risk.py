from typing import Dict, Any, List
import numpy as np
import pandas as pd

class RiskScorer:
    """
    Computes Risk Score (0 - 100). Higher score indicates GREATER risk.
    """
    DEFAULT_WEIGHTS = {
        "volatility": 0.25,
        "max_drawdown": 0.25,
        "valuation_risk": 0.20,
        "event_risk": 0.15,
        "systemic_risk": 0.15
    }

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        quote: Dict[str, Any],
        bars: List[Dict[str, Any]],
        market_vix: float = 18.0,
        custom_weights: Dict[str, float] = None
    ) -> Dict[str, Any]:
        weights = custom_weights or cls.DEFAULT_WEIGHTS
        pe = quote.get("pe_ratio") or 25.0

        # 1. Volatility from bars
        ann_vol = 0.25  # default 25%
        max_dd = 0.10   # default 10%
        
        if bars and len(bars) >= 20:
            closes = [b["close"] for b in bars]
            returns = np.diff(closes) / closes[:-1]
            ann_vol = float(np.std(returns) * np.sqrt(252))
            
            # Max Drawdown
            cum = np.maximum.accumulate(closes)
            drawdowns = (cum - closes) / cum
            max_dd = float(np.max(drawdowns))

        # Volatility Risk (0 - 100)
        # 15% vol -> 30 risk, 30% vol -> 60 risk, 50%+ vol -> 90+ risk
        vol_risk = min(98.0, max(15.0, (ann_vol / 0.50) * 100.0))

        # Max Drawdown Risk (0 - 100)
        # 5% dd -> 20 risk, 15% dd -> 60 risk, 30%+ dd -> 90+ risk
        dd_risk = min(98.0, max(15.0, (max_dd / 0.30) * 100.0))

        # Valuation Risk (0 - 100)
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

        # Event Risk (0 - 100): earnings proximity / high beta
        event_risk = 45.0
        if symbol in ["NVDA", "TSLA"]:
            event_risk = 65.0

        # Systemic Risk from VIX (0 - 100)
        # VIX 15 -> 25 risk, VIX 25 -> 70 risk, VIX 35 -> 95 risk
        sys_risk = min(98.0, max(15.0, (market_vix / 35.0) * 100.0))

        sub_scores = {
            "volatility": vol_risk,
            "max_drawdown": dd_risk,
            "valuation_risk": val_risk,
            "event_risk": event_risk,
            "systemic_risk": sys_risk
        }

        total_weight = sum(weights.values())
        final_risk = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        trace = {
            "annualized_volatility": round(ann_vol * 100, 2),
            "max_drawdown_observed": round(max_dd * 100, 2),
            "pe_ratio": pe,
            "vix_benchmark": market_vix,
            "components": sub_scores,
            "weights": weights
        }

        return {
            "score": round(final_risk, 1),
            "breakdown": sub_scores,
            "trace": trace
        }
