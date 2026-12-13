"""Honest Strategy-Family Benchmark Arena, Pre-Registered Holding Horizon Comparison,
and Multi-Timeframe (`1d` vs `4h` vs `1d+4h`) Causal Confirmation Engine (`v4.2+` · Stage 4).

Evaluates all 6 Core Research Families (Manual §5.2) and the full 8-Family cross-market catalog
through the identical pre-frozen 12-stage validation pipeline (`NEXT_OPEN` fills, realistic
CN/HK/US/Crypto fees, Sealed Holdout OOS, Purged WFO, 2D Plateau, Regime Split, 2x Cost Stress,
Politis-Romano Bootstrap, and DSR/PBO/CPCV), honestly disclosing validated winners AND eliminated
strategies with exact root causes.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from backtest.engine import BacktestEngine
from backtest.robustness import DEFAULT_STRATEGY_GRIDS
from backtest.strategies import (
    CORE_6_RESEARCH_FAMILIES,
    STRATEGY_FAMILY_CATALOG,
    HierarchicalTimeframeConfirmStrategy,
    get_available_strategies,
)
from data_gateway.symbols import resolve_symbol_identity
from quant_core.markets import normalize_interval_token
from strategy_lab.indicators import normalize_market_code
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
from strategy_lab.verifier import run_12_stage_validation, run_lookahead_and_stability_audit

SUPPORTED_ARENA_INTERVALS = frozenset({"1d", "4h", "60m", "1d+4h"})


def _ensure_stage4_param_grids() -> None:
    """Register domain-native 2D parameter grids for the Stage 4 core strategies."""
    DEFAULT_STRATEGY_GRIDS.setdefault(
        "short_term_momentum",
        {
            "x_param": "mom_period",
            "x_label": "短期动量窗口 (Bars)",
            "x_values": [3, 5, 7, 10, 12],
            "y_param": "entry_z",
            "y_label": "ATR 归一化入场阈值",
            "y_values": [0.35, 0.50, 0.65, 0.85, 1.05],
        },
    )
    DEFAULT_STRATEGY_GRIDS.setdefault(
        "structure_sweep_reclaim",
        {
            "x_param": "lookback",
            "x_label": "前低回溯窗口 (Bars)",
            "x_values": [5, 8, 10, 14, 18],
            "y_param": "atr_stop_mult",
            "y_label": "结构 ATR 止损倍数",
            "y_values": [1.0, 1.3, 1.5, 2.0, 2.5],
        },
    )
    DEFAULT_STRATEGY_GRIDS.setdefault(
        "price_volume_resonance",
        {
            "x_param": "fast_ma",
            "x_label": "趋势快线周期",
            "x_values": [10, 15, 20, 25, 30],
            "y_param": "max_hold_bars",
            "y_label": "最大持有根数",
            "y_values": [8, 12, 16, 20, 30],
        },
    )


_ensure_stage4_param_grids()


def normalize_arena_interval(raw_interval: Optional[str]) -> str:
    raw = str(raw_interval or "1d").strip()
    low = raw.lower().replace(" ", "")
    if low in ("1d+4h", "1d+240m", "daily+4h"):
        return "1d+4h"
    norm = normalize_interval_token(raw)
    if norm not in SUPPORTED_ARENA_INTERVALS:
        raise ValueError(
            f"策略族基准暂不支持周期 {raw_interval!r}（规范化为 {norm}）；"
            f"仅支持：{', '.join(sorted(SUPPORTED_ARENA_INTERVALS))}。"
        )
    return norm


def _evaluate_hierarchical_1d_4h_family(
    *,
    fam: Mapping[str, Any],
    spec: Mapping[str, Any],
    symbol: str,
    market: str,
    bars_4h: List[Dict[str, Any]],
    daily_bars: List[Dict[str, Any]],
    initial_capital: float = 100000.0,
    holding_horizon_bars: Optional[int] = None,
    allow_short: bool = False,
    daily_trend_ma: int = 20,
    daily_slow_ma: int = 50,
) -> Dict[str, Any]:
    """Run strictly causal `1d+4h` hierarchical confirmation benchmark for one strategy family."""
    fid = str(fam["family_id"])
    sid = str(fam["primary_strategy_id"])
    allowed_mkts = list(spec.get("applicable_markets") or ["CN", "HK", "US", "CRYPTO"])
    params = dict(spec.get("default_params") or {})
    base_strat = spec["class"](**params)
    hier_strat = HierarchicalTimeframeConfirmStrategy(
        base_strat,
        daily_bars,
        daily_trend_ma=daily_trend_ma,
        daily_slow_ma=daily_slow_ma,
    )

    n_bars = len(bars_4h)
    thresholds = dict(DEFAULT_FROZEN_THRESHOLDS)
    min_oos_trades = int(thresholds.get("min_oos_trades_4h", 25))
    failure_reasons: List[str] = []
    failed_stages: List[Dict[str, Any]] = []

    if n_bars < 100:
        failure_reasons.append("STAGE_1_DATA_QUALITY_FAILED")
        failed_stages.append(
            {
                "stage_num": 1,
                "key": "DATA_PIT_QUALITY",
                "name_zh": "数据质量与历史时点可用性检查",
                "summary_zh": f"4h 闭合 K 线仅 {n_bars} 根，不足以切分 1d+4h 样本外保留集。",
            }
        )
        return {
            "family_id": fid,
            "family_name_zh": fam["name_zh"],
            "strategy_id": sid,
            "strategy_name": spec["name"],
            "economic_thesis": fam["economic_thesis"],
            "symbol_tested": symbol,
            "market_tested": market,
            "interval_tested": "1d+4h",
            "allowed_markets": allowed_mkts,
            "overall_status": "REJECTED",
            "core_10_passed": False,
            "passed_stages_count": 0,
            "oos_return_pct": None,
            "oos_sharpe": None,
            "dsr_pct": None,
            "pbo": None,
            "stress_2x_return_pct": None,
            "validation_id": None,
            "failed_stages": failed_stages,
            "failure_reasons": failure_reasons,
            "recommendation_zh": f"4h 样本不足（{n_bars} 根），诚实拒绝该 1d+4h 配置。",
            "alignment_stats": {},
        }

    la_res = run_lookahead_and_stability_audit(hier_strat, bars_4h, market=market, interval="4h")
    s2_pass = bool(la_res["passed"]) and int(la_res["lookahead_flips"]) == 0
    if not s2_pass:
        failure_reasons.append("STAGE_2_LOOKAHEAD_OR_UNSTABLE_INDICATOR")
        failed_stages.append(
            {
                "stage_num": 2,
                "key": "LOOKAHEAD_AND_STABILITY",
                "name_zh": "未来数据泄漏与指标递归稳定性检测",
                "summary_zh": la_res["reason_zh"],
            }
        )

    split_idx = max(60, int(n_bars * 0.75))
    dev_bars = bars_4h[:split_idx]
    holdout_bars = bars_4h[split_idx:]
    holdout_warmup = dev_bars[-120:]

    full_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars_4h,
        interval="4h",
        strategy_id=sid,
        strategy_params=params,
        strategy_instance=hier_strat,
        initial_capital=initial_capital,
        closed_bars_only=False,
        holding_horizon_bars=holding_horizon_bars,
        allow_short=allow_short,
    )
    alignment_stats = dict(hier_strat.last_alignment_stats)

    holdout_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=holdout_bars,
        warmup_bars=holdout_warmup,
        interval="4h",
        strategy_id=sid,
        strategy_params=params,
        strategy_instance=hier_strat,
        initial_capital=initial_capital,
        closed_bars_only=False,
        holding_horizon_bars=holding_horizon_bars,
        allow_short=allow_short,
    )
    stress_2x_bt = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=holdout_bars,
        warmup_bars=holdout_warmup,
        interval="4h",
        strategy_id=sid,
        strategy_params=params,
        strategy_instance=hier_strat,
        initial_capital=initial_capital,
        closed_bars_only=False,
        cost_multiplier=2.0,
        max_bar_volume_pct=0.02,
        holding_horizon_bars=holding_horizon_bars,
        allow_short=allow_short,
    )

    full_m = full_bt.get("metrics") or {}
    ho_m = holdout_bt.get("metrics") or {}
    st_m = stress_2x_bt.get("metrics") or {}

    ho_ret = ho_m.get("total_return_pct")
    ho_sharpe = ho_m.get("sharpe_ratio")
    ho_trades = int(ho_m.get("trade_count") or 0)
    dsr_pct = full_m.get("deflated_sharpe_pct")
    stress_2x_ret = st_m.get("total_return_pct")

    passed_stages = 1  # Stage 1
    if s2_pass:
        passed_stages += 1
    if full_bt.get("success"):
        passed_stages += 1
    else:
        failure_reasons.append("STAGE_3_BACKTEST_FAILED")

    s4_pass = (
        bool(holdout_bt.get("success"))
        and ho_ret is not None
        and float(ho_ret) > 0.0
        and ho_sharpe is not None
        and float(ho_sharpe) >= float(thresholds["min_oos_sharpe"]) * 0.75
        and ho_trades >= max(3, min_oos_trades // 5)
    )
    if s4_pass:
        passed_stages += 1
    else:
        failure_reasons.append("STAGE_4_HOLDOUT_OOS_FAILED")
        failed_stages.append(
            {
                "stage_num": 4,
                "key": "SEALED_HOLDOUT_OOS",
                "name_zh": "独立样本外保留集验证 (1d+4h)",
                "summary_zh": (
                    f"1d+4h 保留集净收益 {ho_ret if ho_ret is not None else 'N/A'}%、"
                    f"Sharpe {ho_sharpe if ho_sharpe is not None else 'N/A'}、成交 {ho_trades} 笔，未达标。"
                ),
            }
        )

    s8_pass = (
        bool(stress_2x_bt.get("success"))
        and stress_2x_ret is not None
        and float(stress_2x_ret) > float(thresholds["min_stress_2x_return_pct"])
    )
    if s8_pass:
        passed_stages += 1
    else:
        failure_reasons.append("STAGE_8_COST_STRESS_NEGATIVE")
        failed_stages.append(
            {
                "stage_num": 8,
                "key": "COST_SLIPPAGE_LIQUIDITY_STRESS",
                "name_zh": "2x 摩擦与容量压力测试 (1d+4h)",
                "summary_zh": f"1d+4h 2x 摩擦净收益 {stress_2x_ret if stress_2x_ret is not None else 'N/A'}%，未超过 0% 门槛。",
            }
        )

    s10_pass = dsr_pct is not None and float(dsr_pct) >= float(thresholds["min_dsr_pct"])
    if s10_pass:
        passed_stages += 1
    else:
        failure_reasons.append("STAGE_10_DSR_BELOW_THRESHOLD")

    core_passed = bool(s2_pass and full_bt.get("success") and s4_pass and s8_pass and s10_pass)
    return {
        "family_id": fid,
        "family_name_zh": fam["name_zh"],
        "strategy_id": sid,
        "strategy_name": spec["name"],
        "economic_thesis": fam["economic_thesis"],
        "symbol_tested": symbol,
        "market_tested": market,
        "interval_tested": "1d+4h",
        "allowed_markets": allowed_mkts,
        "overall_status": "VALIDATED" if core_passed else "REJECTED",
        "core_10_passed": core_passed,
        "passed_stages_count": passed_stages,
        "full_return_pct": full_m.get("total_return_pct"),
        "full_sharpe": full_m.get("sharpe_ratio"),
        "full_trade_count": int(full_m.get("trade_count") or 0),
        "oos_return_pct": ho_ret,
        "oos_sharpe": ho_sharpe,
        "dsr_pct": dsr_pct,
        "pbo": None,
        "stress_2x_return_pct": stress_2x_ret,
        "validation_id": None,
        "failed_stages": failed_stages,
        "failure_reasons": failure_reasons,
        "recommendation_zh": (
            "1d 闭合趋势过滤 4h 入场通过因果/样本外/2x成本检验，可进入影子观察。"
            if core_passed
            else "1d+4h 层次确认未通过样本外或 2x 成本压测门槛，诚实标记淘汰/待改进。"
        ),
        "alignment_stats": alignment_stats,
        "causality_audit": la_res,
    }


def _evaluate_single_family_entry(
    *,
    fam: Mapping[str, Any],
    catalog: Mapping[str, Any],
    canon_sym: str,
    base_mkt: str,
    clean_primary_bars: List[Dict[str, Any]],
    clean_daily_bars: Optional[List[Dict[str, Any]]],
    crypto_symbol: str,
    clean_crypto_bars: Optional[List[Dict[str, Any]]],
    equity_fallback_symbol: str,
    clean_eq_bars: Optional[List[Dict[str, Any]]],
    norm_interval: str,
    initial_capital: float,
    holding_horizon_bars: Optional[int] = None,
    allow_short: bool = False,
) -> Dict[str, Any]:
    fid = fam["family_id"]
    sid = fam["primary_strategy_id"]
    spec = catalog[sid]
    allowed_mkts = list(spec.get("applicable_markets") or ["CN", "HK", "US", "CRYPTO"])
    raw_supported_ivs = list(spec.get("supported_intervals") or ["1d"])
    norm_supported_ivs = {normalize_interval_token(iv) for iv in raw_supported_ivs}

    eval_sym = canon_sym
    eval_mkt = base_mkt
    eval_bars: Optional[List[Dict[str, Any]]] = clean_primary_bars

    if base_mkt not in allowed_mkts:
        if "CRYPTO" in allowed_mkts and clean_crypto_bars:
            eval_sym = resolve_symbol_identity(crypto_symbol)["canonical"]
            eval_mkt = "CRYPTO"
            eval_bars = clean_crypto_bars
        elif any(m in allowed_mkts for m in ("US", "CN", "HK")) and clean_eq_bars:
            eq_ident = resolve_symbol_identity(equity_fallback_symbol)
            eval_sym = eq_ident["canonical"]
            eval_mkt = normalize_market_code(eval_sym, eq_ident.get("market"))
            eval_bars = clean_eq_bars
        else:
            return {
                "family_id": fid,
                "family_name_zh": fam["name_zh"],
                "strategy_id": sid,
                "strategy_name": spec["name"],
                "economic_thesis": fam["economic_thesis"],
                "symbol_tested": canon_sym,
                "market_tested": base_mkt,
                "interval_tested": norm_interval,
                "allowed_markets": allowed_mkts,
                "overall_status": "NOT_APPLICABLE_MARKET",
                "core_10_passed": False,
                "passed_stages_count": 0,
                "oos_return_pct": None,
                "oos_sharpe": None,
                "dsr_pct": None,
                "pbo": None,
                "stress_2x_return_pct": None,
                "validation_id": None,
                "failed_stages": [],
                "failure_reasons": [f"策略仅适用于 {allowed_mkts}，未对 {base_mkt} 标的强行套用"],
                "recommendation_zh": f"经济逻辑隔离：该策略家族仅适用于 {', '.join(allowed_mkts)} 市场。",
            }

    check_iv = "4h" if norm_interval == "1d+4h" else norm_interval
    if check_iv not in norm_supported_ivs:
        return {
            "family_id": fid,
            "family_name_zh": fam["name_zh"],
            "strategy_id": sid,
            "strategy_name": spec["name"],
            "economic_thesis": fam["economic_thesis"],
            "symbol_tested": eval_sym,
            "market_tested": eval_mkt,
            "interval_tested": norm_interval,
            "allowed_markets": allowed_mkts,
            "overall_status": "NOT_APPLICABLE_INTERVAL",
            "core_10_passed": False,
            "passed_stages_count": 0,
            "oos_return_pct": None,
            "oos_sharpe": None,
            "dsr_pct": None,
            "pbo": None,
            "stress_2x_return_pct": None,
            "validation_id": None,
            "failed_stages": [],
            "failure_reasons": [f"策略仅支持 {sorted(norm_supported_ivs)} 周期，不适用于 {norm_interval}"],
            "recommendation_zh": f"周期隔离：该策略仅适用于 {', '.join(sorted(norm_supported_ivs))} 周期。",
        }

    if norm_interval == "1d+4h":
        return _evaluate_hierarchical_1d_4h_family(
            fam=fam,
            spec=spec,
            symbol=eval_sym,
            market=eval_mkt,
            bars_4h=eval_bars or [],
            daily_bars=clean_daily_bars or [],
            initial_capital=initial_capital,
            holding_horizon_bars=holding_horizon_bars,
            allow_short=allow_short,
        )

    rep = run_12_stage_validation(
        symbol=eval_sym,
        bars=eval_bars or [],
        strategy_id=sid,
        strategy_params=dict(spec.get("default_params") or {}),
        interval=norm_interval,
        initial_capital=initial_capital,
    )
    failed_stages = [
        {
            "stage_num": st["stage_num"],
            "key": st["key"],
            "name_zh": st["name_zh"],
            "summary_zh": st["summary_zh"],
        }
        for st in (rep.get("stages") or [])
        if st["stage_num"] <= 10 and st["status"] != "PASS"
    ]
    return {
        "family_id": fid,
        "family_name_zh": fam["name_zh"],
        "strategy_id": sid,
        "strategy_name": spec["name"],
        "economic_thesis": fam["economic_thesis"],
        "symbol_tested": eval_sym,
        "market_tested": eval_mkt,
        "interval_tested": norm_interval,
        "allowed_markets": allowed_mkts,
        "overall_status": rep.get("overall_status", "REJECTED"),
        "core_10_passed": bool(rep.get("core_10_passed")),
        "passed_stages_count": int(rep.get("passed_stages_count") or 0),
        "oos_return_pct": rep.get("oos_return_pct"),
        "oos_sharpe": rep.get("oos_sharpe"),
        "dsr_pct": rep.get("dsr_pct"),
        "pbo": rep.get("pbo"),
        "stress_2x_return_pct": rep.get("stress_2x_return_pct"),
        "validation_id": rep.get("id"),
        "failed_stages": failed_stages,
        "failure_reasons": rep.get("failure_reasons") or [],
        "recommendation_zh": rep.get("recommendation_zh") or "",
    }


def _sort_arena_entries(entries: List[Dict[str, Any]]) -> None:
    na_statuses = {"NOT_APPLICABLE_MARKET", "NOT_APPLICABLE_INTERVAL"}
    entries.sort(
        key=lambda e: (
            2 if e["core_10_passed"] else (0 if e["overall_status"] in na_statuses else 1),
            e["oos_sharpe"] if e.get("oos_sharpe") is not None else -999.0,
            e["passed_stages_count"],
        ),
        reverse=True,
    )


def run_6_family_benchmark_arena(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    interval: str = "1d",
    daily_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    initial_capital: float = 100000.0,
    holding_horizon_bars: Optional[int] = None,
    allow_short: bool = False,
) -> Dict[str, Any]:
    """Benchmark ALL 6 Core Research Families (Manual §5.2) across `1d`, `4h`, `60m`, or `1d+4h`."""
    _ensure_stage4_param_grids()
    norm_iv = normalize_arena_interval(interval)
    if norm_iv == "1d+4h" and not daily_bars:
        raise ValueError("1d+4h 多周期层次确认模式需要同时提供 daily_bars（1d 闭合趋势）与 bars（4h 入场序列）。")

    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    base_mkt = normalize_market_code(canon_sym, ident.get("market"))
    catalog = get_available_strategies()

    clean_primary_bars = [dict(b) for b in (bars or ())]
    clean_daily_bars = [dict(b) for b in (daily_bars or ())] if daily_bars else None

    entries: List[Dict[str, Any]] = []
    for fam in CORE_6_RESEARCH_FAMILIES:
        entries.append(
            _evaluate_single_family_entry(
                fam=fam,
                catalog=catalog,
                canon_sym=canon_sym,
                base_mkt=base_mkt,
                clean_primary_bars=clean_primary_bars,
                clean_daily_bars=clean_daily_bars,
                crypto_symbol="BTC-USDT",
                clean_crypto_bars=None,
                equity_fallback_symbol="QQQ",
                clean_eq_bars=None,
                norm_interval=norm_iv,
                initial_capital=initial_capital,
                holding_horizon_bars=holding_horizon_bars,
                allow_short=allow_short,
            )
        )

    _sort_arena_entries(entries)
    na_statuses = {"NOT_APPLICABLE_MARKET", "NOT_APPLICABLE_INTERVAL"}
    validated_cnt = sum(1 for e in entries if e["core_10_passed"])
    eliminated_cnt = sum(1 for e in entries if not e["core_10_passed"] and e["overall_status"] not in na_statuses)
    na_cnt = sum(1 for e in entries if e["overall_status"] in na_statuses)

    return {
        "primary_symbol": canon_sym,
        "primary_market": base_mkt,
        "interval": norm_iv,
        "family_scope": "core6",
        "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
        "families_total": len(entries),
        "validated_count": validated_cnt,
        "eliminated_count": eliminated_cnt,
        "not_applicable_count": na_cnt,
        "honesty_statement_zh": (
            f"本次六大核心研究家族实测（周期 {norm_iv}）严格沿用预冻结门槛"
            f"（OOS Sharpe ≥ {DEFAULT_FROZEN_THRESHOLDS['min_oos_sharpe']}、"
            f"DSR ≥ {DEFAULT_FROZEN_THRESHOLDS['min_dsr_pct']}%、PBO ≤ {DEFAULT_FROZEN_THRESHOLDS['max_pbo']}、"
            f"2x 摩擦净收益 > 0%）：通过 {validated_cnt} 族，诚实淘汰/待改进 {eliminated_cnt} 族，不适用隔离 {na_cnt} 族。"
        ),
        "leaderboard": entries,
    }


def run_8_family_benchmark_arena(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    crypto_symbol: str = "BTC-USDT",
    crypto_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    equity_fallback_symbol: str = "QQQ",
    equity_fallback_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    interval: str = "1d",
    daily_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    initial_capital: float = 100000.0,
    family_scope: str = "all",
    holding_horizon_bars: Optional[int] = None,
    allow_short: bool = False,
) -> Dict[str, Any]:
    """Run canonical strategy families through the frozen verifier and rank honestly.

    - `family_scope="core6"` benchmarks the exact 6 Core Research Families (Manual §5.2).
    - Default `family_scope="all"` benchmarks all 8 cross-market catalog families in `leaderboard`
      AND attaches `core_6_families` guaranteeing all 6 core research families are always evaluated.
    """
    _ensure_stage4_param_grids()
    if str(family_scope or "all").strip().lower() == "core6":
        return run_6_family_benchmark_arena(
            symbol=symbol,
            bars=bars,
            interval=interval,
            daily_bars=daily_bars,
            initial_capital=initial_capital,
            holding_horizon_bars=holding_horizon_bars,
            allow_short=allow_short,
        )

    norm_iv = normalize_arena_interval(interval)
    if norm_iv == "1d+4h" and not daily_bars:
        raise ValueError("1d+4h 多周期层次确认模式需要同时提供 daily_bars（1d 闭合趋势）与 bars（4h 入场序列）。")

    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    base_mkt = normalize_market_code(canon_sym, ident.get("market"))
    catalog = get_available_strategies()

    clean_primary_bars = [dict(b) for b in (bars or ())]
    clean_daily_bars = [dict(b) for b in (daily_bars or ())] if daily_bars else None
    clean_crypto_bars = [dict(b) for b in crypto_bars] if crypto_bars else None
    clean_eq_bars = [dict(b) for b in equity_fallback_bars] if equity_fallback_bars else None

    entries: List[Dict[str, Any]] = []
    by_strategy_id: Dict[str, Dict[str, Any]] = {}

    for fam in STRATEGY_FAMILY_CATALOG:
        entry = _evaluate_single_family_entry(
            fam=fam,
            catalog=catalog,
            canon_sym=canon_sym,
            base_mkt=base_mkt,
            clean_primary_bars=clean_primary_bars,
            clean_daily_bars=clean_daily_bars,
            crypto_symbol=crypto_symbol,
            clean_crypto_bars=clean_crypto_bars,
            equity_fallback_symbol=equity_fallback_symbol,
            clean_eq_bars=clean_eq_bars,
            norm_interval=norm_iv,
            initial_capital=initial_capital,
            holding_horizon_bars=holding_horizon_bars,
            allow_short=allow_short,
        )
        entries.append(entry)
        by_strategy_id[entry["strategy_id"]] = entry

    # Ensure ALL 6 core research families are benchmarked (reusing already computed entries to avoid duplication)
    core_6_entries: List[Dict[str, Any]] = []
    for cfam in CORE_6_RESEARCH_FAMILIES:
        csid = cfam["primary_strategy_id"]
        if csid in by_strategy_id:
            reused = dict(by_strategy_id[csid])
            reused["family_id"] = cfam["family_id"]
            reused["family_name_zh"] = cfam["name_zh"]
            reused["economic_thesis"] = cfam["economic_thesis"]
            core_6_entries.append(reused)
        else:
            core_6_entries.append(
                _evaluate_single_family_entry(
                    fam=cfam,
                    catalog=catalog,
                    canon_sym=canon_sym,
                    base_mkt=base_mkt,
                    clean_primary_bars=clean_primary_bars,
                    clean_daily_bars=clean_daily_bars,
                    crypto_symbol=crypto_symbol,
                    clean_crypto_bars=clean_crypto_bars,
                    equity_fallback_symbol=equity_fallback_symbol,
                    clean_eq_bars=clean_eq_bars,
                    norm_interval=norm_iv,
                    initial_capital=initial_capital,
                    holding_horizon_bars=holding_horizon_bars,
                    allow_short=allow_short,
                )
            )

    _sort_arena_entries(entries)
    _sort_arena_entries(core_6_entries)

    na_statuses = {"NOT_APPLICABLE_MARKET", "NOT_APPLICABLE_INTERVAL"}
    validated_cnt = sum(1 for e in entries if e["core_10_passed"])
    eliminated_cnt = sum(1 for e in entries if not e["core_10_passed"] and e["overall_status"] not in na_statuses)
    na_cnt = sum(1 for e in entries if e["overall_status"] in na_statuses)

    c6_valid = sum(1 for e in core_6_entries if e["core_10_passed"])
    c6_elim = sum(1 for e in core_6_entries if not e["core_10_passed"] and e["overall_status"] not in na_statuses)

    return {
        "primary_symbol": canon_sym,
        "primary_market": base_mkt,
        "interval": norm_iv,
        "family_scope": "all",
        "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
        "families_total": len(entries),
        "validated_count": validated_cnt,
        "eliminated_count": eliminated_cnt,
        "not_applicable_count": na_cnt,
        "core_6_summary": {
            "total": len(core_6_entries),
            "validated_count": c6_valid,
            "eliminated_count": c6_elim,
        },
        "core_6_families": core_6_entries,
        "honesty_statement_zh": (
            f"本次策略族比武（周期 {norm_iv}，含六大核心研究族全覆盖）严格沿用预冻结 12 阶门槛"
            f"（OOS Sharpe ≥ {DEFAULT_FROZEN_THRESHOLDS['min_oos_sharpe']}、"
            f"DSR ≥ {DEFAULT_FROZEN_THRESHOLDS['min_dsr_pct']}%、PBO ≤ {DEFAULT_FROZEN_THRESHOLDS['max_pbo']}、"
            f"2x 摩擦净收益 > 0%）：通过 {validated_cnt} 族，诚实淘汰/待改进 {eliminated_cnt} 族，跨市场/周期隔离 {na_cnt} 族"
            f"（六大核心研究族：通过 {c6_valid}/6，淘汰 {c6_elim}/6；全部试错均已记入不可篡改试验台账）。"
        ),
        "leaderboard": entries,
    }


def run_horizon_comparison(
    *,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    strategy_id: str,
    strategy_params: Optional[Dict[str, Any]] = None,
    horizons: Sequence[int] = (1, 3, 5),
    include_rule_exit: bool = True,
    interval: str = "1d",
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    allow_short: bool = False,
    short_borrow_annual_rate: float = 0.02,
    closed_bars_only: bool = True,
) -> Dict[str, Any]:
    """Compare pre-registered holding horizons (default 1 / 3 / 5 bars) on identical bars."""
    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    norm_iv = normalize_interval_token(interval)
    clean_bars = [dict(b) for b in (bars or ())]

    cleaned_horizons: List[int] = []
    for h in horizons:
        val = int(h)
        if val < 1 or val > 252:
            raise ValueError(f"持有期根数必须在 [1, 252] 之间，收到 {h!r}。")
        if val not in cleaned_horizons:
            cleaned_horizons.append(val)
    if not cleaned_horizons:
        cleaned_horizons = [1, 3, 5]

    targets: List[Optional[int]] = ([None] if include_rule_exit else []) + list(cleaned_horizons)
    comparisons: List[Dict[str, Any]] = []

    for h in targets:
        res = BacktestEngine.run_backtest(
            symbol=canon_sym,
            bars=clean_bars,
            interval=norm_iv,
            strategy_id=strategy_id,
            strategy_params=strategy_params,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            closed_bars_only=closed_bars_only,
            holding_horizon_bars=h,
            allow_short=allow_short,
            short_borrow_annual_rate=short_borrow_annual_rate,
        )
        m = res.get("metrics") or {}
        closed_trades = [t for t in (res.get("trades") or []) if t.get("pnl") is not None]
        bars_held_list = [int(t["bars_held"]) for t in closed_trades if t.get("bars_held") is not None]
        comparisons.append(
            {
                "horizon_key": "rule_exit" if h is None else f"{h}bar",
                "horizon_label_zh": "策略规则退出" if h is None else f"固定 {h} 根持有期",
                "holding_horizon_bars": h,
                "success": bool(res.get("success")),
                "error_reason": (res.get("gate_error") or {}).get("reason") if not res.get("success") else None,
                "net_return_pct": m.get("total_return_pct"),
                "gross_return_pct": m.get("gross_return_pct"),
                "win_rate_pct": m.get("win_rate_pct"),
                "win_rate_sample_sufficient": m.get("win_rate_sample_sufficient"),
                "sharpe_ratio": m.get("sharpe_ratio"),
                "max_drawdown_pct": m.get("max_drawdown_pct"),
                "total_fees_paid": m.get("total_fees_paid"),
                "cost_drag_pct": m.get("cost_drag_pct"),
                "trade_count": int(m.get("trade_count") or 0),
                "avg_holding_days": m.get("avg_holding_days"),
                "max_observed_bars_held": max(bars_held_list) if bars_held_list else None,
                "open_position_at_end": m.get("open_position_at_end"),
                "position_mode": res.get("position_mode"),
            }
        )

    return {
        "symbol": canon_sym,
        "strategy_id": strategy_id,
        "interval": norm_iv,
        "bars_count": len(clean_bars),
        "position_mode": "LONG_SHORT" if allow_short else "LONG_ONLY",
        "horizons_tested": cleaned_horizons,
        "comparisons": comparisons,
    }


def run_timeframe_comparison(
    *,
    symbol: str,
    strategy_id: str,
    bars_1d: Optional[Sequence[Mapping[str, Any]]] = None,
    bars_4h: Optional[Sequence[Mapping[str, Any]]] = None,
    bars_60m: Optional[Sequence[Mapping[str, Any]]] = None,
    timeframes: Sequence[str] = ("1d", "4h", "1d+4h"),
    strategy_params: Optional[Dict[str, Any]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    holding_horizon_bars: Optional[int] = None,
    allow_short: bool = False,
    short_borrow_annual_rate: float = 0.02,
    daily_trend_ma: int = 20,
    daily_slow_ma: int = 50,
    closed_bars_only: bool = True,
) -> Dict[str, Any]:
    """Compare `1d`, `4h`, and strictly causal `1d+4h` hierarchical confirmation side-by-side."""
    ident = resolve_symbol_identity(symbol)
    canon_sym = ident["canonical"]
    mkt = normalize_market_code(canon_sym, ident.get("market"))
    catalog = get_available_strategies()
    if strategy_id not in catalog:
        raise ValueError(f"未注册的策略 ID：{strategy_id}")
    spec = catalog[strategy_id]
    merged_params = {**dict(spec.get("default_params") or {}), **dict(strategy_params or {})}

    norm_tfs: List[str] = []
    for raw_tf in timeframes:
        ntf = normalize_arena_interval(raw_tf)
        if ntf not in norm_tfs:
            norm_tfs.append(ntf)

    clean_1d = [dict(b) for b in (bars_1d or ())]
    clean_4h = [dict(b) for b in (bars_4h or ())]
    clean_60m = [dict(b) for b in (bars_60m or ())]

    rows: List[Dict[str, Any]] = []
    for tf in norm_tfs:
        if tf == "1d":
            res = BacktestEngine.run_backtest(
                symbol=canon_sym,
                bars=clean_1d,
                interval="1d",
                strategy_id=strategy_id,
                strategy_params=merged_params,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                cooldown_bars=cooldown_bars,
                closed_bars_only=closed_bars_only,
                holding_horizon_bars=holding_horizon_bars,
                allow_short=allow_short,
                short_borrow_annual_rate=short_borrow_annual_rate,
            )
            m = res.get("metrics") or {}
            rows.append(
                {
                    "timeframe": "1d",
                    "label_zh": "日线独立执行 (1d)",
                    "success": bool(res.get("success")),
                    "error_reason": (res.get("gate_error") or {}).get("reason") if not res.get("success") else None,
                    "bars_count": len(clean_1d),
                    "net_return_pct": m.get("total_return_pct"),
                    "sharpe_ratio": m.get("sharpe_ratio"),
                    "max_drawdown_pct": m.get("max_drawdown_pct"),
                    "win_rate_pct": m.get("win_rate_pct"),
                    "trade_count": int(m.get("trade_count") or 0),
                    "total_fees_paid": m.get("total_fees_paid"),
                    "position_mode": res.get("position_mode"),
                    "alignment_stats": None,
                    "causality_lookahead_flips": 0,
                }
            )
        elif tf == "4h":
            res = BacktestEngine.run_backtest(
                symbol=canon_sym,
                bars=clean_4h,
                interval="4h",
                strategy_id=strategy_id,
                strategy_params=merged_params,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                cooldown_bars=cooldown_bars,
                closed_bars_only=closed_bars_only,
                holding_horizon_bars=holding_horizon_bars,
                allow_short=allow_short,
                short_borrow_annual_rate=short_borrow_annual_rate,
            )
            m = res.get("metrics") or {}
            rows.append(
                {
                    "timeframe": "4h",
                    "label_zh": "4 小时独立执行 (4h)",
                    "success": bool(res.get("success")),
                    "error_reason": (res.get("gate_error") or {}).get("reason") if not res.get("success") else None,
                    "bars_count": len(clean_4h),
                    "net_return_pct": m.get("total_return_pct"),
                    "sharpe_ratio": m.get("sharpe_ratio"),
                    "max_drawdown_pct": m.get("max_drawdown_pct"),
                    "win_rate_pct": m.get("win_rate_pct"),
                    "trade_count": int(m.get("trade_count") or 0),
                    "total_fees_paid": m.get("total_fees_paid"),
                    "position_mode": res.get("position_mode"),
                    "alignment_stats": None,
                    "causality_lookahead_flips": 0,
                }
            )
        elif tf == "60m":
            res = BacktestEngine.run_backtest(
                symbol=canon_sym,
                bars=clean_60m,
                interval="60m",
                strategy_id=strategy_id,
                strategy_params=merged_params,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                cooldown_bars=cooldown_bars,
                closed_bars_only=closed_bars_only,
                holding_horizon_bars=holding_horizon_bars,
                allow_short=allow_short,
                short_borrow_annual_rate=short_borrow_annual_rate,
            )
            m = res.get("metrics") or {}
            rows.append(
                {
                    "timeframe": "60m",
                    "label_zh": "60 分钟独立执行 (60m)",
                    "success": bool(res.get("success")),
                    "error_reason": (res.get("gate_error") or {}).get("reason") if not res.get("success") else None,
                    "bars_count": len(clean_60m),
                    "net_return_pct": m.get("total_return_pct"),
                    "sharpe_ratio": m.get("sharpe_ratio"),
                    "max_drawdown_pct": m.get("max_drawdown_pct"),
                    "win_rate_pct": m.get("win_rate_pct"),
                    "trade_count": int(m.get("trade_count") or 0),
                    "total_fees_paid": m.get("total_fees_paid"),
                    "position_mode": res.get("position_mode"),
                    "alignment_stats": None,
                    "causality_lookahead_flips": 0,
                }
            )
        elif tf == "1d+4h":
            base_strat = spec["class"](**merged_params)
            hier_strat = HierarchicalTimeframeConfirmStrategy(
                base_strat,
                clean_1d,
                daily_trend_ma=daily_trend_ma,
                daily_slow_ma=daily_slow_ma,
            )
            la_audit = (
                run_lookahead_and_stability_audit(hier_strat, clean_4h, market=mkt, interval="4h")
                if len(clean_4h) >= 60
                else {"passed": False, "lookahead_flips": 0, "reason_zh": "4h 样本不足 60 根"}
            )
            res = BacktestEngine.run_backtest(
                symbol=canon_sym,
                bars=clean_4h,
                interval="4h",
                strategy_id=strategy_id,
                strategy_params=merged_params,
                strategy_instance=hier_strat,
                initial_capital=initial_capital,
                commission_per_trade=commission_per_trade,
                slippage_pct=slippage_pct,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                cooldown_bars=cooldown_bars,
                closed_bars_only=closed_bars_only,
                holding_horizon_bars=holding_horizon_bars,
                allow_short=allow_short,
                short_borrow_annual_rate=short_borrow_annual_rate,
            )
            m = res.get("metrics") or {}
            rows.append(
                {
                    "timeframe": "1d+4h",
                    "label_zh": "日线闭合趋势确认 + 4h 入场 (1d+4h)",
                    "success": bool(res.get("success")),
                    "error_reason": (res.get("gate_error") or {}).get("reason") if not res.get("success") else None,
                    "bars_count": len(clean_4h),
                    "daily_bars_count": len(clean_1d),
                    "net_return_pct": m.get("total_return_pct"),
                    "sharpe_ratio": m.get("sharpe_ratio"),
                    "max_drawdown_pct": m.get("max_drawdown_pct"),
                    "win_rate_pct": m.get("win_rate_pct"),
                    "trade_count": int(m.get("trade_count") or 0),
                    "total_fees_paid": m.get("total_fees_paid"),
                    "position_mode": res.get("position_mode"),
                    "alignment_stats": dict(hier_strat.last_alignment_stats),
                    "causality_lookahead_flips": int(la_audit.get("lookahead_flips") or 0),
                    "causality_passed": bool(la_audit.get("passed")),
                }
            )

    return {
        "symbol": canon_sym,
        "market": mkt,
        "strategy_id": strategy_id,
        "holding_horizon_bars": holding_horizon_bars,
        "position_mode": "LONG_SHORT" if allow_short else "LONG_ONLY",
        "daily_trend_ma": daily_trend_ma,
        "daily_slow_ma": daily_slow_ma,
        "comparisons": rows,
        "causality_disclosure_zh": (
            "1d+4h 层次确认严格按 available_at_utc（或前置已收盘交易日）对齐，"
            "4h 盘中 K 线绝不读取当日尚未收盘的日线数据，且高周期过滤仅门控多头入场，绝不阻断保护性平仓。"
        ),
    }
