"""研究立场与策略账本的一致性：确定性规则，不许"研报说多、信号说空"却无人提示。

这里只测纯函数（不联网）：
1. 立场三档规则与决策矩阵阈值同源；
2. 正式信号 / 研究观察严格区分；
3. 方向一致、方向冲突、研究中性、方向未标注、无信号五种状态；
4. 冲突时按更保守的一方表述，不强行统一。
"""

from __future__ import annotations

from research.service import _research_stance, _signal_consistency, _signal_direction


def _decision(level: str, **thresholds):
    base = {
        "level": level,
        "type": "DAILY_OBSERVATION",
        "thresholds": {
            "l2_min_investment": 75.0,
            "l2_min_timing": 68.0,
            "l2_max_risk": 45.0,
            "l1_max_risk_trigger": 75.0,
        },
    }
    base["thresholds"].update(thresholds)
    return base


def test_stance_follows_the_decision_matrix_thresholds():
    assert _research_stance(_decision("L1"), 90, 80, 30) == "BEARISH"
    assert _research_stance(_decision("L3"), 90, 80, 76) == "BEARISH"  # 风险触 L1 线
    assert _research_stance(_decision("L2"), 50, 50, 50) == "BULLISH"
    assert _research_stance(_decision("L3"), 76, 70, 40) == "BULLISH"  # 三项都过 L2 线
    assert _research_stance(_decision("L3"), 70, 70, 40) == "NEUTRAL"  # 投资差 5 分
    # 阈值可被配置改变，规则跟着变
    assert _research_stance(_decision("L3", l2_min_investment=60.0), 65, 70, 40) == "BULLISH"


def test_signal_direction_mapping():
    assert _signal_direction("ENTRY") == "LONG"
    assert _signal_direction("increase") == "LONG"
    assert _signal_direction("EXIT") == "EXIT"
    assert _signal_direction("REDUCE") == "EXIT"
    assert _signal_direction("HOLD") == "UNKNOWN"
    assert _signal_direction(None) == "UNKNOWN"


def test_ledger_failure_is_not_reported_as_no_signal():
    """账本读不到 ≠ 没有信号：前者只能说不可用，不能下"无信号"的结论。"""
    res = _signal_consistency("BULLISH", None, "OperationalError")
    assert res["status"] == "LEDGER_UNAVAILABLE"
    assert res["status_label_zh"] == "账本不可用"
    assert "OperationalError" in res["explanation_zh"]
    assert "不等同于「没有信号」" in res["explanation_zh"]
    assert res["formal_signal"] is None


def test_no_signal_is_reported_as_no_signal_not_as_aligned():
    res = _signal_consistency("BULLISH", None)
    assert res["status"] == "NO_FORMAL_SIGNAL"
    assert res["formal_signal"] is None
    assert res["formal"] is False
    assert "仅为研究观察" in res["explanation_zh"]


def test_formal_long_signal_aligns_with_bullish_research():
    res = _signal_consistency(
        "BULLISH",
        {"classification": "FORMAL", "action": "ENTRY", "bar_date": "2026-12-07", "strategy_name_zh": "趋势"},
    )
    assert res["status"] == "ALIGNED"
    assert res["formal"] is True
    assert res["formal_signal"]["direction"] == "LONG"
    assert "正式策略信号" in res["explanation_zh"]


def test_formal_long_signal_conflicts_with_bearish_research():
    res = _signal_consistency(
        "BEARISH",
        {"classification": "FORMAL", "action": "ENTRY", "bar_date": "2026-12-07"},
    )
    assert res["status"] == "CONFLICT"
    assert "方向相反" in res["explanation_zh"]
    assert "更保守" in res["explanation_zh"]


def test_bearish_research_aligns_with_exit_signal():
    res = _signal_consistency(
        "BEARISH",
        {"classification": "FORMAL", "action": "EXIT", "bar_date": "2026-12-07"},
    )
    assert res["status"] == "ALIGNED"


def test_research_observation_is_never_called_formal():
    res = _signal_consistency(
        "BULLISH",
        {"classification": "RESEARCH_OBSERVE", "action": "ENTRY", "bar_date": "2026-12-07"},
    )
    assert res["formal"] is False
    assert res["status"] == "ALIGNED"
    assert "研究观察信号" in res["explanation_zh"]
    assert "正式策略信号" not in res["explanation_zh"]


def test_neutral_research_does_not_confirm_a_directional_signal():
    res = _signal_consistency("NEUTRAL", {"classification": "FORMAL", "action": "ENTRY"})
    assert res["status"] == "RESEARCH_NEUTRAL"
    assert "未形成同向确认" in res["explanation_zh"]


def test_unknown_action_is_reported_instead_of_guessed():
    res = _signal_consistency("BULLISH", {"classification": "FORMAL", "action": "HOLD"})
    assert res["status"] == "UNKNOWN_DIRECTION"
