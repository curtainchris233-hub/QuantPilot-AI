"""Unified Multi-Market Strategy & Spec Catalog (`v4.2.0` · Milestone M2).

Implements and standardizes all 8 Priority Quantitative Strategy Families under a single
strictly-causal `BaseStrategy` & `StrategySpec` contract:
1. `TREND_MOMENTUM`: 趋势跟踪与动量 (`tsmom_vol_target`, `ma_trend_cross`)
2. `MULTI_FACTOR_ROTATION`: 多因子选股与行业轮动 (`multi_factor_alpha_rotation`, `3d_multi_factor`)
3. `ETF_ASSET_ALLOCATION`: ETF 轮动与资产配置 (`etf_dual_momentum_regime`)
4. `VOLATILITY_VOLUME_BREAKOUT`: 放量突破与波动率突破 (`squeeze_volatility_breakout`, `breakout_momentum`)
5. `MEAN_REVERSION_MULTI_TF`: 均值回归与多周期共振 (`rsi_ema_confluence`, `rsi_reversion`)
6. `CHANLUN_STRUCTURE`: 缠论结构策略 (`chanlun_structure`, `chanlun_resonance`)
7. `PEAD_EVENT_DRIFT`: 财报后价格漂移 PEAD (`pead_earnings_drift`)
8. `CRYPTO_FUNDING_LIQUIDITY`: 加密资金费率、链上资金流与流动性 (`crypto_funding_liquidity`)

Every strategy declares explicit economic rationale, applicable markets, supported timeframes,
parameter bounds, risk budget, execution conditions, and invalidation conditions, and passes
automated prefix-truncation `0`-flip lookahead & warmup stability verification.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from strategy_lab.indicators import causal_atr, causal_rsi


class BaseStrategy:
    def __init__(self, name: str, params: Optional[Dict[str, Any]] = None):
        self.name = name
        self.params = params or {}

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        """
        Returns Series with 1 (BUY), -1 (SELL), 0 (HOLD).
        Implementations MUST be strictly causal (bar `i` uses only `df.iloc[:i+1]`).
        """
        raise NotImplementedError


def _bounded_zscore(s: pd.Series, window: int = 20, clip: float = 4.0) -> pd.Series:
    win = max(5, int(window))
    mu = s.rolling(win, min_periods=min(win, max(5, win // 2))).mean()
    sd = s.rolling(win, min_periods=min(win, max(5, win // 2))).std(ddof=1)
    diff = (s - mu).to_numpy(dtype=np.float64)
    sd_arr = sd.to_numpy(dtype=np.float64)
    z = np.divide(
        diff,
        sd_arr,
        out=np.zeros(len(s), dtype=np.float64),
        where=(sd_arr > 1e-12) & np.isfinite(diff),
    )
    out = pd.Series(np.clip(z, -abs(clip), abs(clip)), index=s.index, dtype=float)
    out.iloc[: min(win, max(5, win // 2))] = np.nan
    return out


# =============================================================================
# Family 1: Trend Following & Volatility-Targeted Momentum (`TREND_MOMENTUM`)
# =============================================================================


class MaTrendCrossStrategy(BaseStrategy):
    """Moving Average Trend Cross Strategy with Secular Trend Filter."""

    def __init__(self, fast_period: int = 10, slow_period: int = 30, trend_period: int = 100):
        super().__init__("MA Trend Cross", {"fast": fast_period, "slow": slow_period, "trend": trend_period})
        self.fast_period = max(2, int(fast_period))
        self.slow_period = max(self.fast_period + 1, int(slow_period))
        self.trend_period = max(10, int(trend_period))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        ma_fast = closes.rolling(window=self.fast_period, min_periods=self.fast_period).mean()
        ma_slow = closes.rolling(window=self.slow_period, min_periods=self.slow_period).mean()
        min_trend = min(self.trend_period, max(20, self.slow_period))
        ma_trend = closes.rolling(window=self.trend_period, min_periods=min_trend).mean()

        signals = pd.Series(0, index=df.index, dtype=int)
        cross_up = (ma_fast > ma_slow) & (ma_fast.shift(1) <= ma_slow.shift(1)) & (closes > ma_trend)
        cross_down = (ma_fast < ma_slow) & (ma_fast.shift(1) >= ma_slow.shift(1))

        signals[cross_up] = 1
        signals[cross_down] = -1
        return signals


class TimeSeriesMomentumVolTargetStrategy(BaseStrategy):
    """Moskowitz-Ooi-Pedersen Volatility-Scaled Time-Series Momentum (`tsmom_vol_target`)."""

    def __init__(
        self,
        mom_period: int = 20,
        vol_window: int = 20,
        entry_z: float = 0.55,
        exit_z: float = -0.10,
    ):
        super().__init__(
            "Volatility-Scaled TSMOM",
            {
                "mom_period": mom_period,
                "vol_window": vol_window,
                "entry_z": entry_z,
                "exit_z": exit_z,
            },
        )
        self.mom_period = max(5, int(mom_period))
        self.vol_window = max(5, int(vol_window))
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float).clip(lower=1e-9)
        ret = closes.pct_change()
        log_mom = np.log(closes).diff(self.mom_period)
        vol_scale = ret.rolling(self.vol_window, min_periods=self.vol_window).std(ddof=1) * math.sqrt(float(self.mom_period))
        tsmom = pd.Series(
            np.divide(
                log_mom.to_numpy(dtype=np.float64),
                vol_scale.to_numpy(dtype=np.float64),
                out=np.full(len(closes), np.nan, dtype=np.float64),
                where=(vol_scale.to_numpy(dtype=np.float64) > 1e-9) & log_mom.notna().to_numpy(),
            ),
            index=df.index,
            dtype=float,
        )
        per_year = float(df.attrs.get("periods_per_year") or 252.0)
        ann_vol = ret.rolling(self.vol_window, min_periods=self.vol_window).std(ddof=1) * math.sqrt(per_year)

        signals = pd.Series(0, index=df.index, dtype=int)
        buy = (tsmom >= self.entry_z) & (tsmom.shift(1) < self.entry_z) & (ann_vol < 0.85)
        sell = ((tsmom <= self.exit_z) & (tsmom.shift(1) > self.exit_z)) | (ann_vol > 1.10)
        signals[buy] = 1
        signals[sell] = -1
        return signals


# =============================================================================
# Family 2: Multi-Factor Stock Selection & Sector Rotation (`MULTI_FACTOR_ROTATION`)
# =============================================================================


class QuantPilot3DMultiFactorStrategy(BaseStrategy):
    """Trend Momentum & Realized Volatility Regime Filter Strategy (`3d_multi_factor`)."""

    def __init__(self, fast_trend: int = 15, vol_window: int = 20):
        super().__init__("QuantPilot Trend & Low-Vol Factor", {"fast_trend": fast_trend, "vol_window": vol_window})
        self.fast_trend = max(3, int(fast_trend))
        self.vol_window = max(5, int(vol_window))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        ma_fast = closes.rolling(window=self.fast_trend, min_periods=self.fast_trend).mean()
        ma50 = closes.rolling(window=50, min_periods=min(50, max(25, self.fast_trend + 5))).mean()

        per_year = float(df.attrs.get("periods_per_year") or 252.0)
        returns = closes.pct_change()
        rolling_vol = returns.rolling(window=self.vol_window, min_periods=self.vol_window).std() * np.sqrt(per_year)

        signals = pd.Series(0, index=df.index, dtype=int)
        buy_cond = (closes > ma_fast) & (ma_fast > ma50) & (rolling_vol < 0.45) & (closes.shift(1) <= ma_fast.shift(1))
        sell_cond = (closes < ma_fast) | (rolling_vol > 0.60)

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class MultiFactorAlphaRotationStrategy(BaseStrategy):
    """Clean-Room 4-Factor Composite Alpha Score Strategy (`multi_factor_alpha_rotation`).

    Synthesizes TSMOM + Sortino Downside-Vol Quality + Kakushadze Alpha#101 Body Conviction
    + Amihud Liquidity Quality using strictly bounded rolling windows (zero lookahead).
    """

    def __init__(
        self,
        mom_window: int = 20,
        quality_window: int = 30,
        entry_score: float = 0.55,
        exit_score: float = -0.15,
    ):
        super().__init__(
            "Multi-Factor Alpha Composite Rotation",
            {
                "mom_window": mom_window,
                "quality_window": quality_window,
                "entry_score": entry_score,
                "exit_score": exit_score,
            },
        )
        self.mom_window = max(8, int(mom_window))
        self.quality_window = max(12, int(quality_window))
        self.entry_score = float(entry_score)
        self.exit_score = float(exit_score)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float).clip(lower=1e-9)
        open_p = df["open"].astype(float)
        high_p = df["high"].astype(float)
        low_p = df["low"].astype(float)
        vol = pd.to_numeric(df.get("volume", 0.0), errors="coerce").fillna(0.0).astype(float)

        ret = close.pct_change()
        # 1) Volatility-scaled momentum
        vol_m = ret.rolling(self.mom_window, min_periods=self.mom_window).std(ddof=1) * math.sqrt(float(self.mom_window))
        f_mom = pd.Series(
            np.divide(
                np.log(close).diff(self.mom_window).to_numpy(dtype=np.float64),
                vol_m.to_numpy(dtype=np.float64),
                out=np.zeros(len(close), dtype=np.float64),
                where=(vol_m.to_numpy(dtype=np.float64) > 1e-9),
            ),
            index=df.index,
            dtype=float,
        ).clip(-3.5, 3.5)

        # 2) Sortino quality stability
        dn = ret.where(ret < 0.0, 0.0)
        dn_std = np.sqrt((dn ** 2).rolling(self.quality_window, min_periods=self.quality_window).mean())
        f_qual = (
            ret.rolling(self.quality_window, min_periods=self.quality_window).mean()
            / dn_std.replace(0.0, np.nan)
            * math.sqrt(float(self.quality_window))
        ).fillna(0.0).clip(-3.5, 3.5)

        # 3) Kakushadze Alpha #101 intrabar body conviction
        rng = (high_p - low_p) + 1e-4 * close
        f_body = _bounded_zscore(((close - open_p) / rng).rolling(5, min_periods=3).mean(), self.mom_window).fillna(0.0)

        # 4) Amihud liquidity quality
        dvol = (close * vol).clip(lower=0.0)
        illiq = pd.Series(np.where(dvol > 0.0, ret.abs() / (dvol + 1e-6), 0.0), index=df.index, dtype=float)
        f_liq = (-1.0 * _bounded_zscore(illiq, self.mom_window)).fillna(0.0)

        composite = 0.38 * f_mom + 0.30 * f_qual + 0.18 * f_body + 0.14 * f_liq
        warmup = max(self.mom_window, self.quality_window) + 1
        composite.iloc[:warmup] = np.nan

        signals = pd.Series(0, index=df.index, dtype=int)
        buy = (composite >= self.entry_score) & (composite.shift(1) < self.entry_score)
        sell = (composite <= self.exit_score) & (composite.shift(1) > self.exit_score)
        signals[buy] = 1
        signals[sell] = -1
        return signals


# =============================================================================
# Family 3: ETF Rotation & Regime Asset Allocation (`ETF_ASSET_ALLOCATION`)
# =============================================================================


class EtfDualMomentumAllocationStrategy(BaseStrategy):
    """Antonacci Dual Momentum & Secular Regime Defensive Allocation (`etf_dual_momentum_regime`)."""

    def __init__(
        self,
        fast_mom: int = 21,
        slow_mom: int = 63,
        regime_sma: int = 90,
        hurdle_pct: float = 0.5,
    ):
        super().__init__(
            "ETF Dual-Momentum & Regime Allocation",
            {
                "fast_mom": fast_mom,
                "slow_mom": slow_mom,
                "regime_sma": regime_sma,
                "hurdle_pct": hurdle_pct,
            },
        )
        self.fast_mom = max(5, int(fast_mom))
        self.slow_mom = max(self.fast_mom + 5, int(slow_mom))
        self.regime_sma = max(20, int(regime_sma))
        self.hurdle_pct = float(hurdle_pct)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"].astype(float)
        r_fast = (close / close.shift(self.fast_mom) - 1.0) * 100.0
        r_slow = (close / close.shift(self.slow_mom) - 1.0) * 100.0
        sma_reg = close.rolling(self.regime_sma, min_periods=min(40, self.regime_sma)).mean()

        risk_on = (r_fast > self.hurdle_pct) & (r_slow > 0.0) & (close > sma_reg)
        risk_off = (r_fast < -abs(self.hurdle_pct)) | (close < sma_reg * 0.985)

        signals = pd.Series(0, index=df.index, dtype=int)
        buy = risk_on & (~risk_on.shift(1, fill_value=False))
        sell = risk_off & (~risk_off.shift(1, fill_value=False))
        signals[buy] = 1
        signals[sell] = -1
        return signals


# =============================================================================
# Family 4: Volume Breakout & Volatility Squeeze Breakout (`VOLATILITY_VOLUME_BREAKOUT`)
# =============================================================================


class BreakoutMomentumStrategy(BaseStrategy):
    """Donchian Channel Volume Breakout Strategy (`breakout_momentum`)."""

    def __init__(self, breakout_period: int = 20, exit_period: int = 10):
        super().__init__("Breakout Momentum", {"breakout": breakout_period, "exit": exit_period})
        self.breakout_period = max(5, int(breakout_period))
        self.exit_period = max(3, int(exit_period))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        highs = df["high"].astype(float).rolling(window=self.breakout_period, min_periods=self.breakout_period).max().shift(1)
        lows = df["low"].astype(float).rolling(window=self.exit_period, min_periods=self.exit_period).min().shift(1)
        volumes = df["volume"].astype(float)
        vol_ma = volumes.rolling(window=self.breakout_period, min_periods=self.breakout_period).mean()

        signals = pd.Series(0, index=df.index, dtype=int)
        buy_cond = (df["close"].astype(float) > highs) & (volumes > vol_ma)
        sell_cond = df["close"].astype(float) < lows

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class VolatilitySqueezeBreakoutStrategy(BaseStrategy):
    """Bollinger-inside-Keltner Volatility Squeeze + Volume Surge Breakout (`squeeze_volatility_breakout`).

    ATR 口径：Wilder（与全平台止损/仓位/评级同一口径）。此前这里用 SMA 平滑的 ATR，
    同一个"波动率挤压"在同一份行情上会比其它链路晚/早 1–2 根触发。
    """

    def __init__(self, squeeze_window: int = 20, kc_mult: float = 1.5, vol_mult: float = 1.15):
        super().__init__(
            "BB-Keltner Volatility Squeeze Breakout",
            {"squeeze_window": squeeze_window, "kc_mult": kc_mult, "vol_mult": vol_mult},
        )
        self.squeeze_window = max(8, int(squeeze_window))
        self.kc_mult = max(0.8, float(kc_mult))
        self.vol_mult = max(0.8, float(vol_mult))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        w = self.squeeze_window
        close = df["close"].astype(float)
        volume = pd.to_numeric(df.get("volume", 0.0), errors="coerce").fillna(0.0).astype(float)

        mid = close.rolling(w, min_periods=w).mean()
        bb_std = close.rolling(w, min_periods=w).std(ddof=1)
        atr = causal_atr(df, period=w)

        in_squeeze = (2.0 * bb_std) <= (self.kc_mult * atr * 1.10)
        recent_squeeze = in_squeeze.shift(1).rolling(6, min_periods=1).max() > 0
        upper_trigger = mid + 1.55 * bb_std
        vol_ma = volume.rolling(w, min_periods=w).mean()

        signals = pd.Series(0, index=df.index, dtype=int)
        vol_ok = np.where(vol_ma > 0.0, volume >= vol_ma * self.vol_mult, True)
        buy = recent_squeeze & (close > upper_trigger) & (close.shift(1) <= upper_trigger.shift(1)) & vol_ok
        sell = (close < mid) & (close.shift(1) >= mid.shift(1))
        signals[buy] = 1
        signals[sell] = -1
        return signals


# =============================================================================
# Family 5: Mean Reversion & Multi-Timeframe Confluence (`MEAN_REVERSION_MULTI_TF`)
# =============================================================================


class RsiReversionStrategy(BaseStrategy):
    """RSI Mean Reversion Strategy (`rsi_reversion`).

    RSI 口径：Wilder（与信号库 `rsi_oversold_rebound`、评分与前端同一实现）。
    此前这里用 SMA/Cutler 平滑，同一个 30 阈值在两套 RSI 上含义不同（实测同一根
    K 线 29.04 vs 13.60），回测结论与站内信号因此无法互相印证。
    """

    def __init__(self, rsi_period: int = 14, oversold: float = 32.0, overbought: float = 65.0):
        super().__init__(
            "RSI Mean Reversion",
            {"rsi_period": rsi_period, "oversold": oversold, "overbought": overbought},
        )
        self.rsi_period = max(2, int(rsi_period))
        self.oversold = float(oversold)
        self.overbought = float(overbought)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        rsi = causal_rsi(df["close"], period=self.rsi_period)

        signals = pd.Series(0, index=df.index, dtype=int)
        buy_cond = (rsi < self.oversold) & (rsi.shift(1) >= self.oversold)
        sell_cond = (rsi > self.overbought) & (rsi.shift(1) <= self.overbought)

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class RsiEmaConfluenceStrategy(BaseStrategy):
    """Multi-Horizon RSI Oversold + EMA Momentum Turnaround Confluence (`rsi_ema_confluence`)."""

    def __init__(
        self,
        rsi_period: int = 14,
        rsi_oversold: float = 38.0,
        rsi_overbought: float = 68.0,
        ema_fast: int = 9,
        ema_slow: int = 21,
        confirm_window: int = 5,
    ):
        super().__init__(
            "RSI + EMA Confluence Card",
            {
                "rsi_period": rsi_period,
                "rsi_oversold": rsi_oversold,
                "rsi_overbought": rsi_overbought,
                "ema_fast": ema_fast,
                "ema_slow": ema_slow,
                "confirm_window": confirm_window,
            },
        )
        self.rsi_period = max(2, int(rsi_period))
        self.rsi_oversold = float(rsi_oversold)
        self.rsi_overbought = float(rsi_overbought)
        self.ema_fast = max(2, int(ema_fast))
        self.ema_slow = max(self.ema_fast + 1, int(ema_slow))
        self.confirm_window = max(1, int(confirm_window))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        rsi = causal_rsi(closes, period=self.rsi_period, method="wilder")

        ema_f = closes.ewm(span=self.ema_fast, adjust=False).mean()
        ema_s = closes.ewm(span=self.ema_slow, adjust=False).mean()

        cross_up = (ema_f > ema_s) & (ema_f.shift(1) <= ema_s.shift(1))
        cross_dn = (ema_f < ema_s) & (ema_f.shift(1) >= ema_s.shift(1))

        recent_oversold = (rsi <= self.rsi_oversold).rolling(window=self.confirm_window, min_periods=1).max() > 0
        recent_overbought = (rsi >= self.rsi_overbought).rolling(window=self.confirm_window, min_periods=1).max() > 0

        recent_cross_up = cross_up.rolling(window=self.confirm_window, min_periods=1).max() > 0
        recent_cross_dn = cross_dn.rolling(window=self.confirm_window, min_periods=1).max() > 0
        reclaim_up = (closes > ema_f) & (closes.shift(1) <= ema_f.shift(1)) & (ema_f >= ema_f.shift(1))
        reclaim_dn = (closes < ema_f) & (closes.shift(1) >= ema_f.shift(1)) & (ema_f <= ema_f.shift(1))

        buy_score = recent_oversold.astype(int) * 3 + (recent_cross_up | reclaim_up).astype(int) * 2
        sell_score = recent_overbought.astype(int) * 3 + (recent_cross_dn | reclaim_dn).astype(int) * 2

        signals = pd.Series(0, index=df.index, dtype=int)
        warmup = max(self.rsi_period, self.ema_slow) + 2
        buy_trigger = (buy_score >= 5) & (buy_score.shift(1).fillna(0) < 5)
        sell_trigger = (sell_score >= 5) & (sell_score.shift(1).fillna(0) < 5)

        signals[buy_trigger] = 1
        signals[sell_trigger] = -1
        signals.iloc[:warmup] = 0
        return signals


# =============================================================================
# Family 6: Chanlun Structural Geometry (`CHANLUN_STRUCTURE`)
# =============================================================================


def _format_bar_label(row: pd.Series, idx: int) -> str:
    raw_lbl = row.get("label")
    if raw_lbl is not None and str(raw_lbl).strip() and str(raw_lbl) != "nan":
        return str(raw_lbl).strip()
    d_val = row.get("date")
    if hasattr(d_val, "strftime"):
        if getattr(d_val, "hour", 0) or getattr(d_val, "minute", 0):
            return d_val.strftime("%Y-%m-%d %H:%M")
        return d_val.strftime("%Y-%m-%d")
    s = str(d_val or "").strip()
    return s if s else f"bar-{idx}"


from functools import lru_cache


@lru_cache(maxsize=48)
def _compute_causal_chanlun_steps(
    preset: str,
    lookback_window: int,
    bar_tuples: tuple,
) -> tuple:
    from trend.chanlun import analyze_chanlun_fast_for_backtest, resolve_chanlun_config

    cfg = resolve_chanlun_config(preset)
    raw_bars = [
        {
            "time": lbl,
            "label": lbl,
            "date": lbl[:10],
            "open": op,
            "high": hi,
            "low": lo,
            "close": cl,
            "volume": vol,
        }
        for lbl, op, hi, lo, cl, vol in bar_tuples
    ]
    n = len(raw_bars)
    warmup = 30
    out_steps: List[tuple] = []
    for i in range(warmup, n):
        start = max(0, i + 1 - lookback_window)
        res = analyze_chanlun_fast_for_backtest(raw_bars[start : i + 1], config=cfg)
        win_len = len(res["bars"])
        if win_len < 15:
            out_steps.append((i, None))
            continue
        last_bar = res["bars"][-1]
        sig_tuples = tuple(
            (int(s["bar_idx"]), str(s["code"]), str(s["label"]), str(s["side"]))
            for s in res["signals"]
        )
        zs_list = res["zhongshu"]
        zs_pair = (float(zs_list[-1]["zg"]), float(zs_list[-1]["zd"])) if zs_list else None
        out_steps.append(
            (
                i,
                (
                    win_len,
                    float(last_bar["close"]),
                    float(last_bar.get("dif", 0.0)),
                    float(last_bar.get("dea", 0.0)),
                    sig_tuples,
                    zs_pair,
                ),
            )
        )
    return tuple(out_steps)


class ChanlunStructureStrategy(BaseStrategy):
    """Strictly Zero-Lookahead Chanlun Structural Strategy (`1B/2B/3B` & Zhongshu Breakout)."""

    def __init__(
        self,
        lookback_window: int = 160,
        signal_fresh_bars: int = 3,
        allow_zhongshu_breakout: bool = True,
        preset: str = "practical",
    ):
        clean_preset = str(preset or "practical").strip().lower()
        if clean_preset not in ("practical", "strict", "loose"):
            clean_preset = "practical"
        super().__init__(
            "Chanlun Structure (缠论买卖点与中枢突破)",
            {
                "lookback_window": lookback_window,
                "signal_fresh_bars": signal_fresh_bars,
                "allow_zhongshu_breakout": allow_zhongshu_breakout,
                "preset": clean_preset,
            },
        )
        self.lookback_window = max(60, int(lookback_window))
        self.signal_fresh_bars = max(1, int(signal_fresh_bars))
        self.allow_zhongshu_breakout = bool(allow_zhongshu_breakout)
        self.preset = clean_preset

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        n = len(df)
        signals = pd.Series(0, index=df.index, dtype=int)
        if n < 35:
            return signals

        bar_tuples = tuple(
            (
                _format_bar_label(df.iloc[idx], idx),
                float(df.iloc[idx]["open"]),
                float(df.iloc[idx]["high"]),
                float(df.iloc[idx]["low"]),
                float(df.iloc[idx]["close"]),
                float(df.iloc[idx].get("volume", 0.0) or 0.0),
            )
            for idx in range(n)
        )
        steps = _compute_causal_chanlun_steps(self.preset, self.lookback_window, bar_tuples)

        prev_above_zg = False
        prev_below_zd = False
        seen_signal_keys: set[tuple[str, str]] = set()

        for i, step in steps:
            if step is None:
                continue
            win_len, last_close, dif, dea, sig_tuples, zs_pair = step

            fired = 0
            for bar_idx, code, label, side in reversed(sig_tuples):
                age = (win_len - 1) - bar_idx
                if age > max(self.signal_fresh_bars, 6):
                    break
                sig_key = (code, label)
                if sig_key in seen_signal_keys:
                    continue
                seen_signal_keys.add(sig_key)
                if age <= self.signal_fresh_bars + 3:
                    if side == "BUY":
                        fired = 1
                        break
                    if side == "SELL":
                        fired = -1
                        break

            if zs_pair is not None:
                zg, zd = zs_pair
                above_zg = last_close > zg
                below_zd = last_close < zd
                if fired == 0 and self.allow_zhongshu_breakout:
                    if above_zg and not prev_above_zg and dif >= dea:
                        fired = 1
                    elif below_zd and not prev_below_zd:
                        fired = -1
                prev_above_zg = above_zg
                prev_below_zd = below_zd
            else:
                prev_above_zg = False
                prev_below_zd = False

            if fired != 0:
                signals.iloc[i] = fired

        return signals


class ChanlunResonanceStrategy(ChanlunStructureStrategy):
    """Multi-Filter Chanlun Resonance Strategy (`chanlun_resonance`)."""

    def __init__(
        self,
        lookback_window: int = 160,
        signal_fresh_bars: int = 3,
        ma_filter_period: int = 60,
        preset: str = "practical",
    ):
        super().__init__(
            lookback_window=lookback_window,
            signal_fresh_bars=signal_fresh_bars,
            allow_zhongshu_breakout=True,
            preset=preset,
        )
        self.name = "Chanlun Multi-Filter Resonance"
        self.ma_filter_period = max(20, int(ma_filter_period))
        self.params["ma_filter_period"] = self.ma_filter_period

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        base_sig = super().generate_signals(df)
        closes = df["close"].astype(float)
        ma_f = closes.rolling(window=self.ma_filter_period, min_periods=min(30, self.ma_filter_period)).mean()
        out = base_sig.copy()
        block_buy = (out == 1) & ma_f.notna() & (closes < ma_f * 0.98)
        out[block_buy] = 0
        return out


# =============================================================================
# Family 7: Point-in-Time Post-Earnings Announcement Drift (`PEAD_EVENT_DRIFT`)
# =============================================================================


class PostEarningsAnnouncementDriftStrategy(BaseStrategy):
    """Point-in-Time Post-Earnings / Catalyst Announcement Drift (`pead_earnings_drift`).

    Bernard & Thomas (1989): Institutional under-reaction to positive fundamental/earnings
    announcement shocks creates a multi-day post-announcement drift. Enters strictly AFTER
    a confirmed PIT announcement surprise (`earnings_surprise > 0` column if supplied, OR
    overnight catalyst gap `>= gap_pct` on `>= vol_mult * SMA20_vol` holding in top 42% of range),
    and exits after `hold_bars` sessions or on post-gap support breakdown.
    """

    def __init__(
        self,
        gap_pct: float = 0.015,
        vol_mult: float = 1.35,
        hold_bars: int = 10,
    ):
        super().__init__(
            "Post-Earnings & Catalyst Drift (PIT PEAD)",
            {"gap_pct": gap_pct, "vol_mult": vol_mult, "hold_bars": hold_bars},
        )
        self.gap_pct = max(0.005, float(gap_pct))
        self.vol_mult = max(1.0, float(vol_mult))
        self.hold_bars = max(3, int(hold_bars))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        open_p = df["open"].astype(float)
        high_p = df["high"].astype(float)
        low_p = df["low"].astype(float)
        close_p = df["close"].astype(float)
        vol = pd.to_numeric(df.get("volume", 0.0), errors="coerce").fillna(0.0).astype(float)

        prev_close = close_p.shift(1)
        gap_ret = open_p / prev_close.replace(0.0, np.nan) - 1.0
        bar_ret = close_p / prev_close.replace(0.0, np.nan) - 1.0
        rng = (high_p - low_p).replace(0.0, np.nan)
        close_loc = ((close_p - low_p) / rng).fillna(0.5)
        vol_ma = vol.rolling(20, min_periods=10).mean().shift(1)
        ma20 = close_p.rolling(20, min_periods=12).mean()

        if "earnings_surprise" in df.columns:
            es = pd.to_numeric(df["earnings_surprise"], errors="coerce").fillna(0.0)
            pos_shock = (es > 0.0) & (close_loc >= 0.50)
            neg_shock = es < 0.0
        else:
            vol_surge = np.where(vol_ma > 0.0, vol >= vol_ma * self.vol_mult, False)
            pos_shock = (
                ((gap_ret >= self.gap_pct) | (bar_ret >= self.gap_pct * 1.6))
                & vol_surge
                & (close_loc >= 0.58)
                & (close_p > ma20)
            )
            neg_shock = ((gap_ret <= -self.gap_pct) & vol_surge) | (close_p < ma20 * 0.965)

        time_exit = pos_shock.shift(self.hold_bars, fill_value=False)

        signals = pd.Series(0, index=df.index, dtype=int)
        signals[pos_shock] = 1
        signals[time_exit | neg_shock] = -1
        signals.iloc[:20] = 0
        return signals


# =============================================================================
# Family 8: Crypto Perpetual Funding, Orderflow & Liquidity (`CRYPTO_FUNDING_LIQUIDITY`)
# =============================================================================


class CryptoFundingLiquidityStrategy(BaseStrategy):
    """Spot-First Zero-Leverage Crypto Funding Contrarian & Liquidity Flow (`crypto_funding_liquidity`).

    Combines net spot taker/CLV volume absorption flow, Amihud depth protection, and
    perpetual funding-rate crowding filter (`funding_rate` column when supplied; blocks entries
    and exits spot exposure when perp long funding z-score overheats `>= funding_cap_z`).
    """

    def __init__(
        self,
        flow_window: int = 16,
        entry_z: float = 0.60,
        funding_cap_z: float = 1.80,
    ):
        super().__init__(
            "Crypto Funding & Liquidity Flow (Spot 0x)",
            {"flow_window": flow_window, "entry_z": entry_z, "funding_cap_z": funding_cap_z},
        )
        self.flow_window = max(6, int(flow_window))
        self.entry_z = float(entry_z)
        self.funding_cap_z = max(0.8, float(funding_cap_z))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        close_p = df["close"].astype(float).clip(lower=1e-9)
        high_p = df["high"].astype(float)
        low_p = df["low"].astype(float)
        vol = pd.to_numeric(df.get("volume", 0.0), errors="coerce").fillna(0.0).astype(float)

        rng = (high_p - low_p).replace(0.0, np.nan)
        clv = (((close_p - low_p) - (high_p - close_p)) / rng).fillna(0.0)
        if "taker_buy_ratio" in df.columns:
            tbr = pd.to_numeric(df["taker_buy_ratio"], errors="coerce").fillna(0.5)
            imbalance = (tbr - 0.5) * 2.0
        else:
            imbalance = clv

        rel_vol = (vol / vol.rolling(self.flow_window, min_periods=6).mean().replace(0.0, np.nan)).fillna(1.0).clip(0.0, 4.0)
        flow_raw = (imbalance * rel_vol).rolling(4, min_periods=2).mean()
        flow_z = _bounded_zscore(flow_raw, self.flow_window)

        # Amihud liquidity guard (avoid thin-pool illiquidity traps)
        ret_abs = close_p.pct_change().abs()
        dvol = (close_p * vol).clip(lower=0.0)
        illiq = pd.Series(np.where(dvol > 0.0, ret_abs / (dvol + 1e-6), 0.0), index=df.index, dtype=float)
        illiq_z = _bounded_zscore(illiq, self.flow_window).fillna(0.0)

        if "funding_rate" in df.columns:
            fr = pd.to_numeric(df["funding_rate"], errors="coerce").fillna(0.0)
            fund_z = _bounded_zscore(fr, self.flow_window).fillna(0.0)
        else:
            fund_z = pd.Series(0.0, index=df.index, dtype=float)

        ma_guard = close_p.rolling(self.flow_window * 2, min_periods=self.flow_window).mean()
        buy = (
            (flow_z >= self.entry_z)
            & (flow_z.shift(1) < self.entry_z)
            & (illiq_z < 1.5)
            & (fund_z < self.funding_cap_z)
            & (close_p >= ma_guard * 0.99)
        )
        sell = ((flow_z <= -0.30) & (flow_z.shift(1) > -0.30)) | (fund_z >= self.funding_cap_z) | (close_p < ma_guard * 0.96)

        signals = pd.Series(0, index=df.index, dtype=int)
        signals[buy] = 1
        signals[sell] = -1
        signals.iloc[: self.flow_window + 2] = 0
        return signals


# =============================================================================
# Canonical 8 Strategy Families & Unified `StrategySpec` Registry
# =============================================================================

STRATEGY_FAMILY_CATALOG: List[Dict[str, Any]] = [
    {
        "family_id": "TREND_MOMENTUM",
        "name_zh": "趋势跟踪与波动率目标动量",
        "primary_strategy_id": "tsmom_vol_target",
        "strategy_ids": ["tsmom_vol_target", "ma_trend_cross"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "机构资金信息渐进扩散与处置效应形成中期趋势，经实现波动率缩放可稳定跨周期风险敞口。",
    },
    {
        "family_id": "MULTI_FACTOR_ROTATION",
        "name_zh": "多因子选股与行业轮动",
        "primary_strategy_id": "multi_factor_alpha_rotation",
        "strategy_ids": ["multi_factor_alpha_rotation", "3d_multi_factor"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "正交融合动量、下行波动率质量（Sortino）、实体推进强度与 Amihud 流动性溢价，降低单因子失效脆弱性。",
    },
    {
        "family_id": "ETF_ASSET_ALLOCATION",
        "name_zh": "ETF 轮动与动态资产配置",
        "primary_strategy_id": "etf_dual_momentum_regime",
        "strategy_ids": ["etf_dual_momentum_regime"],
        "applicable_markets": ["CN", "HK", "US"],
        "economic_thesis": "Antonacci 双重动量（相对强度 + 绝对无风险收益门槛）叠加长期体制均线，熊市主动避险停泊。",
    },
    {
        "family_id": "VOLATILITY_VOLUME_BREAKOUT",
        "name_zh": "放量突破与波动率压缩突破",
        "primary_strategy_id": "squeeze_volatility_breakout",
        "strategy_ids": ["squeeze_volatility_breakout", "breakout_momentum"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "布林带收窄入肯特纳通道表征多空筹码极度收敛，放量破上轨反映增量资金打破均衡。",
    },
    {
        "family_id": "MEAN_REVERSION_MULTI_TF",
        "name_zh": "均值回归与多周期共振",
        "primary_strategy_id": "rsi_ema_confluence",
        "strategy_ids": ["rsi_ema_confluence", "rsi_reversion"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "短期非理性抛售超卖后，等待短期均线动量拐头共振再介入以规避单边下跌接飞刀。",
    },
    {
        "family_id": "CHANLUN_STRUCTURE",
        "name_zh": "缠论中枢与背驰结构策略",
        "primary_strategy_id": "chanlun_resonance",
        "strategy_ids": ["chanlun_structure", "chanlun_resonance"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "严格按确认分型成笔（支持实用新笔与严格五K口径）识别中枢震荡突破及趋势/盘整背驰拐点。",
    },
    {
        "family_id": "PEAD_EVENT_DRIFT",
        "name_zh": "财报与重大催化剂价格漂移 (PEAD)",
        "primary_strategy_id": "pead_earnings_drift",
        "strategy_ids": ["pead_earnings_drift"],
        "applicable_markets": ["CN", "HK", "US"],
        "economic_thesis": "Bernard & Thomas (1989) 市场对超预期财报/基本面跳空放量事件反应不足，形成窗口期持续漂移。",
    },
    {
        "family_id": "CRYPTO_FUNDING_LIQUIDITY",
        "name_zh": "加密资金费率、链上流向与流动性策略",
        "primary_strategy_id": "crypto_funding_liquidity",
        "strategy_ids": ["crypto_funding_liquidity"],
        "applicable_markets": ["CRYPTO"],
        "economic_thesis": "零杠杆现货优先：顺应主动买盘净吸收流、过滤薄池非流动性冲击，并在永续正费率极端拥挤时逆向止盈。",
    },
]


def get_available_strategies() -> Dict[str, Any]:
    return {
        "tsmom_vol_target": {
            "name": "TSMOM Vol-Target (波动率目标时序动量)",
            "description": "Moskowitz 时序动量经实现波动率缩放，兼顾跨周期趋势捕捉与高波熔断降仓",
            "class": TimeSeriesMomentumVolTargetStrategy,
            "family": "TREND_MOMENTUM",
            "economic_rationale": "中期价格趋势经波动率归一化后具备跨市场显著持续性，波动率极值退出可截断崩盘尾部风险。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "波动率缩放动量上穿入场 Z 轴且年化波动率受控，次根开盘成交。",
            "invalidation_conditions": "动量跌破退出线、波动率失控越界或宽幅无趋势震荡导致样本外期望转负。",
            "param_bounds": {
                "mom_period": [10, 60],
                "vol_window": [10, 40],
                "entry_z": [0.25, 1.20],
                "exit_z": [-0.50, 0.20],
            },
            "default_params": {"mom_period": 20, "vol_window": 20, "entry_z": 0.55, "exit_z": -0.10},
        },
        "ma_trend_cross": {
            "name": "MA Trend Cross (均线趋势策略)",
            "description": "快慢双均线交叉结合长期趋势过滤，经典的稳健趋势跟踪模型",
            "class": MaTrendCrossStrategy,
            "family": "TREND_MOMENTUM",
            "economic_rationale": "跟踪机构资金中期趋势形成与扩散过程，截断亏损、让趋势利润奔跑。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "快线上穿慢线且站稳长期趋势均线上方，次根 K 线开盘成交。",
            "invalidation_conditions": "长期无趋势窄幅震荡市反复磨损导致成本后净期望转负。",
            "param_bounds": {
                "fast_period": [5, 25],
                "slow_period": [20, 60],
                "trend_period": [60, 200],
            },
            "default_params": {"fast_period": 10, "slow_period": 30, "trend_period": 100},
        },
        "multi_factor_alpha_rotation": {
            "name": "Multi-Factor Alpha Rotation (四维因果因子合成轮动)",
            "description": "正交合成波动率动量、Sortino 下行质量、Alpha#101 实体推进与 Amihud 流动性质量因子",
            "class": MultiFactorAlphaRotationStrategy,
            "family": "MULTI_FACTOR_ROTATION",
            "economic_rationale": "单一动量易受高波反转冲击，叠加下行半方差质量与微观流动性过滤可显著提升扣费信息比率。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "四维因果合成 Z 分数上穿入场阈值，于次根 K 线开盘按整手规则建仓。",
            "invalidation_conditions": "合成因子 Z 分数回落跌破退出线或因子滚动 RankIC 持续失效。",
            "param_bounds": {
                "mom_window": [10, 45],
                "quality_window": [15, 60],
                "entry_score": [0.25, 1.10],
                "exit_score": [-0.50, 0.15],
            },
            "default_params": {"mom_window": 20, "quality_window": 30, "entry_score": 0.55, "exit_score": -0.15},
        },
        "3d_multi_factor": {
            "name": "QuantPilot Trend & Low-Vol Factor (趋势动量与低波过滤)",
            "description": "双均线多头排列叠加按周期自适应的年化实现波动率上限过滤，高波动自动避险退出",
            "class": QuantPilot3DMultiFactorStrategy,
            "family": "MULTI_FACTOR_ROTATION",
            "economic_rationale": "利用中短期趋势动量溢价与低波动率异象（波动率飙升往往伴随尾部回撤与流动性枯竭）。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "价格上穿快线且快线位于 MA50 上方、年化实现波动率低于阈值，次根开盘执行。",
            "invalidation_conditions": "跌破快线或年化波动率突破风险上限。",
            "param_bounds": {
                "fast_trend": [8, 30],
                "vol_window": [10, 40],
            },
            "default_params": {"fast_trend": 15, "vol_window": 20},
        },
        "etf_dual_momentum_regime": {
            "name": "ETF Dual-Momentum Allocation (ETF 双重动量与体制配置)",
            "description": "Antonacci 绝对+相对双重动量结合长期体制均线过滤，适合宽基与行业 ETF 资产配置",
            "class": EtfDualMomentumAllocationStrategy,
            "family": "ETF_ASSET_ALLOCATION",
            "economic_rationale": "跨资产/行业 ETF 兼具中期景气趋势与宏观熊市联动特征，跌破长期体制线切换现金可显著削峰最大回撤。",
            "applicable_markets": ["CN", "HK", "US"],
            "supported_intervals": ["1d"],
            "risk_budget_pct": 1.50,
            "execution_conditions": "月度与季度动量同时为正且站稳长期体制均线上方，次日开盘配置。",
            "invalidation_conditions": "跌破长期体制均线 1.5% 或短期动量转负时主动退守现金。",
            "param_bounds": {
                "fast_mom": [10, 42],
                "slow_mom": [40, 126],
                "regime_sma": [50, 200],
                "hurdle_pct": [0.0, 3.0],
            },
            "default_params": {"fast_mom": 21, "slow_mom": 63, "regime_sma": 90, "hurdle_pct": 0.5},
        },
        "squeeze_volatility_breakout": {
            "name": "BB-Keltner Squeeze Breakout (波动率压缩放量突破)",
            "description": "布林带收敛于肯特纳通道后的放量突破释放，精准过滤盘整噪音",
            "class": VolatilitySqueezeBreakoutStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "economic_rationale": "低波动收敛期筹码换手充分，伴随成交量放大的通道突破往往启动新一轮波动率扩张行情。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "近 6 根内出现布林-肯特纳波动率挤压且放量上破上轨，次根开盘成交。",
            "invalidation_conditions": "收盘跌回中轨均线下方或假突破高滑点侵蚀净收益。",
            "param_bounds": {
                "squeeze_window": [12, 30],
                "kc_mult": [1.1, 2.2],
                "vol_mult": [1.0, 1.8],
            },
            "default_params": {"squeeze_window": 20, "kc_mult": 1.5, "vol_mult": 1.15},
        },
        "breakout_momentum": {
            "name": "Breakout Momentum (唐奇安通道放量突破)",
            "description": "N日高点放量突破建仓，配合唐奇安下轨保护性平仓",
            "class": BreakoutMomentumStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "economic_rationale": "波动率收敛后的箱体上沿放量突破反映增量资金定价共识。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "收盘突破前 N 根最高价且成交量高于均量，次根开盘成交。",
            "invalidation_conditions": "假突破频发或高滑点侵蚀突破净期望。",
            "param_bounds": {
                "breakout_period": [10, 40],
                "exit_period": [5, 20],
            },
            "default_params": {"breakout_period": 20, "exit_period": 10},
        },
        "rsi_ema_confluence": {
            "name": "RSI + EMA Confluence (多周期超卖共振计分卡)",
            "description": "主条件 RSI 超卖/超买区（3分）+ 窗口内 EMA 均线金叉/死叉确认（2分），总分>=5 触发",
            "class": RsiEmaConfluenceStrategy,
            "family": "MEAN_REVERSION_MULTI_TF",
            "economic_rationale": "短期过度抛售后的均值回归需等待短期动量均线拐头确认，减少下跌中继接飞刀风险。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "Wilder RSI 进入超卖区后窗口内出现 EMA 金叉/收复，次根开盘建仓。",
            "invalidation_conditions": "单边高波动破位行情导致止损连触，或样本外 PBO > 0.35。",
            "param_bounds": {
                "rsi_period": [8, 21],
                "rsi_oversold": [28.0, 44.0],
                "rsi_overbought": [62.0, 78.0],
                "ema_fast": [5, 15],
                "ema_slow": [15, 40],
                "confirm_window": [2, 8],
            },
            "default_params": {
                "rsi_period": 14,
                "rsi_oversold": 38.0,
                "rsi_overbought": 68.0,
                "ema_fast": 9,
                "ema_slow": 21,
                "confirm_window": 5,
            },
        },
        "rsi_reversion": {
            "name": "RSI Mean Reversion (超买超卖均值回归)",
            "description": "捕捉恐慌超卖反弹与高位止盈的震荡收敛策略",
            "class": RsiReversionStrategy,
            "family": "MEAN_REVERSION_MULTI_TF",
            "economic_rationale": "流动性冲击引发短期价格偏离均值后的流动性补偿反转。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "平盘安全因果 RSI 下穿超卖线后于次根开盘买入，上穿超买线卖出。",
            "invalidation_conditions": "基本面恶化引发持续单边阴跌突破硬止损。",
            "param_bounds": {
                "rsi_period": [7, 21],
                "oversold": [22.0, 40.0],
                "overbought": [60.0, 80.0],
            },
            "default_params": {"rsi_period": 14, "oversold": 32.0, "overbought": 65.0},
        },
        "chanlun_structure": {
            "name": "Chanlun Structure (缠论 1B/2B/3B 与中枢突破)",
            "description": "严格零未来函数逐根推进：识别缠论确认分型/新笔/中枢与背驰买卖点，支持实用与严格五K口径",
            "class": ChanlunStructureStrategy,
            "family": "CHANLUN_STRUCTURE",
            "economic_rationale": "利用中枢筹码密集成交区的动力学背驰与突破回踩结构，捕捉多空力量衰竭后的高赔率拐点。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "已收盘 K 线确认分型成笔后于次根 K 线开盘执行，A股遵守 T+1 与涨跌停限制。",
            "invalidation_conditions": "跌破中枢下沿 ZD 或背驰极点参考止损位，或连续 2 轮样本外期望转负。",
            "param_bounds": {
                "lookback_window": [80, 240],
                "signal_fresh_bars": [1, 5],
            },
            "default_params": {
                "lookback_window": 160,
                "signal_fresh_bars": 3,
                "allow_zhongshu_breakout": True,
                "preset": "practical",
            },
        },
        "chanlun_resonance": {
            "name": "Chanlun Resonance (缠论趋势均线共振)",
            "description": "缠论确认买卖点叠加中长期均线趋势过滤，统一回测、影子盘与机器人策略逻辑",
            "class": ChanlunResonanceStrategy,
            "family": "CHANLUN_STRUCTURE",
            "economic_rationale": "在缠论微观结构买点基础上叠加中周期趋势均线过滤，规避单边下跌趋势中的逆势早抄底。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "已收盘确认买点且收盘价位于过滤均线附近或上方，次根开盘成交。",
            "invalidation_conditions": "收盘有效跌破中枢下沿或策略滚动 20 笔胜率低于 35%。",
            "param_bounds": {
                "lookback_window": [80, 240],
                "signal_fresh_bars": [1, 5],
                "ma_filter_period": [30, 120],
            },
            "default_params": {
                "lookback_window": 160,
                "signal_fresh_bars": 3,
                "ma_filter_period": 60,
                "preset": "practical",
            },
        },
        "pead_earnings_drift": {
            "name": "PIT Post-Earnings Drift (财报与催化剂跳空漂移)",
            "description": "基于公告时点超预期财报或放量跳空高走收稳事件的反应不足漂移策略（严禁未来公告前视）",
            "class": PostEarningsAnnouncementDriftStrategy,
            "family": "PEAD_EVENT_DRIFT",
            "economic_rationale": "Bernard & Thomas (1989) 机构调仓滞后与分析师预期渐进修正驱动超预期公告后的中短期正向漂移。",
            "applicable_markets": ["CN", "HK", "US"],
            "supported_intervals": ["1d"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "公告日收盘确认放量跳空站稳区间上沿（或 PIT 财报超预期为正），于次日开盘介入并持有固定事件窗。",
            "invalidation_conditions": "跌破中期均线保护位、出现反向放量跳空或持有期届满自动平仓。",
            "param_bounds": {
                "gap_pct": [0.008, 0.04],
                "vol_mult": [1.15, 2.5],
                "hold_bars": [5, 20],
            },
            "default_params": {"gap_pct": 0.015, "vol_mult": 1.35, "hold_bars": 10},
        },
        "crypto_funding_liquidity": {
            "name": "Crypto Funding & Liquidity Flow (加密资金费率与净流策略)",
            "description": "现货优先（零杠杆）：融合主动买盘吸收流、Amihud 深度保护与永续合约极端正费率拥挤止盈",
            "class": CryptoFundingLiquidityStrategy,
            "family": "CRYPTO_FUNDING_LIQUIDITY",
            "economic_rationale": "加密现货受主动成交流与永续合约杠杆情绪双轮驱动，避开流动性薄弱池并在多头费率过热时兑现可规避连环清算踩踏。",
            "applicable_markets": ["CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "净主动吸收流 Z 分数突破阈值、流动性正常且永续费率未过热，次根开盘纯现货买入（0x 杠杆）。",
            "invalidation_conditions": "净主动流转负、永续资金费率 Z 分数突破过热上限或跌破双倍窗口均线保护。",
            "param_bounds": {
                "flow_window": [8, 32],
                "entry_z": [0.30, 1.20],
                "funding_cap_z": [1.20, 2.80],
            },
            "default_params": {"flow_window": 16, "entry_z": 0.60, "funding_cap_z": 1.80},
        },
    }


def list_strategy_families() -> List[Dict[str, Any]]:
    """Return the 8 canonical strategy families enriched with their registered strategy specs."""
    catalog = get_available_strategies()
    out: List[Dict[str, Any]] = []
    for fam in STRATEGY_FAMILY_CATALOG:
        members = []
        for sid in fam["strategy_ids"]:
            meta = catalog.get(sid)
            if meta:
                members.append(
                    {
                        "strategy_id": sid,
                        "name": meta["name"],
                        "description": meta["description"],
                        "applicable_markets": meta["applicable_markets"],
                        "supported_intervals": meta["supported_intervals"],
                        "risk_budget_pct": meta["risk_budget_pct"],
                        "default_params": meta["default_params"],
                        "param_bounds": meta["param_bounds"],
                        "execution_conditions": meta["execution_conditions"],
                        "invalidation_conditions": meta["invalidation_conditions"],
                    }
                )
        out.append({**fam, "strategies": members})
    return out
