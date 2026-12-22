"""Parameter grids, parameterized signals and plateau evaluation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
from fastapi import HTTPException

from backtest.execution_model import EXECUTION_MODEL_VERSION
from data_gateway.symbols import InvalidSymbolError
from quant_core import indicators as qind
from quant_core.markets import normalize_market_code
from quant_core.quality import validate_bars
from schemas.v2_quant import V2PlateauRequest
from storage.local_market_store import InvalidSnapshotQueryError
from strategy_lab.verifier import compute_indicator_manifest_hash
from strategy_spec.schema_v2 import RiskConfig

from .canonical import CANONICAL_ORDER, CANONICAL_STRATEGIES
from .market_data import _load_closed_bars_for_symbol
from .simulation import _simulate_causal_next_open


MAX_PLATEAU_CELLS = 25

_PLATEAU_PARAM_LABELS_ZH: Dict[str, str] = {
    "ema_period": "EMA 周期",
    "adx_threshold": "Wilder ADX 门槛",
    "rsi_low": "Wilder RSI 超卖阈值",
    "atr_stop_mult": "Wilder ATR 止损倍数",
    "tp_r_mult": "止盈 R 倍数",
    "donchian_len": "唐奇安通道周期",
    "vr_min": "最小量比门槛",
}

_PLATEAU_DEFAULTS_BY_STRATEGY: Dict[str, Dict[str, Any]] = {
    "A1_TSMOM_EMA_ADX": {
        "x_param": "ema_period",
        "x_values": [8.0, 10.0, 12.0, 16.0, 20.0],
        "x_default": 12.0,
        "y_param": "adx_threshold",
        "y_values": [14.0, 17.0, 20.0, 24.0, 28.0],
        "y_default": 20.0,
    },
    "B1_SWING_3_5D_ATR": {
        "x_param": "ema_period",
        "x_values": [6.0, 8.0, 10.0, 13.0, 16.0],
        "x_default": 10.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.0, 1.3, 1.5, 2.0, 2.5],
        "y_default": 1.5,
    },
    "D1_TTM_SQUEEZE_ORB": {
        "x_param": "donchian_len",
        "x_values": [10.0, 12.0, 15.0, 20.0, 25.0],
        "x_default": 15.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.0, 2.5, 3.0],
        "y_default": 2.0,
    },
    "C1_RSI_ZSCORE_MR": {
        "x_param": "rsi_low",
        "x_values": [28.0, 32.0, 36.0, 40.0, 44.0],
        "x_default": 36.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.2, 2.6, 3.0],
        "y_default": 2.2,
    },
    "E1_CAUSAL_STRUCTURE": {
        "x_param": "donchian_len",
        "x_values": [6.0, 8.0, 10.0, 14.0, 18.0],
        "x_default": 10.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.0, 1.3, 1.5, 2.0, 2.5],
        "y_default": 1.5,
    },
    "F1_VWAP_CMF_PROXY": {
        "x_param": "ema_period",
        "x_values": [10.0, 15.0, 20.0, 25.0, 30.0],
        "x_default": 20.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.5, 1.8, 2.2, 2.8],
        "y_default": 1.8,
    },
    "H1_FREE_PEAD": {
        "x_param": "vr_min",
        "x_values": [1.1, 1.3, 1.5, 1.8, 2.2],
        "x_default": 1.5,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.0, 2.5, 3.0],
        "y_default": 2.0,
    },
}


def _generate_parameterized_signals(
    strategy_id: str,
    df: pd.DataFrame,
    params: Mapping[str, float],
    cache: Dict[Tuple[Any, ...], Any],
) -> Tuple[pd.Series, pd.Series, pd.Series, float, float, int]:
    """Generate parameterized strictly causal signals using ONLY `quant_core.indicators`."""
    closes = cache.setdefault(("__close",), pd.to_numeric(df["close"], errors="coerce").astype(float))
    opens = cache.setdefault(("__open",), pd.to_numeric(df["open"], errors="coerce").astype(float))
    lows = cache.setdefault(("__low",), pd.to_numeric(df["low"], errors="coerce").astype(float))
    atr_14 = cache.setdefault(("atr", 14), qind.atr(df, length=14))
    idx = df.index

    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise ValueError(f"Unknown canonical strategy_id: {strategy_id!r}")
    risk: RiskConfig = cfg["spec"].risk

    stop_mult = float(params.get("atr_stop_mult", risk.stop_loss_atr_mult))
    tp_r_mult = float(params.get("tp_r_mult", risk.take_profit_r_mult))
    max_hold = int(risk.max_holding_bars)

    def _ema(length: int) -> pd.Series:
        n_len = max(3, int(round(length)))
        return cache.setdefault(("ema", n_len), qind.ema(closes, length=n_len))

    def _sma(length: int) -> pd.Series:
        n_len = max(5, int(round(length)))
        return cache.setdefault(("sma", n_len), qind.sma(closes, length=n_len))

    def _donch(length: int) -> Dict[str, pd.Series]:
        n_len = max(4, int(round(length)))
        return cache.setdefault(("donch", n_len), qind.donchian_channel(df, length=n_len))

    if strategy_id == "A1_TSMOM_EMA_ADX":
        fast_len = max(4, int(round(params.get("ema_period", 12))))
        slow_len = max(fast_len + 6, int(round(fast_len * 2.8)))
        adx_thr = float(params.get("adx_threshold", 20.0))
        ema_fast = _ema(fast_len)
        ema_slow = _ema(slow_len)
        adx_val = cache.setdefault(("adx", 14), qind.adx(df, length=14)["adx"])
        donch = _donch(10)
        entry = (
            (ema_fast > ema_slow)
            & (closes > ema_fast)
            & (adx_val >= adx_thr)
            & ((closes - ema_fast) <= 2.5 * atr_14)
        )
        exit_sig = (ema_fast < ema_slow) | (closes < donch["lower"])
    elif strategy_id == "B1_SWING_3_5D_ATR":
        fast_len = max(4, int(round(params.get("ema_period", 10))))
        slow_len = max(fast_len + 6, fast_len * 2)
        vr_thr = float(params.get("vr_min", 1.05))
        ema_10 = _ema(fast_len)
        ema_20 = _ema(slow_len)
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        vr = cache.setdefault(("vr", 5, 20), qind.volume_ratio(df, short_win=5, long_win=20))
        mom_4 = cache.setdefault(("diff", 4), closes.diff(4))
        entry = (
            (closes > ema_10)
            & (ema_10 > ema_20)
            & (rsi_14 <= 78.0)
            & (vr >= vr_thr)
            & (mom_4 >= 0.75 * atr_14)
        )
        exit_sig = closes < ema_10
    elif strategy_id == "D1_TTM_SQUEEZE_ORB":
        donch_len = max(5, int(round(params.get("donchian_len", 15))))
        vr_thr = float(params.get("vr_min", 1.05))
        sq = cache.setdefault(("sq", 20, 1.5), qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5))
        donch = _donch(donch_len)
        ema_20 = _ema(int(round(params.get("ema_period", 20))))
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        recent_sq = cache.setdefault(
            ("recent_sq",),
            sq["squeeze_on"].rolling(6, min_periods=1).max().shift(1).fillna(0.0) > 0.0,
        )
        entry = (sq["squeeze_release"] | (recent_sq & (closes > donch["upper"]))) & (vr >= vr_thr)
        exit_sig = closes < ema_20
    elif strategy_id == "C1_RSI_ZSCORE_MR":
        rsi_low = float(params.get("rsi_low", 36.0))
        sma_50 = _sma(50)
        ema_10 = _ema(int(round(params.get("ema_period", 10))))
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        z_20 = cache.setdefault(("zscore", 20), qind.rolling_zscore(closes, length=20))
        entry = (closes > sma_50) & ((rsi_14 < rsi_low) | (z_20 <= -1.4))
        exit_sig = (closes > ema_10) | (rsi_14 >= 60.0)
    elif strategy_id == "E1_CAUSAL_STRUCTURE":
        donch_len = max(4, int(round(params.get("donchian_len", 10))))
        ema_50 = _ema(50)
        prior_low = _donch(donch_len)["lower"]
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        entry = (closes > ema_50) & (lows < prior_low) & (closes > prior_low) & (vr >= float(params.get("vr_min", 1.0)))
        exit_sig = closes < ema_50
    elif strategy_id == "F1_VWAP_CMF_PROXY":
        win_len = max(6, int(round(params.get("ema_period", 20))))
        slow_len = max(win_len + 15, 50)
        vwap_s = cache.setdefault(("vwap", win_len), qind.rolling_vwap(df, length=win_len))
        ema_fast = _ema(win_len)
        ema_slow = _ema(slow_len)
        cmf_20 = cache.setdefault(("cmf", 20), qind.cmf(df, length=20))
        vr = cache.setdefault(("vr", 5, 20), qind.volume_ratio(df, short_win=5, long_win=20))
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        entry = (
            (closes > vwap_s)
            & (ema_fast > ema_slow)
            & (cmf_20 >= 0.02)
            & (vr >= float(params.get("vr_min", 1.0)))
            & (rsi_14 >= 48.0)
            & (rsi_14 <= 74.0)
        )
        exit_sig = (closes < vwap_s) & (cmf_20 < -0.02)
    elif strategy_id == "H1_FREE_PEAD":
        vr_thr = float(params.get("vr_min", 1.5))
        atr_pct = cache.setdefault(("atr_pct", 14), atr_14 / closes.replace(0.0, np.nan))
        ret_1 = cache.setdefault(("ret_1",), closes.pct_change(1))
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        ema_20 = _ema(int(round(params.get("ema_period", 20))))
        entry = (ret_1 >= 1.2 * atr_pct) & (closes > opens) & (vr >= vr_thr)
        exit_sig = closes < ema_20
    else:
        raise ValueError(f"Unsupported canonical strategy: {strategy_id!r}")

    return (
        entry.fillna(False).astype(bool).reindex(idx, fill_value=False),
        exit_sig.fillna(False).astype(bool).reindex(idx, fill_value=False),
        atr_14,
        stop_mult,
        tp_r_mult,
        max_hold,
    )


def run_v2_parameter_plateau(req: V2PlateauRequest) -> Dict[str, Any]:
    """Run a bounded (`<= 25` cells) causal 2D parameter plateau sensitivity grid with IS/OOS Walk-Forward split."""
    symbol = req.symbol.strip().upper()
    strategy_id = req.strategy_id.strip()
    if strategy_id not in CANONICAL_STRATEGIES:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_STRATEGY_ID",
                "message": f"Unknown v2 strategy_id={strategy_id!r}. Allowed: {list(CANONICAL_ORDER)}",
            },
        )

    defaults = _PLATEAU_DEFAULTS_BY_STRATEGY[strategy_id]
    x_param = str(req.x_param or defaults["x_param"]).strip()
    y_param = str(req.y_param or defaults["y_param"]).strip()
    if x_param not in _PLATEAU_PARAM_LABELS_ZH or y_param not in _PLATEAU_PARAM_LABELS_ZH:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNSUPPORTED_PLATEAU_PARAM",
                "message": f"Supported plateau parameters: {sorted(_PLATEAU_PARAM_LABELS_ZH.keys())}",
            },
        )
    if x_param == y_param:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DUPLICATE_PLATEAU_AXIS",
                "message": "x_param and y_param must be distinct parameters for a 2D plateau.",
            },
        )

    x_values = [float(v) for v in (req.x_values if req.x_values is not None else defaults["x_values"])]
    y_values = [float(v) for v in (req.y_values if req.y_values is not None else defaults["y_values"])]
    if not x_values or not y_values:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EMPTY_PLATEAU_AXIS",
                "message": "Both x_values and y_values must contain at least 1 grid point.",
            },
        )
    total_cells = len(x_values) * len(y_values)
    if total_cells > MAX_PLATEAU_CELLS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "PLATEAU_GRID_CAP_EXCEEDED",
                "message": (
                    f"2D plateau grid has {total_cells} cells ({len(y_values)}×{len(x_values)}), "
                    f"exceeding the hard cap of {MAX_PLATEAU_CELLS} cells to prevent data-mining overfitting."
                ),
                "max_cells": MAX_PLATEAU_CELLS,
                "requested_cells": total_cells,
            },
        )

    try:
        loaded = _load_closed_bars_for_symbol(
            symbol,
            interval=req.interval,
            adjustment=req.adjustment,
            include_user_imported=req.include_user_imported,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SNAPSHOT_QUERY", "message": str(exc)}) from exc

    if loaded is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "LOCAL_BARS_NOT_FOUND",
                "message": f"No local Parquet bars found in LocalMarketStore for {symbol} ({req.interval}).",
            },
        )

    df, dates, closed_bars, norm_iv = loaded
    dq = validate_bars(closed_bars, interval=norm_iv, require_closed=True)
    if dq.errors:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MARKET_BARS", "message": dq.summary_zh(), "data_quality": dq.to_dict()},
        )
    if len(closed_bars) < 35:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_CLOSED_BARS",
                "message": f"At least 35 closed bars are required for IS/OOS walk-forward plateau; found {len(closed_bars)}.",
            },
        )

    n = len(df)
    split_idx = max(20, min(n - 10, int(round(n * float(req.in_sample_ratio)))))
    df_is = df.iloc[:split_idx].reset_index(drop=True)
    df_oos = df.iloc[split_idx:].reset_index(drop=True)
    dates_is = dates[:split_idx]
    dates_oos = dates[split_idx:]

    ind_cache: Dict[Tuple[Any, ...], Any] = {}

    def _run_split(
        entry_arr: np.ndarray,
        exit_arr: np.ndarray,
        atr_arr: np.ndarray,
        stop_mult: float,
        tp_r_mult: float,
        max_hold: int,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        is_res = _simulate_causal_next_open(
            symbol=symbol,
            df=df_is,
            dates=dates_is,
            entry_flags=entry_arr[:split_idx],
            exit_flags=exit_arr[:split_idx],
            atr_arr=atr_arr[:split_idx],
            initial_capital=float(req.initial_capital),
            stop_loss_atr_mult=stop_mult,
            take_profit_r_mult=tp_r_mult,
            max_holding_bars=max_hold,
            cost_multiplier=float(req.cost_multiplier),
            max_bar_volume_pct=float(req.max_bar_volume_pct),
            interval=norm_iv,
        )
        oos_res = _simulate_causal_next_open(
            symbol=symbol,
            df=df_oos,
            dates=dates_oos,
            entry_flags=entry_arr[split_idx:],
            exit_flags=exit_arr[split_idx:],
            atr_arr=atr_arr[split_idx:],
            initial_capital=float(req.initial_capital),
            stop_loss_atr_mult=stop_mult,
            take_profit_r_mult=tp_r_mult,
            max_holding_bars=max_hold,
            cost_multiplier=float(req.cost_multiplier),
            max_bar_volume_pct=float(req.max_bar_volume_pct),
            interval=norm_iv,
        )
        return is_res, oos_res

    # Active baseline spec IS vs OOS metrics
    base_entry, base_exit, base_atr, base_stop, base_tp, base_hold = _generate_parameterized_signals(
        strategy_id, df, {}, ind_cache
    )
    base_is, base_oos = _run_split(
        base_entry.to_numpy(dtype=bool),
        base_exit.to_numpy(dtype=bool),
        base_atr.to_numpy(dtype=np.float64),
        base_stop,
        base_tp,
        base_hold,
    )

    is_sr = base_is["sharpe_ratio"]
    oos_sr = base_oos["sharpe_ratio"]
    oos_decay_pct: Optional[float] = None
    if is_sr is not None and oos_sr is not None and float(is_sr) > 1e-6:
        oos_decay_pct = round((1.0 - (float(oos_sr) / float(is_sr))) * 100.0, 2)

    default_x = float(defaults["x_default"]) if x_param == defaults["x_param"] else x_values[len(x_values) // 2]
    default_y = float(defaults["y_default"]) if y_param == defaults["y_param"] else y_values[len(y_values) // 2]
    best_def_col = min(range(len(x_values)), key=lambda idx: abs(x_values[idx] - default_x))
    best_def_row = min(range(len(y_values)), key=lambda idx: abs(y_values[idx] - default_y))

    matrix: List[List[Dict[str, Any]]] = []
    flat_cells: List[Dict[str, Any]] = []
    oos_pos_count = 0

    for r_idx, y_val in enumerate(y_values):
        row_cells: List[Dict[str, Any]] = []
        for c_idx, x_val in enumerate(x_values):
            p_map = {x_param: float(x_val), y_param: float(y_val)}
            e_s, x_s, a_s, st_m, tp_m, hold_m = _generate_parameterized_signals(
                strategy_id, df, p_map, ind_cache
            )
            c_is, c_oos = _run_split(
                e_s.to_numpy(dtype=bool),
                x_s.to_numpy(dtype=bool),
                a_s.to_numpy(dtype=np.float64),
                st_m,
                tp_m,
                hold_m,
            )
            is_ret = float(c_is["return_pct"])
            oos_ret = float(c_oos["return_pct"])
            full_ret = round((((1.0 + is_ret / 100.0) * (1.0 + oos_ret / 100.0)) - 1.0) * 100.0, 4)
            is_pos = oos_ret > 0.0
            if is_pos:
                oos_pos_count += 1
            cell_obj = {
                "row_index": r_idx,
                "col_index": c_idx,
                "x_param": x_param,
                "x_value": round(float(x_val), 4),
                "y_param": y_param,
                "y_value": round(float(y_val), 4),
                "is_return_pct": round(is_ret, 4),
                "is_sharpe": c_is["sharpe_ratio"],
                "oos_return_pct": round(oos_ret, 4),
                "oos_sharpe": c_oos["sharpe_ratio"],
                "full_return_pct": full_ret,
                "oos_max_drawdown_pct": float(c_oos["max_drawdown_pct"]),
                "oos_trade_count": int(c_oos["closed_trade_count"]),
                "oos_positive": is_pos,
                "is_default_cell": bool(r_idx == best_def_row and c_idx == best_def_col),
            }
            row_cells.append(cell_obj)
            flat_cells.append(cell_obj)
        matrix.append(row_cells)

    pass_ratio = round(oos_pos_count / float(max(1, total_cells)), 4)
    pass_pct = round(pass_ratio * 100.0, 2)
    if pass_ratio >= 0.60:
        verdict = "ROBUST_PLATEAU"
    elif oos_pos_count > 0:
        verdict = "FRAGILE_PEAK"
    else:
        verdict = "NEGATIVE_OOS"

    return {
        "schema_version": "quantpilot.plateau_heatmap/v2",
        "strategy_id": strategy_id,
        "symbol": symbol,
        "market": normalize_market_code(symbol),
        "interval": norm_iv,
        "execution_timing": "NEXT_OPEN",
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": compute_indicator_manifest_hash(),
        "bars_evaluated": n,
        "in_sample_ratio": round(split_idx / float(n), 4),
        "in_sample": {
            "split": "IS",
            "bars_count": len(df_is),
            "date_range": f"{dates_is[0]}..{dates_is[-1]}",
            "net_return_pct": float(base_is["return_pct"]),
            "sharpe_ratio": base_is["sharpe_ratio"],
            "max_drawdown_pct": float(base_is["max_drawdown_pct"]),
            "closed_trade_count": int(base_is["closed_trade_count"]),
            "win_rate_pct": base_is["win_rate_pct"],
        },
        "out_of_sample": {
            "split": "OOS",
            "bars_count": len(df_oos),
            "date_range": f"{dates_oos[0]}..{dates_oos[-1]}",
            "net_return_pct": float(base_oos["return_pct"]),
            "sharpe_ratio": base_oos["sharpe_ratio"],
            "max_drawdown_pct": float(base_oos["max_drawdown_pct"]),
            "closed_trade_count": int(base_oos["closed_trade_count"]),
            "win_rate_pct": base_oos["win_rate_pct"],
        },
        "oos_decay_pct": oos_decay_pct,
        "x_param": x_param,
        "x_label_zh": _PLATEAU_PARAM_LABELS_ZH[x_param],
        "x_values": [round(v, 4) for v in x_values],
        "y_param": y_param,
        "y_label_zh": _PLATEAU_PARAM_LABELS_ZH[y_param],
        "y_values": [round(v, 4) for v in y_values],
        "grid_rows": len(y_values),
        "grid_cols": len(x_values),
        "total_cells": total_cells,
        "n_trials_increment": total_cells,
        "oos_positive_cells": oos_pos_count,
        "plateau_pass_ratio": pass_ratio,
        "plateau_pass_pct": pass_pct,
        "plateau_verdict": verdict,
        "matrix": matrix,
        "cells": flat_cells,
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
