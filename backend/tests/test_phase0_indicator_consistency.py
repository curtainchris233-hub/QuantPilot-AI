"""Phase-0 指标一致性回归（2026-12 统一到 quant_core.indicators）。

覆盖本批改造的 4 个消费方：
1. scoring.indicators（评级用的技术快照）
2. trend.chanlun（缠论 ATR / SMA 序列 + MACD 展示口径）
3. orderflow.cvd（CVD 背离用的 ATR）
4. engine.signals.pattern_matrix（36 形态的 MACD 口径与预热期常量填充）

断言分三类：
- 数值等价：同一份行情下，上述模块的指标与 quant_core.indicators 逐点一致
  （差异仅来自各模块自己的 round 位数，已在断言里给出容差）。
- 口径显式：MACD 柱 = dif-dea（×1），2 倍柱只出现在展示字段；评分公式在边界显式换算。
- 因果性：前缀截断不变式（fn(df[:t+1])[t] == fn(df)[t]），用 quant_core.causality 独立校验。

所有行情都由固定 seed 在测试内生成，不联网、不读数据库。
"""

from __future__ import annotations

import math
import random
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest

from quant_core import indicators as QI
from quant_core.causality import prefix_invariant


# ---------------------------------------------------------------------------
# 固定 seed 行情
# ---------------------------------------------------------------------------


