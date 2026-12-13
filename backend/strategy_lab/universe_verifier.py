"""QuantPilot AI 2.0 — Multi-Symbol Pooled Equal-Weight 12-Stage Scientific Verifier.

Applies the exact same non-bypassable institutional thresholds (`DEFAULT_FROZEN_THRESHOLDS`)
used by single-symbol `strategy_lab.verifier.run_12_stage_validation` across a diversified
multi-symbol local Parquet universe (equal-weight daily portfolio return aggregation):
  S1  Data Quality & PIT Availability (multi-symbol audit + survivorship disclosure)
  S2  Prefix-Truncation Lookahead Invariance (`0` flips) & Warmup Stability
  S3  Full-History Realistic `NEXT_OPEN` Backtest (`execution_model.py`)
  S4  Independent Sealed 25% Holdout OOS (one-shot lock on `persist=True`)
  S5  3-Fold Chronological Purged Walk-Forward (`embargo=3`) & OOS Sample Gate
  S6  Dev-Only 3x3 Parameter Sensitivity Plateau (all grid trials logged to ledger)
  S7  Bull/Bear/Sideways + Causal 6-Regime Matrix (`UP_LOW_VOL`..`DOWN_TREND`)
  S8  `1x / 2x / 3x` Cost & `2%` ADV Liquidity Stress Test on Sealed Holdout
  S9  Politis-Romano (1994) 1000-Sim Stationary Block Bootstrap & Trade Monte Carlo
  S10 Deflated Sharpe Ratio (`DSR` with true cumulative `N_trials`) & Bailey CSCV `PBO`
  S11 Real-Time Forward-Only Shadow Trading Gate (`>=14` days & `>=10` `FORWARD` trades)
  S12 Human Audit & Live Capital Admission (real-money permanently locked off)

Zero subjective composite scores; zero indicator formula duplication (delegates exclusively
to the single-source signal generator & `backend/backtest/execution_model.py`).
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

import database
from backtest.execution_model import EXECUTION_MODEL_VERSION
from backtest.metrics import compute_deflated_sharpe_ratio, compute_regime_split_metrics
from backtest.robustness import run_monte_carlo_stress, run_stationary_block_bootstrap
from data_gateway.bar_contract import audit_bars
from models.strategy_registry import StrategyValidationReport, StrategyVersion
from quant_core.markets import normalize_interval_token, to_contract_interval
from strategy_lab.indicators import normalize_market_code, periods_per_year_for, risk_free_rate_for
from strategy_lab.registry import (
    DEFAULT_FROZEN_THRESHOLDS,
    get_cumulative_trials,
    get_or_create_strategy_version,
    inspect_shadow_gate_for_version,
    record_experiment_trial,
)
from strategy_lab.verifier import (
    compute_indicator_manifest_hash,
    evaluate_stage11_shadow_orders,
    filter_forward_shadow_orders,
)

SignalGenFn = Callable[[pd.DataFrame], Tuple[pd.Series, pd.Series, pd.Series, Any]]
SimulateFn = Callable[..., Dict[str, Any]]

CANONICAL_6_REGIME_KEYS: Tuple[str, ...] = (
    "UP_LOW_VOL",
    "UP_NORMAL",
    "UP_HIGH_VOL",
    "RANGE_LOW_VOL",
    "RANGE_HIGH_VOL",
    "DOWN_TREND",
)


def _stage(
    num: int,
    key: str,
    name_zh: str,
    status: str,
    summary_zh: str,
    metrics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "stage_num": int(num),
        "key": key,
        "name_zh": name_zh,
        "status": status,
        "summary_zh": summary_zh,
        "metrics": metrics or {},
    }


def _finite_round(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _compute_sharpe_from_returns(
    rets: np.ndarray,
    *,
    periods_per_year: int,
    risk_free_rate: float,
) -> Optional[float]:
    r = np.asarray(rets, dtype=np.float64)
    r = r[np.isfinite(r)]
    if len(r) < 15:
        return None
    per_yr = max(12, int(periods_per_year or 252))
    rf_per = (1.0 + float(risk_free_rate)) ** (1.0 / float(per_yr)) - 1.0
    ex = r - rf_per
    sd = float(np.std(ex, ddof=1))
    if sd <= 1e-12:
        return 0.0
    return float((np.mean(ex) / sd) * math.sqrt(float(per_yr)))


def _aggregate_equal_weight_portfolio(
    per_symbol_runs: Mapping[str, Dict[str, Any]],
    *,
    initial_capital: float,
    periods_per_year: int,
    risk_free_rate: float,
    benchmark_closes_by_date: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Aggregate independent single-symbol backtest curves into an equal-weight daily portfolio."""
    date_rets: Dict[str, List[float]] = {}
    all_trades: List[Dict[str, Any]] = []
    fee_drags: List[float] = []
    first_date: Optional[str] = None

    for sym, run in per_symbol_runs.items():
        eq = run.get("equity_curve") or []
        if eq:
            d0 = str(eq[0]["date"])
            if first_date is None or d0 < first_date:
                first_date = d0
        for i in range(1, len(eq)):
            p0 = float(eq[i - 1].get("equity") or 0.0)
            p1 = float(eq[i].get("equity") or 0.0)
            if p0 > 0.0 and math.isfinite(p0) and math.isfinite(p1):
                date_rets.setdefault(str(eq[i]["date"]), []).append(p1 / p0 - 1.0)
        for tr in run.get("trades") or []:
            tr_copy = dict(tr)
            tr_copy["symbol"] = sym
            all_trades.append(tr_copy)
        m = run.get("metrics") or {}
        if m.get("cost_drag_pct") is not None:
            fee_drags.append(float(m["cost_drag_pct"]))

    sorted_dates = sorted(date_rets.keys())
    if not sorted_dates:
        return {
            "dates": [],
            "returns": np.zeros(0, dtype=np.float64),
            "equity_curve": [],
            "trades": all_trades,
            "total_return_pct": 0.0,
            "sharpe_ratio": 0.0,
            "max_drawdown_pct": 0.0,
            "cost_drag_pct": 0.0,
            "trade_count": len(all_trades),
        }

    ew_rets = np.asarray([float(np.mean(date_rets[d])) for d in sorted_dates], dtype=np.float64)
    eq_val = float(initial_capital)
    peak = eq_val
    max_dd = 0.0

    bench_base: Optional[float] = None
    if benchmark_closes_by_date:
        start_key = first_date or sorted_dates[0]
        if start_key in benchmark_closes_by_date and benchmark_closes_by_date[start_key] > 0:
            bench_base = float(benchmark_closes_by_date[start_key])
        else:
            for d in sorted_dates:
                if d in benchmark_closes_by_date and benchmark_closes_by_date[d] > 0:
                    bench_base = float(benchmark_closes_by_date[d])
                    break

    equity_curve: List[Dict[str, Any]] = []
    if first_date and first_date < sorted_dates[0]:
        pt0: Dict[str, Any] = {"date": first_date, "equity": round(eq_val, 2)}
        if bench_base is not None:
            pt0["benchmark"] = round(float(initial_capital), 2)
        equity_curve.append(pt0)

    for d, r in zip(sorted_dates, ew_rets):
        eq_val = max(1.0, eq_val * (1.0 + float(r)))
        peak = max(peak, eq_val)
        dd = ((peak - eq_val) / max(peak, 1e-9)) * 100.0
        max_dd = max(max_dd, dd)
        pt: Dict[str, Any] = {"date": d, "equity": round(eq_val, 2)}
        if bench_base is not None and benchmark_closes_by_date and d in benchmark_closes_by_date:
            pt["benchmark"] = round(float(initial_capital) * (float(benchmark_closes_by_date[d]) / bench_base), 2)
        equity_curve.append(pt)

    total_ret_pct = ((eq_val / float(initial_capital)) - 1.0) * 100.0
    sharpe = _compute_sharpe_from_returns(
        ew_rets,
        periods_per_year=periods_per_year,
        risk_free_rate=risk_free_rate,
    )
    avg_drag = float(np.mean(fee_drags)) if fee_drags else 0.0

    return {
        "dates": sorted_dates,
        "returns": ew_rets,
        "equity_curve": equity_curve,
        "trades": all_trades,
        "total_return_pct": round(total_ret_pct, 2),
        "sharpe_ratio": round(sharpe, 3) if sharpe is not None else 0.0,
        "max_drawdown_pct": round(max_dd, 2),
        "cost_drag_pct": round(avg_drag, 2),
        "trade_count": len(all_trades),
    }


