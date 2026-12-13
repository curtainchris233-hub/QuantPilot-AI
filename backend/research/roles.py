"""六维研究角色（确定性规则，不调用 LLM）。

基本面 / 估值 / 趋势 / 量价 / 事件 / 波动各自独立判断，允许相互矛盾；
结论只做研究参考，不参与仓位与下单。被研究简报与交易机会共用，避免两处口径漂移。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from scoring.financial_semantics import PE_STATUS_LABELS_ZH, classify_pe


# ---------------------------------------------------------------------------
# 六维研究角色（确定性）：基本面 / 估值 / 趋势 / 量价 / 事件 / 波动
# ---------------------------------------------------------------------------
# 产品要求：不同研究角色基于结构化事实独立判断，允许相互矛盾，不强制达成一致。
# 这些角色不调用 LLM，只做可复现的规则判断；每条结论都能指回真实输入或明确说"缺数据"。

_ROLE_LABELS: Dict[str, str] = {
    "fundamentals": "基本面与财务质量",
    "valuation": "估值与成长预期",
    "trend": "趋势与价格结构",
    "volume": "成交量与资金行为",
    "events": "事件与新闻信息",
    "volatility": "波动率与风险敞口",
}

_STANCE_TEXT: Dict[str, str] = {"BULLISH": "偏多", "NEUTRAL": "中性", "BEARISH": "偏空"}


def _band(
    value: Any,
    thresholds: List[tuple[float, float]],
    *,
    higher_is_better: bool = True,
    positive_only: bool = False,
    min_value: Optional[float] = None,
) -> Optional[float]:
    """按阈值给 0..1 分；value 缺失或不满足有效性下限时返回 None。

    - higher_is_better=True：阈值从高到低，返回第一个"value >= threshold"的分；
    - higher_is_better=False：阈值从低到高，返回第一个"value <= threshold"的分（越低越好）；
    - positive_only=True：value <= 0 返回 None（防止亏损负 PE 被误判为低估值看多）。
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if positive_only and number <= 0.0:
        return None
    if min_value is not None and number < min_value:
        return None
    if higher_is_better:
        for threshold, score in thresholds:
            if number >= threshold:
                return score
    else:
        for threshold, score in thresholds:
            if number <= threshold:
                return score
    return 0.0


def _avg(values: List[Optional[float]]) -> Optional[float]:
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return sum(usable) / len(usable)


def _role_entry(
    role: str,
    score: Optional[float],
    points: List[str],
    missing: List[str],
    evidence_refs: List[str],
    *,
    note_zh: Optional[str] = None,
) -> Dict[str, Any]:
    if score is None:
        stance = "NEUTRAL"
        confidence = "LOW"
    else:
        stance = "BULLISH" if score >= 0.67 else ("BEARISH" if score <= 0.34 else "NEUTRAL")
        confidence = "HIGH" if (not missing and len(points) >= 2) else ("MEDIUM" if len(missing) <= 2 else "LOW")
    return {
        "role": role,
        "label_zh": _ROLE_LABELS[role],
        "stance": stance,
        "stance_label_zh": _STANCE_TEXT[stance],
        "score": round(score, 4) if score is not None else None,
        "confidence": confidence,
        "points": points,
        "missing": missing,
        "evidence_refs": evidence_refs,
        "note_zh": note_zh,
    }


