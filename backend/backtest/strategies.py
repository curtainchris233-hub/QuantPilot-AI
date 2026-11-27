from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from strategy_lab.indicators import causal_rsi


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


class MaTrendCrossStrategy(BaseStrategy):
    """
    Moving Average Trend Cross Strategy with Trend Filter:
    - BUY when Fast MA crosses above Slow MA AND Close > Trend MA
    - SELL when Fast MA crosses below Slow MA
    """

    def __init__(self, fast_period: int = 10, slow_period: int = 30, trend_period: int = 100):
        super().__init__("MA Trend Cross", {"fast": fast_period, "slow": slow_period, "trend": trend_period})
        self.fast_period = max(2, int(fast_period))
        self.slow_period = max(self.fast_period + 1, int(slow_period))
        self.trend_period = max(10, int(trend_period))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        ma_fast = closes.rolling(window=self.fast_period, min_periods=self.fast_period).mean()
        ma_slow = closes.rolling(window=self.slow_period, min_periods=self.slow_period).mean()
        # Strictly causal warmup: min_periods depends ONLY on configured parameters, NEVER on len(closes)!
        min_trend = min(self.trend_period, max(20, self.slow_period))
        ma_trend = closes.rolling(window=self.trend_period, min_periods=min_trend).mean()

        signals = pd.Series(0, index=df.index, dtype=int)
        cross_up = (ma_fast > ma_slow) & (ma_fast.shift(1) <= ma_slow.shift(1)) & (closes > ma_trend)
        cross_down = (ma_fast < ma_slow) & (ma_fast.shift(1) >= ma_slow.shift(1))

        signals[cross_up] = 1
        signals[cross_down] = -1
        return signals


