"""Historical Signal Verification Backtester & Multi-Horizon Outcome Analyzer (`v5.0`).

Evaluates any built-in signal (`signal_registry`) or 36-pattern combination
(`pattern_matrix`) across 1 symbol or a Watchlist group using the EXACT same
effective parameters as live scanning ("Define Once, Consume Three Ways").

Execution realism:
- Entry assumes next-bar open (`NEXT_OPEN`) after signal bar close (zero same-bar lookahead).
- Charges the SAME round-trip fees and slippage as the backtest engine
  (`backtest.execution_model`): CN ~0.27%, US ~0.14%, HK ~0.68%, CRYPTO ~0.32%,
  never a flat 10 bps that understates HK by ~6.8x.
- Computes forward `1D / 3D / 5D / 10D / 20D` hit rates, average & median returns,
  profit factor, Maximum Favorable Excursion (MFE), Maximum Adverse Excursion (MAE),
  and a plain-language Chinese verdict ("有正期望优势 / 样本不足 / 暂不建议单独使用").
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, evaluate_pattern_combo
from engine.signals.signal_registry import evaluate_signal_series, get_effective_signal_config
from services.sample_policy import (
    MIN_WIN_RATE_SAMPLES,
    rate_pct_if_sufficient,
    sample_is_sufficient,
)

DEFAULT_HORIZONS: Tuple[int, ...] = (1, 3, 5, 10, 20)
#: Fallback only for callers that pass an explicit cost or an unknown symbol.
#: Real runs use backtest.execution_model.round_trip_cost_ratio(symbol) so the
#: signal verifier charges the same fees/slippage as the backtest engine.
DEFAULT_ROUND_TRIP_COST_PCT = 0.0010


def _round_trip_cost_for_symbol(symbol: str) -> Dict[str, Any]:
    """Per-market round-trip cost (CN 0.27% / US 0.14% / HK 0.68% / CRYPTO 0.32%)."""
    from backtest.execution_model import round_trip_cost_ratio

    try:
        meta = round_trip_cost_ratio(symbol)
    except Exception:
        meta = {
            "symbol": symbol,
            "market": "UNKNOWN",
            "round_trip_pct": DEFAULT_ROUND_TRIP_COST_PCT,
            "model": "fallback_flat_10bps",
        }
    ratio = float(meta.get("round_trip_pct") or DEFAULT_ROUND_TRIP_COST_PCT)
    return {**meta, "round_trip_pct": ratio}


def _bars_to_df(bars: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    df = pd.DataFrame([dict(b) for b in bars])
    for col in ("open", "high", "low", "close"):
        if col not in df.columns:
            return pd.DataFrame()
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)
    else:
        df["volume"] = 0.0
    if "date" not in df.columns:
        df["date"] = [str(i) for i in range(len(df))]
    df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    return df


def _evaluate_events_on_df(
    symbol: str,
    df: pd.DataFrame,
    mask: pd.Series,
    *,
    direction: str = "BUY",
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    cooldown_bars: int = 5,
    round_trip_cost: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Extract non-overlapping causal signal events and measure NEXT_OPEN forward returns."""
    n = len(df)
    if n < 25 or mask is None or mask.empty:
        return []

    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    dates = df["date"].astype(str).tolist()
    flags = mask.fillna(False).to_numpy(dtype=bool)

    sign = -1.0 if str(direction).upper() in ("SELL", "EXIT_RISK") else 1.0
    cost = (
        float(round_trip_cost)
        if round_trip_cost is not None
        else float(_round_trip_cost_for_symbol(symbol)["round_trip_pct"])
    )
    events: List[Dict[str, Any]] = []
    last_trigger_idx = -99999

    for i in range(n - 2):
        if not flags[i]:
            continue
        if i - last_trigger_idx < max(1, int(cooldown_bars)):
            continue
        entry_idx = i + 1
        entry_px = float(opens[entry_idx])
        if not math.isfinite(entry_px) or entry_px <= 0:
            continue
        last_trigger_idx = i

        row_evt: Dict[str, Any] = {
            "symbol": symbol,
            "signal_bar_index": i,
            "signal_date": dates[i][:10],
            "signal_close": round(float(closes[i]), 4),
            "entry_date": dates[entry_idx][:10],
            "entry_price": round(entry_px, 4),
            "direction": direction,
            "returns": {},
            "mfe_10d_pct": None,
            "mae_10d_pct": None,
        }
        for h in horizons:
            exit_idx = entry_idx + int(h)
            if exit_idx < n:
                exit_px = float(closes[exit_idx])
                if math.isfinite(exit_px) and exit_px > 0:
                    raw_ret = sign * ((exit_px / entry_px) - 1.0) - cost
                    row_evt["returns"][f"{h}d"] = round(raw_ret * 100.0, 3)

        # 10-bar MFE / MAE excursion analysis
        end_ex = min(n, entry_idx + 10)
        if end_ex > entry_idx:
            win_hi = float(np.max(highs[entry_idx:end_ex]))
            win_lo = float(np.min(lows[entry_idx:end_ex]))
            if sign > 0:
                row_evt["mfe_10d_pct"] = round(((win_hi / entry_px) - 1.0) * 100.0, 2)
                row_evt["mae_10d_pct"] = round(((win_lo / entry_px) - 1.0) * 100.0, 2)
            else:
                row_evt["mfe_10d_pct"] = round((1.0 - (win_lo / entry_px)) * 100.0, 2)
                row_evt["mae_10d_pct"] = round((1.0 - (win_hi / entry_px)) * 100.0, 2)

        events.append(row_evt)
    return events


