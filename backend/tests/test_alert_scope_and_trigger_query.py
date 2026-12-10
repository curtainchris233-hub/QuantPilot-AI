"""提醒范围冻结与触发记录查询回归。

修复前的真实缺陷：
- 订阅只在运行时读取当前策略源码，范围也没有固化；同一条规则在试算、回测、提醒里
  扫描的标的集合各不相同（40 / 35 / 45 只），用户无法核实；
- 自定义标的在创建订阅时被静默截断到前 40 只；
- 图表只能从「全局最近 40 条触发」里筛，账户一忙，较早但仍在图上的触发就会消失；
- 触发时间被截成日期，小时线无法定位到具体哪一根 K 线。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Dict, List

import pytest

import database
from engine.dsl_compiler import compile_strategy_dsl
from engine.signals.alert_subscriptions import (
    ALERT_SCOPE_CEILING,
    create_subscription,
    delete_subscription,
    evaluate_subscription_now,
    list_trigger_logs,
    update_subscription,
)
from models.engine_models import EngineSignalSubscription, EngineSignalTriggerLog, EngineStrategySource


def _intraday_bars(n: int = 60, *, drift: float = 0.001, jump_last: float = 0.0) -> List[Dict[str, Any]]:
    start = datetime(2026, 11, 2, 9, 30)
    bars: List[Dict[str, Any]] = []
    price = 100.0
    for i in range(n):
        price *= 1.0 + drift
        close = price * (1.0 + (jump_last if i == n - 1 else 0.0))
        stamp = start + timedelta(hours=i)
        bars.append(
            {
                "date": stamp.strftime("%Y-%m-%d %H:%M:%S"),
                "open": round(close * 0.99, 4),
                "high": round(close * 1.01, 4),
                "low": round(close * 0.98, 4),
                "close": round(close, 4),
                "volume": 1000.0 + i,
            }
        )
    return bars


def _create_source(
    name_zh: str,
    *,
    scope_limit: int | None = None,
    scope_mode: str | None = None,
    custom_symbols: List[str] | None = None,
) -> int:
    database.ensure_engine_tables()
    spec: Dict[str, Any] = {
        "name_zh": name_zh,
        "universe": "custom",
        "filter": "close > 0",
        "order_by": "ret_20d",
        "top_n": 1,
        "rebalance": "weekly",
        "weight_scheme": "equal",
    }
    if scope_mode:
        spec["scope_mode"] = scope_mode
    if scope_limit is not None:
        spec["scope_limit"] = scope_limit
    if custom_symbols is not None:
        spec["custom_symbols"] = custom_symbols
    source_code = json.dumps(spec, ensure_ascii=False)
    db = database.SessionLocal()
    try:
        row = EngineStrategySource(
            name_zh=name_zh,
            kind="dsl_cross_section",
            category="custom",
            summary_plain_zh="范围冻结测试规则。",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            source_code=source_code,
            code_hash=compile_strategy_dsl(spec).code_hash,
            params_json="{}",
            manifest_json="{}",
            lifecycle_status="DRAFT",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id)
    finally:
        db.close()


def _update_source_scope(
    source_id: int,
    *,
    scope_limit: int,
    custom_symbols: List[str] | None = None,
) -> None:
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=source_id).first()
        assert row is not None
        spec = json.loads(row.source_code)
        spec["scope_mode"] = "limited"
        spec["scope_limit"] = scope_limit
        if custom_symbols is not None:
            spec["custom_symbols"] = custom_symbols
        row.source_code = json.dumps(spec, ensure_ascii=False)
        row.code_hash = compile_strategy_dsl(spec).code_hash
        row.updated_at = datetime.now() + timedelta(seconds=1)
        db.commit()
    finally:
        db.close()


def _cleanup(source_id: int, sub_ids: List[int]) -> None:
    db = database.SessionLocal()
    try:
        for sub_id in sub_ids:
            db.query(EngineSignalTriggerLog).filter_by(subscription_id=sub_id).delete()
        db.query(EngineStrategySource).filter_by(id=source_id).delete()
        db.commit()
    finally:
        db.close()
    for sub_id in sub_ids:
        delete_subscription(sub_id)


# ------------------------------------------------------------- scope freezing


def test_subscription_freezes_rule_scope_and_ignores_later_rule_edits():
    source_id = _create_source("范围冻结规则", scope_limit=2)
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB", "CCC", "DDD"],
        }
    )
    sub_id = int(sub["id"])
    try:
        assert sub["scope_mode"] == "limited"
        assert sub["scope_limit"] == 2

        # 编辑策略源的范围不会改变已创建提醒的范围。
        db = database.SessionLocal()
        try:
            row = db.query(EngineStrategySource).filter_by(id=source_id).first()
            spec = json.loads(row.source_code)
            spec["scope_limit"] = 4
            row.source_code = json.dumps(spec, ensure_ascii=False)
            db.commit()
        finally:
            db.close()

        unchanged = update_subscription(sub_id, {"name_zh": "仅改名"})
        assert unchanged["scope_limit"] == 2
        assert unchanged["snapshot_outdated"] is True

        # 显式修改范围才会生效。
        widened = update_subscription(sub_id, {"scope_limit": 3})
        assert widened["scope_limit"] == 3
        assert widened["scope_mode"] == "limited"

        with pytest.raises(ValueError):
            update_subscription(sub_id, {"scope_limit": ALERT_SCOPE_CEILING + 1})
    finally:
        _cleanup(source_id, [sub_id])


def test_refreshing_snapshot_upgrades_rule_scope_as_one_version() -> None:
    source_id = _create_source("范围联动升级规则", scope_limit=2)
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB", "CCC", "DDD", "EEE"],
        }
    )
    sub_id = int(sub["id"])
    try:
        _update_source_scope(source_id, scope_limit=4)
        upgraded = update_subscription(sub_id, {"refresh_strategy_snapshot": True})

        assert upgraded["scope_mode"] == "limited"
        assert upgraded["scope_limit"] == 4
        assert upgraded["snapshot_outdated"] is False
        assert upgraded["strategy_source_code_hash"] == upgraded["snapshot_code_hash"]

        result = evaluate_subscription_now(
            sub_id,
            bars_override={
                sym: _intraday_bars(60)
                for sym in ["AAA", "BBB", "CCC", "DDD", "EEE"]
            },
        )
        assert result["universe_scope"]["requested_limit"] == 4
        assert result["universe_scope"]["resolved_count"] == 4
    finally:
        _cleanup(source_id, [sub_id])


def test_refresh_snapshot_updates_declared_custom_universe() -> None:
    source_id = _create_source(
        "自定义池联动升级规则",
        scope_limit=1,
        custom_symbols=["AAA"],
    )
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
        }
    )
    sub_id = int(sub["id"])
    try:
        assert sub["custom_symbols"] == ["AAA"]

        _update_source_scope(
            source_id,
            scope_limit=3,
            custom_symbols=["AAA", "BBB", "CCC"],
        )
        upgraded = update_subscription(sub_id, {"refresh_strategy_snapshot": True})

        assert upgraded["custom_symbols"] == ["AAA", "BBB", "CCC"]
        assert upgraded["scope_limit"] == 3
        assert upgraded["snapshot_outdated"] is False
    finally:
        _cleanup(source_id, [sub_id])


def test_subscription_scope_can_switch_between_limited_and_full() -> None:
    sub = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": [f"SYM{i:02d}" for i in range(8)],
            "scope_mode": "limited",
            "scope_limit": 2,
        }
    )
    sub_id = int(sub["id"])
    try:
        full = update_subscription(sub_id, {"scope_mode": "full"})
        assert full["scope_mode"] == "full"
        assert full["scope_limit"] is None

        limited = update_subscription(sub_id, {"scope_limit": 5})
        assert limited["scope_mode"] == "limited"
        assert limited["scope_limit"] == 5

        default_limited = update_subscription(sub_id, {"scope_mode": "full"})
        assert default_limited["scope_mode"] == "full"
        assert default_limited["scope_limit"] is None
        default_limited = update_subscription(sub_id, {"scope_mode": "limited"})
        assert default_limited["scope_mode"] == "limited"
        assert default_limited["scope_limit"] == 35
    finally:
        delete_subscription(sub_id)


def test_universe_only_update_is_validated_before_success(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.signals import alert_subscriptions as alert_module

    sub = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["AAA"],
        }
    )
    sub_id = int(sub["id"])
    try:
        monkeypatch.setattr(
            alert_module,
            "_validate_subscription_scope",
            lambda **_: (_ for _ in ()).throw(ValueError("标的池不可执行")),
        )
        with pytest.raises(ValueError):
            update_subscription(sub_id, {"universe_ref": "pool:US"})

        # 校验失败时整个 PATCH 回滚，不能留下“保存成功、运行失败”的半更新状态。
        db = database.SessionLocal()
        try:
            row = db.query(EngineSignalSubscription).filter_by(id=sub_id).first()
            assert row is not None
            assert row.universe_ref == "custom"
        finally:
            db.close()
    finally:
        delete_subscription(sub_id)


def test_subscription_scope_over_ceiling_is_rejected_at_creation():
    with pytest.raises(ValueError) as exc:
        create_subscription(
            {
                "source_kind": "builtin_signal",
                "source_ref": "vol_squeeze",
                "universe_ref": "custom",
                "custom_symbols": ["AAA"],
                "scope_limit": ALERT_SCOPE_CEILING + 1,
            }
        )
    assert str(ALERT_SCOPE_CEILING) in str(exc.value)


def test_custom_symbols_are_not_silently_truncated_at_40():
    symbols = [f"SYM{i:03d}" for i in range(60)]
    sub = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": symbols,
        }
    )
    sub_id = int(sub["id"])
    try:
        assert len(sub["custom_symbols"]) == 60
        assert "SYM040" in sub["custom_symbols"]
        assert "SYM059" in sub["custom_symbols"]
    finally:
        delete_subscription(sub_id)

    with pytest.raises(ValueError):
        create_subscription(
            {
                "source_kind": "builtin_signal",
                "source_ref": "vol_squeeze",
                "universe_ref": "custom",
                "custom_symbols": [f"SYM{i:03d}" for i in range(201)],
            }
        )


# ------------------------------------------------- scope + coverage on evaluate


def test_evaluate_reports_scope_coverage_and_full_bar_label():
    source_id = _create_source("覆盖披露规则", scope_limit=2)
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB", "CCC"],
            "timeframe": "60m",
        }
    )
    sub_id = int(sub["id"])
    try:
        bars_map = {
            "AAA": _intraday_bars(60, drift=0.0001),
            "BBB": _intraday_bars(60, drift=0.0020),
        }
        result = evaluate_subscription_now(sub_id, bars_override=bars_map)
        scope = result["universe_scope"]
        assert scope["scope_mode"] == "limited"
        assert scope["requested_limit"] == 2
        assert scope["resolved_count"] == 2
        assert scope["excluded_by_limit"] == 1
        assert scope["truncated"] is True
        assert len(scope["members_hash"]) == 64

        coverage = result["coverage"]
        assert coverage["symbols_requested"] == 2
        assert coverage["symbols_evaluated"] == 2
        assert coverage["result_status"] == "OK"

        assert result["triggered_count"] == 1
        trigger = result["triggers"][0]
        assert len(trigger["bar_label"]) > 10, trigger["bar_label"]
        assert trigger["metadata"]["scope_id"] == scope["scope_id"]
        assert trigger["metadata"]["members_hash"] == scope["members_hash"]
    finally:
        _cleanup(source_id, [sub_id])


def test_evaluate_marks_missing_and_warmup_data_instead_of_zero_hit():
    source_id = _create_source("缺口披露规则", scope_limit=3)
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB", "CCC"],
        }
    )
    sub_id = int(sub["id"])
    try:
        bars_map = {
            "AAA": _intraday_bars(60, drift=0.0),
            "BBB": _intraday_bars(10, drift=0.0),  # 预热不足
            # CCC 完全没有行情
        }
        result = evaluate_subscription_now(sub_id, bars_override=bars_map)
        coverage = result["coverage"]
        assert coverage["symbols_requested"] == 3
        assert coverage["symbols_missing_bars"] == 1
        assert coverage["symbols_missing_bars_sample"] == ["CCC"]
        assert coverage["symbols_warmup_insufficient"] == 1
        assert coverage["symbols_evaluated"] == 1
        assert coverage["result_status"] == "PARTIAL_DATA"
    finally:
        _cleanup(source_id, [sub_id])


# ------------------------------------------------------------- trigger queries


def test_trigger_query_filters_by_subscription_symbol_and_date_range():
    database.ensure_engine_tables()
    sub_a = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["AAA"],
        }
    )
    sub_b = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["BBB"],
        }
    )
    sub_a_id, sub_b_id = int(sub_a["id"]), int(sub_b["id"])
    try:
        db = database.SessionLocal()
        try:
            rows = []
            # 55 条记录：超过旧的「全局最近 40 条」窗口。
            for i in range(50):
                rows.append(
                    EngineSignalTriggerLog(
                        subscription_id=sub_a_id,
                        source_kind="builtin_signal",
                        source_ref="vol_squeeze",
                        symbol="AAA",
                        symbol_name="AAA",
                        direction="BUY",
                        trigger_price=100.0 + i,
                        bar_label=f"2026-11-{(i % 28) + 1:02d} 15:00:00",
                        dedupe_key=f"qp-scope-a-{i}",
                        title_zh=f"触发 {i}",
                    )
                )
            for i in range(5):
                rows.append(
                    EngineSignalTriggerLog(
                        subscription_id=sub_b_id,
                        source_kind="builtin_signal",
                        source_ref="vol_squeeze",
                        symbol="BBB",
                        symbol_name="BBB",
                        direction="BUY",
                        trigger_price=200.0 + i,
                        bar_label=f"2026-12-0{i + 1} 15:00:00",
                        dedupe_key=f"qp-scope-b-{i}",
                        title_zh=f"其他订阅 {i}",
                    )
                )
            db.add_all(rows)
            db.commit()
        finally:
            db.close()

        only_a = list_trigger_logs(subscription_id=sub_a_id)
        assert only_a["total"] == 50
        assert len(only_a["triggers"]) == 50
        assert all(item["subscription_id"] == sub_a_id for item in only_a["triggers"])
        assert only_a["triggers"][0]["timeframe"] == "1d"

        paged = list_trigger_logs(subscription_id=sub_a_id, limit=10, offset=0)
        assert paged["total"] == 50
        assert len(paged["triggers"]) == 10
        assert paged["has_more"] is True

        by_symbol = list_trigger_logs(subscription_id=sub_a_id, symbol="AAA")
        assert by_symbol["total"] == 50
        assert list_trigger_logs(subscription_id=sub_a_id, symbol="BBB")["total"] == 0

        ranged = list_trigger_logs(subscription_id=sub_a_id, start="2026-11-01", end="2026-11-05")
        assert 0 < ranged["total"] < 50
        assert all("2026-11-0" in item["bar_label"] for item in ranged["triggers"])

        with pytest.raises(ValueError):
            list_trigger_logs(subscription_id=sub_a_id, start="不是日期")
    finally:
        _cleanup(0, [sub_a_id, sub_b_id])


def test_trigger_query_keeps_full_intraday_bar_label():
    database.ensure_engine_tables()
    sub = create_subscription(
        {
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["AAA"],
            "timeframe": "60m",
        }
    )
    sub_id = int(sub["id"])
    try:
        db = database.SessionLocal()
        try:
            db.add(
                EngineSignalTriggerLog(
                    subscription_id=sub_id,
                    source_kind="builtin_signal",
                    source_ref="vol_squeeze",
                    symbol="AAA",
                    symbol_name="AAA",
                    direction="BUY",
                    trigger_price=101.0,
                    bar_label="2026-12-09 15:00:00",
                    dedupe_key="qp-scope-intraday",
                    title_zh="小时线触发",
                )
            )
            db.commit()
        finally:
            db.close()

        result = list_trigger_logs(subscription_id=sub_id)
        assert result["total"] == 1
        assert result["triggers"][0]["bar_label"] == "2026-12-09 15:00:00"
        assert result["triggers"][0]["timeframe"] == "60m"
    finally:
        _cleanup(0, [sub_id])
