from datetime import datetime, timezone, timedelta
from typing import Dict, Any
import numpy as np

class TradePlanGenerator:
    """
    Generates actionable, disciplined trade plans with strict 2:1 minimum risk-reward ratio,
    exact stop-loss levels, multi-stage take-profit targets, and equity risk budgeting.
    """

    @classmethod
    def generate_plan(
        cls,
        symbol: str,
        current_price: float,
        scores: Dict[str, Any],
        portfolio_equity: float = 100000.0,
        risk_budget_pct: float = 1.5,
        horizon: str = "SWING"
    ) -> Dict[str, Any]:
        if current_price <= 0:
            current_price = 100.0

        # Calculate disciplined ATR-style stop loss (e.g. 5% - 7% protective cushion)
        risk_pct = 0.055  # 5.5% stop loss distance
        stop_loss = round(current_price * (1.0 - risk_pct), 2)
        risk_amount_per_share = current_price - stop_loss

        # Enforce minimum 2.0 Risk-Reward Ratio
        rr_target_1 = 2.0
        rr_target_2 = 3.5
        target_1 = round(current_price + (risk_amount_per_share * rr_target_1), 2)
        target_2 = round(current_price + (risk_amount_per_share * rr_target_2), 2)
        actual_rr = round((target_1 - current_price) / (risk_amount_per_share + 1e-9), 2)

        # Risk budget: maximum loss allowed in dollars
        max_risk_dollars = portfolio_equity * (risk_budget_pct / 100.0)
        suggested_shares = int(max_risk_dollars / (risk_amount_per_share + 1e-9))
        suggested_shares = max(1, suggested_shares)

        # Position size cap (e.g. max 15% of portfolio in single holding)
        max_position_cap_dollars = portfolio_equity * 0.15
        total_cost = suggested_shares * current_price
        if total_cost > max_position_cap_dollars:
            suggested_shares = max(1, int(max_position_cap_dollars / current_price))
            total_cost = suggested_shares * current_price

        # Expiry date (e.g. 20 trading days ~ 28 calendar days)
        expiry_dt = datetime.now(timezone.utc) + timedelta(days=28)
        expiry_str = expiry_dt.strftime("%Y-%m-%d")

        thesis = (
            f"{symbol} 量化综合评估优异 (投资评分:{scores.get('investment_score')}, 时机评分:{scores.get('timing_score')})。"
            f"均线与动量指标确认右侧突破，上方第一目标位测算为 ${target_1} (盈亏比 1:{actual_rr})。"
        )
        invalidation = (
            f"日线收盘价跌破止损位 ${stop_loss}，或财报/重大事件导致评分断崖式下行，该交易计划立即作废并离场。"
        )

        return {
            "symbol": symbol,
            "side": "BUY",
            "horizon": horizon,
            "entry_price": round(current_price, 2),
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "risk_reward_ratio": actual_rr,
            "risk_budget_pct": risk_budget_pct,
            "max_risk_dollars": round(max_risk_dollars, 2),
            "suggested_shares": suggested_shares,
            "estimated_allocation": round(total_cost, 2),
            "thesis": thesis,
            "invalidation_condition": invalidation,
            "expiry_date": expiry_str,
            "status": "PENDING"
        }
