"""Signal construction, plain-language details and serialization."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from models.engine_models import EngineDeployment, EngineFormalSignal, EngineStrategyVersion
from quant_core.portfolio import NORMALIZATION_MODEL

from .common import _iso_utc, _parse_json


def build_construction_record(
    *,
    symbol: str,
    raw_weights: Dict[str, float],
    max_symbol_weight: float,
    regime_scale: float = 1.0,
) -> Dict[str, Any]:
    """记录"这个目标仓位是怎么来的"：口径版本、上限、原始权重、是否回补。

    只有调用方真的拿到归一化之前的原始权重时才写 raw_weight_pct；拿不到就写 null，
    不做推测。换算法时必须同步改 NORMALIZATION_MODEL，否则历史信号会被错误归因。
    """
    raw = raw_weights.get(symbol)
    return {
        "model": NORMALIZATION_MODEL,
        "max_symbol_weight_pct": round(float(max_symbol_weight) * 100.0, 4),
        "regime_scale": round(float(regime_scale), 6),
        "redistributes_excess": False,
        "raw_weight_pct": round(float(raw) * 100.0, 4) if raw is not None else None,
    }


def build_signal_5part_detail(
    sig: EngineFormalSignal,
    ver: Optional[EngineStrategyVersion],
    dep: Optional[EngineDeployment],
) -> Dict[str, str]:
    """Build the 5-part plain-Chinese opportunity card (Manual Chapter 11.5)."""
    extra = _parse_json(sig.detail_json, {})
    oos_m = _parse_json(ver.metrics_oos_json, {}) if ver else {}
    hold_m = _parse_json(ver.metrics_holdout_json, {}) if ver else {}

    # 1. Why it appeared
    action_map = {
        "ENTRY": f"新纳入组合，建议目标仓位 {sig.target_weight_pct:.1f}%",
        "INCREASE": f"目标仓位由 {sig.prev_weight_pct:.1f}% 上调至 {sig.target_weight_pct:.1f}%",
        "REDUCE": f"目标仓位由 {sig.prev_weight_pct:.1f}% 下调至 {sig.target_weight_pct:.1f}%",
        "EXIT": f"跌出持仓条件或调仓替换（原仓位 {sig.prev_weight_pct:.1f}% → 清零）",
        "RISK_STOP": "触发预设风险保护或止损退出条件",
    }
    construction = extra.get("construction") or {}
    if construction.get("model"):
        raw_pct = construction.get("raw_weight_pct")
        raw_txt = f"{float(raw_pct):.2f}%" if raw_pct is not None else "未记录原始权重"
        construction_txt = (
            f"组合构造：{construction.get('model')}（原始 {raw_txt} → 目标 {sig.target_weight_pct:.2f}%；"
            f"单标的上限 {construction.get('max_symbol_weight_pct')}%，超限部分留作现金）"
        )
    else:
        construction_txt = "组合构造：历史信号未记录口径（当时未保存原始权重，无法事后精确重建）"

    why_zh = (
        f"基于 {sig.bar_date} 收盘确认行情：{sig.reason_zh}（{action_map.get(sig.action, sig.action)}；"
        f"收盘参考价 {sig.reference_price:.2f}，非盘中实时成交报价）。{construction_txt}。"
    )

    # 2. Is this strategy reliable? (Never cite In-Sample as proof!)
    if ver is not None:
        oos_txt = (
            f"滚动样本外收益 {float(oos_m['total_return_pct']):+.2f}%（夏普 {float(oos_m.get('sharpe_ratio') or 0):.2f}，最大回撤 -{float(oos_m.get('max_drawdown_pct') or 0):.1f}%）"
            if oos_m and oos_m.get("total_return_pct") is not None
            else "尚无独立滚动样本外统计"
        )
        hold_txt = (
            f"盲测保留区收益 {float(hold_m['total_return_pct']):+.2f}%（夏普 {float(hold_m.get('sharpe_ratio') or 0):.2f}）"
            if hold_m and hold_m.get("total_return_pct") is not None
            else "尚无盲测保留区终审数据"
        )
        dep_txt = ""
        if dep is not None and dep.initial_capital > 0:
            fwd_ret = ((dep.current_equity / dep.initial_capital) - 1.0) * 100.0
            dep_txt = f"；当前虚拟账户前向收益 {fwd_ret:+.2f}%（最大回撤 -{dep.max_drawdown_pct:.2f}%，守护状态 {dep.guardian_state}）"
        reliability_zh = (
            f"来自不可变版本 {ver.name_zh} ({ver.version_tag}，代码指纹 {ver.code_hash[:8]}，评级 {ver.verdict})：{oos_txt}；{hold_txt}{dep_txt}。历史回测不代表未来收益。"
        )
    else:
        reliability_zh = "关联策略版本元数据缺失，仅作历史记录存档参考。"

    # 3. How to observe
    inv_txt = f"，失效/止损参考价 {sig.invalidation_price:.2f}" if sig.invalidation_price else ""
    how_zh = (
        f"收盘触发，按规则等待下一允许交易时段开盘（NEXT_OPEN）观察或模拟成交；机会有效期至 {sig.valid_until_date}{inv_txt}。"
        f"数据质量标记：{sig.data_quality}。"
    )

    # 4. Account / Virtual plan
    est_qty = extra.get("estimated_qty")
    est_notional = extra.get("estimated_notional")
    if dep is not None and dep.mode == "VIRTUAL_PAPER":
        qty_txt = f"预估虚拟数量 {est_qty:g}（约 {est_notional:,.0f}）" if est_qty and est_notional else "按下一交易日开盘可用虚拟现金计算份额"
        plan_zh = (
            f"绑定独立虚拟账户「{dep.name_zh}」（执行状态：{sig.execution_status}，{qty_txt}，按 {sig.market} 真实费用与整手规则模拟）。"
            "注意：正式信号与模拟盘均不会自动操作真实券商资金。"
        )
    else:
        plan_zh = "当前为纯信号/研究观察部署，未请求任何账户下单；真实资金交易保持默认关闭并需独立授权。"

    # 5. Posterior outcome
    if sig.outcome_status in ("EVALUATED", "PARTIAL"):
        parts: List[str] = []
        if sig.ret_1d_pct is not None:
            parts.append(f"1日 {sig.ret_1d_pct:+.2f}%")
        if sig.ret_5d_pct is not None:
            parts.append(f"5日 {sig.ret_5d_pct:+.2f}%")
        if sig.ret_20d_pct is not None:
            parts.append(f"20日 {sig.ret_20d_pct:+.2f}%")
        if sig.mfe_20d_pct is not None and sig.mae_20d_pct is not None:
            parts.append(f"20日内最大浮盈 {sig.mfe_20d_pct:+.2f}% / 最大回撤 {sig.mae_20d_pct:+.2f}%")
        outcome_zh = (
            f"后验评估（按次日开盘基准价 {sig.entry_eval_price:.2f} 起算）：" + " · ".join(parts)
            if (parts and sig.entry_eval_price)
            else "后验数据部分就绪。"
        )
    elif sig.outcome_status == "MISSING_DATA":
        outcome_zh = "缺少后续交易日行情（如停牌或数据源未更新），暂无法评估后验表现，不计入胜率。"
    else:
        outcome_zh = f"机会状态：{sig.opportunity_status} · 后验评估等待后续 1/5/20 个交易日收盘数据完成后自动回填。"

    return {
        "why_triggered_zh": why_zh,
        "reliability_zh": reliability_zh,
        "how_to_observe_zh": how_zh,
        "account_plan_zh": plan_zh,
        "posterior_outcome_zh": outcome_zh,
    }


def serialize_formal_signal(
    sig: EngineFormalSignal,
    ver: Optional[EngineStrategyVersion] = None,
    dep: Optional[EngineDeployment] = None,
) -> Dict[str, Any]:
    return {
        "id": sig.id,
        "signal_uid": sig.signal_uid,
        "deployment_id": sig.deployment_id,
        "version_id": sig.version_id,
        "version_tag": sig.version_tag,
        "strategy_name_zh": sig.strategy_name_zh,
        "classification": sig.classification,
        "classification_at_emit": sig.classification,
        "symbol": sig.symbol,
        "symbol_name": sig.symbol_name or sig.symbol,
        "market": sig.market,
        "timeframe": sig.timeframe,
        "bar_date": sig.bar_date,
        "valid_until_date": sig.valid_until_date,
        "action": sig.action,
        "prev_weight_pct": round(float(sig.prev_weight_pct or 0.0), 2),
        "target_weight_pct": round(float(sig.target_weight_pct or 0.0), 2),
        "reference_price": round(float(sig.reference_price or 0.0), 4),
        "price_kind": sig.price_kind,
        "invalidation_price": round(float(sig.invalidation_price), 4) if sig.invalidation_price is not None else None,
        "data_quality": sig.data_quality,
        "opportunity_status": sig.opportunity_status,
        "execution_status": sig.execution_status,
        "delivery_status": sig.delivery_status,
        "outcome_status": sig.outcome_status,
        "entry_eval_price": round(float(sig.entry_eval_price), 4) if sig.entry_eval_price is not None else None,
        "ret_1d_pct": round(float(sig.ret_1d_pct), 2) if sig.ret_1d_pct is not None else None,
        "ret_5d_pct": round(float(sig.ret_5d_pct), 2) if sig.ret_5d_pct is not None else None,
        "ret_20d_pct": round(float(sig.ret_20d_pct), 2) if sig.ret_20d_pct is not None else None,
        "mfe_20d_pct": round(float(sig.mfe_20d_pct), 2) if sig.mfe_20d_pct is not None else None,
        "mae_20d_pct": round(float(sig.mae_20d_pct), 2) if sig.mae_20d_pct is not None else None,
        "reason_zh": sig.reason_zh,
        "construction": (_parse_json(sig.detail_json, {}) or {}).get("construction"),
        "data_source": (_parse_json(sig.detail_json, {}) or {}).get("data_source"),
        "classification_reason_zh": (
            _parse_json(sig.detail_json, {}) or {}
        ).get("classification_reason"),
        "detail_5part": build_signal_5part_detail(sig, ver, dep),
        "created_at": _iso_utc(sig.created_at),
        "updated_at": _iso_utc(sig.updated_at),
    }
