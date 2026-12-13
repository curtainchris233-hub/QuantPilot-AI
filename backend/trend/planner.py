"""Multi-Timeframe Stage Verdict, Smart Structural Trade Planner & Replay Outcome Evaluator.

Translates Chanlun geometry (strokes, Zhongshu `[ZD, ZG]`, fractals, MACD, and
`1B/2B/3B/1S/2S/3S` signals) into:
1. Unmistakable per-timeframe Bull / Bear / Range stage labels.
2. Three-timeframe resonance synthesis (`STRONG_BULL / BULL_BIAS / NEUTRAL_RANGE / BEAR_AVOID / STRONG_BEAR`).
3. Smart Dual-Mode Structural Plan (`allow_short=False` default Long-first;
   `allow_short=True` bidirectional) with concrete `entry_zone`, `trigger_condition`,
   `stop_loss`, `target_1`, `target_2`, `risk_reward_ratio`, and honest `WAIT / OBSERVE / AVOID`
   when no edge or R:R is insufficient.
4. Post-cutoff replay scorecard (`evaluate_replay_outcome`) verifying whether the
   plan at time `T` subsequently hit `target_1`, `target_2`, or `stop_loss` first.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from backtest.execution_model import resolve_intrabar_stop_and_target, round_trip_cost_ratio

RULE_DISCLOSURE_ZH = (
    "规则口径：止损优先取结构低点/高点并加缓冲；结构风险不足时按收盘价 1% 计最小风险距离；"
    "目标优先取结构高低点，无结构参照时按收盘价 ±5% 作为最低参考；"
    "第一目标最低 2R，第二目标最低约 3.3R。以上为固定规则参数，不是收益预测。"
)


#: 缠论结构止损缓冲（-0.8%）：低于结构低点/上沿才判定结构失效，是明示的模型参数。
STRUCTURE_STOP_BUFFER = 0.008
#: 盈亏比分母下限（现价的 1%），防止止损距离趋零时算出发散的比值。
RR_FLOOR_PCT = 0.01

INTERVAL_NAME: Dict[str, str] = {
    "1mo": "月线",
    "1wk": "周线",
    "1d": "日线",
    "4h": "4小时",
    "240m": "4小时",
    "60m": "60分钟",
    "1h": "60分钟",
}


def classify_timeframe_stage(
    interval: str,
    chanlun_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Classify the current structural bull/bear stage for a single timeframe."""
    iv_label = INTERVAL_NAME.get(interval, interval)
    bars = chanlun_data.get("bars") or []
    if chanlun_data.get("insufficient_data") or len(bars) < 10:
        return {
            "interval": interval,
            "interval_label": iv_label,
            "available": False,
            "stance": "NEUTRAL",
            "stage_code": "INSUFFICIENT_DATA",
            "stage_label": "样本不足",
            "zhongshu_relation": "NONE",
            "active_stroke_dir": None,
            "latest_signal": None,
            "last_close": bars[-1]["close"] if bars else None,
            "summary": f"{iv_label}有效 K 线不足 10 根，暂不作结构判定。",
        }

    last_bar = bars[-1]
    close_p = float(last_bar["close"])
    strokes = chanlun_data.get("strokes") or []
    zhongshu_list = chanlun_data.get("zhongshu") or []
    signals = chanlun_data.get("signals") or []

    last_stroke = strokes[-1] if strokes else None
    active_dir = last_stroke["direction"] if last_stroke else ("UP" if close_p >= bars[0]["close"] else "DOWN")
    last_zs = zhongshu_list[-1] if zhongshu_list else None

    # Consider a signal "recent/active" if it occurred within the last 12 bars
    recent_sig = None
    if signals and (len(bars) - 1 - signals[-1]["bar_idx"]) <= 12:
        recent_sig = signals[-1]

    zs_rel = "NO_ZHONGSHU"
    if last_zs:
        if close_p > last_zs["zg"]:
            zs_rel = "ABOVE_ZG"
        elif close_p < last_zs["zd"]:
            zs_rel = "BELOW_ZD"
        else:
            zs_rel = "INSIDE_ZS"

    # Stage decision tree
    if recent_sig and recent_sig["code"] in ("3B", "2B", "1B") and close_p >= recent_sig["price"] * 0.985:
        stance = "BULLISH"
        stage_code = f"SIGNAL_{recent_sig['code']}"
        stage_label = f"多头 · {recent_sig['name']}"
        summary = f"{iv_label}触发{recent_sig['name']}（锚点 {recent_sig['price']:.2f}），多头结构成立。"
    elif recent_sig and recent_sig["code"] in ("3S", "2S", "1S") and close_p <= recent_sig["price"] * 1.015:
        stance = "BEARISH"
        stage_code = f"SIGNAL_{recent_sig['code']}"
        stage_label = f"空头 · {recent_sig['name']}"
        summary = f"{iv_label}出现{recent_sig['name']}（锚点 {recent_sig['price']:.2f}），上方压制明显。"
    elif zs_rel == "ABOVE_ZG":
        stance = "BULLISH"
        if active_dir == "UP":
            stage_code = "BULL_BREAKOUT"
            stage_label = "中枢上方 · 多头推进"
            summary = f"{iv_label}收盘 ({close_p:.2f}) 站稳{last_zs['label']}上沿 ZG ({last_zs['zg']:.2f})，向上笔延续。"
        else:
            stage_code = "BULL_PULLBACK"
            stage_label = "中枢上方 · 回踩观察"
            summary = f"{iv_label}处于{last_zs['label']}上沿 ZG ({last_zs['zg']:.2f}) 上方回踩，关注不进中枢的三买确认。"
    elif zs_rel == "BELOW_ZD":
        stance = "BEARISH"
        if active_dir == "DOWN":
            stage_code = "BEAR_BREAKDOWN"
            stage_label = "中枢下方 · 破位下行"
            summary = f"{iv_label}收盘 ({close_p:.2f}) 位于{last_zs['label']}下沿 ZD ({last_zs['zd']:.2f}) 下方，向下笔主导。"
        else:
            stage_code = "BEAR_REBOUND_WEAK"
            stage_label = "中枢下方 · 弱势反抽"
            summary = f"{iv_label}跌破{last_zs['label']}下沿 ZD ({last_zs['zd']:.2f}) 后反抽，未站回中枢前谨防三卖。"
    elif zs_rel == "INSIDE_ZS":
        stance = "NEUTRAL"
        stage_code = "RANGE_OSCILLATION"
        stage_label = f"{last_zs['label']}震荡拉锯"
        summary = (
            f"{iv_label}运行于{last_zs['label']}区间 [{last_zs['zd']:.2f}, {last_zs['zg']:.2f}] 内部，"
            "多空拉锯，突破 ZG 或失守 ZD 前宜控仓等待。"
        )
    else:
        # No 3-stroke Zhongshu yet — judge from confirmed strokes & MA20 slope
        ma20 = sum(b["close"] for b in bars[-20:]) / min(20, len(bars))
        if active_dir == "UP" and close_p >= ma20:
            stance = "BULLISH"
            stage_code = "STROKE_UP"
            stage_label = "向上笔推进（无中枢）"
            summary = f"{iv_label}处于向上笔推进且站上 20 均线 ({ma20:.2f})。"
        elif active_dir == "DOWN" and close_p < ma20:
            stance = "BEARISH"
            stage_code = "STROKE_DOWN"
            stage_label = "向下笔调整（无中枢）"
            summary = f"{iv_label}处于向下笔回调且位于 20 均线 ({ma20:.2f}) 下方。"
        else:
            stance = "NEUTRAL"
            stage_code = "TRANSITION"
            stage_label = "结构过渡观察"
            summary = f"{iv_label}多空切换过渡期，尚未形成完整三笔中枢。"

    return {
        "interval": interval,
        "interval_label": iv_label,
        "available": True,
        "stance": stance,
        "stage_code": stage_code,
        "stage_label": stage_label,
        "zhongshu_relation": zs_rel,
        "latest_zhongshu": {
            "label": last_zs["label"],
            "zd": last_zs["zd"],
            "zg": last_zs["zg"],
            "dd": last_zs["dd"],
            "gg": last_zs["gg"],
        }
        if last_zs
        else None,
        "active_stroke_dir": active_dir,
        "latest_signal": recent_sig,
        "last_close": round(close_p, 4),
        "summary": summary,
    }


