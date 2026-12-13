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

from quant_core import indicators as qind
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
    """Moving Average Trend Cross Strategy with Optional Secular Trend Filter (`ma_trend_cross`)."""

    def __init__(
        self,
        fast_period: int = 10,
        slow_period: int = 30,
        trend_period: int = 100,
        use_trend_filter: bool = True,
    ):
        super().__init__(
            "MA Trend Cross",
            {
                "fast": fast_period,
                "slow": slow_period,
                "trend": trend_period,
                "fast_period": fast_period,
                "slow_period": slow_period,
                "trend_period": trend_period,
                "use_trend_filter": bool(use_trend_filter),
            },
        )
        self.fast_period = max(2, int(fast_period))
        self.slow_period = max(self.fast_period + 1, int(slow_period))
        self.trend_period = max(10, int(trend_period))
        self.use_trend_filter = bool(use_trend_filter)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        ma_fast = qind.sma(closes, self.fast_period)
        ma_slow = qind.sma(closes, self.slow_period)
        min_trend = min(self.trend_period, max(20, self.slow_period))
        ma_trend = closes.rolling(window=self.trend_period, min_periods=min_trend).mean()

        signals = pd.Series(0, index=df.index, dtype=int)
        base_cross_up = (ma_fast > ma_slow) & (ma_fast.shift(1) <= ma_slow.shift(1))
        cross_up = base_cross_up & (closes > ma_trend) if self.use_trend_filter else base_cross_up
        cross_down = (ma_fast < ma_slow) & (ma_fast.shift(1) >= ma_slow.shift(1))

        signals[cross_up] = 1
        signals[cross_down] = -1
        return signals


