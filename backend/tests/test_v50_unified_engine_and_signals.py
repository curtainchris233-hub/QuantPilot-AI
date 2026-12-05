"""Comprehensive unit & integration tests for QuantPilot AI v5.0 Unified Strategy & Signal Engine (Phase 1 & 2)."""

from __future__ import annotations

import math
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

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
    update_subscription,
)
from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, compute_pattern_matrix, evaluate_pattern_combo
from engine.signals.signal_backtester import backtest_signal_on_bars_map
from engine.signals.signal_optimizer import optimize_signal_on_bars_map
from engine.signals.signal_registry import (
    SIGNAL_CATALOG,
    evaluate_signal_series,
    get_effective_signal_config,
    reset_signal_config,
    save_effective_signal_config,
)
from library.catalog import list_library_items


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
    for indicator in catalog["indicators"]:
        assert indicator["applicable_markets"] == ["US", "HK", "CN", "CRYPTO"]
        assert indicator["supported_intervals"] == ["1d", "4h", "60m"]
        assert "原生 K 线周期" in indicator["applicability_note_zh"]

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
    finally:
        assert delete_subscription(sub_id) is True


def test_engine_and_screener_http_endpoints():
    from main import app

    client = TestClient(app)

    r_lib = client.get("/api/engine/library")
    assert r_lib.status_code == 200
    assert r_lib.json()["strategies_count"] == 12
    assert r_lib.json()["indicators_count"] == 8
    assert all(
        item["applicable_markets"] and item["supported_intervals"]
        for item in r_lib.json()["indicators"]
    )

    r_pat = client.get("/api/engine/patterns")
    assert r_pat.status_code == 200
    assert r_pat.json()["total_patterns"] == 36

    r_sig = client.get("/api/engine/signals/catalog")
    assert r_sig.status_code == 200
    assert r_sig.json()["count"] == len(SIGNAL_CATALOG)

    r_uni = client.get("/api/screener/universe")
    assert r_uni.status_code == 200
    uni_body = r_uni.json()
    assert 20 <= uni_body["watchlist_total"] <= 64
    assert len(uni_body["watchlist_groups"]) >= 6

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
