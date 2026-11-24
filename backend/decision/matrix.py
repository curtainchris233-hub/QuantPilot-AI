from typing import Dict, Any, Optional
from datetime import datetime, timezone
from runtime_config import get_runtime_config


class DecisionMatrixEngine:
    """
    Evaluates 3D Scores (Investment, Timing, Risk) against a configurable
    threshold matrix and categorizes each symbol into:
      L1 风险提醒  (risk exit / thesis weakened)
      L2 待复核交易计划 (candidate for manual review)
      L3 观察      (watchlist / neutral)

    L2 means "worth a human review", not "buy signal": the investment score is
    built partly from heuristic proxies, so the wording must stay provisional.
    """

    DEFAULT_THRESHOLDS = {
        "l2_min_investment": 75.0,
        "l2_min_timing": 68.0,
        "l2_max_risk": 45.0,
        "l1_max_risk_trigger": 75.0,
        "l1_weak_investment_trigger": 55.0,
        "l1_moderate_risk_trigger": 60.0,
    }

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        scores: Dict[str, Any],
        thresholds: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        if thresholds is not None:
            t = {**cls.DEFAULT_THRESHOLDS, **thresholds}
        else:
            runtime_t = get_runtime_config().get("decision_thresholds", {})
            t = {**cls.DEFAULT_THRESHOLDS, **runtime_t}
        inv = scores.get("investment_score", 50.0)
        tim = scores.get("timing_score", 50.0)
        rsk = scores.get("risk_score", 50.0)

        def payload(level, type_, title, rationale, action, urgency, reasons):
            return {
                "level": level,
                "type": type_,
                "title": title,
                "rationale": rationale,
                "action_required": action,
                "urgency": urgency,
                "thresholds": t,
                "rationale_inputs": reasons,
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

        reasons = {
            "investment_score": inv,
            "timing_score": tim,
            "risk_score": rsk,
        }

        # 1. L1 risk exit
        if rsk >= t["l1_max_risk_trigger"]:
            return payload(
                "L1",
                "RISK_EXIT",
                f"风险提醒 · {symbol}",
                f"风险评分 {rsk:.1f} 高于警戒阈值 {t['l1_max_risk_trigger']:.0f}，规则要求检查减仓或防御性止损。",
                "REVIEW_REDUCE_OR_EXIT",
                "IMMEDIATE",
                reasons,
            )

        if inv < t["l1_weak_investment_trigger"] and rsk >= t["l1_moderate_risk_trigger"]:
            return payload(
                "L1",
                "LOGIC_INVALIDATED",
                f"风险提醒 · {symbol}",
                f"投资评分 {inv:.1f} 低于 {t['l1_weak_investment_trigger']:.0f}，且风险评分 {rsk:.1f} 偏高，原有投资逻辑需要重新评估。",
                "REVIEW_EXIT_DEFENSIVE",
                "NEXT_SESSION",
                reasons,
            )

        # 2. L2 review candidate
        if inv >= t["l2_min_investment"] and tim >= t["l2_min_timing"] and rsk <= t["l2_max_risk"]:
            return payload(
                "L2",
                "REVIEW_CANDIDATE",
                f"待复核交易计划 · {symbol}",
                f"投资评分 {inv:.1f} ≥ {t['l2_min_investment']:.0f}、时机评分 {tim:.1f} ≥ {t['l2_min_timing']:.0f}、风险评分 {rsk:.1f} ≤ {t['l2_max_risk']:.0f}，符合规则触发条件，请人工复核价格、仓位与风险预算。",
                "GENERATE_PLAN",
                "ACTIVE_SETUP",
                reasons,
            )

        # 3. L3 watchlist
        if inv >= t["l2_min_investment"] and tim < t["l2_min_timing"]:
            return payload(
                "L3",
                "WATCHLIST_AWAITING_TIMING",
                f"观察 · {symbol}",
                f"投资评分 {inv:.1f} 达标，但时机评分 {tim:.1f} 仍低于 {t['l2_min_timing']:.0f}，列入观察池等待趋势确认。",
                "WATCH",
                "ROUTINE",
                reasons,
            )

        return payload(
            "L3",
            "DAILY_OBSERVATION",
            f"观察 · {symbol}",
            f"三维评分处于中性区间（投资 {inv:.1f} / 时机 {tim:.1f} / 风险 {rsk:.1f}），本次检查未触发 L1/L2 规则。",
            "HOLD_OR_OBSERVE",
            "LOW",
            reasons,
        )
