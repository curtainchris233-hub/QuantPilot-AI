"""Isolated market intelligence research candidates and prefix checks."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from .factor_library import _to_float_series, ts_delay, ts_decay_linear, _prepare_ohlcv_df

# =============================================================================
# 6. Market Intelligence Candidate Factors (`v4.6.0` · I16 · RESEARCH_CANDIDATE)
# Strictly isolated from `FACTOR_CATALOG` and formal `measured_v2` scoring weights!
# Every candidate MUST still pass the 12-stage verifier & zero-lookahead tests before promotion.
# =============================================================================


def _f_intel_rvol_shock(df: pd.DataFrame) -> pd.Series:
    """Strictly causal log relative-volume directional shock (`log(vol / median(vol, 20)) * sign(ret)`)."""
    vol = _to_float_series(df["volume"]).clip(lower=0.0)
    ret = _to_float_series(df["close"]).pct_change()
    med_vol = vol.rolling(window=20, min_periods=10).median().shift(1)
    ratio = (vol / med_vol.replace(0.0, np.nan)).clip(lower=0.05, upper=20.0)
    shock = np.log(ratio) * np.sign(ret.fillna(0.0))
    return shock.clip(-3.5, 3.5)


def _f_intel_abn_move_z(df: pd.DataFrame) -> pd.Series:
    """Strictly causal robust MAD abnormal-return z-score clipped to `[-4, 4]`."""
    ret = _to_float_series(df["close"]).pct_change()
    arr = ret.to_numpy(dtype=np.float64)
    out = np.full(len(arr), np.nan, dtype=np.float64)
    for i in range(20, len(arr)):
        hist = arr[i - 20 : i]
        cur = arr[i]
        if np.isnan(cur) or np.isnan(hist).sum() > 5:
            continue
        valid = hist[~np.isnan(hist)]
        if len(valid) < 10:
            continue
        med = float(np.median(valid))
        mad = float(np.median(np.abs(valid - med)))
        sigma = max(1.4826 * mad, 0.0025)
        out[i] = max(-4.0, min(4.0, (cur - med) / sigma))
    return pd.Series(out, index=df.index, dtype=float)


def _f_intel_gap_hold_momentum(df: pd.DataFrame) -> pd.Series:
    """Strictly causal overnight gap held through the session close (`gap * close_location_value`)."""
    prev_c = ts_delay(df["close"], 1)
    gap = (_to_float_series(df["open"]) / prev_c.replace(0.0, np.nan) - 1.0).clip(-0.25, 0.25)
    rng = (_to_float_series(df["high"]) - _to_float_series(df["low"])).replace(0.0, np.nan)
    clv = ((_to_float_series(df["close"]) - _to_float_series(df["low"])) / rng).clip(0.0, 1.0)
    raw = gap * (2.0 * clv - 1.0)
    return ts_decay_linear(raw.fillna(0.0), 5)


INTELLIGENCE_CANDIDATE_FACTORS: Dict[str, Dict[str, Any]] = {
    "intel_rvol_shock": {
        "name_zh": "放量方向冲击（情报候选因子）",
        "lifecycle_stage": "RESEARCH_CANDIDATE",
        "category": "MARKET_INTELLIGENCE",
        "formula": "log(vol / delay(median(vol, 20), 1)) * sign(ret_1d)",
        "economic_rationale": "衡量相对近 20 日正常成交量中位数的突然放量及其价格推进方向，严格滞后计算无未来函数。",
        "plain_explanation_zh": "观察一只股票突然放量时是放量上涨还是放量下跌，目前仅用于研究回测，未改动正式评分权重。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_intel_rvol_shock,
    },
    "intel_abn_move_z": {
        "name_zh": "稳健异常涨跌偏离度（情报候选因子）",
        "lifecycle_stage": "RESEARCH_CANDIDATE",
        "category": "MARKET_INTELLIGENCE",
        "formula": "(ret_1d - median(ret, 20)) / (1.4826 * MAD(ret, 20))",
        "economic_rationale": "采用抗极端值干扰的中位数与绝对中位差（MAD）衡量单日超常波动，严格仅使用历史窗口。",
        "plain_explanation_zh": "衡量今天涨跌幅相对于它平时性格有多异常，目前处于研究候选阶段，不绕过 12 阶验真闸门。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_intel_abn_move_z,
    },
    "intel_gap_hold_momentum": {
        "name_zh": "跳空承接延续度（情报候选因子）",
        "lifecycle_stage": "RESEARCH_CANDIDATE",
        "category": "MARKET_INTELLIGENCE",
        "formula": "ts_decay_linear(overnight_gap * (2 * CLV - 1), 5)",
        "economic_rationale": "区分「高开高走站稳」与「高开低走诱多」的隔夜事件消化质量，严格使用当日收盘前已知信息。",
        "plain_explanation_zh": "看财报或消息引发开盘跳空后，收盘到底守住了涨幅还是冲高回落，仅作研究候选测试。",
        "applicable_markets": ["CN", "HK", "US"],
        "fn": _f_intel_gap_hold_momentum,
    },
}


def list_intelligence_candidate_factors() -> List[Dict[str, Any]]:
    """Return serializable metadata for isolated market-intelligence RESEARCH_CANDIDATE factors (`I16`)."""
    return [
        {
            "factor_id": fid,
            "name_zh": meta["name_zh"],
            "lifecycle_stage": meta["lifecycle_stage"],
            "category": meta["category"],
            "formula": meta["formula"],
            "economic_rationale": meta["economic_rationale"],
            "plain_explanation_zh": meta["plain_explanation_zh"],
            "applicable_markets": list(meta["applicable_markets"]),
            "mutates_formal_scoring": False,
        }
        for fid, meta in INTELLIGENCE_CANDIDATE_FACTORS.items()
    ]


def compute_intelligence_candidate_frame(
    bars_or_df: pd.DataFrame | Sequence[Mapping[str, Any]],
    factor_ids: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Compute strictly causal intelligence candidate factors (`RESEARCH_CANDIDATE`)."""
    df = _prepare_ohlcv_df(bars_or_df)
    selected = list(factor_ids) if factor_ids else list(INTELLIGENCE_CANDIDATE_FACTORS.keys())
    out = pd.DataFrame(index=df.index)
    for fid in selected:
        meta = INTELLIGENCE_CANDIDATE_FACTORS.get(fid)
        if meta is None:
            raise KeyError(f"Unknown intelligence candidate factor_id: {fid}")
        s = meta["fn"](df)
        out[fid] = pd.to_numeric(s, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return out


def verify_intelligence_candidates_zero_leakage(
    bars_or_df: pd.DataFrame | Sequence[Mapping[str, Any]],
    cutoff_index: int = -10,
) -> Dict[str, Any]:
    """Prefix-truncation zero-lookahead check proving future bars cannot alter past candidate factor values (`A74`)."""
    df = _prepare_ohlcv_df(bars_or_df)
    n = len(df)
    cut = n + cutoff_index if cutoff_index < 0 else cutoff_index
    cut = max(25, min(n - 1, cut))
    full_f = compute_intelligence_candidate_frame(df).iloc[:cut]
    trunc_f = compute_intelligence_candidate_frame(df.iloc[:cut])

    leaks: Dict[str, float] = {}
    for col in full_f.columns:
        a = full_f[col].to_numpy(dtype=np.float64)
        b = trunc_f[col].to_numpy(dtype=np.float64)
        both = ~np.isnan(a) & ~np.isnan(b)
        max_diff = float(np.max(np.abs(a[both] - b[both]))) if both.any() else 0.0
        if max_diff > 1e-12:
            leaks[col] = max_diff
    return {
        "passed": len(leaks) == 0,
        "checked_factors": list(full_f.columns),
        "cutoff_bars": cut,
        "leaks": leaks,
    }