def make_bars(n: int = 300, seed: int = 20261208, start: float = 100.0) -> List[Dict[str, Any]]:
    """Deterministic OHLCV walk (same generator as the audit fixture, so numbers are reproducible)."""
    rnd = random.Random(seed)
    bars: List[Dict[str, Any]] = []
    price = start
    for i in range(n):
        drift = 0.0012 * math.sin(i / 17.0) + 0.0004
        shock = rnd.gauss(0.0, 0.013)
        close = price * (1.0 + drift + shock)
        op = price * (1.0 + rnd.gauss(0.0, 0.0025))
        hi = max(op, close) * (1.0 + abs(rnd.gauss(0.0, 0.004)))
        lo = min(op, close) * (1.0 - abs(rnd.gauss(0.0, 0.004)))
        vol = round(1.0e6 * (0.6 + abs(rnd.gauss(0.0, 0.35))), 0)
        date = f"2025-{1 + (i // 28) % 12:02d}-{1 + i % 28:02d}"
        bars.append(
            {
                "date": date,
                "time": date,
                "label": date,
                "open": round(op, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(close, 4),
                "volume": vol,
            }
        )
        price = close
    return bars


def make_frame(bars: List[Dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(bars)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    return df


@pytest.fixture(scope="module")
def bars() -> List[Dict[str, Any]]:
    return make_bars()


@pytest.fixture(scope="module")
def frame(bars: List[Dict[str, Any]]) -> pd.DataFrame:
    return make_frame(bars)


# ---------------------------------------------------------------------------
# 1. scoring.indicators 与 quant_core 数值等价
# ---------------------------------------------------------------------------


def test_scoring_indicators_match_quant_core(bars: List[Dict[str, Any]], frame: pd.DataFrame) -> None:
    from scoring.indicators import compute_technical_indicators

    snap = compute_technical_indicators(bars)
    close = frame["close"]

    # RSI-14：Wilder（不是评级模块历史上的滚动 SMA/Cutler 口径）
    assert snap["rsi_14"] == pytest.approx(float(QI.rsi(close, 14).iloc[-1]), abs=5e-3)
    # ATR-14 / ATR%
    atr_last = float(QI.atr(frame, 14).iloc[-1])
    assert snap["atr_14"] == pytest.approx(atr_last, abs=5e-5)
    assert snap["atr_pct"] == pytest.approx(atr_last / float(close.iloc[-1]), abs=5e-6)
    # 均线族
    for field, length in (("ma5", 5), ("ma20", 20), ("ma50", 50), ("ma60", 60), ("ma120", 120)):
        expected = float(QI.sma(close, length).iloc[-1])
        assert snap[field] == pytest.approx(expected, abs=5e-5), field
    # ADX / BOLL 开口 / OBV 斜率
    assert snap["adx_14"] == pytest.approx(float(QI.adx(frame, 14)["adx"].iloc[-1]), abs=5e-3)
    bb_width = float(QI.bollinger_bands(close, 20, 2.0)["width"].iloc[-1]) * 100.0
    assert snap["bb_width_pct"] == pytest.approx(bb_width, abs=5e-5)
    vol_sum20 = float(frame["volume"].astype(float).tail(20).sum())
    obv = QI.obv(frame)
    expected_obv_slope = float(obv.iloc[-1] - obv.iloc[-20]) / max(vol_sum20, 1.0)
    assert snap["obv_slope_20d"] == pytest.approx(expected_obv_slope, abs=1e-6)
    # 量比
    assert snap["volume_ratio_20d"] == pytest.approx(float(QI.volume_ratio(frame, 5, 20).iloc[-1]), abs=5e-5)


def test_scoring_macd_is_canonical_convention(bars: List[Dict[str, Any]], frame: pd.DataFrame) -> None:
    """MACD 柱在数据层必须是 dif-dea（×1）；2 倍柱只出现在 macd_hist_display。"""
    from scoring.indicators import compute_technical_indicators

    snap = compute_technical_indicators(bars)
    macd_out = QI.macd(frame["close"])
    dif = float(macd_out["macd"].iloc[-1])
    dea = float(macd_out["signal"].iloc[-1])
    hist = float(macd_out["hist"].iloc[-1])

    assert snap["macd_dif"] == pytest.approx(dif, abs=5e-5)
    assert snap["macd_dea"] == pytest.approx(dea, abs=5e-5)
    assert snap["macd_hist"] == pytest.approx(hist, abs=5e-5)                 # ×1 canonical
    assert snap["macd_hist_display"] == pytest.approx(2.0 * hist, abs=1e-4)   # 展示口径
    assert snap["macd_hist"] == pytest.approx(snap["macd_dif"] - snap["macd_dea"], abs=2e-4)
    assert snap["macd_hist_pct"] == pytest.approx(hist / float(frame["close"].iloc[-1]), abs=5e-7)


def test_timing_converts_display_convention_once(bars: List[Dict[str, Any]]) -> None:
    """评分公式历史标定在 2×(dif-dea) 上：边界只换算一次，trace 里两个口径都能核对。"""
    from scoring.indicators import compute_technical_indicators
    from scoring.timing import TimingScorer

    snap = compute_technical_indicators(bars)
    tim = TimingScorer.evaluate("TEST", bars, indicators=snap)
    trace = tim["trace"]
    assert trace["macd_hist_pct_canonical"] == pytest.approx(snap["macd_hist_pct"], abs=1e-12)
    assert trace["macd_hist_pct"] == pytest.approx(snap["macd_hist_pct"] * 2.0, abs=1e-12)
    assert 0.0 <= tim["breakdown"]["rsi_macd"] <= 100.0


def test_scoring_warmup_is_honest(bars: List[Dict[str, Any]]) -> None:
    """样本不足时返回 None，不用半预热值冒充结果（MACD 需 26 根、RSI 需 15 根、ATR 需 14 根）。"""
    from scoring.indicators import compute_technical_indicators

    short = compute_technical_indicators(make_bars(22))
    assert short["macd_dif"] is None          # EMA(26) 预热未完成
    assert short["macd_hist"] is None
    assert short["macd_hist_display"] is None
    assert short["macd_hist_pct"] is None
    assert short["macd_bullish"] is None

    # 26..33 根：dif/dea 已可用，但 hist 还缺 9 个有效 DIF → 如实为 None
    mid = compute_technical_indicators(make_bars(30))
    assert mid["macd_dif"] is not None
    assert mid["macd_hist"] is None
    assert mid["macd_hist_pct"] is None

    longer = compute_technical_indicators(make_bars(40))
    assert longer["macd_hist"] is not None
    assert longer["macd_hist_display"] == pytest.approx(longer["macd_hist"] * 2.0, abs=2e-4)


def test_kdj_warmup_has_no_constant_fill() -> None:
    """平盘序列的 KDJ 没有 RSV 可算 → 必须是 NaN，不能填 50 冒充中性。"""
    flat = [
        {"date": f"2026-01-{i % 28 + 1:02d}", "open": 50.0, "high": 50.0, "low": 50.0, "close": 50.0, "volume": 1000.0}
        for i in range(40)
    ]
    df = make_frame(flat)
    kdj = QI.kdj(df)
    assert kdj["k"].isna().all()
    assert kdj["d"].isna().all()


# ---------------------------------------------------------------------------
# 2. trend.chanlun 序列与 quant_core 逐点一致
# ---------------------------------------------------------------------------


def test_chanlun_atr_and_sma_series_match_quant_core(bars: List[Dict[str, Any]]) -> None:
    from trend import chanlun as CL

    atrs = CL._compute_causal_atr_series(bars, 14)
    expected = QI.atr(make_frame(bars), 14).to_numpy(dtype=np.float64)
    assert len(atrs) == len(expected)
    for i, (got, want) in enumerate(zip(atrs, expected)):
        if math.isnan(want):
            assert math.isnan(got), f"warmup index {i} must stay NaN (no fabricated value)"
        else:
            assert got == pytest.approx(float(want), abs=1e-10), i
    assert all(math.isnan(v) for v in atrs[:13])
    assert math.isfinite(atrs[13])

    smas = CL._compute_causal_sma_series(bars, 20)
    expected_sma = QI.sma(make_frame(bars)["close"], 20).to_numpy(dtype=np.float64)
    for i, (got, want) in enumerate(zip(smas, expected_sma)):
        if math.isnan(want):
            assert got is None, f"warmup index {i} must be None"
        else:
            assert got == pytest.approx(float(want), abs=1e-9), i


def test_chanlun_macd_matches_canonical_with_explicit_display_double(bars: List[Dict[str, Any]]) -> None:
    """缠论图上的柱保持国内 2 倍展示口径，但 dif/dea 必须与 quant_core 同值；口径写进 diagnostics。"""
    from trend import chanlun as CL

    cleaned = CL._clean_bars_with_macd(bars)
    macd_out = QI.macd(make_frame(bars)["close"])
    dif = macd_out["macd"].to_numpy(dtype=np.float64)
    dea = macd_out["signal"].to_numpy(dtype=np.float64)
    hist = macd_out["hist"].to_numpy(dtype=np.float64)
    # quant_core 预热：DIF 从第 26 根、DEA/hist 从第 34 根起有效（EMA26 之后还要 9 个 DIF）。
    # 缠论图为了连续绘制从第 0 根就递推（NaN 会让 lightweight-charts 断线）：
    # - DIF 两边都是 EMA 从首根收盘递推，逐点完全一致（下面前半段断言）；
    # - DEA 的种子不同（缠论 0 起 vs quant_core 首个有效 DIF 起），按 EMA 权重指数衰减，
    #   实测 idx 51 之后差异 < 1e-3，之前最大 0.0438（对 MACD 柱的形态判定无影响）；
    #   该差异由 diagnostics.indicator_conventions 显式声明，而不是悄悄当成同一个数。
    for i in range(25, len(cleaned)):
        assert cleaned[i]["dif"] == pytest.approx(float(dif[i]), abs=6e-4), i
    for i in range(55, len(cleaned)):
        assert cleaned[i]["dea"] == pytest.approx(float(dea[i]), abs=1e-3), i
        # hist = 2*(dif-dea)：DEA 的 1e-3 残差在柱上放大成 2e-3，故这里给 3e-3 容差
        assert cleaned[i]["macd_hist"] == pytest.approx(float(hist[i]) * 2.0, abs=3e-3), i

    res = CL.analyze_chanlun(bars)
    conventions = res["diagnostics"]["indicator_conventions"]
    assert conventions["macd_hist_convention"] == "2*(dif-dea)"
    assert all(s.get("stop_basis") for s in res["signals"])


def test_chanlun_stops_have_no_nan(bars: List[Dict[str, Any]]) -> None:
    from trend import chanlun as CL

    res = CL.analyze_chanlun(bars)
    for sig in res["signals"]:
        for key in ("stop_ref", "stop_distance_pct", "quality_score"):
            value = sig.get(key)
            assert value is not None and math.isfinite(float(value)), (key, sig.get("code"))
    short = CL.analyze_chanlun(bars[:16])
    for sig in short["signals"]:
        assert math.isfinite(float(sig["stop_ref"]))


# ---------------------------------------------------------------------------
# 3. orderflow.cvd ATR 与 quant_core 逐点一致
# ---------------------------------------------------------------------------


def test_cvd_atr_matches_quant_core(bars: List[Dict[str, Any]]) -> None:
    from orderflow import cvd as CVD

    highs = np.array([b["high"] for b in bars], dtype=np.float64)
    lows = np.array([b["low"] for b in bars], dtype=np.float64)
    closes = np.array([b["close"] for b in bars], dtype=np.float64)
    got = CVD._compute_causal_atr(highs, lows, closes, 14)
    want = QI.atr(make_frame(bars), 14).to_numpy(dtype=np.float64)
    assert got.shape == want.shape
    for i, (g, w) in enumerate(zip(got, want)):
        if math.isnan(float(w)):
            assert math.isnan(float(g)), i
        else:
            assert float(g) == pytest.approx(float(w), abs=1e-10), i
    short = bars[:12]
    result = CVD.compute_cvd_and_divergences(short)
    assert result["divergences"] == []


# ---------------------------------------------------------------------------
# 4. pattern_matrix：MACD 口径 + 预热期不再把 NaN 当 0 用
# ---------------------------------------------------------------------------


def test_pattern_matrix_declares_macd_convention() -> None:
    from engine.signals import pattern_matrix as PM

    assert PM.MACD_HIST_CONVENTION.startswith("hist=dif-dea")
    conventions = PM.get_pattern_catalog()["conventions"]
    assert conventions["indicator_source"].startswith("quant_core")
    assert "x1" in conventions["macd_hist"]


def test_pattern_matrix_no_warmup_false_positive(bars: List[Dict[str, Any]]) -> None:
    """MA200 预热期曾用 fillna(0.0) → 条件恒真，前 199 根凭空产生超卖反弹形态。"""
    from engine.signals import pattern_matrix as PM

    frame = make_frame(bars)
    pdf = PM.compute_pattern_matrix(frame)
    ma200 = QI.sma(frame["close"], 200)
    warmup_mask = ma200.isna().to_numpy()
    assert warmup_mask.any()
    assert int(pdf["rsi_oversold_turn"].to_numpy()[warmup_mask].sum()) == 0

    c = frame["close"]
    o = frame["open"]
    rsi14 = QI.rsi(c, 14)
    old = (rsi14.shift(1) <= 35.0) & (rsi14 > rsi14.shift(1)) & (c > o) & (c > ma200.fillna(0.0))
    assert int(old.fillna(False).to_numpy()[warmup_mask].sum()) > 0


# ---------------------------------------------------------------------------
# 5. 因果性（前缀截断不变式）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,fn",
    [
        ("rsi", lambda df: QI.rsi(df["close"], 14)),
        ("atr", lambda df: QI.atr(df, 14)),
        ("macd_dif", lambda df: QI.macd(df["close"])["macd"]),
        ("adx", lambda df: QI.adx(df, 14)["adx"]),
        ("boll_width", lambda df: QI.bollinger_bands(df["close"], 20, 2.0)["width"]),
        ("kdj_k", lambda df: QI.kdj(df)["k"]),
    ],
)
def test_indicators_are_prefix_causal(frame: pd.DataFrame, name: str, fn) -> None:
    violations = prefix_invariant(fn, frame, checkpoints=[14, 15, 26, 40, 120, 240], tol=1e-9)
    assert violations == [], f"{name} 存在未来函数: {violations[:2]}"


def test_chanlun_atr_series_is_prefix_causal(bars: List[Dict[str, Any]]) -> None:
    from trend import chanlun as CL

    full = CL._compute_causal_atr_series(bars, 14)
    for t in (14, 25, 60, 180, len(bars) - 1):
        prefix = CL._compute_causal_atr_series(bars[: t + 1], 14)
        a, b = float(prefix[-1]), float(full[t])
        if math.isnan(b):
            assert math.isnan(a)
        else:
            assert a == pytest.approx(b, abs=1e-10), t


# ---------------------------------------------------------------------------
# 6. 评级 vs 研究视图的口径声明
# ---------------------------------------------------------------------------


def test_quant_analysis_is_marked_research_only(bars: List[Dict[str, Any]]) -> None:
    from engine import quant_analysis as QA

    res = QA._analyze_bars_dataframe("TEST", "us_equity", make_frame(bars), include_signal_backtest=False)
    assert res["score_kind"] == "research_only"
    assert res["deprecated_for_rating"] is True
    assert res["canonical_score_api"].startswith("/api/scoring/evaluate")
    assert res["indicators"]["macd_hist_convention"].startswith("hist=dif-dea")
    assert res["observation_plan"]["atr_basis"].startswith("atr_14")


def test_fusion_rating_uses_closed_bars_only() -> None:
    from scoring.fusion import INDICATOR_CONVENTIONS, filter_closed_bars

    bars = [
        {"date": "2099-01-02", "is_closed": False},
        {"date": "2099-01-01", "open": 1, "high": 2, "low": 0.5, "close": 1.4, "volume": 10},
        {"date": "2026-12-04", "open": 1, "high": 2, "low": 0.5, "close": 1.3, "volume": 10},
    ]
    kept, dropped = filter_closed_bars(bars, "us_equity")
    assert dropped == 2
    assert [b["date"] for b in kept] == ["2026-12-04"]

    assert INDICATOR_CONVENTIONS["source"].startswith("quant_core")
    assert "closed_only" in INDICATOR_CONVENTIONS["bar_window"]
