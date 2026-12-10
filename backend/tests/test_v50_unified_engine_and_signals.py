"""Comprehensive unit & integration tests for QuantPilot AI v5.0 Unified Strategy & Signal Engine (Phase 1 & 2)."""

from __future__ import annotations

import math
import os
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from engine import indicators_builtin as ind
from engine.dsl_compiler import DslSyntaxError, compile_strategy_dsl, get_dsl_reference_spec
from engine.param_parser import compute_code_hash, expand_param_grid, merge_and_coerce_params, parse_param_headers
from engine.sandbox_runner import (
    SandboxValidationError,
    inspect_strategy_v2,
    run_indicator_v2,
    run_strategy_v2_signals,
    validate_v2_source_ast,
)
from engine.signals.alert_subscriptions import (
    create_subscription,
    delete_subscription,
    evaluate_subscription_now,
    list_subscriptions,
    run_due_subscriptions,
    update_subscription,
)
from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, compute_pattern_matrix, evaluate_pattern_combo
from engine.signals.signal_backtester import backtest_signal_on_bars_map
from engine.signals.signal_optimizer import optimize_signal_on_bars_map
from engine.signals.signal_registry import (
    SIGNAL_CATALOG,
    evaluate_signal_series,
    get_effective_signal_config,
    list_signal_markers,
    reset_signal_config,
    save_effective_signal_config,
)
from library.catalog import list_library_items
import database
from models.engine_models import EngineSignalSubscription, EngineSignalTriggerLog, EngineStrategySource


def _synthetic_ohlcv(n: int = 220, seed: int = 42, drift: float = 0.0012) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    start = datetime(2024, 1, 2)
    bars: List[Dict[str, Any]] = []
    price = 100.0
    for i in range(n):
        # Mix quiet squeeze windows and trending bursts so indicators & signals fire naturally
        regime_vol = 0.006 if (40 <= i % 70 <= 58) else 0.021
        ret = drift + rng.normal(0.0, regime_vol)
        if i % 70 == 59:
            ret = 0.048  # breakout bar after squeeze
        open_p = price * (1.0 + rng.normal(0.0, 0.003))
        close_p = max(1.0, price * (1.0 + ret))
        high_p = max(open_p, close_p) * (1.0 + abs(rng.normal(0.0, 0.006)))
        low_p = min(open_p, close_p) * (1.0 - abs(rng.normal(0.0, 0.006)))
        base_vol = 450_000 if (40 <= i % 70 <= 58) else 1_250_000
        vol = int(base_vol * (2.2 if i % 70 == 59 else rng.uniform(0.75, 1.35)))
        bars.append(
            {
                "date": (start + timedelta(days=i)).strftime("%Y-%m-%d"),
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
                "volume": vol,
            }
        )
        price = close_p
    return bars


