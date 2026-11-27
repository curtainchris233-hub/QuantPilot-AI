from typing import List, Dict, Any, Optional
import numpy as np
import pandas as pd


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
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.trend_period = trend_period

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"]
        ma_fast = closes.rolling(window=self.fast_period).mean()
        ma_slow = closes.rolling(window=self.slow_period).mean()
        ma_trend = closes.rolling(window=min(len(closes), self.trend_period)).mean()

        signals = pd.Series(0, index=df.index)
        cross_up = (ma_fast > ma_slow) & (ma_fast.shift(1) <= ma_slow.shift(1)) & (closes > ma_trend)
        cross_down = (ma_fast < ma_slow) & (ma_fast.shift(1) >= ma_slow.shift(1))

        signals[cross_up] = 1
        signals[cross_down] = -1
        return signals


class RsiReversionStrategy(BaseStrategy):
    """
    RSI Mean Reversion Strategy:
    - BUY when RSI drops below oversold threshold (default 32)
    - SELL when RSI rebounds above take-profit threshold (default 65)
    """

    def __init__(self, rsi_period: int = 14, oversold: float = 32.0, overbought: float = 65.0):
        super().__init__(
            "RSI Mean Reversion",
            {"rsi_period": rsi_period, "oversold": oversold, "overbought": overbought},
        )
        self.rsi_period = rsi_period
        self.oversold = oversold
        self.overbought = overbought

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"]
        delta = closes.diff()
        gain = (delta.where(delta > 0, 0.0)).rolling(window=self.rsi_period).mean()
        loss = (-delta.where(delta < 0, 0.0)).rolling(window=self.rsi_period).mean()
        rs = gain / (loss + 1e-9)
        rsi = 100.0 - (100.0 / (1.0 + rs))

        signals = pd.Series(0, index=df.index)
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
        self.breakout_period = breakout_period
        self.exit_period = exit_period

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        highs = df["high"].rolling(window=self.breakout_period).max().shift(1)
        lows = df["low"].rolling(window=self.exit_period).min().shift(1)
        volumes = df["volume"]
        vol_ma = volumes.rolling(window=self.breakout_period).mean()

        signals = pd.Series(0, index=df.index)
        buy_cond = (df["close"] > highs) & (volumes > vol_ma)
        sell_cond = df["close"] < lows

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class QuantPilot3DMultiFactorStrategy(BaseStrategy):
    """
    QuantPilot 3D Score Driven Strategy:
    Combines rolling trend momentum and volatility filters to trigger disciplined entries.
    """

    def __init__(self, fast_trend: int = 15, vol_window: int = 20):
        super().__init__("QuantPilot 3D Score Strategy", {"fast_trend": fast_trend, "vol_window": vol_window})
        self.fast_trend = fast_trend
        self.vol_window = vol_window

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"]
        ma15 = closes.rolling(window=self.fast_trend).mean()
        ma50 = closes.rolling(window=50).mean()

        returns = closes.pct_change()
        rolling_vol = returns.rolling(window=self.vol_window).std() * np.sqrt(252)

        signals = pd.Series(0, index=df.index)
        buy_cond = (closes > ma15) & (ma15 > ma50) & (rolling_vol < 0.40) & (closes.shift(1) <= ma15.shift(1))
        sell_cond = (closes < ma15) | (rolling_vol > 0.55)

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals


