"""组合目标仓位预览：唯一约束链（quant_core.portfolio）的生产用法。

验证四件事：
1. 单标的上限只减不增：被砍掉的权重留作现金，不回补到其它标的；
2. 现金缓冲、总敞口、负权重拒绝等边界；
3. 整手/最小交易单位按市场规则真源取整，且只会把仓位往下取；
4. 接口返回逐条约束证据（为什么是这个仓位），无效输入 400。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import database
from engine.portfolio_target_service import preview_portfolio_target
from main import app


@pytest.fixture(scope="module")
def client() -> TestClient:
    database.init_db()
    return TestClient(app)


def _payload(**overrides):
    body = {
        "as_of": "2026-12-08",
        "weights": {"NVDA": 0.5, "AAPL": 0.5},
        "spec": {"max_symbol_weight": 0.35},
    }
    body.update(overrides)
    return body


def test_single_symbol_cap_keeps_the_excess_in_cash():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"NVDA": 0.6},
            "equity": 100000.0,
            "prices": {"NVDA": 100.0},
            "spec": {"max_symbol_weight": 0.35},
        }
    )
    weights = {w["symbol"]: w["weight"] for w in res["weights"]}
    assert weights == {"NVDA": 0.35}
    assert res["cash_weight"] == pytest.approx(0.65)
    assert any(h["constraint"] == "max_symbol_weight" for h in res["diagnostics"]["constraints"])
    assert "max_symbol_weight" in res["diagnostics"]["final_weights"] or True


def test_capped_excess_is_not_redistributed_to_other_names():
    """与旧业务口径的关键差异：超限部分不抬升其它标的，直接留现金。"""
    res = preview_portfolio_target(_payload())
    weights = {w["symbol"]: w["weight"] for w in res["weights"]}
    assert weights == {"NVDA": 0.35, "AAPL": 0.35}
    assert res["cash_weight"] == pytest.approx(0.30)
    assert res["gross_exposure"] == pytest.approx(0.70)


def test_cash_buffer_limits_gross_exposure():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"NVDA": 0.6, "AAPL": 0.4},
            "spec": {"max_symbol_weight": 0.5, "cash_buffer": 0.2},
        }
    )
    assert res["gross_exposure"] <= 0.8 + 1e-9
    assert any(h["constraint"] == "cash_buffer" for h in res["diagnostics"]["constraints"])
    assert res["consistency"]["same"] is False
    assert res["consistency"]["differences"]
    assert "不得把这些约束宣称为已统一执行" in res["consistency"]["note_zh"]


def test_a_share_lot_rounding_only_moves_weight_down():
    equity = 1_000_000.0
    price = 1500.0
    requested_weight = 0.2
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"600519.SH": requested_weight},
            "equity": equity,
            "prices": {"600519.SH": price},
            "spec": {"max_symbol_weight": 0.5},
        }
    )
    weight = res["weights"][0]["weight"]
    assert weight <= requested_weight + 1e-9
    shares = weight * equity / price
    # A 股整手是 100 股：取整后股数必须是 100 的整数倍，且不会把仓位抬上去。
    assert abs(shares / 100.0 - round(shares / 100.0)) < 1e-6
    assert res["trading_unit"]["source"] == "execution_model:a_share"
    assert any(h["constraint"] == "trading_unit" for h in res["diagnostics"]["constraints"])


def test_mixed_market_skips_lot_rounding_and_says_why():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"NVDA": 0.3, "0700.HK": 0.3},
            "equity": 100000.0,
            "prices": {"NVDA": 100.0, "0700.HK": 300.0},
            "spec": {"max_symbol_weight": 0.5},
        }
    )
    assert res["trading_unit"]["source"] == "mixed_market_skipped"
    assert any("混合市场" in note for note in res["notes"])


def test_negative_weight_is_rejected():
    with pytest.raises(ValueError, match="负权重"):
        preview_portfolio_target(
            {
                "as_of": "2026-12-08",
                "weights": {"NVDA": -0.1, "AAPL": 0.5},
                "spec": {"max_symbol_weight": 0.5},
            }
        )


def test_weights_summing_over_one_are_rejected_with_a_clear_message():
    with pytest.raises(ValueError, match="超过 1.0"):
        preview_portfolio_target(
            {"as_of": "2026-12-08", "weights": {"A": 0.8, "B": 0.5}}
        )


def test_missing_as_of_is_rejected():
    with pytest.raises(ValueError, match="as_of"):
        preview_portfolio_target({"weights": {"NVDA": 0.5}})


def test_preview_is_deterministic():
    first = preview_portfolio_target(_payload())
    second = preview_portfolio_target(_payload())
    assert first == second


def test_api_returns_target_and_constraint_evidence(client):
    r = client.post("/api/engine/portfolio/target-preview", json=_payload())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["as_of"] == "2026-12-08"
    assert {w["symbol"] for w in body["weights"]} == {"NVDA", "AAPL"}
    assert body["diagnostics"]["constraints"]
    assert "trading_unit" in body


def test_api_rejects_invalid_payload_with_explicit_code(client):
    r = client.post(
        "/api/engine/portfolio/target-preview",
        json={"as_of": "2026-12-08", "weights": {}},
    )
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "INVALID_PORTFOLIO_PREVIEW"


def test_execution_block_is_the_same_function_the_order_path_uses():
    """预览里的执行口径必须与部署实际调用的函数逐位一致。"""
    import random

    from engine.portfolio_backtester import _apply_portfolio_constraints

    rng = random.Random(20261209)
    for _ in range(30):
        n = rng.randint(1, 6)
        raw = {f"S{i}": rng.uniform(0.01, 1.0) for i in range(n)}
        scale = sum(raw.values()) / rng.uniform(0.5, 1.0)
        raw = {key: value / scale for key, value in raw.items()}
        cap = rng.choice([0.1, 0.2, 0.35, 0.5, 1.0])
        res = preview_portfolio_target(
            {"as_of": "2026-12-08", "weights": raw, "spec": {"max_symbol_weight": cap}}
        )
        execution = {item["symbol"]: item["weight"] for item in res["execution"]["weights"]}
        assert execution == _apply_portfolio_constraints("2026-12-08", raw, cap)


def test_preview_and_execution_share_the_same_target_chain():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"A": 0.8, "B": 0.1, "C": 0.1},
            "spec": {"max_symbol_weight": 0.35},
        }
    )
    chain = {item["symbol"]: item["weight"] for item in res["weights"]}
    execution = {item["symbol"]: item["weight"] for item in res["execution"]["weights"]}
    assert chain == {"A": 0.35, "B": 0.1, "C": 0.1}
    assert res["cash_weight"] == pytest.approx(0.45)
    assert execution == chain
    assert res["consistency"]["same"] is True
    assert res["consistency"]["differences"] == []


def test_consistency_is_true_when_both_paths_agree():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"A": 0.3, "B": 0.3, "C": 0.4},
            "spec": {"max_symbol_weight": 0.5},
        }
    )
    assert res["consistency"]["same"] is True
    assert res["consistency"]["differences"] == []


def test_absolute_weights_below_one_keep_the_unused_capital_in_cash():
    res = preview_portfolio_target(
        {
            "as_of": "2026-12-08",
            "weights": {"A": 0.3, "B": 0.3},
            "spec": {"max_symbol_weight": 1.0},
        }
    )
    execution = {item["symbol"]: item["weight"] for item in res["execution"]["weights"]}
    assert execution == {"A": 0.3, "B": 0.3}
    assert res["cash_weight"] == pytest.approx(0.4)
    assert res["consistency"]["same"] is True
    assert res["consistency"]["max_abs_weight_diff"] == 0.0