def derive_research_roles(
    *,
    score_res: Dict[str, Any],
    indicators: Dict[str, Any],
    digestion: Dict[str, Any],
    fundamentals: Dict[str, Any],
) -> Dict[str, Any]:
    """把真实输入拆成六个角色的独立判断，并显式列出互相矛盾之处。"""
    prov = score_res.get("provenance") or {}
    inv_inputs = (prov.get("investment") or {}).get("measured_inputs") or {}
    tim_inputs = (prov.get("timing") or {}).get("measured_inputs") or {}
    rsk_inputs = (prov.get("risk") or {}).get("measured_inputs") or {}

    roles: List[Dict[str, Any]] = []

    # 1) 基本面与财务质量
    fund_checks = [
        ("毛利率", _band(inv_inputs.get("gross_margin"), [(0.4, 1.0), (0.2, 0.5)])),
        ("营业利润率", _band(inv_inputs.get("operating_margin"), [(0.15, 1.0), (0.05, 0.5)])),
        ("ROE", _band(inv_inputs.get("roe"), [(0.15, 1.0), (0.08, 0.5)])),
        ("营收同比", _band(inv_inputs.get("revenue_growth_yoy"), [(0.10, 1.0), (0.0, 0.5)])),
        ("净利同比", _band(inv_inputs.get("earnings_growth_yoy"), [(0.10, 1.0), (0.0, 0.5)])),
        ("资产负债率", _band(inv_inputs.get("debt_to_equity"), [(50.0, 1.0), (100.0, 0.5)], higher_is_better=False)),
        ("流动比率", _band(inv_inputs.get("current_ratio"), [(1.5, 1.0), (1.0, 0.5)])),
        ("自由现金流/营收", _band(inv_inputs.get("fcf_to_revenue"), [(0.10, 1.0), (0.0, 0.5)])),
    ]
    fund_scores = {name: value for name, value in fund_checks}
    fund_missing = [name for name, value in fund_checks if value is None]
    fund_points = []
    for name, key in (("毛利率", "gross_margin"), ("ROE", "roe"), ("营收同比", "revenue_growth_yoy")):
        raw = inv_inputs.get(key)
        if raw is not None:
            fund_points.append(f"{name} {float(raw) * 100:.1f}%")
    roles.append(
        _role_entry(
            "fundamentals",
            _avg(list(fund_scores.values())),
            fund_points,
            fund_missing,
            ["E2", "E3"],
        )
    )

    # 2) 估值与成长预期（亏损/零利润/非正 PE 严禁按低估值看多评分！）
    raw_pe = inv_inputs.get("pe_ttm", digestion.get("pe_ttm"))
    pe_status, pe = classify_pe(
        raw_pe,
        net_income=(fundamentals or {}).get("net_income"),
        asset_class=(fundamentals or {}).get("asset_class"),
    )
    raw_peg = digestion.get("peg", inv_inputs.get("peg_ratio"))
    peg_band = _band(raw_peg, [(1.0, 1.0), (2.0, 0.5)], higher_is_better=False, positive_only=True)
    digestion_years = digestion.get("digestion_years")
    val_checks = {
        "PE(TTM)": _band(
            pe,
            [(15.0, 1.0), (25.0, 0.25), (40.0, 0.0)],
            higher_is_better=False,
            positive_only=True,
        ),
        "PEG": peg_band,
        "估值消化年限": _band(
            digestion_years,
            [(1.0, 1.0), (3.0, 0.5)],
            higher_is_better=False,
            min_value=0.0,
        ),
    }
    val_missing = [name for name, value in val_checks.items() if value is None]
    val_points = []
    if pe is not None:
        val_points.append(f"PE(TTM) {float(pe):.1f}x")
    elif raw_pe is not None:
        val_points.append(f"PE(TTM) {PE_STATUS_LABELS_ZH.get(pe_status, '不适用')}")
    if peg_band is not None and raw_peg is not None:
        val_points.append(f"PEG {float(raw_peg):.2f}")
    if digestion.get("status"):
        val_points.append(f"估值消化状态 {digestion.get('status')}")
    val_note = (
        f"PE(TTM) {PE_STATUS_LABELS_ZH.get(pe_status, '不适用')}，已排除在低估值打分之外。"
        if (raw_pe is not None and pe is None)
        else None
    )
    roles.append(
        _role_entry(
            "valuation",
            _avg(list(val_checks.values())),
            val_points,
            val_missing,
            ["E3"],
            note_zh=val_note,
        )
    )

    # 3) 趋势与价格结构
    close = indicators.get("close")
    ma20 = tim_inputs.get("ma20")
    ma60 = tim_inputs.get("ma60")
    trend_checks: Dict[str, Optional[float]] = {
        "价格>MA20": None,
        "MA20>MA60": None,
        "60日收益": _band(tim_inputs.get("return_60d"), [(0.0, 1.0)], higher_is_better=True),
        "MACD 多头": None,
    }
    if close is not None and ma20 is not None:
        trend_checks["价格>MA20"] = 1.0 if float(close) > float(ma20) else 0.0
    if ma20 is not None and ma60 is not None:
        trend_checks["MA20>MA60"] = 1.0 if float(ma20) > float(ma60) else 0.0
    macd_bullish = tim_inputs.get("macd_bullish")
    if isinstance(macd_bullish, bool):
        trend_checks["MACD 多头"] = 1.0 if macd_bullish else 0.0
    trend_missing = [name for name, value in trend_checks.items() if value is None]
    trend_points = []
    if close is not None and ma20 is not None and ma60 is not None:
        trend_points.append(f"现价 {float(close):.2f} vs MA20 {float(ma20):.2f} / MA60 {float(ma60):.2f}")
    if tim_inputs.get("return_60d") is not None:
        trend_points.append(f"60日收益 {float(tim_inputs['return_60d']) * 100:+.1f}%")
    roles.append(
        _role_entry("trend", _avg(list(trend_checks.values())), trend_points, trend_missing, ["E1"])
    )

    # 4) 成交量与资金行为
    vol_checks: Dict[str, Optional[float]] = {
        "量比": None,
        "MACD 柱": _band(tim_inputs.get("macd_hist_pct"), [(0.0, 1.0)]),
    }
    volume_ratio = tim_inputs.get("volume_ratio_20d")
    ret20 = tim_inputs.get("return_20d")
    if volume_ratio is not None and ret20 is not None:
        vr = float(volume_ratio)
        r20 = float(ret20)
        if vr >= 1.2 and r20 > 0:
            vol_checks["量比"] = 1.0
        elif vr >= 1.5 and r20 < 0:
            vol_checks["量比"] = 0.0  # 放量下跌
        else:
            vol_checks["量比"] = 0.5
    vol_missing = [name for name, value in vol_checks.items() if value is None]
    vol_points = []
    if volume_ratio is not None:
        vol_points.append(f"量比(5/20) {float(volume_ratio):.2f}")
    if ret20 is not None:
        vol_points.append(f"20日涨跌 {float(ret20) * 100:+.1f}%")
    roles.append(_role_entry("volume", _avg(list(vol_checks.values())), vol_points, vol_missing, ["E1"]))

    # 5) 事件与新闻信息（缺数据就明说，不编事件）
    earnings_days = rsk_inputs.get("next_earnings_days")
    event_points: List[str] = []
    event_missing: List[str] = []
    if earnings_days is not None:
        days = float(earnings_days)
        event_points.append(f"距下次财报 {days:.0f} 天")
        event_note = "财报临近，方向不确定，事件角色只提示不确定性。" if days <= 7 else None
        event_score = 0.5
    else:
        event_missing = ["下次财报日期", "新闻/公告"]
        event_note = "未取得财报日期与新闻数据，本角色不给出方向。"
        event_score = None
    roles.append(
        _role_entry("events", event_score, event_points, event_missing, ["E5"], note_zh=event_note)
    )

    # 6) 波动率与风险敞口（风险分越低越安全）
    risk_score = score_res.get("risk_score")
    vol_score = None
    if risk_score is not None:
        vol_score = max(0.0, min(1.0, (75.0 - float(risk_score)) / 50.0))
    vol_points = []
    if risk_score is not None:
        vol_points.append(f"风险评分 {float(risk_score):.1f}/100")
    if indicators.get("annual_volatility_60d") is not None:
        vol_points.append(f"60日年化波动 {float(indicators['annual_volatility_60d']) * 100:.1f}%")
    if rsk_inputs.get("vix") is not None:
        vol_points.append(f"VIX {float(rsk_inputs['vix']):.1f}")
    roles.append(
        _role_entry(
            "volatility",
            vol_score,
            vol_points,
            [] if risk_score is not None else ["风险评分"],
            ["E5"],
        )
    )

    # 冲突：只报"方向相反"，不强行统一
    conflicts: List[Dict[str, Any]] = []
    for i in range(len(roles)):
        for j in range(i + 1, len(roles)):
            a, b = roles[i], roles[j]
            if {a["stance"], b["stance"]} == {"BULLISH", "BEARISH"}:
                conflicts.append(
                    {
                        "role_a": a["role"],
                        "role_a_label_zh": a["label_zh"],
                        "role_b": b["role"],
                        "role_b_label_zh": b["label_zh"],
                        "summary_zh": (
                            f"{a['label_zh']}判{a['stance_label_zh']}，"
                            f"{b['label_zh']}判{b['stance_label_zh']}：两者方向相反，"
                            "按更保守的一方处理，不强制统一。"
                        ),
                    }
                )
    summary_parts = [f"{role['label_zh']}{role['stance_label_zh']}" for role in roles]
    summary_zh = "六维角色：" + "、".join(summary_parts) + "。"
    if conflicts:
        summary_zh += " 主要冲突：" + conflicts[0]["summary_zh"]

    return {
        "roles": roles,
        "conflicts": conflicts[:3],
        "summary_zh": summary_zh,
        "methods": "确定性规则（阈值与输入见各角色 points/missing）；不调用 LLM，不做仓位决策。",
    }
