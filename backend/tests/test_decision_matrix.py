import pytest
from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator

def test_decision_matrix_l2_opportunity():
    scores = {
        "investment_score": 82.0,
        "timing_score": 75.0,
        "risk_score": 35.0
    }
    decision = DecisionMatrixEngine.evaluate("NVDA", scores)
    assert decision["level"] == "L2"
    assert decision["type"] == "BUY_OPPORTUNITY"

def test_decision_matrix_l1_risk_exit():
    scores = {
        "investment_score": 50.0,
        "timing_score": 40.0,
        "risk_score": 80.0
    }
    decision = DecisionMatrixEngine.evaluate("RISKY", scores)
    assert decision["level"] == "L1"
    assert decision["type"] == "RISK_EXIT"

def test_trade_plan_generator():
    scores = {"investment_score": 80.0, "timing_score": 75.0, "risk_score": 30.0}
    plan = TradePlanGenerator.generate_plan("NVDA", 150.0, scores)
    assert plan["symbol"] == "NVDA"
    assert plan["risk_reward_ratio"] >= 2.0
    assert plan["stop_loss"] < 150.0
    assert plan["target_1"] > 150.0
    assert plan["suggested_shares"] > 0
