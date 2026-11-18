"""Decision layer tests.

These assert the *product semantics* of the decision layer, which are
deliberately conservative:

* L2 is a REVIEW candidate, not a buy order. The `type` string is
  `REVIEW_CANDIDATE` because every L2 alert requires a human to check price,
  position size and risk budget before anything is executed.
* Position sizing requires a real account equity. With no equity the plan
  must come back as `NO_EQUITY` with `suggested_shares = None` rather than
  inventing a share count from an assumed portfolio value.
"""

from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator


def test_decision_matrix_l2_review_candidate():
    scores = {"investment_score": 82.0, "timing_score": 75.0, "risk_score": 35.0}
    decision = DecisionMatrixEngine.evaluate("NVDA", scores)
    assert decision["level"] == "L2"
    # L2 must never be labelled as a buy signal.
    assert decision["type"] == "REVIEW_CANDIDATE"
    assert decision["action_required"] == "GENERATE_PLAN"
    assert decision["rationale_inputs"]["risk_score"] == 35.0


def test_decision_matrix_l1_risk_exit():
    scores = {"investment_score": 50.0, "timing_score": 40.0, "risk_score": 80.0}
    decision = DecisionMatrixEngine.evaluate("RISKY", scores)
    assert decision["level"] == "L1"
    assert decision["type"] == "RISK_EXIT"
    assert decision["urgency"] == "IMMEDIATE"


def test_decision_matrix_l3_watchlist_when_timing_missing():
    scores = {"investment_score": 80.0, "timing_score": 40.0, "risk_score": 30.0}
    decision = DecisionMatrixEngine.evaluate("MSFT", scores)
    assert decision["level"] == "L3"
    assert decision["type"] == "WATCHLIST_AWAITING_TIMING"


def test_trade_plan_levels_from_real_price():
    scores = {"investment_score": 80.0, "timing_score": 75.0, "risk_score": 30.0}
    plan = TradePlanGenerator.generate_plan("NVDA", 150.0, scores)
    assert plan["symbol"] == "NVDA"
    # Stop must sit below entry, targets above, and the payoff must meet 2:1.
    assert plan["stop_loss"] < 150.0
    assert plan["target_1"] > 150.0
    assert plan["target_2"] > plan["target_1"]
    assert plan["risk_reward_ratio"] >= 2.0


def test_trade_plan_never_sizes_without_equity():
    """No account equity -> no invented share count."""
    scores = {"investment_score": 80.0, "timing_score": 75.0, "risk_score": 30.0}
    plan = TradePlanGenerator.generate_plan("NVDA", 150.0, scores)
    assert plan["status"] == "NO_EQUITY"
    assert plan["suggested_shares"] is None
    assert plan["max_risk_dollars"] is None
    assert plan["reason"]


def test_trade_plan_sizes_with_equity():
    scores = {"investment_score": 80.0, "timing_score": 75.0, "risk_score": 30.0}
    plan = TradePlanGenerator.generate_plan("NVDA", 150.0, scores, portfolio_equity=100_000.0)
    assert plan["status"] == "PENDING"
    assert plan["suggested_shares"] > 0
    # Position must respect the 15% single-name cap.
    assert plan["estimated_allocation"] <= plan["position_cap_dollars"] + 0.01


def test_trade_plan_unavailable_without_price():
    plan = TradePlanGenerator.generate_plan("ZZZZZ", None, {})
    assert plan["status"] == "UNAVAILABLE"
    assert plan["entry_price"] is None
    assert plan["suggested_shares"] is None
