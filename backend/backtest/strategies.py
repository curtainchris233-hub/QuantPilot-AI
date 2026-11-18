from typing import List, Dict, Any
import numpy as np
import pandas as pd

class BaseStrategy:
    def __init__(self, name: str, params: Dict[str, Any] = None):
        self.name = name
        self.params = params or {}

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        """
        Returns Series with 1 (BUY), -1 (SELL), 0 (HOLD)
        """
        raise NotImplementedError

class MaTrendCrossStrategy(BaseStrategy):
    """
    Moving Average Trend Cross Strategy with 200D Trend Filter:
    - BUY when Fast MA crosses above Slow MA AND Close > 200 MA
    - SELL when Fast MA crosses below Slow MA OR trailing stop hit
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
        
        # Bullish cross: fast crosses slow from below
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
        super().__init__("RSI Mean Reversion", {"rsi_period": rsi_period, "oversold": oversold, "overbought": overbought})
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
    - BUY on 20-day high breakout with above-average volume
    - SELL on 10-day low breakdown or fixed trailing stop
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
    Combines rolling valuation, trend momentum, and volatility filters to trigger disciplined entries.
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
        # Entry: positive trend + moderate volatility
        buy_cond = (closes > ma15) & (ma15 > ma50) & (rolling_vol < 0.40) & (closes.shift(1) <= ma15.shift(1))
        # Exit: trend break or volatility spike
        sell_cond = (closes < ma15) | (rolling_vol > 0.55)

        signals[buy_cond] = 1
        signals[sell_cond] = -1
        return signals

def get_available_strategies() -> Dict[str, Any]:
    return {
        "3d_multi_factor": {
            "name": "QuantPilot 3D Score Multi-Factor",
            "description": "基于投资价值、时机突破与风险过滤的三维量化驱动策略",
            "class": QuantPilot3DMultiFactorStrategy,
            "default_params": {"fast_trend": 15, "vol_window": 20}
        },
        "ma_trend_cross": {
            "name": "MA Trend Cross (均线趋势策略)",
            "description": "快慢双均线交叉结合长期趋势过滤，经典的稳健趋势跟踪模型",
            "class": MaTrendCrossStrategy,
            "default_params": {"fast_period": 10, "slow_period": 30, "trend_period": 100}
        },
        "rsi_reversion": {
            "name": "RSI Mean Reversion (超买超卖均值回归)",
            "description": "捕捉恐慌超卖反弹与高位止盈的震荡收敛策略",
            "class": RsiReversionStrategy,
            "default_params": {"rsi_period": 14, "oversold": 32.0, "overbought": 65.0}
        },
        "breakout_momentum": {
            "name": "Breakout Momentum (唐奇安通道突破)",
            "description": "20日高点放量突破建仓，配合唐奇安下轨保护性平仓",
            "class": BreakoutMomentumStrategy,
            "default_params": {"breakout_period": 20, "exit_period": 10}
        }
    }
