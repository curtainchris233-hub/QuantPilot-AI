"""Unified Strategy Registry & Built-in Quantitative Strategies.

All strategies obey the strict zero-lookahead contract:
`generate_weights(data_map, params)` computes target weights at bar `t` using ONLY
observations `[0 .. t]`. The backtest engine shifts weights by +1 bar (`shift(1)`)
before execution so signals generated on close `t` trade on bar `t+1`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class StrategySpec:
    strategy_id: str
    name: str
    category: str
    description: str
    warmup_bars: int
    default_params: Dict[str, Any]
    param_schema: List[Dict[str, Any]]
    generator: Callable[[Dict[str, pd.DataFrame], Dict[str, Any]], Dict[str, pd.Series]]
    notes: List[str] = field(default_factory=list)


def _validate_int(params: Dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    v = params.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"参数 {key} 必须为整数，收到 {v!r}")
    iv = int(v)
    if iv < lo or iv > hi:
        raise ValueError(f"参数 {key}={iv} 超出有效范围 [{lo}, {hi}]")
    return iv


def _validate_float(params: Dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    v = params.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"参数 {key} 必须为数值，收到 {v!r}")
    fv = float(v)
    if fv < lo or fv > hi:
        raise ValueError(f"参数 {key}={fv} 超出有效范围 [{lo}, {hi}]")
    return fv


# ============================================================================
# 1. Three-Dimensional Score-Driven Strategy (Flagship Orchestration Strategy)
# ============================================================================
def _gen_score_driven(data_map: Dict[str, pd.DataFrame], params: Dict[str, Any]) -> Dict[str, pd.Series]:
    entry_timing_min = _validate_float(params, "entry_timing_min", 62.0, 30.0, 95.0)
    max_risk_score = _validate_float(params, "max_risk_score", 62.0, 20.0, 95.0)
    min_quality_score = _validate_float(params, "min_quality_score", 55.0, 20.0, 95.0)

    raw_scores: Dict[str, pd.Series] = {}
    eligible_masks: Dict[str, pd.Series] = {}

    for sym, df in data_map.items():
        c = df["close"].astype(float)
        v = df["volume"].astype(float)
        rets = c.pct_change()

        # Rolling point-in-time Quality Proxy (60D Sharpe / Trend Efficiency — zero lookahead)
        roll_mean_60 = rets.rolling(60, min_periods=60).mean() * 252.0
        roll_vol_60 = rets.rolling(60, min_periods=60).std(ddof=1) * np.sqrt(252.0)
        sharpe_60 = (roll_mean_60 / roll_vol_60.replace(0.0, np.nan)).clip(-2.0, 3.0)
        quality_proxy = ((sharpe_60 + 1.0) / 3.5 * 80.0 + 15.0).clip(0.0, 100.0)

        # Rolling point-in-time Timing Score (MA20/MA60 + 20D Momentum + RSI14 + Volume Ratio)
        ma20 = c.rolling(20, min_periods=20).mean()
        ma60 = c.rolling(60, min_periods=60).mean()
        ret20 = c.pct_change(20)
        delta = c.diff()
        gain = delta.clip(lower=0.0).rolling(14, min_periods=14).mean()
        loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=14).mean()
        rs = gain / loss.replace(0.0, np.nan)
        rsi = (100.0 - 100.0 / (1.0 + rs)).where(loss != 0.0, 100.0)
        vol_ratio = (v.rolling(5, min_periods=5).mean() / v.rolling(20, min_periods=20).mean().replace(0.0, np.nan)).fillna(1.0)

        timing_score = (
            25.0 * (c > ma20).astype(float)
            + 20.0 * (ma20 > ma60).astype(float)
            + ((ret20.clip(-0.15, 0.20) + 0.15) / 0.35 * 30.0)
            + 15.0 * ((rsi >= 45.0) & (rsi <= 74.0)).astype(float)
            + 10.0 * (vol_ratio >= 0.95).astype(float)
        ).clip(0.0, 100.0)

        # Rolling point-in-time Risk Score (60D Annualized Vol + 120D Rolling Drawdown)
        roll_peak = c.rolling(120, min_periods=60).max()
        roll_dd = ((roll_peak - c) / roll_peak.replace(0.0, np.nan)).fillna(0.0)
        vol_risk = ((roll_vol_60 - 0.12) / 0.55 * 85.0 + 10.0).clip(5.0, 98.0)
        dd_risk = (roll_dd / 0.45 * 90.0 + 8.0).clip(5.0, 98.0)
        risk_score = (0.55 * vol_risk + 0.45 * dd_risk).clip(0.0, 100.0)

        composite = 0.40 * quality_proxy + 0.40 * timing_score + 0.20 * (100.0 - risk_score)
        mask = (
            (timing_score >= entry_timing_min)
            & (risk_score <= max_risk_score)
            & (quality_proxy >= min_quality_score)
            & ma60.notna()
        )
        raw_scores[sym] = composite.where(mask, 0.0).fillna(0.0)
        eligible_masks[sym] = mask

    score_df = pd.DataFrame(raw_scores)
    row_sums = score_df.sum(axis=1).replace(0.0, np.nan)
    norm_df = score_df.div(row_sums, axis=0).fillna(0.0)
    return {sym: norm_df[sym] for sym in data_map}


# ============================================================================
# 2. Moving Average Trend Crossover Strategy
# ============================================================================
def _gen_ma_crossover(data_map: Dict[str, pd.DataFrame], params: Dict[str, Any]) -> Dict[str, pd.Series]:
    fast_w = _validate_int(params, "fast_window", 20, 2, 200)
    slow_w = _validate_int(params, "slow_window", 60, 5, 400)
    if fast_w >= slow_w:
        raise ValueError(f"快线周期 fast_window ({fast_w}) 必须严格小于慢线周期 slow_window ({slow_w})")

    n = max(1, len(data_map))
    out: Dict[str, pd.Series] = {}
    for sym, df in data_map.items():
        c = df["close"].astype(float)
        fast_ma = c.rolling(fast_w, min_periods=fast_w).mean()
        slow_ma = c.rolling(slow_w, min_periods=slow_w).mean()
        sig = ((fast_ma > slow_ma) & slow_ma.notna()).astype(float) / n
        out[sym] = sig
    return out


# ============================================================================
# 3. RSI Oversold / Overbought Mean Reversion Strategy
# ============================================================================
def _gen_rsi_reversion(data_map: Dict[str, pd.DataFrame], params: Dict[str, Any]) -> Dict[str, pd.Series]:
    window = _validate_int(params, "rsi_window", 14, 2, 100)
    buy_below = _validate_float(params, "buy_below", 32.0, 5.0, 65.0)
    sell_above = _validate_float(params, "sell_above", 70.0, 35.0, 98.0)
    if buy_below >= sell_above:
        raise ValueError(f"RSI 买入阈值 buy_below ({buy_below}) 必须严格小于卖出阈值 sell_above ({sell_above})")

    n = max(1, len(data_map))
    out: Dict[str, pd.Series] = {}
    for sym, df in data_map.items():
        c = df["close"].astype(float)
        delta = c.diff()
        gain = delta.clip(lower=0.0).rolling(window, min_periods=window).mean()
        loss = (-delta.clip(upper=0.0)).rolling(window, min_periods=window).mean()
        rs = gain / loss.replace(0.0, np.nan)
        rsi = (100.0 - 100.0 / (1.0 + rs)).where(loss != 0.0, 100.0).where(gain.notna())

        pos = pd.Series(np.nan, index=df.index, dtype=float)
        pos[rsi < buy_below] = 1.0 / n
        pos[rsi > sell_above] = 0.0
        out[sym] = pos.ffill().fillna(0.0)
    return out


# ============================================================================
# 4. MACD Momentum Trend Strategy
# ============================================================================
def _gen_macd_trend(data_map: Dict[str, pd.DataFrame], params: Dict[str, Any]) -> Dict[str, pd.Series]:
    fast_ema = _validate_int(params, "fast_ema", 12, 3, 60)
    slow_ema = _validate_int(params, "slow_ema", 26, 8, 150)
    sig_ema = _validate_int(params, "signal_ema", 9, 2, 60)
    if fast_ema >= slow_ema:
        raise ValueError(f"MACD 快线 fast_ema ({fast_ema}) 必须小于慢线 slow_ema ({slow_ema})")

    n = max(1, len(data_map))
    out: Dict[str, pd.Series] = {}
    for sym, df in data_map.items():
        c = df["close"].astype(float)
        ema_f = c.ewm(span=fast_ema, adjust=False, min_periods=fast_ema).mean()
        ema_s = c.ewm(span=slow_ema, adjust=False, min_periods=slow_ema).mean()
        dif = ema_f - ema_s
        dea = dif.ewm(span=sig_ema, adjust=False, min_periods=sig_ema).mean()
        ma50 = c.rolling(50, min_periods=50).mean()
        active = ((dif > dea) & (c > ma50) & dea.notna()).astype(float) / n
        out[sym] = active
    return out


# ============================================================================
# 5. Cross-Sectional Momentum & Trend Filter Strategy
# ============================================================================
def _gen_momentum_breakout(data_map: Dict[str, pd.DataFrame], params: Dict[str, Any]) -> Dict[str, pd.Series]:
    lookback = _validate_int(params, "lookback_days", 60, 10, 252)
    top_k = _validate_int(params, "top_k", 2, 1, 20)

    mom_dict: Dict[str, pd.Series] = {}
    for sym, df in data_map.items():
        c = df["close"].astype(float)
        ret = c.pct_change(lookback)
        ma_trend = c.rolling(lookback, min_periods=lookback).mean()
        mom_dict[sym] = ret.where((ret > 0.0) & (c > ma_trend), np.nan)

    mom_df = pd.DataFrame(mom_dict)
    ranks = mom_df.rank(axis=1, ascending=False, method="first")
    selected = (ranks <= top_k) & mom_df.notna()
    counts = selected.sum(axis=1).replace(0, np.nan)
    weights_df = selected.astype(float).div(counts, axis=0).fillna(0.0)
    return {sym: weights_df[sym] for sym in data_map}


STRATEGY_REGISTRY: Dict[str, StrategySpec] = {
    "score_driven": StrategySpec(
        strategy_id="score_driven",
        name="三维评分共振选股策略 (3D Score-Driven)",
        category="Multi-Factor Orchestration",
        description="基于逐日滚动计算的品质效率评分、右侧时机评分与波动回撤风险评分进行三维共振动态配权（零未来信息泄漏）。",
        warmup_bars=65,
        default_params={"entry_timing_min": 62.0, "max_risk_score": 62.0, "min_quality_score": 55.0},
        param_schema=[
            {"key": "entry_timing_min", "label": "最低时机评分 (Timing ≥)", "type": "number", "default": 62.0, "min": 30, "max": 95},
            {"key": "max_risk_score", "label": "最高风险上限 (Risk ≤)", "type": "number", "default": 62.0, "min": 20, "max": 95},
            {"key": "min_quality_score", "label": "最低趋势品质分 (Quality ≥)", "type": "number", "default": 55.0, "min": 20, "max": 95},
        ],
        generator=_gen_score_driven,
        notes=[
            "历史回测中采用纯价格/量能/波动率滚动时点代理分，避免将最新静态财报回填至历史区间造成前视偏差（Lookahead Bias）。"
        ],
    ),
    "ma_crossover": StrategySpec(
        strategy_id="ma_crossover",
        name="均线趋势交叉策略 (MA Crossover)",
        category="Trend Following",
        description="当短期均线上穿长期均线时顺势做多，跌破时清仓观望，采用完整窗口 min_periods 防止样本初期伪信号。",
        warmup_bars=60,
        default_params={"fast_window": 20, "slow_window": 60},
        param_schema=[
            {"key": "fast_window", "label": "快线周期 (Fast MA)", "type": "number", "default": 20, "min": 2, "max": 200},
            {"key": "slow_window", "label": "慢线周期 (Slow MA)", "type": "number", "default": 60, "min": 5, "max": 400},
        ],
        generator=_gen_ma_crossover,
    ),
    "rsi_reversion": StrategySpec(
        strategy_id="rsi_reversion",
        name="RSI 超买超卖回归策略 (RSI Mean Reversion)",
        category="Mean Reversion",
        description="RSI 跌破超卖阈值逢低介入，突破超买阈值止盈退出，中间区间维持原持仓降低无效换手。",
        warmup_bars=20,
        default_params={"rsi_window": 14, "buy_below": 32.0, "sell_above": 70.0},
        param_schema=[
            {"key": "rsi_window", "label": "RSI 窗口", "type": "number", "default": 14, "min": 2, "max": 100},
            {"key": "buy_below", "label": "超卖买入线 (<)", "type": "number", "default": 32.0, "min": 5, "max": 65},
            {"key": "sell_above", "label": "超买卖出线 (>)", "type": "number", "default": 70.0, "min": 35, "max": 98},
        ],
        generator=_gen_rsi_reversion,
    ),
    "macd_trend": StrategySpec(
        strategy_id="macd_trend",
        name="MACD 动量顺势策略 (MACD Trend)",
        category="Momentum",
        description="MACD DIF 金叉 DEA 且股价位于 50 日均线上方时持仓，兼顾中期趋势过滤与动量确认。",
        warmup_bars=55,
        default_params={"fast_ema": 12, "slow_ema": 26, "signal_ema": 9},
        param_schema=[
            {"key": "fast_ema", "label": "快线 EMA", "type": "number", "default": 12, "min": 3, "max": 60},
            {"key": "slow_ema", "label": "慢线 EMA", "type": "number", "default": 26, "min": 8, "max": 150},
            {"key": "signal_ema", "label": "信号线 EMA", "type": "number", "default": 9, "min": 2, "max": 60},
        ],
        generator=_gen_macd_trend,
    ),
    "momentum_breakout": StrategySpec(
        strategy_id="momentum_breakout",
        name="横截面动量优选策略 (Cross-Sectional Momentum)",
        category="Cross-Sectional Factor",
        description="在候选股票池中按过去 N 日动量横向排序，仅配置正动量且站上趋势均线的 Top-K 强势标的。",
        warmup_bars=65,
        default_params={"lookback_days": 60, "top_k": 2},
        param_schema=[
            {"key": "lookback_days", "label": "动量回看天数", "type": "number", "default": 60, "min": 10, "max": 252},
            {"key": "top_k", "label": "最大入选只数 (Top K)", "type": "number", "default": 2, "min": 1, "max": 20},
        ],
        generator=_gen_momentum_breakout,
    ),
}


def list_registered_strategies() -> List[Dict[str, Any]]:
    return [
        {
            "strategy_id": s.strategy_id,
            "name": s.name,
            "category": s.category,
            "description": s.description,
            "warmup_bars": s.warmup_bars,
            "default_params": s.default_params,
            "param_schema": s.param_schema,
            "notes": s.notes,
        }
        for s in STRATEGY_REGISTRY.values()
    ]


def register_custom_strategy(spec: StrategySpec) -> None:
    """Plugin hook allowing community contributors to register custom strategies."""
    STRATEGY_REGISTRY[spec.strategy_id] = spec
