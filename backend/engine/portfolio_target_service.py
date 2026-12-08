"""组合目标仓位预览：回答"为什么最后是这个仓位"。

输入是策略给出的目标权重（例如 DSL 轮动入选的 5 只等权 0.2），输出是经过
`quant_core.portfolio` 约束链之后的可执行权重：单标的上限、总敞口、现金缓冲、
最小名义额、换手阈值、整手/最小交易单位，每一步削减都留 `ConstraintHit`。

设计约定（与 quant_core/portfolio.py 一致）：

- **只减不增**：约束不会把其它标的的权重抬上去。被单标的上限砍掉的部分留作现金，
  并在 cash_weight 里体现 —— 这与"超额回补"的旧业务口径不同，预览会明确写出来。
- **不猜市场规则**：调用方可显式给 `trading_unit`；不给时，只有当组合内所有标的
  属于同一市场才从 `backtest.execution_model`（唯一市场规则真源）推导整手步长；
  混合市场直接跳过取整并写明原因。
- **缺数据不伪造**：没有 prices/equity 就不做整手与最小名义额换算，diagnostics 会写明。
- 纯函数：同样输入必得同样输出；不读时间、不联网、不下单。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

from quant_core.portfolio import PortfolioSpec, WeightProposal, build_portfolio_target

DEFAULT_MAX_SYMBOL_WEIGHT = 0.25


def _finite_positive(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是数字，收到 {value!r}") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} 必须是有限正数，收到 {value!r}")
    return number


def _optional_finite(value: Any, label: str) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是数字，收到 {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} 必须是有限数，收到 {value!r}")
    return number


def _normalize_weights(raw: Any) -> Dict[str, float]:
    if not isinstance(raw, Mapping) or not raw:
        raise ValueError("weights 必须是非空对象：{symbol: weight}")
    weights: Dict[str, float] = {}
    for symbol, value in raw.items():
        key = str(symbol or "").strip().upper()
        if not key:
            raise ValueError("weights 里出现空 symbol")
        if key in weights:
            raise ValueError(f"weights 里 symbol 重复：{key}")
        weights[key] = float(value)
    return weights


def _resolve_trading_unit(
    weights: Mapping[str, float],
    payload: Mapping[str, Any],
    notes: list[str],
) -> Dict[str, Any]:
    explicit = payload.get("trading_unit")
    if isinstance(explicit, Mapping) and explicit:
        return {
            "source": "caller",
            "lot_size": max(0.0, float(explicit.get("lot_size") or 0.0)),
            "qty_step": max(1e-9, float(explicit.get("qty_step") or 1.0)),
            "min_qty": max(0.0, float(explicit.get("min_qty") or 0.0)),
        }

    from data_gateway.symbols import resolve_symbol_identity

    markets = {resolve_symbol_identity(symbol)["market"] for symbol in weights}
    if len(markets) != 1:
        notes.append(
            "混合市场组合：未按整手/最小交易单位取整。不同市场的 lot/step 不同，"
            "请按市场分别建组合，或在 trading_unit 里显式指定。"
        )
        return {"source": "mixed_market_skipped", "lot_size": 0.0, "qty_step": 1.0, "min_qty": 0.0}

    market = next(iter(markets))
    sample = sorted(weights)[0]
    try:
        from backtest.execution_model import resolve_market_execution_spec

        spec = resolve_market_execution_spec(sample)
        # resolve_symbol_identity 的市场名是 a_share / hk_equity / us_equity / crypto；
        # A 股与港股有"整手"概念，美股/加密按最小变动单位。
        board_lot_markets = ("a_share", "hk_equity")
        lot_size = float(spec.min_buy_qty) if market in board_lot_markets else 0.0
        qty_step = float(spec.qty_step) if spec.qty_step > 0 else 1.0
        return {
            "source": f"execution_model:{market}",
            "lot_size": lot_size,
            "qty_step": qty_step,
            "min_qty": float(spec.min_buy_qty),
        }
    except Exception as exc:  # 市场规则不可用时不猜
        notes.append(f"无法从市场规则推导交易单位（{type(exc).__name__}），本次不做整手取整。")
        return {"source": "unavailable", "lot_size": 0.0, "qty_step": 1.0, "min_qty": 0.0}


def preview_portfolio_target(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """把策略权重过一遍组合约束链，返回目标权重与逐条约束证据。"""
    if not isinstance(payload, Mapping):
        raise ValueError("请求体必须是对象")
    as_of = str(payload.get("as_of") or "").strip()
    if not as_of:
        raise ValueError("as_of 不能为空（例如 2026-12-08）")

    weights = _normalize_weights(payload.get("weights"))
    total_weight = sum(abs(value) for value in weights.values())
    if total_weight > 1.0 + 1e-9:
        # 组合契约要求调用方先归一化，不允许"组合层悄悄裁剪"。执行口径会自动归一，
        # 两套口径在这里就会出现分歧，所以直接拒绝并说清楚。
        raise ValueError(
            f"weights 合计 {total_weight:.6f} 超过 1.0；请先归一化再预览"
            "（部署执行口径会自动归一，但约束链不会悄悄裁剪）。"
        )
    notes: list[str] = []

    prices_raw = payload.get("prices") or {}
    if not isinstance(prices_raw, Mapping):
        raise ValueError("prices 必须是对象：{symbol: price}")
    prices: Dict[str, float] = {}
    for symbol, value in prices_raw.items():
        key = str(symbol or "").strip().upper()
        if key:
            prices[key] = _finite_positive(value, f"prices[{key}]")

    current_raw = payload.get("current_weights") or {}
    if not isinstance(current_raw, Mapping):
        raise ValueError("current_weights 必须是对象：{symbol: weight}")
    current_weights: Dict[str, float] = {}
    for symbol, value in current_raw.items():
        key = str(symbol or "").strip().upper()
        if key:
            current_weights[key] = _optional_finite(value, f"current_weights[{key}]") or 0.0

    equity = _optional_finite(payload.get("equity"), "equity")
    if equity is not None and equity <= 0:
        raise ValueError("equity 必须大于 0")

    trading_unit = _resolve_trading_unit(weights, payload, notes)

    spec_payload = payload.get("spec") or {}
    if not isinstance(spec_payload, Mapping):
        raise ValueError("spec 必须是对象")
    max_symbol_weight = _optional_finite(
        spec_payload.get("max_symbol_weight"), "spec.max_symbol_weight"
    )
    if max_symbol_weight is None:
        max_symbol_weight = DEFAULT_MAX_SYMBOL_WEIGHT
    cash_buffer = _optional_finite(spec_payload.get("cash_buffer"), "spec.cash_buffer") or 0.0
    max_gross = _optional_finite(spec_payload.get("max_gross_exposure"), "spec.max_gross_exposure")
    max_gross = 1.0 if max_gross is None else max_gross
    min_notional = _optional_finite(spec_payload.get("min_notional"), "spec.min_notional") or 0.0
    min_trade_threshold = _optional_finite(
        spec_payload.get("min_trade_threshold"), "spec.min_trade_threshold"
    ) or 0.0
    max_turnover = _optional_finite(spec_payload.get("max_turnover"), "spec.max_turnover")
    allow_short = bool(spec_payload.get("allow_short", False))

    spec = PortfolioSpec(
        max_symbol_weight=float(max_symbol_weight),
        max_gross_exposure=float(max_gross),
        cash_buffer=float(cash_buffer),
        min_notional=float(min_notional),
        min_trade_threshold=float(min_trade_threshold),
        max_turnover=max_turnover,
        allow_short=allow_short,
        lot_size=float(trading_unit["lot_size"]),
        qty_step=float(trading_unit["qty_step"]),
        min_qty=float(trading_unit["min_qty"]),
        equity=equity,
        prices=prices or None,
    )
    proposal = WeightProposal("preview", "manual", weights)
    target = build_portfolio_target(
        as_of,
        [proposal],
        spec=spec,
        current_weights=current_weights or None,
    )

    result = target.to_dict()
    result["trading_unit"] = trading_unit
    result["notes"] = list(dict.fromkeys([*notes, *list(target.diagnostics.notes)]))
    result["inputs"] = {
        "symbols": sorted(weights),
        "requested_gross": round(sum(abs(value) for value in weights.values()), 6),
        "equity": equity,
        "prices_given": bool(prices),
        "current_weights_given": bool(current_weights),
    }

    # 执行口径对照：部署下单走的是 normalize_and_cap_weights（归一 + 单标的上限，
    # 超限部分回补其它标的），与上面的"只减不增"约束链不是同一套语义。
    # 这里把两者并排给出并明确标出差异，避免"预览一套、执行另一套"却无人知晓。
    from quant_core.portfolio import normalize_and_cap_weights

    execution_weights = normalize_and_cap_weights(weights, float(max_symbol_weight))
    execution_gross = round(sum(execution_weights.values()), 6)
    chain_map = {str(item["symbol"]): float(item["weight"]) for item in result["weights"]}
    symbols = sorted(set(chain_map) | set(execution_weights))
    differences = []
    for symbol in symbols:
        chain_value = round(chain_map.get(symbol, 0.0), 6)
        exec_value = round(execution_weights.get(symbol, 0.0), 6)
        if abs(chain_value - exec_value) > 1e-6:
            differences.append(
                {
                    "symbol": symbol,
                    "constraint_chain": chain_value,
                    "execution": exec_value,
                    "abs_diff": round(abs(chain_value - exec_value), 6),
                }
            )
    result["execution"] = {
        "model": "normalize_and_cap_weights",
        "weights": [
            {"symbol": symbol, "weight": float(weight)}
            for symbol, weight in sorted(execution_weights.items())
        ],
        "gross_exposure": execution_gross,
        "cash_weight": round(max(0.0, 1.0 - execution_gross), 6),
        "redistributes_excess": True,
        "applies_other_constraints": False,
        "note_zh": (
            "部署实际下单口径：只做归一 + 单标的上限裁剪，超限部分回补其它标的；"
            "不应用现金缓冲、换手阈值、整手取整与最小名义额。"
        ),
    }
    result["consistency"] = {
        "same": not differences,
        "max_abs_weight_diff": max((item["abs_diff"] for item in differences), default=0.0),
        "differences": differences,
        "note_zh": (
            "完全一致。"
            if not differences
            else "两套口径在本组权重上给出不同结果：约束链把输入当作绝对权重"
            "（未用满的部分留作现金、超限只减不增），执行口径会先归一化，并把超限"
            "部分回补给其它标的。切换执行口径前以本对照为准。"
        ),
    }
    return result
