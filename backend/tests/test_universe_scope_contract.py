"""统一股票池范围契约回归（QP：同一条规则必须只有一个范围）。

修复前的真实缺陷：
- 策略条件试算 40 只、条件提醒 40 只、同步回测 35 只、后台回测 120 只、模拟运行 45 只，
  同一个规则在不同页面会看到不同的标的集合，第 36 / 41 / 46 / 121 只可能命中却从未被计算；
- 超限时静默截断，标题仍写「全部自选池」，用户无法核实到底算了多少只；
- 行情缺失、预热不足与真实零命中都被显示成「没有符合条件的标的」。

修复后的规则：
1. 范围写在规则里（scope_mode / scope_limit），各入口必须照做，超出能力上限明确拒绝；
2. 请求数、去重数、实际计算数、缺失数、限额排除数全部返回；
3. 无数据、预热不足、真实零命中三种状态必须可区分。
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from engine.dsl_compiler import DslSyntaxError, compile_strategy_dsl
from engine.strategy_dsl_snapshot import evaluate_dsl_snapshot
from engine.universe_scope import (
    DEFAULT_SCOPE_LIMIT,
    MAX_SCOPE_LIMIT,
    SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED,
    ScopeLimitExceeded,
    resolve_scope_for_spec,
    resolve_universe_scope,
)
from engine.universe_resolver import resolve_universe

SPEC = {
    "name_zh": "范围契约测试策略",
    "filter": "ret_20d > 0.5",
    "order_by": "rank(ret_20d)",
    "top_n": 5,
    "rebalance": "weekly",
    "weight_scheme": "equal",
}


def _custom(n: int) -> list[str]:
    return [f"SYM{i:03d}" for i in range(n)]


def _bars(n: int = 60, *, base: float = 100.0, jump_last: float = 0.0) -> list[dict]:
    bars: list[dict] = []
    price = base
    start = date(2026, 1, 1)
    for i in range(n):
        price *= 1.001
        close = price * (1.0 + (jump_last if i == n - 1 else 0.0))
        bars.append(
            {
                "date": f"{(start + timedelta(days=i)).isoformat()} 15:00:00",
                "open": close * 0.99,
                "high": close * 1.01,
                "low": close * 0.98,
                "close": close,
                "volume": 1000.0 + i,
            }
        )
    return bars


def _bars_map(symbols, *, jump_symbol: str | None = None, bars: int = 60) -> dict:
    return {
        sym: _bars(bars, jump_last=0.6 if sym == jump_symbol else 0.0)
        for sym in symbols
    }


# ---------------------------------------------------------------- scope counts


def test_declared_scope_reports_requested_normalized_resolved_and_excluded():
    scope = resolve_universe_scope(custom_symbols=_custom(120), scope_limit=40)
    assert scope.scope_mode == SCOPE_MODE_LIMITED
    assert scope.requested_limit == 40
    assert scope.raw_count == 120
    assert scope.normalized_count == 120
    assert scope.resolved_count == 40
    assert scope.excluded_by_limit == 80
    assert scope.truncated is True
    assert "显式限制前 40 / 共 120 只" in scope.label_zh
    assert "因限额排除 80 只" in scope.scope_statement_zh

    data = scope.to_dict()
    assert data["members"] == _custom(40)
    assert data["members_hash"] == scope.members_hash
    assert data["scope_id"] == scope.members_hash[:16]


def test_duplicates_are_counted_instead_of_hidden():
    scope = resolve_universe_scope(custom_symbols=["AAPL", "aapl", "MSFT", "MSFT", "NVDA"])
    assert scope.raw_count == 5
    assert scope.normalized_count == 3
    assert scope.resolved_count == 3
    assert scope.excluded_by_limit == 0
    assert scope.truncated is False
    assert scope.members == ("AAPL", "MSFT", "NVDA")


def test_full_scope_within_ceiling_computes_everything():
    scope = resolve_universe_scope(
        custom_symbols=_custom(120),
        scope_mode=SCOPE_MODE_FULL,
        ceiling=120,
    )
    assert scope.resolved_count == 120
    assert scope.excluded_by_limit == 0
    assert scope.truncated is False
    assert "全量范围" in scope.scope_statement_zh


def test_full_scope_over_ceiling_is_refused_not_truncated():
    with pytest.raises(ScopeLimitExceeded) as exc:
        resolve_universe_scope(
            custom_symbols=_custom(121),
            scope_mode=SCOPE_MODE_FULL,
            ceiling=120,
        )
    assert exc.value.code == "SCOPE_LIMIT_EXCEEDED"
    assert exc.value.detail["normalized_count"] == 121
    assert exc.value.detail["capability_ceiling"] == 120


def test_limited_scope_over_ceiling_is_refused():
    with pytest.raises(ScopeLimitExceeded) as exc:
        resolve_universe_scope(custom_symbols=_custom(200), scope_limit=121, ceiling=120)
    assert exc.value.detail["requested_limit"] == 121


def test_product_ceiling_is_explicit_and_bounded():
    assert 35 <= DEFAULT_SCOPE_LIMIT <= MAX_SCOPE_LIMIT
    assert MAX_SCOPE_LIMIT <= 500, "能力上限必须是一个可核实的常量，不能无限放大"


# ------------------------------------------------------- the 36 / 41 / 46 bug


@pytest.mark.parametrize("position", [36, 41, 46])
def test_symbol_at_position_36_41_46_is_found_when_scope_is_declared(position):
    """第 36 / 41 / 46 只曾经因为各入口硬编码上限而永远不会被计算。"""
    symbols = _custom(60)
    target = symbols[position - 1]
    bars_map = _bars_map(symbols, jump_symbol=target)

    scope = resolve_universe_scope(custom_symbols=symbols, scope_limit=60, ceiling=60)
    snapshot = evaluate_dsl_snapshot(
        SPEC,
        symbols=scope.members,
        name_map={},
        bars_map=bars_map,
        universe_ref=scope.normalized_ref,
        universe_label_zh=scope.label_zh,
        universe_scope=scope.to_dict(),
    )
    selected = [row["symbol"] for row in snapshot["selected"]]
    assert selected == [target], snapshot["selected"]
    assert snapshot["passed_filter_count"] == 1
    assert snapshot["coverage"]["symbols_evaluated"] == 60
    assert snapshot["result_status"] == "OK"

    # 旧的 35 只硬编码上限会漏掉这只标的，且把漏掉说成「没有命中」。
    legacy = evaluate_dsl_snapshot(
        SPEC,
        symbols=symbols[:35],
        name_map={},
        bars_map=bars_map,
        universe_ref="custom",
        universe_label_zh="旧口径",
    )
    assert legacy["passed_filter_count"] == 0
    assert "真实零命中" in (legacy["zero_hit_reason_zh"] or "")
    assert legacy["coverage"]["symbols_evaluated"] == 35


def test_same_declared_scope_gives_identical_selection_in_two_entries():
    """扫描与提醒走同一份范围时，入选与排名必须完全一致。"""
    symbols = _custom(50)
    bars_map = _bars_map(symbols, jump_symbol=symbols[44])
    spec_json = json.dumps({**SPEC, "scope_mode": SCOPE_MODE_LIMITED, "scope_limit": 50})

    scope_a = resolve_scope_for_spec(spec_json, custom_symbols=symbols, ceiling=60)
    scope_b = resolve_scope_for_spec(spec_json, custom_symbols=symbols, ceiling=60)
    assert scope_a.members_hash == scope_b.members_hash
    assert scope_a.members == scope_b.members

    def _run(scope):
        return evaluate_dsl_snapshot(
            spec_json,
            symbols=scope.members,
            name_map={},
            bars_map=bars_map,
            universe_ref=scope.normalized_ref,
            universe_label_zh=scope.label_zh,
            universe_scope=scope.to_dict(),
        )

    first, second = _run(scope_a), _run(scope_b)
    assert [(r["symbol"], r["rank"], r["score"]) for r in first["selected"]] == [
        (r["symbol"], r["rank"], r["score"]) for r in second["selected"]
    ]
    assert first["code_hash"] == second["code_hash"]
    assert first["universe_scope"]["members_hash"] == second["universe_scope"]["members_hash"]


# ------------------------------------------------- missing / warmup / zero hit


def test_missing_bars_warmup_and_true_zero_hit_are_distinguished():
    symbols = _custom(32)
    bars_map = {sym: _bars(60) for sym in symbols[2:]}
    bars_map[symbols[1]] = _bars(10)  # 有数据但预热不足
    # symbols[0] 完全没有行情

    snapshot = evaluate_dsl_snapshot(
        SPEC,
        symbols=symbols,
        name_map={},
        bars_map=bars_map,
        universe_ref="custom",
        universe_label_zh="自定义标的池",
    )
    coverage = snapshot["coverage"]
    assert coverage["symbols_requested"] == 32
    assert coverage["symbols_missing_bars"] == 1
    assert coverage["symbols_missing_bars_sample"] == [symbols[0]]
    assert coverage["symbols_warmup_insufficient"] == 1
    assert coverage["symbols_warmup_insufficient_sample"] == [symbols[1]]
    assert coverage["symbols_evaluated"] == 30
    assert snapshot["result_status"] == "PARTIAL_DATA"
    assert snapshot["passed_filter_count"] == 0
    assert "部分零命中" in (snapshot["zero_hit_reason_zh"] or "")
    assert "真实零命中" not in (snapshot["zero_hit_reason_zh"] or "")
    assert "尚未验证" in (snapshot["zero_hit_reason_zh"] or "")


def test_no_usable_data_is_not_reported_as_zero_hit():
    symbols = _custom(5)
    snapshot = evaluate_dsl_snapshot(
        SPEC,
        symbols=symbols,
        name_map={},
        bars_map={},
        universe_ref="custom",
        universe_label_zh="自定义标的池",
    )
    assert snapshot["result_status"] == "NO_DATA"
    assert snapshot["coverage"]["symbols_evaluated"] == 0
    assert "无法判断" in (snapshot["zero_hit_reason_zh"] or "")
    assert "不能说明" in snapshot["result_status_zh"]


def test_snapshot_keeps_full_intraday_bar_label():
    symbols = _custom(3)
    bars_map = _bars_map(symbols, jump_symbol=symbols[2])
    snapshot = evaluate_dsl_snapshot(
        SPEC,
        symbols=symbols,
        name_map={},
        bars_map=bars_map,
        universe_ref="custom",
        universe_label_zh="自定义标的池",
    )
    labels = [row["bar_label"] for row in snapshot["selected"]]
    assert labels and all(len(label) > 10 for label in labels), labels


# ------------------------------------------------------------ rule declaration


def test_rule_declares_scope_and_scope_changes_code_hash():
    default_prog = compile_strategy_dsl(SPEC)
    assert default_prog.scope_mode == SCOPE_MODE_LIMITED
    assert default_prog.scope_limit == DEFAULT_SCOPE_LIMIT

    narrow = compile_strategy_dsl({**SPEC, "scope_limit": 20})
    wide = compile_strategy_dsl({**SPEC, "scope_limit": 60})
    assert narrow.scope_limit == 20
    assert wide.scope_limit == 60
    assert narrow.code_hash != wide.code_hash
    assert default_prog.code_hash != narrow.code_hash
    assert narrow.to_manifest().universe.scope_limit == 20


def test_rule_universe_and_benchmark_change_rule_identity():
    us_rule = compile_strategy_dsl({**SPEC, "universe": "pool:US", "benchmark_symbol": "QQQ"})
    cn_rule = compile_strategy_dsl({**SPEC, "universe": "pool:CN", "benchmark_symbol": "QQQ"})
    other_benchmark = compile_strategy_dsl({**SPEC, "universe": "pool:US", "benchmark_symbol": "SPY"})
    custom_a = compile_strategy_dsl({**SPEC, "universe": "custom", "custom_symbols": ["AAA", "BBB"]})
    custom_b = compile_strategy_dsl({**SPEC, "universe": "custom", "custom_symbols": ["AAA", "CCC"]})

    assert us_rule.code_hash != cn_rule.code_hash
    assert us_rule.code_hash != other_benchmark.code_hash
    assert custom_a.code_hash != custom_b.code_hash


def test_full_mode_with_limit_is_rejected_instead_of_guessed():
    with pytest.raises(DslSyntaxError):
        compile_strategy_dsl({**SPEC, "scope_mode": SCOPE_MODE_FULL, "scope_limit": 20})


def test_rule_scope_over_product_ceiling_is_rejected_at_compile_time():
    with pytest.raises(DslSyntaxError):
        compile_strategy_dsl({**SPEC, "scope_limit": MAX_SCOPE_LIMIT + 1})


# --------------------------------------------------------------- entry points


def test_legacy_resolve_universe_still_discloses_truncation():
    symbols, ref, label, _ = resolve_universe(custom_symbols=_custom(120), max_symbols=40)
    assert ref == "custom"
    assert len(symbols) == 40
    assert "显式限制前 40 / 共 120 只" in label

    full_symbols, _, full_label, _ = resolve_universe(custom_symbols=_custom(120), max_symbols=None)
    assert len(full_symbols) == 120
    assert "120 只" in full_label


def test_backtest_entry_honours_declared_scope(monkeypatch):
    from engine import portfolio_runner

    symbols = _custom(60)
    monkeypatch.setattr(
        portfolio_runner,
        "_fetch_bars_parallel",
        lambda syms, period="2y", max_workers=8: {s: _bars(60) for s in syms},
    )

    prepared, label, scope, coverage = portfolio_runner._resolve_and_prepare_data(
        {"custom_symbols": symbols},
        resolved_universe_ref="custom",
        benchmark_symbol="SYM000",
        max_symbols_cap=60,
        strategy_scope=(SCOPE_MODE_LIMITED, 41),
    )
    assert scope.requested_limit == 41
    assert scope.resolved_count == 41
    assert scope.excluded_by_limit == 19
    assert coverage["symbols_requested"] == 41
    assert coverage["symbols_missing_bars"] == 0
    assert coverage["symbols_evaluated"] == 41
    assert "显式限制前 41 / 共 60 只" in label
    assert len(prepared.ohlcv_by_symbol) == 41


def test_backtest_saved_rule_scope_beats_legacy_request_max_symbols(monkeypatch):
    from engine import portfolio_runner

    symbols = _custom(8)
    monkeypatch.setattr(
        portfolio_runner,
        "_fetch_bars_parallel",
        lambda syms, period="2y", max_workers=8: {s: _bars(60) for s in syms},
    )

    _, _, scope, coverage = portfolio_runner._resolve_and_prepare_data(
        {"custom_symbols": symbols, "max_symbols": 2},
        resolved_universe_ref="custom",
        benchmark_symbol="SYM000",
        max_symbols_cap=35,
        strategy_scope=(SCOPE_MODE_LIMITED, 6),
    )
    assert scope.requested_limit == 6
    assert scope.resolved_count == 6
    assert coverage["symbols_evaluated"] == 6


def test_live_evaluation_legacy_max_symbols_cannot_change_rule_scope(monkeypatch):
    from api import engine as engine_api

    symbols = _custom(5)
    payload = {
        **SPEC,
        "universe": "custom",
        "custom_symbols": symbols,
        "scope_limit": 4,
        "max_symbols": 1,
    }
    monkeypatch.setattr(
        engine_api,
        "_fetch_bars_parallel",
        lambda syms, period="1y", interval="1d", max_workers=8: {s: _bars(60) for s in syms},
    )

    result = engine_api.evaluate_dsl_live(payload)
    assert result["universe_scope"]["requested_limit"] == 4
    assert result["universe_scope"]["resolved_count"] == 4
    assert len(result["universe_scope"]["members"]) == 4
    assert result["code_hash"] == compile_strategy_dsl(payload).code_hash


def test_backtest_entry_refuses_scope_above_its_ceiling(monkeypatch):
    from engine import portfolio_runner

    monkeypatch.setattr(
        portfolio_runner,
        "_fetch_bars_parallel",
        lambda syms, period="2y", max_workers=8: {s: _bars(60) for s in syms},
    )
    with pytest.raises(ScopeLimitExceeded):
        portfolio_runner._resolve_and_prepare_data(
            {"custom_symbols": _custom(60)},
            resolved_universe_ref="custom",
            benchmark_symbol="SYM000",
            max_symbols_cap=35,
            strategy_scope=(SCOPE_MODE_LIMITED, 41),
        )


def test_backtest_entry_reports_missing_bars(monkeypatch):
    from engine import portfolio_runner

    symbols = _custom(10)
    monkeypatch.setattr(
        portfolio_runner,
        "_fetch_bars_parallel",
        lambda syms, period="2y", max_workers=8: {
            s: _bars(60) for s in syms if s != symbols[3]
        },
    )
    _, _, scope, coverage = portfolio_runner._resolve_and_prepare_data(
        {"custom_symbols": symbols},
        resolved_universe_ref="custom",
        benchmark_symbol="SYM000",
        max_symbols_cap=35,
    )
    assert scope.resolved_count == 10
    assert coverage["symbols_missing_bars"] == 1
    assert coverage["symbols_missing_bars_sample"] == [symbols[3]]
    assert coverage["symbols_evaluated"] == 9


def test_deployment_scope_comes_from_frozen_version():
    from engine.deployments.deployment_runner import _resolve_frozen_scope

    source_code = json.dumps({**SPEC, "scope_limit": 20})
    scope = _resolve_frozen_scope(
        universe_ref="custom",
        source_code=source_code,
        custom_symbols=_custom(60),
        ceiling=45,
    )
    assert scope.requested_limit == 20
    assert scope.resolved_count == 20
    assert scope.excluded_by_limit == 40

    frozen = _resolve_frozen_scope(
        universe_ref="custom",
        source_code=json.dumps(SPEC),
        frozen_params={"scope_mode": SCOPE_MODE_FULL},
        custom_symbols=_custom(40),
        ceiling=45,
    )
    assert frozen.scope_mode == SCOPE_MODE_FULL
    assert frozen.resolved_count == 40
    assert frozen.truncated is False


def test_rule_entry_points_share_one_product_scope_ceiling():
    from engine.deployments.deployment_runner import DEPLOYMENT_SCOPE_CEILING
    from engine.signals.alert_subscriptions import ALERT_SCOPE_CEILING

    assert ALERT_SCOPE_CEILING == MAX_SCOPE_LIMIT
    assert DEPLOYMENT_SCOPE_CEILING == MAX_SCOPE_LIMIT
