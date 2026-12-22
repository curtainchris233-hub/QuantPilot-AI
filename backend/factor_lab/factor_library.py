"""Causal operators, factor definitions and prefix-invariance checks."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from strategy_lab.indicators import causal_atr

# =============================================================================
# 1. Strictly Causal Time-Series (`ts_*`) & Cross-Sectional (`cs_*`) Operators
# =============================================================================


def _to_float_series(s: pd.Series | Sequence[Any], index: Optional[pd.Index] = None) -> pd.Series:
    if isinstance(s, pd.Series):
        return pd.to_numeric(s, errors="coerce").astype(float)
    return pd.Series(pd.to_numeric(list(s), errors="coerce"), index=index, dtype=float)


def ts_delay(s: pd.Series, d: int = 1) -> pd.Series:
    """Strictly causal lag operator (`x[t - d]`), rejecting negative future shifts."""
    lag = max(0, int(d))
    return _to_float_series(s).shift(lag)


def ts_delta(s: pd.Series, d: int = 1) -> pd.Series:
    """Strictly causal difference (`x[t] - x[t - d]`)."""
    lag = max(1, int(d))
    x = _to_float_series(s)
    return x - x.shift(lag)


def ts_mean(s: pd.Series, d: int = 10) -> pd.Series:
    win = max(1, int(d))
    return _to_float_series(s).rolling(window=win, min_periods=win).mean()


def ts_std(s: pd.Series, d: int = 10) -> pd.Series:
    win = max(2, int(d))
    return _to_float_series(s).rolling(window=win, min_periods=win).std(ddof=1)


def ts_min(s: pd.Series, d: int = 10) -> pd.Series:
    win = max(1, int(d))
    return _to_float_series(s).rolling(window=win, min_periods=win).min()


def ts_max(s: pd.Series, d: int = 10) -> pd.Series:
    win = max(1, int(d))
    return _to_float_series(s).rolling(window=win, min_periods=win).max()


def ts_argmax(s: pd.Series, d: int = 10) -> pd.Series:
    """Normalized `[0, 1]` location of maximum within trailing `d` bars (`1.0` = current bar is high)."""
    win = max(2, int(d))
    arr = _to_float_series(s).to_numpy(dtype=np.float64)
    out = np.full(len(arr), np.nan, dtype=np.float64)
    for i in range(win - 1, len(arr)):
        w = arr[i - win + 1 : i + 1]
        if np.isnan(w).any():
            continue
        out[i] = float(np.argmax(w)) / float(win - 1)
    return pd.Series(out, index=s.index, dtype=float)


def ts_argmin(s: pd.Series, d: int = 10) -> pd.Series:
    """Normalized `[0, 1]` location of minimum within trailing `d` bars (`1.0` = current bar is low)."""
    win = max(2, int(d))
    arr = _to_float_series(s).to_numpy(dtype=np.float64)
    out = np.full(len(arr), np.nan, dtype=np.float64)
    for i in range(win - 1, len(arr)):
        w = arr[i - win + 1 : i + 1]
        if np.isnan(w).any():
            continue
        out[i] = float(np.argmin(w)) / float(win - 1)
    return pd.Series(out, index=s.index, dtype=float)


def ts_rank(s: pd.Series, d: int = 10) -> pd.Series:
    """Strictly causal percentile rank `[0, 1]` of `s[t]` inside `s[t - d + 1 : t + 1]` (`0.5` on flat ties)."""
    win = max(2, int(d))
    arr = _to_float_series(s).to_numpy(dtype=np.float64)
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(win - 1, n):
        w = arr[i - win + 1 : i + 1]
        if np.isnan(w).any():
            continue
        last = w[-1]
        if np.nanmax(w) - np.nanmin(w) <= 1e-12:
            out[i] = 0.5
        else:
            less = float(np.sum(w < last))
            eq = float(np.sum(np.isclose(w, last, atol=1e-12)))
            out[i] = (less + 0.5 * max(0.0, eq - 1.0)) / float(win - 1)
    return pd.Series(out, index=s.index, dtype=float)


def ts_corr(x: pd.Series, y: pd.Series, d: int = 10) -> pd.Series:
    """Zero-variance-safe rolling Pearson correlation clipped to `[-1, 1]` (`0.0` when flat)."""
    win = max(3, int(d))
    xs = _to_float_series(x)
    ys = _to_float_series(y)
    std_x = xs.rolling(win, min_periods=win).std(ddof=1)
    std_y = ys.rolling(win, min_periods=win).std(ddof=1)
    cov_xy = xs.rolling(win, min_periods=win).cov(ys)
    denom = std_x * std_y
    raw = np.divide(
        cov_xy.to_numpy(dtype=np.float64),
        denom.to_numpy(dtype=np.float64),
        out=np.zeros(len(xs), dtype=np.float64),
        where=(denom.to_numpy(dtype=np.float64) > 1e-12) & cov_xy.notna().to_numpy(),
    )
    res = pd.Series(np.clip(raw, -1.0, 1.0), index=xs.index, dtype=float)
    res.iloc[: win - 1] = np.nan
    return res


def ts_decay_linear(s: pd.Series, d: int = 10) -> pd.Series:
    """Linearly weighted causal moving average (`weights = 1..d`, sum = `d*(d+1)/2`)."""
    win = max(2, int(d))
    weights = np.arange(1, win + 1, dtype=np.float64)
    weights /= weights.sum()
    arr = _to_float_series(s).to_numpy(dtype=np.float64)
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    for i in range(win - 1, n):
        w = arr[i - win + 1 : i + 1]
        if np.isnan(w).any():
            continue
        out[i] = float(np.dot(w, weights))
    return pd.Series(out, index=s.index, dtype=float)


def ts_zscore(s: pd.Series, d: int = 20, clip: float = 4.0) -> pd.Series:
    """Strictly causal trailing z-score clipped to `[-clip, +clip]` (`0.0` on flat constant series)."""
    win = max(3, int(d))
    xs = _to_float_series(s)
    mu = xs.rolling(win, min_periods=win).mean()
    sd = xs.rolling(win, min_periods=win).std(ddof=1)
    diff = (xs - mu).to_numpy(dtype=np.float64)
    sd_arr = sd.to_numpy(dtype=np.float64)
    z = np.divide(
        diff,
        sd_arr,
        out=np.zeros(len(xs), dtype=np.float64),
        where=(sd_arr > 1e-12) & np.isfinite(diff),
    )
    res = pd.Series(np.clip(z, -abs(clip), abs(clip)), index=xs.index, dtype=float)
    res.iloc[: win - 1] = np.nan
    return res


def cs_rank(panel: pd.DataFrame) -> pd.DataFrame:
    """Point-in-Time cross-sectional percentile rank `[0, 1]` across columns at each row timestamp `t`."""
    if panel.empty:
        return panel.copy()
    valid_counts = panel.notna().sum(axis=1)
    ranked = panel.rank(axis=1, pct=True, method="average")
    ranked = ranked.where(valid_counts >= 2, np.nan)
    return ranked


def cs_zscore(panel: pd.DataFrame, clip: float = 3.5) -> pd.DataFrame:
    """Point-in-Time cross-sectional z-score across columns at each row timestamp `t`."""
    if panel.empty:
        return panel.copy()
    mu = panel.mean(axis=1)
    sd = panel.std(axis=1, ddof=1)
    flat_rows = sd <= 1e-12
    z = panel.sub(mu, axis=0).div(sd.where(~flat_rows, np.nan), axis=0)
    if bool(flat_rows.any()):
        z.loc[flat_rows] = z.loc[flat_rows].where(panel.loc[flat_rows].isna(), 0.0)
    return z.clip(-abs(clip), abs(clip))


# =============================================================================
# 2. Clean-Room Multi-Market Alpha Factor Implementations (12 Core Factors)
# =============================================================================


def _prepare_ohlcv_df(bars_or_df: pd.DataFrame | Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    if isinstance(bars_or_df, pd.DataFrame):
        df = bars_or_df.copy()
    else:
        df = pd.DataFrame([dict(b) for b in bars_or_df])
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)
    else:
        df["volume"] = 0.0
    return df


def _f_tsmom_vol_scaled(df: pd.DataFrame) -> pd.Series:
    close = df["close"]
    ret = close.pct_change()
    log_mom = np.log(close.clip(lower=1e-9)).diff(20)
    vol = ret.rolling(20, min_periods=15).std(ddof=1) * math.sqrt(20.0)
    raw = np.divide(
        log_mom.to_numpy(dtype=np.float64),
        vol.to_numpy(dtype=np.float64),
        out=np.zeros(len(close), dtype=np.float64),
        where=(vol.to_numpy(dtype=np.float64) > 1e-8) & log_mom.notna().to_numpy(),
    )
    out = pd.Series(np.clip(raw, -4.0, 4.0), index=df.index, dtype=float)
    out.iloc[:20] = np.nan
    return out


def _f_alpha006_neg_open_vol_corr(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #6: -1 * correlation(open, volume, 10)
    return -1.0 * ts_corr(df["open"], np.log1p(df["volume"].clip(lower=0.0)), 10)


def _f_alpha012_vol_sign_reversal(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #12: sign(delta(volume, 1)) * (-1 * delta(close, 1) / close[t-1])
    vol_sign = np.sign(ts_delta(df["volume"], 1))
    ret_1 = df["close"].pct_change(1)
    return (vol_sign * (-1.0 * ret_1)).clip(-0.25, 0.25)


def _f_alpha026_high_vol_exhaustion(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #26: -1 * ts_max(correlation(ts_rank(volume, 5), ts_rank(high, 5), 5), 3)
    rv = ts_rank(df["volume"], 5)
    rh = ts_rank(df["high"], 5)
    c = ts_corr(rv, rh, 5)
    return -1.0 * ts_max(c, 3)


def _f_alpha041_vwap_displacement(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #41 normalized by ATR: (sqrt(high * low) - rolling_vwap_5) / atr_14
    hl_geo = np.sqrt((df["high"] * df["low"]).clip(lower=1e-9))
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df["volume"].clip(lower=0.0)
    pv_sum = (tp * vol).rolling(5, min_periods=3).sum()
    v_sum = vol.rolling(5, min_periods=3).sum()
    vwap_5 = pd.Series(
        np.where(v_sum > 0.0, pv_sum / v_sum.replace(0.0, np.nan), tp.rolling(5, min_periods=3).mean()),
        index=df.index,
        dtype=float,
    )
    atr = causal_atr(df, period=14)
    raw = (hl_geo - vwap_5) / atr.replace(0.0, np.nan)
    return raw.clip(-4.0, 4.0)


def _f_alpha054_candle_body_power(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #54 (scale-invariant ratio `(open / close)**5` avoiding overflow)
    low, high, opn, cls = df["low"], df["high"], df["open"], df["close"].clip(lower=1e-9)
    rng = (high - low).clip(lower=1e-6)
    ratio5 = (opn / cls).clip(0.5, 2.0) ** 5
    val = ((cls - low) / rng) * ratio5
    return ts_zscore(val, 15)


def _f_alpha101_intrabar_strength(df: pd.DataFrame) -> pd.Series:
    # Kakushadze (2015) Alpha #101 smoothed over 5 bars: Decay_linear((close - open) / ((high - low) + eps), 5)
    rng = (df["high"] - df["low"]) + 1e-4 * df["close"].clip(lower=1.0)
    body_ratio = (df["close"] - df["open"]) / rng
    return ts_decay_linear(body_ratio, 5)


def _f_amihud_liquidity_quality(df: pd.DataFrame) -> pd.Series:
    # Amihud (2002) illiquidity inverted so higher = deeper liquidity & lower adverse price impact
    ret_abs = df["close"].pct_change().abs()
    dollar_vol = (df["close"] * df["volume"]).clip(lower=0.0)
    illiq = pd.Series(
        np.where(dollar_vol > 0.0, ret_abs / (dollar_vol + 1e-6), np.nan),
        index=df.index,
        dtype=float,
    )
    return -1.0 * ts_zscore(illiq.ffill(), 20)


def _f_vol_squeeze_breakout_score(df: pd.DataFrame) -> pd.Series:
    # Bollinger-to-Keltner compression signed by 10-bar momentum direction
    bb_half = 2.0 * ts_std(df["close"], 20)
    kc_half = 1.5 * causal_atr(df, 20)
    compression = 1.0 - (bb_half / kc_half.replace(0.0, np.nan))
    mom_dir = np.sign(ts_delta(df["close"], 10))
    return (compression * mom_dir).clip(-3.0, 3.0)


def _f_quality_sortino_stability(df: pd.DataFrame) -> pd.Series:
    ret = df["close"].pct_change()
    downside = ret.where(ret < 0.0, 0.0)
    dn_std = np.sqrt((downside ** 2).rolling(40, min_periods=20).mean())
    mu = ret.rolling(40, min_periods=20).mean()
    sortino_local = mu / dn_std.replace(0.0, np.nan)
    return sortino_local.clip(-3.0, 3.0) * math.sqrt(40.0)


def _f_pead_catalyst_drift(df: pd.DataFrame) -> pd.Series:
    """Point-in-Time Post-Earnings / Catalyst Announcement Drift (Bernard & Thomas, 1989).

    Uses explicit PIT `earnings_surprise` column when available, OR detects confirmed
    overnight catalyst gaps (`open / prev_close - 1`) accompanied by `>= 1.6x` 20-day volume
    and strong close retention, decaying causally over 15 bars. Zero pre-event leakage.
    """
    prev_close = df["close"].shift(1)
    gap_ret = df["open"] / prev_close.replace(0.0, np.nan) - 1.0
    rng = (df["high"] - df["low"]).replace(0.0, np.nan)
    close_loc = ((df["close"] - df["low"]) / rng).fillna(0.5)  # 0..1 intrabar close strength
    vol_ma = df["volume"].rolling(20, min_periods=10).mean().shift(1)
    vol_ratio = (df["volume"] / vol_ma.replace(0.0, np.nan)).fillna(1.0)

    if "earnings_surprise" in df.columns:
        pit_surprise = pd.to_numeric(df["earnings_surprise"], errors="coerce").fillna(0.0)
        impulse = pit_surprise.astype(float)
    else:
        pos_event = (gap_ret >= 0.018) & (vol_ratio >= 1.5) & (close_loc >= 0.60)
        neg_event = (gap_ret <= -0.018) & (vol_ratio >= 1.5) & (close_loc <= 0.40)
        impulse = pd.Series(0.0, index=df.index, dtype=float)
        impulse[pos_event] = (gap_ret[pos_event] * np.minimum(vol_ratio[pos_event], 4.0)).clip(0.0, 0.25)
        impulse[neg_event] = (gap_ret[neg_event] * np.minimum(vol_ratio[neg_event], 4.0)).clip(-0.25, 0.0)

    # Causal exponential post-event drift memory (half-life ~ 7 trading days)
    drift = impulse.ewm(halflife=7.0, adjust=False).mean()
    drift.iloc[:20] = np.nan
    return ts_zscore(drift, 30)


def _f_crypto_funding_liquidity_flow(df: pd.DataFrame) -> pd.Series:
    """Spot-First Crypto Funding Contrarian + Taker/CLV Net Liquidity Flow Factor."""
    rng = (df["high"] - df["low"]).replace(0.0, np.nan)
    clv = (((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng).fillna(0.0)
    if "taker_buy_ratio" in df.columns:
        tbr = pd.to_numeric(df["taker_buy_ratio"], errors="coerce").fillna(0.5)
        order_imbalance = (tbr - 0.5) * 2.0
    else:
        order_imbalance = clv

    vol_norm = (df["volume"] / df["volume"].rolling(20, min_periods=10).mean().replace(0.0, np.nan)).fillna(1.0).clip(0.0, 4.0)
    flow_z = ts_zscore(ts_decay_linear(order_imbalance * vol_norm, 6), 24)

    if "funding_rate" in df.columns:
        fr = pd.to_numeric(df["funding_rate"], errors="coerce").fillna(0.0)
        # Crowded positive perpetual funding (> +2 sigma) penalizes long carry; negative funding boosts spot entry
        carry_contrarian = -0.55 * ts_zscore(fr, 24)
        return (0.65 * flow_z + carry_contrarian).clip(-4.0, 4.0)
    return flow_z


FACTOR_CATALOG: Dict[str, Dict[str, Any]] = {
    "alpha_tsmom_vol_scaled": {
        "name_zh": "波动率缩放时序动量 (TSMOM)",
        "category": "MOMENTUM",
        "formula": "log(close/delay(close,20)) / (std(ret,20)*sqrt(20))",
        "economic_rationale": "Moskowitz-Ooi-Pedersen (2012) 时序动量经实现波动率缩放，剔除高波资产杠杆失真。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_tsmom_vol_scaled,
    },
    "alpha_006_neg_open_vol_corr": {
        "name_zh": "Alpha#006 开盘量价背离吸筹",
        "category": "VOLUME_LIQUIDITY",
        "formula": "-1 * ts_corr(open, log1p(volume), 10)",
        "economic_rationale": "Kakushadze (2015) Alpha#6：高开伴随异常放量多为散户追高派发，温和缩量稳步抬升更具持续性。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha006_neg_open_vol_corr,
    },
    "alpha_012_vol_sign_reversal": {
        "name_zh": "Alpha#012 放量恐慌反转补偿",
        "category": "REVERSAL",
        "formula": "sign(delta(volume,1)) * (-ret_1d)",
        "economic_rationale": "Kakushadze (2015) Alpha#12：放量下跌反映短期被动止损盘出清后的流动性溢价反转。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha012_vol_sign_reversal,
    },
    "alpha_026_high_vol_exhaustion": {
        "name_zh": "Alpha#026 量高秩同步衰竭",
        "category": "REVERSAL",
        "formula": "-1 * ts_max(ts_corr(ts_rank(vol,5), ts_rank(high,5), 5), 3)",
        "economic_rationale": "Kakushadze (2015) Alpha#26：短期高点与天量高度同秩往往标志买盘情绪透支见顶。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha026_high_vol_exhaustion,
    },
    "alpha_041_vwap_displacement": {
        "name_zh": "Alpha#041 几何中枢偏离度",
        "category": "REVERSAL",
        "formula": "(sqrt(high * low) - vwap_5) / atr_14",
        "economic_rationale": "Kakushadze (2015) Alpha#41（ATR 无量纲化）：衡量日内高低几何均值相对近 5 日成交均价锚点的偏离。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha041_vwap_displacement,
    },
    "alpha_054_candle_body_power": {
        "name_zh": "Alpha#054 尾盘实体承接力",
        "category": "MICROSTRUCTURE",
        "formula": "zscore(((close-low)/(high-low)) * (open/close)^5, 15)",
        "economic_rationale": "Kakushadze (2015) Alpha#54：捕捉盘中下探后尾盘强力拉回最高价附近的机构承接盘。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha054_candle_body_power,
    },
    "alpha_101_intrabar_strength": {
        "name_zh": "Alpha#101 实体动量线性衰减",
        "category": "MOMENTUM",
        "formula": "ts_decay_linear((close - open) / (high - low + eps), 5)",
        "economic_rationale": "Kakushadze (2015) Alpha#101：剔除隔夜跳空噪音后的纯日内实体多空推进强度。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_alpha101_intrabar_strength,
    },
    "alpha_amihud_liquidity_quality": {
        "name_zh": "Amihud 深度流动性质量因子",
        "category": "VOLUME_LIQUIDITY",
        "formula": "-1 * ts_zscore(|ret| / dollar_volume, 20)",
        "economic_rationale": "Amihud (2002) 非流动性指标取反：规避单位成交额冲击成本飙升的脆弱流动性陷阱。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_amihud_liquidity_quality,
    },
    "alpha_vol_squeeze_ratio": {
        "name_zh": "布林-肯特纳波动率压缩突破",
        "category": "VOLATILITY_QUALITY",
        "formula": "(1 - 2*std(close,20)/(1.5*atr_20)) * sign(delta(close,10))",
        "economic_rationale": "波动率具有显著聚集与均值回归特征，极度缩量蓄势后的顺势扩张赔率最高。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_vol_squeeze_breakout_score,
    },
    "alpha_quality_sortino_stability": {
        "name_zh": "下行半方差稳健收益比 (Sortino Quality)",
        "category": "VOLATILITY_QUALITY",
        "formula": "mean(ret,40) / downside_semistd(ret,40)",
        "economic_rationale": "仅惩罚负向波动率的质量复利因子，保留良性向上突破波动。",
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "fn": _f_quality_sortino_stability,
    },
    "alpha_pead_catalyst_drift": {
        "name_zh": "时点财报/催化剂跳空漂移 (PIT PEAD)",
        "category": "EVENT_CARRY",
        "formula": "ewm_halflife_7(pit_earnings_or_high_vol_gap_hold)",
        "economic_rationale": "Bernard & Thomas (1989) 财报与重大基本面催化剂超预期后的投资者反应不足漂移。",
        "applicable_markets": ["CN", "HK", "US"],
        "fn": _f_pead_catalyst_drift,
    },
    "alpha_crypto_funding_flow": {
        "name_zh": "加密资金费率逆向与净主动流",
        "category": "CRYPTO_ONCHAIN",
        "formula": "0.65 * zscore(decay(clv_or_taker_flow * rel_vol, 6), 24) - 0.55 * zscore(funding_rate, 24)",
        "economic_rationale": "结合现货主动买盘吸收流与永续合约极端资金费率拥挤度逆向过滤（零杠杆现货优先）。",
        "applicable_markets": ["CRYPTO"],
        "fn": _f_crypto_funding_liquidity_flow,
    },
}


def list_factor_catalog() -> List[Dict[str, Any]]:
    """Return serializable metadata for all registered clean-room causal factors."""
    return [
        {
            "factor_id": fid,
            "name_zh": meta["name_zh"],
            "category": meta["category"],
            "formula": meta["formula"],
            "economic_rationale": meta["economic_rationale"],
            "applicable_markets": list(meta["applicable_markets"]),
        }
        for fid, meta in FACTOR_CATALOG.items()
    ]


def compute_factor_frame(
    bars_or_df: pd.DataFrame | Sequence[Mapping[str, Any]],
    factor_ids: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Compute selected (or all) causal factors as columns aligned to `bars_or_df`."""
    df = _prepare_ohlcv_df(bars_or_df)
    selected = list(factor_ids) if factor_ids else list(FACTOR_CATALOG.keys())
    out = pd.DataFrame(index=df.index)
    for fid in selected:
        meta = FACTOR_CATALOG.get(fid)
        if meta is None:
            raise KeyError(f"Unknown factor_id: {fid}")
        fn: Callable[[pd.DataFrame], pd.Series] = meta["fn"]
        s = fn(df)
        out[fid] = pd.to_numeric(s, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return out


def audit_factor_causality(
    bars: Sequence[Mapping[str, Any]],
    *,
    factor_ids: Optional[Sequence[str]] = None,
    sample_points: int = 5,
    tol: float = 1e-9,
) -> Dict[str, Any]:
    """Prefix-truncation invariance proof: factor value at `t` on `bars[:t+1]` MUST equal full-sample `t`."""
    clean_bars = [dict(b) for b in bars]
    n = len(clean_bars)
    if n < 65:
        return {"passed": False, "leaking_factors": [], "reason_zh": "K 线不足 65 根，无法执行因子前缀截断检验。"}

    full_f = compute_factor_frame(clean_bars, factor_ids=factor_ids)
    cutoffs = np.linspace(max(45, n // 3), n - 2, num=max(2, sample_points), dtype=int)
    leaks: List[Dict[str, Any]] = []

    for cut in cutoffs:
        sub_f = compute_factor_frame(clean_bars[: cut + 1], factor_ids=factor_ids)
        row_full = full_f.iloc[cut]
        row_sub = sub_f.iloc[-1]
        for col in full_f.columns:
            vf = row_full[col]
            vs = row_sub[col]
            if pd.isna(vf) and pd.isna(vs):
                continue
            if pd.isna(vf) != pd.isna(vs) or abs(float(vf) - float(vs)) > tol:
                leaks.append({"factor_id": col, "cutoff_idx": int(cut), "full_val": vf, "prefix_val": vs})

    passed = len(leaks) == 0
    return {
        "passed": passed,
        "checked_factors_count": len(full_f.columns),
        "sampled_cutoffs": [int(x) for x in cutoffs],
        "leaks_count": len(leaks),
        "leaks_detail": leaks[:10],
        "reason_zh": (
            f"全部 {len(full_f.columns)} 个因子通过 {len(cutoffs)} 处随机截断时点前视不变性校验（误差 ≤ {tol:g}）。"
            if passed
            else f"检测到 {len(leaks)} 处因子未来数据泄漏！"
        ),
    }