def summarize_signal_events(
    events: Sequence[Dict[str, Any]],
    *,
    primary_horizon: int = 10,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
) -> Dict[str, Any]:
    """Aggregate event list into multi-horizon statistics + plain-language Chinese verdict."""
    horizon_stats: Dict[str, Dict[str, Any]] = {}
    for h in horizons:
        key = f"{h}d"
        vals = [float(e["returns"][key]) for e in events if key in e.get("returns", {})]
        cnt = len(vals)
        if cnt == 0:
            horizon_stats[key] = {
                "horizon_days": h,
                "sample_count": 0,
                "win_rate_pct": None,
                "win_rate_sample_sufficient": False,
                "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
                "avg_return_pct": None,
                "median_return_pct": None,
                "profit_factor": None,
            }
            continue
        arr = np.array(vals, dtype=np.float64)
        wins = arr[arr > 0]
        losses = arr[arr < 0]
        gross_win = float(np.sum(wins))
        gross_loss = abs(float(np.sum(losses)))
        pf = round(gross_win / gross_loss, 2) if gross_loss > 1e-9 else (9.99 if gross_win > 0 else 0.0)
        horizon_stats[key] = {
            "horizon_days": h,
            "sample_count": cnt,
            "win_rate_pct": rate_pct_if_sufficient(
                len(wins),
                cnt,
                minimum=MIN_WIN_RATE_SAMPLES,
                digits=2,
            ),
            "win_rate_sample_sufficient": sample_is_sufficient(
                cnt,
                minimum=MIN_WIN_RATE_SAMPLES,
            ),
            "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
            "avg_return_pct": round(float(np.mean(arr)), 3),
            "median_return_pct": round(float(np.median(arr)), 3),
            "profit_factor": pf,
        }

    mfe_vals = [float(e["mfe_10d_pct"]) for e in events if e.get("mfe_10d_pct") is not None]
    mae_vals = [float(e["mae_10d_pct"]) for e in events if e.get("mae_10d_pct") is not None]
    avg_mfe = round(float(np.mean(mfe_vals)), 2) if mfe_vals else None
    avg_mae = round(float(np.mean(mae_vals)), 2) if mae_vals else None

    pkey = f"{primary_horizon}d"
    p_stat = horizon_stats.get(pkey) or next(iter(horizon_stats.values()))
    cnt = int(p_stat.get("sample_count") or 0)
    wr = p_stat.get("win_rate_pct")
    avg_r = p_stat.get("avg_return_pct")
    pf = p_stat.get("profit_factor")

    # Simple compounded equity curve along chronologically ordered primary-horizon events
    ordered = sorted(
        [e for e in events if pkey in e.get("returns", {})],
        key=lambda x: (x["signal_date"], x["symbol"]),
    )
    eq = 1.0
    curve: List[Dict[str, Any]] = []
    for ev in ordered:
        # Allocate 25% notional per concurrent signal for realistic non-levered curve preview
        eq *= 1.0 + 0.25 * (float(ev["returns"][pkey]) / 100.0)
        curve.append({"date": ev["signal_date"], "equity": round(eq, 4), "symbol": ev["symbol"]})

    if not sample_is_sufficient(cnt, minimum=MIN_WIN_RATE_SAMPLES):
        grade = "INSUFFICIENT_SAMPLES"
        verdict_zh = (
            f"历史触发样本仅 {cnt} 次（少于 {MIN_WIN_RATE_SAMPLES} 次），"
            "暂不展示胜率结论；建议放宽阈值或扩大观察标的池后再验证。"
        )
    elif (avg_r or 0.0) > 0.4 and (wr or 0.0) >= 52.0 and (pf or 0.0) >= 1.25:
        grade = "STRONG_EDGE"
        verdict_zh = (
            f"历史共触发 {cnt} 次，持仓 {primary_horizon} 日胜率 {wr:.1f}%、平均净收益 {avg_r:+.2f}%、盈亏比 {pf:.2f}，"
            f"扣除双边摩擦后具备清晰正期望优势。"
        )
    elif (avg_r or 0.0) > 0.0 and (pf or 0.0) >= 1.05:
        grade = "MODERATE_EDGE"
        verdict_zh = (
            f"历史共触发 {cnt} 次，持仓 {primary_horizon} 日胜率 {wr:.1f}%、平均净收益 {avg_r:+.2f}%、盈亏比 {pf:.2f}，"
            f"存在弱正优势，建议搭配止损与大盘趋势过滤使用。"
        )
    else:
        grade = "NO_EDGE"
        verdict_zh = (
            f"历史共触发 {cnt} 次，持仓 {primary_horizon} 日胜率 {wr:.1f}%、平均净收益 {avg_r:+.2f}%、盈亏比 {pf:.2f}，"
            f"当前参数在该股票池表现不理想，不建议直接作为实盘买点。"
        )

    return {
        "total_events": len(events),
        "primary_horizon": primary_horizon,
        "horizons": horizon_stats,
        "avg_mfe_10d_pct": avg_mfe,
        "avg_mae_10d_pct": avg_mae,
        "grade": grade,
        "verdict_plain_zh": verdict_zh,
        "equity_curve": curve[-120:],
        "recent_events": sorted(events, key=lambda x: x["signal_date"], reverse=True)[:40],
    }


