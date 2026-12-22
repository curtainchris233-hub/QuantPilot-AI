"""本地旧版评分所需的估值与修正项，仅供历史评分接口使用。"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


def _finite_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _stance_from_score(score: float) -> str:
    if score > 0.3:
        return "bullish"
    if score < -0.3:
        return "bearish"
    return "neutral"


def evaluate_consensus(
    fundamentals: Optional[Dict[str, Any]] = None,
    technicals: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Deterministic rule-grounded multi-school evaluation (zero hallucination)."""
    fund = fundamentals if isinstance(fundamentals, dict) else {}
    tech = technicals if isinstance(technicals, dict) else {}

    votes: List[Dict[str, Any]] = []

    roe = _finite_float(fund.get("roe"))
    fcf_rev = _finite_float(fund.get("fcf_to_revenue"))
    pe = _finite_float(fund.get("pe_ttm"))
    rev_yoy = _finite_float(fund.get("revenue_growth_yoy"))
    earn_yoy = _finite_float(fund.get("earnings_growth_yoy"))
    peg = _finite_float(fund.get("peg_ratio"))
    gm = _finite_float(fund.get("gross_margin"))
    om = _finite_float(fund.get("operating_margin"))
    dte = _finite_float(fund.get("debt_to_equity"))
    cr = _finite_float(fund.get("current_ratio"))

    # School A: Classic Value (ROE, FCF/Rev, PE)
    if roe is None and fcf_rev is None and pe is None:
        val_pts = 0.0
        votes.append(
            {
                "group": "A",
                "school": "A 经典价值",
                "status": "unavailable",
                "stance": "unavailable",
                "score": 0.0,
                "missing_inputs": ["roe", "fcf_to_revenue", "pe_ttm"],
            }
        )
    else:
        val_pts = 0.0
        missing_a: List[str] = []
        if roe is not None:
            if roe >= 0.15:
                val_pts += 1.0
            elif roe < 0.06:
                val_pts -= 1.0
        else:
            missing_a.append("roe")

        if fcf_rev is not None:
            if fcf_rev >= 0.12:
                val_pts += 0.8
            elif fcf_rev < 0.0:
                val_pts -= 0.7
        else:
            missing_a.append("fcf_to_revenue")

        if pe is not None:
            if 0.0 < pe <= 22.0:
                val_pts += 0.7
            elif pe > 55.0 or pe < 0.0:
                val_pts -= 0.8
        else:
            missing_a.append("pe_ttm")

        votes.append(
            {
                "group": "A",
                "school": "A 经典价值",
                "status": "partial" if missing_a else "measured",
                "stance": _stance_from_score(val_pts),
                "score": round(val_pts, 2),
                "missing_inputs": missing_a,
            }
        )

    # School B: Growth (Revenue YoY, Earnings YoY, PEG)
    if rev_yoy is None and earn_yoy is None and peg is None:
        grw_pts = 0.0
        votes.append(
            {
                "group": "B",
                "school": "B 成长投资",
                "status": "unavailable",
                "stance": "unavailable",
                "score": 0.0,
                "missing_inputs": ["revenue_growth_yoy", "earnings_growth_yoy", "peg_ratio"],
            }
        )
    else:
        grw_pts = 0.0
        missing_b: List[str] = []
        if rev_yoy is not None:
            if rev_yoy >= 0.20:
                grw_pts += 1.2
            elif rev_yoy >= 0.10:
                grw_pts += 0.6
            elif rev_yoy < 0.0:
                grw_pts -= 1.0
        else:
            missing_b.append("revenue_growth_yoy")

        if earn_yoy is not None:
            if earn_yoy >= 0.25:
                grw_pts += 0.7
            elif earn_yoy < -0.05:
                grw_pts -= 0.7
        else:
            missing_b.append("earnings_growth_yoy")

        if peg is not None:
            if 0.0 < peg <= 1.2:
                grw_pts += 0.5
            elif peg > 3.0 or peg < 0.0:
                grw_pts -= 0.5
        else:
            missing_b.append("peg_ratio")

        votes.append(
            {
                "group": "B",
                "school": "B 成长投资",
                "status": "partial" if missing_b else "measured",
                "stance": _stance_from_score(grw_pts),
                "score": round(grw_pts, 2),
                "missing_inputs": missing_b,
            }
        )

    # School E: Quality & Balance Sheet (Gross Margin, Operating Margin, D/E, Current Ratio)
    if gm is None and om is None and dte is None and cr is None:
        qual_pts = 0.0
        votes.append(
            {
                "group": "E",
                "school": "E 品质护城河",
                "status": "unavailable",
                "stance": "unavailable",
                "score": 0.0,
                "missing_inputs": ["gross_margin", "operating_margin", "debt_to_equity", "current_ratio"],
            }
        )
    else:
        qual_pts = 0.0
        missing_e: List[str] = []
        if gm is not None:
            if gm >= 0.45:
                qual_pts += 0.9
            elif gm < 0.18:
                qual_pts -= 0.7
        else:
            missing_e.append("gross_margin")

        if om is not None:
            if om >= 0.20:
                qual_pts += 0.5
            elif om < 0.0:
                qual_pts -= 0.6
        else:
            missing_e.append("operating_margin")

        if dte is not None:
            if dte <= 60.0:
                qual_pts += 0.5
            elif dte > 180.0:
                qual_pts -= 0.7
        else:
            missing_e.append("debt_to_equity")

        if cr is not None:
            if cr >= 1.5:
                qual_pts += 0.3
            elif cr < 0.8:
                qual_pts -= 0.4
        else:
            missing_e.append("current_ratio")

        votes.append(
            {
                "group": "E",
                "school": "E 品质护城河",
                "status": "partial" if missing_e else "measured",
                "stance": _stance_from_score(qual_pts),
                "score": round(qual_pts, 2),
                "missing_inputs": missing_e,
            }
        )

    inv_mod = max(-5.0, min(5.0, round(val_pts + grw_pts + qual_pts, 2)))

    # Technical Trend / Positioning modifier [-3.0, +3.0] — explicit is-not-None checks (SC-1)
    ma_bull_raw = tech.get("ma20_above_ma60")
    ma_bull: Optional[bool] = ma_bull_raw if isinstance(ma_bull_raw, bool) else None
    ret_20d = _finite_float(tech.get("return_20d"))
    vol_ratio = _finite_float(tech.get("volume_ratio_20d"))
    rsi_14 = _finite_float(tech.get("rsi_14"))
    macd_bull_raw = tech.get("macd_bullish")
    macd_bull: Optional[bool] = macd_bull_raw if isinstance(macd_bull_raw, bool) else None

    timing_mod = 0.0
    has_any_tech = any(
        x is not None for x in (ma_bull, ret_20d, vol_ratio, rsi_14, macd_bull)
    )
    if has_any_tech:
        if ma_bull is True and ret_20d is not None and ret_20d > 0.03:
            timing_mod += 1.5
        elif ma_bull is False and ret_20d is not None and ret_20d < -0.05:
            timing_mod -= 1.5

        if rsi_14 is not None and vol_ratio is not None and 48.0 <= rsi_14 <= 68.0 and vol_ratio >= 1.05:
            timing_mod += 1.0
        elif rsi_14 is not None and rsi_14 > 80.0:
            timing_mod -= 1.0

        if macd_bull is True:
            timing_mod += 0.5
        elif macd_bull is False and ret_20d is not None and ret_20d < 0.0:
            timing_mod -= 0.5

    timing_mod = max(-3.0, min(3.0, round(timing_mod, 2)))

    return {
        "investment_modifier": inv_mod,
        "timing_modifier": timing_mod,
        "source": "多维度规则综合评估（内置三派规则引擎）",
        "school_votes": votes,
        "timing_status": "measured" if has_any_tech else "unavailable",
    }

