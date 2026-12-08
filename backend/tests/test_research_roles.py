"""六维研究角色：独立判断、允许矛盾、缺数据不装懂。

这些角色是确定性的规则判断（不调用 LLM），必须满足：
1. 每个角色只消费真实输入，缺失就写进 missing，不补 0；
2. 基本面、估值、趋势、量价、波动能给出明确方向；
3. 事件角色没有日期/新闻时明确写"不给出方向"；
4. 方向相反时必须出现在 conflicts 里，并在 summary 里点名；
5. 全空输入不崩，所有角色都是中性 + 低置信度。
"""

from __future__ import annotations

import pytest

from research.service import derive_research_roles


def _score_res(
    *,
    risk_score: float = 40.0,
    inv: dict | None = None,
    tim: dict | None = None,
    rsk: dict | None = None,
) -> dict:
    return {
        "risk_score": risk_score,
        "provenance": {
            "investment": {"measured_inputs": inv or {}},
            "timing": {"measured_inputs": tim or {}},
            "risk": {"measured_inputs": rsk or {}},
        },
    }


STRONG_INV = {
    "gross_margin": 0.5,
    "operating_margin": 0.25,
    "roe": 0.25,
    "revenue_growth_yoy": 0.3,
    "earnings_growth_yoy": 0.35,
    "debt_to_equity": 40.0,
    "current_ratio": 2.0,
    "fcf_to_revenue": 0.2,
    "pe_ttm": 12.0,
}
WEAK_INV = {
    "gross_margin": 0.05,
    "operating_margin": -0.02,
    "roe": 0.01,
    "revenue_growth_yoy": -0.1,
    "earnings_growth_yoy": -0.2,
    "debt_to_equity": 180.0,
    "current_ratio": 0.8,
    "fcf_to_revenue": -0.05,
    "pe_ttm": 60.0,
}
UP_TREND = {
    "ma20": 110.0,
    "ma60": 100.0,
    "return_60d": 0.2,
    "macd_bullish": True,
    "volume_ratio_20d": 1.3,
    "return_20d": 0.05,
    "macd_hist_pct": 0.01,
}
DOWN_TREND = {
    "ma20": 90.0,
    "ma60": 100.0,
    "return_60d": -0.2,
    "macd_bullish": False,
    "volume_ratio_20d": 1.6,
    "return_20d": -0.05,
    "macd_hist_pct": -0.02,
}


def _roles(res: dict) -> dict[str, dict]:
    return {item["role"]: item for item in res["roles"]}


def test_strong_fundamentals_and_uptrend_are_bullish():
    res = derive_research_roles(
        score_res=_score_res(inv=STRONG_INV, tim=UP_TREND, rsk={"next_earnings_days": 30}),
        indicators={"close": 120.0, "annual_volatility_60d": 0.2},
        digestion={"pe_ttm": 12.0, "peg": 0.8, "digestion_years": 0.5, "status": "ATTRACTIVE"},
        fundamentals={},
    )
    roles = _roles(res)
    assert roles["fundamentals"]["stance"] == "BULLISH"
    assert roles["trend"]["stance"] == "BULLISH"
    assert roles["valuation"]["stance"] == "BULLISH"
    assert roles["volume"]["stance"] == "BULLISH"
    assert roles["volatility"]["stance"] == "BULLISH"
    assert roles["events"]["stance"] == "NEUTRAL"  # 有日期但无方向
    assert res["conflicts"] == []


def test_weak_fundamentals_and_downtrend_are_bearish():
    res = derive_research_roles(
        score_res=_score_res(risk_score=80.0, inv=WEAK_INV, tim=DOWN_TREND),
        indicators={"close": 80.0},
        digestion={"pe_ttm": 60.0, "peg": 3.0, "digestion_years": 5.0, "status": "EXPENSIVE"},
        fundamentals={},
    )
    roles = _roles(res)
    assert roles["fundamentals"]["stance"] == "BEARISH"
    assert roles["trend"]["stance"] == "BEARISH"
    assert roles["valuation"]["stance"] == "BEARISH"
    assert roles["volatility"]["stance"] == "BEARISH"


def test_opposite_roles_are_reported_as_conflicts_not_averaged_away():
    res = derive_research_roles(
        score_res=_score_res(inv=STRONG_INV, tim=DOWN_TREND),
        indicators={"close": 80.0},
        digestion={"pe_ttm": 12.0, "peg": 0.8, "digestion_years": 0.5},
        fundamentals={},
    )
    roles = _roles(res)
    assert roles["fundamentals"]["stance"] == "BULLISH"
    assert roles["trend"]["stance"] == "BEARISH"
    assert res["conflicts"], "方向相反必须出现在 conflicts"
    first = res["conflicts"][0]
    assert {first["role_a"], first["role_b"]} == {"fundamentals", "trend"}
    assert "方向相反" in first["summary_zh"]
    assert "主要冲突" in res["summary_zh"]


def test_missing_valuation_inputs_are_declared():
    res = derive_research_roles(
        score_res=_score_res(inv={"gross_margin": 0.4}, tim={}, rsk={}),
        indicators={},
        digestion={},
        fundamentals={},
    )
    valuation = _roles(res)["valuation"]
    assert valuation["stance"] == "NEUTRAL"
    assert valuation["confidence"] == "LOW"
    assert "PE(TTM)" in valuation["missing"]


def test_events_role_never_invents_a_direction():
    res = derive_research_roles(
        score_res=_score_res(),
        indicators={},
        digestion={},
        fundamentals={},
    )
    events = _roles(res)["events"]
    assert events["stance"] == "NEUTRAL"
    assert "下次财报日期" in events["missing"]
    assert "不给出方向" in (events["note_zh"] or "")


@pytest.mark.parametrize(("risk", "expected"), [(30.0, "BULLISH"), (80.0, "BEARISH")])
def test_volatility_role_is_inverse_of_risk_score(risk, expected):
    res = derive_research_roles(
        score_res=_score_res(risk_score=risk),
        indicators={},
        digestion={},
        fundamentals={},
    )
    assert _roles(res)["volatility"]["stance"] == expected


def test_empty_inputs_do_not_crash_and_stay_neutral():
    res = derive_research_roles(
        score_res={"provenance": {}},
        indicators={},
        digestion={},
        fundamentals={},
    )
    assert len(res["roles"]) == 6
    assert all(role["stance"] == "NEUTRAL" for role in res["roles"])
    assert all(role["confidence"] == "LOW" for role in res["roles"])
