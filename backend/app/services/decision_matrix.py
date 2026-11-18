"""Configurable Decision Matrix & Risk-Budgeted Trade Plan Generator.

Maps (Investment Score, Timing Score, Risk Score) -> Signal Level (L1 / L2 / L3)
per PRD V2.1 §3.2.3 & §3.6.3, and builds auditable Trade Plans with R:R >= 2:1
gate verification and ATR-based stop-loss / risk-budget sizing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.db import db
from app.models.schemas import DecisionMatrixConfig, SignalLevel, TradePlan


def get_decision_matrix_config() -> DecisionMatrixConfig:
    saved = db.get_setting("decision_matrix")
    if isinstance(saved, dict):
        try:
            return DecisionMatrixConfig(**saved)
        except Exception:
            pass
    return DecisionMatrixConfig()


def evaluate_decision_matrix(
    investment_score: float,
    timing_score: float,
    risk_score: float,
    cfg: Optional[DecisionMatrixConfig] = None,
) -> Tuple[SignalLevel, str, str, str]:
    """Return (signal_level, decision_label, decision_action, matched_rule)."""
    m = cfg or get_decision_matrix_config()

    # Priority 1: L1 Extreme Risk Exit
    if risk_score > m.extreme_risk_min:
        return (
            "L1",
            "极端风险退出 (Extreme Risk Exit)",
            "立即减仓/退出风险敞口，暂停新增买单",
            f"Risk ({risk_score:.1f}) > {m.extreme_risk_min:g}",
        )

    # Priority 2: L1 Thesis Weakened + High Risk Exit
    if investment_score < m.exit_investment_max and risk_score > m.exit_risk_min:
        return (
            "L1",
            "逻辑弱化+高风险退出 (Risk Exit)",
            "基本面支撑不足且波动回撤风险高，触发风控退出提醒",
            f"Investment ({investment_score:.1f}) < {m.exit_investment_max:g} AND Risk ({risk_score:.1f}) > {m.exit_risk_min:g}",
        )

    # Priority 3: High Investment + High Timing branches
    if investment_score >= m.buy_investment_min and timing_score >= m.buy_timing_min:
        if risk_score <= m.buy_risk_max:
            return (
                "L2",
                "正式交易机会 (Actionable Buy Opportunity)",
                "满足三维共振买入条件，生成风控预算交易计划（待人工确认）",
                f"Investment ≥ {m.buy_investment_min:g} & Timing ≥ {m.buy_timing_min:g} & Risk ≤ {m.buy_risk_max:g}",
            )
        if risk_score <= m.caution_risk_max:
            return (
                "L3",
                "日常观察·附风险提示 (Watchlist w/ Risk Note)",
                "投资质量与时机达标，但风险处于中枢区间，建议折半仓位或等待波动收敛",
                f"Investment ≥ {m.buy_investment_min:g} & Timing ≥ {m.buy_timing_min:g} & {m.buy_risk_max:g} < Risk ≤ {m.caution_risk_max:g}",
            )
        return (
            "L3",
            "日常观察·附风险警告 (Watchlist w/ Risk Warning)",
            "风险偏高，需减仓或使用期权/基准对冲，暂不追高",
            f"Investment ≥ {m.buy_investment_min:g} & Timing ≥ {m.buy_timing_min:g} & Risk > {m.caution_risk_max:g}",
        )

    # Priority 4: High Investment, Waiting for Timing
    if investment_score >= m.buy_investment_min and timing_score < m.buy_timing_min and risk_score <= m.buy_risk_max:
        return (
            "L3",
            "优质标的·等待时机 (Quality Hold / Await Setup)",
            "基本面优秀且风险可控，纳入核心观察池等待均线/动量右侧确认",
            f"Investment ≥ {m.buy_investment_min:g} & Timing < {m.buy_timing_min:g} & Risk ≤ {m.buy_risk_max:g}",
        )

    # Priority 5: Moderate Investment, Strong Timing, Low Risk
    if m.potential_investment_min <= investment_score < m.buy_investment_min and timing_score >= m.buy_timing_min and risk_score <= m.buy_risk_max:
        return (
            "L3",
            "波段潜力观察 (Tactical Momentum Watch)",
            "技术右侧趋势明确但基本面评分中等，仅适合波段观察",
            f"{m.potential_investment_min:g} ≤ Investment < {m.buy_investment_min:g} & Timing ≥ {m.buy_timing_min:g} & Risk ≤ {m.buy_risk_max:g}",
        )

    return (
        "L3",
        "日常跟踪观察 (Routine Watchlist)",
        "三维条件未形成极值共振，维持常规日度跟踪",
        "Default neutral regime",
    )


def build_trade_plan(
    symbol: str,
    currency: str,
    current_price: float,
    technicals: Dict[str, Any],
    investment_score: float,
    timing_score: float,
    risk_score: float,
    signal_level: SignalLevel,
    cfg: Optional[DecisionMatrixConfig] = None,
) -> TradePlan:
    """Generate a deterministic, risk-budgeted Trade Plan per PRD V2.1 §3.6.3."""
    m = cfg or get_decision_matrix_config()
    atr = float(technicals.get("atr_14") or current_price * 0.025)
    ma20 = technicals.get("ma20")
    support_20d = float(technicals.get("support_20d") or (current_price - 2.0 * atr))

    # Suggested entry: slight pullback toward MA20 if extended, else current close
    if ma20 and current_price > ma20 * 1.04:
        entry_price = round((current_price + float(ma20)) / 2.0, 2)
        entry_cond = f"回踩确认 20 日均线支撑区 ({entry_price:.2f} 附近缩量企稳) 且日线收盘不破 MA20 ({float(ma20):.2f})"
    else:
        entry_price = round(current_price, 2)
        entry_cond = f"现价区间 ({entry_price:.2f}) 站稳 MA20 且 5 日量比 ≥ 1.0 时分批建仓"

    # Stop loss: tighter of (entry - 2 * ATR) and (20D support * 0.99), bounded between 3% and 12%
    raw_atr_stop = entry_price - 2.0 * atr
    candidate_stop = min(raw_atr_stop, support_20d * 0.995)
    min_stop = entry_price * 0.88
    max_stop = entry_price * 0.97
    stop_loss = round(max(min_stop, min(max_stop, candidate_stop)), 2)
    risk_per_share = max(0.01, entry_price - stop_loss)
    stop_pct = risk_per_share / entry_price

    # Multi-tier take-profit targets anchored on R multiples (1.5R, 2.5R, 3.5R) so weighted R:R >= 2.2:1
    tp1 = round(entry_price + 1.6 * risk_per_share, 2)
    tp2 = round(entry_price + 2.4 * risk_per_share, 2)
    tp3 = round(entry_price + 3.4 * risk_per_share, 2)
    weighted_reward = (0.30 * (tp1 - entry_price)) + (0.40 * (tp2 - entry_price)) + (0.30 * (tp3 - entry_price))
    rr_ratio = round(weighted_reward / risk_per_share, 2)

    # Risk-budget position sizing: account_risk_budget_pct / stop_pct, capped by max_single_position_pct
    raw_pos_pct = m.account_risk_budget_pct / stop_pct if stop_pct > 0 else 0.05
    if signal_level == "L1":
        suggested_pos = 0.0
    elif signal_level == "L3" and risk_score > m.buy_risk_max:
        suggested_pos = round(min(m.max_single_position_pct * 0.5, raw_pos_pct * 0.5), 4)
    else:
        suggested_pos = round(min(m.max_single_position_pct, raw_pos_pct), 4)

    horizon: Any = "long_term" if investment_score >= 80 else ("medium_term" if timing_score >= 65 else "short_term")
    valid_days = 14 if horizon != "short_term" else 5
    valid_until = (datetime.now(timezone.utc) + timedelta(days=valid_days)).strftime("%Y-%m-%d")

    return TradePlan(
        symbol=symbol,
        horizon=horizon,
        entry_condition=entry_cond,
        current_price=round(current_price, 2),
        suggested_entry_price=entry_price,
        stop_loss_price=stop_loss,
        stop_loss_method=f"2.0×ATR14 ({atr:.2f}) 与 20D 低点支撑 ({support_20d:.2f}) 组合风控带 (-{stop_pct * 100:.1f}%)",
        take_profit_targets=[
            {"tier": "T1 (30% 仓位)", "price": tp1, "gain_pct": round((tp1 - entry_price) / entry_price * 100, 2)},
            {"tier": "T2 (40% 仓位)", "price": tp2, "gain_pct": round((tp2 - entry_price) / entry_price * 100, 2)},
            {"tier": "T3 (30% 仓位)", "price": tp3, "gain_pct": round((tp3 - entry_price) / entry_price * 100, 2)},
        ],
        reward_risk_ratio=rr_ratio,
        meets_rr_gate=bool(rr_ratio >= m.min_reward_risk_ratio),
        risk_budget_pct=round(m.account_risk_budget_pct * 100, 2),
        suggested_position_pct=round(suggested_pos * 100, 2),
        max_position_pct=round(m.max_single_position_pct * 100, 2),
        valid_until=valid_until,
        invalidation_conditions=[
            f"日线有效跌破止损位 {stop_loss:.2f} {currency}",
            f"Investment Score 跌破 {m.exit_investment_max:g} 或 Risk Score 升破 {m.exit_risk_min:g}",
            "最新季度财报出现核心营收负增长或自由现金流转负",
        ],
        evidence_refs=[
            f"[SCORE] Investment={investment_score:.1f} | Timing={timing_score:.1f} | Risk={risk_score:.1f}",
            f"[TECH] Close={current_price:.2f}, ATR14={atr:.2f}, RSI14={technicals.get('rsi_14', 50):.1f}",
        ],
        currency=currency,
    )
