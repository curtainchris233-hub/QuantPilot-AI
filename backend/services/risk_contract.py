"""Shared, auditable risk-metric contract used by backtests and portfolio diagnostics.

This module does not compute metrics.  It records how a metric was produced,
which sample window it covers, and whether a value is genuinely available.  The
explicit status is important: a missing sample must never be serialized as a
zero return, zero drawdown, or a low-risk verdict.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

RISK_CONTRACT_VERSION = "1.0"
TAIL_RISK_MIN_RETURNS = 60

STATUS_AVAILABLE = "AVAILABLE"
STATUS_NO_SAMPLE = "NO_SAMPLE"
STATUS_INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"
STATUS_NOT_COMPUTABLE = "NOT_COMPUTABLE"
STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"

_STATUS_LABELS_ZH = {
    STATUS_AVAILABLE: "可用",
    STATUS_NO_SAMPLE: "无样本",
    STATUS_INSUFFICIENT_SAMPLE: "历史不足",
    STATUS_NOT_COMPUTABLE: "无法计算",
    STATUS_NOT_APPLICABLE: "不适用",
}


def sample_status(sample_count: int, minimum_samples: int = 1) -> str:
    """Classify a sample without conflating an empty sample with a small one."""
    count = max(0, int(sample_count or 0))
    minimum = max(1, int(minimum_samples or 1))
    if count == 0:
        return STATUS_NO_SAMPLE
    if count < minimum:
        return STATUS_INSUFFICIENT_SAMPLE
    return STATUS_AVAILABLE


def metric_contract(
    *,
    status: str,
    method: str,
    sample_count: int,
    value_field: Optional[str] = None,
    minimum_samples: Optional[int] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build one metric entry with a stable status and methodology contract."""
    out: Dict[str, Any] = {
        "status": status,
        "status_label_zh": _STATUS_LABELS_ZH.get(status, status),
        "method": method,
        "sample_count": max(0, int(sample_count or 0)),
    }
    if value_field is not None:
        out["value_field"] = value_field
    if minimum_samples is not None:
        out["minimum_samples"] = max(1, int(minimum_samples))
    if details:
        out.update(details)
    return out


def tail_risk_metric_contracts(
    *,
    sample_count: int,
    minimum_samples: int = TAIL_RISK_MIN_RETURNS,
    confidence: float = 0.95,
    horizon: str = "1D",
) -> Dict[str, Dict[str, Any]]:
    """Return VaR/CVaR contracts with an explicit insufficient-history state."""
    status = sample_status(sample_count, minimum_samples)
    details = {
        "confidence": confidence,
        "horizon": horizon,
        "tail_method": "HISTORICAL",
        "loss_sign": "POSITIVE_MEANS_LOSS",
    }
    if status == STATUS_INSUFFICIENT_SAMPLE:
        details["message_zh"] = f"历史不足：至少需要 {minimum_samples} 个收益样本，当前 {sample_count} 个。"
    elif status == STATUS_NO_SAMPLE:
        details["message_zh"] = "无收益样本，不能给出 VaR/CVaR，也不能据此判定低风险。"
    method = "历史 5% 分位单日跌幅（正数表示亏损）"
    return {
        "var_95_1d_pct": metric_contract(
            status=status,
            method=method,
            sample_count=sample_count,
            value_field="var_95_1d_pct",
            minimum_samples=minimum_samples,
            details=details,
        ),
        "cvar_95_1d_pct": metric_contract(
            status=status,
            method="历史收益最差 5% 尾部的均值单日跌幅（正数表示亏损）",
            sample_count=sample_count,
            value_field="cvar_95_1d_pct",
            minimum_samples=minimum_samples,
            details=details,
        ),
    }


def build_risk_contract(
    *,
    scope: str,
    scope_label_zh: str,
    interval_label: Optional[str],
    start_date: Optional[str],
    end_date: Optional[str],
    valuation_observations: int,
    return_samples: int,
    periods_per_year: int,
    currency: Optional[Dict[str, Any]] = None,
    costs: Optional[Dict[str, Any]] = None,
    benchmark: Optional[Dict[str, Any]] = None,
    metrics: Optional[Dict[str, Dict[str, Any]]] = None,
    notes_zh: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Assemble the common contract envelope.

    `scope` distinguishes backtest strategy risk, portfolio risk, single-stock
    risk, and simulated-ledger risk.  Callers provide metric-specific entries
    via `metrics`; this envelope makes their windows and annualization
    comparable without pretending that different scopes are identical.
    """
    return {
        "contract_version": RISK_CONTRACT_VERSION,
        "scope": scope,
        "scope_label_zh": scope_label_zh,
        "interval_label": interval_label or "UNSPECIFIED",
        "sample": {
            "status": sample_status(return_samples, 1),
            "status_label_zh": _STATUS_LABELS_ZH[sample_status(return_samples, 1)],
            "start_date": start_date,
            "end_date": end_date,
            "valuation_observations": max(0, int(valuation_observations or 0)),
            "return_observations": max(0, int(return_samples or 0)),
        },
        "annualization": {
            "periods_per_year": max(12, int(periods_per_year or 252)),
            "return_frequency": interval_label or "UNSPECIFIED",
            "volatility_method": "样本简单收益标准差（ddof=1）× √periods_per_year",
            "cagr_method": "首末净值年化，年数按收益样本/periods_per_year 计算且下限 0.05 年",
            "sharpe_method": "超额简单收益均值 / 样本标准差 × √periods_per_year",
        },
        "currency": currency or {
            "basis": "ACCOUNT_BASE_CURRENCY_UNSPECIFIED",
            "fx_conversion_applied": False,
            "notes_zh": "调用方未提供计价币种；指标只反映输入净值的原始计价单位。",
        },
        "costs": costs or {
            "included_in_returns": True,
            "commission_paid": None,
            "slippage_paid": None,
            "total_fees_paid": None,
            "cost_drag_pct": None,
        },
        "benchmark": benchmark or {
            "symbol": None,
            "source": "NONE",
            "return_comparison_available": False,
        },
        "metrics": metrics or {},
        "notes_zh": list(notes_zh or []),
    }