class RsiReversionStrategy(BaseStrategy):
    """
    RSI Mean Reversion Strategy:
    - BUY when causal flat-safe RSI drops below oversold threshold (default 32)
    - SELL when RSI rebounds above take-profit threshold (default 65)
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
        rsi = causal_rsi(df["close"], period=self.rsi_period, method="sma")

        signals = pd.Series(0, index=df.index, dtype=int)
        buy_cond = (rsi < self.oversold) & (rsi.shift(1) >= self.oversold)
        sell_cond = (rsi > self.overbought) & (rsi.shift(1) <= self.overbought)

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class BreakoutMomentumStrategy(BaseStrategy):
    """
    Donchian Channel Breakout Strategy:
    - BUY on N-bar high breakout with above-average volume
    - SELL on M-bar low breakdown
    """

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


class QuantPilot3DMultiFactorStrategy(BaseStrategy):
    """
    Trend Momentum & Realized Volatility Regime Filter Strategy (`3d_multi_factor`):
    Combines dual-horizon trend alignment with frequency-aware annualized volatility gating.
    """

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


class RsiEmaConfluenceStrategy(BaseStrategy):
    """
    Confluence-Card RSI + EMA Crossover Strategy (windowed confirmation).
    """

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


class ChanlunStructureStrategy(BaseStrategy):
    """
    Strictly Zero-Lookahead Chanlun Structural Strategy (1B/2B/3B & Zhongshu Breakout).

    Evaluates `analyze_chanlun(raw_bars[:i+1])` causally on a rolling history window at each bar
    so backtest signals at bar `i` are 100% identical to what `/trend` historical replay sees at `cutoff_index=i`.
    """

    def __init__(
        self,
        lookback_window: int = 160,
        signal_fresh_bars: int = 3,
        allow_zhongshu_breakout: bool = True,
    ):
        super().__init__(
            "Chanlun Structure (缠论买卖点与中枢突破)",
            {
                "lookback_window": lookback_window,
                "signal_fresh_bars": signal_fresh_bars,
                "allow_zhongshu_breakout": allow_zhongshu_breakout,
            },
        )
        self.lookback_window = max(60, int(lookback_window))
        self.signal_fresh_bars = max(1, int(signal_fresh_bars))
        self.allow_zhongshu_breakout = bool(allow_zhongshu_breakout)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        from trend.chanlun import analyze_chanlun

        n = len(df)
        signals = pd.Series(0, index=df.index, dtype=int)
        if n < 35:
            return signals

        raw_bars: List[Dict[str, Any]] = []
        for idx in range(n):
            row = df.iloc[idx]
            lbl = _format_bar_label(row, idx)
            raw_bars.append(
                {
                    "time": row.get("time", lbl),
                    "label": lbl,
                    "date": lbl[:10],
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume", 0.0) or 0.0),
                }
            )

        warmup = 30
        prev_above_zg = False
        prev_below_zd = False
        seen_signal_keys: set[tuple[str, str]] = set()

        for i in range(warmup, n):
            start = max(0, i + 1 - self.lookback_window)
            window_bars = raw_bars[start : i + 1]
            res = analyze_chanlun(window_bars, orderflow_events=())
            win_len = len(res["bars"])
            if win_len < 15:
                continue

            last_bar = res["bars"][-1]
            last_close = float(last_bar["close"])
            dif = float(last_bar.get("dif", 0.0))
            dea = float(last_bar.get("dea", 0.0))

            fired = 0
            for sig in reversed(res["signals"]):
                age = (win_len - 1) - int(sig["bar_idx"])
                if age > max(self.signal_fresh_bars, 6):
                    break
                sig_key = (str(sig["code"]), str(sig["label"]))
                if sig_key in seen_signal_keys:
                    continue
                seen_signal_keys.add(sig_key)
                if age <= self.signal_fresh_bars + 3:
                    if sig["side"] == "BUY":
                        fired = 1
                        break
                    if sig["side"] == "SELL":
                        fired = -1
                        break

            zs_list = res["zhongshu"]
            if zs_list:
                latest_zs = zs_list[-1]
                zg = float(latest_zs["zg"])
                zd = float(latest_zs["zd"])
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
    """
    Strict Multi-Filter Chanlun Resonance Strategy (`chanlun_resonance`).
    Combines causal Chanlun 1B/2B/3B signals with MA60 trend alignment so live bots,
    shadow sessions, and backtests share the exact same verifiable strategy class.
    """

    def __init__(self, lookback_window: int = 160, signal_fresh_bars: int = 3, ma_filter_period: int = 60):
        super().__init__(
            lookback_window=lookback_window,
            signal_fresh_bars=signal_fresh_bars,
            allow_zhongshu_breakout=True,
        )
        self.name = "Chanlun Multi-Filter Resonance"
        self.ma_filter_period = max(20, int(ma_filter_period))
        self.params["ma_filter_period"] = self.ma_filter_period

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        base_sig = super().generate_signals(df)
        closes = df["close"].astype(float)
        ma_f = closes.rolling(window=self.ma_filter_period, min_periods=min(30, self.ma_filter_period)).mean()
        out = base_sig.copy()
        # Require price >= MA filter (or reclaiming within 2%) for BUY entries; never block SELL exits
        block_buy = (out == 1) & ma_f.notna() & (closes < ma_f * 0.98)
        out[block_buy] = 0
        return out


def get_available_strategies() -> Dict[str, Any]:
    return {
        "chanlun_structure": {
            "name": "Chanlun Structure (缠论 1B/2B/3B 与中枢突破)",
            "description": "严格零未来函数逐根推进：识别缠论确认分型/新笔/中枢与背驰买卖点，兼顾中枢上沿突破确认",
            "class": ChanlunStructureStrategy,
            "family": "CHANLUN_STRUCTURE",
            "economic_rationale": "利用中枢筹码密集成交区的动力学背驰与突破回踩结构，捕捉多空力量衰竭后的高赔率拐点。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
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
            },
        },
        "chanlun_resonance": {
            "name": "Chanlun Resonance (缠论趋势均线共振)",
            "description": "缠论确认买卖点叠加中长期均线趋势过滤，统一回测、影子盘与机器人策略逻辑",
            "class": ChanlunResonanceStrategy,
            "family": "CHANLUN_STRUCTURE",
            "economic_rationale": "在缠论微观结构买点基础上叠加中周期趋势均线过滤，规避单边下跌趋势中的逆势早抄底。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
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
            },
        },
        "rsi_ema_confluence": {
            "name": "RSI + EMA Confluence (多条件共振计分卡)",
            "description": "主条件 RSI 超卖/超买区（3分）+ 窗口内 EMA 均线金叉/死叉确认（2分），总分>=5 触发",
            "class": RsiEmaConfluenceStrategy,
            "family": "MEAN_REVERSION_CONFLUENCE",
            "economic_rationale": "短期过度抛售后的均值回归需等待短期动量均线拐头确认，减少下跌中继接飞刀风险。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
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
        "3d_multi_factor": {
            "name": "QuantPilot Trend & Low-Vol Factor (趋势动量与低波过滤)",
            "description": "双均线多头排列叠加按周期自适应的年化实现波动率上限过滤，高波动自动避险退出",
            "class": QuantPilot3DMultiFactorStrategy,
            "family": "TREND_LOW_VOL",
            "economic_rationale": "利用中短期趋势动量溢价与低波动率异象（波动率飙升往往伴随尾部回撤与流动性枯竭）。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "价格上穿快线且快线位于 MA50 上方、年化实现波动率低于阈值，次根开盘执行。",
            "invalidation_conditions": "跌破快线或年化波动率突破风险上限。",
            "param_bounds": {
                "fast_trend": [8, 30],
                "vol_window": [10, 40],
            },
            "default_params": {"fast_trend": 15, "vol_window": 20},
        },
        "ma_trend_cross": {
            "name": "MA Trend Cross (均线趋势策略)",
            "description": "快慢双均线交叉结合长期趋势过滤，经典的稳健趋势跟踪模型",
            "class": MaTrendCrossStrategy,
            "family": "TREND_FOLLOWING",
            "economic_rationale": "跟踪机构资金中期趋势形成与扩散过程，截断亏损、让趋势利润奔跑。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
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
        "rsi_reversion": {
            "name": "RSI Mean Reversion (超买超卖均值回归)",
            "description": "捕捉恐慌超卖反弹与高位止盈的震荡收敛策略",
            "class": RsiReversionStrategy,
            "family": "MEAN_REVERSION",
            "economic_rationale": "流动性冲击引发短期价格偏离均值后的流动性补偿反转。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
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
        "breakout_momentum": {
            "name": "Breakout Momentum (唐奇安通道放量突破)",
            "description": "N日高点放量突破建仓，配合唐奇安下轨保护性平仓",
            "class": BreakoutMomentumStrategy,
            "family": "VOLATILITY_VOLUME_BREAKOUT",
            "economic_rationale": "波动率收敛后的箱体上沿放量突破反映增量资金定价共识。",
            "applicable_markets": ["CN", "HK", "US", "CRYPTO"],
            "supported_intervals": ["1d", "60m"],
            "risk_budget_pct": 1.25,
            "execution_conditions": "收盘突破前 N 根最高价且成交量高于均量，次根开盘成交。",
            "invalidation_conditions": "假突破频发或高滑点侵蚀突破净期望。",
            "param_bounds": {
                "breakout_period": [10, 40],
                "exit_period": [5, 20],
            },
            "default_params": {"breakout_period": 20, "exit_period": 10},
        },
    }
