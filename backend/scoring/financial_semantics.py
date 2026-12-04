"""Shared financial-value semantics used by scoring and public API responses.

Negative or zero earnings do not produce a comparable price-to-earnings
multiple.  Treating such a value as an ordinary PE makes loss-making companies
look extremely expensive and can silently change rankings and risk scores.
"""

from __future__ import annotations

import math
from typing import Any, Optional, Tuple

PE_APPLICABLE = "applicable"
PE_MISSING = "missing"
PE_NOT_APPLICABLE_LOSS = "not_applicable_loss"
PE_NOT_APPLICABLE_ZERO_PROFIT = "not_applicable_zero_profit"
PE_NOT_APPLICABLE_ASSET = "not_applicable_asset"
PE_NOT_APPLICABLE_INCONSISTENT = "not_applicable_inconsistent"

NON_CORPORATE_ASSET_CLASSES = {"crypto", "etf", "fund", "index"}

#: Financial inputs used by the investment score.  Keep this catalog shared so
#: completeness denominators are derived from real semantics rather than a
#: duplicated, drifting number in the public API layer.
CORPORATE_FINANCIAL_INPUT_KEYS = (
    "gross_margin",
    "operating_margin",
    "roe",
    "revenue_growth_yoy",
    "earnings_growth_yoy",
    "debt_to_equity",
    "current_ratio",
    "pe_ttm",
    "peg_ratio",
    "fcf_to_revenue",
)

CORPORATE_FINANCIAL_INPUT_LABELS_ZH = {
    "gross_margin": "毛利率",
    "operating_margin": "营业利润率",
    "roe": "净资产收益率",
    "revenue_growth_yoy": "营收同比增速",
    "earnings_growth_yoy": "利润同比增速",
    "debt_to_equity": "资产负债比",
    "current_ratio": "流动比率",
    "pe_ttm": "滚动市盈率",
    "peg_ratio": "PEG 估值比率",
    "fcf_to_revenue": "自由现金流/营收",
}

RISK_INPUT_KEYS = (
    "volatility",
    "max_drawdown",
    "valuation_risk",
    "event_risk",
    "systemic_risk",
)

RISK_INPUT_LABELS_ZH = {
    "volatility": "历史波动率",
    "max_drawdown": "最大回撤",
    "valuation_risk": "PE 估值风险",
    "event_risk": "未来财报日期",
    "systemic_risk": "市场系统性风险（VIX）",
}

PE_STATUS_LABELS_ZH = {
    PE_APPLICABLE: "适用",
    PE_MISSING: "数据缺失",
    PE_NOT_APPLICABLE_LOSS: "不适用（亏损）",
    PE_NOT_APPLICABLE_ZERO_PROFIT: "不适用（利润为零）",
    PE_NOT_APPLICABLE_ASSET: "不适用（非公司资产）",
    PE_NOT_APPLICABLE_INCONSISTENT: "不适用（利润与估值矛盾）",
}


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def classify_pe(
    pe_ttm: Any,
    net_income: Any = None,
    asset_class: Any = None,
) -> Tuple[str, Optional[float]]:
    """Return ``(status, positive_pe_or_none)`` for a PE value.

    The returned PE is never negative or zero.  Callers must retain the raw
    provider value separately when auditing is required.
    """

    if str(asset_class or "").strip().lower() in NON_CORPORATE_ASSET_CLASSES:
        return PE_NOT_APPLICABLE_ASSET, None

    pe = _finite(pe_ttm)
    income = _finite(net_income)

    if income is not None and income < 0.0:
        return PE_NOT_APPLICABLE_LOSS, None
    if income is not None and income == 0.0:
        return PE_NOT_APPLICABLE_ZERO_PROFIT, None
    if pe is not None and pe < 0.0:
        return PE_NOT_APPLICABLE_LOSS, None
    if pe is not None and pe == 0.0:
        return PE_NOT_APPLICABLE_ZERO_PROFIT, None
    if pe is None:
        return PE_MISSING, None
    if income is not None and income > 0.0 and pe <= 0.0:
        return PE_NOT_APPLICABLE_INCONSISTENT, None
    return PE_APPLICABLE, pe


def pe_semantics(pe_ttm: Any, net_income: Any = None, asset_class: Any = None) -> dict:
    """JSON-safe metadata shared by score provenance and UI payloads."""

    status, comparable = classify_pe(pe_ttm, net_income=net_income, asset_class=asset_class)
    return {
        "pe_ttm_status": status,
        "pe_ttm_label_zh": PE_STATUS_LABELS_ZH[status],
        "pe_ttm_applicable": status == PE_APPLICABLE,
        "pe_ttm_comparable": round(comparable, 4) if comparable is not None else None,
    }
