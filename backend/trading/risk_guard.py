"""Deterministic Hard Risk Guardrail Engine (RiskGuard) for QuantPilot AI Trading.

Every order intent — manual, trend-plan, or automated bot — MUST pass through
`RiskGuard.evaluate()` before any order can be confirmed or dispatched to a venue.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from trading.brokers.base import OrderRequest

LIVE_UNLOCK_PHRASE = "ENABLE LIVE AUTO"

VALID_EXECUTION_MODES = ("READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO")

# Non-overridable safety ceilings preventing misconfiguration
HARD_LIMIT_BOUNDS = {
    "max_risk_per_trade_pct": (0.1, 5.0),
    "max_position_pct": (1.0, 50.0),
    "max_daily_loss_pct": (0.5, 15.0),
    "max_total_drawdown_pct": (2.0, 30.0),
    "max_daily_orders": (1, 100),
}


@dataclass
class RiskCheckItem:
    rule: str
    label: str
    passed: bool
    detail: str
    severity: str = "HARD"  # HARD | INFO

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RiskEvaluationResult:
    allowed: bool
    is_closing_order: bool
    requires_human_confirmation: bool
    auto_trigger_kill_switch: bool = False
    kill_switch_reason: Optional[str] = None
    checks: List[RiskCheckItem] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "is_closing_order": self.is_closing_order,
            "requires_human_confirmation": self.requires_human_confirmation,
            "auto_trigger_kill_switch": self.auto_trigger_kill_switch,
            "kill_switch_reason": self.kill_switch_reason,
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
        }


def parse_whitelist(raw_json: Optional[str]) -> List[str]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, list):
            return [str(s).strip().upper() for s in parsed if str(s).strip()]
    except Exception:
        pass
    return []


class RiskGuard:
    """Stateless deterministic pre-trade risk engine with transparent audit trail."""

    @classmethod
    def evaluate(
        cls,
        *,
        order_req: OrderRequest,
        account_broker: str,
        account_environment: str,
        account_access_mode: str,
        policy: Dict[str, Any],
        current_equity: float,
        existing_symbol_qty: float = 0.0,
        existing_symbol_value: float = 0.0,
        day_start_equity: Optional[float] = None,
        peak_equity: Optional[float] = None,
        today_order_count: int = 0,
        already_confirmed: bool = False,
    ) -> RiskEvaluationResult:
        checks: List[RiskCheckItem] = []
        side = order_req.side.upper()
        env = (account_environment or "PAPER").upper()
        access = (account_access_mode or "READ_ONLY").upper()
        mode = str(policy.get("execution_mode") or "READ_ONLY_PAPER").upper()
        is_live = env == "LIVE"
        is_closing = side == "SELL" and existing_symbol_qty >= max(0.0, order_req.quantity - 1e-9)

        auto_kill = False
        kill_reason: Optional[str] = None

        # 1. Account write permission check
        if access == "READ_ONLY":
            checks.append(
                RiskCheckItem(
                    rule="account_permission",
                    label="账户交易权限",
                    passed=False,
                    detail="该账户当前处于「仅只读同步（READ_ONLY）」权限，系统禁止下发任何委托。",
                )
            )
        else:
            checks.append(
                RiskCheckItem(
                    rule="account_permission",
                    label="账户交易权限",
                    passed=True,
                    detail=f"账户允许交易（{access} · {account_broker}/{env}）。",
                )
            )

        # 2. Three-tier execution safety mode gate
        if is_live and mode == "READ_ONLY_PAPER":
            checks.append(
                RiskCheckItem(
                    rule="execution_mode_gate",
                    label="三档安全模式闸门",
                    passed=False,
                    detail="当前全局模式为「只读 + 模拟/测试网（READ_ONLY_PAPER）」，代码层硬拦截所有 LIVE 实盘下单。",
                )
            )
        elif is_live and mode == "LIVE_AUTO" and not policy.get("live_unlocked_at"):
            checks.append(
                RiskCheckItem(
                    rule="execution_mode_gate",
                    label="三档安全模式闸门",
                    passed=False,
                    detail="实盘全自动模式尚未完成显式短语解锁（live_unlocked_at 为空），拒绝发送 LIVE 实盘委托。",
                )
            )
        else:
            checks.append(
                RiskCheckItem(
                    rule="execution_mode_gate",
                    label="三档安全模式闸门",
                    passed=True,
                    detail=f"当前模式 {mode} 允许路由至 {env} 账户。",
                )
            )

        # 3. Kill-Switch gate (allows closing/flattening risk even when tripped)
        if policy.get("kill_switch_active"):
            if is_closing:
                checks.append(
                    RiskCheckItem(
                        rule="kill_switch",
                        label="全局一键急停（Kill-Switch）",
                        passed=True,
                        severity="INFO",
                        detail="急停状态已激活，但本单属于「卖出平仓降险」，予以放行。",
                    )
                )
            else:
                reason_txt = policy.get("kill_switch_reason") or "人工或风控熔断触发"
                checks.append(
                    RiskCheckItem(
                        rule="kill_switch",
                        label="全局一键急停（Kill-Switch）",
                        passed=False,
                        detail=f"全局 Kill-Switch 处于锁定状态（原因：{reason_txt}），禁止所有新开仓。",
                    )
                )
        else:
            checks.append(
                RiskCheckItem(
                    rule="kill_switch",
                    label="全局一键急停（Kill-Switch）",
                    passed=True,
                    detail="急停开关未触发，正常放行。",
                )
            )

        # 4. Basic order sanity
        ref_px = float(order_req.limit_price or order_req.reference_price or 0.0)
        order_notional = ref_px * float(order_req.quantity)
        if order_req.quantity <= 0 or ref_px <= 0:
            checks.append(
                RiskCheckItem(
                    rule="order_sanity",
                    label="委托价格与数量有效性",
                    passed=False,
                    detail=f"数量 ({order_req.quantity}) 与参考价 ({ref_px}) 必须均为正数。",
                )
            )
        else:
            checks.append(
                RiskCheckItem(
                    rule="order_sanity",
                    label="委托价格与数量有效性",
                    passed=True,
                    detail=f"{side} {order_req.quantity} {order_req.symbol} @ {ref_px:.4f}（名义金额 {order_notional:,.2f}）。",
                )
            )

        # Opening-order specific risk checks
        if not is_closing:
            # 5. Symbol whitelist check
            whitelist = policy.get("symbol_whitelist") or []
            if whitelist and order_req.symbol.upper() not in whitelist:
                checks.append(
                    RiskCheckItem(
                        rule="symbol_whitelist",
                        label="白名单标的校验",
                        passed=False,
                        detail=f"{order_req.symbol} 不在当前允许交易白名单（{', '.join(whitelist[:8])}）内。",
                    )
                )
            else:
                checks.append(
                    RiskCheckItem(
                        rule="symbol_whitelist",
                        label="白名单标的校验",
                        passed=True,
                        detail="白名单校验通过（未限制或已命中白名单）。",
                    )
                )

            # 6. Mandatory stop-loss check
            require_sl = bool(policy.get("require_stop_loss", True))
            sl_px = order_req.stop_loss_price
            if require_sl:
                valid_sl = (
                    sl_px is not None
                    and sl_px > 0
                    and ((side == "BUY" and sl_px < ref_px) or (side == "SELL" and sl_px > ref_px))
                )
                if not valid_sl:
                    checks.append(
                        RiskCheckItem(
                            rule="stop_loss_required",
                            label="强制止损位检查",
                            passed=False,
                            detail=f"策略要求开仓单必须提供有效止损价（做多止损须低于入场价 {ref_px:.4f}）。",
                        )
                    )
                else:
                    checks.append(
                        RiskCheckItem(
                            rule="stop_loss_required",
                            label="强制止损位检查",
                            passed=True,
                            detail=f"止损位已设定于 {sl_px:.4f}（距入场价 {abs(ref_px - sl_px) / max(ref_px, 1e-9) * 100:.2f}%）。",
                        )
                    )

            # 7. Equity-relative sizing & risk budget checks
            max_risk_pct = float(policy.get("max_risk_per_trade_pct", 1.5))
            max_pos_pct = float(policy.get("max_position_pct", 20.0))

            if current_equity <= 0:
                checks.append(
                    RiskCheckItem(
                        rule="account_equity_available",
                        label="账户有效净值",
                        passed=False,
                        detail="当前账户净值未知或 <= 0，无法计算仓位占比与单笔最大亏损。",
                    )
                )
            else:
                # 7a. Single-trade risk budget check (when stop-loss present)
                if sl_px is not None and sl_px > 0 and ref_px > 0:
                    risk_amount = abs(ref_px - sl_px) * float(order_req.quantity)
                    risk_pct = (risk_amount / current_equity) * 100.0
                    if risk_pct > max_risk_pct + 1e-6:
                        checks.append(
                            RiskCheckItem(
                                rule="max_risk_per_trade",
                                label="单笔最大风险敞口",
                                passed=False,
                                detail=f"按止损测算单笔风险 {risk_pct:.2f}%（约 {risk_amount:,.2f}），超过硬上限 {max_risk_pct:.2f}%。",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="max_risk_per_trade",
                                label="单笔最大风险敞口",
                                passed=True,
                                detail=f"单笔风险 {risk_pct:.2f}% <= 上限 {max_risk_pct:.2f}%。",
                            )
                        )

                # 7b. Single-symbol position cap check
                projected_exposure = max(0.0, existing_symbol_value) + order_notional
                pos_pct = (projected_exposure / current_equity) * 100.0
                if pos_pct > max_pos_pct + 1e-6:
                    checks.append(
                        RiskCheckItem(
                            rule="max_position_pct",
                            label="单标的最高仓位占比",
                            passed=False,
                            detail=f"成交后 {order_req.symbol} 仓位将达 {pos_pct:.2f}%，超过上限 {max_pos_pct:.2f}%。",
                        )
                    )
                else:
                    checks.append(
                        RiskCheckItem(
                            rule="max_position_pct",
                            label="单标的最高仓位占比",
                            passed=True,
                            detail=f"成交后单标仓位 {pos_pct:.2f}% <= 上限 {max_pos_pct:.2f}%。",
                        )
                    )

                # 8. Daily loss circuit breaker
                max_daily_loss_pct = float(policy.get("max_daily_loss_pct", 4.0))
                if day_start_equity and day_start_equity > 0:
                    daily_ret_pct = ((current_equity - day_start_equity) / day_start_equity) * 100.0
                    if daily_ret_pct <= -max_daily_loss_pct:
                        checks.append(
                            RiskCheckItem(
                                rule="daily_loss_circuit_breaker",
                                label="单日最大亏损熔断",
                                passed=False,
                                detail=f"今日账户净值已回撤 {daily_ret_pct:.2f}%，触及单日熔断线 -{max_daily_loss_pct:.2f}%，禁止继续开仓。",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="daily_loss_circuit_breaker",
                                label="单日最大亏损熔断",
                                passed=True,
                                detail=f"今日净值变动 {daily_ret_pct:+.2f}%，未触及 -{max_daily_loss_pct:.2f}% 熔断线。",
                            )
                        )

                # 9. Total peak-to-trough drawdown circuit breaker (auto-trips Kill-Switch!)
                max_dd_pct = float(policy.get("max_total_drawdown_pct", 10.0))
                if peak_equity and peak_equity > 0:
                    dd_pct = ((peak_equity - current_equity) / peak_equity) * 100.0
                    if dd_pct >= max_dd_pct:
                        auto_kill = True
                        kill_reason = f"账户从历史峰值 {peak_equity:,.2f} 回撤 {dd_pct:.2f}%，突破硬熔断线 {max_dd_pct:.2f}%"
                        checks.append(
                            RiskCheckItem(
                                rule="total_drawdown_circuit_breaker",
                                label="总回撤熔断（自动急停）",
                                passed=False,
                                detail=f"{kill_reason}，已自动触发全局 Kill-Switch！",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="total_drawdown_circuit_breaker",
                                label="总回撤熔断（自动急停）",
                                passed=True,
                                detail=f"当前峰值回撤 {max(0.0, dd_pct):.2f}% < 熔断线 {max_dd_pct:.2f}%。",
                            )
                        )

            # 10. Max daily order frequency cap
            max_orders = int(policy.get("max_daily_orders", 15))
            if today_order_count >= max_orders:
                checks.append(
                    RiskCheckItem(
                        rule="max_daily_orders",
                        label="单日委托频次上限",
                        passed=False,
                        detail=f"今日已提交 {today_order_count} 笔委托，达到上限 {max_orders} 笔（防止异常循环刷单）。",
                    )
                )
            else:
                checks.append(
                    RiskCheckItem(
                        rule="max_daily_orders",
                        label="单日委托频次上限",
                        passed=True,
                        detail=f"今日已用委托 {today_order_count}/{max_orders} 笔。",
                    )
                )

        failed = [c for c in checks if not c.passed]
        allowed = len(failed) == 0
        requires_confirm = allowed and mode == "SEMI_AUTO" and not already_confirmed

        if not allowed:
            summary = f"风控拦截（{len(failed)} 项未通过）：{failed[0].detail}"
        elif requires_confirm:
            summary = "硬风控校验全部通过，当前为半自动模式，已进入「待人工确认」队列。"
        else:
            summary = f"硬风控校验全部通过（{len(checks)}/{len(checks)}），允许执行。"

        return RiskEvaluationResult(
            allowed=allowed,
            is_closing_order=is_closing,
            requires_human_confirmation=requires_confirm,
            auto_trigger_kill_switch=auto_kill,
            kill_switch_reason=kill_reason,
            checks=checks,
            summary=summary,
        )
