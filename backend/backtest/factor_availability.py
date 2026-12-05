"""Truthful factor/data availability contracts for backtest and factor-lab reports."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_PRICE_DEP = {
    "factor_id": "price_ohlcv",
    "name_zh": "OHLC 价格序列",
    "required": True,
}
_VOLUME_DEP = {
    "factor_id": "volume",
    "name_zh": "成交量",
    "required": True,
}
_TAKER_DEP = {
    "factor_id": "taker_buy_ratio",
    "name_zh": "主动买入占比",
    "required": False,
}
_EARNINGS_DEP = {
    "factor_id": "earnings_surprise",
    "name_zh": "财报超预期事件",
    "required": False,
}
_FUNDING_DEP = {
    "factor_id": "funding_rate",
    "name_zh": "永续资金费率",
    "required": False,
}

_STRATEGY_INPUTS: Dict[str, Tuple[Mapping[str, Any], ...]] = {
    "__portfolio__": (_PRICE_DEP, _VOLUME_DEP),
    "tsmom_vol_target": (_PRICE_DEP,),
    "ma_trend_cross": (_PRICE_DEP,),
    "multi_factor_alpha_rotation": (_PRICE_DEP, _VOLUME_DEP),
    "3d_multi_factor": (_PRICE_DEP,),
    "etf_dual_momentum_regime": (_PRICE_DEP,),
    "squeeze_volatility_breakout": (_PRICE_DEP, _VOLUME_DEP),
    "breakout_momentum": (_PRICE_DEP, _VOLUME_DEP),
    "rsi_ema_confluence": (_PRICE_DEP,),
    "rsi_reversion": (_PRICE_DEP,),
    "chanlun_structure": (_PRICE_DEP, _VOLUME_DEP),
    "chanlun_resonance": (_PRICE_DEP, _VOLUME_DEP),
    "pead_earnings_drift": (_PRICE_DEP, _VOLUME_DEP, _EARNINGS_DEP),
    "crypto_funding_liquidity": (_PRICE_DEP, _VOLUME_DEP, _TAKER_DEP, _FUNDING_DEP),
}


def _date_of(bar: Mapping[str, Any]) -> Optional[str]:
    raw = bar.get("date") or bar.get("label")
    if raw is None:
        return None
    text = str(raw).strip()
    return text[:10] if len(text) >= 10 else text or None


def _finite_number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _pct(part: int, total: int) -> Optional[float]:
    if total <= 0:
        return None
    return round(part / total * 100.0, 1)


def _price_valid(bar: Mapping[str, Any]) -> bool:
    prices = [_finite_number(bar.get(k)) for k in ("open", "high", "low", "close")]
    return all(v is not None and v > 0 for v in prices)


def _positive_volume(bar: Mapping[str, Any]) -> bool:
    volume = _finite_number(bar.get("volume"))
    return volume is not None and volume > 0


def _field_finite(bar: Mapping[str, Any], field: str) -> bool:
    return _finite_number(bar.get(field)) is not None


def _dependency_item(
    dep: Mapping[str, Any],
    *,
    dates: Sequence[str],
    valid_dates: Sequence[str],
    data_as_of: Optional[str],
    unavailable_reason: Optional[str] = None,
) -> Dict[str, Any]:
    available = len(valid_dates) > 0
    sample_start = valid_dates[0] if available else None
    sample_end = valid_dates[-1] if available else None
    factor_id = str(dep["factor_id"])
    required = bool(dep.get("required", False))
    used_in_result = available and (
        required or factor_id in {"taker_buy_ratio", "earnings_surprise", "funding_rate"}
    )
    if available:
        reason = (
            f"已从真实输入读取到 {len(valid_dates)}/{len(dates)} 个有效样本，"
            f"样本窗口 {sample_start} 至 {sample_end}；仅使用该窗口内真实值。"
        )
    else:
        reason = unavailable_reason or (
            f"本次真实输入没有可用的「{dep['name_zh']}」值；未以 0、静态快照或样例补齐。"
        )
    return {
        "factor_id": factor_id,
        "name_zh": str(dep["name_zh"]),
        "available": available,
        "used_in_result": bool(used_in_result),
        "reason_zh": reason,
        "data_as_of": data_as_of,
        "sample_start": sample_start,
        "sample_end": sample_end,
        "observations": len(valid_dates),
        "coverage_pct": _pct(len(valid_dates), len(dates)) if available else None,
    }


def build_strategy_factor_availability(
    strategy_id: str,
    bars: Sequence[Mapping[str, Any]],
    *,
    data_as_of: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Describe which real inputs were available for a single-symbol strategy run."""
    rows = [b for b in bars if _date_of(b)]
    dates = [str(_date_of(b)) for b in rows]
    as_of = data_as_of or (dates[-1] if dates else None)
    deps = _STRATEGY_INPUTS.get(str(strategy_id), (_PRICE_DEP,))
    out: List[Dict[str, Any]] = []
    for dep in deps:
        factor_id = str(dep["factor_id"])
        if factor_id == "price_ohlcv":
            valid = [d for d, bar in zip(dates, rows) if _price_valid(bar)]
            reason = "真实行情缺少合法 OHLC 价格，不能计算该输入。"
        elif factor_id == "volume":
            valid = [d for d, bar in zip(dates, rows) if _positive_volume(bar)]
            reason = "真实行情未提供大于 0 的成交量；量能类因子不可得，未以 0 成交量补造。"
        else:
            valid = [d for d, bar in zip(dates, rows) if _field_finite(bar, factor_id)]
            if factor_id == "funding_rate":
                reason = (
                    "行情源未返回带历史时点的永续资金费率；该因子本次不可得，"
                    "回测结果不能视为资金费率因子已通过验证。"
                )
            elif factor_id == "earnings_surprise":
                reason = (
                    "行情源未返回带财报披露时点的超预期字段；本次仅能使用价格/量能事件条件，"
                    "不能声称财报因子已参与结果。"
                )
            else:
                reason = f"行情源未返回「{dep['name_zh']}」；未用 0 或默认值冒充实测因子。"
        out.append(
            _dependency_item(
                dep,
                dates=dates,
                valid_dates=valid,
                data_as_of=as_of,
                unavailable_reason=reason,
            )
        )
    return out


