"""Single-symbol next-open factor evaluation and information coefficients."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from backtest.metrics import _hac_newey_west_tstat
from data_gateway.closed_bars import select_closed_bars
from strategy_lab.indicators import normalize_market_code, periods_per_year_for

from .factor_library import _prepare_ohlcv_df, FACTOR_CATALOG, compute_factor_frame, audit_factor_causality

# =============================================================================
# 3. Executable `NEXT_OPEN` IC / RankIC / ICIR & Cost-Adjusted Spread Evaluator
# =============================================================================


def _compute_forward_next_open_returns(df: pd.DataFrame, horizon: int) -> pd.Series:
    """Signal observed at bar `t` close enters at `open[t+1]` and exits at `open[t+1+horizon]`."""
    h = max(1, int(horizon))
    entry_open = df["open"].shift(-1)
    exit_open = df["open"].shift(-(1 + h))
    return (exit_open / entry_open.replace(0.0, np.nan)) - 1.0


PANEL_LIMITS = [
    "按当前股票池回看历史，未还原各期成分，存在幸存者偏差。",
    "相关性仅用于探索，未校正同时检验多个因子的影响。",
]


def evaluate_factor_ic_suite(
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    *,
    horizon: int = 5,
    cost_bps: float = 10.0,
    factor_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Evaluate all causal factors on `symbol` using executable `NEXT_OPEN` forward returns."""
    # S2-C: 统一走闭合 K 线契约（不再有“无标记就丢最后一根”的旧兜底）。
    clean_bars = select_closed_bars(
        [dict(b) for b in bars if isinstance(b, Mapping)],
        symbol=symbol,
        interval="1d",
    )

    mkt = normalize_market_code(symbol)
    ppy = periods_per_year_for(mkt, "1d")
    df = _prepare_ohlcv_df(clean_bars)
    n = len(df)
    if n < 80:
        return {
            "success": False,
            "symbol": symbol,
            "market": mkt,
            "reason": f"闭合 K 线样本不足（{n} < 80），无法执行稳健因子 IC 检验。",
            "factors": [],
        }

    f_frame = compute_factor_frame(df, factor_ids=factor_ids)
    fwd_ret = _compute_forward_next_open_returns(df, horizon=horizon)
    fwd_1 = _compute_forward_next_open_returns(df, horizon=1)
    causality = audit_factor_causality(clean_bars[: min(n, 220)], factor_ids=list(f_frame.columns), sample_points=4)

    from scipy import stats as sp_stats

    rows: List[Dict[str, Any]] = []
    cost_rate = max(0.0, float(cost_bps)) / 10_000.0

    for fid in f_frame.columns:
        meta = FACTOR_CATALOG[fid]
        applicable = mkt in meta["applicable_markets"]
        s = f_frame[fid]
        valid = pd.DataFrame({"f": s, "r": fwd_ret, "r1": fwd_1}).dropna(subset=["f", "r"])
        obs = len(valid)
        if obs < 35 or float(valid["f"].std(ddof=1) or 0.0) <= 1e-12:
            rows.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "category": meta["category"],
                    "formula": meta["formula"],
                    "applicable_to_market": applicable,
                    "observations": obs,
                    "ic": None,
                    "rank_ic": None,
                    "icir": None,
                    "hac_t_stat": None,
                    "p_value": None,
                    "top_bottom_net_ann_pct": None,
                    "turnover_autocorr": None,
                    "verdict": "INSUFFICIENT_SAMPLE" if applicable else "NOT_APPLICABLE",
                }
            )
            continue

        ic_val, _ = sp_stats.pearsonr(valid["f"].to_numpy(), valid["r"].to_numpy())
        ric_val, _ = sp_stats.spearmanr(valid["f"].to_numpy(), valid["r"].to_numpy())

        # Rolling 20-observation non-overlapping / stepped block RankIC for honest ICIR
        win_ic = 25
        block_rics: List[float] = []
        f_arr = valid["f"].to_numpy(dtype=np.float64)
        r_arr = valid["r"].to_numpy(dtype=np.float64)
        step = max(5, horizon)
        for start in range(0, obs - win_ic + 1, step):
            sub_f = f_arr[start : start + win_ic]
            sub_r = r_arr[start : start + win_ic]
            if np.std(sub_f) > 1e-12 and np.std(sub_r) > 1e-12:
                rc, _ = sp_stats.spearmanr(sub_f, sub_r)
                if math.isfinite(rc):
                    block_rics.append(float(rc))

        icir = None
        if len(block_rics) >= 4 and np.std(block_rics, ddof=1) > 1e-9:
            icir = round(float(np.mean(block_rics) / np.std(block_rics, ddof=1)), 3)

        # Causal 1-bar rebalanced long-top-quantile / short-bottom-quantile spread net of turnover cost
        q_hi = s.expanding(min_periods=30).quantile(0.75)
        q_lo = s.expanding(min_periods=30).quantile(0.25)
        pos = pd.Series(0.0, index=df.index, dtype=float)
        pos[s >= q_hi] = 1.0
        pos[s <= q_lo] = -1.0
        ls_df = pd.DataFrame({"pos": pos, "r1": fwd_1}).dropna()
        turnover = ls_df["pos"].diff().abs().fillna(ls_df["pos"].abs())
        net_bar_ret = ls_df["pos"] * ls_df["r1"] - turnover * cost_rate
        t_stat, p_val = _hac_newey_west_tstat(net_bar_ret.to_numpy(dtype=np.float64))
        ann_spread_pct = round(float(net_bar_ret.mean() * ppy * 100.0), 2) if len(net_bar_ret) >= 30 else None

        ac1 = s.dropna().autocorr(lag=1)
        ac1_clean = round(float(ac1), 3) if ac1 is not None and math.isfinite(float(ac1)) else None

        abs_ric = abs(float(ric_val)) if math.isfinite(ric_val) else 0.0
        if not applicable:
            verdict = "NOT_APPLICABLE"
        elif ric_val >= 0.03 and (ann_spread_pct or 0.0) > 0.0:
            verdict = "EFFECTIVE"
        elif ric_val <= -0.04:
            verdict = "INVERTED"
        elif abs_ric >= 0.015:
            verdict = "WEAK"
        else:
            verdict = "NOISE"

        rows.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "category": meta["category"],
                "formula": meta["formula"],
                "economic_rationale": meta["economic_rationale"],
                "applicable_to_market": applicable,
                "observations": obs,
                "ic": round(float(ic_val), 4) if math.isfinite(ic_val) else None,
                "rank_ic": round(float(ric_val), 4) if math.isfinite(ric_val) else None,
                "icir": icir,
                "hac_t_stat": t_stat,
                "p_value": p_val,
                "top_bottom_net_ann_pct": ann_spread_pct,
                "turnover_autocorr": ac1_clean,
                "verdict": verdict,
            }
        )

    # Bonferroni across all applicable hypotheses, including those lacking enough observations.
    tests = sum(1 for row in rows if row["applicable_to_market"])
    for row in rows:
        p = row.get("p_value")
        row["spread_p_bonferroni"] = (
            min(1.0, float(p) * tests) if row["applicable_to_market"] and p is not None and math.isfinite(p) else None
        )
    rows.sort(
        key=lambda r: (
            1 if r["applicable_to_market"] else 0,
            abs(r["rank_ic"]) if r.get("rank_ic") is not None else -1.0,
        ),
        reverse=True,
    )
    return {
        "success": True,
        "symbol": symbol,
        "market": mkt,
        "bars_evaluated": n,
        "horizon_bars": horizon,
        "cost_bps": cost_bps,
        "research_only": True,
        "disclosures_zh": [
            "多空差值仅扣换手成本，不含借券、融资或召回影响，不能视为可交易净收益。",
            "筛选仅供探索，多重检验校正只针对多空差值，不适用于相关性。",
        ],
        "causality_audit": causality,
        "effective_count": sum(1 for r in rows if r["verdict"] == "EFFECTIVE"),
        "factors": rows,
    }