class ShortTermMomentumStrategy(BaseStrategy):
    """Short-Window 3/5-Bar Volatility-Normalized Momentum (`short_term_momentum`).

    Uses Wilder ATR (`quant_core.indicators.atr`) for volatility scaling and supports
    optional overnight-gap separation (`exclude_overnight_gap=True` sums intraday
    open-to-close log returns only, isolating intraday drift from overnight jumps).
    """

    def __init__(
        self,
        mom_period: int = 5,
        vol_window: int = 14,
        entry_z: float = 0.65,
        exit_z: float = -0.15,
        exclude_overnight_gap: bool = False,
        max_atr_pct: float = 0.08,
        **_extra: Any,
    ):
        mp = max(2, min(15, int(round(float(mom_period)))))
        vw = max(5, int(round(float(vol_window))))
        ez = float(entry_z)
        xz = float(exit_z)
        excl_gap = bool(exclude_overnight_gap)
        cap_atr = max(0.01, float(max_atr_pct))
        super().__init__(
            "Short-Term Volatility-Normalized Momentum",
            {
                "mom_period": mp,
                "vol_window": vw,
                "entry_z": ez,
                "exit_z": xz,
                "exclude_overnight_gap": excl_gap,
                "max_atr_pct": cap_atr,
            },
        )
        self.mom_period = mp
        self.vol_window = vw
        self.entry_z = ez
        self.exit_z = xz
        self.exclude_overnight_gap = excl_gap
        self.max_atr_pct = cap_atr

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float).clip(lower=1e-9)
        opens = df["open"].astype(float).clip(lower=1e-9)
        atr_s = qind.atr(df, length=self.vol_window)
        atr_pct = atr_s / closes.replace(0.0, np.nan)

        if self.exclude_overnight_gap:
            intraday_log_ret = np.log(closes / opens)
            cum_mom = intraday_log_ret.rolling(self.mom_period, min_periods=self.mom_period).sum()
        else:
            cum_mom = np.log(closes).diff(self.mom_period)

        vol_scale = atr_pct * math.sqrt(float(self.mom_period))
        mom_arr = cum_mom.to_numpy(dtype=np.float64)
        scale_arr = vol_scale.to_numpy(dtype=np.float64)
        score_arr = np.full(len(closes), np.nan, dtype=np.float64)
        valid_div = np.isfinite(mom_arr) & np.isfinite(scale_arr) & (scale_arr > 1e-9)
        score_arr[valid_div] = mom_arr[valid_div] / scale_arr[valid_div]
        mom_score = pd.Series(score_arr, index=df.index, dtype=float)

        valid = mom_score.notna() & mom_score.shift(1).notna() & atr_pct.notna()
        buy = valid & (mom_score >= self.entry_z) & (mom_score.shift(1) < self.entry_z) & (atr_pct <= self.max_atr_pct)
        sell = valid & (
            ((mom_score <= self.exit_z) & (mom_score.shift(1) > self.exit_z))
            | (atr_pct > self.max_atr_pct * 1.5)
        )

        signals = pd.Series(0, index=df.index, dtype=int)
        signals[buy] = 1
        signals[sell] = -1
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

    ATR 口径：Wilder（与全平台止损/仓位/评级同一口径，来自 `quant_core.indicators.atr`）。
    支持 `require_squeeze` 与 `require_volume_confirm` 消融对照参数。
    """

    def __init__(
        self,
        squeeze_window: int = 20,
        kc_mult: float = 1.5,
        vol_mult: float = 1.15,
        require_squeeze: bool = True,
        require_volume_confirm: bool = True,
    ):
        super().__init__(
            "BB-Keltner Volatility Squeeze Breakout",
            {
                "squeeze_window": squeeze_window,
                "kc_mult": kc_mult,
                "vol_mult": vol_mult,
                "require_squeeze": bool(require_squeeze),
                "require_volume_confirm": bool(require_volume_confirm),
            },
        )
        self.squeeze_window = max(8, int(squeeze_window))
        self.kc_mult = max(0.8, float(kc_mult))
        self.vol_mult = max(0.8, float(vol_mult))
        self.require_squeeze = bool(require_squeeze)
        self.require_volume_confirm = bool(require_volume_confirm)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        w = self.squeeze_window
        close = df["close"].astype(float)
        volume = pd.to_numeric(df.get("volume", 0.0), errors="coerce").fillna(0.0).astype(float)

        mid = qind.sma(close, w)
        bb_std = close.rolling(w, min_periods=w).std(ddof=1)
        atr = qind.atr(df, length=w)

        in_squeeze = (2.0 * bb_std) <= (self.kc_mult * atr * 1.10)
        recent_squeeze = (
            in_squeeze.shift(1).rolling(6, min_periods=1).max() > 0
            if self.require_squeeze
            else pd.Series(True, index=df.index, dtype=bool)
        )
        upper_trigger = mid + 1.55 * bb_std
        vol_ma = qind.sma(volume, w)

        signals = pd.Series(0, index=df.index, dtype=int)
        if self.require_volume_confirm:
            vol_ok = pd.Series(np.where(vol_ma > 0.0, volume >= vol_ma * self.vol_mult, True), index=df.index, dtype=bool)
        else:
            vol_ok = pd.Series(True, index=df.index, dtype=bool)
        buy = recent_squeeze & (close > upper_trigger) & (close.shift(1) <= upper_trigger.shift(1)) & vol_ok
        sell = (close < mid) & (close.shift(1) >= mid.shift(1))
        signals[buy] = 1
        signals[sell] = -1
        return signals


class PriceVolumeResonanceStrategy(BaseStrategy):
    """Backtestable Price-Volume & Money-Flow Resonance Strategy (`price_volume_resonance`).

    Mirrors the `momentum_resonance` entry thesis using the single canonical indicator source
    (`quant_core.indicators`: SMA, Wilder RSI, CMF, Volume Ratio, Wilder ATR) and pairs it with
    explicit causal exit rules (Wilder ATR stop/trailing stop, ATR target, momentum fade, and max hold bars).
    """

    def __init__(
        self,
        fast_ma: int = 20,
        slow_ma: int = 50,
        cmf_min: float = 0.03,
        vol_ratio_min: float = 1.05,
        rsi_min: float = 50.0,
        rsi_max: float = 74.0,
        atr_stop_mult: float = 2.0,
        atr_target_mult: float = 3.5,
        max_hold_bars: int = 20,
        require_cmf: bool = True,
        require_vol_confirm: bool = True,
        **_extra: Any,
    ):
        fm = max(5, int(round(float(fast_ma))))
        sm = max(fm + 5, int(round(float(slow_ma))))
        cmf_lo = float(cmf_min)
        vr_lo = max(0.5, float(vol_ratio_min))
        r_lo = float(rsi_min)
        r_hi = max(r_lo + 5.0, float(rsi_max))
        stop_m = max(0.5, float(atr_stop_mult))
        tgt_m = max(stop_m + 0.5, float(atr_target_mult))
        hold_n = max(3, int(round(float(max_hold_bars))))
        req_cmf = bool(require_cmf)
        req_vol = bool(require_vol_confirm)
        super().__init__(
            "Price-Volume & Money-Flow Resonance",
            {
                "fast_ma": fm,
                "slow_ma": sm,
                "cmf_min": cmf_lo,
                "vol_ratio_min": vr_lo,
                "rsi_min": r_lo,
                "rsi_max": r_hi,
                "atr_stop_mult": stop_m,
                "atr_target_mult": tgt_m,
                "max_hold_bars": hold_n,
                "require_cmf": req_cmf,
                "require_vol_confirm": req_vol,
            },
        )
        self.fast_ma = fm
        self.slow_ma = sm
        self.cmf_min = cmf_lo
        self.vol_ratio_min = vr_lo
        self.rsi_min = r_lo
        self.rsi_max = r_hi
        self.atr_stop_mult = stop_m
        self.atr_target_mult = tgt_m
        self.max_hold_bars = hold_n
        self.require_cmf = req_cmf
        self.require_vol_confirm = req_vol

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        n = len(df)
        signals = pd.Series(0, index=df.index, dtype=int)
        if n < max(self.slow_ma, 25):
            return signals

        close = df["close"].astype(float)
        ma_fast = qind.sma(close, self.fast_ma).to_numpy(dtype=np.float64)
        ma_slow = qind.sma(close, self.slow_ma).to_numpy(dtype=np.float64)
        rsi_arr = qind.rsi(close, 14).to_numpy(dtype=np.float64)
        cmf_arr = qind.cmf(df, 20).to_numpy(dtype=np.float64)
        vr_arr = qind.volume_ratio(df, 5, 20).to_numpy(dtype=np.float64)
        atr_arr = qind.atr(df, 14).to_numpy(dtype=np.float64)
        pct5_arr = close.pct_change(5).to_numpy(dtype=np.float64)
        c_arr = close.to_numpy(dtype=np.float64)

        out = np.zeros(n, dtype=np.int64)
        in_pos = False
        entry_idx = -1
        entry_ref = 0.0
        entry_atr = 0.0
        peak_close = 0.0
        stop_lvl = 0.0

        for i in range(n):
            c = c_arr[i]
            mf = ma_fast[i]
            ms = ma_slow[i]
            r = rsi_arr[i]
            a = atr_arr[i]
            p5 = pct5_arr[i]
            if not (math.isfinite(c) and math.isfinite(mf) and math.isfinite(ms) and math.isfinite(r) and math.isfinite(a) and a > 0.0):
                continue

            cmf_v = cmf_arr[i]
            vr_v = vr_arr[i]

            if not in_pos:
                if not math.isfinite(p5) or p5 <= 0.0:
                    continue
                if self.require_cmf and (not math.isfinite(cmf_v) or cmf_v < self.cmf_min):
                    continue
                if self.require_vol_confirm and (not math.isfinite(vr_v) or vr_v < self.vol_ratio_min):
                    continue
                if c > mf and mf > ms and self.rsi_min <= r <= self.rsi_max:
                    out[i] = 1
                    in_pos = True
                    entry_idx = i
                    entry_ref = c
                    entry_atr = a
                    peak_close = c
                    stop_lvl = c - self.atr_stop_mult * a
            else:
                peak_close = max(peak_close, c)
                if peak_close > entry_ref + entry_atr:
                    stop_lvl = max(stop_lvl, peak_close - self.atr_stop_mult * a)
                bars_held = i - entry_idx
                target_hit = c >= entry_ref + self.atr_target_mult * entry_atr
                stop_hit = c <= stop_lvl
                fade_hit = (c < mf) or (self.require_cmf and math.isfinite(cmf_v) and cmf_v < -0.05 and r < 48.0)
                time_hit = bars_held >= self.max_hold_bars
                if stop_hit or target_hit or fade_hit or time_hit:
                    out[i] = -1
                    in_pos = False
                    entry_idx = -1

        return pd.Series(out, index=df.index, dtype=int)


# =============================================================================
# Family 5: Mean Reversion & Multi-Timeframe Confluence (`MEAN_REVERSION_MULTI_TF`)
# =============================================================================


class RsiReversionStrategy(BaseStrategy):
    """RSI Mean Reversion Strategy (`rsi_reversion`).

    RSI 口径：Wilder（与信号库 `rsi_oversold_rebound`、评分与前端同一实现，来自 `quant_core.indicators.rsi`）。
    支持 `require_reclaim=True` 消融对照（等待 RSI 重新收复超卖线且收阳再入场，规避接飞刀）。
    """

    def __init__(
        self,
        rsi_period: int = 14,
        oversold: float = 32.0,
        overbought: float = 65.0,
        require_reclaim: bool = False,
    ):
        super().__init__(
            "RSI Mean Reversion",
            {
                "rsi_period": rsi_period,
                "oversold": oversold,
                "overbought": overbought,
                "require_reclaim": bool(require_reclaim),
            },
        )
        self.rsi_period = max(2, int(rsi_period))
        self.oversold = float(oversold)
        self.overbought = float(overbought)
        self.require_reclaim = bool(require_reclaim)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        opens = df["open"].astype(float)
        rsi = qind.rsi(closes, length=self.rsi_period)

        signals = pd.Series(0, index=df.index, dtype=int)
        if self.require_reclaim:
            buy_cond = (rsi > self.oversold) & (rsi.shift(1) <= self.oversold) & (closes > opens)
        else:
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


class StructureSweepReclaimStrategy(BaseStrategy):
    """Strictly Causal Liquidity Sweep & Swing-Low Reclaim Strategy (`structure_sweep_reclaim`).

    Market Structure Reversal family:
    - Computes prior swing low strictly from `low[i - lookback : i]` (`.shift(1)`, NEVER
      including bar `i` or any future bar `> i`).
    - Triggers BUY (`+1`) when price sweeps below the prior swing low and closes back above it
      (either on the same bar or within `reclaim_window` past bars), confirming failed breakdown.
    - Exits (`-1`) strictly causally via structural/Wilder-ATR stop, trailing ATR stop,
      structural/ATR target, or `max_hold_bars` cap.
    """

    def __init__(
        self,
        lookback: int = 10,
        reclaim_window: int = 2,
        atr_period: int = 14,
        atr_stop_mult: float = 1.5,
        atr_target_mult: float = 2.5,
        max_hold_bars: int = 15,
        require_bullish_close: bool = True,
        **_extra: Any,
    ):
        lb = max(4, min(60, int(round(float(lookback)))))
        rw = max(1, min(5, int(round(float(reclaim_window)))))
        ap = max(5, int(round(float(atr_period))))
        sm = max(0.5, float(atr_stop_mult))
        tm = max(sm + 0.5, float(atr_target_mult))
        mh = max(3, int(round(float(max_hold_bars))))
        req_bull = bool(require_bullish_close)
        super().__init__(
            "Market Structure Sweep & Reclaim",
            {
                "lookback": lb,
                "reclaim_window": rw,
                "atr_period": ap,
                "atr_stop_mult": sm,
                "atr_target_mult": tm,
                "max_hold_bars": mh,
                "require_bullish_close": req_bull,
            },
        )
        self.lookback = lb
        self.reclaim_window = rw
        self.atr_period = ap
        self.atr_stop_mult = sm
        self.atr_target_mult = tm
        self.max_hold_bars = mh
        self.require_bullish_close = req_bull

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        n = len(df)
        signals = pd.Series(0, index=df.index, dtype=int)
        if n <= max(self.lookback, self.atr_period) + 2:
            return signals

        opens = df["open"].astype(float).to_numpy(dtype=np.float64)
        highs = df["high"].astype(float).to_numpy(dtype=np.float64)
        lows = df["low"].astype(float).to_numpy(dtype=np.float64)
        closes = df["close"].astype(float).to_numpy(dtype=np.float64)

        # Strictly prior swing extrema: bar i compares against [i-lookback .. i-1] ONLY.
        prior_swing_low = (
            df["low"].astype(float).rolling(window=self.lookback, min_periods=self.lookback).min().shift(1).to_numpy(dtype=np.float64)
        )
        prior_swing_high = (
            df["high"].astype(float).rolling(window=self.lookback, min_periods=self.lookback).max().shift(1).to_numpy(dtype=np.float64)
        )
        atr_arr = qind.atr(df, length=self.atr_period).to_numpy(dtype=np.float64)

        out = np.zeros(n, dtype=np.int64)
        in_pos = False
        entry_idx = -1
        entry_ref = 0.0
        entry_atr = 0.0
        stop_lvl = 0.0
        target_lvl = 0.0

        # Track most recent un-reclaimed breakdown sweep strictly in the past
        pending_sweep_idx = -1
        pending_sweep_level = np.nan
        pending_sweep_extreme = np.nan

        for i in range(n):
            pl = prior_swing_low[i]
            ph = prior_swing_high[i]
            a = atr_arr[i]
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            if not (math.isfinite(pl) and math.isfinite(ph) and math.isfinite(a) and a > 0.0 and math.isfinite(c)):
                continue

            if not in_pos:
                reclaimed = False
                sweep_extreme = l

                # Case A: Same-bar sweep below prior swing low + close reclaim back above it
                if l < pl and c > pl:
                    reclaimed = True
                    sweep_extreme = l
                    pending_sweep_idx = -1
                # Case B: Breakdown below prior swing low that has not yet reclaimed
                elif l < pl and c <= pl:
                    pending_sweep_idx = i
                    pending_sweep_level = pl
                    pending_sweep_extreme = l
                # Case C: Reclaim within `reclaim_window - 1` bars after a past breakdown sweep
                elif pending_sweep_idx >= 0:
                    age = i - pending_sweep_idx
                    if age <= self.reclaim_window - 1:
                        pending_sweep_extreme = min(pending_sweep_extreme, l)
                        if c > pending_sweep_level:
                            reclaimed = True
                            sweep_extreme = pending_sweep_extreme
                            pending_sweep_idx = -1
                    else:
                        pending_sweep_idx = -1

                bullish_ok = (c > o) if self.require_bullish_close else True
                if reclaimed and bullish_ok:
                    out[i] = 1
                    in_pos = True
                    entry_idx = i
                    entry_ref = c
                    entry_atr = a
                    stop_lvl = min(sweep_extreme - 0.25 * a, c - self.atr_stop_mult * a)
                    target_lvl = max(ph, c + self.atr_target_mult * a)
            else:
                if c > entry_ref + entry_atr:
                    stop_lvl = max(stop_lvl, c - self.atr_stop_mult * a)
                bars_held = i - entry_idx
                if c <= stop_lvl or c >= target_lvl or bars_held >= self.max_hold_bars:
                    out[i] = -1
                    in_pos = False
                    entry_idx = -1
                    pending_sweep_idx = -1

        return pd.Series(out, index=df.index, dtype=int)


def _parse_utc_epoch(raw: Any) -> Optional[float]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)) and math.isfinite(float(raw)):
        return float(raw)
    try:
        ts = pd.Timestamp(str(raw).strip())
        if pd.isna(ts):
            return None
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        else:
            ts = ts.tz_convert("UTC")
        return float(ts.timestamp())
    except Exception:
        return None


class HierarchicalTimeframeConfirmStrategy(BaseStrategy):
    """Strictly Causal Higher-Timeframe (`1d`) Trend Filter over Lower-Timeframe (`4h`/`60m`) Strategy.

    Alignment rule (zero lookahead):
    - When `available_at_utc` (or `bar_end_utc`) is present on BOTH daily bars and intraday bars,
      each intraday bar `i` only reads the latest closed daily bar `j` with
      `daily_available_at_utc[j] <= intraday_available_at_utc[i]`.
    - Otherwise falls back conservatively to strictly prior calendar date
      (`daily_date[j] < intraday_date[i][:10]`), guaranteeing same-day unclosed daily bars are NEVER read.
    - Blocks BUY (`+1 -> 0`) when the causal prior closed daily trend is not bullish;
      NEVER blocks risk exits (`-1`).
    """

    def __init__(
        self,
        base_strategy: BaseStrategy,
        daily_bars: List[Dict[str, Any]],
        *,
        daily_trend_ma: int = 20,
        daily_slow_ma: int = 50,
    ):
        super().__init__(
            f"{base_strategy.name} [1d+4h Causal Confirm]",
            {
                **(getattr(base_strategy, "params", {}) or {}),
                "daily_trend_ma": int(daily_trend_ma),
                "daily_slow_ma": int(daily_slow_ma),
                "timeframe_mode": "1d+4h",
            },
        )
        self.base_strategy = base_strategy
        self.daily_bars = [dict(b) for b in (daily_bars or [])]
        self.daily_trend_ma = max(5, int(daily_trend_ma))
        self.daily_slow_ma = max(self.daily_trend_ma + 5, int(daily_slow_ma))
        self.last_alignment_stats: Dict[str, Any] = {}

    def _compute_daily_regime(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, str]:
        if not self.daily_bars:
            empty_f = np.zeros(0, dtype=np.float64)
            return empty_f, np.zeros(0, dtype="<U10"), np.zeros(0, dtype=bool), "NONE"

        ddf = pd.DataFrame(self.daily_bars)
        ddf["date_key"] = ddf["date"].astype(str).str.slice(0, 10)
        ddf = ddf.sort_values("date_key").drop_duplicates(subset=["date_key"], keep="last").reset_index(drop=True)
        closes = pd.to_numeric(ddf["close"], errors="coerce").astype(float)
        ma_fast = qind.sma(closes, self.daily_trend_ma)
        ma_slow = qind.sma(closes, self.daily_slow_ma)
        # Warmup-honest causal trend regime: fail-closed (False) while ma_fast is NaN
        bull = (closes > ma_fast) & (ma_slow.isna() | (ma_fast >= ma_slow))
        bull_arr = bull.fillna(False).to_numpy(dtype=bool)
        date_keys = ddf["date_key"].to_numpy(dtype="<U10")

        avail_col = "available_at_utc" if "available_at_utc" in ddf.columns else ("bar_end_utc" if "bar_end_utc" in ddf.columns else None)
        avail_epochs = np.full(len(ddf), np.nan, dtype=np.float64)
        if avail_col is not None:
            for idx, val in enumerate(ddf[avail_col].tolist()):
                ep = _parse_utc_epoch(val)
                if ep is not None:
                    avail_epochs[idx] = ep
        mode = "AVAILABLE_AT_UTC" if (len(ddf) > 0 and np.isfinite(avail_epochs).all()) else "STRICT_PRIOR_SESSION_DATE"
        return avail_epochs, date_keys, bull_arr, mode

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        base_sig = self.base_strategy.generate_signals(df).fillna(0).astype(int)
        if df.empty or not self.daily_bars:
            self.last_alignment_stats = {
                "alignment_mode": "NONE",
                "daily_bars_count": len(self.daily_bars),
                "intraday_bars_count": len(df),
                "raw_buys": int((base_sig == 1).sum()),
                "confirmed_buys": 0,
                "filtered_buys": int((base_sig == 1).sum()),
            }
            out = base_sig.copy()
            out[out == 1] = 0
            return out

        daily_epochs, daily_dates, daily_bull, daily_mode = self._compute_daily_regime()
        n = len(df)

        # Check whether intraday df also carries UTC availability timestamps
        intra_avail_col = (
            "available_at_utc"
            if "available_at_utc" in df.columns
            else ("bar_end_utc" if "bar_end_utc" in df.columns else None)
        )
        intra_epochs = np.full(n, np.nan, dtype=np.float64)
        if daily_mode == "AVAILABLE_AT_UTC" and intra_avail_col is not None:
            for idx, val in enumerate(df[intra_avail_col].tolist()):
                ep = _parse_utc_epoch(val)
                if ep is not None:
                    intra_epochs[idx] = ep
        use_utc = daily_mode == "AVAILABLE_AT_UTC" and np.isfinite(intra_epochs).all()

        out_arr = base_sig.to_numpy(dtype=np.int64).copy()
        raw_buys = int(np.sum(out_arr == 1))
        confirmed_buys = 0
        matched_bars = 0

        if use_utc:
            # Latest daily bar whose available_at_utc <= intraday bar's available_at_utc
            positions = np.searchsorted(daily_epochs, intra_epochs, side="right") - 1
            for i in range(n):
                j = int(positions[i])
                if j >= 0:
                    matched_bars += 1
                    is_bull = bool(daily_bull[j])
                else:
                    is_bull = False
                if out_arr[i] == 1:
                    if is_bull:
                        confirmed_buys += 1
                    else:
                        out_arr[i] = 0
        else:
            # Strictly prior calendar date (`daily_date < intraday_date[:10]`) -> side="left" - 1
            intra_dates = np.array([str(x)[:10] for x in df["date"].tolist()], dtype="<U10")
            positions = np.searchsorted(daily_dates, intra_dates, side="left") - 1
            for i in range(n):
                j = int(positions[i])
                if j >= 0:
                    matched_bars += 1
                    is_bull = bool(daily_bull[j])
                else:
                    is_bull = False
                if out_arr[i] == 1:
                    if is_bull:
                        confirmed_buys += 1
                    else:
                        out_arr[i] = 0

        self.last_alignment_stats = {
            "alignment_mode": "AVAILABLE_AT_UTC" if use_utc else "STRICT_PRIOR_SESSION_DATE",
            "daily_bars_count": int(len(daily_dates)),
            "intraday_bars_count": n,
            "matched_intraday_bars": matched_bars,
            "raw_buys": raw_buys,
            "confirmed_buys": confirmed_buys,
            "filtered_buys": raw_buys - confirmed_buys,
        }
        return pd.Series(out_arr, index=df.index, dtype=int)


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
        "name_zh": "趋势跟踪与动量（均线交叉 / 短期动量 / TSMOM）",
        "primary_strategy_id": "ma_trend_cross",
        "strategy_ids": ["ma_trend_cross", "short_term_momentum", "tsmom_vol_target"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "机构资金信息渐进扩散与处置效应形成趋势与短期动量，经趋势过滤或波动率归一化可稳定跨周期风险敞口。",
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
        "name_zh": "放量突破、波动率压缩突破与量价共振",
        "primary_strategy_id": "squeeze_volatility_breakout",
        "strategy_ids": ["squeeze_volatility_breakout", "breakout_momentum", "price_volume_resonance"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "布林带收窄入肯特纳通道表征多空筹码收敛，放量突破或量价资金流共振反映增量资金打破均衡。",
    },
    {
        "family_id": "MEAN_REVERSION_MULTI_TF",
        "name_zh": "均值回归与多周期共振",
        "primary_strategy_id": "rsi_reversion",
        "strategy_ids": ["rsi_reversion", "rsi_ema_confluence"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "短期非理性抛售超卖后产生流动性补偿回归，可与收复确认或 EMA 共振对照评估接飞刀风险。",
    },
    {
        "family_id": "CHANLUN_STRUCTURE",
        "name_zh": "市场结构反转与缠论中枢策略",
        "primary_strategy_id": "structure_sweep_reclaim",
        "strategy_ids": ["structure_sweep_reclaim", "chanlun_resonance", "chanlun_structure"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "economic_thesis": "严格因果识别流动性扫损收复（Sweep & Reclaim）与确认分型成笔/中枢背驰拐点，严禁未来函数重绘。",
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


# Canonical 6 Core Research Families (Manual §5.2): all executable, causal, multi-TF capable.
CORE_6_RESEARCH_FAMILIES: List[Dict[str, Any]] = [
    {
        "family_id": "TREND_FOLLOWING",
        "name_zh": "1. 趋势跟踪 (Trend Following)",
        "primary_strategy_id": "ma_trend_cross",
        "strategy_ids": ["ma_trend_cross"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "快慢均线交叉配合可消融长期趋势过滤（use_trend_filter），验证趋势延续与震荡磨损边界。",
    },
    {
        "family_id": "SHORT_TERM_MOMENTUM",
        "name_zh": "2. 短期动量 (Short-Term Momentum)",
        "primary_strategy_id": "short_term_momentum",
        "strategy_ids": ["short_term_momentum", "tsmom_vol_target"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "3/5 根短窗 Wilder ATR 归一化动量，支持剔除隔夜跳空（exclude_overnight_gap）对照短期动量来源。",
    },
    {
        "family_id": "VOLATILITY_BREAKOUT",
        "name_zh": "3. 波动率突破 (Volatility Breakout)",
        "primary_strategy_id": "squeeze_volatility_breakout",
        "strategy_ids": ["squeeze_volatility_breakout", "breakout_momentum"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "布林-肯特纳波动率挤压后放量上破，支持挤压过滤与成交量确认双消融开关。",
    },
    {
        "family_id": "MEAN_REVERSION",
        "name_zh": "4. 均值回归 (Mean Reversion)",
        "primary_strategy_id": "rsi_reversion",
        "strategy_ids": ["rsi_reversion", "rsi_ema_confluence"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "统一 Wilder RSI 超卖均值回归，支持收复确认（require_reclaim）与多指标共振对比。",
    },
    {
        "family_id": "MARKET_STRUCTURE_REVERSAL",
        "name_zh": "5. 市场结构反转 (Market Structure Reversal)",
        "primary_strategy_id": "structure_sweep_reclaim",
        "strategy_ids": ["structure_sweep_reclaim", "chanlun_structure", "chanlun_resonance"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "严格因果前 N 根波段低点扫损后收盘收复（零未来偏移），配结构/Wilder ATR 止损止盈与持仓上限。",
    },
    {
        "family_id": "PRICE_VOLUME_RESONANCE",
        "name_zh": "6. 量价共振 (Price-Volume Resonance)",
        "primary_strategy_id": "price_volume_resonance",
        "strategy_ids": ["price_volume_resonance"],
        "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
        "supported_intervals": ["1d", "4h", "60m", "1d+4h"],
        "economic_thesis": "复现 momentum_resonance 均线/CMF/量比/RSI 多维共振入场，并补全 ATR 追踪止损、目标与最大持有期退出规则。",
    },
]


def get_available_strategies() -> Dict[str, Any]:
    return {
        "tsmom_vol_target": {
            "name": "TSMOM Vol-Target (波动率目标时序动量)",
            "description": "Moskowitz 时序动量经实现波动率缩放，兼顾跨周期趋势捕捉与高波熔断降仓",
            "class": TimeSeriesMomentumVolTargetStrategy,
            "family": "TREND_MOMENTUM",
            "research_family": "SHORT_TERM_MOMENTUM",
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
        "short_term_momentum": {
            "name": "Short-Term Momentum (3/5根短窗波动率动量)",
            "description": "3/5 根短周期 Wilder ATR 归一化动量，支持剔除隔夜跳空消融以检验纯日内与隔夜动量贡献",
            "class": ShortTermMomentumStrategy,
            "family": "TREND_MOMENTUM",
            "research_family": "SHORT_TERM_MOMENTUM",
            "economic_rationale": "短周期价格冲击与事件后资金延续往往在 3–5 根窗口内释放，经 Wilder ATR 归一化并隔离高波尾部可衡量短期动量扣除真实摩擦后的净边际。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "短窗归一化动量上穿 entry_z 且 Wilder ATR% 低于上限，次根开盘成交。",
            "invalidation_conditions": "短窗动量回落跌破 exit_z、波动率突破熔断上限或高换手摩擦侵蚀净期望。",
            "param_bounds": {
                "mom_period": [2, 15],
                "vol_window": [5, 30],
                "entry_z": [0.20, 2.00],
                "exit_z": [-1.00, 0.30],
                "max_atr_pct": [0.02, 0.20],
            },
            "default_params": {
                "mom_period": 5,
                "vol_window": 14,
                "entry_z": 0.65,
                "exit_z": -0.15,
                "exclude_overnight_gap": False,
                "max_atr_pct": 0.08,
            },
        },
        "ma_trend_cross": {
            "name": "MA Trend Cross (均线趋势策略)",
            "description": "快慢双均线交叉结合可消融长期趋势过滤（use_trend_filter），经典的稳健趋势跟踪模型",
            "class": MaTrendCrossStrategy,
            "family": "TREND_MOMENTUM",
            "research_family": "TREND_FOLLOWING",
            "economic_rationale": "跟踪机构资金中期趋势形成与扩散过程，截断亏损、让趋势利润奔跑。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "快线上穿慢线且站稳长期趋势均线上方（可消融），次根 K 线开盘成交。",
            "invalidation_conditions": "长期无趋势窄幅震荡市反复磨损导致成本后净期望转负。",
            "param_bounds": {
                "fast_period": [5, 25],
                "slow_period": [20, 60],
                "trend_period": [60, 200],
            },
            "default_params": {
                "fast_period": 10,
                "slow_period": 30,
                "trend_period": 100,
                "use_trend_filter": True,
            },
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
            "description": "布林带收敛于肯特纳通道后的放量突破释放，支持挤压与量能双消融检验",
            "class": VolatilitySqueezeBreakoutStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "research_family": "VOLATILITY_BREAKOUT",
            "economic_rationale": "低波动收敛期筹码换手充分，伴随成交量放大的通道突破往往启动新一轮波动率扩张行情。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "近 6 根内出现布林-肯特纳波动率挤压且放量上破上轨（均支持消融对照），次根开盘成交。",
            "invalidation_conditions": "收盘跌回中轨均线下方或假突破高滑点侵蚀净收益。",
            "param_bounds": {
                "squeeze_window": [12, 30],
                "kc_mult": [1.1, 2.2],
                "vol_mult": [1.0, 1.8],
            },
            "default_params": {
                "squeeze_window": 20,
                "kc_mult": 1.5,
                "vol_mult": 1.15,
                "require_squeeze": True,
                "require_volume_confirm": True,
            },
        },
        "breakout_momentum": {
            "name": "Breakout Momentum (唐奇安通道放量突破)",
            "description": "N日高点放量突破建仓，配合唐奇安下轨保护性平仓",
            "class": BreakoutMomentumStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "research_family": "VOLATILITY_BREAKOUT",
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
        "price_volume_resonance": {
            "name": "Price-Volume Resonance (量价资金流共振完整闭环)",
            "description": "复现 momentum_resonance 均线/CMF/量比/Wilder RSI 入场逻辑，补全 ATR 追踪止损、目标止盈与最大持有期退出",
            "class": PriceVolumeResonanceStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "research_family": "PRICE_VOLUME_RESONANCE",
            "economic_rationale": "上升趋势中价格站稳快慢均线、资金流 CMF 转正且量比温和放大代表量价齐升，但必须配齐显式风控与时间退出才可完整回测验真。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "收盘 > 快线 > 慢线、CMF >= cmf_min、5/20量比达标、Wilder RSI 处于健康多头区且近 5 根为正，次根开盘成交。",
            "invalidation_conditions": "触发 Wilder ATR 止损/追踪止损、收盘跌破快线、资金流与动能衰减或达到 max_hold_bars 自动平仓。",
            "param_bounds": {
                "fast_ma": [8, 35],
                "slow_ma": [25, 120],
                "cmf_min": [-0.05, 0.15],
                "vol_ratio_min": [0.80, 1.60],
                "rsi_min": [40.0, 60.0],
                "rsi_max": [65.0, 85.0],
                "atr_stop_mult": [1.0, 3.5],
                "atr_target_mult": [2.0, 6.0],
                "max_hold_bars": [5, 60],
            },
            "default_params": {
                "fast_ma": 20,
                "slow_ma": 50,
                "cmf_min": 0.03,
                "vol_ratio_min": 1.05,
                "rsi_min": 50.0,
                "rsi_max": 74.0,
                "atr_stop_mult": 2.0,
                "atr_target_mult": 3.5,
                "max_hold_bars": 20,
                "require_cmf": True,
                "require_vol_confirm": True,
            },
        },
        "rsi_ema_confluence": {
            "name": "RSI + EMA Confluence (多周期超卖共振计分卡)",
            "description": "主条件 RSI 超卖/超买区（3分）+ 窗口内 EMA 均线金叉/死叉确认（2分），总分>=5 触发",
            "class": RsiEmaConfluenceStrategy,
            "family": "MEAN_REVERSION_MULTI_TF",
            "research_family": "MEAN_REVERSION",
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
            "description": "统一 Wilder RSI 均值回归，支持收复确认（require_reclaim）对照",
            "class": RsiReversionStrategy,
            "family": "MEAN_REVERSION_MULTI_TF",
            "research_family": "MEAN_REVERSION",
            "economic_rationale": "流动性冲击引发短期价格偏离均值后的流动性补偿反转。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "Wilder RSI 下穿超卖线（或收复超卖线）后于次根开盘买入，上穿超买线卖出。",
            "invalidation_conditions": "基本面恶化引发持续单边阴跌突破硬止损。",
            "param_bounds": {
                "rsi_period": [7, 21],
                "oversold": [22.0, 40.0],
                "overbought": [60.0, 80.0],
            },
            "default_params": {
                "rsi_period": 14,
                "oversold": 32.0,
                "overbought": 65.0,
                "require_reclaim": False,
            },
        },
        "structure_sweep_reclaim": {
            "name": "Structure Sweep & Reclaim (流动性扫损收复反转)",
            "description": "严格因果识别下破前 N 根波段低点后的收盘收复（零未来函数），配结构/Wilder ATR 止损止盈与持仓上限",
            "class": StructureSweepReclaimStrategy,
            "family": "CHANLUN_STRUCTURE",
            "research_family": "MARKET_STRUCTURE_REVERSAL",
            "economic_rationale": "止损单密集区被瞬时击穿后若收盘迅速收回前低之上，表明下破缺乏持续卖压、空头陷阱形成短期结构性反转机会。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "4h", "240m", "60m", "1h"],
            "risk_budget_pct": 1.0,
            "execution_conditions": "严格取 [i-lookback : i] 前置波段低点，下探破低后于窗口内收盘重回前低之上，次根开盘成交。",
            "invalidation_conditions": "收盘跌破扫损极低/ATR 结构止损、触及目标位或超过 max_hold_bars 自动平仓。",
            "param_bounds": {
                "lookback": [4, 40],
                "reclaim_window": [1, 5],
                "atr_period": [7, 21],
                "atr_stop_mult": [0.8, 3.5],
                "atr_target_mult": [1.2, 5.0],
                "max_hold_bars": [3, 40],
            },
            "default_params": {
                "lookback": 10,
                "reclaim_window": 2,
                "atr_period": 14,
                "atr_stop_mult": 1.5,
                "atr_target_mult": 2.5,
                "max_hold_bars": 15,
                "require_bullish_close": True,
            },
        },
        "chanlun_structure": {
            "name": "Chanlun Structure (缠论 1B/2B/3B 与中枢突破)",
            "description": "严格零未来函数逐根推进：识别缠论确认分型/新笔/中枢与背驰买卖点，支持实用与严格五K口径",
            "class": ChanlunStructureStrategy,
            "family": "CHANLUN_STRUCTURE",
            "research_family": "MARKET_STRUCTURE_REVERSAL",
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
            "research_family": "MARKET_STRUCTURE_REVERSAL",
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


def _enrich_family_entries(raw_families: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    catalog = get_available_strategies()
    out: List[Dict[str, Any]] = []
    for fam in raw_families:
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


def list_strategy_families() -> List[Dict[str, Any]]:
    """Return the 8 canonical strategy families enriched with their registered strategy specs."""
    return _enrich_family_entries(STRATEGY_FAMILY_CATALOG)


def list_core_research_families() -> List[Dict[str, Any]]:
    """Return the 6 core research families (Manual §5.2) enriched with executable StrategySpecs."""
    return _enrich_family_entries(CORE_6_RESEARCH_FAMILIES)