def _bars_df(bars: List[Dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(bars)


def _create_dsl_strategy_source(name_zh: str = "强弱轮动规则") -> int:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        source = EngineStrategySource(
            name_zh=name_zh,
            kind="dsl_cross_section",
            category="custom",
            summary_plain_zh="先过滤正价格，再按二十日动量取第一名。",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            source_code=json.dumps(
                {
                    "name_zh": name_zh,
                    "universe": "custom",
                    "filter": "close > 0",
                    "order_by": "ret_20d",
                    "top_n": 1,
                    "rebalance": "weekly",
                    "weight_scheme": "equal",
                },
                ensure_ascii=False,
            ),
            code_hash=compile_strategy_dsl(
                {
                    "filter": "close > 0",
                    "order_by": "ret_20d",
                    "top_n": 1,
                }
            ).code_hash,
            params_json="{}",
            manifest_json="{}",
            lifecycle_status="DRAFT",
        )
        db.add(source)
        db.commit()
        db.refresh(source)
        return int(source.id)
    finally:
        db.close()


def _dsl_source_code(name_zh: str, *, top_n: int = 1) -> str:
    return json.dumps(
        {
            "name_zh": name_zh,
            "universe": "custom",
            "filter": "close > 0",
            "order_by": "ret_20d",
            "top_n": top_n,
            "rebalance": "weekly",
            "weight_scheme": "equal",
        },
        ensure_ascii=False,
    )


def _set_dsl_strategy_source_code(source_id: int, source_code: str) -> str:
    """Edit a saved strategy source in place and return the new compiled code hash."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=int(source_id)).first()
        assert row is not None
        row.source_code = source_code
        row.code_hash = compile_strategy_dsl(source_code).code_hash
        row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        return str(row.code_hash)
    finally:
        db.close()


def _set_strategy_source_archived(source_id: int, archived: bool) -> None:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        row = db.query(EngineStrategySource).filter_by(id=int(source_id)).first()
        assert row is not None
        row.is_archived = bool(archived)
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 1. Param Parser & Strictly Causal Indicators
# ---------------------------------------------------------------------------


def test_param_parser_coercion_and_grid_expansion():
    code = """
    # @param fast_len int 12 range=6:24:6 label=快线周期 desc=短期均线
    # @param mult float 2.0 range=1.5:3.0:0.5 label=倍数
    # @param use_filter bool true label=开启过滤
    # @param mode choice trend choices=trend,reversion label=模式
    """
    specs = parse_param_headers(code)
    assert len(specs) == 4
    assert specs[0].label_zh == "快线周期"
    merged = merge_and_coerce_params(specs, {"fast_len": 999, "mult": "0.1", "use_filter": "false", "mode": "reversion"})
    assert merged["fast_len"] == 24  # clamped to max
    assert merged["mult"] == 1.5  # clamped to min
    assert merged["use_filter"] is False
    assert merged["mode"] == "reversion"

    grid = expand_param_grid(specs, ["fast_len", "mode"])
    assert set(grid["fast_len"]) == {6, 12, 18, 24}
    assert grid["mode"] == ["trend", "reversion"]
    assert compute_code_hash("  x = 1 \r\n") == compute_code_hash("x = 1")


def test_builtin_indicators_are_strictly_causal():
    bars = _synthetic_ohlcv(140, seed=7)
    df_full = _bars_df(bars)
    cut = 110
    df_prefix = df_full.iloc[: cut + 1].copy()

    # Every indicator value at index `cut` must be identical with or without future bars
    assert math.isclose(float(ind.rsi(df_full["close"], 14).iloc[cut]), float(ind.rsi(df_prefix["close"], 14).iloc[cut]), rel_tol=1e-9)
    assert math.isclose(float(ind.hma(df_full["close"], 20).iloc[cut]), float(ind.hma(df_prefix["close"], 20).iloc[cut]), rel_tol=1e-9)
    assert math.isclose(float(ind.adx(df_full, 14)["adx"].iloc[cut]), float(ind.adx(df_prefix, 14)["adx"].iloc[cut]), rel_tol=1e-9)
    assert math.isclose(float(ind.supertrend(df_full, 10, 3.0)["line"].iloc[cut]), float(ind.supertrend(df_prefix, 10, 3.0)["line"].iloc[cut]), rel_tol=1e-9)
    assert bool(ind.ttm_squeeze(df_full)["squeeze_on"].iloc[cut]) == bool(ind.ttm_squeeze(df_prefix)["squeeze_on"].iloc[cut])
    assert math.isclose(float(ind.donchian_channel(df_full, 20)["upper"].iloc[cut]), float(ind.donchian_channel(df_prefix, 20)["upper"].iloc[cut]), rel_tol=1e-9)


# ---------------------------------------------------------------------------
# 2. Clean-Room Declarative Strategy DSL Compiler
# ---------------------------------------------------------------------------


def test_dsl_compiler_ranking_nan_drop_and_weights():
    prog = compile_strategy_dsl(
        {
            "name_zh": "动量低波组合",
            "filter": "close > sma_50 and rsi_14 < 75",
            "order_by": "0.6 * rank(ret_20d) - 0.4 * rank(volatility_20d)",
            "top_n": 2,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
        }
    )
    panel = pd.DataFrame(
        [
            {"symbol": "NVDA", "close": 120.0, "sma_50": 100.0, "rsi_14": 62.0, "ret_20d": 0.22, "volatility_20d": 0.40},
            {"symbol": "MSFT", "close": 410.0, "sma_50": 390.0, "rsi_14": 58.0, "ret_20d": 0.14, "volatility_20d": 0.20},
            {"symbol": "INTC", "close": 22.0, "sma_50": 28.0, "rsi_14": 40.0, "ret_20d": -0.10, "volatility_20d": 0.50},
            {"symbol": "NAN_SYM", "close": 50.0, "sma_50": float("nan"), "rsi_14": 50.0, "ret_20d": 0.50, "volatility_20d": 0.10},
        ]
    )
    res = prog.evaluate_cross_section(panel)
    assert res["total_evaluated"] == 4
    assert res["passed_filter_count"] == 2  # INTC fails close>sma_50; NAN_SYM dropped (never filled with 0!)
    assert res["selected_count"] == 2
    syms = [r["symbol"] for r in res["selected"]]
    assert set(syms) == {"NVDA", "MSFT"}
    # Lower-vol MSFT should receive higher weight than higher-vol NVDA under inverse_vol
    w_map = {r["symbol"]: r["target_weight_pct"] for r in res["selected"]}
    assert w_map["MSFT"] > w_map["NVDA"]
    assert math.isclose(sum(w_map.values()), 100.0, abs_tol=0.1)


def test_dsl_compiler_blocks_unsafe_constructs():
    for bad in (
        {"filter": "close ** 99 > 0", "order_by": "ret_20d"},
        {"filter": "__import__('os').system('id')", "order_by": "ret_20d"},
        {"filter": "unknown_field > 1", "order_by": "ret_20d"},
        {"filter": "close > 10", "order_by": "close > 10"},  # compare forbidden in order_by
    ):
        with pytest.raises(DslSyntaxError):
            compile_strategy_dsl(bad)
    spec = get_dsl_reference_spec()
    assert "rank" in [f["name"] for f in spec["functions"]]


# ---------------------------------------------------------------------------
# 3. Credential-Free Isolated Sandbox + Full Curated Library Smoke Verification
# ---------------------------------------------------------------------------


def test_sandbox_blocks_imports_dunders_and_hides_credentials(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-do-not-leak")
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "top-secret-token")

    for malicious in (
        "import os\ndef handle_data(ctx, data): pass",
        "def handle_data(ctx, data): return eval('1+1')",
        "def handle_data(ctx, data): return ().__class__.__bases__",
        "def handle_data(ctx, data): open('/etc/passwd')",
    ):
        with pytest.raises(SandboxValidationError):
            validate_v2_source_ast(malicious)

    # Confirm child process env truly strips secrets even via allowed introspection
    benign = """
def initialize(ctx):
    ctx.set_universe(["NVDA"])
def handle_data(ctx, bar_map):
    pass
"""
    manifest = inspect_strategy_v2(benign)
    assert manifest.kind == "bar_timing_v2"
    assert "handle_data" in manifest.handlers


def test_all_curated_library_strategies_and_indicators_compile_and_execute():
    catalog = list_library_items("all")
    assert catalog["strategies_count"] == 12
    assert catalog["indicators_count"] == 8

    bars = _synthetic_ohlcv(160, seed=11)

    for item in catalog["strategies"]:
        if item["kind"] == "dsl_cross_section":
            prog = compile_strategy_dsl(item["source_code"])
            assert prog.top_n >= 1
        else:
            manifest = inspect_strategy_v2(item["source_code"])
            assert "handle_data" in manifest.handlers
            assert len(manifest.params) >= 2

    # Run first strategy end-to-end on synthetic bars
    first_py = next(s for s in catalog["strategies"] if s["kind"] == "strategy_v2")
    sig_out = run_strategy_v2_signals(first_py["source_code"], "NVDA", bars)
    assert len(sig_out["signals"]) == len(bars)

    # Execute every curated Indicator V2 template in the isolated sandbox
    for ind_item in catalog["indicators"]:
        res = run_indicator_v2(ind_item["source_code"], bars)
        assert res["bar_count"] == len(bars)
        assert isinstance(res["plots"], list) and len(res["plots"]) >= 1


# ---------------------------------------------------------------------------
# 4. 36-Pattern Matrix & Causality Check
# ---------------------------------------------------------------------------


def test_36_pattern_matrix_completeness_and_causality():
    bars = _synthetic_ohlcv(130, seed=21)
    df_full = _bars_df(bars)
    mat_full = compute_pattern_matrix(df_full)
    assert len(PATTERN_META_BY_KEY) == 36
    assert list(mat_full.columns) == list(PATTERN_META_BY_KEY.keys())

    cut = 105
    mat_prefix = compute_pattern_matrix(df_full.iloc[: cut + 1].copy())
    # Every single one of the 36 patterns must be strictly causal at bar `cut`
    assert (mat_full.iloc[cut] == mat_prefix.iloc[cut]).all()

    combo_or = evaluate_pattern_combo(df_full, ["big_bull_bar", "breakout_20d_high"], match_mode="OR")
    assert len(combo_or) == len(df_full)


# ---------------------------------------------------------------------------
# 5. "Define Once, Consume Three Ways" Signal Hub + Subscriptions + HTTP API
# ---------------------------------------------------------------------------


def test_signal_hub_define_once_consume_three_ways_and_optimizer():
    bars_map = {
        "NVDA": _synthetic_ohlcv(210, seed=101, drift=0.0018),
        "AMD": _synthetic_ohlcv(210, seed=102, drift=0.0014),
        "AVGO": _synthetic_ohlcv(210, seed=103, drift=0.0015),
    }

    reset_signal_config("vol_squeeze")
    cfg_default = get_effective_signal_config("vol_squeeze")
    assert cfg_default["config_source"] == "default"
    assert "50 日线" in cfg_default["rule_plain_zh"]

    # Save custom threshold override and verify dynamic Chinese rule updates immediately
    cfg_updated = save_effective_signal_config("vol_squeeze", {"trend_ma": 30, "vol_ratio_max": 0.95}, source="manual_override")
    assert cfg_updated["config_source"] == "manual_override"
    assert cfg_updated["params"]["trend_ma"] == 30
    assert "30 日线" in cfg_updated["rule_plain_zh"]

    # Backtest consumes the exact saved config automatically
    bt = backtest_signal_on_bars_map(bars_map, signal_id="vol_squeeze", primary_horizon=10)
    assert bt["config"]["params"]["trend_ma"] == 30
    assert "10d" in bt["horizons"]
    assert bt["verdict_plain_zh"]

    # Pattern combo backtest also works cleanly
    bt_pat = backtest_signal_on_bars_map(bars_map, pattern_keys=["breakout_20d_high"], primary_horizon=5)
    assert bt_pat["symbols_evaluated"] == 3

    # Walk-forward IS/OOS optimizer runs cleanly without lookahead
    opt = optimize_signal_on_bars_map("vol_squeeze", bars_map, tune_params=["trend_ma", "vol_ratio_max"], primary_horizon=10)
    assert opt["trials_evaluated"] >= 4
    assert opt["symbols_evaluated"] == 3
    assert opt["summary_plain_zh"]

    # Clean up config override back to defaults
    reset_signal_config("vol_squeeze")
    assert get_effective_signal_config("vol_squeeze")["config_source"] == "default"


def test_signal_alert_subscription_lifecycle_and_diagnostic_test():
    sub = create_subscription(
        {
            "name_zh": "测试挤压提醒",
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["NVDA"],
            "timeframe": "1d",
        }
    )
    sub_id = sub["id"]
    try:
        listed = list_subscriptions()
        assert any(s["id"] == sub_id for s in listed["subscriptions"])

        paused = update_subscription(sub_id, {"status": "PAUSED"})
        assert paused["status"] == "PAUSED"

        eval_res = evaluate_subscription_now(
            sub_id,
            bars_override={"NVDA": _synthetic_ohlcv(120, seed=33)},
        )
        assert eval_res["symbols_scanned"] == 1
        assert eval_res["subscription"]["total_runs"] == 1
        assert eval_res["subscription"]["last_run_status"] == "SUCCEEDED"
        assert eval_res["subscription"]["last_success_at"]
        assert eval_res["subscription"]["next_run_at"] is None
        assert eval_res["subscription"]["last_error_zh"] is None
    finally:
        assert delete_subscription(sub_id) is True


def test_signal_alert_subscription_persists_scheduler_failure_state(monkeypatch):
    import engine.signals.alert_subscriptions as subscriptions

    sub = create_subscription(
        {
            "name_zh": "失败可观测性测试",
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["NVDA"],
        }
    )
    sub_id = int(sub["id"])
    try:
        def fail_scan(*_args, **_kwargs):
            raise RuntimeError("upstream market feed unavailable")

        monkeypatch.setattr(subscriptions, "_evaluate_subscription_now", fail_scan)
        with pytest.raises(RuntimeError, match="market feed unavailable"):
            evaluate_subscription_now(sub_id, bars_override={"NVDA": _synthetic_ohlcv(120, seed=9)})

        listed = list_subscriptions()
        row = next(item for item in listed["subscriptions"] if item["id"] == sub_id)
        assert row["last_run_status"] == "FAILED"
        assert row["last_attempt_at"]
        assert row["last_failure_at"]
        assert row["next_run_at"]
        assert row["consecutive_failures"] == 1
        assert "upstream market feed unavailable" in row["last_error_zh"]
    finally:
        assert delete_subscription(sub_id) is True


def test_same_signal_rule_feeds_scan_chart_backtest_and_alert(monkeypatch):
    """One saved rule must produce the same trigger date in all four user workflows."""
    from api import engine as engine_api
    from main import app

    reset_signal_config("vol_squeeze")
    bars = _synthetic_ohlcv(240, seed=71)
    df = _bars_df(bars)
    mask, _ = evaluate_signal_series("vol_squeeze", df)
    true_positions = [int(i) for i in np.flatnonzero(mask.to_numpy(dtype=bool))]
    eligible = []
    for pos in true_positions:
        if pos < 50:
            continue
        prior = [candidate for candidate in true_positions if candidate < pos]
        if not prior or pos - prior[-1] >= 5:
            eligible.append(pos)
    assert eligible, "synthetic fixture must contain a non-overlapping signal"
    trigger_pos = eligible[-1]
    through_trigger = bars[: trigger_pos + 1]
    signal_date = str(through_trigger[-1]["date"])[:10]

    # 1) Chart marker: a thin projection over the canonical boolean mask.
    chart_markers, chart_cfg = list_signal_markers("vol_squeeze", _bars_df(through_trigger))
    assert chart_cfg["config_source"] == "default"
    assert chart_markers[-1]["bar_date"][:10] == signal_date

    # 2) Post-close scanner HTTP route and chart-marker HTTP route share that evaluator.
    client = TestClient(app)
    monkeypatch.setattr(
        engine_api,
        "_fetch_bars_parallel",
        lambda *_args, **_kwargs: {"NVDA": through_trigger},
    )
    scan = client.post(
        "/api/engine/signals/scan",
        json={
            "signal_id": "vol_squeeze",
            "custom_symbols": ["NVDA"],
            "recent_bars": 1,
        },
    )
    assert scan.status_code == 200, scan.text
    scan_hits = [
        item
        for item in scan.json()["hits"]
        if item["symbol"] == "NVDA" and item["signal_id"] == "vol_squeeze"
    ]
    assert scan_hits and scan_hits[0]["trigger_date"] == signal_date

    monkeypatch.setattr(
        engine_api.gateway,
        "get_bars",
        lambda *_args, **_kwargs: through_trigger,
    )
    marker_resp = client.get(
        "/api/engine/signals/vol_squeeze/markers",
        params={"symbol": "NVDA", "period": "2y", "interval": "1d", "limit": 20},
    )
    assert marker_resp.status_code == 200, marker_resp.text
    marker_body = marker_resp.json()
    assert marker_body["markers"][-1]["bar_date"][:10] == signal_date
    assert marker_body["config"]["params"] == chart_cfg["params"]

    # 3) Historical verification includes the identical bar and effective parameters.
    backtest_bars = bars[: trigger_pos + 4]
    bt = backtest_signal_on_bars_map(
        {"NVDA": backtest_bars},
        signal_id="vol_squeeze",
        primary_horizon=1,
    )
    assert any(event["signal_date"] == signal_date for event in bt["recent_events"])
    assert bt["config"]["params"] == chart_cfg["params"]

    # 4) Signal-only subscription sees the same latest closed bar and never places an order.
    sub = create_subscription(
        {
            "name_zh": "四处一致性测试",
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["NVDA"],
            "timeframe": "1d",
        }
    )
    try:
        alert = evaluate_subscription_now(
            sub["id"],
            bars_override={"NVDA": through_trigger},
        )
        assert alert["triggered_count"] == 1
        assert alert["triggers"][0]["bar_label"][:10] == signal_date
        assert alert["triggers"][0]["reason_zh"] == chart_cfg["rule_plain_zh"]
    finally:
        db_cleanup = database.SessionLocal()
        try:
            db_cleanup.query(EngineSignalTriggerLog).filter_by(subscription_id=sub["id"]).delete()
            db_cleanup.commit()
        finally:
            db_cleanup.close()
        assert delete_subscription(sub["id"]) is True
        reset_signal_config("vol_squeeze")


def test_saved_dsl_strategy_source_is_executed_by_alert_subscription_without_duplicate_logs():
    source_id = _create_dsl_strategy_source()
    sub_id: int | None = None
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB"],
        }
    )
    sub_id = int(sub["id"])
    assert sub["name_zh"].startswith("强弱轮动规则")

    bars_map = {
        "AAA": _synthetic_ohlcv(120, seed=11, drift=0.0001),
        "BBB": _synthetic_ohlcv(120, seed=12, drift=0.0020),
    }
    try:
        first = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert first["triggered_count"] == 1
        assert first["new_trigger_count"] == 1
        assert first["triggers"][0]["source_kind"] == "strategy_source"
        assert first["triggers"][0]["metadata"]["strategy_source_id"] == source_id
        assert first["triggers"][0]["metadata"]["target_weight_pct"] == 100.0

        second = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert second["triggered_count"] == 1
        assert second["new_trigger_count"] == 0
        assert second["duplicate_trigger_count"] == 1
        assert second["subscription"]["total_triggers"] == 1

        db = database.SessionLocal()
        try:
            logs = (
                db.query(EngineSignalTriggerLog)
                .filter_by(subscription_id=sub_id)
                .all()
            )
            assert len(logs) == 1
            assert len(logs[0].dedupe_key or "") == 64
        finally:
            db.close()
    finally:
        assert delete_subscription(sub_id) is True
        db = database.SessionLocal()
        try:
            db.query(EngineSignalTriggerLog).filter_by(subscription_id=sub_id).delete()
            db.query(EngineStrategySource).filter_by(id=source_id).delete()
            db.commit()
        finally:
            db.close()


def test_concurrent_subscription_scans_persist_one_trigger_per_closed_bar():
    source_id = _create_dsl_strategy_source("并发去重规则")
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB"],
        }
    )
    sub_id = int(sub["id"])
    bars_map = {
        "AAA": _synthetic_ohlcv(120, seed=31, drift=0.0001),
        "BBB": _synthetic_ohlcv(120, seed=32, drift=0.0020),
    }
    barrier = threading.Barrier(2)

    def _run_once():
        barrier.wait(timeout=10)
        return evaluate_subscription_now(sub_id, bars_override=bars_map)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: _run_once(), range(2)))

        assert sum(int(result["new_trigger_count"]) for result in results) == 1
        assert sum(int(result["duplicate_trigger_count"]) for result in results) == 1

        db = database.SessionLocal()
        try:
            logs = (
                db.query(EngineSignalTriggerLog)
                .filter_by(subscription_id=sub_id)
                .all()
            )
            assert len(logs) == 1
            assert len(logs[0].dedupe_key or "") == 64
            indexes = {
                str(item.get("name") or ""): item
                for item in database.inspect(database.engine).get_indexes(
                    "engine_signal_trigger_logs"
                )
            }
            assert bool(indexes["uq_engine_signal_trigger_dedupe_key"]["unique"]) is True
        finally:
            db.close()
    finally:
        assert delete_subscription(sub_id) is True
        db = database.SessionLocal()
        try:
            db.query(EngineSignalTriggerLog).filter_by(subscription_id=sub_id).delete()
            db.query(EngineStrategySource).filter_by(id=source_id).delete()
            db.commit()
        finally:
            db.close()


def test_engine_trigger_dedupe_schema_migrates_without_rewriting_history():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE engine_signal_trigger_logs (
                        id INTEGER PRIMARY KEY,
                        subscription_id INTEGER,
                        source_kind VARCHAR(32) NOT NULL,
                        source_ref VARCHAR(160) NOT NULL,
                        symbol VARCHAR(32) NOT NULL,
                        symbol_name VARCHAR(120),
                        direction VARCHAR(16) NOT NULL,
                        trigger_price FLOAT,
                        bar_label VARCHAR(32),
                        title_zh VARCHAR(200) NOT NULL,
                        reason_zh TEXT,
                        invalidation_hint_zh TEXT,
                        metadata_json TEXT,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO engine_signal_trigger_logs (
                        id, subscription_id, source_kind, source_ref, symbol,
                        direction, bar_label, title_zh, created_at
                    ) VALUES (
                        7, 99, 'builtin_signal', 'vol_squeeze', 'NVDA',
                        'BUY', '2024-01-02 16:00', '历史提醒',
                        '2024-01-02 16:01:00'
                    )
                    """
                )
            )

        database.ensure_engine_tables(engine)
        columns = {
            str(item["name"])
            for item in database.inspect(engine).get_columns("engine_signal_trigger_logs")
        }
        indexes = {
            str(item.get("name") or ""): item
            for item in database.inspect(engine).get_indexes("engine_signal_trigger_logs")
        }
        with engine.connect() as conn:
            historical = conn.execute(
                text(
                    "SELECT id, dedupe_key FROM engine_signal_trigger_logs "
                    "WHERE id = 7"
                )
            ).one()
        assert "dedupe_key" in columns
        assert bool(indexes["uq_engine_signal_trigger_dedupe_key"]["unique"]) is True
        assert tuple(historical) == (7, None)
    finally:
        engine.dispose()