def backtest_signal_on_bars_map(
    bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    signal_id: Optional[str] = None,
    pattern_keys: Optional[Sequence[str]] = None,
    match_mode: str = "AND",
    param_overrides: Optional[Mapping[str, Any]] = None,
    primary_horizon: int = 10,
    cooldown_bars: int = 5,
) -> Dict[str, Any]:
    """Run historical signal backtest across a pre-fetched `{symbol: bars}` mapping."""
    all_events: List[Dict[str, Any]] = []
    symbols_evaluated = 0
    cost_model: Dict[str, Dict[str, Any]] = {}
    config_meta: Optional[Dict[str, Any]] = None
    direction = "BUY"
    rule_label_zh = ""
    rule_plain_zh = ""

    if signal_id:
        config_meta = get_effective_signal_config(signal_id, request_overrides=param_overrides)
        direction = config_meta["direction"]
        rule_label_zh = config_meta["name_zh"]
        rule_plain_zh = config_meta["rule_plain_zh"]
        for sym, bars in bars_map.items():
            df = _bars_to_df(bars)
            if len(df) < 35:
                continue
            symbols_evaluated += 1
            cost = _round_trip_cost_for_symbol(sym)
            cost_model[sym] = cost
            mask, _ = evaluate_signal_series(signal_id, df, param_overrides=param_overrides)
            all_events.extend(
                _evaluate_events_on_df(
                    sym,
                    df,
                    mask,
                    direction=direction,
                    cooldown_bars=cooldown_bars,
                    round_trip_cost=float(cost["round_trip_pct"]),
                )
            )
    elif pattern_keys:
        valid_keys = [k for k in pattern_keys if k in PATTERN_META_BY_KEY]
        if not valid_keys:
            raise ValueError("请至少选择一个合法的 K 线或结构形态。")
        biases = {PATTERN_META_BY_KEY[k]["bias"] for k in valid_keys}
        direction = "EXIT_RISK" if biases == {"BEAR"} else "BUY"
        joiner = " 且 " if str(match_mode).upper() != "OR" else " 或 "
        rule_label_zh = joiner.join(PATTERN_META_BY_KEY[k]["label_zh"] for k in valid_keys)
        rule_plain_zh = f"形态组合（{match_mode.upper()}）：{rule_label_zh}"
        for sym, bars in bars_map.items():
            df = _bars_to_df(bars)
            if len(df) < 35:
                continue
            symbols_evaluated += 1
            cost = _round_trip_cost_for_symbol(sym)
            cost_model[sym] = cost
            mask = evaluate_pattern_combo(df, valid_keys, match_mode=match_mode)
            all_events.extend(
                _evaluate_events_on_df(
                    sym,
                    df,
                    mask,
                    direction=direction,
                    cooldown_bars=cooldown_bars,
                    round_trip_cost=float(cost["round_trip_pct"]),
                )
            )
    else:
        raise ValueError("必须指定 `signal_id` 或 `pattern_keys`。")

    summary = summarize_signal_events(all_events, primary_horizon=primary_horizon)

    # 用户能看到的结论必须带上成本口径，否则"为什么不赚钱"无法解释。
    cost_pcts = [
        float(meta.get("round_trip_pct") or 0.0)
        for meta in cost_model.values()
        if meta.get("round_trip_pct") is not None
    ]
    if cost_pcts:
        lo, hi = min(cost_pcts), max(cost_pcts)
        cost_note_zh = (
            f"已按市场真实费率扣费（往返 {lo * 100:.2f}%）"
            if abs(hi - lo) < 1e-9
            else f"已按市场真实费率扣费（各标的往返 {lo * 100:.2f}%–{hi * 100:.2f}%）"
        )
        summary["verdict_plain_zh"] = f"{summary['verdict_plain_zh']}{cost_note_zh}。"
    else:
        cost_note_zh = "未取得成本模型，收益未扣费，仅作方向参考。"

    return {
        "signal_id": signal_id,
        "pattern_keys": list(pattern_keys or ()),
        "direction": direction,
        "rule_label_zh": rule_label_zh,
        "rule_plain_zh": rule_plain_zh,
        "config": config_meta,
        "symbols_requested": len(bars_map),
        "symbols_evaluated": symbols_evaluated,
        "cost_model": {
            "source": "backtest.execution_model.round_trip_cost_ratio",
            "note_zh": cost_note_zh,
            "by_symbol": cost_model,
        },
        **summary,
    }
