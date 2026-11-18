from typing import Dict, Any, Tuple

class DecisionMatrixEngine:
    """
    Evaluates 3D Scores (Investment, Timing, Risk) against configurable threshold matrix
    to categorize into L1 (Risk Exit), L2 (Formal Trade Opportunity), or L3 (Watchlist Alert).
    """

    DEFAULT_THRESHOLDS = {
        "l2_min_investment": 75.0,
        "l2_min_timing": 68.0,
        "l2_max_risk": 45.0,
        "l1_max_risk_trigger": 75.0,
        "l1_weak_investment_trigger": 55.0,
        "l1_moderate_risk_trigger": 60.0
    }

    @classmethod
    def evaluate(cls, symbol: str, scores: Dict[str, Any], thresholds: Dict[str, float] = None) -> Dict[str, Any]:
        t = thresholds or cls.DEFAULT_THRESHOLDS
        inv = scores.get("investment_score", 50.0)
        tim = scores.get("timing_score", 50.0)
        rsk = scores.get("risk_score", 50.0)

        # 1. Check L1 Risk Exit conditions first
        if rsk >= t["l1_max_risk_trigger"]:
            return {
                "level": "L1",
                "type": "RISK_EXIT",
                "title": f"L1 极高风险警报 · {symbol}",
                "rationale": f"标的风险评分 ({rsk:.1f}) 突破警戒阈值 ({t['l1_max_risk_trigger']})，触发强制减仓或防御性止损规则。",
                "action_required": "REDUCE_OR_EXIT",
                "urgency": "IMMEDIATE"
            }

        if inv < t["l1_weak_investment_trigger"] and rsk >= t["l1_moderate_risk_trigger"]:
            return {
                "level": "L1",
                "type": "LOGIC_INVALIDATED",
                "title": f"L1 投资逻辑弱化 · {symbol}",
                "rationale": f"基本面价值评分 ({inv:.1f}) 低于 {t['l1_weak_investment_trigger']} 且风险评分 ({rsk:.1f}) 偏高，原投资论点失效。",
                "action_required": "EXIT_DEFENSIVE",
                "urgency": "NEXT_SESSION"
            }

        # 2. Check L2 Formal Trade Opportunity
        if inv >= t["l2_min_investment"] and tim >= t["l2_min_timing"] and rsk <= t["l2_max_risk"]:
            return {
                "level": "L2",
                "type": "BUY_OPPORTUNITY",
                "title": f"L2 交易机会确认 · {symbol}",
                "rationale": f"价值评分 ({inv:.1f}) 优良、技术时机评分 ({tim:.1f}) 确认突破、风险评分 ({rsk:.1f}) 受控，符合量化入场标准。",
                "action_required": "GENERATE_PLAN",
                "urgency": "ACTIVE_SETUP"
            }

        # 3. L3 Watchlist Alert
        if inv >= t["l2_min_investment"] and tim < t["l2_min_timing"]:
            return {
                "level": "L3",
                "type": "WATCHLIST_AWAITING_TIMING",
                "title": f"L3 价值观察（等待时机）· {symbol}",
                "rationale": f"投资价值 ({inv:.1f}) 符合长线标的，但技术走势处于盘整/回踩阶段 ({tim:.1f})，建议列入重点观察池等待右侧入场信号。",
                "action_required": "WATCH",
                "urgency": "ROUTINE"
            }

        return {
            "level": "L3",
            "type": "DAILY_OBSERVATION",
            "title": f"L3 日常走势观察 · {symbol}",
            "rationale": f"当前三维评分处于中性平衡区 (Inv:{inv:.1f}, Tim:{tim:.1f}, Risk:{rsk:.1f})，无紧急信号。",
            "action_required": "HOLD_OR_OBSERVE",
            "urgency": "LOW"
        }