class RsiEmaConfluenceStrategy(BaseStrategy):
    """
    Confluence-Card RSI + EMA Crossover Strategy (windowed confirmation).

    Inspired by multi-rule confluence scorecards (`Primary` 3 pts + `Secondary` 2 pts >= 5 pts),
    upgraded with a rolling confirmation window (`confirm_window`) so oversold mean-reversion
    followed by EMA momentum turnaround actually fires cleanly instead of requiring simultaneous
    single-bar mutual exclusion.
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
        self.rsi_period = int(rsi_period)
        self.rsi_oversold = float(rsi_oversold)
        self.rsi_overbought = float(rsi_overbought)
        self.ema_fast = int(ema_fast)
        self.ema_slow = int(ema_slow)
        self.confirm_window = max(1, int(confirm_window))

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        closes = df["close"].astype(float)
        delta = closes.diff()
        gain = delta.where(delta > 0, 0.0).ewm(alpha=1.0 / max(1, self.rsi_period), adjust=False).mean()
        loss = (-delta.where(delta < 0, 0.0)).ewm(alpha=1.0 / max(1, self.rsi_period), adjust=False).mean()
        rs = gain / (loss + 1e-9)
        rsi = 100.0 - (100.0 / (1.0 + rs))

        ema_f = closes.ewm(span=self.ema_fast, adjust=False).mean()
        ema_s = closes.ewm(span=self.ema_slow, adjust=False).mean()

        cross_up = (ema_f > ema_s) & (ema_f.shift(1) <= ema_s.shift(1))
        cross_dn = (ema_f < ema_s) & (ema_f.shift(1) >= ema_s.shift(1))

        # Primary (3 pts): RSI dipped into oversold/overbought zone within recent window
        recent_oversold = (rsi <= self.rsi_oversold).rolling(window=self.confirm_window, min_periods=1).max() > 0
        recent_overbought = (rsi >= self.rsi_overbought).rolling(window=self.confirm_window, min_periods=1).max() > 0

        # Secondary (2 pts): EMA bullish cross or reclaim above rising fast EMA
        recent_cross_up = cross_up.rolling(window=self.confirm_window, min_periods=1).max() > 0
        recent_cross_dn = cross_dn.rolling(window=self.confirm_window, min_periods=1).max() > 0
        reclaim_up = (closes > ema_f) & (closes.shift(1) <= ema_f.shift(1)) & (ema_f >= ema_f.shift(1))
        reclaim_dn = (closes < ema_f) & (closes.shift(1) >= ema_f.shift(1)) & (ema_f <= ema_f.shift(1))

        buy_score = recent_oversold.astype(int) * 3 + (recent_cross_up | reclaim_up).astype(int) * 2
        sell_score = recent_overbought.astype(int) * 3 + (recent_cross_dn | reclaim_dn).astype(int) * 2

        signals = pd.Series(0, index=df.index)
        warmup = max(self.rsi_period, self.ema_slow) + 2
        buy_trigger = (buy_score >= 5) & (buy_score.shift(1).fillna(0) < 5)
        sell_trigger = (sell_score >= 5) & (sell_score.shift(1).fillna(0) < 5)

        signals[buy_trigger] = 1
        signals[sell_trigger] = -1
        signals.iloc[:warmup] = 0
        return signals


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
        signals = pd.Series(0, index=df.index)
        if n < 35:
            return signals

        # Convert DataFrame once into clean bar dicts
        raw_bars: List[Dict[str, Any]] = []
        for idx in range(n):
            row = df.iloc[idx]
            d_val = row["date"]
            d_str = d_val.strftime("%Y-%m-%d") if hasattr(d_val, "strftime") else str(d_val)[:10]
            raw_bars.append(
                {
                    "time": d_str,
                    "label": d_str,
                    "date": d_str,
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
            # 1. Check freshly confirmed Chanlun 1B/2B/3B or 1S/2S/3S signals
            for sig in reversed(res["signals"]):
                age = (win_len - 1) - int(sig["bar_idx"])
                if age > self.signal_fresh_bars:
                    break
                sig_key = (str(sig["code"]), str(sig["label"]))
                if sig_key in seen_signal_keys:
                    continue
                seen_signal_keys.add(sig_key)
                if sig["side"] == "BUY":
                    fired = 1
                    break
                if sig["side"] == "SELL":
                    fired = -1
                    break

            # 2. Zhongshu breakout / breakdown confirmation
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


def get_available_strategies() -> Dict[str, Any]:
    return {
        "chanlun_structure": {
            "name": "Chanlun Structure (缠论 1B/2B/3B 与中枢突破)",
            "description": "严格零未来函数逐根推进：识别缠论确认分型/新笔/中枢与背驰买卖点，兼顾中枢上沿突破确认",
            "class": ChanlunStructureStrategy,
            "default_params": {
                "lookback_window": 160,
                "signal_fresh_bars": 3,
                "allow_zhongshu_breakout": True,
            },
        },
        "rsi_ema_confluence": {
            "name": "RSI + EMA Confluence (多条件共振计分卡)",
            "description": "主条件 RSI 超卖/超买区（3分）+ 窗口内 EMA 均线金叉/死叉确认（2分），总分>=5 触发",
            "class": RsiEmaConfluenceStrategy,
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
            "name": "QuantPilot 3D Score Multi-Factor",
            "description": "基于投资价值、时机突破与风险过滤的三维量化驱动策略",
            "class": QuantPilot3DMultiFactorStrategy,
            "default_params": {"fast_trend": 15, "vol_window": 20},
        },
        "ma_trend_cross": {
            "name": "MA Trend Cross (均线趋势策略)",
            "description": "快慢双均线交叉结合长期趋势过滤，经典的稳健趋势跟踪模型",
            "class": MaTrendCrossStrategy,
            "default_params": {"fast_period": 10, "slow_period": 30, "trend_period": 100},
        },
        "rsi_reversion": {
            "name": "RSI Mean Reversion (超买超卖均值回归)",
            "description": "捕捉恐慌超卖反弹与高位止盈的震荡收敛策略",
            "class": RsiReversionStrategy,
            "default_params": {"rsi_period": 14, "oversold": 32.0, "overbought": 65.0},
        },
        "breakout_momentum": {
            "name": "Breakout Momentum (唐奇安通道突破)",
            "description": "20日高点放量突破建仓，配合唐奇安下轨保护性平仓",
            "class": BreakoutMomentumStrategy,
            "default_params": {"breakout_period": 20, "exit_period": 10},
        },
    }