def synthesize_multi_timeframe(
    stages: Sequence[Dict[str, Any]],
    degraded_note: Optional[str] = None,
) -> Dict[str, Any]:
    """Combine Large + Medium + Small timeframe stages into a single clear verdict."""
    usable = [s for s in stages if s.get("available")]
    if not usable:
        return {
            "verdict": "UNAVAILABLE",
            "verdict_label": "行情不足 · 无法判定",
            "stance": "NEUTRAL",
            "confidence": 0,
            "summary": "各周期均未取得足够 K 线，暂不输出多空结论。",
            "degraded_note": degraded_note,
            "levels": list(stages),
        }

    # Weights: Large (0.40), Medium (0.35), Small (0.25)
    raw_weights = [0.40, 0.35, 0.25][: len(usable)]
    w_sum = sum(raw_weights)
    stance_val = {"BULLISH": 1.0, "NEUTRAL": 0.0, "BEARISH": -1.0}

    score = sum(
        (w / w_sum) * stance_val.get(s["stance"], 0.0)
        for w, s in zip(raw_weights, usable)
    )

    bull_cnt = sum(1 for s in usable if s["stance"] == "BULLISH")
    bear_cnt = sum(1 for s in usable if s["stance"] == "BEARISH")

    if bull_cnt == len(usable) or score >= 0.72:
        verdict = "STRONG_BULL"
        verdict_label = "多周期多头共振"
        stance = "BULLISH"
        confidence = min(92, int(round(65 + score * 25)))
    elif score >= 0.25:
        verdict = "BULL_BIAS"
        verdict_label = "大中周期偏多 · 等小级别买点"
        stance = "BULLISH"
        confidence = int(round(58 + score * 22))
    elif bear_cnt == len(usable) or score <= -0.72:
        verdict = "STRONG_BEAR"
        verdict_label = "多周期空头压制"
        stance = "BEARISH"
        confidence = min(92, int(round(65 + abs(score) * 25)))
    elif score <= -0.25:
        verdict = "BEAR_AVOID"
        verdict_label = "空头占优 · 规避或减仓"
        stance = "BEARISH"
        confidence = int(round(58 + abs(score) * 22))
    else:
        verdict = "NEUTRAL_RANGE"
        verdict_label = "周期分歧 / 中枢震荡观望"
        stance = "NEUTRAL"
        confidence = 50

    parts = [f"{s['interval_label']}：{s['stage_label']}" for s in usable]
    summary = " ｜ ".join(parts)

    return {
        "verdict": verdict,
        "verdict_label": verdict_label,
        "stance": stance,
        "score": round(score, 3),
        "confidence": confidence,
        "summary": summary,
        "degraded_note": degraded_note,
        "levels": list(stages),
    }