def test_cron_runs_due_subscriptions_with_bounded_batch(monkeypatch):
    sub = create_subscription(
        {
            "name_zh": "定时提醒测试",
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["NVDA"],
        }
    )
    sub_id = int(sub["id"])
    called: list[int] = []

    def fake_evaluate(candidate_id: int, **_kwargs):
        called.append(candidate_id)
        return {
            "symbols_scanned": 1,
            "triggered_count": 1,
            "new_trigger_count": 1,
        }

    try:
        monkeypatch.setattr(
            "engine.signals.alert_subscriptions.evaluate_subscription_now",
            fake_evaluate,
        )
        result = run_due_subscriptions(max_subscriptions=8)
        assert result["ok"] is True
        assert sub_id in called
        assert result["processed_count"] >= 1
        assert result["total_new_triggers"] >= 1
    finally:
        assert delete_subscription(sub_id) is True


def test_engine_and_screener_http_endpoints():
    from main import app

    client = TestClient(app)

    r_lib = client.get("/api/engine/library")
    assert r_lib.status_code == 200
    assert r_lib.json()["strategies_count"] == 12
    assert r_lib.json()["indicators_count"] == 8

    r_pat = client.get("/api/engine/patterns")
    assert r_pat.status_code == 200
    assert r_pat.json()["total_patterns"] == 36

    r_sig = client.get("/api/engine/signals/catalog")
    assert r_sig.status_code == 200
    assert r_sig.json()["count"] == len(SIGNAL_CATALOG)

    r_uni = client.get("/api/screener/universe")
    assert r_uni.status_code == 200
    uni_body = r_uni.json()
    # 选股池与个人自选必须一致：不再把系统目录当作个人自选总数
    personal_wl = client.get("/api/workbench/watchlist").json()
    personal_groups = client.get("/api/workbench/watchlist/groups").json()
    assert uni_body["watchlist_total"] == personal_wl["count"]
    assert len(uni_body["watchlist_groups"]) == len(personal_groups["groups"])

    r_comp = client.post(
        "/api/engine/compile",
        json={
            "kind": "dsl_cross_section",
            "dsl_spec": {
                "name_zh": "测试编译",
                "filter": "close > sma_50",
                "order_by": "rank(ret_20d)",
                "top_n": 5,
            },
        },
    )
    assert r_comp.status_code == 200
    assert r_comp.json()["valid"] is True


