from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional
import math


class TradePlanGenerator:
    """
    Generates disciplined trade plans with strict 2:1 minimum risk-reward ratio,
    exact stop-loss levels, multi-stage take-profit targets, and equity risk budgeting.

    The plan is rule-based arithmetic on a real quoted price. It never invents a
    price: if the quote is missing the plan is returned as UNAVAILABLE with the
    missing fields set to None so the UI must block execution.
    """

    STOP_LOSS_PCT = 0.055
    RR_TARGET_1 = 2.0
    RR_TARGET_2 = 3.5
    POSITION_CAP_PCT = 0.15

    @classmethod
    def generate_plan(
        cls,
        symbol: str,
        current_price: Optional[float],
        scores: Dict[str, Any],
        portfolio_equity: Optional[float] = None,
        risk_budget_pct: float = 1.5,
        horizon: str = "SWING",
        price_as_of: Optional[str] = None,
        price_source: Optional[str] = None,
        price_quality: Optional[str] = None,
    ) -> Dict[str, Any]:
        base = {
            "symbol": symbol,
            "rule_disclosure_zh": (
                f"规则口径（固定参数，非 AI/结构推导）：止损 {cls.STOP_LOSS_PCT * 100:.1f}%；"
                f"第一目标 {cls.RR_TARGET_1:.1f}R；第二目标 {cls.RR_TARGET_2:.1f}R；"
                f"单标的仓位上限 {cls.POSITION_CAP_PCT * 100:.0f}% 权益。"
                "价位由当前报价按固定比例计算，不代表该标的的支撑压力结论。"
            ),
            "side": "BUY",
            "horizon": horizon,
            "status": "PENDING",
            "method": "rule_v1",
            "thesis_type": "rule_based",
            "risk_budget_pct": risk_budget_pct,
            "price_as_of": price_as_of,
            "price_source": price_source,
            "price_quality": price_quality,
        }

        if not current_price or current_price <= 0:
            return {
                **base,
                "status": "UNAVAILABLE",
                "reason": "缺少有效报价，无法计算入场价、止损与仓位。",
                "entry_price": None,
                "stop_loss": None,
                "target_1": None,
                "target_2": None,
                "risk_reward_ratio": None,
                "max_risk_dollars": None,
                "suggested_shares": None,
                "estimated_allocation": None,
                "thesis": None,
                "invalidation_condition": None,
                "expiry_date": None,
                "missing_fields": [
                    "entry_price",
                    "stop_loss",
                    "target_1",
                    "target_2",
                    "suggested_shares",
                    "max_risk_dollars",
                ],
            }

        price = float(current_price)

        stop_loss = round(price * (1.0 - cls.STOP_LOSS_PCT), 2)
        risk_amount_per_share = price - stop_loss

        target_1 = round(price + (risk_amount_per_share * cls.RR_TARGET_1), 2)
        target_2 = round(price + (risk_amount_per_share * cls.RR_TARGET_2), 2)
        actual_rr = round((target_1 - price) / (risk_amount_per_share + 1e-9), 2)

        # Position sizing is only possible with a real account equity.
        if not portfolio_equity or portfolio_equity <= 0:
            expiry_str = (datetime.now(timezone.utc) + timedelta(days=28)).strftime("%Y-%m-%d")
            return {
                **base,
                "status": "NO_EQUITY",
                "reason": "账户权益未知，无法按风险预算计算仓位。",
                "entry_price": round(price, 2),
                "stop_loss": stop_loss,
                "target_1": target_1,
                "target_2": target_2,
                "risk_reward_ratio": actual_rr,
                "max_risk_dollars": None,
                "suggested_shares": None,
                "estimated_allocation": None,
                "thesis": None,
                "invalidation_condition": f"日线收盘价跌破止损位 ${stop_loss} 时本计划作废。",
                "expiry_date": expiry_str,
                "missing_fields": ["suggested_shares", "max_risk_dollars", "estimated_allocation"],
            }

        equity = float(portfolio_equity)
        max_risk_dollars = equity * (risk_budget_pct / 100.0)
        suggested_shares = int(max_risk_dollars / (risk_amount_per_share + 1e-9))

        max_position_cap_dollars = equity * cls.POSITION_CAP_PCT
        if suggested_shares * price > max_position_cap_dollars:
            suggested_shares = int(max_position_cap_dollars / price)

        # Never suggest fewer than one share; if one share exceeds the risk
        # budget the plan is simply not executable and must say so.
        if suggested_shares < 1:
            expiry_str = (datetime.now(timezone.utc) + timedelta(days=28)).strftime("%Y-%m-%d")
            return {
                **base,
                "status": "TOO_SMALL",
                "reason": "按当前权益与风险预算，股数不足 1 股，计划不可执行。",
                "entry_price": round(price, 2),
                "stop_loss": stop_loss,
                "target_1": target_1,
                "target_2": target_2,
                "risk_reward_ratio": actual_rr,
                "max_risk_dollars": round(max_risk_dollars, 2),
                "suggested_shares": None,
                "estimated_allocation": None,
                "thesis": None,
                "invalidation_condition": f"日线收盘价跌破止损位 ${stop_loss} 时本计划作废。",
                "expiry_date": expiry_str,
                "missing_fields": ["suggested_shares", "estimated_allocation"],
            }

        total_cost = suggested_shares * price
        expiry_str = (datetime.now(timezone.utc) + timedelta(days=28)).strftime("%Y-%m-%d")

        inv = scores.get("investment_score")
        tim = scores.get("timing_score")
        rsk = scores.get("risk_score")
        thesis = (
            f"规则生成：{symbol} 当前投资评分 {inv}/100、时机评分 {tim}/100、风险评分 {rsk}/100；"
            f"以 {cls.STOP_LOSS_PCT * 100:.1f}% 止损距离测算，第一目标 ${target_1}（盈亏比 1:{actual_rr}）。"
            "该文案由固定规则拼装，非 AI 研报结论。"
        )
        invalidation = (
            f"日线收盘价跌破止损位 ${stop_loss}，或综合评分跌破 L2 阈值，该交易计划立即作废。"
        )

        return {
            **base,
            "entry_price": round(price, 2),
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "risk_reward_ratio": actual_rr,
            "max_risk_dollars": round(max_risk_dollars, 2),
            "suggested_shares": suggested_shares,
            "estimated_allocation": round(total_cost, 2),
            "position_cap_dollars": round(max_position_cap_dollars, 2),
            "thesis": thesis,
            "invalidation_condition": invalidation,
            "expiry_date": expiry_str,
            "missing_fields": [],
        }
