"""Production Multi-Dimensional Quantitative Analysis & Direct Shadow-Deployment Engine (V6.1).

**评级口径说明（2026-12 统一）**：本模块的 6 维 `composite_score` 是"研究视图"，不是平台评级。
平台的唯一评级入口是 `GET /api/scoring/evaluate/{symbol}`（`scoring.fusion.ScoreFusionEngine`：
投资价值 / 交易时机 / 风险三维 + 风险惩罚）。两者公式不同，禁止互相替代或混用：
- 评级（对用户说"这票好不好"）→ `scoring.fusion`；
- 研究（解释"为什么、看哪几根 K 线"）→ 本模块。
响应里已带 `score_kind="research_only"` / `canonical_score_api` / `deprecated_for_rating=true`，
供前端与审计区分。

Clean-room synthesis inspired by the best practical workflows of OpenByteInc/QuantDinger
(Apache-2.0) and henrylin99/quantitative_analysis (100% clean-room):
1. Computes a transparent, strictly causal 6-Dimension Quant Scorecard (0..100) for any
   US / CN / HK / CRYPTO symbol without requiring admin login or precomputed offline snapshots:
   - Trend Structure (MA20/MA50/MA200 alignment + ADX-14)
   - Momentum & Overheat Guard (5D/20D/60D momentum + RSI-14 zone)
   - Volume & Money Flow Resonance (5/20 volume ratio + CMF-20 + MACD histogram)
   - Volatility & Drawdown Risk Control (20D annualized vol + 60D drawdown + ATR%)
   - 36-Pattern K-Line & 6-Signal Matrix Resonance (exact latest & 5-bar triggers)
   - Real 2-Year Historical NEXT_OPEN Signal Win-Rate & Expectancy Backtest (5D / 10D / 20D)
2. Produces an ATR-calibrated plain-Chinese observation plan (entry band, stop/invalidation,
   T1/T2 reference targets, risk-reward ratio, bullish evidence, and risk warnings).
3. Directly bridges quantitative analysis INTO production generation (`launch_quant_strategy_to_shadow`):
   1 click turns the symbol's winning quantitative archetype & market pool into an AST-verified
   Strategy DSL, freezes an immutable version, and deploys it into the zero-real-money
   Autonomous Shadow Virtual-Paper Fleet (`VIRTUAL_PAPER`) with Resend opportunity alerts.
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd

from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from engine.ai_strategy_copilot import (
    deploy_copilot_draft_to_shadow,
    synthesize_strategy_from_prompt,
)
from engine.indicators_builtin import extract_causal_feature_panel
from engine.signals.pattern_matrix import PATTERN_META_BY_KEY, compute_pattern_matrix
from engine.signals.signal_backtester import (
    _bars_to_df,
    _evaluate_events_on_df,
    summarize_signal_events,
)
from engine.signals.signal_registry import (
    SIGNAL_CATALOG,
    evaluate_signal_series,
)
from engine.universe_resolver import resolve_universe
from services.sample_policy import MIN_WIN_RATE_SAMPLES

logger = logging.getLogger(__name__)


def _sf(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _infer_market_universe_and_theme(symbol: str, market_code: str) -> Tuple[str, str, str]:
    sym = symbol.upper()
    semi_syms = {"NVDA", "AVGO", "AMD", "TSM", "ASML", "MU", "MRVL", "ARM", "KLAC", "LRCX", "AMAT", "QCOM"}
    ai_syms = {"MSFT", "GOOGL", "META", "AMZN", "ORCL", "PLTR", "SMCI", "VRT", "ANET", "CRM"}
    if sym in semi_syms:
        return "theme:semiconductor", "半导体与晶圆设备池", "QQQ"
    if sym in ai_syms:
        return "theme:ai_infra", "AI 算力基础设施池", "QQQ"
    m = market_code.upper()
    if m == "CN" or sym.endswith((".SH", ".SZ", ".BJ", ".SS")):
        return "pool:CN", "A 股核心池", "510300.SH"
    if m == "HK" or sym.endswith(".HK"):
        return "pool:HK", "港股重点池", "2800.HK"
    if m == "CRYPTO" or "-USDT" in sym or "-USD" in sym:
        return "pool:CRYPTO", "加密现货池", "BTC-USDT"
    return "pool:US", "美股核心池", "QQQ"


def _analyze_bars_dataframe(
    symbol: str,
    market_code: str,
    df: pd.DataFrame,
    *,
    include_signal_backtest: bool = True,
) -> Dict[str, Any]:
    """Strictly causal 6-dimension quantitative analysis on a validated OHLCV DataFrame."""
    panel = extract_causal_feature_panel(df)
    if panel.empty or len(df) < 25:
        return {
            "available": False,
            "symbol": symbol,
            "market": market_code,
            "reason_zh": f"历史有效日线不足（{len(df)} 根 < 25 根），暂无法输出量化体检报告。",
        }

    last = panel.iloc[-1]
    last_date = str(df["date"].iloc[-1])[:10]
    close = _sf(last.get("close"), 4) or 0.0
    sma20 = _sf(last.get("sma_20"), 4)
    sma50 = _sf(last.get("sma_50"), 4)
    sma200 = _sf(last.get("sma_200"), 4)
    ret_1d = _sf(last.get("ret_1d"), 4)
    ret_5d = _sf(last.get("ret_5d"), 4)
    ret_20d = _sf(last.get("ret_20d"), 4)
    ret_60d = _sf(last.get("ret_60d"), 4)
    rsi14 = _sf(last.get("rsi_14"), 2)
    adx14 = _sf(last.get("adx_14"), 2)
    atr14 = _sf(last.get("atr_14"), 4)
    atr_pct = _sf(last.get("atr_pct"), 4)
    cmf20 = _sf(last.get("cmf_20"), 4)
    vr_5_20 = _sf(last.get("volume_ratio_5_20"), 2)
    vol_20d = _sf(last.get("volatility_20d"), 4)
    dd_60d = _sf(last.get("drawdown_60d"), 4)
    macd_hist = _sf(last.get("macd_hist"), 4)
    bb_pct_b = _sf(last.get("bb_pct_b"), 3)

    # 1. Trend Structure Score (0..100)
    trend_score = 45.0
    if sma20 and close > sma20:
        trend_score += 14.0
    elif sma20:
        trend_score -= 10.0
    if sma50 and close > sma50:
        trend_score += 14.0
    elif sma50:
        trend_score -= 12.0
    if sma200 and close > sma200:
        trend_score += 12.0
    elif sma200:
        trend_score -= 8.0
    if sma20 and sma50 and sma20 > sma50:
        trend_score += 8.0
    if adx14 is not None and adx14 >= 22:
        trend_score += 7.0 if (sma20 and close > sma20) else -6.0
    trend_score = round(_clamp(trend_score, 5.0, 98.0), 1)

    # 2. Momentum & Overheat Guard Score (0..100)
    mom_score = 50.0
    if ret_20d is not None:
        mom_score += _clamp(ret_20d * 140.0, -24.0, 24.0)
    if ret_60d is not None:
        mom_score += _clamp(ret_60d * 60.0, -16.0, 18.0)
    if rsi14 is not None:
        if 45.0 <= rsi14 <= 68.0:
            mom_score += 10.0  # Healthy bullish momentum without chase overheat
        elif rsi14 > 78.0:
            mom_score -= 14.0  # Overheated chase penalty
        elif rsi14 < 30.0:
            mom_score += 4.0  # Oversold rebound setup watch
    mom_score = round(_clamp(mom_score, 5.0, 98.0), 1)

    # 3. Volume & Money Flow Score (0..100)
    flow_score = 50.0
    if cmf20 is not None:
        flow_score += _clamp(cmf20 * 140.0, -26.0, 28.0)
    if vr_5_20 is not None:
        if vr_5_20 >= 1.15 and (ret_5d or 0.0) >= 0:
            flow_score += 14.0
        elif vr_5_20 >= 1.25 and (ret_5d or 0.0) < -0.02:
            flow_score -= 16.0  # High-volume distribution
        elif vr_5_20 <= 0.85 and (sma50 and close > sma50):
            flow_score += 6.0  # Quiet volume contraction in uptrend
    if macd_hist is not None:
        flow_score += 7.0 if macd_hist > 0 else -6.0
    flow_score = round(_clamp(flow_score, 5.0, 98.0), 1)

    # 4. Volatility & Drawdown Risk-Control Score (0..100; higher = calmer/safer)
    risk_score = 72.0
    if vol_20d is not None:
        if vol_20d > 0.60:
            risk_score -= 28.0
        elif vol_20d > 0.42:
            risk_score -= 14.0
        elif vol_20d < 0.25:
            risk_score += 14.0
    if dd_60d is not None:
        if dd_60d > 0.22:
            risk_score -= 24.0
        elif dd_60d > 0.12:
            risk_score -= 10.0
        elif dd_60d < 0.06:
            risk_score += 10.0
    risk_score = round(_clamp(risk_score, 8.0, 96.0), 1)

    # 5. 36-Pattern K-Line & Structure Matrix (latest bar & last 5 bars)
    pat_df = compute_pattern_matrix(df)
    active_patterns: List[Dict[str, Any]] = []
    bull_pat_cnt = 0
    bear_pat_cnt = 0
    if not pat_df.empty:
        tail5 = pat_df.tail(5)
        latest_row = pat_df.iloc[-1]
        for key, meta in PATTERN_META_BY_KEY.items():
            if key not in pat_df.columns:
                continue
            hit_today = bool(latest_row.get(key, False))
            hit_5d = bool(tail5[key].any())
            if hit_today or hit_5d:
                bias = meta["bias"]
                if bias == "BULL":
                    bull_pat_cnt += 2 if hit_today else 1
                elif bias == "BEAR":
                    bear_pat_cnt += 2 if hit_today else 1
                active_patterns.append(
                    {
                        "key": key,
                        "label_zh": meta["label_zh"],
                        "group_label_zh": meta["group_label_zh"],
                        "bias": bias,
                        "hit_today": hit_today,
                        "desc_zh": meta["desc_zh"],
                    }
                )
    active_patterns.sort(key=lambda x: (not x["hit_today"], x["bias"] != "BULL", x["key"]))

    # 6. 6 Practical Signals + Real Historical NEXT_OPEN Win-Rate Verification
    signals_report: List[Dict[str, Any]] = []
    bull_sig_recent = 0
    bear_sig_recent = 0
    best_signal_id: Optional[str] = None
    best_signal_score = -1e9

    for sig_id, spec in SIGNAL_CATALOG.items():
        try:
            mask, cfg = evaluate_signal_series(sig_id, df)
            hit_today = bool(mask.iloc[-1]) if len(mask) else False
            hit_5d = bool(mask.tail(5).any()) if len(mask) else False
            if hit_today or hit_5d:
                if spec.direction == "BUY":
                    bull_sig_recent += 2 if hit_today else 1
                else:
                    bear_sig_recent += 2 if hit_today else 1

            hist_5d_win: Optional[float] = None
            hist_5d_avg: Optional[float] = None
            hist_5d_pf: Optional[float] = None
            hist_10d_win: Optional[float] = None
            hist_10d_avg: Optional[float] = None
            hist_10d_pf: Optional[float] = None
            hist_20d_win: Optional[float] = None
            hist_20d_avg: Optional[float] = None
            hist_20d_pf: Optional[float] = None
            hist_samples = 0
            hist_5d_samples = 0
            hist_10d_samples = 0
            hist_20d_samples = 0
            hist_verdict_zh = "未计算历史回测"

            if include_signal_backtest:
                events = _evaluate_events_on_df(
                    symbol,
                    df,
                    mask,
                    direction=spec.direction,
                    cooldown_bars=5,
                )
                summ = summarize_signal_events(events, primary_horizon=10)
                hstats = summ.get("horizons") or {}
                s5 = hstats.get("5d") or {}
                s10 = hstats.get("10d") or {}
                s20 = hstats.get("20d") or {}
                hist_samples = int(summ.get("total_events") or 0)
                hist_5d_samples = max(0, int(s5.get("sample_count") or 0))
                hist_10d_samples = max(0, int(s10.get("sample_count") or 0))
                hist_20d_samples = max(0, int(s20.get("sample_count") or 0))

                # A signal event may have enough 5-bar outcomes but too few 10/20-bar
                # outcomes near the end of the history. Never substitute total_events
                # for a horizon's actual settled sample count.
                hist_5d_win = (
                    _sf(s5.get("win_rate_pct"), 1)
                    if hist_5d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_5d_avg = _sf(s5.get("avg_return_pct"), 2)
                hist_5d_pf = (
                    _sf(s5.get("profit_factor"), 2)
                    if hist_5d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_10d_win = (
                    _sf(s10.get("win_rate_pct"), 1)
                    if hist_10d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_10d_avg = _sf(s10.get("avg_return_pct"), 2)
                hist_10d_pf = (
                    _sf(s10.get("profit_factor"), 2)
                    if hist_10d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_20d_win = (
                    _sf(s20.get("win_rate_pct"), 1)
                    if hist_20d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_20d_avg = _sf(s20.get("avg_return_pct"), 2)
                hist_20d_pf = (
                    _sf(s20.get("profit_factor"), 2)
                    if hist_20d_samples >= MIN_WIN_RATE_SAMPLES
                    else None
                )
                hist_verdict_zh = str(summ.get("verdict_plain_zh") or "样本统计完成")

                if (
                    spec.direction == "BUY"
                    and hist_10d_samples >= MIN_WIN_RATE_SAMPLES
                    and hist_10d_win is not None
                    and hist_10d_avg is not None
                ):
                    score_rank = (hist_10d_win or 50.0) + hist_10d_avg * 4.0 + (15.0 if hit_5d else 0.0)
                    if score_rank > best_signal_score:
                        best_signal_score = score_rank
                        best_signal_id = sig_id

            signals_report.append(
                {
                    "signal_id": sig_id,
                    "name_zh": spec.name_zh,
                    "direction": spec.direction,
                    "category_zh": spec.category_zh,
                    "hit_today": hit_today,
                    "hit_last_5d": hit_5d,
                    "rule_plain_zh": cfg["rule_plain_zh"],
                    "historical_samples": hist_samples,
                    "sample_count_5d": hist_5d_samples,
                    "sample_count_10d": hist_10d_samples,
                    "sample_count_20d": hist_20d_samples,
                    "win_rate_5d_pct": hist_5d_win,
                    "avg_ret_5d_pct": hist_5d_avg,
                    "profit_factor_5d": hist_5d_pf,
                    "win_rate_10d_pct": hist_10d_win,
                    "avg_ret_10d_pct": hist_10d_avg,
                    "profit_factor_10d": hist_10d_pf,
                    "win_rate_20d_pct": hist_20d_win,
                    "avg_ret_20d_pct": hist_20d_avg,
                    "profit_factor_20d": hist_20d_pf,
                    "historical_verdict_zh": hist_verdict_zh,
                }
            )
        except Exception as exc:
            logger.debug("Quant signal %s skipped for %s: %s", sig_id, symbol, exc)

    signals_report.sort(
        key=lambda x: (
            not x["hit_today"],
            not x["hit_last_5d"],
            -(x["win_rate_10d_pct"] or 0.0),
        )
    )

    # Signal & Pattern Resonance Score (0..100)
    resonance_score = round(
        _clamp(50.0 + bull_sig_recent * 12.0 + bull_pat_cnt * 6.0 - bear_sig_recent * 14.0 - bear_pat_cnt * 7.0, 10.0, 96.0),
        1,
    )

    composite_score = round(
        _clamp(
            0.28 * trend_score
            + 0.22 * mom_score
            + 0.20 * flow_score
            + 0.15 * risk_score
            + 0.15 * resonance_score,
            5.0,
            98.0,
        ),
        1,
    )

    if composite_score >= 68.0 and trend_score >= 58.0 and bear_sig_recent == 0:
        action_verdict = "STRONG_FOCUS"
        action_verdict_label_zh = "多维量化偏强 · 适合纳入趋势/影子跟踪"
        regime_label_zh = "多头主升/强势共振"
    elif composite_score >= 56.0 and (sma50 and close > sma50):
        action_verdict = "PULLBACK_WATCH"
        action_verdict_label_zh = "趋势向上 · 回踩低吸观察"
        regime_label_zh = "中期多头回踩蓄势"
    elif composite_score <= 42.0 or bear_sig_recent > 0:
        action_verdict = "RISK_DEFENSE"
        action_verdict_label_zh = "结构偏弱/出现防守预警 · 谨慎控制仓位"
        regime_label_zh = "弱势防守/高位分歧"
    else:
        action_verdict = "NEUTRAL_WAIT"
        action_verdict_label_zh = "多空均衡震荡 · 等待放量突破方向"
        regime_label_zh = "区间震荡整理"

    # ATR-calibrated observation plan (strictly reference, never promises profit)
    eff_atr = atr14 if (atr14 and atr14 > 0) else max(close * 0.025, 0.01)
    entry_low = round(max(0.01, close - 0.5 * eff_atr), 4)
    entry_high = round(close + 0.25 * eff_atr, 4)
    raw_stop = close - 1.5 * eff_atr
    if sma50 and sma50 < close and (close - sma50) <= 2.4 * eff_atr:
        raw_stop = min(raw_stop, sma50 * 0.985)
    stop_loss = round(max(0.01, raw_stop), 4)
    target_1 = round(close + 1.8 * eff_atr, 4)
    target_2 = round(close + 3.0 * eff_atr, 4)
    risk_unit = max(close - stop_loss, 1e-6)
    rr_ratio = round((target_1 - close) / risk_unit, 2)

    # Plain-Chinese evidence bullets
    bullish_points: List[str] = []
    caution_points: List[str] = []
    if sma20 and sma50 and close > sma20 and sma20 > sma50:
        bullish_points.append(f"均线呈多头排列（收盘 {close:.2f} > MA20 {sma20:.2f} > MA50 {sma50:.2f}）。")
    elif sma50 and close < sma50:
        caution_points.append(f"收盘价低于 50 日均线（{sma50:.2f}），中期趋势尚未转强。")
    if cmf20 is not None and cmf20 > 0.03:
        bullish_points.append(f"20 日 Chaikin 资金流为正（CMF {cmf20:+.2f}），筹码承接偏主动。")
    elif cmf20 is not None and cmf20 < -0.05:
        caution_points.append(f"20 日资金流偏弱（CMF {cmf20:+.2f}），资金暂呈净流出。")
    if rsi14 is not None and rsi14 > 74:
        caution_points.append(f"RSI-14 已达 {rsi14:.1f}（短线偏热），追高盈亏比变差，宜等回踩。")
    elif rsi14 is not None and 42 <= rsi14 <= 66:
        bullish_points.append(f"RSI-14 位于 {rsi14:.1f} 温和强势区，未出现极端超买过热。")
    if vol_20d is not None and vol_20d > 0.50:
        caution_points.append(f"20 日年化波动率偏高（{vol_20d * 100:.1f}%），需适当缩小单笔仓位。")
    if active_patterns:
        top_p = "、".join(p["label_zh"] for p in active_patterns[:3])
        if any(p["bias"] == "BULL" for p in active_patterns[:3]):
            bullish_points.append(f"近期 K 线结构触发：{top_p}。")
        else:
            caution_points.append(f"近期 K 线结构提示注意：{top_p}。")
    if not bullish_points:
        bullish_points.append("当前量价指标整体中性，等待站稳关键均线或放量突破。")
    if not caution_points:
        caution_points.append("任何技术与量化指标在突发财报或黑天鹅事件下都可能失效，请严守止损红线。")

    # Direct Production Generation Blueprint (bridges Quant Analysis -> Copilot DSL -> Shadow Fleet!)
    univ_ref, univ_label, bench = _infer_market_universe_and_theme(symbol, market_code)
    if best_signal_id in ("breakout_volume", "momentum_resonance") or (
        action_verdict == "STRONG_FOCUS" and (vr_5_20 or 1.0) >= 1.05
    ):
        arch_hint = "捕捉站上 20 日均线且放量走强、资金净流入的主升浪强势股，按综合得分加权"
        max_dd_hint = 16
    elif action_verdict == "RISK_DEFENSE" or (vol_20d is not None and vol_20d > 0.45):
        arch_hint = "要求趋势向上、波动率低、拒绝高位过热的稳健防守低波标的，按低波风险平价配置"
        max_dd_hint = 12
    else:
        arch_hint = "只买站稳 50 日均线、回调不追高（RSI 不过热）且资金流为正的强势龙头，按低波风险平价配置"
        max_dd_hint = 15

    top_n_hint = 3 if univ_ref == "pool:CRYPTO" else (4 if univ_ref.startswith("theme:") else 5)
    copilot_prompt = (
        f"围绕 {symbol} 所属的{univ_label}构建实战量化策略：{arch_hint}，"
        f"每周调仓精选前 {top_n_hint} 只，最大回撤超 {max_dd_hint}% 自动暂停。"
    )

    dimensions = [
        {
            "key": "trend",
            "label_zh": "趋势结构",
            "score": trend_score,
            "summary_zh": f"MA20 {sma20:.2f} / MA50 {sma50:.2f} · ADX {adx14:.1f}"
            if (sma20 and sma50 and adx14 is not None)
            else "基于多周期均线与趋势强度评估",
        },
        {
            "key": "momentum",
            "label_zh": "动量与过热控制",
            "score": mom_score,
            "summary_zh": f"20日 {(ret_20d or 0) * 100:+.1f}% · RSI {rsi14:.1f}" if rsi14 is not None else "动量中性",
        },
        {
            "key": "money_flow",
            "label_zh": "量价资金共振",
            "score": flow_score,
            "summary_zh": f"量比 {vr_5_20:.2f}x · CMF {(cmf20 or 0):+.2f}" if vr_5_20 is not None else "量能平稳",
        },
        {
            "key": "risk_control",
            "label_zh": "波动与回撤风控",
            "score": risk_score,
            "summary_zh": f"年化波动 {(vol_20d or 0) * 100:.1f}% · 60日回撤 -{(dd_60d or 0) * 100:.1f}%",
        },
        {
            "key": "signal_resonance",
            "label_zh": "形态与实战信号",
            "score": resonance_score,
            "summary_zh": f"近5日命中 {len(active_patterns)} 个形态 · {sum(1 for s in signals_report if s['hit_last_5d'])} 个实战信号",
        },
    ]

    return {
        "available": True,
        "symbol": symbol,
        "market": market_code,
        "as_of_date": last_date,
        "bars_count": len(df),
        "last_close": close,
        "composite_score": composite_score,
        # 3D 与 6D 曾是两个互不相干的"总分"。这里显式声明本分数不是评级：
        "score_kind": "research_only",
        "deprecated_for_rating": True,
        "canonical_score_api": "/api/scoring/evaluate/{symbol}",
        "score_convention": (
            "composite = 0.28*trend + 0.22*momentum + 0.20*flow + 0.15*risk + 0.15*resonance（研究视图）；"
            "评级请用 /api/scoring/evaluate（3D 融合：投资 / 时机 / 风险 + 风险惩罚）"
        ),
        "regime_label_zh": regime_label_zh,
        "action_verdict": action_verdict,
        "action_verdict_label_zh": action_verdict_label_zh,
        "dimensions": dimensions,
        "dimension_inputs_missing": [
            name
            for name, value in (
                ("rsi_14", rsi14),
                ("adx_14", adx14),
                ("atr_14", atr14),
                ("cmf_20", cmf20),
                ("volume_ratio_5_20", vr_5_20),
                ("volatility_20d", vol_20d),
                ("drawdown_60d", dd_60d),
                ("sma_200", sma200),
            )
            if value is None
        ],
        "indicators": {
            "close": close,
            "sma_20": sma20,
            "sma_50": sma50,
            "sma_200": sma200,
            "ret_1d_pct": round(ret_1d * 100.0, 2) if ret_1d is not None else None,
            "ret_5d_pct": round(ret_5d * 100.0, 2) if ret_5d is not None else None,
            "ret_20d_pct": round(ret_20d * 100.0, 2) if ret_20d is not None else None,
            "ret_60d_pct": round(ret_60d * 100.0, 2) if ret_60d is not None else None,
            "rsi_14": rsi14,
            "adx_14": adx14,
            "atr_14": atr14,
            "atr_pct_14": round(atr_pct * 100.0, 2) if atr_pct is not None else None,
            "cmf_20": cmf20,
            "volume_ratio_5_20": vr_5_20,
            "annualized_vol_pct": round(vol_20d * 100.0, 1) if vol_20d is not None else None,
            "drawdown_60d_pct": round(dd_60d * 100.0, 1) if dd_60d is not None else None,
            "bb_pct_b": bb_pct_b,
            "macd_hist": macd_hist,
            "indicator_source": "quant_core.indicators (via engine.indicators_builtin.extract_causal_feature_panel)",
            "macd_hist_convention": "hist=dif-dea (x1, canonical); 国内行情软件 2 倍柱仅用于展示",
        },
        "observation_plan": {
            "entry_low": entry_low,
            "entry_high": entry_high,
            "stop_loss_price": stop_loss,
            "target_1_price": target_1,
            "target_2_price": target_2,
            "risk_reward_ratio": rr_ratio,
            "atr_basis": "atr_14(quant_core)" if (atr14 and atr14 > 0) else "fallback_2.5pct_of_price（ATR 不可用）",
            "plan_note_zh": (
                f"基于 14 日真实波幅 ATR（{eff_atr:.2f}）自动标定：回踩关注带 {entry_low:.2f}–{entry_high:.2f}，"
                f"防守失效参考 {stop_loss:.2f}，第一目标 {target_1:.2f}（盈亏比 {rr_ratio:.2f}:1）。仅供量化观察与回测参考。"
            ),
        },
        "bullish_points_zh": bullish_points,
        "caution_points_zh": caution_points,
        "active_patterns": active_patterns[:10],
        "signals_backtest": signals_report,
        "strategy_blueprint": {
            "universe_ref": univ_ref,
            "universe_label_zh": univ_label,
            "benchmark_symbol": bench,
            "max_allowed_dd_pct": max_dd_hint,
            "recommended_signal_id": best_signal_id,
            "copilot_prompt_zh": copilot_prompt,
            "name_zh": f"{symbol} 同线·{univ_label.replace('池', '')}量化实战（影子盘）",
        },
        "honesty_note_zh": "量化分析与历史信号胜率严格基于已闭合日线与次日开盘价（NEXT_OPEN）扣费测算，历史表现不代表未来收益，点击投入自动影子盘仅运行虚拟资金。",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def analyze_symbol_quant(
    symbol: str,
    *,
    period: str = "2y",
    bars_override: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run full 6-dimension quantitative analysis + 2Y signal win-rate backtest for a single symbol."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market_code = str(ident.get("market") or "US").upper()
    if market_code == "US_EQUITY":
        market_code = "US"
    elif market_code == "HK_EQUITY":
        market_code = "HK"
    elif market_code == "CN_EQUITY":
        market_code = "CN"

    raw_bars = (
        list(bars_override)
        if bars_override is not None
        else (gateway.get_historical_bars(canonical, period=period, interval="1d", closed_only=True) or [])
    )
    df = _bars_to_df(raw_bars)
    return _analyze_bars_dataframe(canonical, market_code, df, include_signal_backtest=True)


def scan_quant_analysis_radar(
    *,
    universe_ref: str = "pool:US",
    max_symbols: int = 12,
    period: str = "1y",
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Scan a market or theme pool with the 6-dimension quant engine (fast, zero-admin, cold-deploy ready)."""
    cap = max(3, min(int(max_symbols or 12), 24))
    if bars_by_symbol_override is not None:
        bars_map = {str(k).upper(): list(v) for k, v in bars_by_symbol_override.items() if v}
        norm_ref = universe_ref
        label_zh = f"自定义池 ({len(bars_map)} 只)"
    else:
        symbols, norm_ref, label_zh, _ = resolve_universe(universe_ref=universe_ref, max_symbols=cap)
        bars_map = {}

        def _fetch_one(sym: str) -> Tuple[str, List[Dict[str, Any]]]:
            try:
                b = gateway.get_historical_bars(sym, period=period, interval="1d", closed_only=True) or []
                return sym, b
            except Exception:
                return sym, []

        if symbols:
            with ThreadPoolExecutor(max_workers=min(8, len(symbols))) as pool:
                futs = [pool.submit(_fetch_one, s) for s in symbols]
                for fut in as_completed(futs):
                    sym_k, b_list = fut.result()
                    if b_list:
                        bars_map[sym_k] = b_list

    items: List[Dict[str, Any]] = []
    for sym, b_list in bars_map.items():
        try:
            ident = resolve_symbol_identity(sym)
            m_code = str(ident.get("market") or "US").upper()
            if m_code.startswith("US"):
                m_code = "US"
            elif m_code.startswith("HK"):
                m_code = "HK"
            elif m_code.startswith("CN"):
                m_code = "CN"
            df = _bars_to_df(b_list)
            res = _analyze_bars_dataframe(ident["canonical"], m_code, df, include_signal_backtest=False)
            if not res.get("available"):
                continue
            ind_m = res["indicators"]
            plan = res["observation_plan"]
            items.append(
                {
                    "symbol": res["symbol"],
                    "market": res["market"],
                    "as_of_date": res["as_of_date"],
                    "last_close": res["last_close"],
                    "composite_score": res["composite_score"],
                    "regime_label_zh": res["regime_label_zh"],
                    "action_verdict": res["action_verdict"],
                    "action_verdict_label_zh": res["action_verdict_label_zh"],
                    "ret_5d_pct": ind_m.get("ret_5d_pct"),
                    "ret_20d_pct": ind_m.get("ret_20d_pct"),
                    "rsi_14": ind_m.get("rsi_14"),
                    "volume_ratio_5_20": ind_m.get("volume_ratio_5_20"),
                    "active_signals_zh": [s["name_zh"] for s in res["signals_backtest"] if s["hit_last_5d"]][:3],
                    "active_patterns_zh": [p["label_zh"] for p in res["active_patterns"] if p["bias"] == "BULL"][:3],
                    "stop_loss_price": plan["stop_loss_price"],
                    "target_1_price": plan["target_1_price"],
                    "risk_reward_ratio": plan["risk_reward_ratio"],
                }
            )
        except Exception as exc:
            logger.debug("Quant radar item skipped for %s: %s", sym, exc)

    items.sort(key=lambda x: (x["composite_score"], x.get("ret_20d_pct") or -999.0), reverse=True)
    strong_cnt = sum(1 for i in items if i["action_verdict"] == "STRONG_FOCUS")
    sig_cnt = sum(1 for i in items if i["active_signals_zh"])
    top_str = " / ".join(f"{i['symbol']}({i['composite_score']:.0f}分)" for i in items[:3]) if items else "暂无可用行情"
    headline = (
        f"已完成「{label_zh}」{len(items)} 只标的六维量化体检：{strong_cnt} 只多维偏强、{sig_cnt} 只近 5 日触发实战信号；"
        f"领跑标的：{top_str}。点击任意标的查看 2 年信号实证胜率，或一键生成策略投入自动影子虚拟盘。"
    )
    return {
        "available": len(items) > 0,
        "universe_ref": norm_ref,
        "universe_label_zh": label_zh,
        "scanned_count": len(items),
        "strong_focus_count": strong_cnt,
        "signals_triggered_count": sig_cnt,
        "headline_plain_zh": headline,
        "items": items,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def launch_quant_strategy_to_shadow(
    symbol: str,
    *,
    payload: Optional[Mapping[str, Any]] = None,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Turn a symbol's quantitative analysis directly into an AST-verified shadow virtual-paper deployment."""
    body = dict(payload or {})
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]

    # Build quant blueprint if caller didn't pass an explicit prompt
    prompt = str(body.get("prompt") or "").strip()
    universe_ref = str(body.get("universe_ref") or "").strip() or None
    custom_name = str(body.get("name_zh") or "").strip() or None
    max_dd_override = body.get("max_allowed_dd_pct")

    if not prompt:
        sym_bars = bars_by_symbol_override.get(canonical) if bars_by_symbol_override else None
        qa = analyze_symbol_quant(canonical, period="1y", bars_override=sym_bars)
        bp = qa.get("strategy_blueprint") or {}
        prompt = str(
            bp.get("copilot_prompt_zh")
            or f"围绕 {canonical} 所属市场构建站稳 50 日均线的稳健强势策略，每周选 5 只，最大回撤 15%"
        )
        universe_ref = universe_ref or bp.get("universe_ref")
        custom_name = custom_name or bp.get("name_zh")
        if max_dd_override is None:
            max_dd_override = bp.get("max_allowed_dd_pct")

    draft = synthesize_strategy_from_prompt(
        prompt=prompt,
        universe_ref=universe_ref,
        use_llm=bool(body.get("use_llm", False)),
        verify_now=bool(body.get("verify_now", True)),
        period=str(body.get("period") or "1y"),
        initial_capital=float(body.get("initial_capital") or 100000.0),
        bars_by_symbol_override=bars_by_symbol_override,
    )

    deployed = deploy_copilot_draft_to_shadow(
        {
            "source_code": draft["source_code"],
            "name_zh": custom_name or draft["name_zh"],
            "universe_ref": draft["universe_ref"],
            "benchmark_symbol": draft["benchmark_symbol"],
            "initial_capital": float(body.get("initial_capital") or 100000.0),
            "max_allowed_dd_pct": float(max_dd_override or draft["max_allowed_dd_pct"] or 15.0),
            "verdict": (draft.get("readiness") or {}).get("verdict") or "WARN",
            "verdict_summary_zh": (draft.get("readiness") or {}).get("summary_zh"),
            "metrics_full": (draft.get("backtest") or {}).get("metrics"),
            "prompt": prompt,
            "run_initial_step": bool(body.get("run_initial_step", True)),
            "lookback_bars": max(1, min(int(body.get("lookback_bars") or 10), 25)),
        },
        bars_by_symbol_override=bars_by_symbol_override,
    )
    return {
        "ok": True,
        "symbol": canonical,
        "draft": draft,
        "version_id": deployed["version_id"],
        "version_tag": deployed["version_tag"],
        "deployment": deployed["deployment"],
        "initial_step": deployed.get("initial_step"),
        "summary_plain_zh": (
            f"已将「{canonical}」量化分析结论直接落地为自动影子盘策略「{deployed['deployment']['name_zh']} ({deployed['version_tag']})」"
            "并开始零真金跟踪，出现新买卖机会将优先通过 Resend 提醒！"
        ),
    }
