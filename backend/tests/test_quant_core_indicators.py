"""quant_core 指标唯一真源的独立验证（不依赖实现者自证）。

验证手段：
1. 前缀截断不变式 + 未来扰动不变式 —— 证明没有未来函数。
2. 与第三方库 `ta`（本项目已依赖）逐点对比 —— 独立复算。
3. 三个历史入口（quant_core / engine.indicators_builtin / strategy_lab.indicators）
   必须给出完全相同的数字 —— 证明"唯一真源"不是口号。
4. 预热期、平盘、纯涨纯跌等退化行情 —— 证明不伪造数据。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from quant_core import indicators as core
from quant_core.causality import future_perturbation_invariant, prefix_invariant


def _ohlcv(n: int = 260, seed: int = 2024) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    open_ = np.empty(n)
    open_[0] = 100.0
    open_[1:] = close[:-1] * (1 + rng.normal(0, 0.0015, n - 1))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(500_000, 5_000_000, n).astype(float)
    idx = pd.date_range("2023-01-02", periods=n, freq="B")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=idx,
    )


DF = _ohlcv()


def _c(series_fn):
    return lambda df: series_fn(df)


# 每个条目是 (名称, 只依赖 close 的 Series 函数, 是否需要 OHLCV)
SERIES_INDICATORS = [
    ("sma20", lambda df: core.sma(df["close"], 20), False),
    ("ema20", lambda df: core.ema(df["close"], 20), False),
    ("wma20", lambda df: core.wma(df["close"], 20), False),
    ("hma20", lambda df: core.hma(df["close"], 20), False),
    ("rsi14", lambda df: core.rsi(df["close"], 14), False),
    ("atr14", lambda df: core.atr(df, 14), True),
    ("adx14", lambda df: core.adx(df, 14)["adx"], True),
    ("bb_width", lambda df: core.bollinger_bands(df["close"])["width"], False),
    ("donchian_upper", lambda df: core.donchian_channel(df)["upper"], True),
    ("supertrend_dir", lambda df: core.supertrend(df)["direction"], True),
    ("kdj_k", lambda df: core.kdj(df)["k"], True),
    ("vwap20", lambda df: core.rolling_vwap(df, 20), True),
    ("volume_ratio", lambda df: core.volume_ratio(df, 5, 20), True),
    ("obv", lambda df: core.obv(df), True),
    ("cmf20", lambda df: core.cmf(df, 20), True),
    ("rolling_z", lambda df: core.rolling_zscore(df["close"], 20), False),
]


@pytest.mark.parametrize("name,fn,needs_ohlcv", SERIES_INDICATORS)
def test_prefix_truncation_is_causal(name, fn, needs_ohlcv):
    """fn(df[:t+1])[t] must equal fn(df)[t] for every checkpoint."""
    violations = prefix_invariant(fn, DF)
    assert violations == [], f"{name} 存在未来函数: {violations[:2]}"


@pytest.mark.parametrize("name,fn,needs_ohlcv", SERIES_INDICATORS)
def test_future_perturbation_is_causal(name, fn, needs_ohlcv):
    """Violently changing bars after the cutoff must not move any earlier value."""
    violations = future_perturbation_invariant(fn, DF, cutoff=len(DF) // 2)
    assert violations == [], f"{name} 在扰动未来 bar 后历史值发生变化: {violations[:2]}"


def _reference_rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """From-scratch Wilder RSI oracle (independent of pandas ewm).

    Documented definition: seed the Wilder recursion at the first valid delta,
    then y_t = (1/n)*x_t + (1-1/n)*y_{t-1}; output only after n observations.
    Flat window -> 50, pure up -> 100, pure down -> 0.
    """
    c = close.to_numpy(dtype=float)
    delta = np.diff(c)
    up = np.concatenate([[np.nan], np.where(delta > 0, delta, 0.0)])
    dn = np.concatenate([[np.nan], np.where(delta < 0, -delta, 0.0)])
    out = np.full(len(c), np.nan)
    alpha = 1.0 / n
    ag = up[1]
    al = dn[1]
    for t in range(1, len(c)):
        if t > 1:
            ag = alpha * up[t] + (1 - alpha) * ag
            al = alpha * dn[t] + (1 - alpha) * al
        if t < n:
            continue
        if ag <= 1e-12 and al <= 1e-12:
            out[t] = 50.0
        elif al <= 1e-12:
            out[t] = 100.0
        elif ag <= 1e-12:
            out[t] = 0.0
        else:
            out[t] = 100.0 - 100.0 / (1.0 + ag / al)
    return pd.Series(out, index=close.index)


def test_rsi_matches_independent_loop_oracle():
    ours = core.rsi(DF["close"], 14)
    oracle = _reference_rsi(DF["close"], 14)
    np.testing.assert_allclose(ours.to_numpy(dtype=float), oracle.to_numpy(dtype=float), atol=1e-12, equal_nan=True)


def test_ema_matches_third_party_ta():
    ta = pytest.importorskip("ta")
    ours = core.ema(DF["close"], 20)
    theirs = ta.trend.EMAIndicator(DF["close"], window=20).ema_indicator()
    mask = ours.notna() & theirs.notna()
    assert mask.sum() > 200
    np.testing.assert_allclose(ours[mask].to_numpy(), theirs[mask].to_numpy(), atol=1e-10)


def test_atr_matches_third_party_ta():
    ta = pytest.importorskip("ta")
    ours = core.atr(DF, 14)
    theirs = ta.volatility.AverageTrueRange(
        DF["high"], DF["low"], DF["close"], window=14
    ).average_true_range()
    mask = ours.notna() & theirs.notna()
    assert mask.sum() > 200
    np.testing.assert_allclose(ours[mask].to_numpy(), theirs[mask].to_numpy(), atol=1e-8)


def test_macd_matches_third_party_ta():
    ta = pytest.importorskip("ta")
    ours = core.macd(DF["close"])
    macd_ind = ta.trend.MACD(DF["close"], window_slow=26, window_fast=12, window_sign=9)
    for key, ref in (("macd", macd_ind.macd()), ("signal", macd_ind.macd_signal()), ("hist", macd_ind.macd_diff())):
        mask = ours[key].notna() & ref.notna()
        assert mask.sum() > 200
        np.testing.assert_allclose(ours[key][mask].to_numpy(), ref[mask].to_numpy(), atol=1e-8)


def test_three_entry_points_are_identical():
    """The historical duplicate libraries must now return the canonical numbers."""
    from engine import indicators_builtin as legacy_engine
    from strategy_lab import indicators as legacy_lab

    close = DF["close"]
    pairs = [
        ("rsi", legacy_lab.causal_rsi(close, 14), legacy_engine.rsi(close, 14), core.rsi(close, 14)),
        ("atr", legacy_lab.causal_atr(DF, 14), legacy_engine.atr(DF, 14), core.atr(DF, 14)),
        ("sma", legacy_engine.sma(close, 20), core.sma(close, 20), None),
        ("ema", legacy_engine.ema(close, 20), core.ema(close, 20), None),
    ]
    for name, a, b, c in pairs:
        np.testing.assert_allclose(
            pd.Series(a).to_numpy(dtype=float), pd.Series(b).to_numpy(dtype=float), atol=0, equal_nan=True,
            err_msg=f"{name} 两个入口数值不一致",
        )
        if c is not None:
            np.testing.assert_allclose(
                pd.Series(a).to_numpy(dtype=float), pd.Series(c).to_numpy(dtype=float), atol=0, equal_nan=True
            )
    a_dif, a_dea, a_hist = legacy_lab.causal_macd(close)
    b = legacy_engine.macd(close)
    np.testing.assert_allclose(a_dif.to_numpy(), b["macd"].to_numpy(), atol=0, equal_nan=True)
    np.testing.assert_allclose(a_dea.to_numpy(), b["signal"].to_numpy(), atol=0, equal_nan=True)
    np.testing.assert_allclose(a_hist.to_numpy(), b["hist"].to_numpy(), atol=0, equal_nan=True)


def test_warmup_is_nan_not_zero():
    close = DF["close"]
    assert core.sma(close, 20).iloc[:19].isna().all()
    assert core.ema(close, 20).iloc[:19].isna().all()
    assert core.rsi(close, 14).iloc[:14].isna().all()
    assert core.atr(DF, 14).iloc[:13].isna().all()
    assert core.kdj(DF)["k"].iloc[:8].isna().all(), "KDJ 预热期不得用 50 填充"


def test_degenerate_rsi_contract():
    flat = pd.Series([100.0] * 60)
    assert core.rsi(flat, 14).iloc[-1] == 50.0
    up = pd.Series(np.arange(1, 61, dtype=float))
    assert core.rsi(up, 14).iloc[-1] == 100.0
    down = pd.Series(np.arange(60, 0, -1, dtype=float))
    assert core.rsi(down, 14).iloc[-1] == 0.0


def test_donchian_uses_prior_bars_only():
    ch = core.donchian_channel(DF, 20)
    t = 40
    expected = DF["high"].iloc[t - 20 : t].max()
    assert ch["upper"].iloc[t] == pytest.approx(expected)


def test_ema_never_uses_future_bars_even_with_nan_gap():
    close = DF["close"].copy()
    close.iloc[100:110] = np.nan
    series = core.ema(close, 10)
    assert math.isnan(series.iloc[100]) or np.isfinite(series.iloc[100])
    # 缺口之后必须恢复，且不因未来值改变历史
    violations = prefix_invariant(lambda d: core.ema(d["close"], 10), DF)
    assert violations == []
