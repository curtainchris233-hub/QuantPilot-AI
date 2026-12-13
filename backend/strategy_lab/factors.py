"""Unified Causal Factor Engine & Point-in-Time (PIT) Operator Library (`v4.2.0` · Milestone M2).

100% MIT Clean-Room implementation synthesizing:
1. Qlib-style strictly causal time-series (`ts_*`) and cross-sectional (`cs_*`) PIT operators.
2. Public academic formulas from Kakushadze (2015, arXiv:1601.00991, *101 Formulaic Alphas*),
   Moskowitz, Ooi & Pedersen (2012, *Time Series Momentum*), Amihud (2002, *Illiquidity*),
   and Bernard & Thomas (1989, *Post-Earnings-Announcement Drift*).
3. Honest out-of-sample factor evaluation using executable `NEXT_OPEN` forward returns
   (`open[t + 1 + h] / open[t + 1] - 1`), Pearson `IC`, Spearman `RankIC`, `ICIR`,
   Newey-West HAC `t-stat`, cost-adjusted Top-Bottom quantile spread, turnover decay,
   and automated prefix-truncation `0`-leakage verification.

Zero code copied from unlicensed repositories (`yli188/WorldQuant_alpha101_code`) or copyleft packages.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    import polars as pl

from backtest.metrics import _hac_newey_west_tstat
from data_gateway.closed_bars import select_closed_bars
from strategy_lab.indicators import causal_atr, normalize_market_code, periods_per_year_for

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


def _evaluate_cross_sectional_panel_factors_pandas(
    symbol_bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    horizon: int = 5,
    factor_ids: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Reference Pandas/SciPy cross-sectional RankIC & ICIR baseline preserved for parity & fallback."""
    if len(symbol_bars_map) < 3:
        return {
            "success": False,
            "reason": "截面因子检验至少需要 3 个及以上同市场/跨资产标的序列。",
            "factors": [],
        }

    fwd_panels: Dict[str, pd.Series] = {}
    fac_Frames: Dict[str, pd.DataFrame] = {}

    for sym, raw_bars in symbol_bars_map.items():
        if not raw_bars or len(raw_bars) < 60:
            continue
        df = _prepare_ohlcv_df(raw_bars)
        dates = pd.Index([str(b.get("date") or b.get("label") or "")[:10] for b in raw_bars], name="date")
        df.index = dates
        df = df[~df.index.duplicated(keep="last")]
        fac_Frames[sym] = compute_factor_frame(df, factor_ids=factor_ids)
        fwd_panels[sym] = _compute_forward_next_open_returns(df, horizon=horizon)

    if len(fac_Frames) < 3:
        return {"success": False, "reason": "有效历史 K 线 ≥ 60 根的标的数量不足 3 个。", "factors": []}

    ret_wide = pd.DataFrame(fwd_panels).sort_index()
    selected = list(factor_ids) if factor_ids else list(FACTOR_CATALOG.keys())
    from scipy import stats as sp_stats

    results: List[Dict[str, Any]] = []

    for fid in selected:
        fac_wide = pd.DataFrame({sym: fac_Frames[sym][fid] for sym in fac_Frames}).reindex(ret_wide.index)
        fac_ranked = cs_rank(fac_wide)
        daily_rics: List[float] = []
        for dt in ret_wide.index:
            f_row = fac_ranked.loc[dt]
            r_row = ret_wide.loc[dt]
            mask = f_row.notna() & r_row.notna()
            if int(mask.sum()) < 3:
                continue
            fv = f_row[mask].to_numpy(dtype=np.float64)
            rv = r_row[mask].to_numpy(dtype=np.float64)
            if np.std(fv) <= 1e-12 or np.std(rv) <= 1e-12:
                continue
            rc, _ = sp_stats.spearmanr(fv, rv)
            if math.isfinite(rc):
                daily_rics.append(float(rc))

        meta = FACTOR_CATALOG[fid]
        if len(daily_rics) < 15:
            results.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "category": meta["category"],
                    "cs_days": len(daily_rics),
                    "mean_cs_rank_ic": None,
                    "cs_icir": None,
                }
            )
            continue
        arr_ic = np.asarray(daily_rics, dtype=np.float64)
        mean_ic = float(np.mean(arr_ic))
        sd_ic = float(np.std(arr_ic, ddof=1))
        icir = (mean_ic / sd_ic) * math.sqrt(252.0 / max(1, horizon)) if sd_ic > 1e-9 else None
        results.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "category": meta["category"],
                "cs_days": len(daily_rics),
                "mean_cs_rank_ic": round(mean_ic, 4),
                "cs_icir": round(icir, 3) if icir is not None else None,
                "positive_ic_days_pct": round(float(np.mean(arr_ic > 0.0) * 100.0), 1),
            }
        )

    results.sort(key=lambda r: abs(r["mean_cs_rank_ic"]) if r.get("mean_cs_rank_ic") is not None else -1.0, reverse=True)
    return {
        "success": True,
        "engine": "pandas",
        "research_only": True,
        "disclosures_zh": PANEL_LIMITS,
        "symbols": list(fac_Frames.keys()),
        "symbols_count": len(fac_Frames),
        "horizon_bars": horizon,
        "factors": results,
    }


