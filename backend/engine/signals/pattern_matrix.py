"""Clean-room vectorized 36-pattern candlestick & price-structure scanner (`v5.0`).

Implements 36 standard public technical analysis patterns organized into 4 intuitive
Chinese categories:
1. `single_candle` (12): Single-bar candlestick morphology (Hammer, Pin Bar, Doji, Gap, Breakout bar...)
2. `multi_candle` (8): Multi-bar reversal & continuation patterns (Engulfing, Morning/Evening Star, Inside Bar...)
3. `trend_breakout` (10): Multi-day breakouts, MA alignment, Bollinger squeeze release, SuperTrend flips
4. `volume_momentum` (6): Volume contraction squeeze, volume-confirmed breakout, RSI oversold turn, divergence

All computations are 100% strictly causal (zero look-ahead) and work identically for:
- Single-symbol full-history boolean masks (Signal Backtesting & Chart Overlay)
- Multi-symbol latest-bar cross-sectional scanning across the 708-stock / 19-group Watchlist.

指标口径（2026-12 统一，唯一真源 `quant_core.indicators`）：
- 所有 SMA / RSI / BOLL / Donchian / TTM Squeeze / SuperTrend / MACD / CMF / 量比 都来自
  `engine.indicators_builtin`（它已改为 re-export `quant_core.indicators`），本文件不含任何
  自写指标公式。
- **MACD 柱口径**：`hist = dif - dea`（×1，canonical）。国内行情软件展示习惯的 2 倍柱只在
  展示层出现（见 `MACD_HIST_CONVENTION` 与 `scoring.indicators.macd_hist_display`）。
  本文件的 `macd_zero_golden` 只用 dif/signal 的交叉与 dif 的符号，与柱的倍数无关。
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

import numpy as np
import pandas as pd

from engine import indicators_builtin as ind

#: MACD 柱的权威口径（数据层）。任何"柱"的数值都必须按此定义，展示层的 2 倍柱需显式换算。
MACD_HIST_CONVENTION = "hist=dif-dea (x1, quant_core.indicators.macd)"

PATTERN_GROUPS: List[Dict[str, Any]] = [
    {
        "id": "single_candle",
        "label_zh": "单根 K 线形态",
        "description_zh": "从单日实体、上下影线和跳空缺口识别资金进攻或承接信号",
        "patterns": [
            {"key": "big_bull_bar", "label_zh": "大阳突破", "bias": "BULL", "desc_zh": "收盘上涨 ≥ 3.5% 且实体占振幅 ≥ 65%"},
            {"key": "big_bear_bar", "label_zh": "大阴破位", "bias": "BEAR", "desc_zh": "收盘下跌 ≥ 3.5% 且实体占振幅 ≥ 65%"},
            {"key": "hammer_reversal", "label_zh": "低位锤头线", "bias": "BULL", "desc_zh": "下影线 ≥ 实体 2 倍、上影极短且处于近期回落位置"},
            {"key": "shooting_star", "label_zh": "高位流星线", "bias": "BEAR", "desc_zh": "上影线 ≥ 实体 2 倍、下影极短且处于近期拉升位置"},
            {"key": "bull_pin_bar", "label_zh": "看涨 Pin Bar", "bias": "BULL", "desc_zh": "长下影探底收回（下影 ≥ 振幅 60%），收盘位于上半区"},
            {"key": "bear_pin_bar", "label_zh": "看跌 Pin Bar", "bias": "BEAR", "desc_zh": "长上影冲高回落（上影 ≥ 振幅 60%），收盘位于下半区"},
            {"key": "doji_indecision", "label_zh": "变盘十字星", "bias": "NEUTRAL", "desc_zh": "实体占当日振幅 ≤ 12%，多空分歧加剧"},
            {"key": "long_lower_shadow", "label_zh": "长下影止跌承接", "bias": "BULL", "desc_zh": "下影线长度占当日振幅 ≥ 50%，盘中低位承接明显"},
            {"key": "marubozu_bull", "label_zh": "光头光脚强阳", "bias": "BULL", "desc_zh": "收阳 ≥ 2% 且几乎无上下影线，多头全天掌控"},
            {"key": "gap_up_hold", "label_zh": "跳空高开不补", "bias": "BULL", "desc_zh": "当日最低价高于前一日最高价且收阳，强势向上缺口"},
            {"key": "gap_down_open", "label_zh": "跳空低开预警", "bias": "BEAR", "desc_zh": "当日最高价低于前一日最低价，向下跳空缺口"},
            {"key": "low_open_high_close", "label_zh": "低开高走反包", "bias": "BULL", "desc_zh": "低开后盘中强势拉升并收复前日收盘价之上"},
        ],
    },
    {
        "id": "multi_candle",
        "label_zh": "多根 K 线组合",
        "description_zh": "结合连续 2~3 根 K 线确认反转、孕线蓄势或连阳推升",
        "patterns": [
            {"key": "bullish_engulfing", "label_zh": "看涨吞没", "bias": "BULL", "desc_zh": "前阴后阳，今日阳线实体完全包住昨日阴线实体"},
            {"key": "bearish_engulfing", "label_zh": "看跌吞没", "bias": "BEAR", "desc_zh": "前阳后阴，今日阴线实体完全包住昨日阳线实体"},
            {"key": "piercing_line", "label_zh": "看涨刺透", "bias": "BULL", "desc_zh": "前日收阴，今日低开高走并深入前阴实体 50% 以上"},
            {"key": "dark_cloud_cover", "label_zh": "乌云盖顶", "bias": "BEAR", "desc_zh": "前日收阳，今日高开低走并跌破前阳实体 50% 以下"},
            {"key": "morning_star", "label_zh": "早晨之星", "bias": "BULL", "desc_zh": "大阴 + 小星线 + 放量阳线反攻的三日底部反转组合"},
            {"key": "evening_star", "label_zh": "黄昏之星", "bias": "BEAR", "desc_zh": "大阳 + 小星线 + 阴线回落的三日高位见顶预警组合"},
            {"key": "inside_bar_coil", "label_zh": "孕线收敛蓄势", "bias": "NEUTRAL", "desc_zh": "今日高低点完全包含在昨日 K 线范围内，波动收窄待变盘"},
            {"key": "three_bull_soldiers", "label_zh": "三连阳推升", "bias": "BULL", "desc_zh": "连续 3 个交易日收阳且收盘价逐日抬高"},
        ],
    },
    {
        "id": "trend_breakout",
        "label_zh": "趋势突破与均线结构",
        "description_zh": "多日周期结构突破、缩量回踩均线与均线多头排列确认",
        "patterns": [
            {"key": "breakout_20d_high", "label_zh": "突破 20 日前高", "bias": "BULL", "desc_zh": "收盘价站上过去 20 个交易日最高价"},
            {"key": "breakout_60d_high", "label_zh": "突破 60 日前高", "bias": "BULL", "desc_zh": "收盘价站上过去 60 个交易日最高价（中期突破）"},
            {"key": "breakdown_20d_low", "label_zh": "跌破 20 日前低", "bias": "BEAR", "desc_zh": "收盘价跌破过去 20 个交易日最低价（防守预警）"},
            {"key": "pullback_ma20_hold", "label_zh": "回踩 20 日线止跌", "bias": "BULL", "desc_zh": "趋势向上（MA20>MA50），盘中回探 20 日线附近且收盘站稳收阳"},
            {"key": "ma_bull_alignment_new", "label_zh": "均线多头排列首日", "bias": "BULL", "desc_zh": "首次形成 Close > MA10 > MA20 > MA50 多头排列"},
            {"key": "bollinger_squeeze_break", "label_zh": "布林收口上轨突破", "bias": "BULL", "desc_zh": "经历波动率挤压后收盘突破布林带上轨"},
            {"key": "supertrend_flip_bull", "label_zh": "超级趋势翻多", "bias": "BULL", "desc_zh": "ATR 超级趋势指标由空转多首日"},
            {"key": "supertrend_flip_bear", "label_zh": "超级趋势翻空", "bias": "BEAR", "desc_zh": "ATR 超级趋势指标由多转空首日（止损提醒）"},
            {"key": "range_platform_break", "label_zh": "横盘平台放量突破", "bias": "BULL", "desc_zh": "前 15 日窄幅横盘（振幅 ≤ 12%）后今日放量突破上沿"},
            {"key": "macd_zero_golden", "label_zh": "MACD 零轴上金叉", "bias": "BULL", "desc_zh": "MACD 在零轴上方多头区发生金叉加速"},
        ],
    },
    {
        "id": "volume_momentum",
        "label_zh": "量价与动能结构",
        "description_zh": "结合成交量放大/收缩、资金流和 RSI 识别蓄势与背离",
        "patterns": [
            {"key": "vol_contraction_squeeze", "label_zh": "缩量挤压蓄势", "bias": "BULL", "desc_zh": "站稳 50 日线 + 近 5 日均量缩至 20 日均量 85% 以下 + 5 日未大涨"},
            {"key": "vol_confirmed_breakout", "label_zh": "放量突破确认", "bias": "BULL", "desc_zh": "突破 20 日前高且当日量比 ≥ 1.4 倍"},
            {"key": "price_volume_resonance", "label_zh": "量价资金齐升", "bias": "BULL", "desc_zh": "收阳 + 量比 ≥ 1.2 + CMF 资金流为正 + 站稳 20 日线"},
            {"key": "high_vol_stalling", "label_zh": "高位放量滞涨预警", "bias": "BEAR", "desc_zh": "近 10 日已大涨 + 当日放量 ≥ 1.6 倍但收长上影或阴线"},
            {"key": "rsi_oversold_turn", "label_zh": "RSI 超卖拐头回升", "bias": "BULL", "desc_zh": "前一日 RSI ≤ 35，今日回升收阳且仍处于 200 日线上方"},
            {"key": "bullish_rsi_div_hint", "label_zh": "RSI 底背离雏形", "bias": "BULL", "desc_zh": "创近 15 日新低但 RSI 高于前期低点且今日收阳"},
        ],
    },
]

PATTERN_META_BY_KEY: Dict[str, Dict[str, Any]] = {
    p["key"]: {**p, "group_id": grp["id"], "group_label_zh": grp["label_zh"]}
    for grp in PATTERN_GROUPS
    for p in grp["patterns"]
}


def get_pattern_catalog() -> Dict[str, Any]:
    return {
        "total_patterns": len(PATTERN_META_BY_KEY),
        "groups": PATTERN_GROUPS,
        "conventions": {
            "indicator_source": "quant_core.indicators (via engine.indicators_builtin)",
            "macd_hist": MACD_HIST_CONVENTION,
            "macd_display_hist": "2*(dif-dea)，仅展示层使用，不参与形态判定",
        },
    }


def compute_pattern_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Compute all 36 boolean pattern columns causally for an OHLCV DataFrame."""
    if df is None or df.empty:
        return pd.DataFrame(columns=list(PATTERN_META_BY_KEY.keys()))

    o = pd.to_numeric(df["open"], errors="coerce").astype(float)
    h = pd.to_numeric(df["high"], errors="coerce").astype(float)
    l = pd.to_numeric(df["low"], errors="coerce").astype(float)
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    v = (
        pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)
        if "volume" in df.columns
        else pd.Series(0.0, index=df.index, dtype=float)
    )

    prev_o = o.shift(1)
    prev_h = h.shift(1)
    prev_l = l.shift(1)
    prev_c = c.shift(1)
    prev2_o = o.shift(2)
    prev2_c = c.shift(2)

    bar_range = (h - l).replace(0.0, np.nan)
    body = (c - o).abs()
    body_ratio = (body / bar_range).fillna(0.0)
    upper_shadow = h - np.maximum(o, c)
    lower_shadow = np.minimum(o, c) - l
    pct_chg = c.pct_change()
    pct_5d = c.pct_change(5)
    pct_10d = c.pct_change(10)

    is_bull = c > o
    is_bear = c < o
    prev_bull = prev_c > prev_o
    prev_bear = prev_c < prev_o

    ma10 = ind.sma(c, 10)
    ma20 = ind.sma(c, 20)
    ma50 = ind.sma(c, 50)
    ma200 = ind.sma(c, 200)
    rsi14 = ind.rsi(c, 14)
    dc20 = ind.donchian_channel(df, 20)
    dc60 = ind.donchian_channel(df, 60)
    bb = ind.bollinger_bands(c, 20, 2.0)
    sq = ind.ttm_squeeze(df, 20, 2.0, 20, 1.5)
    st = ind.supertrend(df, 10, 3.0)
    macd_m = ind.macd(c, 12, 26, 9)
    vr_1_20 = ind.volume_ratio(df, 1, 20).fillna(1.0)
    vr_5_20 = ind.volume_ratio(df, 5, 20).fillna(1.0)
    # 预热期保持 NaN（原来 fillna(0.0) 会把"还没算出来"当成"资金流为零"）：
    # 布尔比较对 NaN 自然为 False，不会被当成真实观测。
    cmf20 = ind.cmf(df, 20)

    # 1. Single candle (12)
    big_bull_bar = is_bull & (pct_chg >= 0.035) & (body_ratio >= 0.65)
    big_bear_bar = is_bear & (pct_chg <= -0.035) & (body_ratio >= 0.65)
    hammer_reversal = (lower_shadow >= 2.0 * body.clip(lower=1e-6)) & (upper_shadow <= 0.35 * body.clip(lower=1e-6)) & (pct_5d <= 0.0) & (bar_range > 0)
    shooting_star = (upper_shadow >= 2.0 * body.clip(lower=1e-6)) & (lower_shadow <= 0.35 * body.clip(lower=1e-6)) & (pct_5d >= 0.02) & (bar_range > 0)
    bull_pin_bar = ((lower_shadow / bar_range) >= 0.60) & (((c - l) / bar_range) >= 0.55)
    bear_pin_bar = ((upper_shadow / bar_range) >= 0.60) & (((c - l) / bar_range) <= 0.45)
    doji_indecision = (body_ratio <= 0.12) & (bar_range > 0)
    long_lower_shadow = ((lower_shadow / bar_range) >= 0.50) & (c >= (l + 0.5 * bar_range))
    marubozu_bull = is_bull & (pct_chg >= 0.02) & ((upper_shadow / bar_range) <= 0.08) & ((lower_shadow / bar_range) <= 0.08)
    gap_up_hold = (l > prev_h) & is_bull
    gap_down_open = h < prev_l
    low_open_high_close = (o < prev_c * 0.995) & is_bull & (c > prev_c)

    # 2. Multi candle (8)
    bullish_engulfing = prev_bear & is_bull & (o <= prev_c) & (c >= prev_o) & (body > (prev_o - prev_c).abs())
    bearish_engulfing = prev_bull & is_bear & (o >= prev_c) & (c <= prev_o) & (body > (prev_c - prev_o).abs())
    piercing_line = prev_bear & is_bull & (o < prev_l) & (c > (prev_o + prev_c) / 2.0) & (c < prev_o)
    dark_cloud_cover = prev_bull & is_bear & (o > prev_h) & (c < (prev_o + prev_c) / 2.0) & (c > prev_o)
    prev_small = ((prev_c - prev_o).abs() / (prev_h - prev_l).replace(0.0, np.nan)).fillna(1.0) <= 0.35
    morning_star = (prev2_c < prev2_o * 0.985) & prev_small & is_bull & (c > (prev2_o + prev2_c) / 2.0)
    evening_star = (prev2_c > prev2_o * 1.015) & prev_small & is_bear & (c < (prev2_o + prev2_c) / 2.0)
    inside_bar_coil = (h <= prev_h) & (l >= prev_l) & ((h - l) < (prev_h - prev_l))
    three_bull_soldiers = is_bull & prev_bull & (prev2_c > prev2_o) & (c > prev_c) & (prev_c > prev2_c)

    # 3. Trend & Breakout (10)
    breakout_20d_high = (c > dc20["upper"]) & (prev_c <= dc20["upper"].shift(1))
    breakout_60d_high = (c > dc60["upper"]) & (prev_c <= dc60["upper"].shift(1))
    breakdown_20d_low = (c < dc20["lower"]) & (prev_c >= dc20["lower"].shift(1))
    pullback_ma20_hold = (ma20 > ma50) & (l <= ma20 * 1.015) & (c >= ma20 * 0.995) & is_bull
    bull_align = ((c > ma10) & (ma10 > ma20) & (ma20 > ma50)).fillna(False).astype(bool)
    ma_bull_alignment_new = bull_align & (~bull_align.shift(1, fill_value=False).astype(bool))
    recent_sq = sq["squeeze_on"].rolling(6, min_periods=1).max().shift(1).fillna(0.0) > 0.5
    bollinger_squeeze_break = recent_sq & (c > bb["upper"]) & (prev_c <= bb["upper"].shift(1))
    supertrend_flip_bull = st["flip_bull"]
    supertrend_flip_bear = st["flip_bear"]
    prior_15_hi = h.rolling(15, min_periods=15).max().shift(1)
    prior_15_lo = l.rolling(15, min_periods=15).min().shift(1)
    tight_box = ((prior_15_hi - prior_15_lo) / prior_15_lo.replace(0.0, np.nan)) <= 0.12
    range_platform_break = tight_box & (c > prior_15_hi) & (vr_1_20 >= 1.3)
    macd_zero_golden = ind.cross_up(macd_m["macd"], macd_m["signal"]) & (macd_m["macd"] > 0.0)

    # 4. Volume & Momentum (6)
    vol_contraction_squeeze = (c > ma50) & (vr_5_20 <= 0.85) & (pct_5d.between(-0.04, 0.08)) & (bb["width"] <= bb["width"].rolling(60, min_periods=20).quantile(0.35))
    vol_confirmed_breakout = breakout_20d_high & (vr_1_20 >= 1.4)
    price_volume_resonance = is_bull & (vr_1_20 >= 1.2) & (cmf20 > 0.0) & (c > ma20)
    high_vol_stalling = (pct_10d >= 0.08) & (vr_1_20 >= 1.6) & (is_bear | ((upper_shadow / bar_range) >= 0.45))
    # 原写法 `c > ma200.fillna(0.0)` 在 MA200 预热期把均线当成 0，条件恒为真 →
    # 前 199 根会凭空产生"超卖反弹"形态。改为直接比较：NaN 参与比较为 False（如实：还不能判断）。
    rsi_oversold_turn = (rsi14.shift(1) <= 35.0) & (rsi14 > rsi14.shift(1)) & is_bull & (c > ma200)
    rolling_low_15 = l.rolling(15, min_periods=15).min().shift(1)
    rolling_rsi_min_15 = rsi14.rolling(15, min_periods=15).min().shift(1)
    bullish_rsi_div_hint = (l <= rolling_low_15) & (rsi14 > rolling_rsi_min_15 + 2.5) & (rolling_rsi_min_15 <= 40.0) & is_bull

    cols = {
        "big_bull_bar": big_bull_bar,
        "big_bear_bar": big_bear_bar,
        "hammer_reversal": hammer_reversal,
        "shooting_star": shooting_star,
        "bull_pin_bar": bull_pin_bar,
        "bear_pin_bar": bear_pin_bar,
        "doji_indecision": doji_indecision,
        "long_lower_shadow": long_lower_shadow,
        "marubozu_bull": marubozu_bull,
        "gap_up_hold": gap_up_hold,
        "gap_down_open": gap_down_open,
        "low_open_high_close": low_open_high_close,
        "bullish_engulfing": bullish_engulfing,
        "bearish_engulfing": bearish_engulfing,
        "piercing_line": piercing_line,
        "dark_cloud_cover": dark_cloud_cover,
        "morning_star": morning_star,
        "evening_star": evening_star,
        "inside_bar_coil": inside_bar_coil,
        "three_bull_soldiers": three_bull_soldiers,
        "breakout_20d_high": breakout_20d_high,
        "breakout_60d_high": breakout_60d_high,
        "breakdown_20d_low": breakdown_20d_low,
        "pullback_ma20_hold": pullback_ma20_hold,
        "ma_bull_alignment_new": ma_bull_alignment_new,
        "bollinger_squeeze_break": bollinger_squeeze_break,
        "supertrend_flip_bull": supertrend_flip_bull,
        "supertrend_flip_bear": supertrend_flip_bear,
        "range_platform_break": range_platform_break,
        "macd_zero_golden": macd_zero_golden,
        "vol_contraction_squeeze": vol_contraction_squeeze,
        "vol_confirmed_breakout": vol_confirmed_breakout,
        "price_volume_resonance": price_volume_resonance,
        "high_vol_stalling": high_vol_stalling,
        "rsi_oversold_turn": rsi_oversold_turn,
        "bullish_rsi_div_hint": bullish_rsi_div_hint,
    }
    return pd.DataFrame({k: s.fillna(False).astype(bool) for k, s in cols.items()}, index=df.index)


def evaluate_pattern_combo(
    df: pd.DataFrame,
    pattern_keys: Sequence[str],
    *,
    match_mode: str = "AND",
) -> pd.Series:
    """Evaluate a combination of pattern keys (AND / OR) across all bars of `df`."""
    valid_keys = [k for k in pattern_keys if k in PATTERN_META_BY_KEY]
    if not valid_keys or df is None or df.empty:
        return pd.Series(False, index=df.index if df is not None else None, dtype=bool)
    mat = compute_pattern_matrix(df)
    mode = str(match_mode or "AND").strip().upper()
    if mode == "OR":
        mask = mat[valid_keys].any(axis=1)
    else:
        mask = mat[valid_keys].all(axis=1)
    return mask.fillna(False).astype(bool)
