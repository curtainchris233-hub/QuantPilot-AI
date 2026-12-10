"""V2.0 W2：固定止损/目标常量必须在响应中明示口径，不能让固定规则看起来像结构分析。"""

from decision.plan_generator import TradePlanGenerator
from trend.planner import generate_structural_plan


def _bars(count: int = 20) -> list[dict]:
    out = []
    px = 100.0
    for i in range(count):
        px += 0.8
        out.append(
            {
                "date": f"2026-01-{i + 1:02d}",
                "open": round(px - 0.3, 2),
                "high": round(px + 0.9, 2),
                "low": round(px - 1.1, 2),
                "close": round(px, 2),
                "volume": 1_000_000,
            }
        )
    return out


def test_plan_generator_discloses_fixed_rule_parameters():
    plan = TradePlanGenerator.generate_plan(
        symbol="NVDA",
        current_price=150.0,
        scores={"investment_score": 60, "timing_score": 70, "risk_score": 40},
        portfolio_equity=100_000.0,
    )
    text = str(plan.get("rule_disclosure_zh") or "")
    assert plan["status"] == "PENDING"
    assert "固定参数" in text
    assert "5.5%" in text
    assert "2.0R" in text
    assert "3.5R" in text
    assert "非 AI" in text or "不是" in text


def test_plan_generator_discloses_even_when_price_or_equity_missing():
    no_price = TradePlanGenerator.generate_plan("NVDA", None, {})
    no_equity = TradePlanGenerator.generate_plan(
        "NVDA", 150.0, {"investment_score": 60, "timing_score": 70, "risk_score": 40}
    )
    for plan in (no_price, no_equity):
        assert "固定参数" in str(plan.get("rule_disclosure_zh") or "")


def test_structural_plan_discloses_rule_and_fallbacks():
    plan = generate_structural_plan(
        symbol="NVDA",
        currency="USD",
        primary_interval="1d",
        chanlun_data={"bars": _bars(20), "fractals": [], "strokes": [], "zhongshu": [], "signals": []},
        stage={"stance": "BULLISH", "stage_code": "BULL_TREND", "stage_label": "多头趋势"},
        resonance={"stance": "BULLISH"},
    )
    assert plan["direction"] == "LONG"
    disclosure = str(plan.get("rule_disclosure_zh") or "")
    assert "1%" in disclosure
    assert "2R" in disclosure
    # 没有结构高点/低点时必须披露使用了收盘价兜底
    assert "target_close_plus_5pct" in (plan.get("fallback_used") or [])