def calculate_valuation_digestion(
    pe_ttm: Optional[float],
    growth_rate: Optional[float],
    anchor_pe: float = 25.0,
) -> Dict[str, Any]:
    """Compute PEG and valuation digestion years with zero sentinel values.

    Rules (INV-02):
    - Missing or non-positive `pe_ttm` (or invalid `anchor_pe`) ->
      `digestion_years=None`, `peg=None`, `status="UNAVAILABLE"`.
    - `0 < pe_ttm <= anchor_pe` -> real `digestion_years=0.0` (no growth
      needed to reach the anchor PE).
    - `pe_ttm > anchor_pe`: requires `growth_rate > 0` to compute
      `log(pe_ttm / anchor_pe) / log(1 + growth_rate)`; otherwise returns
      `digestion_years=None`, `status="UNAVAILABLE"` (never `99.0` or
      fabricated `growth_rate=0.15`).
    - `peg` is computed only when `pe_ttm > 0` and `growth_rate > 0.01`;
      otherwise `None` (never `999.0`).
    """
    pe = _finite_float(pe_ttm)
    growth = _finite_float(growth_rate)
    anchor = _finite_float(anchor_pe)
    if anchor is None or anchor <= 0:
        anchor = 25.0

    if pe is None or pe <= 0:
        return {
            "pe_ttm": round(pe, 2) if pe is not None else None,
            "growth_rate": round(growth, 4) if growth is not None else None,
            "anchor_pe": round(anchor, 2),
            "peg": None,
            "digestion_years": None,
            "status": "UNAVAILABLE",
            "reason": "PE 缺失或非正数，无法计算估值消化年限与 PEG。",
        }

    peg: Optional[float] = None
    if growth is not None and growth > 0.01:
        peg = round(pe / (growth * 100.0), 2)

    if pe <= anchor:
        digestion_years: Optional[float] = 0.0
        if peg is not None and peg < 1.2:
            val_status = "ATTRACTIVE"
        else:
            val_status = "FAIR"
        return {
            "pe_ttm": round(pe, 2),
            "growth_rate": round(growth, 4) if growth is not None else None,
            "anchor_pe": round(anchor, 2),
            "peg": peg,
            "digestion_years": digestion_years,
            "status": val_status,
            "reason": None,
        }

    # pe > anchor
    if growth is None or growth <= 0:
        return {
            "pe_ttm": round(pe, 2),
            "growth_rate": round(growth, 4) if growth is not None else None,
            "anchor_pe": round(anchor, 2),
            "peg": None,
            "digestion_years": None,
            "status": "UNAVAILABLE",
            "reason": "当前 PE 高于锚定值且缺少正增速，无法测算估值消化年限。",
        }

    digestion_years = round(math.log(pe / anchor) / math.log(1.0 + growth), 2)
    if peg is not None and peg < 1.2:
        val_status = "ATTRACTIVE"
    elif peg is not None and peg <= 2.0:
        val_status = "FAIR"
    else:
        val_status = "PREMIUM"

    return {
        "pe_ttm": round(pe, 2),
        "growth_rate": round(growth, 4),
        "anchor_pe": round(anchor, 2),
        "peg": peg,
        "digestion_years": digestion_years,
        "status": val_status,
        "reason": None,
    }