def _pl_clean_float(expr: pl.Expr) -> pl.Expr:
    import polars as pl

    cleaned = expr.cast(pl.Float64, strict=False).fill_nan(None)
    return pl.when(cleaned.is_infinite()).then(None).otherwise(cleaned)


def _pl_ts_corr(x_expr: pl.Expr, y_expr: pl.Expr, d: int) -> pl.Expr:
    import polars as pl

    win = max(3, int(d))
    x = _pl_clean_float(x_expr)
    y = _pl_clean_float(y_expr)
    x_span = x.rolling_max(window_size=win, min_samples=win).over("symbol") - x.rolling_min(window_size=win, min_samples=win).over("symbol")
    y_span = y.rolling_max(window_size=win, min_samples=win).over("symbol") - y.rolling_min(window_size=win, min_samples=win).over("symbol")
    std_x = x.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    std_y = y.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    cov_xy = pl.rolling_cov(x, y, window_size=win, min_samples=win, ddof=1).over("symbol")
    denom = std_x * std_y
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((x_span > 1e-12) & (y_span > 1e-12) & (denom > 1e-12) & cov_xy.is_not_null() & cov_xy.is_finite())
        .then((cov_xy / denom).clip(-1.0, 1.0))
        .otherwise(0.0)
    )


def _pl_ts_zscore(s_expr: pl.Expr, d: int = 20, clip: float = 4.0) -> pl.Expr:
    import polars as pl

    win = max(3, int(d))
    c_lim = abs(float(clip))
    x = _pl_clean_float(s_expr)
    x_span = x.rolling_max(window_size=win, min_samples=win).over("symbol") - x.rolling_min(window_size=win, min_samples=win).over("symbol")
    mu = x.rolling_mean(window_size=win, min_samples=win).over("symbol")
    sd = x.rolling_std(window_size=win, min_samples=win, ddof=1).over("symbol")
    diff = x - mu
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((x_span > 1e-12) & (sd > 1e-12) & diff.is_not_null() & diff.is_finite())
        .then((diff / sd).clip(-c_lim, c_lim))
        .otherwise(0.0)
    )


def _pl_ts_decay_linear(s_expr: pl.Expr, d: int = 5) -> pl.Expr:
    import polars as pl

    win = max(2, int(d))
    x = _pl_clean_float(s_expr)
    denom = float(win * (win + 1)) / 2.0
    lags = [x.shift(win - 1 - k).over("symbol") for k in range(win)]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    weighted = pl.sum_horizontal([lags[k] * float(k + 1) for k in range(win)]) / denom
    return pl.when(any_null).then(None).otherwise(weighted)


def _pl_ts_rank(s_expr: pl.Expr, d: int = 5) -> pl.Expr:
    import polars as pl

    win = max(2, int(d))
    x = _pl_clean_float(s_expr)
    lags = [x.shift(win - 1 - k).over("symbol") for k in range(win)]
    last = lags[-1]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    w_max = pl.max_horizontal(lags)
    w_min = pl.min_horizontal(lags)
    tol = 1e-12 + 1e-5 * last.abs()
    less = pl.sum_horizontal([(lg < last).cast(pl.Float64) for lg in lags])
    eq = pl.sum_horizontal([((lg - last).abs() <= tol).cast(pl.Float64) for lg in lags])
    rank_val = (less + 0.5 * pl.max_horizontal(pl.lit(0.0), eq - 1.0)) / float(win - 1)
    return (
        pl.when(any_null)
        .then(None)
        .when((w_max - w_min) <= 1e-12)
        .then(0.5)
        .otherwise(rank_val)
    )


def _pl_causal_atr(period: int = 14) -> pl.Expr:
    """Wilder ATR built from `_tr`, seeded by the SMA of the first `period` values.

    TA-Lib / TradingView rma semantics, matching quant_core.indicators.atr exactly:
    the first output is the arithmetic mean of the first window, then
    y_t = (y_(t-1) * (n-1) + x_t) / n. The plain `ewm_mean(alpha=1/n)` that was
    used before starts from the first observation and never converges back,
    which is why the polars and pandas factor panels disagreed.
    """
    p = max(2, int(period or 14))
    import polars as pl

    idx = pl.col("row_nr")
    seeded = (
        pl.when(idx == p - 1)
        .then(pl.col("_tr").rolling_mean(window_size=p, min_samples=p).over("symbol"))
        .when(idx > p - 1)
        .then(pl.col("_tr"))
        .otherwise(None)
    )
    return seeded.ewm_mean(
        alpha=1.0 / float(p), adjust=False, min_samples=1, ignore_nulls=True
    ).over("symbol")


