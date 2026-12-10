"""Deterministic Hard Risk Guardrail Engine (RiskGuard) for QuantPilot AI Trading.

Every order intent — manual, trend-plan, or automated bot — MUST pass through
`RiskGuard.evaluate()` before any order can be confirmed or dispatched to a venue.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from trading.brokers.base import OrderRequest
from trading.quantizer import validate_market_order_rules

LIVE_UNLOCK_PHRASE = "ENABLE LIVE AUTO"

VALID_EXECUTION_MODES = ("READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO")

# Non-overridable safety ceilings preventing misconfiguration
HARD_LIMIT_BOUNDS = {
    "max_risk_per_trade_pct": (0.1, 5.0),
    "max_position_pct": (1.0, 50.0),
    "max_gross_exposure_pct": (10.0, 100.0),
    "max_daily_loss_pct": (0.5, 15.0),
    "halve_drawdown_pct": (1.0, 25.0),
    "max_total_drawdown_pct": (2.0, 30.0),
    "max_adv_pct": (0.1, 20.0),
    "max_daily_orders": (1, 100),
    "pending_order_ttl_minutes": (5, 1440),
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
    size_multiplier: float = 1.0
    clamps: List[Dict[str, Any]] = field(default_factory=list)
    checks: List[RiskCheckItem] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "is_closing_order": self.is_closing_order,
            "requires_human_confirmation": self.requires_human_confirmation,
            "auto_trigger_kill_switch": self.auto_trigger_kill_switch,
            "kill_switch_reason": self.kill_switch_reason,
            "size_multiplier": self.size_multiplier,
            "clamps": list(self.clamps),
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
        }


# Cross-market mirror / leveraged ETF groups sharing the same underlying risk factor.
# Prevents accidental leveraged stacking (e.g. holding QQQ + TQQQ) or contradictory hedging (SOXL + SOXS).
MIRROR_ETF_GROUPS: Tuple[frozenset, ...] = (
    frozenset({"QQQ", "QQQM", "TQQQ", "SQQQ", "QLD", "QID"}),
    frozenset({"SPY", "VOO", "IVV", "UPRO", "SPXU", "SSO", "SDS"}),
    frozenset({"SOXX", "SMH", "SOXL", "SOXS"}),
    frozenset({"IWM", "TNA", "TZA"}),
    frozenset({"NVDA", "NVDL", "NVDS", "NVDX"}),
    frozenset({"TSLA", "TSLL", "TSLQ"}),
    frozenset({"BTC-USDT", "BTC-USDC", "IBIT", "FBTC", "BITO"}),
    frozenset({"2800.HK", "3033.HK", "7226.HK", "7552.HK", "7200.HK", "7500.HK"}),
)


def find_mirror_conflicts(symbol: str, held_symbols: Optional[List[str]]) -> List[str]:
    """Return any currently held symbols in the same mirror/leveraged group (excluding `symbol` itself)."""
    if not held_symbols:
        return []
    target = str(symbol or "").strip().upper()
    if not target:
        return []
    held_norm = {str(s).strip().upper() for s in held_symbols if str(s or "").strip()}
    conflicts: List[str] = []
    for grp in MIRROR_ETF_GROUPS:
        if target in grp:
            for h in sorted(held_norm):
                if h != target and h in grp and h not in conflicts:
                    conflicts.append(h)
    return conflicts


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
        total_holdings_value: Optional[float] = None,
        avg_daily_volume: Optional[float] = None,
        require_liquidity_data: bool = False,
        same_day_bought_qty: float = 0.0,
        day_start_equity: Optional[float] = None,
        peak_equity: Optional[float] = None,
        today_order_count: int = 0,
        already_confirmed: bool = False,
        held_symbols: Optional[List[str]] = None,
        prices_unreliable: bool = False,
    ) -> RiskEvaluationResult:
        checks: List[RiskCheckItem] = []
        clamps: List[Dict[str, Any]] = []
        size_multiplier = 1.0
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

        # 4. Basic order sanity. Risk is always sized on the authoritative quote;
        # a far-away resting limit price must never reduce measured exposure.
        ref_px = float(order_req.reference_price or 0.0)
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
            # 4b. Multi-market lot size, crypto min_notional, and A-share T+1 settlement rules
            mkt_ok, mkt_detail, _ = validate_market_order_rules(
                market=order_req.market,
                side=side,
                quantity=float(order_req.quantity),
                reference_price=ref_px,
                existing_symbol_qty=existing_symbol_qty,
                same_day_bought_qty=same_day_bought_qty,
            )
            checks.append(
                RiskCheckItem(
                    rule="market_execution_rules",
                    label="交易所手数/T+1/最小额校验",
                    passed=mkt_ok,
                    detail=mkt_detail,
                )
            )

        # 4c. Valuation trust gate (P0-1): never size NEW exposure on stale/unavailable marks.
        # Closing orders stay allowed so risk can always be reduced.
        if prices_unreliable:
            checks.append(
                RiskCheckItem(
                    rule="market_data_freshness",
                    label="持仓估值数据可用性",
                    passed=is_closing,
                    severity="INFO" if is_closing else "HARD",
                    detail=(
                        "账户存在无法取得可信最新价格的持仓，净值不可信；仅允许减仓/平仓，禁止新开仓。"
                        if not is_closing
                        else "账户存在无法取得可信最新价格的持仓，但本单为减仓/平仓，予以放行。"
                    ),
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

            # 5b. Mirror / leveraged ETF mutual-exclusion check (prevents double-counting / contradictory hedges)
            if side == "BUY" and held_symbols:
                conflicts = find_mirror_conflicts(order_req.symbol, held_symbols)
                if conflicts:
                    checks.append(
                        RiskCheckItem(
                            rule="mirror_group_conflict",
                            label="镜像/杠杆 ETF 互斥校验",
                            passed=False,
                            detail=(
                                f"账户已持有同底层镜像标的 {', '.join(conflicts)}，"
                                f"禁止再开仓 {order_req.symbol}，防止隐性杠杆叠加或反向自相抵消。"
                            ),
                        )
                    )
                else:
                    checks.append(
                        RiskCheckItem(
                            rule="mirror_group_conflict",
                            label="镜像/杠杆 ETF 互斥校验",
                            passed=True,
                            detail="未检测到同底层镜像/杠杆 ETF 冲突持仓。",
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
            max_gross_pct = float(policy.get("max_gross_exposure_pct", 95.0))
            max_adv_pct = float(policy.get("max_adv_pct", 2.0))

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

                # 7c. Account-wide Gross Exposure Cap (non-redistributing book cap)
                if total_holdings_value is not None:
                    projected_gross = max(0.0, float(total_holdings_value)) + order_notional
                    gross_pct = (projected_gross / current_equity) * 100.0
                    if gross_pct > max_gross_pct + 1e-6:
                        checks.append(
                            RiskCheckItem(
                                rule="max_gross_exposure_pct",
                                label="账户总仓位敞口上限",
                                passed=False,
                                detail=f"成交后账户总持仓敞口将达 {gross_pct:.2f}%，超过总仓位上限 {max_gross_pct:.2f}%（剩余资金保留为现金）。",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="max_gross_exposure_pct",
                                label="账户总仓位敞口上限",
                                passed=True,
                                detail=f"成交后总持仓敞口 {gross_pct:.2f}% <= 上限 {max_gross_pct:.2f}%。",
                            )
                        )

                # 7d. Liquidity / 20-Day ADV Participation Cap
                if avg_daily_volume is not None and avg_daily_volume > 0:
                    adv_share_pct = (float(order_req.quantity) / float(avg_daily_volume)) * 100.0
                    if adv_share_pct > max_adv_pct + 1e-6:
                        checks.append(
                            RiskCheckItem(
                                rule="max_adv_pct",
                                label="流动性参与率上限（ADV）",
                                passed=False,
                                detail=f"本笔委托占 20 日均量 {adv_share_pct:.2f}%，超过流动性上限 {max_adv_pct:.2f}%，存在高冲击滑点风险。",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="max_adv_pct",
                                label="流动性参与率上限（ADV）",
                                passed=True,
                                detail=f"流动性参与率 {adv_share_pct:.3f}% <= 上限 {max_adv_pct:.2f}%。",
                            )
                        )
                elif require_liquidity_data:
                    checks.append(
                        RiskCheckItem(
                            rule="max_adv_pct",
                            label="流动性参与率上限（ADV）",
                            passed=False,
                            detail="无法验证流动性：服务端未能取得有效的 20 日平均成交量，禁止新增风险敞口。",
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

                # 9. Graduated Peak-to-Trough Drawdown ("Halve Before Stop" + Kill-Switch)
                max_dd_pct = float(policy.get("max_total_drawdown_pct", 10.0))
                halve_dd_pct = float(policy.get("halve_drawdown_pct", 5.0))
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
                    elif halve_dd_pct > 0 and halve_dd_pct < max_dd_pct and dd_pct >= halve_dd_pct:
                        size_multiplier = min(size_multiplier, 0.5)
                        clamps.append(
                            {
                                "limit": "halve_drawdown_pct",
                                "before": 1.0,
                                "after": 0.5,
                                "drawdown_pct": round(dd_pct, 2),
                                "threshold_pct": round(halve_dd_pct, 2),
                                "detail": f"账户峰值回撤 {dd_pct:.2f}% 已过半仓警戒线 {halve_dd_pct:.2f}%，新开仓仓位自动缩减为 0.5x（削减部分保留现金）。",
                            }
                        )
                        checks.append(
                            RiskCheckItem(
                                rule="halve_drawdown_guard",
                                label="分级回撤半仓减速带",
                                passed=True,
                                severity="INFO",
                                detail=f"当前峰值回撤 {dd_pct:.2f}% >= {halve_dd_pct:.2f}%（未达 {max_dd_pct:.2f}% 急停线），已自动将本笔开仓规模减半（0.5x）。",
                            )
                        )
                    else:
                        checks.append(
                            RiskCheckItem(
                                rule="total_drawdown_circuit_breaker",
                                label="总回撤熔断（自动急停）",
                                passed=True,
                                detail=f"当前峰值回撤 {max(0.0, dd_pct):.2f}% < 半仓线 {halve_dd_pct:.2f}% / 熔断线 {max_dd_pct:.2f}%。",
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
            summary = (
                "硬风控校验通过（触发回撤半仓 0.5x 减速带），当前为半自动模式，已进入「待人工确认」队列。"
                if size_multiplier < 1.0
                else "硬风控校验全部通过，当前为半自动模式，已进入「待人工确认」队列。"
            )
        else:
            summary = (
                f"硬风控校验通过（{len(checks)}/{len(checks)}，已触发回撤自动半仓 0.5x），允许执行。"
                if size_multiplier < 1.0
                else f"硬风控校验全部通过（{len(checks)}/{len(checks)}），允许执行。"
            )

        return RiskEvaluationResult(
            allowed=allowed,
            is_closing_order=is_closing,
            requires_human_confirmation=requires_confirm,
            auto_trigger_kill_switch=auto_kill,
            kill_switch_reason=kill_reason,
            size_multiplier=size_multiplier,
            clamps=clamps,
            checks=checks,
            summary=summary,
        )