def generate_structural_plan(
    symbol: str,
    currency: str,
    primary_interval: str,
    chanlun_data: Dict[str, Any],
    stage: Dict[str, Any],
    resonance: Optional[Dict[str, Any]] = None,
    allow_short: bool = False,
) -> Dict[str, Any]:
    """Generate concrete entry zone, trigger condition, stop-loss & targets from Chanlun structure."""
    bars = chanlun_data.get("bars") or []
    if not bars or chanlun_data.get("insufficient_data"):
        return {
            "symbol": symbol,
            "currency": currency,
            "mode": "BIDIRECTIONAL" if allow_short else "LONG_FIRST",
            "direction": "NONE",
            "action": "UNAVAILABLE",
            "action_label": "数据不足 · 暂不生成计划",
            "entry_zone": None,
            "trigger_price": None,
            "trigger_condition": "需至少 10 根有效 K 线才能计算缠论结构位。",
            "stop_loss": None,
            "target_1": None,
            "target_2": None,
            "risk_reward_ratio": None,
            "invalidation_condition": None,
            "rationale": "历史样本不足，不输出任何入场或止损价位。",
        }

    close_p = float(bars[-1]["close"])
    fractals = chanlun_data.get("fractals") or []
    strokes = chanlun_data.get("strokes") or []
    zhongshu_list = chanlun_data.get("zhongshu") or []
    signals = chanlun_data.get("signals") or []

    last_zs = zhongshu_list[-1] if zhongshu_list else None
    bottom_fractals = [f for f in fractals if f["type"] == "BOTTOM"]
    top_fractals = [f for f in fractals if f["type"] == "TOP"]
    last_bot = bottom_fractals[-1] if bottom_fractals else None
    last_top = top_fractals[-1] if top_fractals else None
    recent_sig = signals[-1] if (signals and len(bars) - 1 - signals[-1]["bar_idx"] <= 12) else None

    overall_stance = (resonance or {}).get("stance") or stage.get("stance") or "NEUTRAL"
    tf_stance = stage.get("stance") or "NEUTRAL"

    # Estimate natural volatility step (14-bar average range) to size zones realistically
    recent_slice = bars[-min(20, len(bars)) :]
    avg_bar_range = sum(max(b["high"] - b["low"], b["close"] * 0.008) for b in recent_slice) / len(recent_slice)

    # ------------------------------------------------------------------
    # Case 1: Bullish / Long Candidate
    # ------------------------------------------------------------------
    if tf_stance == "BULLISH" or (overall_stance == "BULLISH" and tf_stance == "NEUTRAL"):
        # Anchor support & stop-loss on real Chanlun landmarks
        if recent_sig and recent_sig["side"] == "BUY":
            anchor_low = float(recent_sig["price"])
            zone_low = round(max(anchor_low, close_p - avg_bar_range * 0.9), 2)
            zone_high = round(max(zone_low * 1.006, min(close_p * 1.008, anchor_low + avg_bar_range * 1.3)), 2)
            stop_loss = round(min(anchor_low * (1.0 - STRUCTURE_STOP_BUFFER), zone_low - avg_bar_range * 0.8), 2)
            trigger_price = round(last_bot["fractal_high"] if last_bot else zone_high, 2)
            trigger_cond = (
                f"基于 {recent_sig['name']}，价格在区间内企稳且向上突破底分型上沿 {trigger_price:.2f}（或小级别底分型确认）"
            )
            inv_cond = f"收盘有效跌破 {recent_sig['code']} 结构低点 {stop_loss:.2f}，多头结构破坏，计划立即作废。"
        elif last_zs and close_p > last_zs["zg"]:
            # Above Zhongshu ZG: ideal entry is pullback near ZG rather than chasing far above
            zg = float(last_zs["zg"])
            zd = float(last_zs["zd"])
            dist_above_zg = (close_p - zg) / zg if zg > 0 else 0.0
            zone_low = round(zg, 2)
            zone_high = round(max(zg + avg_bar_range * 0.9, zg * 1.015), 2)
            stop_loss = round(min(zg * 0.985, max(zd, zg - avg_bar_range * 1.5)), 2)
            trigger_price = round(zone_high, 2)
            if dist_above_zg > 0.06:
                # Extended far above ZG -> warn against chasing, wait pullback!
                mid_ref = (zone_low + zone_high) / 2.0
                risk_u = max(mid_ref - stop_loss, avg_bar_range * 0.5)
                t1 = round(max(float(last_zs["gg"]), mid_ref + risk_u * 2.2), 2)
                t2 = round(mid_ref + risk_u * 3.5, 2)
                rr = round((t1 - mid_ref) / risk_u, 2)
                return {
                    "symbol": symbol,
                    "currency": currency,
                    "mode": "BIDIRECTIONAL" if allow_short else "LONG_FIRST",
                    "direction": "LONG",
                    "action": "WAIT_PULLBACK",
                    "action_label": "偏多但偏离中枢 · 等回踩介入",
                    "entry_zone": [zone_low, zone_high],
                    "trigger_price": trigger_price,
                    "trigger_condition": (
                        f"当前价 ({close_p:.2f}) 偏离{last_zs['label']}上沿 ZG ({zg:.2f}) 达 {dist_above_zg*100:.1f}%，"
                        f"不追高；等待回踩 [{zone_low:.2f}, {zone_high:.2f}] 出现底分型不进中枢（三买）再触发。"
                    ),
                    "stop_loss": stop_loss,
                    "target_1": t1,
                    "target_2": t2,
                    "risk_reward_ratio": rr,
                    "invalidation_condition": f"回踩跌回{last_zs['label']}内部且失守 {stop_loss:.2f} 则放弃三买预期。",
                    "rationale": f"顺应多头方向，但以中枢上沿 ZG ({zg:.2f}) 作为安全边际锚点控制盈亏比。",
                }
            trigger_cond = f"回踩或贴近{last_zs['label']}上沿 [{zone_low:.2f}, {zone_high:.2f}] 不破 ZG，放量阳线站稳 {trigger_price:.2f}"
            inv_cond = f"有效跌回{last_zs['label']}内部且跌破 {stop_loss:.2f}，三买结构失败。"
        else:
            support_ref = float(last_bot["price"]) if last_bot else (close_p - avg_bar_range * 1.8)
            zone_low = round(max(support_ref, close_p - avg_bar_range * 1.0), 2)
            zone_high = round(close_p + avg_bar_range * 0.35, 2)
            if zone_low > zone_high:
                zone_low, zone_high = zone_high, zone_low
            stop_loss = round(min(support_ref * (1.0 - STRUCTURE_STOP_BUFFER), zone_low - avg_bar_range * 1.1), 2)
            trigger_price = round(last_bot["fractal_high"] if last_bot and last_bot["fractal_high"] >= zone_low else zone_high, 2)
            trigger_cond = f"价格在 [{zone_low:.2f}, {zone_high:.2f}] 企稳并突破近端分型确认位 {trigger_price:.2f}"
            inv_cond = f"跌破近端底分型保护位 {stop_loss:.2f} 时止损离场。"

        mid_entry = (zone_low + zone_high) / 2.0
        risk_per_unit = max(mid_entry - stop_loss, close_p * RR_FLOOR_PCT)

        # Natural structural resistance vs minimum 2.0R projection
        struct_high = max(
            [
                p
                for p in (
                    last_zs["gg"] if last_zs else None,
                    last_top["price"] if last_top else None,
                    strokes[-1]["high"] if strokes else None,
                )
                if p is not None
            ]
            or [close_p * 1.05]
        )
        target_1 = round(max(struct_high, mid_entry + risk_per_unit * 2.0), 2)
        target_2 = round(max(target_1 + avg_bar_range * 1.5, mid_entry + risk_per_unit * 3.3), 2)
        rr = round((target_1 - mid_entry) / risk_per_unit, 2)

        fallback_used: list[str] = []
        if (mid_entry - stop_loss) < close_p * RR_FLOOR_PCT:
            fallback_used.append("risk_floor_1pct")
        if not any(
            p is not None
            for p in (
                last_zs["gg"] if last_zs else None,
                last_top["price"] if last_top else None,
                strokes[-1]["high"] if strokes else None,
            )
        ):
            fallback_used.append("target_close_plus_5pct")

        action_code = "LONG_SETUP" if zone_low <= close_p <= zone_high * 1.015 else "WAIT_TRIGGER"
        action_label = "多头结构就绪 · 关注触发" if action_code == "LONG_SETUP" else "多头趋势 · 等待触发区间"

        return {
            "symbol": symbol,
            "currency": currency,
            "mode": "BIDIRECTIONAL" if allow_short else "LONG_FIRST",
            "direction": "LONG",
            "action": action_code,
            "action_label": action_label,
            "entry_zone": [zone_low, zone_high],
            "trigger_price": trigger_price,
            "trigger_condition": trigger_cond,
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "risk_reward_ratio": rr,
            "rule_disclosure_zh": RULE_DISCLOSURE_ZH,
            "fallback_used": fallback_used,
            "invalidation_condition": inv_cond,
            "rationale": (
                f"当前{INTERVAL_NAME.get(primary_interval, primary_interval)}处于「{stage['stage_label']}」，"
                f"入场带 [{zone_low:.2f}, {zone_high:.2f}] 锚定结构支撑，测算第一目标盈亏比 {rr}:1。"
            ),
        }

    # ------------------------------------------------------------------
    # Case 2: Bearish Stage -> Default Avoid/Reduce OR Optional Short Setup
    # ------------------------------------------------------------------
    if tf_stance == "BEARISH" or overall_stance == "BEARISH":
        resist_ref = (
            float(last_zs["zd"])
            if (last_zs and close_p < last_zs["zd"])
            else (float(last_top["price"]) if last_top else close_p + avg_bar_range * 1.8)
        )
        if not allow_short:
            reclaim_level = round(last_zs["zg"] if last_zs else resist_ref, 2)
            defensive_line = round(
                min(b["low"] for b in bars[-5:]) * 0.995,
                2,
            )
            return {
                "symbol": symbol,
                "currency": currency,
                "mode": "LONG_FIRST",
                "direction": "FLAT",
                "action": "AVOID_OR_REDUCE",
                "action_label": "空头压制 · 规避追多 / 持仓防守",
                "entry_zone": None,
                "trigger_price": reclaim_level,
                "trigger_condition": (
                    f"当前默认「多头优先」模式：空头阶段不开新多单。"
                    f"须等待放量收复结构压制位 {reclaim_level:.2f} 且次笔回踩不破后再评估做多。"
                ),
                "stop_loss": defensive_line,
                "target_1": None,
                "target_2": None,
                "risk_reward_ratio": None,
                "invalidation_condition": (
                    f"若已有存量持仓，跌破近端低点防守位 {defensive_line:.2f} 应严格执行减仓或止损纪律。"
                ),
                "rationale": (
                    f"{INTERVAL_NAME.get(primary_interval, primary_interval)}处于「{stage['stage_label']}」，"
                    "向下笔或中枢下方压制未解除，诚实提示观望规避（如需测算做空区间可开启右上角「允许做空」）。"
                ),
            }

        # Bidirectional mode (`allow_short=True`) -> construct disciplined SHORT setup
        zone_high = round(min(resist_ref, close_p + avg_bar_range * 1.0), 2)
        zone_low = round(max(zone_high - avg_bar_range * 0.9, close_p * (1.0 - STRUCTURE_STOP_BUFFER)), 2)
        if zone_low > zone_high:
            zone_low, zone_high = zone_high, zone_low
        stop_loss = round(max(resist_ref * 1.008, zone_high + avg_bar_range * 1.1), 2)
        mid_entry = (zone_low + zone_high) / 2.0
        risk_per_unit = max(stop_loss - mid_entry, close_p * RR_FLOOR_PCT)
        struct_low = min(
            [
                p
                for p in (
                    last_zs["dd"] if last_zs else None,
                    last_bot["price"] if last_bot else None,
                )
                if p is not None
            ]
            or [close_p * 0.94]
        )
        target_1 = round(min(struct_low, mid_entry - risk_per_unit * 2.0), 2)
        target_2 = round(max(0.01, min(target_1 - avg_bar_range * 1.5, mid_entry - risk_per_unit * 3.2)), 2)
        rr = round((mid_entry - target_1) / risk_per_unit, 2)
        trigger_price = round(last_top["fractal_low"] if last_top else zone_low, 2)
        short_fallback: list[str] = []
        if (stop_loss - mid_entry) < close_p * RR_FLOOR_PCT:
            short_fallback.append("risk_floor_1pct")
        if not any(
            p is not None
            for p in (
                last_zs["dd"] if last_zs else None,
                last_bot["price"] if last_bot else None,
            )
        ):
            short_fallback.append("target_close_minus_6pct")

        return {
            "symbol": symbol,
            "currency": currency,
            "mode": "BIDIRECTIONAL",
            "direction": "SHORT",
            "action": "SHORT_SETUP",
            "action_label": "空头结构 · 反抽做空计划",
            "entry_zone": [zone_low, zone_high],
            "trigger_price": trigger_price,
            "trigger_condition": (
                f"反抽受阻于 [{zone_low:.2f}, {zone_high:.2f}] 压制带，出现顶分型且跌破 {trigger_price:.2f} 触发"
            ),
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "risk_reward_ratio": rr,
            "rule_disclosure_zh": RULE_DISCLOSURE_ZH,
            "fallback_used": short_fallback,
            "invalidation_condition": f"收盘放量站回结构止损位 {stop_loss:.2f} 上方，空头计划立即作废。",
            "rationale": f"已开启多空双向模式：依托中枢下沿/顶分型压制测算空头盈亏比 {rr}:1。",
        }

    # ------------------------------------------------------------------
    # Case 3: Inside Zhongshu / Neutral Range Oscillation -> Honest Observe
    # ------------------------------------------------------------------
    if last_zs:
        zd, zg = round(last_zs["zd"], 2), round(last_zs["zg"], 2)
        return {
            "symbol": symbol,
            "currency": currency,
            "mode": "BIDIRECTIONAL" if allow_short else "LONG_FIRST",
            "direction": "FLAT",
            "action": "OBSERVE_RANGE",
            "action_label": "中枢震荡 · 等待突破方向",
            "entry_zone": [zd, round(zd + (zg - zd) * 0.25, 2)],
            "trigger_price": zg,
            "trigger_condition": (
                f"当前处于{last_zs['label']} [{zd:.2f}, {zg:.2f}] 中部拉锯："
                f"稳健策略等待向上放量突破 ZG ({zg:.2f}) 回踩确认三买，或靠近下沿 ZD ({zd:.2f}) 出现底分型再试仓。"
            ),
            "stop_loss": round(last_zs["dd"] * (1.0 - STRUCTURE_STOP_BUFFER), 2),
            "target_1": round(last_zs["gg"], 2),
            "target_2": round(zg + (zg - zd), 2),
            "risk_reward_ratio": round(
                (last_zs["gg"] - zd) / max(zd - last_zs["dd"] * (1.0 - STRUCTURE_STOP_BUFFER), close_p * RR_FLOOR_PCT),
                2,
            ),
            "invalidation_condition": f"放量跌破中枢下沿 ZD ({zd:.2f}) 且反抽不回中枢（三卖）时彻底离场观望。",
            "rule_disclosure_zh": RULE_DISCLOSURE_ZH,
            "rationale": "中枢内部胜率与盈亏比均不占优，明确标注上下边界，拒绝在震荡中轴盲目交易。",
        }

    return {
        "symbol": symbol,
        "currency": currency,
        "mode": "BIDIRECTIONAL" if allow_short else "LONG_FIRST",
        "direction": "FLAT",
        "action": "OBSERVE_RANGE",
        "action_label": "结构未明 · 观望等待",
        "entry_zone": None,
        "trigger_price": None,
        "trigger_condition": "等待至少形成清晰底分型抬高（二买）或三笔中枢突破后再生成入场区间。",
        "stop_loss": round(min(b["low"] for b in recent_slice), 2),
        "target_1": None,
        "target_2": None,
        "risk_reward_ratio": None,
        "invalidation_condition": "未形成结构优势前保持空仓观察。",
        "rationale": "当前走势处于无中枢过渡态，严守「看不懂不做」风控纪律。",
    }