def _compute_causal_6_regime_matrix(
    *,
    dates: Sequence[str],
    portfolio_returns: np.ndarray,
    trades: Sequence[Mapping[str, Any]],
    benchmark_closes_by_date: Mapping[str, float],
    periods_per_year: int,
    risk_free_rate: float,
) -> Dict[str, Dict[str, Any]]:
    """Build real causal 6-regime matrix (`UP_LOW_VOL`..`DOWN_TREND`) from trailing benchmark state."""
    if len(dates) < 60 or len(dates) != len(portfolio_returns):
        return {
            rk: {"n": 0, "oos_sharpe": None, "expectancy_r": None, "status": "INSUFFICIENT_EVIDENCE"}
            for rk in CANONICAL_6_REGIME_KEYS
        }

    bench_vals: List[float] = []
    last_b = 100.0
    for d in dates:
        v = benchmark_closes_by_date.get(d)
        if v is not None and math.isfinite(float(v)) and float(v) > 0:
            last_b = float(v)
        bench_vals.append(last_b)

    ref_s = pd.Series(bench_vals, dtype=float)
    trend_50 = ref_s.pct_change(50).shift(1)
    vol_20 = ref_s.pct_change().rolling(20, min_periods=10).std(ddof=1).shift(1) * math.sqrt(float(periods_per_year))
    vol_q33 = vol_20.expanding(min_periods=25).quantile(0.33)
    vol_q67 = vol_20.expanding(min_periods=25).quantile(0.67)

    date_to_regime: Dict[str, str] = {}
    regime_rets: Dict[str, List[float]] = {rk: [] for rk in CANONICAL_6_REGIME_KEYS}
    regime_r_mults: Dict[str, List[float]] = {rk: [] for rk in CANONICAL_6_REGIME_KEYS}

    t_arr = trend_50.to_numpy(dtype=np.float64)
    v_arr = vol_20.to_numpy(dtype=np.float64)
    q33_arr = vol_q33.to_numpy(dtype=np.float64)
    q67_arr = vol_q67.to_numpy(dtype=np.float64)

    for idx, d in enumerate(dates):
        tr_v = t_arr[idx]
        vv = v_arr[idx]
        q33 = q33_arr[idx]
        q67 = q67_arr[idx]
        if not (math.isfinite(tr_v) and math.isfinite(vv) and math.isfinite(q33) and math.isfinite(q67)):
            continue
        if tr_v <= -0.04:
            rk = "DOWN_TREND"
        elif tr_v >= 0.04:
            if vv <= q33:
                rk = "UP_LOW_VOL"
            elif vv >= q67:
                rk = "UP_HIGH_VOL"
            else:
                rk = "UP_NORMAL"
        else:
            rk = "RANGE_HIGH_VOL" if vv >= q67 else "RANGE_LOW_VOL"
        date_to_regime[d] = rk
        regime_rets[rk].append(float(portfolio_returns[idx]))

    for tr in trades:
        ed = str(tr.get("entry_date") or "")
        rk = date_to_regime.get(ed) or date_to_regime.get(ed[:10])
        if rk is None:
            continue
        rm = tr.get("r_multiple")
        if rm is not None and math.isfinite(float(rm)):
            regime_r_mults[rk].append(float(rm))

    out: Dict[str, Dict[str, Any]] = {}
    for rk in CANONICAL_6_REGIME_KEYS:
        r_list = regime_r_mults[rk]
        bar_rets = np.asarray(regime_rets[rk], dtype=np.float64)
        n_trades_reg = len(r_list)
        if n_trades_reg < 10 or len(bar_rets) < 15:
            out[rk] = {
                "n": n_trades_reg,
                "bars": int(len(bar_rets)),
                "oos_sharpe": None,
                "expectancy_r": None,
                "status": "INSUFFICIENT_EVIDENCE",
            }
        else:
            sr = _compute_sharpe_from_returns(
                bar_rets,
                periods_per_year=periods_per_year,
                risk_free_rate=risk_free_rate,
            )
            exp_r = float(np.mean(r_list))
            sr_r = round(sr, 3) if sr is not None else 0.0
            out[rk] = {
                "n": n_trades_reg,
                "bars": int(len(bar_rets)),
                "oos_sharpe": sr_r,
                "expectancy_r": round(exp_r, 3),
                "status": "VALID" if sr_r > 0.0 else "THROTTLE",
            }
    return out


def _compute_cscv_pbo(
    return_matrix: np.ndarray,
    *,
    n_blocks: int = 6,
    embargo_bars: int = 3,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.045,
) -> Dict[str, Any]:
    """Exact Bailey et al. (2017) Combinatorially Symmetric Cross-Validation (CSCV) PBO.

    `return_matrix` has shape `(T, K)` where `K` is the number of evaluated strategy configs.
    Splits `T` chronologically into `n_blocks` (even, default 6 => C(6,3)=20 splits), purges
    `embargo_bars` at block boundaries, selects `c* = argmax Sharpe(IS)`, and computes the
    fraction of splits where `c*` lands at or below the OOS median (`logit <= 0`).
    """
    mat = np.asarray(return_matrix, dtype=np.float64)
    if mat.ndim != 2 or mat.shape[0] < n_blocks * 20 or mat.shape[1] < 3:
        return {
            "success": False,
            "pbo": None,
            "n_combinations": 0,
            "n_configs": int(mat.shape[1]) if mat.ndim == 2 else 0,
            "reason": "insufficient_matrix_shape",
        }

    t_len, k_cfg = mat.shape
    block_size = t_len // n_blocks
    blocks = [mat[i * block_size : (i + 1) * block_size, :] for i in range(n_blocks)]
    half = n_blocks // 2
    per_yr = max(12, int(periods_per_year or 252))
    rf_per = (1.0 + float(risk_free_rate)) ** (1.0 / float(per_yr)) - 1.0

    def _col_sharpes(arr: np.ndarray) -> np.ndarray:
        ex = arr - rf_per
        mu = np.mean(ex, axis=0)
        sd = np.std(ex, axis=0, ddof=1)
        out = np.zeros(k_cfg, dtype=np.float64)
        valid = sd > 1e-12
        out[valid] = (mu[valid] / sd[valid]) * math.sqrt(float(per_yr))
        return out

    overfit_count = 0
    logits: List[float] = []
    combos = list(itertools.combinations(range(n_blocks), half))
    for is_idx in combos:
        is_set = set(is_idx)
        oos_idx = [i for i in range(n_blocks) if i not in is_set]
        # Purge `embargo_bars` from boundaries between IS and OOS blocks
        is_parts = []
        for idx in is_idx:
            blk = blocks[idx]
            trim_l = embargo_bars if (idx - 1) in oos_idx and len(blk) > embargo_bars * 3 else 0
            trim_r = embargo_bars if (idx + 1) in oos_idx and len(blk) > embargo_bars * 3 else 0
            is_parts.append(blk[trim_l : len(blk) - trim_r])
        oos_parts = [blocks[idx] for idx in oos_idx]

        is_arr = np.vstack(is_parts)
        oos_arr = np.vstack(oos_parts)
        is_sr = _col_sharpes(is_arr)
        oos_sr = _col_sharpes(oos_arr)

        best_c = int(np.argmax(is_sr))
        # Relative rank in OOS (1..K, higher is better); handle ties fairly via midpoint rank
        best_oos = oos_sr[best_c]
        less = int(np.sum(oos_sr < best_oos))
        equal = int(np.sum(np.isclose(oos_sr, best_oos, rtol=1e-9, atol=1e-9)))
        rank_1_based = less + 0.5 * (equal + 1)
        w_bar = max(1e-6, min(1.0 - 1e-6, rank_1_based / float(k_cfg + 1)))
        logit = math.log(w_bar / (1.0 - w_bar))
        logits.append(round(logit, 4))
        if logit <= 0.0:
            overfit_count += 1

    pbo_val = round(overfit_count / max(1, len(combos)), 4)
    return {
        "success": True,
        "pbo": pbo_val,
        "n_combinations": len(combos),
        "n_configs": k_cfg,
        "overfit_splits": overfit_count,
        "median_logit": round(float(np.median(logits)), 4) if logits else 0.0,
    }