def _pl_exact_lag_zscore(col_name: str, d: int = 30, clip: float = 4.0) -> pl.Expr:
    """Exact two-pass centered sample zscore over `d` lags using single-depth .over('symbol')."""
    import polars as pl

    win = max(3, int(d))
    c_lim = abs(float(clip))
    lags = [pl.col(col_name).shift(k).over("symbol") for k in range(win)]
    any_null = pl.any_horizontal([lg.is_null() for lg in lags])
    mu = pl.sum_horizontal(lags) / float(win)
    ss = pl.sum_horizontal([(lg - mu) * (lg - mu) for lg in lags])
    sd = (ss / float(win - 1)).sqrt()
    diff = pl.col(col_name) - mu
    return (
        pl.when(pl.col("row_nr") < (win - 1))
        .then(None)
        .when((~any_null) & (sd > 1e-12) & diff.is_not_null() & diff.is_finite())
        .then((diff / sd).clip(-c_lim, c_lim))
        .otherwise(0.0)
    )


def _attach_polars_factors_staged(
    lf: pl.LazyFrame,
    selected: Sequence[str],
    horizon: int,
) -> pl.LazyFrame:
    """Attach forward return and selected causal factors using flat non-nested .over('symbol') stages."""
    import polars as pl

    sel = set(selected)
    h = max(1, int(horizon))

    # Stage 1: single-depth lags, returns, true ranges, ts_rank(5), volume MAs
    s1: List[pl.Expr] = [
        _pl_clean_float(
            pl.when(
                pl.col("open").shift(-1).over("symbol").is_not_null()
                & (pl.col("open").shift(-1).over("symbol") != 0.0)
                & pl.col("open").shift(-(1 + h)).over("symbol").is_not_null()
            )
            .then(
                pl.col("open").shift(-(1 + h)).over("symbol")
                / pl.col("open").shift(-1).over("symbol")
                - 1.0
            )
            .otherwise(None)
        ).alias("fwd_ret"),
        _pl_clean_float(pl.col("close") / pl.col("close").shift(1).over("symbol") - 1.0).alias("_ret1"),
    ]

    if "alpha_tsmom_vol_scaled" in sel:
        close_c = pl.col("close").clip(lower_bound=1e-9)
        s1.append(
            _pl_clean_float(close_c.log() - close_c.log().shift(20).over("symbol")).alias("_tsmom_lm20")
        )
    if "alpha_006_neg_open_vol_corr" in sel:
        lv = pl.col("volume").clip(lower_bound=0.0).log1p()
        s1.append(_pl_clean_float(-1.0 * _pl_ts_corr(pl.col("open"), lv, 10)).alias("alpha_006_neg_open_vol_corr"))
    if "alpha_012_vol_sign_reversal" in sel:
        dv = pl.col("volume") - pl.col("volume").shift(1).over("symbol")
        vol_sign = pl.when(dv.is_null()).then(None).when(dv > 0.0).then(1.0).when(dv < 0.0).then(-1.0).otherwise(0.0)
        s1.append(vol_sign.alias("_a012_vsign"))
    if "alpha_026_high_vol_exhaustion" in sel:
        s1.append(_pl_ts_rank(pl.col("volume"), 5).alias("_a026_rv"))
        s1.append(_pl_ts_rank(pl.col("high"), 5).alias("_a026_rh"))
    if "alpha_041_vwap_displacement" in sel or "alpha_vol_squeeze_ratio" in sel:
        prev_c = pl.col("close").shift(1).over("symbol")
        s1.append(
            pl.max_horizontal(
                (pl.col("high") - pl.col("low")).abs(),
                (pl.col("high") - prev_c).abs(),
                (pl.col("low") - prev_c).abs(),
            ).alias("_tr")
        )
    if "alpha_054_candle_body_power" in sel:
        cls_c = pl.col("close").clip(lower_bound=1e-9)
        rng = (pl.col("high") - pl.col("low")).clip(lower_bound=1e-6)
        val54 = ((cls_c - pl.col("low")) / rng) * (pl.col("open") / cls_c).clip(0.5, 2.0).pow(5.0)
        s1.append(_pl_clean_float(_pl_ts_zscore(val54, 15, 4.0)).alias("alpha_054_candle_body_power"))
    if "alpha_101_intrabar_strength" in sel:
        rng101 = (pl.col("high") - pl.col("low")) + 1e-4 * pl.col("close").clip(lower_bound=1.0)
        s1.append(_pl_clean_float(_pl_ts_decay_linear((pl.col("close") - pl.col("open")) / rng101, 5)).alias("alpha_101_intrabar_strength"))
    if "alpha_vol_squeeze_ratio" in sel:
        s1.append(pl.col("close").rolling_std(window_size=20, min_samples=20, ddof=1).over("symbol").alias("_sq_std20"))
        dc10 = pl.col("close") - pl.col("close").shift(10).over("symbol")
        s1.append(
            pl.when(dc10.is_null()).then(None).when(dc10 > 0.0).then(1.0).when(dc10 < 0.0).then(-1.0).otherwise(0.0).alias("_sq_mdir")
        )
    if "alpha_pead_catalyst_drift" in sel:
        prev_c = pl.col("close").shift(1).over("symbol")
        s1.append(
            pl.when(prev_c.is_not_null() & (prev_c != 0.0)).then(pl.col("open") / prev_c - 1.0).otherwise(None).alias("_pead_gap")
        )
        s1.append(pl.col("volume").rolling_mean(window_size=20, min_samples=10).over("symbol").alias("_pead_vma0"))
    if "alpha_crypto_funding_flow" in sel:
        s1.append(pl.col("volume").rolling_mean(window_size=20, min_samples=10).over("symbol").alias("_cf_vma20"))
        s1.append(_pl_ts_zscore(pl.col("funding_rate").fill_null(0.0), 24, 4.0).alias("_cf_fr_z"))

    lf = lf.with_columns(s1)

    # Stage 2: rolling stats on _ret1, _tr EWM, _a026 corr, amihud ffill, pead shift(1), crypto decay_linear
    s2: List[pl.Expr] = []
    if "alpha_tsmom_vol_scaled" in sel:
        vol20 = pl.col("_ret1").rolling_std(window_size=20, min_samples=15, ddof=1).over("symbol") * math.sqrt(20.0)
        s2.append(
            _pl_clean_float(
                pl.when(pl.col("row_nr") < 20)
                .then(None)
                .when((vol20 > 1e-8) & pl.col("_tsmom_lm20").is_not_null())
                .then((pl.col("_tsmom_lm20") / vol20).clip(-4.0, 4.0))
                .otherwise(0.0)
            ).alias("alpha_tsmom_vol_scaled")
        )
    if "alpha_012_vol_sign_reversal" in sel:
        s2.append(_pl_clean_float((pl.col("_a012_vsign") * (-1.0 * pl.col("_ret1"))).clip(-0.25, 0.25)).alias("alpha_012_vol_sign_reversal"))
    if "alpha_026_high_vol_exhaustion" in sel:
        x_lags = [pl.col("_a026_rv").shift(4 - k).over("symbol") for k in range(5)]
        y_lags = [pl.col("_a026_rh").shift(4 - k).over("symbol") for k in range(5)]
        any_xy_null = pl.any_horizontal([*[lg.is_null() for lg in x_lags], *[lg.is_null() for lg in y_lags]])
        mx = pl.sum_horizontal(x_lags) / 5.0
        my = pl.sum_horizontal(y_lags) / 5.0
        sx = (pl.sum_horizontal([(lg - mx) * (lg - mx) for lg in x_lags]) / 4.0).sqrt()
        sy = (pl.sum_horizontal([(lg - my) * (lg - my) for lg in y_lags]) / 4.0).sqrt()
        cxy = pl.sum_horizontal([(x_lags[k] - mx) * (y_lags[k] - my) for k in range(5)]) / 4.0
        dn_xy = sx * sy
        corr5 = (
            pl.when(pl.col("row_nr") < 4)
            .then(None)
            .when((~any_xy_null) & (dn_xy > 1e-12))
            .then((cxy / dn_xy).clip(-1.0, 1.0).round(12))
            .otherwise(0.0)
        )
        s2.append(corr5.alias("_a026_corr"))
    if "alpha_041_vwap_displacement" in sel:
        hl_geo = (pl.col("high") * pl.col("low")).clip(lower_bound=1e-9).sqrt()
        tp = (pl.col("high") + pl.col("low") + pl.col("close")) / 3.0
        vol_c = pl.col("volume").clip(lower_bound=0.0)
        pv_sum = (tp * vol_c).rolling_sum(window_size=5, min_samples=3).over("symbol")
        v_sum = vol_c.rolling_sum(window_size=5, min_samples=3).over("symbol")
        tp_mean = tp.rolling_mean(window_size=5, min_samples=3).over("symbol")
        vwap_5 = pl.when(v_sum > 0.0).then(pv_sum / v_sum).otherwise(tp_mean)
        atr_14 = _pl_causal_atr(14)
        s2.append(
            _pl_clean_float(
                pl.when(atr_14.is_not_null() & (atr_14 != 0.0))
                .then(((hl_geo - vwap_5) / atr_14).clip(-4.0, 4.0))
                .otherwise(None)
            ).alias("alpha_041_vwap_displacement")
        )
    if "alpha_amihud_liquidity_quality" in sel:
        dvol = (pl.col("close") * pl.col("volume")).clip(lower_bound=0.0)
        illiq = pl.when((dvol > 0.0) & pl.col("_ret1").is_not_null()).then(pl.col("_ret1").abs() / (dvol + 1e-6)).otherwise(None)
        s2.append(illiq.forward_fill().over("symbol").alias("_amihud_ff"))
    if "alpha_vol_squeeze_ratio" in sel:
        atr_20 = _pl_causal_atr(20)
        kc_half = 1.5 * atr_20
        comp = pl.when(kc_half.is_not_null() & (kc_half != 0.0)).then(1.0 - ((2.0 * pl.col("_sq_std20")) / kc_half)).otherwise(None)
        s2.append(_pl_clean_float((comp * pl.col("_sq_mdir")).clip(-3.0, 3.0)).alias("alpha_vol_squeeze_ratio"))
    if "alpha_quality_sortino_stability" in sel:
        downside = pl.when(pl.col("_ret1") < 0.0).then(pl.col("_ret1")).otherwise(0.0)
        has_neg = downside.rolling_min(window_size=40, min_samples=20).over("symbol") < -1e-15
        dn_std = (downside * downside).rolling_mean(window_size=40, min_samples=20).over("symbol").sqrt()
        mu40 = pl.col("_ret1").rolling_mean(window_size=40, min_samples=20).over("symbol")
        s2.append(
            _pl_clean_float(
                pl.when(has_neg & dn_std.is_not_null() & (dn_std > 1e-15) & mu40.is_not_null())
                .then((mu40 / dn_std).clip(-3.0, 3.0) * math.sqrt(40.0))
                .otherwise(None)
            ).alias("alpha_quality_sortino_stability")
        )
    if "alpha_pead_catalyst_drift" in sel:
        s2.append(pl.col("_pead_vma0").shift(1).over("symbol").alias("_pead_vma"))
    if "alpha_crypto_funding_flow" in sel:
        rng_cf = pl.col("high") - pl.col("low")
        clv = pl.when(rng_cf != 0.0).then(((pl.col("close") - pl.col("low")) - (pl.col("high") - pl.col("close"))) / rng_cf).otherwise(0.0).fill_null(0.0)
        order_imb = pl.when(pl.col("has_tbr")).then((pl.col("taker_buy_ratio").fill_null(0.5) - 0.5) * 2.0).otherwise(clv)
        vol_norm = (
            pl.when(pl.col("_cf_vma20").is_not_null() & (pl.col("_cf_vma20") != 0.0))
            .then(pl.col("volume") / pl.col("_cf_vma20"))
            .otherwise(1.0)
            .fill_null(1.0)
            .clip(0.0, 4.0)
        )
        s2.append(_pl_ts_decay_linear(order_imb * vol_norm, 6).alias("_cf_dec6"))

    if s2:
        lf = lf.with_columns(s2)

    # Stage 3: a026 rolling_max, amihud zscore, pead ewm, crypto flow zscore
    s3: List[pl.Expr] = []
    if "alpha_026_high_vol_exhaustion" in sel:
        s3.append(
            _pl_clean_float(-1.0 * pl.col("_a026_corr").rolling_max(window_size=3, min_samples=3).over("symbol")).alias(
                "alpha_026_high_vol_exhaustion"
            )
        )
    if "alpha_amihud_liquidity_quality" in sel:
        s3.append(_pl_clean_float(-1.0 * _pl_ts_zscore(pl.col("_amihud_ff"), 20, 4.0)).alias("alpha_amihud_liquidity_quality"))
    if "alpha_pead_catalyst_drift" in sel:
        rng_p = pl.col("high") - pl.col("low")
        close_loc = pl.when(rng_p != 0.0).then((pl.col("close") - pl.col("low")) / rng_p).otherwise(0.5).fill_null(0.5)
        vol_ratio = (
            pl.when(pl.col("_pead_vma").is_not_null() & (pl.col("_pead_vma") != 0.0))
            .then(pl.col("volume") / pl.col("_pead_vma"))
            .otherwise(1.0)
            .fill_null(1.0)
        )
        pos_ev = (pl.col("_pead_gap") >= 0.018) & (vol_ratio >= 1.5) & (close_loc >= 0.60)
        neg_ev = (pl.col("_pead_gap") <= -0.018) & (vol_ratio >= 1.5) & (close_loc <= 0.40)
        auto_imp = (
            pl.when(pos_ev)
            .then((pl.col("_pead_gap") * pl.min_horizontal(vol_ratio, pl.lit(4.0))).clip(0.0, 0.25))
            .when(neg_ev)
            .then((pl.col("_pead_gap") * pl.min_horizontal(vol_ratio, pl.lit(4.0))).clip(-0.25, 0.0))
            .otherwise(0.0)
        )
        impulse = pl.when(pl.col("has_es")).then(pl.col("earnings_surprise").fill_null(0.0)).otherwise(auto_imp)
        alpha_hl7 = 1.0 - math.exp(-math.log(2.0) / 7.0)
        drift_raw = impulse.ewm_mean(alpha=alpha_hl7, adjust=False, min_samples=1, ignore_nulls=False).over("symbol")
        s3.append(pl.when(pl.col("row_nr") < 20).then(None).otherwise(drift_raw).alias("_pead_drift"))
    if "alpha_crypto_funding_flow" in sel:
        flow_z = _pl_ts_zscore(pl.col("_cf_dec6"), 24, 4.0)
        carry_c = -0.55 * pl.col("_cf_fr_z")
        s3.append(
            _pl_clean_float(
                pl.when(pl.col("has_fr")).then((0.65 * flow_z + carry_c).clip(-4.0, 4.0)).otherwise(flow_z)
            ).alias("alpha_crypto_funding_flow")
        )

    if s3:
        lf = lf.with_columns(s3)

    # Stage 4: PEAD final exact two-pass zscore on _pead_drift
    if "alpha_pead_catalyst_drift" in sel:
        lf = lf.with_columns(
            _pl_clean_float(_pl_exact_lag_zscore("_pead_drift", 30, 4.0)).alias("alpha_pead_catalyst_drift")
        )

    return lf


