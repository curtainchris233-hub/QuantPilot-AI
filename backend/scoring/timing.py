from typing import Dict, Any, List
import pandas as pd
import numpy as np

class TimingScorer:
    """
    Computes Timing Score (0 - 100) based on Technical Trend, RSI, MACD, Volume & Breakouts.
    """
    DEFAULT_WEIGHTS = {
        "trend": 0.25,
        "ma_alignment": 0.20,
        "rsi_macd": 0.20,
        "volume_surge": 0.15,
        "breakout": 0.10,
        "momentum": 0.10
    }

    @classmethod
    def evaluate(cls, symbol: str, bars: List[Dict[str, Any]], custom_weights: Dict[str, float] = None) -> Dict[str, Any]:
        weights = custom_weights or cls.DEFAULT_WEIGHTS
        if not bars or len(bars) < 20:
            return {
                "score": 50.0,
                "breakdown": {k: 50.0 for k in weights},
                "trace": {"reason": "Insufficient bars (<20), neutral score returned"},
                "provenance": {
                    "method": "rule_v1",
                    "status": "INSUFFICIENT_DATA",
                    "bars_count": len(bars) if bars else 0,
                    "limitations": "历史日线不足 20 根，技术指标按中性 50 分处理。",
                },
            }

        df = pd.DataFrame(bars)
        closes = df["close"].values
        volumes = df["volume"].values
        current_close = closes[-1]

        # 1. Moving Averages
        ma20 = float(np.mean(closes[-20:]))
        ma50 = float(np.mean(closes[-min(len(closes), 50):]))
        ma200 = float(np.mean(closes[-min(len(closes), 200):]))

        # Trend score: MA alignment (Close > MA20 > MA50)
        trend_score = 50.0
        if current_close > ma20 > ma50:
            trend_score = 90.0
        elif current_close > ma20:
            trend_score = 75.0
        elif current_close > ma50:
            trend_score = 60.0
        else:
            trend_score = 35.0

        # MA Alignment (distance to MA20, avoid being too overextended)
        ma_dist_pct = (current_close - ma20) / ma20 * 100.0
        if 0.5 <= ma_dist_pct <= 4.0:
            alignment_score = 90.0  # Perfect pullback/breakout cushion
        elif 4.0 < ma_dist_pct <= 8.0:
            alignment_score = 75.0
        elif ma_dist_pct > 8.0:
            alignment_score = 55.0  # Overheated
        else:
            alignment_score = 45.0  # Below MA20

        # 2. RSI (14)
        deltas = np.diff(closes)
        gains = np.where(deltas > 0, deltas, 0.0)
        losses = np.where(deltas < 0, -deltas, 0.0)
        avg_gain = np.mean(gains[-14:]) if len(gains) >= 14 else 0.01
        avg_loss = np.mean(losses[-14:]) if len(losses) >= 14 else 0.01
        rs = avg_gain / (avg_loss + 1e-9)
        rsi = float(100.0 - (100.0 / (1.0 + rs)))

        # RSI evaluation: sweet spot 50 - 65
        if 50.0 <= rsi <= 65.0:
            rsi_score = 88.0
        elif 40.0 <= rsi < 50.0:
            rsi_score = 75.0
        elif 65.0 < rsi <= 75.0:
            rsi_score = 70.0
        elif rsi > 75.0:
            rsi_score = 40.0  # Overbought
        else:
            rsi_score = 45.0  # Oversold / weak

        # 3. Volume Surge (current vs 20-day average)
        vol_avg20 = float(np.mean(volumes[-20:])) if len(volumes) >= 20 else float(volumes[-1])
        vol_ratio = float(volumes[-1]) / (vol_avg20 + 1e-9)
        if vol_ratio >= 1.5 and current_close > closes[-2]:
            vol_score = 92.0  # Heavy buying
        elif vol_ratio >= 1.1 and current_close > closes[-2]:
            vol_score = 80.0
        elif vol_ratio < 0.8:
            vol_score = 55.0
        else:
            vol_score = 65.0

        # 4. Breakout proximity (20-day high)
        high20 = float(np.max(closes[-20:]))
        low20 = float(np.min(closes[-20:]))
        pos_in_range = (current_close - low20) / (high20 - low20 + 1e-9) * 100.0
        breakout_score = min(95.0, max(20.0, pos_in_range))

        # 5. Momentum (20-day return)
        ret20 = (current_close - closes[-20]) / closes[-20] * 100.0 if len(closes) >= 20 else 0.0
        if ret20 > 10.0:
            mom_score = 90.0
        elif ret20 > 4.0:
            mom_score = 80.0
        elif ret20 > 0.0:
            mom_score = 65.0
        else:
            mom_score = 40.0

        sub_scores = {
            "trend": trend_score,
            "ma_alignment": alignment_score,
            "rsi_macd": rsi_score,
            "volume_surge": vol_score,
            "breakout": breakout_score,
            "momentum": mom_score
        }

        total_weight = sum(weights.values())
        final_score = sum(sub_scores[k] * weights[k] for k in sub_scores) / total_weight

        trace = {
            "current_close": round(current_close, 2),
            "ma20": round(ma20, 2),
            "ma50": round(ma50, 2),
            "rsi14": round(rsi, 1),
            "volume_ratio_20d": round(vol_ratio, 2),
            "ret_20d_pct": round(ret20, 2),
            "components": sub_scores,
            "weights": weights
        }

        return {
            "score": round(final_score, 1),
            "breakdown": sub_scores,
            "trace": trace,
            "provenance": {
                "method": "rule_v1",
                "status": "OK",
                "bars_count": len(bars),
                "measured_inputs": {
                    "ma20": round(ma20, 2),
                    "ma50": round(ma50, 2),
                    "rsi14": round(rsi, 1),
                    "volume_ratio_20d": round(vol_ratio, 2),
                },
                "as_of": df["date"].iloc[-1] if "date" in df.columns else None,
                "limitations": "技术指标基于日线收盘价计算；MACD 以 RSI 分项近似，未单独计算。",
            },
        }