def _run_slice_for_universe(
    *,
    precomputed: Mapping[str, Dict[str, Any]],
    simulate_fn: SimulateFn,
    window_slice: Callable[[int], Tuple[int, int]],
    initial_capital: float,
    stop_loss_atr_mult: float,
    take_profit_r_mult: float,
    max_holding_bars: int,
    cost_multiplier: float,
    max_bar_volume_pct: float,
    interval: str,
    periods_per_year: int,
    risk_free_rate: float,
    benchmark_closes_by_date: Mapping[str, float],
    symbol_subset: Optional[Sequence[str]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Run causal simulation over a window slice for each symbol and aggregate equal-weight portfolio."""
    per_sym: Dict[str, Dict[str, Any]] = {}
    targets = list(symbol_subset) if symbol_subset is not None else list(precomputed.keys())
    for sym in targets:
        item = precomputed.get(sym)
        if item is None:
            continue
        df: pd.DataFrame = item["df"]
        dates: List[str] = item["dates"]
        ent: np.ndarray = item["entry_flags"]
        ex: np.ndarray = item["exit_flags"]
        atr_arr: np.ndarray = item["atr_arr"]
        n = len(df)
        s_idx, e_idx = window_slice(n)
        if e_idx - s_idx < 25:
            continue
        sub_df = df.iloc[s_idx:e_idx].reset_index(drop=True)
        sub_dates = dates[s_idx:e_idx]
        sim = simulate_fn(
            symbol=sym,
            df=sub_df,
            dates=sub_dates,
            entry_flags=ent[s_idx:e_idx],
            exit_flags=ex[s_idx:e_idx],
            atr_arr=atr_arr[s_idx:e_idx],
            initial_capital=initial_capital,
            stop_loss_atr_mult=stop_loss_atr_mult,
            take_profit_r_mult=take_profit_r_mult,
            max_holding_bars=max_holding_bars,
            cost_multiplier=cost_multiplier,
            max_bar_volume_pct=max_bar_volume_pct,
            interval=interval,
        )
        per_sym[sym] = sim

    agg = _aggregate_equal_weight_portfolio(
        per_sym,
        initial_capital=initial_capital,
        periods_per_year=periods_per_year,
        risk_free_rate=risk_free_rate,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )
    return agg, per_sym


def run_universe_12_stage_validation(
    *,
    canonical_strategy_id: str,
    db_strategy_id: str,
    strategy_title: str,
    spec_snapshot_hash: str,
    signal_fn: SignalGenFn,
    simulate_fn: SimulateFn,
    loaded_symbols: Mapping[str, Tuple[pd.DataFrame, List[str], List[Dict[str, Any]], str]],
    benchmark_symbol: str = "SPY",
    interval: str = "1d",
    initial_capital: float = 100_000.0,
    persist: bool = False,
) -> Dict[str, Any]:
    """Run the full 12-stage institutional verification pipeline across a multi-symbol US universe."""
    database.ensure_strategy_tables()
    database.ensure_shadow_tables()

    tf = normalize_interval_token(interval)
    if tf not in {"1d", "4h", "60m"}:
        raise ValueError(f"12 阶验证仅支持 1d / 4h / 60m，收到 {interval!r}。")

    sym_names = sorted(loaded_symbols.keys())
    mkt = normalize_market_code(sym_names[0]) if sym_names else "US"
    ppy = periods_per_year_for(mkt, tf)
    rf = risk_free_rate_for(mkt)
    universe_tag = f"UNIVERSE:{mkt}_{len(sym_names)}"

    thresholds = dict(DEFAULT_FROZEN_THRESHOLDS)
    if tf == "60m":
        min_oos_trades = int(thresholds.get("min_oos_trades_60m", 30))
        min_bars_req = 320
    elif tf == "4h":
        min_oos_trades = int(thresholds.get("min_oos_trades_4h", 25))
        min_bars_req = 240
    else:
        min_oos_trades = int(thresholds.get("min_oos_trades_1d", 20))
        min_bars_req = 200

    # Register/lookup immutable StrategyVersion using the mapped DB strategy ID (matches code_hash manifest)
    ver_params = {
        "canonical_strategy_id": canonical_strategy_id,
        "spec_snapshot_hash": spec_snapshot_hash,
        "universe": universe_tag,
    }
    if persist:
        ver_info = get_or_create_strategy_version(
            db_strategy_id,
            params=ver_params,
            timeframe=tf,
            target_symbol=universe_tag,
        )
        thresholds = dict(ver_info.get("frozen_thresholds") or thresholds)
    else:
        ver_info = {
            "id": 0,
            "version_tag": f"{db_strategy_id}@preview",
            "code_hash": "",
            "params_hash": hashlib.sha256(
                json.dumps(ver_params, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "frozen_thresholds": thresholds,
            "holdout_eval_count": 0,
            "lifecycle_state": "RESEARCH",
            "approved_by": None,
        }

    stages: List[Dict[str, Any]] = []
    failure_reasons: List[str] = []

    # =========================================================================
    # STAGE 1: Multi-Symbol Data Quality & PIT Availability Check
    # =========================================================================
    valid_symbols: List[str] = []
    rejected_symbols: List[str] = []
    digest_hasher = hashlib.sha256()
    min_bars_seen = 10**9
    date_starts: List[str] = []
    date_ends: List[str] = []

    for sym in sym_names:
        df_s, dates_s, bars_s, used_tf = loaded_symbols[sym]
        n_b = len(bars_s)
        audit = audit_bars(
            bars_s,
            interval=to_contract_interval(tf),
            symbol=sym,
            market=mkt,
            require_closed_flag=False,
        )
        hard_errs = [
            iss
            for iss in (audit.get("issues") or [])
            if iss.get("severity") == "error"
            and iss.get("code")
            in {
                "INTERVAL_MISMATCH",
                "OHLC_INVALID",
                "NON_POSITIVE_PRICE",
                "NEGATIVE_VOLUME",
                "DUPLICATE_TIMESTAMP",
                "UNSORTED",
                "MISSING_FIELD",
                "TIME_UNPARSEABLE",
            }
        ]
        monotonic = all(dates_s[i] <= dates_s[i + 1] for i in range(max(0, len(dates_s) - 1)))
        closes_arr = pd.to_numeric(df_s["close"], errors="coerce").to_numpy(dtype=np.float64)
        jumps = int(np.sum(np.abs(closes_arr[1:] / np.maximum(closes_arr[:-1], 1e-9) - 1.0) > 0.65)) if n_b > 1 else 0
        if n_b >= min_bars_req and monotonic and not hard_errs and jumps == 0:
            valid_symbols.append(sym)
            min_bars_seen = min(min_bars_seen, n_b)
            date_starts.append(dates_s[0])
            date_ends.append(dates_s[-1])
            digest_hasher.update(
                f"{sym}|{used_tf}|{n_b}|{dates_s[0]}|{dates_s[-1]}|{closes_arr[-1]:.4f}".encode("utf-8")
            )
        else:
            rejected_symbols.append(sym)

    dataset_sha256 = digest_hasher.hexdigest()
    s1_pass = len(valid_symbols) >= 3 and min_bars_seen >= min_bars_req
    if not s1_pass:
        failure_reasons.append("STAGE_1_DATA_QUALITY_FAILED")

    date_range_str = f"{min(date_starts)}..{max(date_ends)}" if date_starts else "N/A"
    stages.append(
        _stage(
            1,
            "DATA_PIT_QUALITY",
            "多标的数据质量与历史时点可用性检查",
            "PASS" if s1_pass else "FAIL",
            (
                f"组合池 {len(valid_symbols)}/{len(sym_names)} 只标的通过闭合 K 线契约（周期 {tf}，最短 {min_bars_seen if valid_symbols else 0} 根，"
                f"区间 {date_range_str}）；现存标的池默认挂 PARTIAL_SURVIVORSHIP_WARN 幸存者提示。"
            ),
            {
                "symbols_passed": len(valid_symbols),
                "symbols_rejected": rejected_symbols,
                "min_bars": min_bars_seen if valid_symbols else 0,
                "min_bars_required": min_bars_req,
                "date_range": date_range_str,
                "dataset_sha256": dataset_sha256,
                "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            },
        )
    )

    # Pre-compute strictly causal signals per valid symbol + benchmark lookup
    precomputed: Dict[str, Dict[str, Any]] = {}
    risk_ref: Any = None
    for sym in valid_symbols:
        df_s, dates_s, bars_s, used_tf = loaded_symbols[sym]
        ent_s, ex_s, atr_s, r_cfg = signal_fn(df_s)
        risk_ref = r_cfg
        precomputed[sym] = {
            "df": df_s,
            "dates": dates_s,
            "bars": bars_s,
            "used_tf": used_tf,
            "entry_flags": ent_s.to_numpy(dtype=bool),
            "exit_flags": ex_s.to_numpy(dtype=bool),
            "atr_arr": atr_s.to_numpy(dtype=np.float64),
        }

    benchmark_closes_by_date: Dict[str, float] = {}
    bench_sym = benchmark_symbol if benchmark_symbol in precomputed else (valid_symbols[0] if valid_symbols else benchmark_symbol)
    if bench_sym in precomputed:
        b_df = precomputed[bench_sym]["df"]
        b_dates = precomputed[bench_sym]["dates"]
        b_closes = pd.to_numeric(b_df["close"], errors="coerce").to_numpy(dtype=np.float64)
        for d, c in zip(b_dates, b_closes):
            if math.isfinite(c) and c > 0:
                benchmark_closes_by_date[d] = float(c)

    # =========================================================================
    # STAGE 2: Prefix-Truncation Lookahead Invariance & Recursion Stability
    # =========================================================================
    probe_syms: List[str] = []
    if valid_symbols:
        for cand in (bench_sym, valid_symbols[0], valid_symbols[len(valid_symbols) // 2], valid_symbols[-1]):
            if cand in precomputed and cand not in probe_syms:
                probe_syms.append(cand)
        probe_syms = probe_syms[:4]

    lookahead_flips = 0
    total_probes = 0
    max_mismatch_rate = 0.0

    for sym in probe_syms:
        df_s = precomputed[sym]["df"]
        full_ent = precomputed[sym]["entry_flags"]
        full_ex = precomputed[sym]["exit_flags"]
        n_s = len(df_s)
        cuts = sorted({int(n_s * q) for q in (0.35, 0.50, 0.65, 0.75, 0.88) if int(n_s * q) >= 80})
        for cut in cuts:
            total_probes += 1
            sub_df = df_s.iloc[:cut].copy()
            s_ent, s_ex, _, _ = signal_fn(sub_df)
            e1 = s_ent.to_numpy(dtype=bool)
            x1 = s_ex.to_numpy(dtype=bool)
            if not (np.array_equal(e1, full_ent[:cut]) and np.array_equal(x1, full_ex[:cut])):
                lookahead_flips += 1
        # Warmup recursion stability check (start at bar 45, compare tail from 110..n)
        if n_s >= 160:
            sub_late = df_s.iloc[45:].copy().reset_index(drop=True)
            l_ent, l_ex, _, _ = signal_fn(sub_late)
            overlap = n_s - 110
            if overlap >= 25:
                m_ent = float(np.mean(full_ent[-overlap:] != l_ent.to_numpy(dtype=bool)[-overlap:]))
                m_ex = float(np.mean(full_ex[-overlap:] != l_ex.to_numpy(dtype=bool)[-overlap:]))
                max_mismatch_rate = max(max_mismatch_rate, round(max(m_ent, m_ex), 4))

    s2_pass = lookahead_flips <= int(thresholds["max_lookahead_flips"]) and max_mismatch_rate <= 0.15 and bool(probe_syms)
    if not s2_pass:
        failure_reasons.append("STAGE_2_LOOKAHEAD_OR_UNSTABLE_INDICATOR")
    stages.append(
        _stage(
            2,
            "LOOKAHEAD_AND_STABILITY",
            "未来数据泄漏与指标递归稳定性检测",
            "PASS" if s2_pass else "FAIL",
            (
                f"抽检 {len(probe_syms)} 只代表标的共 {total_probes} 个前缀截断时点：信号翻转数 {lookahead_flips}（门槛 0），"
                f"预热起点漂移率 {max_mismatch_rate * 100:.1f}%（门槛 ≤15%）。"
            ),
            {
                "probed_symbols": probe_syms,
                "sampled_points": total_probes,
                "lookahead_flips": lookahead_flips,
                "stability_mismatch_rate": max_mismatch_rate,
            },
        )
    )

    ind_manifest_hash = compute_indicator_manifest_hash()
    as_of_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # Short-circuit on failed S1/S2
    if not s1_pass or not s2_pass or risk_ref is None:
        for idx_rest, (k_rest, n_rest) in enumerate(
            [
                ("REALISTIC_MARKET_BACKTEST", "真实市场规则历史回测"),
                ("SEALED_HOLDOUT_OOS", "独立保留样本外验证"),
                ("ROLLING_WALK_FORWARD", "净化滚动窗口验证"),
                ("PARAMETER_SENSITIVITY_PLATEAU", "参数敏感性与稳健高原测试"),
                ("MARKET_REGIME_SPLIT", "牛市/熊市/震荡市与六体制评估"),
                ("COST_SLIPPAGE_LIQUIDITY_STRESS", "手续费/滑点/流动性压力测试"),
                ("STATIONARY_BOOTSTRAP_MONTE_CARLO", "平稳块重采样与蒙特卡洛检验"),
                ("DSR_PBO_CPCV", "DSR 去偏夏普与 CSCV PBO 过拟合检验"),
                ("REALTIME_SHADOW_VERIFICATION", "实时影子交易与模拟账户前向验证"),
                ("HUMAN_AUDIT_LIVE_ADMISSION", "人工复核与实盘资金准入闸门"),
            ],
            start=3,
        ):
            stages.append(_stage(idx_rest, k_rest, n_rest, "FAIL", "前置数据质量或未来函数检测未通过，已阻断后续阶段。", {}))
        return {
            "schema_version": "quantpilot.twelve_stage_verify/v2",
            "mode": "universe",
            "persisted": False,
            "report_id": None,
            "strategy_id": canonical_strategy_id,
            "db_strategy_id": db_strategy_id,
            "strategy_title": strategy_title,
            "symbol_or_universe": universe_tag,
            "symbols_evaluated": valid_symbols,
            "market": mkt,
            "timeframe": tf,
            "overall_status": "REJECTED",
            "recommendation": "RETIRE" if not s2_pass else "CONTINUE_RESEARCH",
            "recommendation_zh": stages[1]["summary_zh"] if not s2_pass else stages[0]["summary_zh"],
            "core_10_passed": False,
            "passed_stages_count": sum(1 for st in stages if st["status"] == "PASS"),
            "total_stages": 12,
            "cumulative_trials_used": max(1, get_cumulative_trials(db_strategy_id)),
            "execution_model_version": EXECUTION_MODEL_VERSION,
            "indicator_manifest_hash": ind_manifest_hash,
            "dataset_sha256": dataset_sha256,
            "frozen_thresholds": thresholds,
            "failure_reasons": failure_reasons,
            "stages": stages,
            "symbol_breakdown": [],
            "as_of_utc": as_of_utc,
        }

    base_sl_mult = float(risk_ref.stop_loss_atr_mult)
    base_tp_mult = float(risk_ref.take_profit_r_mult)
    base_max_hold = int(risk_ref.max_holding_bars)

    # =========================================================================
    # STAGE 3: Full-History Realistic Market Rules Backtest (NEXT_OPEN + 1x)
    # =========================================================================
    full_agg, _ = _run_slice_for_universe(
        precomputed=precomputed,
        simulate_fn=simulate_fn,
        window_slice=lambda n: (0, n),
        initial_capital=initial_capital,
        stop_loss_atr_mult=base_sl_mult,
        take_profit_r_mult=base_tp_mult,
        max_holding_bars=base_max_hold,
        cost_multiplier=1.0,
        max_bar_volume_pct=0.05,
        interval=tf,
        periods_per_year=ppy,
        risk_free_rate=rf,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )
    dev_agg, dev_per_sym = _run_slice_for_universe(
        precomputed=precomputed,
        simulate_fn=simulate_fn,
        window_slice=lambda n: (0, max(100, int(n * 0.75))),
        initial_capital=initial_capital,
        stop_loss_atr_mult=base_sl_mult,
        take_profit_r_mult=base_tp_mult,
        max_holding_bars=base_max_hold,
        cost_multiplier=1.0,
        max_bar_volume_pct=0.05,
        interval=tf,
        periods_per_year=ppy,
        risk_free_rate=rf,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )

    s3_pass = full_agg["trade_count"] >= 5 and full_agg["total_return_pct"] > -15.0
    if not s3_pass:
        failure_reasons.append("STAGE_3_REALISTIC_BACKTEST_FAILED")
    stages.append(
        _stage(
            3,
            "REALISTIC_MARKET_BACKTEST",
            "真实市场规则全样本等权组合回测",
            "PASS" if s3_pass else "FAIL",
            (
                f"NEXT_OPEN + {EXECUTION_MODEL_VERSION} 真实摩擦（{len(valid_symbols)} 股等权）："
                f"全样本净收益 {full_agg['total_return_pct']:+.2f}%、Sharpe {full_agg['sharpe_ratio']:.2f}、"
                f"最大回撤 {full_agg['max_drawdown_pct']:.2f}%、闭环成交 {full_agg['trade_count']} 笔、"
                f"平均费用拖累 {full_agg['cost_drag_pct']:.2f}%。"
            ),
            {
                "net_return_pct": full_agg["total_return_pct"],
                "is_return_pct": dev_agg["total_return_pct"],
                "is_sharpe": dev_agg["sharpe_ratio"],
                "sharpe_ratio": full_agg["sharpe_ratio"],
                "max_drawdown_pct": full_agg["max_drawdown_pct"],
                "trade_count": full_agg["trade_count"],
                "cost_drag_pct": full_agg["cost_drag_pct"],
            },
        )
    )

    # =========================================================================
    # STAGE 4: Independent Sealed 25% Holdout OOS (One-Shot Vault Lock)
    # =========================================================================
    holdout_contaminated = False
    holdout_eval_num = 1
    db = database.SessionLocal()
    try:
        if ver_info["id"]:
            prev_evals = (
                db.query(StrategyValidationReport)
                .filter_by(strategy_version_id=ver_info["id"], symbol=universe_tag)
                .count()
            )
            ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first()
            if persist and ver_row is not None:
                ver_row.holdout_eval_count = int(ver_row.holdout_eval_count or 0) + 1
                if prev_evals >= 1:
                    holdout_contaminated = True
                db.commit()
            holdout_eval_num = prev_evals + 1
    finally:
        db.close()

    ho_agg, ho_per_sym = _run_slice_for_universe(
        precomputed=precomputed,
        simulate_fn=simulate_fn,
        window_slice=lambda n: (max(100, int(n * 0.75)), n),
        initial_capital=initial_capital,
        stop_loss_atr_mult=base_sl_mult,
        take_profit_r_mult=base_tp_mult,
        max_holding_bars=base_max_hold,
        cost_multiplier=1.0,
        max_bar_volume_pct=0.05,
        interval=tf,
        periods_per_year=ppy,
        risk_free_rate=rf,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )
    ho_ret = float(ho_agg["total_return_pct"])
    ho_sharpe = float(ho_agg["sharpe_ratio"])
    ho_trades = int(ho_agg["trade_count"])

    s4_pass = (
        not holdout_contaminated
        and ho_ret > 0.0
        and ho_sharpe >= float(thresholds["min_oos_sharpe"]) * 0.75
        and ho_trades >= max(3, min_oos_trades // 5)
    )
    if holdout_contaminated:
        failure_reasons.append("STAGE_4_HOLDOUT_CONTAMINATED")
    elif not s4_pass:
        failure_reasons.append("STAGE_4_HOLDOUT_OOS_FAILED")
    mode_tag = f"第 {holdout_eval_num} 次密封拆封" if persist else "预演模式（未拆封入库）"
    stages.append(
        _stage(
            4,
            "SEALED_HOLDOUT_OOS",
            "独立尾部 25% 保留集样本外验证 (Sealed Holdout)",
            "PASS" if s4_pass else "FAIL",
            (
                f"违规重复拆封保留集（第 {holdout_eval_num} 次 > 1），触发防选样污染锁！"
                if holdout_contaminated
                else f"独立尾部 25% 保留窗（{len(ho_agg['dates'])} 交易日 · {len(valid_symbols)} 股等权 · {mode_tag}）："
                f"扣费净收益 {ho_ret:+.2f}%、样本外 Sharpe {ho_sharpe:.2f}（门槛 ≥{float(thresholds['min_oos_sharpe']) * 0.75:.2f}）、"
                f"闭环成交 {ho_trades} 笔。"
            ),
            {
                "holdout_days": len(ho_agg["dates"]),
                "holdout_eval_count": holdout_eval_num,
                "holdout_contaminated": holdout_contaminated,
                "preview_only": not persist,
                "oos_return_pct": ho_ret,
                "oos_sharpe": ho_sharpe,
                "oos_max_dd_pct": ho_agg["max_drawdown_pct"],
                "oos_trades": ho_trades,
            },
        )
    )

    # =========================================================================
    # STAGE 5: 3-Fold Chronological Purged Walk-Forward on Dev 75% Set
    # =========================================================================
    embargo_bars = 3
    wfo_folds: List[Dict[str, Any]] = []
    # Split dev 75% into 4 blocks -> 3 rolling purged OOS folds: [25..42%], [42..58%], [58..75%]
    fold_bounds = [(0.25, 0.42), (0.42, 0.58), (0.58, 0.75)]
    for fold_idx, (f_start, f_end) in enumerate(fold_bounds, start=1):
        f_agg, _ = _run_slice_for_universe(
            precomputed=precomputed,
            simulate_fn=simulate_fn,
            window_slice=lambda n, a=f_start, b=f_end: (
                min(max(60, int(n * a) + embargo_bars), max(61, int(n * b) - 25)),
                max(85, int(n * b)),
            ),
            initial_capital=initial_capital,
            stop_loss_atr_mult=base_sl_mult,
            take_profit_r_mult=base_tp_mult,
            max_holding_bars=base_max_hold,
            cost_multiplier=1.0,
            max_bar_volume_pct=0.05,
            interval=tf,
            periods_per_year=ppy,
            risk_free_rate=rf,
            benchmark_closes_by_date=benchmark_closes_by_date,
        )
        wfo_folds.append(
            {
                "fold": fold_idx,
                "oos_return_pct": f_agg["total_return_pct"],
                "oos_sharpe": f_agg["sharpe_ratio"],
                "oos_trades": f_agg["trade_count"],
                "max_drawdown_pct": f_agg["max_drawdown_pct"],
            }
        )

    wfo_pos_folds = sum(1 for f in wfo_folds if float(f["oos_return_pct"]) > 0.0)
    wfo_avg_ret = round(float(np.mean([float(f["oos_return_pct"]) for f in wfo_folds])), 2) if wfo_folds else 0.0
    wfo_avg_sharpe = round(float(np.mean([float(f["oos_sharpe"]) for f in wfo_folds])), 3) if wfo_folds else 0.0
    wfo_oos_trades = sum(int(f["oos_trades"]) for f in wfo_folds)
    combined_oos_trades = ho_trades + wfo_oos_trades
    effective_oos_sharpe = round(0.55 * ho_sharpe + 0.45 * wfo_avg_sharpe, 2)

    s5_pass = (
        wfo_avg_ret > 0.0
        and effective_oos_sharpe >= float(thresholds["min_oos_sharpe"])
        and combined_oos_trades >= min_oos_trades
    )
    if not s5_pass:
        if combined_oos_trades < min_oos_trades:
            failure_reasons.append("STAGE_5_INSUFFICIENT_OOS_TRADES")
        else:
            failure_reasons.append("STAGE_5_WALK_FORWARD_DECAY")
    stages.append(
        _stage(
            5,
            "ROLLING_WALK_FORWARD",
            "净化滚动窗口验证与样本量门槛",
            "PASS" if s5_pass else "FAIL",
            (
                f"净化滚动 {len(wfo_folds)} 折（embargo={embargo_bars} 根，正收益 {wfo_pos_folds}/{len(wfo_folds)} 折）："
                f"折均 OOS 收益 {wfo_avg_ret:+.2f}%、综合净 OOS Sharpe {effective_oos_sharpe:.2f}（门槛 ≥{thresholds['min_oos_sharpe']}）、"
                f"累计样本外闭环成交 {combined_oos_trades} 笔（门槛 ≥{min_oos_trades} 笔）。"
            ),
            {
                "folds_count": len(wfo_folds),
                "positive_oos_folds": wfo_pos_folds,
                "wfo_avg_oos_return_pct": wfo_avg_ret,
                "wfo_avg_oos_sharpe": wfo_avg_sharpe,
                "effective_oos_sharpe": effective_oos_sharpe,
                "combined_oos_trades": combined_oos_trades,
                "min_oos_trades_required": min_oos_trades,
                "folds": wfo_folds,
            },
        )
    )

    # =========================================================================
    # STAGE 6: Dev-Only 3x3 Parameter Sensitivity & Robustness Plateau Test
    # =========================================================================
    sl_grid = [round(max(0.8, base_sl_mult * f), 2) for f in (0.80, 1.00, 1.25)]
    tp_grid = [round(max(1.2, base_tp_mult * f), 2) for f in (0.80, 1.00, 1.25)]
    # Deterministic representative basket (up to 9 symbols evenly spaced across sorted list) for fast plateau & CSCV
    if len(valid_symbols) <= 9:
        grid_syms = list(valid_symbols)
    else:
        step = len(valid_symbols) / 9.0
        grid_syms = [valid_symbols[int(i * step)] for i in range(9)]

    grid_cells: List[Dict[str, Any]] = []
    grid_return_series: List[Tuple[List[str], np.ndarray]] = []
    for sl_v in sl_grid:
        for tp_v in tp_grid:
            g_agg, _ = _run_slice_for_universe(
                precomputed=precomputed,
                simulate_fn=simulate_fn,
                window_slice=lambda n: (0, max(100, int(n * 0.75))),
                initial_capital=initial_capital,
                stop_loss_atr_mult=sl_v,
                take_profit_r_mult=tp_v,
                max_holding_bars=base_max_hold,
                cost_multiplier=1.0,
                max_bar_volume_pct=0.05,
                interval=tf,
                periods_per_year=ppy,
                risk_free_rate=rf,
                benchmark_closes_by_date=benchmark_closes_by_date,
                symbol_subset=grid_syms,
            )
            grid_cells.append(
                {
                    "stop_loss_atr_mult": sl_v,
                    "take_profit_r_mult": tp_v,
                    "dev_return_pct": g_agg["total_return_pct"],
                    "dev_sharpe": g_agg["sharpe_ratio"],
                    "dev_trades": g_agg["trade_count"],
                }
            )
            if len(g_agg["returns"]) >= 120:
                grid_return_series.append((g_agg["dates"], g_agg["returns"]))

    grid_trials = len(grid_cells)
    robust_cells = sum(1 for c in grid_cells if float(c["dev_return_pct"]) > 0.0 and float(c["dev_sharpe"]) >= 0.20)
    pos_cells = sum(1 for c in grid_cells if float(c["dev_return_pct"]) > 0.0)
    plateau_ratio_pct = round((robust_cells / max(1, grid_trials)) * 100.0, 1)

    if persist and ver_info["id"]:
        record_experiment_trial(
            strategy_id=db_strategy_id,
            strategy_version_id=ver_info["id"],
            experiment_type="PARAM_GRID",
            symbol=universe_tag,
            timeframe=tf,
            params=ver_params,
            trial_count_added=grid_trials,
            sharpe_ratio=dev_agg["sharpe_ratio"],
            oos_return_pct=dev_agg["total_return_pct"],
            status="PASS" if robust_cells >= 5 else "FAIL",
            failure_reasons=[] if robust_cells >= 5 else ["FRAGILE_PARAMETER_SPIKE"],
            summary={"robust_cells": robust_cells, "total_cells": grid_trials, "plateau_ratio_pct": plateau_ratio_pct},
        )

    s6_pass = robust_cells >= 5
    if not s6_pass:
        failure_reasons.append("STAGE_6_FRAGILE_PARAMETER_SPIKE")
    grid_verdict = "ROBUST_SURFACE" if robust_cells >= 7 else ("NARROW_VIABLE" if robust_cells >= 5 else "FRAGILE_SPIKE")
    stages.append(
        _stage(
            6,
            "PARAMETER_SENSITIVITY_PLATEAU",
            "参数敏感性与稳健高原测试 (仅开发集)",
            "PASS" if s6_pass else "FAIL",
            (
                f"3×3 ATR 止损/止盈扰动网格（{len(grid_syms)} 股开发集）：{robust_cells}/{grid_trials} 格达稳健高原"
                f"（正收益 {pos_cells}/{grid_trials}，高原占比 {plateau_ratio_pct:.1f}%，评级 {grid_verdict}）；"
                f"全部 {grid_trials} 次试验计入多重检验账本。"
            ),
            {
                "verdict": grid_verdict,
                "robust_cells": robust_cells,
                "positive_cells": pos_cells,
                "grid_trials_logged": grid_trials,
                "plateau_ratio_pct": plateau_ratio_pct,
                "cells": grid_cells,
            },
        )
    )

    # =========================================================================
    # STAGE 7: Bull / Bear / Sideways + Causal 6-Regime Matrix Evaluation
    # =========================================================================
    regime_3 = compute_regime_split_metrics(
        full_agg["equity_curve"],
        periods_per_year=ppy,
        risk_free_rate=rf,
    )
    regime_6 = _compute_causal_6_regime_matrix(
        dates=full_agg["dates"],
        portfolio_returns=full_agg["returns"],
        trades=full_agg["trades"],
        benchmark_closes_by_date=benchmark_closes_by_date,
        periods_per_year=ppy,
        risk_free_rate=rf,
    )
    bull_ret = float(((regime_3.get("BULL") or {}).get("total_return_pct")) or 0.0)
    bear_ret = float(((regime_3.get("BEAR") or {}).get("total_return_pct")) or 0.0)
    side_ret = float(((regime_3.get("SIDEWAYS") or {}).get("total_return_pct")) or 0.0)
    bear_dd = float(((regime_3.get("BEAR") or {}).get("max_drawdown_pct")) or 0.0)
    side_dd = float(((regime_3.get("SIDEWAYS") or {}).get("max_drawdown_pct")) or 0.0)
    pos_regimes = sum(
        1
        for rk in ("BULL", "BEAR", "SIDEWAYS")
        if (regime_3.get(rk) or {}).get("bars", 0) >= 10
        and float((regime_3.get(rk) or {}).get("total_return_pct") or 0.0) >= -5.0
    )
    active_regimes = sum(1 for rk in ("BULL", "BEAR", "SIDEWAYS") if (regime_3.get(rk) or {}).get("bars", 0) >= 10)
    s7_pass = bear_dd <= 25.0 and side_dd <= 25.0 and pos_regimes >= max(1, active_regimes - 1)
    if not s7_pass:
        failure_reasons.append("STAGE_7_REGIME_FRAGILITY")
    stages.append(
        _stage(
            7,
            "MARKET_REGIME_SPLIT",
            "牛市 / 熊市 / 震荡市与六体制适应性评估",
            "PASS" if s7_pass else "FAIL",
            (
                f"牛市 {bull_ret:+.2f}%、熊市 {bear_ret:+.2f}%（回撤 {bear_dd:.1f}%）、"
                f"震荡市 {side_ret:+.2f}%（回撤 {side_dd:.1f}%）；同步生成 6 体制因果矩阵（n<10 标样本不足）。"
            ),
            {
                "regime_3": regime_3,
                "regime_6": regime_6,
            },
        )
    )

    # =========================================================================
    # STAGE 8: 1x / 2x / 3x Cost & 2% ADV Liquidity Stress on Sealed Holdout
    # =========================================================================
    ho_2x_agg, ho_2x_per_sym = _run_slice_for_universe(
        precomputed=precomputed,
        simulate_fn=simulate_fn,
        window_slice=lambda n: (max(100, int(n * 0.75)), n),
        initial_capital=initial_capital,
        stop_loss_atr_mult=base_sl_mult,
        take_profit_r_mult=base_tp_mult,
        max_holding_bars=base_max_hold,
        cost_multiplier=2.0,
        max_bar_volume_pct=0.02,
        interval=tf,
        periods_per_year=ppy,
        risk_free_rate=rf,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )
    ho_3x_agg, _ = _run_slice_for_universe(
        precomputed=precomputed,
        simulate_fn=simulate_fn,
        window_slice=lambda n: (max(100, int(n * 0.75)), n),
        initial_capital=initial_capital,
        stop_loss_atr_mult=base_sl_mult,
        take_profit_r_mult=base_tp_mult,
        max_holding_bars=base_max_hold,
        cost_multiplier=3.0,
        max_bar_volume_pct=0.02,
        interval=tf,
        periods_per_year=ppy,
        risk_free_rate=rf,
        benchmark_closes_by_date=benchmark_closes_by_date,
    )
    stress_1x_ret = float(ho_agg["total_return_pct"])
    stress_2x_ret = float(ho_2x_agg["total_return_pct"])
    stress_3x_ret = float(ho_3x_agg["total_return_pct"])
    s8_pass = stress_2x_ret > float(thresholds["min_stress_2x_return_pct"])
    if not s8_pass:
        failure_reasons.append("STAGE_8_COST_STRESS_NEGATIVE")
    stages.append(
        _stage(
            8,
            "COST_SLIPPAGE_LIQUIDITY_STRESS",
            "手续费、滑点倍增与 2% 成交量上限压力测试",
            "PASS" if s8_pass else "FAIL",
            (
                f"保留集摩擦压力（{EXECUTION_MODEL_VERSION}）：1x {stress_1x_ret:+.2f}% -> "
                f"2x+2%ADV {stress_2x_ret:+.2f}%（门槛 >{thresholds['min_stress_2x_return_pct']}%）-> "
                f"3x 极端摩擦 {stress_3x_ret:+.2f}%。"
            ),
            {
                "1x": {"return_pct": stress_1x_ret, "sharpe": ho_agg["sharpe_ratio"], "cost_drag_pct": ho_agg["cost_drag_pct"]},
                "2x": {"return_pct": stress_2x_ret, "sharpe": ho_2x_agg["sharpe_ratio"], "cost_drag_pct": ho_2x_agg["cost_drag_pct"]},
                "3x": {"return_pct": stress_3x_ret, "sharpe": ho_3x_agg["sharpe_ratio"], "cost_drag_pct": ho_3x_agg["cost_drag_pct"]},
            },
        )
    )

    # =========================================================================
    # STAGE 9: Stationary Block Bootstrap (Politis-Romano) & Trade Monte Carlo
    # =========================================================================
    boot_res = run_stationary_block_bootstrap(
        equity_curve=full_agg["equity_curve"],
        periods_per_year=ppy,
        risk_free_rate=rf,
        avg_block_len=10,
        n_sims=1000,
        seed=42,
    )
    # Scale each trade's dollar PnL by total equal-weight portfolio capital (`initial_capital * M`)
    # so `run_monte_carlo_stress` compounds true portfolio-level trade returns (`pnl_pct`).
    portfolio_cap = float(initial_capital) * max(1, len(valid_symbols))
    mc_trades = [
        {
            "symbol": str(tr.get("symbol") or "SPY"),
            "pnl": float(tr.get("net_pnl") or 0.0),
            "pnl_pct": round((float(tr.get("net_pnl") or 0.0) / portfolio_cap) * 100.0, 4),
            "action": "SELL_EXIT",
        }
        for tr in full_agg["trades"]
    ]
    mc_res = run_monte_carlo_stress(
        trades=mc_trades,
        initial_capital=portfolio_cap,
        n_sims=600,
        slippage_shock_bps=12.0,
        skip_prob=0.05,
        seed=42,
    )
    prob_pos_sharpe = float(boot_res.get("prob_positive_sharpe_pct") or 0.0)
    mc_summary = mc_res.get("summary") or {}
    mc_p95_dd = _finite_round(mc_summary.get("p95_max_dd_pct"), 2)
    if mc_p95_dd is not None and mc_p95_dd > 0:
        mc_p95_dd = -abs(mc_p95_dd)
    s9_pass = bool(boot_res.get("success")) and prob_pos_sharpe >= 70.0 and mc_res.get("verdict") != "FRAGILE"
    if not s9_pass:
        failure_reasons.append("STAGE_9_BOOTSTRAP_FRAGILE")
    stages.append(
        _stage(
            9,
            "STATIONARY_BOOTSTRAP_MONTE_CARLO",
            "时间序列平稳块重采样与蒙特卡洛检验",
            "PASS" if s9_pass else "FAIL",
            (
                f"Politis-Romano 1000 次块重采样正 Sharpe 概率 {prob_pos_sharpe:.1f}%（门槛 ≥70%）；"
                f"600 次交易级蒙特卡洛评级：{mc_res.get('verdict')}（P95 回撤 {mc_p95_dd if mc_p95_dd is not None else '—'}%）。"
            ),
            {
                "stationary_bootstrap": boot_res,
                "trade_monte_carlo_verdict": mc_res.get("verdict"),
                "trade_monte_carlo_summary": mc_summary,
            },
        )
    )

    # =========================================================================
    # STAGE 10: Deflated Sharpe Ratio (DSR) & Bailey CSCV PBO
    # =========================================================================
    prev_trials = get_cumulative_trials(db_strategy_id)
    cum_trials = (prev_trials + 1) if persist else max(grid_trials + 1, prev_trials + grid_trials + 1)
    dsr_res = compute_deflated_sharpe_ratio(
        full_agg["returns"],
        periods_per_year=ppy,
        risk_free_rate=rf,
        n_trials=cum_trials,
    )
    dsr_pct = round(float((dsr_res or {}).get("dsr_pct") or 0.0), 2)

    # Align grid return series to common date index for exact CSCV PBO
    cscv_res: Dict[str, Any] = {"success": False, "pbo": None, "n_combinations": 0}
    if len(grid_return_series) >= 3:
        common_dates = sorted(set.intersection(*(set(ds) for ds, _ in grid_return_series)))
        if len(common_dates) >= 120:
            cols = []
            for ds, arr in grid_return_series:
                d_map = dict(zip(ds, arr))
                cols.append(np.asarray([d_map[d] for d in common_dates], dtype=np.float64))
            ret_mat = np.column_stack(cols)
            cscv_res = _compute_cscv_pbo(
                ret_mat,
                n_blocks=6,
                embargo_bars=embargo_bars,
                periods_per_year=ppy,
                risk_free_rate=rf,
            )

    pbo_val = cscv_res.get("pbo")
    s10_pass = (
        dsr_pct >= float(thresholds["min_dsr_pct"])
        and bool(cscv_res.get("success"))
        and pbo_val is not None
        and float(pbo_val) <= float(thresholds["max_pbo"])
    )
    if not s10_pass:
        failure_reasons.append("STAGE_10_DSR_OR_PBO_FAILED")
    stages.append(
        _stage(
            10,
            "DSR_PBO_CPCV",
            "DSR 去偏夏普、CSCV PBO 过拟合概率与多重检验",
            "PASS" if s10_pass else "FAIL",
            (
                f"累计试验 N={cum_trials} 下 DSR={dsr_pct:.1f}%（门槛 ≥{thresholds['min_dsr_pct']}%），"
                f"Bailey CSCV({cscv_res.get('n_combinations', 0)} 组净化切分) PBO={(pbo_val * 100.0 if pbo_val is not None else 100.0):.1f}% "
                f"（门槛 ≤{float(thresholds['max_pbo']) * 100:.0f}%）。"
            ),
            {
                "cumulative_trials_n": cum_trials,
                "dsr_pct": dsr_pct,
                "expected_max_sr": (dsr_res or {}).get("expected_max_sr"),
                "pbo": pbo_val,
                "cscv": cscv_res,
            },
        )
    )

    core_10_passed = all(st["status"] == "PASS" for st in stages[:10])

    # =========================================================================
    # STAGE 11: Real-Time Forward-Only Shadow Trading Gate
    # =========================================================================
    db = database.SessionLocal()
    try:
        ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first() if ver_info["id"] else None
        shadow_gate = (
            inspect_shadow_gate_for_version(ver_row, db)
            if ver_row is not None
            else {
                "passed": False,
                "status": "PENDING",
                "elapsed_days": 0.0,
                "closed_trades": 0,
                "min_days": int(thresholds["min_shadow_days"]),
                "min_trades": int(thresholds["min_shadow_trades"]),
                "reason_zh": (
                    f"前向影子盘尚未启动或未满门禁（需 ≥{thresholds['min_shadow_days']} 交易日且 "
                    f"≥{thresholds['min_shadow_trades']} 笔严格 FORWARD 归因闭环成交）。"
                ),
            }
        )
        excluded_non_forward = 0
        if ver_row is not None and ver_row.linked_shadow_session_id:
            from models.shadow import ShadowTrade

            sess_trades = db.query(ShadowTrade).filter_by(session_id=ver_row.linked_shadow_session_id).all()
            tagged = [t for t in sess_trades if getattr(t, "execution_origin", None) is not None]
            if tagged:
                _, excluded_list = filter_forward_shadow_orders(tagged)
                excluded_non_forward = len(excluded_list)
                if excluded_non_forward > 0:
                    s11_eval = evaluate_stage11_shadow_orders(
                        tagged,
                        elapsed_days=float(shadow_gate.get("elapsed_days") or 0.0),
                        min_days=int(shadow_gate.get("min_days") or 14),
                        min_trades=int(shadow_gate.get("min_trades") or 10),
                    )
                    shadow_gate["closed_trades"] = s11_eval["closed_forward_trades"]
                    if not s11_eval["passed"]:
                        shadow_gate["passed"] = False
                        if shadow_gate.get("status") == "PASS":
                            shadow_gate["status"] = "PENDING"
        shadow_gate["forward_origin_only"] = True
        shadow_gate["excluded_non_forward_orders"] = excluded_non_forward
    finally:
        db.close()

    s11_status = shadow_gate["status"] if core_10_passed else ("FAIL" if shadow_gate["status"] == "FAIL" else "PENDING")
    stages.append(
        _stage(
            11,
            "REALTIME_SHADOW_VERIFICATION",
            "实时影子交易与模拟账户前向验证",
            s11_status,
            str(shadow_gate.get("reason_zh") or "待前向影子交易验证。"),
            shadow_gate,
        )
    )

    # =========================================================================
    # STAGE 12: Human Audit & Live Capital Admission (Always Locked Off)
    # =========================================================================
    stages.append(
        _stage(
            12,
            "HUMAN_AUDIT_LIVE_ADMISSION",
            "人工复核与实盘资金准入闸门",
            "PENDING",
            "实盘资金数据库级永久锁定关闭（live_execution_locked_off = 1）；仅限模拟影子与研究决策辅助。",
            {"approved_live": False, "live_execution_locked_off": True},
        )
    )

    # Overall lifecycle verdict
    if holdout_contaminated:
        overall_status = "HOLDOUT_CONTAMINATED"
        recommendation = "RETIRE"
        rec_zh = "该版本重复拆封保留样本集，触发污染锁；建议淘汰并在新时间窗重构假设。"
    elif not s2_pass or shadow_gate["status"] == "FAIL" or (pbo_val is not None and float(pbo_val) > 0.60):
        overall_status = "REJECTED"
        recommendation = "RETIRE"
        rec_zh = "触发未来数据泄漏、高过拟合概率（PBO>60%）或影子盘阵亡，建议淘汰。"
    elif core_10_passed:
        overall_status = "VALIDATED" if persist else "VALIDATED_PREVIEW"
        recommendation = "PROMOTE_TO_SHADOW"
        rec_zh = (
            "第 1–10 阶历史、样本外、压力与统计验证全部通过；须进入第 11 阶前向影子盘（≥14 交易日且 ≥10 笔严格 FORWARD 成交）。历史结果不保证未来收益。"
        )
    else:
        overall_status = "REJECTED" if persist else "REJECTED_PREVIEW"
        recommendation = "CONTINUE_RESEARCH"
        rec_zh = f"未通过全部核心验证门槛（未过项：{', '.join(failure_reasons[:3])}），仅保留研究候选标记，禁止进入正式信号通道。"

    # Attach reproducibility inputs into Stage 1 metrics
    validation_inputs = {
        "canonical_strategy_id": canonical_strategy_id,
        "db_strategy_id": db_strategy_id,
        "code_hash": ver_info.get("code_hash") or "",
        "indicator_manifest_hash": ind_manifest_hash,
        "params_hash": ver_info.get("params_hash") or "",
        "universe": universe_tag,
        "symbols_count": len(valid_symbols),
        "dataset_sha256": dataset_sha256,
        "date_range": date_range_str,
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "stop_loss_atr_mult": base_sl_mult,
        "take_profit_r_mult": base_tp_mult,
        "max_holding_bars": base_max_hold,
    }
    stages[0]["metrics"]["validation_inputs"] = validation_inputs

    # Build per-symbol breakdown
    symbol_breakdown: List[Dict[str, Any]] = []
    for sym in valid_symbols:
        dm = (dev_per_sym.get(sym) or {}).get("metrics") or {}
        hm = (ho_per_sym.get(sym) or {}).get("metrics") or {}
        h2m = (ho_2x_per_sym.get(sym) or {}).get("metrics") or {}
        symbol_breakdown.append(
            {
                "symbol": sym,
                "bars_count": len(precomputed[sym]["df"]),
                "dev_return_pct": _finite_round(dm.get("total_return_pct"), 2),
                "oos_return_pct": _finite_round(hm.get("total_return_pct"), 2),
                "oos_2x_return_pct": _finite_round(h2m.get("total_return_pct"), 2),
                "oos_trades": int(hm.get("trade_count") or 0),
            }
        )

    passed_count = sum(1 for st in stages if st["status"] == "PASS")
    report_id: Optional[int] = None

    if persist and ver_info["id"]:
        exp_rec = record_experiment_trial(
            strategy_id=db_strategy_id,
            strategy_version_id=ver_info["id"],
            experiment_type="FULL_12_STAGE",
            symbol=universe_tag,
            timeframe=tf,
            params=ver_params,
            trial_count_added=1,
            net_return_pct=full_agg["total_return_pct"],
            oos_return_pct=ho_ret,
            sharpe_ratio=dev_agg["sharpe_ratio"],
            oos_sharpe_ratio=effective_oos_sharpe,
            dsr_pct=dsr_pct,
            pbo=pbo_val,
            max_drawdown_pct=ho_agg["max_drawdown_pct"],
            trade_count=combined_oos_trades,
            status="PASS" if core_10_passed else ("ELIMINATED" if recommendation == "RETIRE" else "FAIL"),
            failure_reasons=failure_reasons,
            summary={"overall_status": overall_status, "recommendation": recommendation, "validation_inputs": validation_inputs},
        )
        cum_trials = int(exp_rec["cumulative_trials"])

        db = database.SessionLocal()
        try:
            report_row = StrategyValidationReport(
                strategy_version_id=ver_info["id"],
                strategy_id=db_strategy_id,
                symbol=universe_tag,
                market=mkt,
                timeframe=tf,
                frozen_thresholds_json=json.dumps(thresholds, ensure_ascii=False),
                stages_json=json.dumps(stages, ensure_ascii=False),
                overall_status=overall_status,
                passed_stages_count=passed_count,
                core_10_passed=core_10_passed,
                cumulative_trials_used=cum_trials,
                net_return_pct=full_agg["total_return_pct"],
                oos_return_pct=round(ho_ret, 2),
                oos_sharpe=effective_oos_sharpe,
                dsr_pct=dsr_pct,
                pbo=pbo_val,
                stress_2x_return_pct=round(stress_2x_ret, 2),
                regime_summary_json=json.dumps(
                    {
                        "regime_3": regime_3,
                        "regime_6": regime_6,
                        "is_sharpe": dev_agg["sharpe_ratio"],
                        "wf_folds_passed": wfo_pos_folds,
                        "wf_folds_total": len(wfo_folds),
                        "total_trades_n": full_agg["trade_count"],
                        "oos_trades_n": combined_oos_trades,
                        "mc_p95_max_dd_pct": mc_p95_dd,
                        "symbols_count": len(valid_symbols),
                        "date_range": date_range_str,
                        "dataset_sha256": dataset_sha256,
                    },
                    ensure_ascii=False,
                ),
                bootstrap_summary_json=json.dumps(boot_res, ensure_ascii=False),
                recommendation=recommendation,
                recommendation_zh=rec_zh,
            )
            db.add(report_row)
            db.flush()
            report_id = int(report_row.id)

            ver_row = db.query(StrategyVersion).filter_by(id=ver_info["id"]).first()
            if ver_row is not None:
                ver_row.latest_validation_id = report_row.id
                ver_row.target_symbol = universe_tag
                ver_row.target_market = mkt
                ver_row.expected_metrics_json = json.dumps(
                    {
                        "oos_return_pct": round(ho_ret, 2),
                        "oos_sharpe": effective_oos_sharpe,
                        "oos_max_dd_pct": ho_agg["max_drawdown_pct"],
                        "dsr_pct": dsr_pct,
                        "pbo": pbo_val,
                        "stress_2x_return_pct": round(stress_2x_ret, 2),
                    },
                    ensure_ascii=False,
                )
                if ver_row.lifecycle_state not in ("RETIRED", "PAUSED_DRIFT"):
                    ver_row.lifecycle_state = "RESEARCH" if overall_status in ("REJECTED", "HOLDOUT_CONTAMINATED") else overall_status
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    return {
        "schema_version": "quantpilot.twelve_stage_verify/v2",
        "mode": "universe",
        "persisted": bool(persist and report_id is not None),
        "report_id": report_id,
        "strategy_id": canonical_strategy_id,
        "db_strategy_id": db_strategy_id,
        "strategy_title": strategy_title,
        "symbol_or_universe": universe_tag,
        "symbols_evaluated": valid_symbols,
        "market": mkt,
        "timeframe": tf,
        "overall_status": overall_status,
        "recommendation": recommendation,
        "recommendation_zh": rec_zh,
        "core_10_passed": core_10_passed,
        "passed_stages_count": passed_count,
        "total_stages": 12,
        "cumulative_trials_used": cum_trials,
        "net_return_pct": full_agg["total_return_pct"],
        "is_sharpe": dev_agg["sharpe_ratio"],
        "oos_return_pct": round(ho_ret, 2),
        "oos_sharpe": effective_oos_sharpe,
        "dsr_pct": dsr_pct,
        "pbo": pbo_val,
        "stress_1x_return_pct": round(stress_1x_ret, 2),
        "stress_2x_return_pct": round(stress_2x_ret, 2),
        "stress_3x_return_pct": round(stress_3x_ret, 2),
        "wf_folds_passed": wfo_pos_folds,
        "wf_folds_total": len(wfo_folds),
        "total_trades_n": full_agg["trade_count"],
        "oos_trades_n": combined_oos_trades,
        "mc_p95_max_dd_pct": mc_p95_dd,
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": ind_manifest_hash,
        "dataset_sha256": dataset_sha256,
        "frozen_thresholds": thresholds,
        "failure_reasons": failure_reasons,
        "stages": stages,
        "symbol_breakdown": symbol_breakdown,
        "as_of_utc": as_of_utc,
    }