def _safe_finite_opt(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    return fv if math.isfinite(fv) else None


def evaluate_cross_sectional_panel_factors(
    symbol_bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    horizon: int = 5,
    factor_ids: Optional[Sequence[str]] = None,
    engine: str = "polars",
) -> Dict[str, Any]:
    """Qlib-style Point-in-Time Cross-Sectional `RankIC` & `ICIR` across a multi-asset panel (E04 Polars LazyFrame)."""
    eng_norm = str(engine or "polars").strip().lower()
    if eng_norm == "pandas":
        return _evaluate_cross_sectional_panel_factors_pandas(
            symbol_bars_map, horizon=horizon, factor_ids=factor_ids
        )
    if eng_norm != "polars":
        raise ValueError(f"Unsupported factor panel engine {engine!r}; expected 'polars' or 'pandas'")

    if len(symbol_bars_map) < 3:
        return {
            "success": False,
            "reason": "截面因子检验至少需要 3 个及以上同市场/跨资产标的序列。",
            "factors": [],
        }

    selected = list(factor_ids) if factor_ids else list(FACTOR_CATALOG.keys())
    for fid in selected:
        if fid not in FACTOR_CATALOG:
            raise KeyError(f"Unknown factor_id: {fid}")

    h = max(1, int(horizon))
    valid_symbols: List[str] = []
    sym_col: List[str] = []
    date_col: List[str] = []
    open_col: List[Optional[float]] = []
    high_col: List[Optional[float]] = []
    low_col: List[Optional[float]] = []
    close_col: List[Optional[float]] = []
    vol_col: List[float] = []
    has_es_col: List[bool] = []
    es_col: List[Optional[float]] = []
    has_tbr_col: List[bool] = []
    tbr_col: List[Optional[float]] = []
    has_fr_col: List[bool] = []
    fr_col: List[Optional[float]] = []
    pead_exact_col: List[Optional[float]] = []
    a026_exact_col: List[Optional[float]] = []
    null_ohlc_symbols: Dict[str, List[Mapping[str, Any]]] = {}

    need_es = "alpha_pead_catalyst_drift" in selected
    need_a026 = "alpha_026_high_vol_exhaustion" in selected
    need_crypto_opt = "alpha_crypto_funding_flow" in selected

    for sym, raw_bars in symbol_bars_map.items():
        if not raw_bars or len(raw_bars) < 60:
            continue
        dedup_by_date: Dict[str, Mapping[str, Any]] = {}
        for b in raw_bars:
            d_key = str(b.get("date") or b.get("label") or "")[:10]
            if d_key in dedup_by_date:
                del dedup_by_date[d_key]
            dedup_by_date[d_key] = b

        valid_symbols.append(sym)
        sym_rows = list(dedup_by_date.items())
        sym_has_es = need_es and any("earnings_surprise" in b for _, b in sym_rows)
        sym_has_tbr = need_crypto_opt and any("taker_buy_ratio" in b for _, b in sym_rows)
        sym_has_fr = need_crypto_opt and any("funding_rate" in b for _, b in sym_rows)
        saw_ohlc_null = False

        s_opens: List[float] = []
        s_highs: List[float] = []
        s_lows: List[float] = []
        s_closes: List[float] = []
        s_vols: List[float] = []
        s_es: List[Optional[float]] = []

        for d_key, b in sym_rows:
            o = _safe_finite_opt(b.get("open"))
            hi = _safe_finite_opt(b.get("high"))
            lo = _safe_finite_opt(b.get("low"))
            cl = _safe_finite_opt(b.get("close"))
            if o is None or hi is None or lo is None or cl is None:
                saw_ohlc_null = True
            v_opt = _safe_finite_opt(b.get("volume"))
            v_val = v_opt if v_opt is not None else 0.0
            sym_col.append(sym)
            date_col.append(d_key)
            open_col.append(o)
            high_col.append(hi)
            low_col.append(lo)
            close_col.append(cl)
            vol_col.append(v_val)
            if need_es or need_a026:
                s_opens.append(float("nan") if o is None else o)
                s_highs.append(float("nan") if hi is None else hi)
                s_lows.append(float("nan") if lo is None else lo)
                s_closes.append(float("nan") if cl is None else cl)
                s_vols.append(v_val)
                if sym_has_es:
                    s_es.append(_safe_finite_opt(b.get("earnings_surprise")))
            if need_crypto_opt:
                has_tbr_col.append(sym_has_tbr)
                tbr_col.append(_safe_finite_opt(b.get("taker_buy_ratio")) if sym_has_tbr else None)
                has_fr_col.append(sym_has_fr)
                fr_col.append(_safe_finite_opt(b.get("funding_rate")) if sym_has_fr else None)

        if need_es or need_a026:
            aux_df_dict: Dict[str, Any] = {
                "open": s_opens,
                "high": s_highs,
                "low": s_lows,
                "close": s_closes,
                "volume": s_vols,
            }
            if sym_has_es:
                aux_df_dict["earnings_surprise"] = s_es
            aux_df = pd.DataFrame(aux_df_dict)
            if need_es:
                pead_s = _f_pead_catalyst_drift(aux_df)
                for pv in pead_s.tolist():
                    pead_exact_col.append(None if (pv is None or pd.isna(pv) or not math.isfinite(float(pv))) else float(pv))
            if need_a026:
                a26_s = _f_alpha026_high_vol_exhaustion(aux_df)
                for av in a26_s.tolist():
                    a026_exact_col.append(None if (av is None or pd.isna(av) or not math.isfinite(float(av))) else float(av))

        if saw_ohlc_null:
            null_ohlc_symbols[sym] = [b for _, b in sym_rows]

    if len(valid_symbols) < 3:
        return {"success": False, "reason": "有效历史 K 线 ≥ 60 根的标的数量不足 3 个。", "factors": []}

    import polars as pl

    base_data: Dict[str, Any] = {
        "symbol": pl.Series("symbol", sym_col, dtype=pl.String),
        "date": pl.Series("date", date_col, dtype=pl.String),
        "open": pl.Series("open", open_col, dtype=pl.Float64),
        "high": pl.Series("high", high_col, dtype=pl.Float64),
        "low": pl.Series("low", low_col, dtype=pl.Float64),
        "close": pl.Series("close", close_col, dtype=pl.Float64),
        "volume": pl.Series("volume", vol_col, dtype=pl.Float64),
    }
    if need_es:
        base_data["alpha_pead_catalyst_drift"] = pl.Series(
            "alpha_pead_catalyst_drift", pead_exact_col, dtype=pl.Float64
        )
    if need_a026:
        base_data["alpha_026_high_vol_exhaustion"] = pl.Series(
            "alpha_026_high_vol_exhaustion", a026_exact_col, dtype=pl.Float64
        )
    if need_crypto_opt:
        base_data["has_tbr"] = pl.Series("has_tbr", has_tbr_col, dtype=pl.Boolean)
        base_data["taker_buy_ratio"] = pl.Series("taker_buy_ratio", tbr_col, dtype=pl.Float64)
        base_data["has_fr"] = pl.Series("has_fr", has_fr_col, dtype=pl.Boolean)
        base_data["funding_rate"] = pl.Series("funding_rate", fr_col, dtype=pl.Float64)

    lf = pl.DataFrame(base_data).lazy().with_columns(
        pl.int_range(0, pl.len()).over("symbol").alias("row_nr")
    )
    polars_ts_factors = [
        f for f in selected if f not in ("alpha_pead_catalyst_drift", "alpha_026_high_vol_exhaustion")
    ]
    lf_ts = _attach_polars_factors_staged(lf, polars_ts_factors, horizon=h)

    if null_ohlc_symbols:
        # Rare adversarial NaN-OHLC symbol patch: guarantee exact Pandas ewm/rolling ignore_na semantics
        ts_df = lf_ts.collect()
        override_rows: List[pl.DataFrame] = []
        for n_sym, s_bars in null_ohlc_symbols.items():
            pdf = _prepare_ohlcv_df(s_bars)
            p_dates = [str(b.get("date") or b.get("label") or "")[:10] for b in s_bars]
            p_fac = compute_factor_frame(pdf, factor_ids=selected)
            p_fwd = _compute_forward_next_open_returns(pdf, horizon=h)
            ov_dict: Dict[str, Any] = {
                "symbol": pl.Series("symbol", [n_sym] * len(s_bars), dtype=pl.String),
                "date": pl.Series("date", p_dates, dtype=pl.String),
                "fwd_ret": pl.Series(
                    "fwd_ret",
                    [None if pd.isna(v) else float(v) for v in p_fwd.tolist()],
                    dtype=pl.Float64,
                ),
            }
            for fid in selected:
                ov_dict[fid] = pl.Series(
                    fid,
                    [None if pd.isna(v) else float(v) for v in p_fac[fid].tolist()],
                    dtype=pl.Float64,
                )
            override_rows.append(pl.DataFrame(ov_dict))
        clean_part = ts_df.select(["symbol", "date", "fwd_ret", *selected]).filter(
            ~pl.col("symbol").is_in(list(null_ohlc_symbols.keys()))
        )
        lf_panel = pl.concat([clean_part, *override_rows], how="vertical").lazy()
    else:
        lf_panel = lf_ts.select(["symbol", "date", "fwd_ret", *selected])

    # Cross-sectional cs_rank per date across all valid symbols, then daily Spearman RankIC
    ranked_exprs = []
    for fid in selected:
        cs_cnt = pl.col(fid).count().over("date")
        ranked_exprs.append(
            pl.when((cs_cnt >= 2) & pl.col(fid).is_not_null())
            .then(pl.col(fid).rank(method="average").over("date") / cs_cnt.cast(pl.Float64))
            .otherwise(None)
            .alias(fid)
        )

    daily_ic_df = (
        lf_panel.with_columns(ranked_exprs)
        .unpivot(
            index=["date", "fwd_ret"],
            on=selected,
            variable_name="factor_id",
            value_name="f_ranked",
        )
        .filter(pl.col("f_ranked").is_not_null() & pl.col("fwd_ret").is_not_null())
        .with_columns(
            [
                pl.col("f_ranked").rank(method="average").over(["factor_id", "date"]).alias("_f_rk"),
                pl.col("fwd_ret").rank(method="average").over(["factor_id", "date"]).alias("_r_rk"),
            ]
        )
        .group_by(["factor_id", "date"])
        .agg(
            [
                pl.len().alias("n"),
                pl.col("f_ranked").std(ddof=0).alias("std_f"),
                pl.col("fwd_ret").std(ddof=0).alias("std_r"),
                pl.corr("_f_rk", "_r_rk", method="pearson").alias("rc"),
            ]
        )
        .filter(
            (pl.col("n") >= 3)
            & (pl.col("std_f") > 1e-12)
            & (pl.col("std_r") > 1e-12)
            & pl.col("rc").is_not_null()
            & pl.col("rc").is_finite()
        )
        .sort(["factor_id", "date"])
        .collect()
    )

    rics_by_fid: Dict[str, List[float]] = {fid: [] for fid in selected}
    for f_id, rc_val in zip(
        daily_ic_df.get_column("factor_id").to_list(),
        daily_ic_df.get_column("rc").to_list(),
    ):
        if rc_val is not None and math.isfinite(float(rc_val)):
            fv_rc = float(rc_val)
            rics_by_fid[str(f_id)].append(0.0 if abs(fv_rc) <= 1e-14 else fv_rc)

    results: List[Dict[str, Any]] = []
    for fid in selected:
        daily_rics = rics_by_fid.get(fid) or []
        meta = FACTOR_CATALOG[fid]
        if len(daily_rics) < 15:
            results.append(
                {
                    "factor_id": fid,
                    "name_zh": meta["name_zh"],
                    "category": meta["category"],
                    "cs_days": len(daily_rics),
                    "mean_cs_rank_ic": None,
                    "cs_icir": None,
                }
            )
            continue
        arr_ic = np.asarray(daily_rics, dtype=np.float64)
        mean_ic = float(np.mean(arr_ic))
        sd_ic = float(np.std(arr_ic, ddof=1))
        icir = (mean_ic / sd_ic) * math.sqrt(252.0 / max(1, h)) if sd_ic > 1e-9 else None
        results.append(
            {
                "factor_id": fid,
                "name_zh": meta["name_zh"],
                "category": meta["category"],
                "cs_days": len(daily_rics),
                "mean_cs_rank_ic": round(mean_ic, 4),
                "cs_icir": round(icir, 3) if icir is not None else None,
                "positive_ic_days_pct": round(float(np.mean(arr_ic > 0.0) * 100.0), 1),
            }
        )

    results.sort(
        key=lambda r: abs(r["mean_cs_rank_ic"]) if r.get("mean_cs_rank_ic") is not None else -1.0,
        reverse=True,
    )
    return {
        "success": True,
        "engine": "polars",
        "research_only": True,
        "disclosures_zh": PANEL_LIMITS,
        "symbols": valid_symbols,
        "symbols_count": len(valid_symbols),
        "horizon_bars": horizon,
        "factors": results,
    }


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