def _lookup_lower_tf_bars(
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]],
    bar: Mapping[str, Any],
    offset: int,
) -> Optional[Sequence[Mapping[str, Any]]]:
    if not lower_tf_bars_by_bar:
        return None
    for key in (
        bar.get("label"),
        bar.get("date"),
        bar.get("bar_start_utc"),
        bar.get("time"),
        str(offset),
        offset,
    ):
        if key is not None and key in lower_tf_bars_by_bar:
            return lower_tf_bars_by_bar[key]
    return None


def evaluate_replay_outcome(
    plan: Dict[str, Any],
    cutoff_bar: Dict[str, Any],
    future_bars: Sequence[Dict[str, Any]],
    *,
    lower_tf_bars_by_bar: Optional[Mapping[Any, Sequence[Mapping[str, Any]]]] = None,
    parent_source_id: Optional[str] = None,
    parent_adjustment: Optional[str] = None,
    expected_sub_bar_count: Optional[int] = None,
    cost_multiplier: float = 1.0,
) -> Dict[str, Any]:
    """Evaluate what happened strictly AFTER `cutoff_bar` against the structural plan generated at `T`.

    Uses `resolve_intrabar_stop_and_target` (chronological gap-open fill, optional validated lower-TF
    disambiguation, conservative stop-first fallback with explicit `factual_order`) and deducts
    market-aware round-trip execution costs via `execution_model.round_trip_cost_ratio`.
    Unfilled / invalidated-before-entry plans NEVER receive fabricated fill prices or PnL (A05).
    """
    if not future_bars:
        return {
            "has_future": False,
            "future_bars_count": 0,
            "status": "AT_LATEST_BAR",
            "summary": "当前已处于最新一根 K 线，后续无更多历史数据可验证。",
        }

    symbol = str(plan.get("symbol") or "US_EQUITY").strip() or "US_EQUITY"
    direction = str(plan.get("direction") or "").strip().upper()
    entry_zone = plan.get("entry_zone")
    stop_loss = plan.get("stop_loss")
    t1 = plan.get("target_1")
    t2 = plan.get("target_2")
    ref_close = float(cutoff_bar["close"])

    # Compute raw forward price excursion from cutoff close regardless of plan direction
    max_high = max(float(b["high"]) for b in future_bars)
    min_low = min(float(b["low"]) for b in future_bars)
    end_close = float(future_bars[-1]["close"])
    forward_ret_pct = round(((end_close - ref_close) / ref_close) * 100.0, 2) if ref_close > 0 else 0.0

    if direction not in ("LONG", "SHORT") or not entry_zone or stop_loss is None or t1 is None:
        return {
            "has_future": True,
            "future_bars_count": len(future_bars),
            "status": "NO_ACTIVE_TRADE_PLAN",
            "entry_triggered": False,
            "entry_fill_price": None,
            "exit_fill_price": None,
            "outcome_bar_offset": None,
            "outcome_label": None,
            "factual_order": "NONE",
            "factual_order_zh": "未触发",
            "ambiguous_bar": False,
            "gap_fill": False,
            "resolution_rule": "NO_ACTIVE_TRADE_PLAN",
            "lower_tf_evidence_valid": False,
            "lower_tf_reject_reason": None,
            "gross_return_pct": None,
            "round_trip_cost_pct": None,
            "net_return_pct": None,
            "cost_model": "backtest.execution_model",
            "forward_return_pct": forward_ret_pct,
            "max_up_pct": round(((max_high - ref_close) / ref_close) * 100.0, 2),
            "max_down_pct": round(((min_low - ref_close) / ref_close) * 100.0, 2),
            "summary": (
                f"当时建议为「{plan.get('action_label', '观望')}」（未开仓）；"
                f"后续 {len(future_bars)} 根 K 线区间涨跌 {forward_ret_pct:+.2f}%"
                f"（最高 {(max_high/ref_close - 1)*100:+.2f}% / 最低 {(min_low/ref_close - 1)*100:+.2f}%）。"
            ),
        }

    z_low, z_high = float(entry_zone[0]), float(entry_zone[1])
    if z_low > z_high:
        z_low, z_high = z_high, z_low
    sl_px = float(stop_loss)
    t1_px = float(t1)
    t2_px = float(t2) if t2 is not None else None

    entered = False
    invalidated_before_entry = False
    entry_price: Optional[float] = None
    entry_offset: Optional[int] = None

    outcome = "OPEN_AT_END"
    outcome_offset: Optional[int] = None
    outcome_label: Optional[str] = None
    exit_fill_price: Optional[float] = None
    factual_order = "NONE"
    factual_order_zh = "未触发"
    ambiguous_bar = False
    gap_fill = False
    resolution_rule = "NO_TRIGGER"
    lower_tf_evidence_valid = False
    lower_tf_reject_reason: Optional[str] = None
    mfe_pct = 0.0
    mae_pct = 0.0

    for offset, fb in enumerate(future_bars, start=1):
        bo = float(fb["open"])
        bh = float(fb["high"])
        bl = float(fb["low"])
        bc = float(fb["close"])
        fb_label = str(fb.get("label") or fb.get("date") or offset)
        sub_bars = _lookup_lower_tf_bars(lower_tf_bars_by_bar, fb, offset)

        entered_this_bar = False
        if not entered:
            # Strictly post-cutoff entry: check invalidation before entry first
            if direction == "LONG":
                if bo <= sl_px or (bl <= sl_px and bh < z_low):
                    invalidated_before_entry = True
                    outcome = "INVALIDATED_BEFORE_ENTRY"
                    outcome_offset = offset
                    outcome_label = fb_label
                    resolution_rule = "INVALIDATED_BEFORE_ENTRY"
                    break
            else:
                if bo >= sl_px or (bh >= sl_px and bl > z_high):
                    invalidated_before_entry = True
                    outcome = "INVALIDATED_BEFORE_ENTRY"
                    outcome_offset = offset
                    outcome_label = fb_label
                    resolution_rule = "INVALIDATED_BEFORE_ENTRY"
                    break

            if bl <= z_high and bh >= z_low:
                entered = True
                entered_this_bar = True
                entry_price = round(min(max(bo, z_low), z_high), 6)
                entry_offset = offset
            else:
                continue

        assert entry_price is not None
        if direction == "LONG":
            mfe_pct = max(mfe_pct, ((bh - entry_price) / entry_price) * 100.0)
            mae_pct = min(mae_pct, ((bl - entry_price) / entry_price) * 100.0)
        else:
            mfe_pct = max(mfe_pct, ((entry_price - bl) / entry_price) * 100.0)
            mae_pct = min(mae_pct, ((entry_price - bh) / entry_price) * 100.0)

        # On the entry bar itself, anchor open to entry_price so pre-entry open outside zone
        # cannot be miscredited as a post-entry gap-through-target.
        eval_open = entry_price if entered_this_bar else bo
        eval_high = bh
        eval_low = bl
        if entered_this_bar and not sub_bars:
            if direction == "LONG" and bo > z_high and bc < t1_px:
                # Bar opened above entry zone and dropped into zone; pre-entry open/high may precede fill
                eval_high = max(entry_price, bc)
            elif direction == "SHORT" and bo < z_low and bc > t1_px:
                eval_low = min(entry_price, bc)

        res = resolve_intrabar_stop_and_target(
            open_price=eval_open,
            high_price=eval_high,
            low_price=eval_low,
            close_price=bc,
            stop_price=sl_px,
            target_price=t1_px,
            side=direction,
            lower_tf_bars=sub_bars,
            parent_symbol=symbol if sub_bars else None,
            parent_source_id=parent_source_id if sub_bars else None,
            parent_adjustment=parent_adjustment if sub_bars else None,
            expected_sub_bar_count=expected_sub_bar_count if sub_bars else None,
            parent_open=bo if sub_bars else None,
            parent_high=bh if sub_bars else None,
            parent_low=bl if sub_bars else None,
            parent_close=bc if sub_bars else None,
            parent_start_utc=fb.get("bar_start_utc") if sub_bars else None,
            parent_end_utc=fb.get("bar_end_utc") if sub_bars else None,
        )
        if res["outcome"] == "NONE":
            continue

        factual_order = str(res["factual_order"])
        factual_order_zh = str(res["factual_order_zh"])
        ambiguous_bar = bool(res["ambiguous_bar"])
        gap_fill = bool(res["gap_fill"])
        resolution_rule = str(res["resolution_rule"])
        lower_tf_evidence_valid = bool(res["lower_tf_evidence_valid"])
        lower_tf_reject_reason = res.get("lower_tf_reject_reason")
        outcome_offset = offset
        outcome_label = fb_label

        if res["outcome"] == "STOP_FIRST":
            outcome = "HIT_STOP_LOSS"
            exit_fill_price = float(res["raw_fill_price"]) if res["raw_fill_price"] is not None else sl_px
            break

        if res["outcome"] in ("TARGET_FIRST", "TARGET_HIT", "PARTIAL_TARGET"):
            t2_hit = (
                t2_px is not None
                and ((direction == "LONG" and eval_high >= t2_px) or (direction == "SHORT" and eval_low <= t2_px))
            )
            if t2_hit and t2_px is not None:
                res_t2 = resolve_intrabar_stop_and_target(
                    open_price=eval_open,
                    high_price=eval_high,
                    low_price=eval_low,
                    close_price=bc,
                    stop_price=sl_px,
                    target_price=t2_px,
                    side=direction,
                    lower_tf_bars=sub_bars,
                    parent_symbol=symbol if sub_bars else None,
                    parent_source_id=parent_source_id if sub_bars else None,
                    parent_adjustment=parent_adjustment if sub_bars else None,
                    expected_sub_bar_count=expected_sub_bar_count if sub_bars else None,
                    parent_open=bo if sub_bars else None,
                    parent_high=bh if sub_bars else None,
                    parent_low=bl if sub_bars else None,
                    parent_close=bc if sub_bars else None,
                    parent_start_utc=fb.get("bar_start_utc") if sub_bars else None,
                    parent_end_utc=fb.get("bar_end_utc") if sub_bars else None,
                )
                if res_t2["outcome"] in ("TARGET_FIRST", "TARGET_HIT"):
                    outcome = "HIT_TARGET_2"
                    exit_fill_price = (
                        float(res_t2["raw_fill_price"]) if res_t2["raw_fill_price"] is not None else t2_px
                    )
                    gap_fill = bool(res_t2["gap_fill"])
                    resolution_rule = str(res_t2["resolution_rule"])
                    break
            outcome = "HIT_TARGET_1"
            exit_fill_price = float(res["raw_fill_price"]) if res["raw_fill_price"] is not None else t1_px
            break

    gross_return_pct: Optional[float] = None
    round_trip_cost_pct: Optional[float] = None
    net_return_pct: Optional[float] = None

    if entered and entry_price is not None and entry_price > 0:
        mark_exit = exit_fill_price if exit_fill_price is not None else end_close
        raw_ret = ((mark_exit - entry_price) / entry_price) * 100.0
        signed_gross = -raw_ret if direction == "SHORT" else raw_ret
        cost_info = round_trip_cost_ratio(symbol, cost_multiplier=cost_multiplier, price=entry_price)
        rt_cost_pct = float(cost_info.get("round_trip_pct") or 0.0) * 100.0
        gross_return_pct = round(signed_gross, 4)
        round_trip_cost_pct = round(rt_cost_pct, 4)
        net_return_pct = round(signed_gross - rt_cost_pct, 4)

    if invalidated_before_entry:
        final_status = "INVALIDATED_BEFORE_ENTRY"
        summary = (
            f"第 +{outcome_offset} 根（{outcome_label}）在未触及入场区间 [{z_low:.2f}, {z_high:.2f}] "
            f"前已跌破/突破失效位 {sl_px:.2f}，计划失效未成交（净收益不计入）。"
        )
    elif not entered:
        final_status = "ENTRY_NOT_TRIGGERED"
        summary = f"后续 {len(future_bars)} 根 K 线价格未触及入场区间 [{z_low:.2f}, {z_high:.2f}]，计划未触发成交。"
    elif outcome in ("HIT_TARGET_1", "HIT_TARGET_2"):
        final_status = outcome
        tgt_name = "第二止盈 T2" if outcome == "HIT_TARGET_2" else "第一止盈 T1"
        summary = (
            f"第 +{entry_offset} 根进入入场带（参考价 {entry_price:.2f}），"
            f"第 +{outcome_offset} 根（{outcome_label}）先触达{tgt_name}（成交参考 {exit_fill_price:.2f}，"
            f"扣费净收益 {net_return_pct:+.2f}%），期间最大浮盈 +{mfe_pct:.2f}%。"
        )
    elif outcome == "HIT_STOP_LOSS":
        final_status = outcome
        amb_note = "（同 K 线双触先后不明，按保守止损优先记账）" if ambiguous_bar else ""
        gap_note = "（跳空开盘价成交）" if gap_fill else ""
        summary = (
            f"第 +{entry_offset} 根进入入场带（{entry_price:.2f}），"
            f"第 +{outcome_offset} 根（{outcome_label}）触发止损{gap_note}{amb_note}"
            f"（成交参考 {exit_fill_price:.2f}，扣费净收益 {net_return_pct:+.2f}%）。"
        )
    else:
        final_status = "OPEN_AT_END"
        summary = (
            f"第 +{entry_offset} 根进入入场带（{entry_price:.2f}），"
            f"截至最新 K 线尚未触及止盈或止损（扣费浮盈 {net_return_pct:+.2f}%，"
            f"最大浮盈 +{mfe_pct:.2f}% / 最大回撤 {mae_pct:.2f}%）。"
        )

    return {
        "has_future": True,
        "future_bars_count": len(future_bars),
        "status": final_status,
        "entry_triggered": entered,
        "entry_bar_offset": entry_offset if entered else None,
        "entry_fill_price": round(entry_price, 4) if entered and entry_price is not None else None,
        "exit_fill_price": round(exit_fill_price, 4) if exit_fill_price is not None else None,
        "outcome_bar_offset": outcome_offset,
        "outcome_label": outcome_label,
        "factual_order": factual_order,
        "factual_order_zh": factual_order_zh,
        "ambiguous_bar": ambiguous_bar,
        "gap_fill": gap_fill,
        "resolution_rule": resolution_rule,
        "lower_tf_evidence_valid": lower_tf_evidence_valid,
        "lower_tf_reject_reason": lower_tf_reject_reason,
        "gross_return_pct": gross_return_pct,
        "round_trip_cost_pct": round_trip_cost_pct,
        "net_return_pct": net_return_pct,
        "cost_model": "backtest.execution_model",
        "mfe_pct": round(mfe_pct, 2),
        "mae_pct": round(mae_pct, 2),
        "forward_return_pct": forward_ret_pct,
        "summary": summary,
    }