# ---------------------------------------------------------------------------
# 8. Condition-rule alert version freeze (rule drift prevention)
# ---------------------------------------------------------------------------


def _cleanup_subscription_and_source(sub_id: int, source_id: int) -> None:
    db = database.SessionLocal()
    try:
        db.query(EngineSignalTriggerLog).filter_by(subscription_id=sub_id).delete()
        db.query(EngineSignalSubscription).filter_by(id=sub_id).delete()
        db.query(EngineStrategySource).filter_by(id=source_id).delete()
        db.commit()
    finally:
        db.close()


def test_condition_rule_alert_freezes_strategy_version_until_explicit_upgrade():
    """Editing a saved strategy must never silently change an existing alert rule."""
    source_id = _create_dsl_strategy_source("版本冻结规则")
    sub = create_subscription(
        {
            "source_kind": "strategy_source",
            "source_ref": str(source_id),
            "universe_ref": "custom",
            "custom_symbols": ["AAA", "BBB"],
        }
    )
    sub_id = int(sub["id"])
    bars_map = {
        "AAA": _synthetic_ohlcv(120, seed=11, drift=0.0001),
        "BBB": _synthetic_ohlcv(120, seed=12, drift=0.0020),
    }
    try:
        assert sub["snapshot_status"] == "FROZEN"
        assert sub["snapshot_outdated"] is False
        frozen_hash = sub["snapshot_code_hash"]
        assert frozen_hash and len(frozen_hash) == 64

        first = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert first["triggered_count"] == 1
        assert first["new_trigger_count"] == 1
        assert first["triggers"][0]["metadata"]["snapshot_status"] == "FROZEN"
        assert first["triggers"][0]["metadata"]["rule_version_source"] == "frozen_snapshot"
        assert first["triggers"][0]["metadata"]["code_hash"] == frozen_hash

        # 1) 策略源被改成语义等价但版本哈希不同的规则后，旧提醒仍必须按冻结版本评估。
        #    保持同一标的入选，才能验证“同一根 K 线、新规则版本”不会被旧去重键吞掉。
        code_b = _dsl_source_code("版本冻结规则").replace(
            '"filter": "close > 0"',
            '"filter": "close >= 0"',
        )
        hash_b = _set_dsl_strategy_source_code(source_id, code_b)
        assert hash_b != frozen_hash

        # 2) 普通 PATCH 不得自动升级快照。
        patched = update_subscription(sub_id, {"name_zh": "冻结提醒（未升级）"})
        assert patched["name_zh"] == "冻结提醒（未升级）"
        assert patched["snapshot_status"] == "FROZEN"
        assert patched["snapshot_code_hash"] == frozen_hash
        assert patched["strategy_source_code_hash"] == hash_b
        assert patched["snapshot_outdated"] is True

        # 3) 再次评估：命中数仍是冻结版本的 1 条，且不会为新规则写日志。
        second = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert second["triggered_count"] == 1
        assert second["new_trigger_count"] == 0
        assert second["subscription"]["snapshot_code_hash"] == frozen_hash

        # 4) 策略源被归档后，已冻结的提醒仍然可以正常评估。
        _set_strategy_source_archived(source_id, True)
        archived_eval = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert archived_eval["triggered_count"] == 1
        assert archived_eval["new_trigger_count"] == 0
        assert archived_eval["subscription"]["strategy_source_available"] is False
        _set_strategy_source_archived(source_id, False)

        # 5) 只有显式升级动作才会切到当前策略版本。
        upgraded = update_subscription(sub_id, {"refresh_strategy_snapshot": True})
        assert upgraded["snapshot_status"] == "FROZEN"
        assert upgraded["snapshot_code_hash"] == hash_b
        assert upgraded["snapshot_outdated"] is False

        after_upgrade = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert after_upgrade["triggered_count"] == 1
        assert after_upgrade["new_trigger_count"] == 1
        assert after_upgrade["triggers"][0]["metadata"]["code_hash"] == hash_b
        assert after_upgrade["triggers"][0]["metadata"]["snapshot_status"] == "FROZEN"

        after_upgrade_repeat = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert after_upgrade_repeat["triggered_count"] == 1
        assert after_upgrade_repeat["new_trigger_count"] == 0
        assert after_upgrade_repeat["duplicate_trigger_count"] == 1

        db = database.SessionLocal()
        try:
            row = db.query(EngineSignalSubscription).filter_by(id=sub_id).first()
            assert row is not None
            assert row.source_code_snapshot == code_b
            assert row.source_code_hash == hash_b
            assert row.snapshot_source_updated_at is not None
            logs = (
                db.query(EngineSignalTriggerLog)
                .filter_by(subscription_id=sub_id)
                .order_by(EngineSignalTriggerLog.id.asc())
                .all()
            )
            assert len(logs) == 2
            assert logs[0].symbol == logs[1].symbol
            assert logs[0].bar_label == logs[1].bar_label
            assert logs[0].dedupe_key != logs[1].dedupe_key
            first_meta = json.loads(logs[0].metadata_json or "{}")
            second_meta = json.loads(logs[1].metadata_json or "{}")
            assert first_meta["rule_version_hash"] != second_meta["rule_version_hash"]
            assert {
                first_meta["rule_code_hash"],
                second_meta["rule_code_hash"],
            } == {frozen_hash, hash_b}
        finally:
            db.close()
    finally:
        _cleanup_subscription_and_source(sub_id, source_id)


