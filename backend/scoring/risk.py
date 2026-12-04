"""Risk Scorer — `measured_v2` (0 - 100, higher indicates GREATER risk).

Real inputs:
- Historical bars -> 60D annualized volatility & 252D max drawdown
- PE(TTM) (from fundamentals or quote) -> valuation risk
- `next_earnings_days` (from fundamentals or explicit arg) -> real event risk
- Live `^VIX` (from market overview) -> systemic market risk
- Optional `beta` (from fundamentals) -> disclosed in provenance

Honesty contract (INV-02, INV-03, SC-3, H6):
- Every missing input falls back strictly to neutral 50.0, is disclosed in
  `provenance.unavailable_inputs`, and has its factor added to
  `provenance.heuristic_components`.
- Never classifies missing/0.0 VIX as low risk or hides missing earnings date.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from scoring.indicators import compute_technical_indicators
from scoring.financial_semantics import (
    NON_CORPORATE_ASSET_CLASSES,
    PE_APPLICABLE,
    PE_MISSING,
    pe_semantics,
)

METHOD = "measured_v2"


def _finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


class RiskScorer:
    """Computes Risk Score (0 - 100). Higher score indicates GREATER risk."""

    DEFAULT_WEIGHTS: Dict[str, float] = {
        "volatility": 0.25,
        "max_drawdown": 0.25,
        "valuation_risk": 0.20,
        "event_risk": 0.15,
        "systemic_risk": 0.15,
    }

    NEUTRAL_RISK = 50.0
    NEUTRAL_EVENT_RISK = 50.0
    NEUTRAL_SYSTEMIC_RISK = 50.0

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        quote: Optional[Dict[str, Any]],
        bars: Sequence[Dict[str, Any]],
        market_vix: Optional[float] = None,
        custom_weights: Optional[Dict[str, float]] = None,
        fundamentals: Optional[Dict[str, Any]] = None,
        next_earnings_days: Optional[int] = None,
        indicators: Optional[Dict[str, Any]] = None,
        as_of_utc: Optional[str] = None,
    ) -> Dict[str, Any]:
        weights = {**cls.DEFAULT_WEIGHTS, **(custom_weights or {})}
        q = quote if isinstance(quote, dict) else {}
        f = fundamentals if isinstance(fundamentals, dict) else {}

        # 1 & 2. Volatility & Max Drawdown
        tech = (
            indicators
            if isinstance(indicators, dict)
            else (compute_technical_indicators(bars) if bars else {})
        )
        bars_count = int(tech.get("bars_count") or (len(bars) if bars else 0))

        ann_vol = _finite(tech.get("annual_volatility_60d"))
        max_dd = _finite(tech.get("max_drawdown_252d"))
        # Require >= 20 bars to consider volatility and drawdown reliable
        if bars_count < 20:
            ann_vol = None
            max_dd = None

        vol_available = ann_vol is not None
        dd_available = max_dd is not None

        vol_risk = (
            round(min(98.0, max(15.0, (ann_vol / 0.50) * 100.0)), 2)
            if vol_available
            else cls.NEUTRAL_RISK
        )
        dd_risk = (
            round(min(98.0, max(15.0, (max_dd / 0.30) * 100.0)), 2)
            if dd_available
            else cls.NEUTRAL_RISK
        )

        # 3. Valuation Risk (PE_TTM from fundamentals, falling back to quote pe_ratio unless PIT/as_of_utc active)
        f_prov = f.get("provenance") if isinstance(f.get("provenance"), dict) else {}
        block_live_valuation = bool(
            f.get("pit_filtered")
            or f_prov.get("pit_filtered")
            or f.get("as_of_utc")
            or f_prov.get("as_of_utc")
            or (as_of_utc is not None and str(as_of_utc).strip() != "")
        )
        pe_raw = _finite(f.get("pe_ttm"))
        if pe_raw is None and not block_live_valuation:
            pe_raw = _finite(q.get("pe_ratio"))
        pe_meta = pe_semantics(
            pe_raw,
            net_income=f.get("net_income"),
            asset_class=f.get("asset_class") or f.get("market") or q.get("market"),
        )
        pe_comparable = pe_meta["pe_ttm_comparable"]

        if pe_meta["pe_ttm_status"] == PE_MISSING:
            val_risk = cls.NEUTRAL_RISK
        elif pe_comparable is None:
            val_risk = cls.NEUTRAL_RISK
        elif pe_comparable > 60.0:
            val_risk = 85.0
        elif pe_comparable > 35.0:
            val_risk = 65.0
        elif pe_comparable > 20.0:
            val_risk = 45.0
        else:
            val_risk = 25.0

        asset_class = str(f.get("asset_class") or f.get("market") or q.get("market") or "").lower()
        is_crypto = asset_class == "crypto" or (
            "-" in str(symbol or "")
            and str(symbol or "").upper().endswith(("-USDT", "-USDC", "-USD", "-BTC"))
        )
        is_non_corporate = is_crypto or asset_class in NON_CORPORATE_ASSET_CLASSES

        # 4. Event Risk — real `next_earnings_days` proximity when available (SC-3)
        raw_earns = (
            None
            if is_non_corporate
            else (
                next_earnings_days
                if next_earnings_days is not None
                else f.get("next_earnings_days")
            )
        )
        earns_days: Optional[int] = None
        if raw_earns is not None and not isinstance(raw_earns, bool):
            try:
                d_val = int(raw_earns)
                if 0 <= d_val <= 180:
                    earns_days = d_val
            except (TypeError, ValueError):
                earns_days = None

        if earns_days is not None:
            if earns_days <= 3:
                event_risk = 90.0
            elif earns_days <= 7:
                event_risk = 80.0
            elif earns_days <= 14:
                event_risk = 65.0
            elif earns_days <= 30:
                event_risk = 45.0
            else:
                event_risk = 25.0
        else:
            event_risk = cls.NEUTRAL_EVENT_RISK

        # 5. Systemic Risk — real positive finite VIX only (INV-02)
        vix_val = _finite(market_vix)
        vix_available = vix_val is not None and vix_val > 0.0
        vix_used = vix_val if vix_available else None
        sys_risk = (
            round(min(98.0, max(15.0, (vix_used / 35.0) * 100.0)), 2)
            if vix_used is not None
            else cls.NEUTRAL_SYSTEMIC_RISK
        )

        # Optional measured beta (surfaced in provenance without distorting VIX sensitivity)
        beta_val = _finite(f.get("beta"))

        sub_scores: Dict[str, float] = {
            "volatility": vol_risk,
            "max_drawdown": dd_risk,
            "valuation_risk": val_risk,
            "event_risk": event_risk,
            "systemic_risk": sys_risk,
        }

        eff_weights = dict(weights)
        if is_non_corporate:
            eff_weights["valuation_risk"] = 0.0
            eff_weights["event_risk"] = 0.0
        elif pe_meta["pe_ttm_status"] != PE_APPLICABLE:
            eff_weights["valuation_risk"] = 0.0

        total_weight = sum(eff_weights[k] for k in sub_scores)
        if total_weight <= 0:
            total_weight = 1.0
        final_risk = sum(sub_scores[k] * eff_weights[k] for k in sub_scores) / total_weight

        unavailable: List[str] = []
        unavailable_input_keys: List[str] = []
        not_applicable_inputs: List[str] = []
        heuristic_components: List[str] = []
        assumptions: List[str] = []

        if not vol_available:
            unavailable.append("波动率（历史数据不足 20 根）")
            unavailable_input_keys.append("volatility")
            heuristic_components.append("volatility")
        if not dd_available:
            unavailable.append("最大回撤（历史数据不足 20 根）")
            unavailable_input_keys.append("max_drawdown")
            heuristic_components.append("max_drawdown")
        if is_non_corporate:
            not_applicable_inputs.extend(["valuation_risk", "event_risk"])
            assumptions.append(
                (
                    "加密现货不适用股票 PE 估值与季报事件风险（权重已自动归零并重分配至波动率、最大回撤与 VIX）"
                    if is_crypto
                    else "ETF、指数或基金没有单一经营公司的 PE 与季报事件，相关风险权重已自动归零并重分配"
                )
            )
        else:
            if pe_meta["pe_ttm_status"] == PE_MISSING:
                unavailable.append("PE 估值风险（PE 缺失，按中性 50 分处理）")
                unavailable_input_keys.append("valuation_risk")
                heuristic_components.append("valuation_risk")
                assumptions.append("PE 缺失，估值风险按中性 50 分处理")
            elif pe_meta["pe_ttm_status"] != PE_APPLICABLE:
                not_applicable_inputs.append("valuation_risk")
                assumptions.append(
                    f"PE {pe_meta['pe_ttm_label_zh']}，不作为可比估值倍数；估值风险权重归零并重分配"
                )
            if earns_days is None:
                unavailable.append("财报事件风险（未获取到未来财报日期，按中性 50 分处理）")
                unavailable_input_keys.append("event_risk")
                heuristic_components.append("event_risk")
                assumptions.append("未来财报日期缺失，事件风险按中性 50 分处理")
        if not vix_available:
            unavailable.append("系统性风险（VIX 报价缺失，按中性 50 分处理）")
            unavailable_input_keys.append("systemic_risk")
            heuristic_components.append("systemic_risk")
            assumptions.append("VIX 报价缺失，系统性风险按中性 50 分处理")

        measured_inputs: Dict[str, Any] = {
            "bars_count": bars_count,
            "pe_ratio": None if is_crypto else pe_comparable,
            "pe_ratio_raw": None if is_crypto else pe_raw,
            "vix": vix_used,
            "next_earnings_days": None if is_crypto else earns_days,
        }
        if beta_val is not None:
            measured_inputs["beta"] = round(beta_val, 3)

        trace = {
            "symbol": symbol,
            "method": METHOD,
            "annualized_volatility": round(ann_vol * 100.0, 2) if vol_available else None,
            "max_drawdown_observed": round(max_dd * 100.0, 2) if dd_available else None,
            "pe_ratio": None if is_crypto else pe_comparable,
            "pe_ratio_raw": None if is_crypto else pe_raw,
            "next_earnings_days": None if is_crypto else earns_days,
            "vix_benchmark": vix_used,
            "beta": round(beta_val, 3) if beta_val is not None else None,
            "components": sub_scores,
            "weights": {k: eff_weights[k] for k in sub_scores},
            **pe_meta,
        }

        if not unavailable:
            prov_status = (
                "NOT_APPLICABLE_CRYPTO"
                if is_crypto
                else ("NOT_APPLICABLE_ASSET" if is_non_corporate else "OK")
            )
        else:
            prov_status = "PARTIAL"
        limitations = (
            "加密现货风险评分基于真实历史年化波动率、最大回撤与跨市场 VIX 计算（PE 与季报日期不适用）。"
            if is_crypto and not unavailable
            else (
                "ETF、指数或基金风险评分基于真实历史波动率、最大回撤与跨市场 VIX 计算（公司 PE 与季报日期不适用）。"
                if is_non_corporate and not unavailable
                else (
                    "风险评分基于真实历史波动率、最大回撤、PE、财报临近天数与 VIX 计算；不含个股突发监管或黑天鹅事件。"
                    if not unavailable
                    else "部分风险输入缺失（见 unavailable_inputs），缺失分项已按中性 50 分处理。"
                )
            )
        )

        return {
            "score": round(final_risk, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": METHOD,
                "status": prov_status,
                "measured_inputs": measured_inputs,
                "pe_ratio": None if is_crypto else pe_comparable,
                "pe_ratio_raw": None if is_crypto else pe_raw,
                "heuristic_components": heuristic_components,
                "unavailable_inputs": unavailable,
                "unavailable_input_keys": unavailable_input_keys,
                "not_applicable_inputs": not_applicable_inputs,
                "not_applicable_input_keys": not_applicable_inputs,
                "assumptions": assumptions,
                "limitations": limitations,
                **pe_meta,
            },
        }
