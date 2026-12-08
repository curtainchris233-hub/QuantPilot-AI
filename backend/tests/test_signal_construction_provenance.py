"""信号必须记录"这个仓位是按哪套组合口径算出来的"。

背景：部署下单用的是 normalize_and_cap_weights（归一 + 超限回补），而组合约束链是
"只减不增"。历史信号没有保存归一前的原始权重，事后无法精确重建；这条链路要保证：
1. 新信号写入构造口径（模型版本、上限、原始权重、是否回补）；
2. 拿不到原始权重时写 null，不推测；
3. 历史信号在页面明确显示"未记录口径"，而不是假装知道；
4. 换算法必须换版本号，避免历史被错误归因。
"""

from __future__ import annotations

from types import SimpleNamespace

from engine.deployments.deployment_runner import (
    build_construction_record,
    build_signal_5part_detail,
    serialize_formal_signal,
)
from quant_core.portfolio import NORMALIZATION_MODEL


def _sig(detail: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        signal_uid="sig_test_1",
        deployment_id=1,
        version_id=1,
        version_tag="v1",
        strategy_name_zh="测试策略",
        classification="RESEARCH_OBSERVE",
        symbol="NVDA",
        symbol_name="NVDA",
        market="US",
        timeframe="1d",
        bar_date="2026-12-08",
        valid_until_date="2026-12-18",
        action="ENTRY",
        prev_weight_pct=0.0,
        target_weight_pct=35.0,
        reference_price=130.0,
        price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
        invalidation_price=120.0,
        data_quality="VERIFIED",
        opportunity_status="ACTIVE",
        execution_status="NOT_REQUESTED",
        delivery_status="NOT_CONFIGURED",
        outcome_status="PENDING_WINDOW",
        entry_eval_price=None,
        ret_1d_pct=None,
        ret_5d_pct=None,
        ret_20d_pct=None,
        mfe_20d_pct=None,
        mae_20d_pct=None,
        reason_zh="测试原因",
        detail_json=__import__("json").dumps(detail or {}, ensure_ascii=False),
        created_at=None,
        updated_at=None,
    )


def test_construction_record_holds_model_cap_raw_weight_and_redistribution():
    record = build_construction_record(
        symbol="NVDA", raw_weights={"NVDA": 0.8, "AAPL": 0.1}, max_symbol_weight=0.35, regime_scale=0.9
    )
    assert record["model"] == NORMALIZATION_MODEL
    assert record["max_symbol_weight_pct"] == 35.0
    assert record["raw_weight_pct"] == 80.0
    assert record["regime_scale"] == 0.9
    assert record["redistributes_excess"] is True


def test_missing_raw_weight_is_recorded_as_null_not_guessed():
    record = build_construction_record(
        symbol="MSFT", raw_weights={}, max_symbol_weight=0.4
    )
    assert record["raw_weight_pct"] is None


def test_new_signal_exposes_construction_and_page_text():
    record = build_construction_record(
        symbol="NVDA", raw_weights={"NVDA": 0.8}, max_symbol_weight=0.35
    )
    sig = _sig({"construction": record, "estimated_qty": 10})
    detail = build_signal_5part_detail(sig, None, None)
    why = detail["why_triggered_zh"]
    assert NORMALIZATION_MODEL in why
    assert "原始 80.00% → 目标 35.00%" in why
    assert "超限回补" in why

    payload = serialize_formal_signal(sig)
    assert payload["construction"]["model"] == NORMALIZATION_MODEL
    assert payload["construction"]["raw_weight_pct"] == 80.0


def test_legacy_signal_without_construction_says_unknown():
    sig = _sig({})
    detail = build_signal_5part_detail(sig, None, None)
    assert "历史信号未记录口径" in detail["why_triggered_zh"]
    assert "无法事后精确重建" in detail["why_triggered_zh"]
    assert serialize_formal_signal(sig)["construction"] is None