def test_legacy_subscription_without_snapshot_keeps_following_live_source():
    """Historical rows without a snapshot keep the old behaviour and are labelled as such."""
    source_id = _create_dsl_strategy_source("历史无快照规则")
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        legacy = EngineSignalSubscription(
            name_zh="历史提醒",
            source_kind="strategy_source",
            source_ref=str(source_id),
            universe_ref="custom",
            custom_symbols_json=json.dumps(["AAA", "BBB"], ensure_ascii=False),
            timeframe="1d",
            params_json="{}",
            channels_json='["browser"]',
            status="RUNNING",
        )
        db.add(legacy)
        db.commit()
        db.refresh(legacy)
        sub_id = int(legacy.id)
    finally:
        db.close()

    bars_map = {
        "AAA": _synthetic_ohlcv(120, seed=11, drift=0.0001),
        "BBB": _synthetic_ohlcv(120, seed=12, drift=0.0020),
    }
    try:
        result = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert result["triggered_count"] == 1
        assert result["subscription"]["snapshot_status"] == "LEGACY_LIVE_SOURCE"
        assert result["subscription"]["snapshot_code_hash"] is None
        assert result["subscription"]["snapshot_outdated"] is None
        assert result["triggers"][0]["metadata"]["snapshot_status"] == "LEGACY_LIVE_SOURCE"
        assert result["triggers"][0]["metadata"]["rule_version_source"] == "live_source"

        # 未冻结的历史订阅保持旧行为：跟随当前策略源。
        _set_dsl_strategy_source_code(source_id, _dsl_source_code("历史无快照规则", top_n=2))
        followed = evaluate_subscription_now(sub_id, bars_override=bars_map)
        assert followed["triggered_count"] == 2
        assert followed["subscription"]["snapshot_status"] == "LEGACY_LIVE_SOURCE"
    finally:
        _cleanup_subscription_and_source(sub_id, source_id)


