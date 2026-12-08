"""Technical Timing Scorer — `measured_v2`.

Uses pure deterministic indicators from `scoring.indicators` with:
- Real RSI-14 (flat-price safe) + price-normalized scale-invariant MACD (SC-5)
- Multi-period trend (20D / 60D / 120D) & MA5/20/60 alignment
- Volume dynamics (5D/20D volume ratio)
- 52W breakout / MA20 pullback structure (preserving real 0.0 distance — SC-1)
- 60D Relative Strength vs market benchmark (falls back explicitly to 20D return
  only when benchmark bars are unavailable, disclosed in provenance)
- Bounded UZI-Skill timing modifier in [-3.0, +3.0]
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

from scoring.indicators import compute_technical_indicators

METHOD = "measured_v2"
NEUTRAL_SCORE = 50.0


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(val))), 2)


def _linear_map(
    val: Optional[float],
    x0: float,
    x1: float,
    y0: float = 15.0,
    y1: float = 95.0,
    default: float = NEUTRAL_SCORE,
) -> float:
    if val is None or not math.isfinite(val) or x1 == x0:
        return default
    t = (val - x0) / (x1 - x0)
    t = max(0.0, min(1.0, t))
    return _clamp(y0 + t * (y1 - y0))


class TimingScorer:
    """Computes Timing Score (0 - 100) from real price/volume technical indicators."""

    DEFAULT_WEIGHTS: Dict[str, float] = {
        "trend": 0.25,
        "ma_alignment": 0.20,
        "rsi_macd": 0.20,
        "volume_surge": 0.15,
        "breakout": 0.10,
        "momentum": 0.10,
    }

    @classmethod
    def evaluate(
        cls,
        symbol: str,
        bars: Sequence[Dict[str, Any]],
        custom_weights: Optional[Dict[str, float]] = None,
        benchmark_bars: Optional[Sequence[Dict[str, Any]]] = None,
        indicators: Optional[Dict[str, Any]] = None,
        uzi_modifier: float = 0.0,
    ) -> Dict[str, Any]:
        weights = {**cls.DEFAULT_WEIGHTS, **(custom_weights or {})}
        tech = (
            indicators
            if isinstance(indicators, dict)
            else compute_technical_indicators(bars, benchmark_bars=benchmark_bars)
        )
        bars_count = int(tech.get("bars_count") or 0)

        if bars_count < 20 or tech.get("last_close") is None:
            return {
                "score": NEUTRAL_SCORE,
                "breakdown": {k: NEUTRAL_SCORE for k in cls.DEFAULT_WEIGHTS},
                "trace": {
                    "symbol": symbol,
                    "method": METHOD,
                    "reason": "Insufficient bars (<20), neutral score returned",
                },
                "provenance": {
                    "method": METHOD,
                    "status": "INSUFFICIENT_DATA",
                    "bars_count": bars_count,
                    "measured_inputs": {},
                    "heuristic_components": [],
                    "unavailable_inputs": ["历史日线不足 20 根，技术时机全部分项按中性 50 分处理"],
                    "assumptions": ["日线样本不足 20 根，无法计算均线、RSI 与 MACD"],
                    "limitations": "历史日线不足 20 根，技术指标按中性 50 分处理。",
                },
            }

        close_p = float(tech["last_close"])
        ma5 = tech.get("ma5")
        ma20 = tech.get("ma20")
        ma60 = tech.get("ma60")
        r20 = tech.get("return_20d")
        r60 = tech.get("return_60d")
        r120 = tech.get("return_120d")
        rsi14 = tech.get("rsi_14")
        macd_dif_pct = tech.get("macd_dif_pct")
        macd_dea_pct = tech.get("macd_dea_pct")
        macd_hist_pct_canonical = tech.get("macd_hist_pct")
        # 口径换算只在公式边界做一次：
        # - 数据层（scoring.indicators / quant_core）是标准口径 hist = dif - dea（×1）；
        # - 本评分的权重与分档最初标定在国内行情软件口径 2×(dif-dea) 上；
        # 因此这里显式 ×2，保证指标统一到 quant_core 后 timing 分逐位不变。
        macd_hist_pct = (
            None if macd_hist_pct_canonical is None else macd_hist_pct_canonical * 2.0
        )
        macd_bullish = tech.get("macd_bullish")
        vol_ratio = tech.get("volume_ratio_20d")
        dist_52w = tech.get("dist_from_52w_high")
        rs60 = tech.get("relative_strength_60d")
        ma20_above_ma60 = tech.get("ma20_above_ma60")

        unavailable_inputs: List[str] = []
        assumptions: List[str] = []

        # 1. Multi-period Trend (20D / 60D / 120D)
        trend_parts: List[tuple[float, float]] = []
        if r20 is not None:
            trend_parts.append((0.45, _linear_map(r20, -0.12, 0.14, 15.0, 95.0)))
        if r60 is not None:
            trend_parts.append((0.35, _linear_map(r60, -0.18, 0.25, 15.0, 95.0)))
        else:
            unavailable_inputs.append("return_60d（历史不足 61 根日线）")
        if r120 is not None:
            trend_parts.append((0.20, _linear_map(r120, -0.25, 0.40, 15.0, 95.0)))
        if trend_parts:
            w_sum = sum(w for w, _ in trend_parts)
            trend_score = _clamp(sum(w * s for w, s in trend_parts) / w_sum)
        else:
            trend_score = NEUTRAL_SCORE

        # 2. MA Alignment (Close vs MA5 / MA20 / MA60, MA20 > MA60)
        ma_pts = 25.0
        if ma5 is not None and close_p > ma5:
            ma_pts += 15.0
        if ma20 is not None and close_p > ma20:
            ma_pts += 25.0
        if ma60 is not None and close_p > ma60:
            ma_pts += 15.0
        if ma20_above_ma60 is True:
            ma_pts += 15.0
        elif ma60 is None:
            unavailable_inputs.append("ma60（历史不足 60 根日线）")
            # Re-center partial MA alignment when MA60 is unavailable
            if ma20 is not None and close_p > ma20:
                ma_pts += 10.0
        ma_score = _clamp(ma_pts)

        # 3. RSI-14 + Price-Normalized Scale-Invariant MACD (SC-5)
        if rsi14 is not None:
            if 50.0 <= rsi14 <= 68.0:
                rsi_sub = 84.0
            elif 40.0 <= rsi14 < 50.0:
                rsi_sub = 60.0
            elif 68.0 < rsi14 <= 78.0:
                rsi_sub = 68.0
            elif rsi14 > 78.0:
                rsi_sub = 42.0
            else:
                rsi_sub = 52.0
        else:
            rsi_sub = NEUTRAL_SCORE
            unavailable_inputs.append("rsi_14（样本不足）")

        # Scale-invariant MACD scoring using price-normalized histogram (%)
        if macd_hist_pct is not None and macd_bullish is not None:
            if macd_bullish:
                macd_sub = _linear_map(macd_hist_pct, 0.0, 0.02, 74.0, 92.0)
            else:
                # Normalize around -0.5% to +0.5% of price (scale-invariant!)
                macd_sub = _linear_map(macd_hist_pct, -0.015, 0.005, 28.0, 62.0)
        else:
            macd_sub = NEUTRAL_SCORE
            unavailable_inputs.append("macd（样本不足）")

        rsi_macd_score = _clamp(0.50 * rsi_sub + 0.50 * macd_sub)

        # 4. Volume Surge (5D/20D volume ratio, signed by return_20d)
        if vol_ratio is not None:
            if r20 is not None and r20 >= 0.0:
                vol_score = _linear_map(vol_ratio, 0.65, 1.55, 35.0, 92.0)
            elif r20 is not None:
                vol_score = _linear_map(vol_ratio, 1.55, 0.65, 25.0, 72.0)
            else:
                vol_score = _linear_map(vol_ratio, 0.65, 1.55, 40.0, 75.0)
        else:
            vol_score = NEUTRAL_SCORE
            unavailable_inputs.append("volume_ratio_20d（成交量缺失或全为 0）")
            assumptions.append("成交量数据不可用，量能分项按中性 50 分处理")

        # 5. Breakout & Pullback Structure (preserving real dist_52w == 0.0 — SC-1)
        if dist_52w is not None:
            breakout_score = _linear_map(dist_52w, -0.35, 0.0, 25.0, 92.0)
            if (
                ma20 is not None
                and ma20 > 0
                and 0.0 <= (close_p - ma20) / ma20 <= 0.03
                and ma20_above_ma60 is True
            ):
                breakout_score = _clamp(breakout_score + 8.0)
        else:
            breakout_score = NEUTRAL_SCORE
            unavailable_inputs.append("dist_from_52w_high（样本不足）")

        # 6. Momentum & 60D Relative Strength vs Market Benchmark
        if rs60 is not None:
            momentum_score = _linear_map(rs60, -0.15, 0.18, 20.0, 95.0)
        elif r20 is not None:
            momentum_score = _linear_map(r20, -0.15, 0.18, 20.0, 95.0)
            unavailable_inputs.append("relative_strength_60d（基准或 60 日历史不足，降级为 20 日绝对动量）")
        else:
            momentum_score = NEUTRAL_SCORE
            unavailable_inputs.append("relative_strength_60d（历史不足）")

        sub_scores: Dict[str, float] = {
            "trend": trend_score,
            "ma_alignment": ma_score,
            "rsi_macd": rsi_macd_score,
            "volume_surge": vol_score,
            "breakout": breakout_score,
            "momentum": momentum_score,
        }

        total_weight = sum(weights[k] for k in sub_scores)
        if total_weight <= 0:
            total_weight = 1.0
        base_score = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        clamped_mod = max(-3.0, min(3.0, float(uzi_modifier or 0.0)))
        final_score = max(0.0, min(100.0, base_score + clamped_mod))

        measured_inputs: Dict[str, Any] = {}
        for k, v in (
            ("ma20", ma20),
            ("ma60", ma60),
            ("rsi14", rsi14),
            ("macd_dif_pct", macd_dif_pct),
            ("macd_dea_pct", macd_dea_pct),
            ("macd_hist_pct", macd_hist_pct),
            ("macd_hist_pct_canonical", macd_hist_pct_canonical),
            ("macd_bullish", macd_bullish),
            ("volume_ratio_20d", vol_ratio),
            ("return_20d", r20),
            ("return_60d", r60),
            ("dist_from_52w_high", dist_52w),
            ("relative_strength_60d", rs60),
        ):
            if v is not None:
                measured_inputs[k] = v

        trace = {
            "symbol": symbol,
            "method": METHOD,
            "current_close": round(close_p, 4),
            "ma5": ma5,
            "ma20": ma20,
            "ma60": ma60,
            "rsi14": rsi14,
            "macd_dif_pct": macd_dif_pct,
            "macd_dea_pct": macd_dea_pct,
            "macd_hist_pct": macd_hist_pct,
            "macd_hist_pct_canonical": macd_hist_pct_canonical,
            "macd_hist_pct_convention": "macd_hist_pct=2*(dif-dea)/close（展示口径，公式标定用）；macd_hist_pct_canonical=(dif-dea)/close（quant_core 数据口径）",
            "macd_bullish": macd_bullish,
            "volume_ratio_20d": vol_ratio,
            "ret_20d_pct": round(r20 * 100.0, 2) if r20 is not None else None,
            "ret_60d_pct": round(r60 * 100.0, 2) if r60 is not None else None,
            "relative_strength_60d": rs60,
            "base_score": round(base_score, 2),
            "uzi_modifier": round(clamped_mod, 2),
            "components": sub_scores,
            "weights": {k: weights[k] for k in sub_scores},
        }

        prov_status = "OK" if not unavailable_inputs else "PARTIAL"

        return {
            "score": round(final_score, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": METHOD,
                "status": prov_status,
                "bars_count": bars_count,
                "measured_inputs": measured_inputs,
                "heuristic_components": [],
                "unavailable_inputs": unavailable_inputs,
                "assumptions": assumptions,
                "as_of": tech.get("last_date"),
                "limitations": "技术时机基于真实日线收盘价与成交量计算（含 RSI-14 与按价格归一化的 MACD 12/26/9），不包含日内分钟级微结构。",
            },
        }