def build_panel_factor_availability(
    panels_by_symbol: Mapping[str, Any],
    factor_ids: Sequence[str],
    *,
    all_dates: Sequence[str],
    data_as_of: Optional[str] = None,
    minimum_cross_section: int = 3,
) -> List[Dict[str, Any]]:
    """Describe finite-value coverage for factor panels already computed from real bars."""
    dates = [str(d) for d in all_dates]
    as_of = data_as_of or (dates[-1] if dates else None)
    out: List[Dict[str, Any]] = []
    for fid in factor_ids:
        name_zh = fid
        try:
            from engine.factors.catalog import FACTOR_META_BY_ID

            name_zh = str(FACTOR_META_BY_ID.get(fid, {}).get("name_zh") or fid)
            requires_pit = bool(FACTOR_META_BY_ID.get(fid, {}).get("requires_pit_fundamentals"))
        except Exception:
            requires_pit = False
        finite_by_date: List[Tuple[str, int]] = []
        for date_key in dates:
            count = 0
            for panel in panels_by_symbol.values():
                if panel is None or date_key not in panel.index or fid not in panel.columns:
                    continue
                value = _finite_number(panel.at[date_key, fid])
                if value is not None:
                    count += 1
            if count > 0:
                finite_by_date.append((date_key, count))
        valid_dates = [d for d, _ in finite_by_date]
        qualified = sum(1 for _, count in finite_by_date if count >= minimum_cross_section)
        available = bool(valid_dates)
        if requires_pit and not available:
            reason = (
                "未提供带真实披露日（filing_date）的历史基本面序列；该因子未计算，"
                "未用今日静态快照或 0 回填过去。"
            )
        elif not available:
            reason = (
                f"在数据截止 {as_of or '未知'} 的真实样本中该因子全部为空值；"
                "可能是所需字段缺失或预热期不足，系统未以 0 填充。"
            )
        elif qualified == 0:
            reason = (
                f"因子仅有零散真实值（{len(valid_dates)} 个日期），没有一个截面达到最少 "
                f"{minimum_cross_section} 只标的；不能据此给出成功结论。"
            )
        else:
            reason = (
                f"使用截至 {as_of or '未知'} 的真实历史计算；有效样本窗口 "
                f"{valid_dates[0]} 至 {valid_dates[-1]}，{qualified}/{len(dates)} 个截面达到最少 "
                f"{minimum_cross_section} 只标的。"
            )
        coverage = None
        if available and dates and panels_by_symbol:
            coverage = round(
                sum(count for _, count in finite_by_date)
                / (len(dates) * len(panels_by_symbol))
                * 100.0,
                1,
            )
        out.append(
            {
                "factor_id": fid,
                "name_zh": name_zh,
                "available": available,
                "used_in_result": qualified > 0,
                "reason_zh": reason,
                "data_as_of": as_of,
                "sample_start": valid_dates[0] if valid_dates else None,
                "sample_end": valid_dates[-1] if valid_dates else None,
                "observations": len(valid_dates),
                "coverage_pct": coverage,
            }
        )
    return out


def referenced_factor_ids(source_code: str) -> List[str]:
    """Return registered factor IDs literally referenced by a DSL source string."""
    text = str(source_code or "")
    if not text:
        return []
    try:
        from engine.factors.catalog import FACTOR_META_BY_ID
    except Exception:
        return []
    normalized = "".join(ch if (ch.isalnum() or ch == "_") else " " for ch in text)
    tokens = set(normalized.split())
    return [fid for fid in FACTOR_META_BY_ID if fid in tokens]