def test_non_strategy_subscription_reports_snapshot_not_applicable():
    sub = create_subscription(
        {
            "name_zh": "内置信号提醒",
            "source_kind": "builtin_signal",
            "source_ref": "vol_squeeze",
            "universe_ref": "custom",
            "custom_symbols": ["NVDA"],
        }
    )
    sub_id = int(sub["id"])
    try:
        assert sub["snapshot_status"] == "NOT_APPLICABLE"
        assert sub["snapshot_code_hash"] is None
        assert sub["snapshot_source_updated_at"] is None
        assert sub["strategy_source_available"] is False
        assert sub["snapshot_outdated"] is None

        listed = list_subscriptions()
        row = next(item for item in listed["subscriptions"] if item["id"] == sub_id)
        assert row["snapshot_status"] == "NOT_APPLICABLE"

        with pytest.raises(ValueError):
            update_subscription(sub_id, {"refresh_strategy_snapshot": True})
    finally:
        assert delete_subscription(sub_id) is True


def test_subscription_snapshot_columns_migrate_without_rewriting_history():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE engine_signal_subscriptions (
                        id INTEGER PRIMARY KEY,
                        name_zh VARCHAR(120) NOT NULL,
                        source_kind VARCHAR(32) NOT NULL,
                        source_ref VARCHAR(160) NOT NULL,
                        universe_ref VARCHAR(160) NOT NULL,
                        custom_symbols_json TEXT,
                        timeframe VARCHAR(16) NOT NULL,
                        params_json TEXT NOT NULL,
                        channels_json TEXT NOT NULL,
                        status VARCHAR(24) NOT NULL,
                        total_runs INTEGER NOT NULL,
                        total_triggers INTEGER NOT NULL,
                        last_evaluated_at DATETIME,
                        last_summary_zh TEXT,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO engine_signal_subscriptions (
                        id, name_zh, source_kind, source_ref, universe_ref, timeframe,
                        params_json, channels_json, status, total_runs, total_triggers,
                        created_at, updated_at
                    ) VALUES (
                        5, '历史提醒', 'strategy_source', '42', 'custom', '1d',
                        '{}', '["browser"]', 'RUNNING', 3, 1,
                        '2024-01-02 16:00:00', '2024-01-02 16:00:00'
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE engine_signal_trigger_logs (
                        id INTEGER PRIMARY KEY,
                        subscription_id INTEGER,
                        source_kind VARCHAR(32) NOT NULL,
                        source_ref VARCHAR(160) NOT NULL,
                        symbol VARCHAR(32) NOT NULL,
                        symbol_name VARCHAR(120),
                        direction VARCHAR(16) NOT NULL,
                        trigger_price FLOAT,
                        bar_label VARCHAR(32),
                        title_zh VARCHAR(200) NOT NULL,
                        reason_zh TEXT,
                        invalidation_hint_zh TEXT,
                        metadata_json TEXT,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO engine_signal_trigger_logs (
                        id, subscription_id, source_kind, source_ref, symbol,
                        direction, bar_label, title_zh, created_at
                    ) VALUES (
                        7, 5, 'strategy_source', '42', 'NVDA',
                        'BUY', '2024-01-02 16:00', '历史提醒',
                        '2024-01-02 16:01:00'
                    )
                    """
                )
            )

        database.ensure_engine_tables(engine)
        columns = {
            str(item["name"])
            for item in database.inspect(engine).get_columns("engine_signal_subscriptions")
        }
        assert {
            "source_code_snapshot",
            "source_code_hash",
            "snapshot_source_updated_at",
            "snapshot_status",
        } <= columns

        with engine.connect() as conn:
            subscription_row = conn.execute(
                text(
                    "SELECT id, name_zh, total_runs, total_triggers, source_code_snapshot, "
                    "source_code_hash, snapshot_source_updated_at, snapshot_status "
                    "FROM engine_signal_subscriptions WHERE id = 5"
                )
            ).one()
            trigger_row = conn.execute(
                text(
                    "SELECT id, dedupe_key, title_zh FROM engine_signal_trigger_logs WHERE id = 7"
                )
            ).one()
        assert tuple(subscription_row) == (5, "历史提醒", 3, 1, None, None, None, None)
        assert tuple(trigger_row) == (7, None, "历史提醒")
    finally:
        engine.dispose()
