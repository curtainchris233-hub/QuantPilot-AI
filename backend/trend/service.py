"""High-level Trend Analysis & Anti-Lookahead Replay Orchestration Service."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from data_gateway.closed_bars import select_closed_bars
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity
from trend.chanlun import analyze_chanlun, resolve_chanlun_config
from trend.planner import (
    INTERVAL_NAME,
    classify_timeframe_stage,
    evaluate_replay_outcome,
    generate_structural_plan,
    synthesize_multi_timeframe,
)

logger = logging.getLogger(__name__)

SUPPORTED_TREND_INTERVALS = ("1mo", "1wk", "1d", "4h", "60m")


class TrendDataUnavailableError(RuntimeError):
    """Raised when no valid historical K-line series is available for trend analysis."""


class TrendIntervalUnavailableError(TrendDataUnavailableError):
    """Raised when a requested intraday interval (1h/60m/4h) has no real closed bars."""

    def __init__(self, symbol: str, requested_interval: str, reason_zh: str):
        self.symbol = symbol
        self.requested_interval = requested_interval
        self.reason_zh = reason_zh
        super().__init__(reason_zh)


def _slice_bars_up_to_date(bars: List[Dict[str, Any]], cutoff_date_prefix: str) -> List[Dict[str, Any]]:
    """Filter daily/weekly/monthly bars to `date <= cutoff_date_prefix` to prevent cross-TF lookahead."""
    if not cutoff_date_prefix or len(cutoff_date_prefix) < 10:
        return bars
    day_str = cutoff_date_prefix[:10]
    return [b for b in bars if str(b.get("label") or b.get("date") or "")[:10] <= day_str]


def build_multi_timeframe_resonance(
    canonical: str,
    market: str,
    cutoff_date_str: Optional[str] = None,
    precomputed: Optional[Dict[str, Dict[str, Any]]] = None,
    force_refresh: bool = False,
    preset: str = "practical",
    ma_trend_filter: bool = False,
) -> Dict[str, Any]:
    """Evaluate 3-level resonance (`1wk + 1d + 60m`, with honest fallback to `1mo + 1wk + 1d`)."""
    pre = precomputed or {}
    degraded_note: Optional[str] = None
    cfg = resolve_chanlun_config(preset, ma_trend_filter=ma_trend_filter)

    def _get_tf_chanlun(iv: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
        if iv in pre:
            return pre[iv]["chanlun"], pre[iv]["prov"]
        bars, prov = gateway.get_trend_bars(canonical, interval=iv, force_refresh=force_refresh)
        if cutoff_date_str and iv in ("1d", "1wk", "1mo"):
            bars = _slice_bars_up_to_date(bars, cutoff_date_str)
        if iv in ("1d", "1wk", "1mo"):
            # S2-C: 日/周/月线只用已收盘 K 线；盘中形成中的日线不参与缠论结构。
            bars = select_closed_bars(bars, symbol=canonical, interval=iv)
        return analyze_chanlun(bars, config=cfg), prov

    # In historical replay mode (`cutoff_date_str` set), 60m cannot reliably cover multi-year history,
    # and on A-Shares free 60m is often unavailable -> probe 60m concurrently with 1wk/1d when live.
    use_60m = cutoff_date_str is None
    cl_60m: Optional[Dict[str, Any]] = None
    fetched_map: Dict[str, tuple[Dict[str, Any], Dict[str, Any]]] = {}
    initial_tfs = ["60m", "1wk", "1d"] if use_60m else ["1mo", "1wk", "1d"]
    missing_tfs = [iv for iv in initial_tfs if iv not in pre]
    if len(missing_tfs) > 1:
        with ThreadPoolExecutor(max_workers=len(missing_tfs)) as pool:
            futs = {iv: pool.submit(_get_tf_chanlun, iv) for iv in missing_tfs}
            for iv, fut in futs.items():
                fetched_map[iv] = fut.result()
    else:
        for iv in missing_tfs:
            fetched_map[iv] = _get_tf_chanlun(iv)

    def _resolve_tf(iv: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
        if iv in pre:
            return pre[iv]["chanlun"], pre[iv]["prov"]
        if iv in fetched_map:
            return fetched_map[iv]
        return _get_tf_chanlun(iv)

    if use_60m:
        cl_60m_cand, prov_60m = _resolve_tf("60m")
        if not cl_60m_cand.get("insufficient_data") and len(cl_60m_cand.get("bars") or []) >= 15:
            cl_60m = cl_60m_cand
        else:
            reason = prov_60m.get("unavailable_reason") or "60分钟线样本不足"
            degraded_note = f"{reason}，已自动切换为【月线 + 周线 + 日线】三级波段共振口径。"
    else:
        degraded_note = f"历史回放只使用截至 {cutoff_date_str} 的月线、周线和日线。"

    if cl_60m is not None:
        cl_wk, _ = _resolve_tf("1wk")
        cl_1d, _ = _resolve_tf("1d")
        stages = [
            classify_timeframe_stage("1wk", cl_wk),
            classify_timeframe_stage("1d", cl_1d),
            classify_timeframe_stage("60m", cl_60m),
        ]
    else:
        cl_mo, _ = _resolve_tf("1mo")
        cl_wk, _ = _resolve_tf("1wk")
        cl_1d, _ = _resolve_tf("1d")
        stages = [
            classify_timeframe_stage("1mo", cl_mo),
            classify_timeframe_stage("1wk", cl_wk),
            classify_timeframe_stage("1d", cl_1d),
        ]

    return synthesize_multi_timeframe(stages, degraded_note=degraded_note)


def analyze_symbol_trend(
    symbol: str,
    interval: str = "1d",
    period: Optional[str] = None,
    cutoff_index: Optional[int] = None,
    allow_short: bool = False,
    reveal_outcome: bool = False,
    force_refresh: bool = False,
    preset: str = "practical",
    ma_trend_filter: bool = False,
    cutoff_ts: Optional[str] = None,
) -> Dict[str, Any]:
    """Full Chanlun K-line decomposition, multi-timeframe verdict, structural plan & replay."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = ident["currency"]

    req_iv = (interval or "1d").strip().lower()
    if req_iv == "1h":
        req_iv = "60m"
    elif req_iv == "240m":
        req_iv = "4h"
    elif req_iv == "1w":
        req_iv = "1wk"
    elif req_iv == "1m":
        req_iv = "1mo"
    if req_iv not in SUPPORTED_TREND_INTERVALS:
        raise ValueError(f"Unsupported trend interval {interval!r}; expected one of {SUPPORTED_TREND_INTERVALS}")

    cfg = resolve_chanlun_config(preset, ma_trend_filter=ma_trend_filter)

    use_trend_cache = (
        not force_refresh
        and cutoff_index is None
        and cutoff_ts is None
        and not os.environ.get("PYTEST_CURRENT_TEST")
        and "get_trend_bars" not in getattr(gateway, "__dict__", {})
        and "get_quote" not in getattr(gateway, "__dict__", {})
    )
    trend_cache_key = (
        f"trend:analyze:{canonical}:{req_iv}:{period or 'default'}:"
        f"{cfg.preset}:{int(cfg.ma_trend_filter)}:{int(allow_short)}"
    )
    if use_trend_cache:
        cached_trend = gateway.cache.get(trend_cache_key)
        if isinstance(cached_trend, dict):
            return dict(cached_trend)

    effective_iv = req_iv
    degraded_interval_note: Optional[str] = None
    prefetch_resonance_tfs = (
        cutoff_index is None
        and cutoff_ts is None
        and effective_iv == "1d"
    )
    prefetched_tf_bars: Dict[str, tuple[List[Dict[str, Any]], Dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=4 if prefetch_resonance_tfs else 2) as pool:
        f_quote = pool.submit(gateway.get_quote, canonical, force_refresh=force_refresh)
        f_bars = pool.submit(
            gateway.get_trend_bars,
            canonical,
            interval=effective_iv,
            period=period,
            force_refresh=force_refresh,
        )
        f_extra: Dict[str, Any] = {}
        if prefetch_resonance_tfs:
            f_extra["1wk"] = pool.submit(
                gateway.get_trend_bars,
                canonical,
                interval="1wk",
                force_refresh=force_refresh,
            )
            f_extra["60m"] = pool.submit(
                gateway.get_trend_bars,
                canonical,
                interval="60m",
                force_refresh=force_refresh,
            )
        quote = f_quote.result()
        full_bars, bar_prov = f_bars.result()
        for tf_iv, fut in f_extra.items():
            try:
                prefetched_tf_bars[tf_iv] = fut.result()
            except Exception:
                pass
    name = quote.get("name") or canonical

    # Strict multi-timeframe contract (QPR-002 / A03): NEVER silently substitute 1d bars for 60m/4h.
    if not full_bars and effective_iv in ("60m", "4h"):
        iv_zh = "4小时线" if effective_iv == "4h" else "1小时线"
        reason = bar_prov.get("unavailable_reason") or f"{canonical} 当前无真实可用的{iv_zh}闭合历史数据（绝不以日线冒充）"
        raise TrendIntervalUnavailableError(canonical, req_iv, reason)

    if not full_bars:
        raise TrendDataUnavailableError(f"未取得 {canonical} 的有效历史 K 线，无法执行缠论趋势分析。")

    # Pre-clean full series once so indices are 100% consistent between full & replay slices
    full_chanlun = analyze_chanlun(full_bars, config=cfg)
    clean_full_bars = full_chanlun["bars"]
    total_bars = len(clean_full_bars)
    if total_bars < 5:
        raise TrendDataUnavailableError(f"{canonical} 有效 K 线不足 5 根，无法生成趋势工作台视图。")

    resolved_cutoff_idx = cutoff_index
    if resolved_cutoff_idx is None and cutoff_ts:
        cutoff_clean = str(cutoff_ts).strip()
        matched_indices = [
            idx_b
            for idx_b, cb in enumerate(clean_full_bars)
            if str(cb.get("label") or "") <= cutoff_clean
        ]
        if matched_indices:
            resolved_cutoff_idx = matched_indices[-1]

    is_replay = resolved_cutoff_idx is not None and resolved_cutoff_idx < total_bars - 1
    if resolved_cutoff_idx is not None:
        clamped_cutoff = max(9 if total_bars >= 10 else 0, min(int(resolved_cutoff_idx), total_bars - 1))
    else:
        clamped_cutoff = total_bars - 1

    if is_replay:
        # STRICT ANTI-LOOKAHEAD: pass ONLY `clean_full_bars[:clamped_cutoff + 1]` into Chanlun & Plan!
        visible_slice = clean_full_bars[: clamped_cutoff + 1]
        future_slice = clean_full_bars[clamped_cutoff + 1 :]
        chanlun = analyze_chanlun(visible_slice, config=cfg)
        cutoff_date_str = str(visible_slice[-1]["label"])[:10]
        if effective_iv in ("60m", "4h"):
            # Higher-timeframe bars carry a session date but no closing timestamp; shift 1 day back to avoid lookahead.
            cutoff_date_str = (date.fromisoformat(cutoff_date_str) - timedelta(days=1)).isoformat()
        pre_map = {effective_iv: {"chanlun": chanlun, "prov": bar_prov}}
        resonance = build_multi_timeframe_resonance(
            canonical,
            market,
            cutoff_date_str=cutoff_date_str,
            precomputed=pre_map,
            force_refresh=False,
            preset=cfg.preset,
            ma_trend_filter=cfg.ma_trend_filter,
        )
    else:
        visible_slice = clean_full_bars
        future_slice = []
        chanlun = full_chanlun
        pre_map = {effective_iv: {"chanlun": chanlun, "prov": bar_prov}}
        for tf_iv, (tf_bars, tf_prov) in prefetched_tf_bars.items():
            if tf_iv not in pre_map:
                pre_map[tf_iv] = {
                    "chanlun": analyze_chanlun(tf_bars, config=cfg),
                    "prov": tf_prov,
                }
        resonance = build_multi_timeframe_resonance(
            canonical,
            market,
            cutoff_date_str=None,
            precomputed=pre_map,
            force_refresh=force_refresh,
            preset=cfg.preset,
            ma_trend_filter=cfg.ma_trend_filter,
        )

    primary_stage = classify_timeframe_stage(effective_iv, chanlun)
    plan = generate_structural_plan(
        symbol=canonical,
        currency=currency,
        primary_interval=effective_iv,
        chanlun_data=chanlun,
        stage=primary_stage,
        resonance=resonance,
        allow_short=allow_short,
    )

    replay_outcome = (
        evaluate_replay_outcome(plan, chanlun["bars"][-1], future_slice)
        if (is_replay and reveal_outcome)
        else None
    )
    ghost_future_bars = (
        [
            {
                "idx": b["idx"],
                "time": b["time"],
                "label": b["label"],
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": b["volume"],
            }
            for b in future_slice[:80]
        ]
        if (is_replay and reveal_outcome)
        else []
    )

    last_visible = chanlun["bars"][-1]
    prev_visible = chanlun["bars"][-2] if len(chanlun["bars"]) >= 2 else None
    bar_chg_pct = (
        round(((last_visible["close"] - prev_visible["close"]) / prev_visible["close"]) * 100.0, 2)
        if prev_visible and prev_visible["close"] > 0
        else None
    )
    bookmark_signals = chanlun["signals"] if is_replay and not reveal_outcome else full_chanlun["signals"]
    signal_bookmarks = [
        {
            "bar_idx": s["bar_idx"],
            "time": s["time"],
            "label": s["label"],
            "code": s["code"],
            "name": s["name"],
            "side": s["side"],
            "price": s["price"],
            "quality_score": s.get("quality_score"),
        }
        for s in bookmark_signals
    ]

    result = {
        "symbol": ident["input"],
        "canonical_symbol": canonical,
        "name": name,
        "market": market,
        "currency": currency,
        "market_timezone": ident["timezone"],
        "requested_interval": req_iv,
        "effective_interval": effective_iv,
        "interval_label": INTERVAL_NAME.get(effective_iv, effective_iv),
        "preset": cfg.preset,
        "ma_trend_filter": cfg.ma_trend_filter,
        "degraded_interval_note": degraded_interval_note,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_quality": {
            "quality_status": bar_prov.get("quality_status") or QualityStatus.DELAYED,
            "source": bar_prov.get("source") or "unknown",
            "fetched_at": bar_prov.get("fetched_at"),
        },
        "replay": {
            "is_replay": is_replay,
            "cutoff_index": clamped_cutoff,
            "total_bars": total_bars,
            "cutoff_label": last_visible["label"],
            "cutoff_close": last_visible["close"],
            "cutoff_change_pct": bar_chg_pct,
            "remaining_future_bars": len(future_slice),
            "reveal_outcome": bool(is_replay and reveal_outcome),
            "outcome": replay_outcome,
            "ghost_future_bars": ghost_future_bars,
            "signal_bookmarks": signal_bookmarks,
        },
        "chanlun": {
            "preset": chanlun["preset"],
            "bars": chanlun["bars"],
            "bars_count": chanlun["bars_count"],
            "merged_count": chanlun["merged_count"],
            "insufficient_data": chanlun["insufficient_data"],
            "fractals": chanlun["fractals"],
            "strokes": chanlun["strokes"],
            "segments": chanlun["segments"],
            "zhongshu": chanlun["zhongshu"],
            "divergences": chanlun["divergences"],
            "signals": chanlun["signals"],
            "pending": chanlun["pending"],
            "signal_stats": chanlun.get("signal_stats"),
            "diagnostics": chanlun["diagnostics"],
        },
        "primary_stage": primary_stage,
        "resonance": resonance,
        "plan": plan,
    }
    if use_trend_cache:
        gateway.cache.set(trend_cache_key, result, ttl_seconds=60)
    return result
