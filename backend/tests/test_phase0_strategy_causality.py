"""Phase 0 独立验证：所有已注册策略不得使用未来数据。

方法（不复用开发者自己的 verifier）：
1. 前缀截断：`generate_signals(df[:t+1])[:t+1]` 必须与 `generate_signals(df)[:t+1]` 逐根一致。
2. 未来扰动：把 t 之后所有 bar 的价格乘 1.8、成交量乘 3，t 及之前的信号不得变化。

任何一个策略违反，回测收益就不可信（未来函数），本测试直接失败。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backtest.strategies import get_available_strategies

STRATEGIES = sorted(get_available_strategies().keys())
CUTOFFS = (120, 200, 300, 399)


def _frame(n: int = 420, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.014, n)))
    open_ = np.empty(n)
    open_[0] = 100.0
    open_[1:] = close[:-1] * (1 + rng.normal(0, 0.002, n - 1))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    vol = rng.integers(1_000_000, 6_000_000, n).astype(float)
    idx = pd.date_range("2023-01-02", periods=n, freq="B")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


DF = _frame()


def _strategy(strategy_id: str):
    meta = get_available_strategies()[strategy_id]
    return meta["class"](**meta["default_params"])


@pytest.mark.parametrize("strategy_id", STRATEGIES)
def test_strategy_is_prefix_causal(strategy_id):
    strat = _strategy(strategy_id)
    full = pd.Series(strat.generate_signals(DF)).reset_index(drop=True)
    assert len(full) == len(DF)
    for cut in CUTOFFS:
        sub = pd.Series(strat.generate_signals(DF.iloc[: cut + 1])).reset_index(drop=True)
        assert len(sub) == cut + 1, f"{strategy_id} 截断后长度异常"
        mismatch = int((sub.to_numpy() != full.to_numpy()[: cut + 1]).sum())
        assert mismatch == 0, f"{strategy_id} 在 {cut} 处存在未来函数：{mismatch} 根信号不一致"


@pytest.mark.parametrize("strategy_id", STRATEGIES)
def test_strategy_ignores_perturbed_future(strategy_id):
    strat = _strategy(strategy_id)
    base = pd.Series(strat.generate_signals(DF)).reset_index(drop=True)
    cut = 260
    perturbed = DF.copy()
    future = perturbed.index[cut + 1 :]
    for col in ("open", "high", "low", "close"):
        perturbed.loc[future, col] = perturbed.loc[future, col] * 1.8
    perturbed.loc[future, "volume"] = perturbed.loc[future, "volume"] * 3.0
    alt = pd.Series(strat.generate_signals(perturbed)).reset_index(drop=True)
    diff = int((base.to_numpy()[: cut + 1] != alt.to_numpy()[: cut + 1]).sum())
    assert diff == 0, f"{strategy_id} 的历史信号随未来 bar 变化（未来函数）：{diff} 根"
