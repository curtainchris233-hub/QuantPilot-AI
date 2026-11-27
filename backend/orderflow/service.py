"""High-Level Orderflow Lens Orchestration Service (`v3.6` Track C).

Combines 3-tier delta attribution (`TRUE` / `LTF_PROXY` / `BAR_PROXY`),
session-anchored CVD + classic/absorption divergences, rolling z-score Delta Pulse,
and Active-Leg Net-Delta Price Profile (`POC` / `dPOC`) into a unified payload
strictly respecting zero-lookahead causality and explicit source honesty.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from data_gateway.symbols import resolve_symbol_identity
from orderflow.cvd import AnchorMode, compute_cvd_and_divergences
from orderflow.leg_profile import compute_leg_delta_profile
from orderflow.pulse import compute_delta_pulse
from orderflow.sources import (
    DELTA_SOURCE_META,
    attach_bar_proxy_delta,
    load_orderflow_bars_with_provenance,
)


class OrderflowDataUnavailableError(RuntimeError):
    """Raised when no valid historical K-line series is available for orderflow analysis."""


def compute_orderflow_bundle(
    raw_bars: Sequence[Dict[str, Any]],
    *,
    delta_source: str = "BAR_PROXY",
    provider: str = "offline_ohlcv",
    is_intraday: bool = False,
    anchor: AnchorMode = "session",
    ltf_coverage_pct: float = 0.0,
    degraded_from: Optional[str] = None,
) -> Dict[str, Any]:
    """Pure deterministic offline computation of CVD + Delta Pulse + Leg Delta Profile.

    Accepts any OHLCV slice (optionally pre-enriched with `buy_vol` / `sell_vol`)
    and computes strictly causal orderflow signals with zero future look-ahead.
    """
    bars = attach_bar_proxy_delta(raw_bars)
    tier_key = delta_source if delta_source in DELTA_SOURCE_META else "BAR_PROXY"
    meta = dict(DELTA_SOURCE_META[tier_key])

    if len(bars) < 10:
        return {
            "available": False,
            "bars_count": len(bars),
            "delta_source": meta["tier"],
            "delta_source_badge_zh": meta["badge_zh"],
            "fidelity_pct_range": meta["fidelity_pct_range"],
            "fidelity_label_zh": meta["fidelity_label_zh"],
            "provider": provider,
            "ltf_coverage_pct": ltf_coverage_pct,
            "degraded_from": degraded_from,
            "anchor": anchor,
            "summary": {
                "stance": "NEUTRAL",
                "stance_label_zh": "样本不足",
                "latest_delta": 0.0,
                "latest_delta_z": 0.0,
                "latest_cvd": 0.0,
                "recent_bull_events": 0,
                "recent_bear_events": 0,
                "headline_zh": "有效 K 线不足 10 根，暂不计算订单流指标。",
            },
            "series": [],
            "events": [],
            "divergences": [],
            "climax_markers": [],
            "absorption_prints": [],
            "leg_profile": compute_leg_delta_profile([]),
        }

    piv_strength = 4 if is_intraday else 3
    cvd_res = compute_cvd_and_divergences(
        bars,
        is_intraday=is_intraday,
        anchor=anchor,
        pivot_strength=piv_strength,
    )
    pulse_res = compute_delta_pulse(
        bars,
        pivot_strength=piv_strength,
    )
    leg_res = compute_leg_delta_profile(
        bars,
        pivot_strength=piv_strength,
    )

    # Merge CVD + Pulse bar-level metrics into one compact aligned time series
    merged_series: List[Dict[str, Any]] = []
    for c_row, p_row in zip(cvd_res["series"], pulse_res["bar_metrics"]):
        merged_series.append(
            {
                **c_row,
                "delta_z": p_row["delta_z"],
                "trend_z": p_row["trend_z"],
                "heat_intensity": p_row["heat_intensity"],
                "regime": p_row["regime"],
                "is_extreme": p_row["is_extreme"],
            }
        )

    # Unified chronological event timeline (all stamped with causal `confirm_idx`)
    all_events: List[Dict[str, Any]] = []
    for ev in cvd_res["divergences"]:
        all_events.append({**ev, "category": "CVD_DIVERGENCE"})
    for ev in pulse_res["climax_markers"]:
        all_events.append({**ev, "category": "CLIMAX"})
    for ev in pulse_res["absorption_prints"]:
        all_events.append({**ev, "category": "ABSORPTION_PRINT"})
    all_events.sort(key=lambda e: (int(e["confirm_idx"]), str(e["kind"])))

    # Summarize recent orderflow bias (last 12 bars)
    n = len(merged_series)
    recent_cutoff = max(0, n - 12)
    recent_events = [e for e in all_events if int(e["confirm_idx"]) >= recent_cutoff]
    recent_bull = sum(1 for e in recent_events if e["side"] == "BULLISH")
    recent_bear = sum(1 for e in recent_events if e["side"] == "BEARISH")

    last_bar = merged_series[-1]
    dz = float(last_bar["delta_z"])
    if recent_bull > recent_bear and dz >= -0.4:
        stance = "BULLISH"
        stance_zh = "主动买盘占优 / 低位承接"
    elif recent_bear > recent_bull and dz <= 0.4:
        stance = "BEARISH"
        stance_zh = "主动卖压占优 / 高位派发"
    elif dz >= 1.2:
        stance = "BULLISH"
        stance_zh = "短线主动买力增强"
    elif dz <= -1.2:
        stance = "BEARISH"
        stance_zh = "短线主动抛压抬头"
    else:
        stance = "NEUTRAL"
        stance_zh = "多空订单流均衡"

    headline = (
        f"当前 {meta['badge_zh']}（{meta['fidelity_pct_range']}）：最新单根 Delta Z={dz:+.2f}，"
        f"近 12 根 K 线记录看涨承接/背离 {recent_bull} 次、看空派发/背离 {recent_bear} 次。"
    )
    if leg_res.get("available") and leg_res.get("dpoc_price") is not None:
        headline += f" 活跃波段 dPOC 位于 {leg_res['dpoc_price']:.2f}。"

    return {
        "available": True,
        "bars_count": n,
        "delta_source": meta["tier"],
        "delta_source_badge_zh": meta["badge_zh"],
        "fidelity_pct_range": meta["fidelity_pct_range"],
        "fidelity_label_zh": meta["fidelity_label_zh"],
        "provider": provider,
        "ltf_coverage_pct": ltf_coverage_pct,
        "degraded_from": degraded_from,
        "anchor": anchor,
        "summary": {
            "stance": stance,
            "stance_label_zh": stance_zh,
            "latest_delta": last_bar["delta"],
            "latest_delta_z": last_bar["delta_z"],
            "latest_trend_z": last_bar["trend_z"],
            "latest_regime": last_bar["regime"],
            "latest_cvd": cvd_res["latest_cvd"],
            "recent_bull_events": recent_bull,
            "recent_bear_events": recent_bear,
            "headline_zh": headline,
        },
        "series": merged_series,
        "events": all_events,
        "divergences": cvd_res["divergences"],
        "climax_markers": pulse_res["climax_markers"],
        "absorption_prints": pulse_res["absorption_prints"],
        "leg_profile": leg_res,
    }


def analyze_symbol_orderflow(
    symbol: str,
    *,
    interval: str = "1d",
    lookback: int = 160,
    anchor: str = "session",
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch 3-tier orderflow bars for `symbol` and compute full Orderflow Lens bundle."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = ident["currency"]

    req_iv = (interval or "1d").strip().lower()
    if req_iv == "1h":
        req_iv = "60m"
    if req_iv not in ("1d", "60m"):
        raise ValueError(f"Unsupported orderflow interval {interval!r}; expected '1d' or '60m'")

    norm_anchor: AnchorMode = "continuous" if str(anchor or "").strip().lower() == "continuous" else "session"

    bars, prov = load_orderflow_bars_with_provenance(
        canonical,
        interval=req_iv,
        lookback=lookback,
        force_refresh=force_refresh,
    )
    if len(bars) < 10:
        raise OrderflowDataUnavailableError(f"未取得 {canonical} 足够的历史 K 线（<10 根），无法生成订单流透镜分析。")

    eff_iv = str(prov.get("effective_interval") or req_iv)
    bundle = compute_orderflow_bundle(
        bars,
        delta_source=str(prov.get("tier") or "BAR_PROXY"),
        provider=str(prov.get("provider") or "unknown"),
        is_intraday=(eff_iv == "60m"),
        anchor=norm_anchor,
        ltf_coverage_pct=float(prov.get("ltf_coverage_pct") or 0.0),
        degraded_from=prov.get("degraded_from"),
    )

    return {
        "symbol": ident["input"],
        "canonical_symbol": canonical,
        "market": market,
        "currency": currency,
        "requested_interval": req_iv,
        "effective_interval": eff_iv,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **bundle,
    }
