"""QuantPilot AI 2.0 Security Research Terminal, 3-Table Hypothesis Ledger & AI Privacy APIs.

Implements:
  - `GET /api/v2/research/{symbol}?tf=1d&split=false&replay_cutoff_utc=`
    * Pure local Parquet closed bars via `LocalMarketStore` (never fabricates bars).
    * Wilder EMA20 / SMA60 / RSI14 / ATR14 exclusively via `quant_core.indicators`
      (warmup values remain JSON `null`, never `0` or `50`).
    * Strict anti-lookahead replay barrier on primary & 4h split bars (`available_at_utc <= replay_cutoff_utc`),
      causal Regime (`Trend x Vol`), causal multi-timeframe resonance matrix (`1d/4h/1h/15m`),
      causal strategy matches, Fail-Closed AI disclosure, and locked paper order execution.
    * Zero subjective 3D/6D blended scores anywhere in responses.
    * Deterministic local SEC PIT financial summary + `EvidenceRef v2` + `DataQualityCapabilities` metadata.
  - `GET /api/v2/hypotheses`, `POST /api/v2/hypotheses`, `PATCH /api/v2/hypotheses/{id}`,
    `POST /api/v2/hypotheses/{id}/postmortem`
    * Rejects `SCORE_3D_BREACH` with HTTP 422.
    * Enforces `IMMUTABLE_THESIS_ERROR` (HTTP 409) on thesis/rules/hash mutations.
    * Editable postmortem preserves `frozen_judgment_hash`.
  - `GET /api/v2/ai/privacy-status`
    * Exposes `OllamaLoopbackGuard` status, FRED cloud-block flag, and recent 10 scrubbed audit entries.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid

from fastapi import APIRouter, Body, HTTPException, Query
import pandas as pd
from sqlalchemy.exc import SQLAlchemyError

import database
from data_gateway.closed_bars import select_closed_bars
from data_gateway.contracts import get_provider_capabilities
from data_gateway.pit_fundamentals import parse_utc_datetime
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from models.market import FundamentalSnapshotRecord
from models.v2_hypotheses import (
    ALLOWED_INVALIDATION_RULE_TYPES,
    IMMUTABLE_HYPOTHESIS_FIELDS,
    IMMUTABLE_THESIS_ERROR_CODE,
    VALID_POSTMORTEM_ATTRIBUTIONS,
    HypothesisCheckRun,
    HypothesisPostmortem,
    InvalidationRuleError,
    InvestmentHypothesis,
    canonical_rules_json,
    compute_frozen_judgment_hash,
    ensure_v2_hypothesis_tables,
    generate_hypothesis_id,
    normalize_hypothesis_book_type,
    normalize_hypothesis_direction,
    normalize_hypothesis_status,
    utc_now_iso,
    validate_invalidation_rules,
)
from quant_core import indicators as qind
from research.ollama_guard import default_ollama_guard, get_egress_audit_log
from schemas.v2 import (
    V2AiPrivacyStatusResponse,
    V2HypothesisListResponse,
    V2HypothesisPostmortemResponse,
    V2HypothesisRecord,
    V2SecurityResearchResponse,
)
from storage.local_market_store import (
    InvalidSnapshotQueryError,
    LocalMarketStore,
    local_market_store,
    normalize_snapshot_interval,
    validate_iso_date_or_timestamp,
)

router = APIRouter(prefix="/api/v2", tags=["v2-research"])

_RESONANCE_TIMEFRAMES: Tuple[str, ...] = ("1d", "4h", "1h", "15m")
_PREWIRED_TIER1_IDS: Tuple[str, ...] = (
    "us_sip_realtime",
    "opra_options_ticks",
    "nasdaq_itch_l2_orderflow",
)
_SEC_PIT_SOURCES = frozenset({"sec_edgar", "sec_edgar_xbrl", "sec_edgar_pit", "edgar"})


def _get_market_store() -> LocalMarketStore:
    """Indirection seam so tests can inject an isolated LocalMarketStore."""
    return local_market_store


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return round(f, 6) if math.isfinite(f) else None


def _series_to_nullable_list(series: pd.Series) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for raw in series.tolist():
        out.append(_safe_float(raw))
    return out


def _format_utc_iso(dt: datetime) -> str:
    """Format a datetime as canonical RFC3339 UTC string ending in `Z`."""
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return utc_dt.isoformat().replace("+00:00", "Z")


def _polars_cutoff_bound(cutoff_dt: Optional[datetime]) -> Optional[str]:
    """Build a safe whole-second UTC upper bound for Polars string prefiltering.

    Polars compares RFC3339 strings lexicographically (`ord('Z') > ord('.')`), so
    fractional-second cutoffs are rounded up to the next whole second for pushdown
    while exact `datetime` comparison `available_at_utc <= cutoff_dt` runs afterward.
    """
    if cutoff_dt is None:
        return None
    utc_dt = cutoff_dt.astimezone(timezone.utc) if cutoff_dt.tzinfo is not None else cutoff_dt.replace(tzinfo=timezone.utc)
    if utc_dt.microsecond > 0:
        utc_dt = utc_dt.replace(microsecond=0) + timedelta(seconds=1)
    return _format_utc_iso(utc_dt)


def _bar_start_dt(bar: Mapping[str, Any]) -> Optional[datetime]:
    """Extract canonical bar start timestamp for strict chronological ordering."""
    for key in ("bar_start_utc", "timestamp", "date", "session_date"):
        raw = bar.get(key)
        if raw:
            dt = parse_utc_datetime(raw, end_of_day_if_date=False)
            if dt is not None:
                return dt
    return None


def _bar_available_dt(bar: Mapping[str, Any]) -> Optional[datetime]:
    """Extract canonical causal availability timestamp (`max(available_at_utc, bar_end_utc)`)."""
    candidates: List[datetime] = []
    for key in ("available_at_utc", "bar_end_utc"):
        raw = bar.get(key)
        if raw:
            dt = parse_utc_datetime(raw, end_of_day_if_date=True)
            if dt is not None:
                candidates.append(dt)
    if candidates:
        return max(candidates)
    date_raw = bar.get("session_date") or bar.get("date")
    if date_raw:
        return parse_utc_datetime(date_raw, end_of_day_if_date=True)
    return None


def _filter_closed_causal_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    interval: str,
    cutoff_dt: Optional[datetime],
) -> List[Dict[str, Any]]:
    """Keep strictly closed bars, normalize UTC availability, sort ascending, and enforce `available_at_utc <= cutoff_dt`."""
    raw_list = [dict(b) for b in bars if isinstance(b, Mapping)]
    if not raw_list:
        return []
    closed_bars = select_closed_bars(
        raw_list,
        symbol=symbol,
        interval=interval,
        now_utc=cutoff_dt or datetime.now(timezone.utc),
    )

    sortable: List[Tuple[datetime, datetime, int, Dict[str, Any]]] = []
    for idx, bar in enumerate(closed_bars):
        avail_dt = _bar_available_dt(bar)
        if cutoff_dt is not None:
            if avail_dt is None or avail_dt > cutoff_dt:
                continue
        if avail_dt is not None:
            norm_avail = _format_utc_iso(avail_dt)
            if not bar.get("available_at_utc") or "+00:00" in str(bar.get("available_at_utc")):
                bar["available_at_utc"] = norm_avail
        start_dt = _bar_start_dt(bar) or avail_dt or datetime.min.replace(tzinfo=timezone.utc)
        end_dt = avail_dt or start_dt
        sortable.append((start_dt, end_dt, idx, bar))

    sortable.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in sortable]


def _load_local_bars_for_tf(
    store: LocalMarketStore,
    symbol: str,
    *,
    interval: str,
    cutoff_iso: Optional[str],
    cutoff_dt: Optional[datetime],
) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Query committed local Parquet bars for one timeframe without live network fetches."""
    snap = store.query_snapshot(
        symbol,
        interval=interval,
        adjustment=None,
        cutoff_ts=cutoff_iso,
        include_user_imported=True,
    )
    if not snap:
        return [], None
    bars = _filter_closed_causal_bars(
        snap.get("bars") or [],
        symbol=symbol,
        interval=interval,
        cutoff_dt=cutoff_dt,
    )
    return bars, snap


def _compute_canonical_indicators(bars: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Compute Wilder EMA20, SMA60, RSI14, ATR14 exclusively via `quant_core.indicators`."""
    if not bars:
        return {
            "indicator_source": "quant_core.indicators",
            "indicator_version": qind.INDICATOR_VERSION,
            "smoothing_method": "wilder",
            "latest": {
                "ema20": None,
                "sma60": None,
                "rsi14": None,
                "atr14": None,
            },
            "warmup_null_counts": {
                "ema20": 0,
                "sma60": 0,
                "rsi14": 0,
                "atr14": 0,
            },
            "series": {
                "ema20": [],
                "sma60": [],
                "rsi14": [],
                "atr14": [],
            },
        }

    df = pd.DataFrame(
        {
            "open": [float(b["open"]) for b in bars],
            "high": [float(b["high"]) for b in bars],
            "low": [float(b["low"]) for b in bars],
            "close": [float(b["close"]) for b in bars],
            "volume": [float(b.get("volume") or 0.0) for b in bars],
        }
    )

    ema20_s = qind.ema(df["close"], length=20)
    sma60_s = qind.sma(df["close"], length=60)
    rsi14_s = qind.rsi(df["close"], length=14)
    atr14_s = qind.atr(df, length=14)

    ema20_list = _series_to_nullable_list(ema20_s)
    sma60_list = _series_to_nullable_list(sma60_s)
    rsi14_list = _series_to_nullable_list(rsi14_s)
    atr14_list = _series_to_nullable_list(atr14_s)

    return {
        "indicator_source": "quant_core.indicators",
        "indicator_version": qind.INDICATOR_VERSION,
        "smoothing_method": "wilder",
        "latest": {
            "ema20": ema20_list[-1],
            "sma60": sma60_list[-1],
            "rsi14": rsi14_list[-1],
            "atr14": atr14_list[-1],
        },
        "warmup_null_counts": {
            "ema20": sum(1 for v in ema20_list if v is None),
            "sma60": sum(1 for v in sma60_list if v is None),
            "rsi14": sum(1 for v in rsi14_list if v is None),
            "atr14": sum(1 for v in atr14_list if v is None),
        },
        "series": {
            "ema20": ema20_list,
            "sma60": sma60_list,
            "rsi14": rsi14_list,
            "atr14": atr14_list,
        },
    }


def _compute_causal_regime(
    bars: Sequence[Mapping[str, Any]],
    indicators: Mapping[str, Any],
) -> Dict[str, Any]:
    """Compute strictly causal `Trend x Vol` market regime solely on sliced cutoff bars."""
    if not bars:
        return {
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label": "UNAVAILABLE",
            "atr_pct": None,
            "atr_pct_percentile": None,
            "bar_count": 0,
            "as_of_utc": None,
        }

    latest_bar = bars[-1]
    latest_close = _safe_float(latest_bar.get("close"))
    latest_ind = indicators.get("latest") or {}
    ema20_val = latest_ind.get("ema20")
    sma60_val = latest_ind.get("sma60")
    atr14_val = latest_ind.get("atr14")

    if latest_close is not None and ema20_val is not None and sma60_val is not None:
        if latest_close > ema20_val and ema20_val > sma60_val:
            trend = "UPTREND"
        elif latest_close < ema20_val and ema20_val < sma60_val:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"
    elif latest_close is not None and ema20_val is not None:
        if latest_close > ema20_val * 1.005:
            trend = "UPTREND"
        elif latest_close < ema20_val * 0.995:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"
    else:
        trend = "INSUFFICIENT_WARMUP"

    atr_pct: Optional[float] = None
    atr_pct_percentile: Optional[float] = None
    if latest_close is not None and latest_close > 0 and atr14_val is not None:
        atr_pct = round(float(atr14_val) / float(latest_close), 6)
        atr_series = (indicators.get("series") or {}).get("atr14") or []
        hist_ratios: List[float] = []
        for idx, bar in enumerate(bars):
            a_val = atr_series[idx] if idx < len(atr_series) else None
            c_val = _safe_float(bar.get("close"))
            if a_val is not None and c_val is not None and c_val > 0:
                hist_ratios.append(float(a_val) / float(c_val))
        if hist_ratios:
            rank = sum(1 for r in hist_ratios if r <= atr_pct)
            atr_pct_percentile = round((rank / len(hist_ratios)) * 100.0, 2)

        if atr_pct < 0.015:
            volatility = "LOW_VOL"
        elif atr_pct > 0.035:
            volatility = "HIGH_VOL"
        else:
            volatility = "NORMAL_VOL"
    else:
        volatility = "INSUFFICIENT_WARMUP"

    if trend == "INSUFFICIENT_WARMUP" or volatility == "INSUFFICIENT_WARMUP":
        label = "INSUFFICIENT_WARMUP"
    else:
        label = f"{trend}_{volatility}"

    return {
        "trend": trend,
        "volatility": volatility,
        "label": label,
        "atr_pct": atr_pct,
        "atr_pct_percentile": atr_pct_percentile,
        "bar_count": len(bars),
        "as_of_utc": latest_bar.get("available_at_utc") or latest_bar.get("bar_end_utc"),
    }


def _compute_causal_strategy_matches(
    bars: Sequence[Mapping[str, Any]],
    indicators: Mapping[str, Any],
    regime: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """Evaluate strictly causal, evidence-only strategy rules on the sliced closed bars."""
    if not bars:
        return []

    latest_bar = bars[-1]
    latest_close = _safe_float(latest_bar.get("close"))
    latest_ind = indicators.get("latest") or {}
    ema20_val = latest_ind.get("ema20")
    sma60_val = latest_ind.get("sma60")
    rsi14_val = latest_ind.get("rsi14")
    atr14_val = latest_ind.get("atr14")
    as_of_utc = latest_bar.get("available_at_utc") or latest_bar.get("bar_end_utc")

    matches: List[Dict[str, Any]] = []

    # 1. Trend Alignment (Close > EMA20 > SMA60 & Wilder RSI14 in healthy trend band [50, 72])
    t_met: List[str] = []
    t_miss: List[str] = []
    if latest_close is not None and ema20_val is not None:
        if latest_close > ema20_val:
            t_met.append("close > ema20")
        else:
            t_miss.append("close <= ema20")
    else:
        t_miss.append("ema20 warmup incomplete")
    if ema20_val is not None and sma60_val is not None:
        if ema20_val > sma60_val:
            t_met.append("ema20 > sma60")
        else:
            t_miss.append("ema20 <= sma60")
    else:
        t_miss.append("sma60 warmup incomplete")
    if rsi14_val is not None:
        if 50.0 <= rsi14_val <= 72.0:
            t_met.append("wilder_rsi14 in [50, 72]")
        else:
            t_miss.append(f"wilder_rsi14={rsi14_val:.2f} outside [50, 72]")
    else:
        t_miss.append("rsi14 warmup incomplete")

    t_matched = len(t_miss) == 0 and len(t_met) == 3
    matches.append(
        {
            "strategy_id": "trend_ema20_sma60_alignment",
            "name": "Trend EMA20/SMA60 Alignment",
            "matched": t_matched,
            "signal": 1 if t_matched else 0,
            "smoothing_method": "wilder",
            "conditions_met": t_met,
            "conditions_missed": t_miss,
            "regime_label": regime.get("label"),
            "oos_sample_count": 0,
            "oos_win_rate_pct": None,
            "sample_sufficient": False,
            "evaluated_as_of_utc": as_of_utc,
        }
    )

    # 2. Wilder RSI Oversold Pullback inside Uptrend (Close > SMA60 and Wilder RSI14 < 35)
    p_met: List[str] = []
    p_miss: List[str] = []
    if latest_close is not None and sma60_val is not None:
        if latest_close > sma60_val:
            p_met.append("close > sma60")
        else:
            p_miss.append("close <= sma60")
    else:
        p_miss.append("sma60 warmup incomplete")
    if rsi14_val is not None:
        if rsi14_val < 35.0:
            p_met.append("wilder_rsi14 < 35")
        else:
            p_miss.append(f"wilder_rsi14={rsi14_val:.2f} >= 35")
    else:
        p_miss.append("rsi14 warmup incomplete")

    p_matched = len(p_miss) == 0 and len(p_met) == 2
    matches.append(
        {
            "strategy_id": "wilder_rsi_pullback",
            "name": "Wilder RSI Oversold Pullback",
            "matched": p_matched,
            "signal": 1 if p_matched else 0,
            "smoothing_method": "wilder",
            "conditions_met": p_met,
            "conditions_missed": p_miss,
            "regime_label": regime.get("label"),
            "oos_sample_count": 0,
            "oos_win_rate_pct": None,
            "sample_sufficient": False,
            "evaluated_as_of_utc": as_of_utc,
        }
    )

    # 3. Prior-20-Bar High Breakout with Causal Wilder ATR14 Volatility Guard
    b_met: List[str] = []
    b_miss: List[str] = []
    if len(bars) >= 21 and latest_close is not None:
        prior_high = max(float(b["high"]) for b in bars[-21:-1])
        if latest_close > prior_high:
            b_met.append(f"close > prior_20_high ({prior_high:.4f})")
        else:
            b_miss.append(f"close <= prior_20_high ({prior_high:.4f})")
    else:
        b_miss.append("requires >= 21 closed bars")
    if atr14_val is not None and latest_close is not None and latest_close > 0:
        if (atr14_val / latest_close) <= 0.06:
            b_met.append("atr14_pct <= 6%")
        else:
            b_miss.append("atr14_pct > 6%")
    else:
        b_miss.append("atr14 warmup incomplete")

    b_matched = len(b_miss) == 0 and len(b_met) == 2
    matches.append(
        {
            "strategy_id": "donchian20_atr_breakout",
            "name": "Prior-20 High Breakout (ATR Guarded)",
            "matched": b_matched,
            "signal": 1 if b_matched else 0,
            "smoothing_method": "wilder",
            "conditions_met": b_met,
            "conditions_missed": b_miss,
            "regime_label": regime.get("label"),
            "oos_sample_count": 0,
            "oos_win_rate_pct": None,
            "sample_sufficient": False,
            "evaluated_as_of_utc": as_of_utc,
        }
    )

    return matches


def _compute_causal_trade_plan(
    bars: Sequence[Mapping[str, Any]],
    indicators: Mapping[str, Any],
    *,
    replay_mode: bool,
) -> Dict[str, Any]:
    """Derive causal entry / stop_loss / take_profit strictly from cutoff bar close & Wilder ATR14."""
    if not bars:
        return {
            "available": False,
            "replay_derived": bool(replay_mode),
            "basis": "UNAVAILABLE",
            "entry": None,
            "stop_loss": None,
            "take_profit": None,
            "atr14": None,
            "stop_atr_mult": None,
            "target_atr_mult": None,
            "r_multiple": None,
            "as_of_utc": None,
            "as_of_date": None,
        }

    last_bar = bars[-1]
    entry_px = _safe_float(last_bar.get("close"))
    as_of_utc = last_bar.get("available_at_utc") or last_bar.get("bar_end_utc")
    as_of_date = last_bar.get("session_date") or last_bar.get("date")
    if entry_px is None or entry_px <= 0:
        return {
            "available": False,
            "replay_derived": bool(replay_mode),
            "basis": "UNAVAILABLE",
            "entry": None,
            "stop_loss": None,
            "take_profit": None,
            "atr14": None,
            "stop_atr_mult": None,
            "target_atr_mult": None,
            "r_multiple": None,
            "as_of_utc": as_of_utc,
            "as_of_date": as_of_date,
        }

    latest_ind = indicators.get("latest") or {}
    atr14_val = _safe_float(latest_ind.get("atr14"))
    stop_atr_mult = 1.5
    target_atr_mult = 3.0

    if atr14_val is not None and atr14_val > 0:
        stop_dist = float(atr14_val) * stop_atr_mult
        target_dist = float(atr14_val) * target_atr_mult
        basis = "wilder_atr14"
        used_stop_mult: Optional[float] = stop_atr_mult
        used_target_mult: Optional[float] = target_atr_mult
    else:
        stop_dist = float(entry_px) * 0.05
        target_dist = float(entry_px) * 0.10
        basis = "close_pct_fallback_warmup"
        used_stop_mult = None
        used_target_mult = None

    min_stop = 0.01 if entry_px >= 1.0 else max(0.0001, float(entry_px) * 0.01)
    entry_val = round(float(entry_px), 4)
    stop_val = round(max(min_stop, float(entry_px) - stop_dist), 4)
    target_val = round(float(entry_px) + target_dist, 4)
    risk = entry_val - stop_val
    reward = target_val - entry_val
    r_mult = round(reward / risk, 2) if risk > 1e-9 else None

    return {
        "available": True,
        "replay_derived": bool(replay_mode),
        "basis": basis,
        "entry": entry_val,
        "stop_loss": stop_val,
        "take_profit": target_val,
        "atr14": atr14_val,
        "stop_atr_mult": used_stop_mult,
        "target_atr_mult": used_target_mult,
        "r_multiple": r_mult,
        "as_of_utc": as_of_utc,
        "as_of_date": as_of_date,
    }


def _build_resonance_matrix(
    store: LocalMarketStore,
    symbol: str,
    *,
    primary_tf: str,
    primary_bars: Sequence[Mapping[str, Any]],
    primary_indicators: Mapping[str, Any],
    cutoff_iso: Optional[str],
    cutoff_dt: Optional[datetime],
    preloaded_by_tf: Optional[Mapping[str, Tuple[Sequence[Mapping[str, Any]], Mapping[str, Any]]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Build strictly causal multi-timeframe resonance matrix across 1d / 4h / 1h / 15m."""
    matrix: Dict[str, Dict[str, Any]] = {}
    for tf in _RESONANCE_TIMEFRAMES:
        if tf == primary_tf:
            tf_bars = list(primary_bars)
            tf_ind = dict(primary_indicators)
        elif preloaded_by_tf is not None and tf in preloaded_by_tf:
            pre_bars, pre_ind = preloaded_by_tf[tf]
            tf_bars = list(pre_bars)
            tf_ind = dict(pre_ind)
        else:
            tf_bars, _ = _load_local_bars_for_tf(
                store,
                symbol,
                interval=tf,
                cutoff_iso=cutoff_iso,
                cutoff_dt=cutoff_dt,
            )
            tf_ind = _compute_canonical_indicators(tf_bars) if tf_bars else {}

        if not tf_bars:
            matrix[tf] = {
                "timeframe": tf,
                "available": False,
                "status": "UNAVAILABLE",
                "reason": "LOCAL_TIMEFRAME_NOT_SYNCED",
                "bar_count": 0,
                "bias": None,
                "latest_close": None,
                "ema20": None,
                "rsi14": None,
                "atr14": None,
                "last_available_at_utc": None,
            }
            continue

        latest = tf_ind.get("latest") or {}
        last_bar = tf_bars[-1]
        close_px = _safe_float(last_bar.get("close"))
        ema20_val = latest.get("ema20")
        rsi14_val = latest.get("rsi14")

        if close_px is None or ema20_val is None:
            bias = "WARMUP"
        elif close_px > ema20_val and (rsi14_val is None or rsi14_val >= 50.0):
            bias = "BULLISH"
        elif close_px < ema20_val and (rsi14_val is None or rsi14_val <= 50.0):
            bias = "BEARISH"
        else:
            bias = "NEUTRAL"

        matrix[tf] = {
            "timeframe": tf,
            "available": True,
            "status": "OK",
            "reason": None,
            "bar_count": len(tf_bars),
            "bias": bias,
            "latest_close": close_px,
            "ema20": ema20_val,
            "rsi14": rsi14_val,
            "atr14": latest.get("atr14"),
            "last_available_at_utc": last_bar.get("available_at_utc") or last_bar.get("bar_end_utc"),
        }

    return matrix


def _load_sec_pit_summary(
    symbol: str,
    *,
    cutoff_dt: Optional[datetime],
) -> Dict[str, Any]:
    """Read deterministic local SEC PIT financial summary from SQLite without live network calls."""
    db = database.SessionLocal()
    try:
        try:
            row = (
                db.query(FundamentalSnapshotRecord)
                .filter(FundamentalSnapshotRecord.canonical_symbol == symbol)
                .first()
            )
            if row is None:
                row = (
                    db.query(FundamentalSnapshotRecord)
                    .filter(FundamentalSnapshotRecord.symbol == symbol)
                    .first()
                )
        except Exception:
            row = None

        if row is None:
            return {
                "available": False,
                "pit_verified": False,
                "pit_status": "UNAVAILABLE",
                "source_id": None,
                "available_at_utc": None,
                "metrics": None,
            }

        src = str(row.source or "").strip().lower()
        pit_verified = src in _SEC_PIT_SOURCES or src.startswith("sec_edgar")
        avail_dt = parse_utc_datetime(row.available_at_utc or row.disclosed_at_utc)
        avail_iso = avail_dt.isoformat().replace("+00:00", "Z") if avail_dt else None

        if cutoff_dt is not None:
            if not pit_verified:
                return {
                    "available": False,
                    "pit_verified": False,
                    "pit_status": "NON_PIT_BLOCKED",
                    "source_id": row.source,
                    "available_at_utc": avail_iso,
                    "metrics": None,
                }
            if avail_dt is None or avail_dt > cutoff_dt:
                return {
                    "available": False,
                    "pit_verified": True,
                    "pit_status": "POST_CUTOFF_EXCLUDED",
                    "source_id": row.source,
                    "available_at_utc": None,
                    "metrics": None,
                }

        metrics = {
            "sector": row.sector,
            "industry": row.industry,
            "total_revenue": _safe_float(row.total_revenue),
            "gross_margin": _safe_float(row.gross_margin),
            "operating_margin": _safe_float(row.operating_margin),
            "net_income": _safe_float(row.net_income),
            "operating_cash_flow": _safe_float(row.operating_cash_flow),
            "free_cash_flow": _safe_float(row.free_cash_flow),
            "roe": _safe_float(row.roe),
            "roic": _safe_float(row.roic),
            "pe_ttm": _safe_float(row.pe_ttm),
            "ev_ebitda": _safe_float(row.ev_ebitda),
            "debt_to_equity": _safe_float(row.debt_to_equity),
            "revenue_growth_yoy": _safe_float(row.revenue_growth_yoy),
        }
        return {
            "available": True,
            "pit_verified": pit_verified,
            "pit_status": "AS_REPORTED_PIT" if pit_verified else "NON_PIT_LIVE_ONLY",
            "source_id": row.source,
            "available_at_utc": avail_iso,
            "metrics": metrics,
        }
    finally:
        db.close()


def _build_data_quality_metadata(snap: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Attach canonical Tier 0 (`IEX/Bar-Proxy`) and pre-wired Tier 1 SIP/OPRA/L2 metadata."""
    source_id = str((snap or {}).get("source_id") or "alpaca_free_iex")
    active_cap = get_provider_capabilities(source_id) or get_provider_capabilities("alpaca_free_iex")
    prewired = []
    for pid in _PREWIRED_TIER1_IDS:
        cap = get_provider_capabilities(pid)
        if cap is not None:
            prewired.append(
                {
                    "provider_id": cap.provider_id,
                    "display_name": cap.display_name,
                    "tape_scope": cap.tape_scope,
                    "options_coverage": cap.options_coverage,
                    "orderflow_fidelity": cap.orderflow_fidelity,
                    "status": cap.status,
                    "protocol_interface": cap.protocol_interface,
                    "cost_note": cap.cost_note,
                }
            )
    return {
        "active_tier_label": "IEX/Bar-Proxy",
        "source_id": source_id,
        "tape_scope": active_cap.tape_scope if active_cap else "IEX",
        "latency_class": active_cap.latency_class if active_cap else "DELAYED_15M",
        "orderflow_fidelity": active_cap.orderflow_fidelity if active_cap else "BAR_PROXY",
        "options_coverage": active_cap.options_coverage if active_cap else "NONE",
        "volume_profile_disclosure": "基于已收盘 K 线 OHLCV 柱内估算，非逐笔 Tick",
        "prewired_tier1_note": (
            "SIP real-time tape, OPRA live options ticks, and L2/L3 orderflow depth interfaces "
            "are pre-wired (`PREWIRED_NOT_PURCHASED`) and require paid personal exchange entitlements."
        ),
        "prewired_tier1_slots": prewired,
    }


def _build_evidence_refs(
    *,
    identity: Mapping[str, Any],
    tf: str,
    bars: Sequence[Mapping[str, Any]],
    snap: Optional[Dict[str, Any]],
    indicators: Mapping[str, Any],
    sec_summary: Mapping[str, Any],
) -> List[Dict[str, Any]]:
    """Build canonical `EvidenceRef v2` citations for closed bars, indicators, and SEC PIT summary."""
    refs: List[Dict[str, Any]] = []
    canonical_sym = str(identity["canonical"])
    inst_id = str((snap or {}).get("instrument_id") or f"{identity['market']}:{canonical_sym}")

    if bars and snap:
        last_bar = bars[-1]
        refs.append(
            {
                "evidence_id": f"E_BAR_{canonical_sym}_{tf}_{len(bars)}",
                "category": "MARKET_BAR",
                "source_tier": "TIER_B",
                "source_id": snap.get("source_id") or "local_parquet",
                "instrument_id": inst_id,
                "symbol": canonical_sym,
                "venue_scope": "BAR_APPROXIMATION",
                "available_at_utc": last_bar.get("available_at_utc") or last_bar.get("bar_end_utc"),
                "pit_verified": True,
                "copyright_class": "PERSONAL_NON_COMMERCIAL",
                "ai_training_allowed": False,
                "metric_key": "close",
                "value": _safe_float(last_bar.get("close")),
                "unit": str(snap.get("quote_currency") or identity.get("currency") or "USD"),
                "derivation": f"CLOSED_BAR_{tf.upper()}",
                "local_snapshot_sha256": snap.get("snapshot_sha256"),
            }
        )
        latest_ind = indicators.get("latest") or {}
        refs.append(
            {
                "evidence_id": f"E_IND_{canonical_sym}_{tf}_WILDER",
                "category": "INDICATOR",
                "source_tier": "TIER_A",
                "source_id": "quant_core.indicators",
                "instrument_id": inst_id,
                "symbol": canonical_sym,
                "venue_scope": "BAR_APPROXIMATION",
                "available_at_utc": last_bar.get("available_at_utc") or last_bar.get("bar_end_utc"),
                "pit_verified": True,
                "copyright_class": "PUBLIC_DOMAIN",
                "ai_training_allowed": True,
                "metric_key": "rsi14",
                "value": latest_ind.get("rsi14"),
                "unit": "pct_0_100",
                "derivation": "WILDER_EMA20_SMA60_RSI14_ATR14",
                "local_snapshot_sha256": snap.get("snapshot_sha256"),
            }
        )

    if sec_summary.get("available"):
        metrics = sec_summary.get("metrics") or {}
        sec_digest = hashlib.sha256(
            json.dumps(metrics, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        pit_ok = bool(sec_summary.get("pit_verified"))
        refs.append(
            {
                "evidence_id": f"E_SEC_{canonical_sym}_PIT",
                "category": "FINANCIAL_STATEMENT",
                "source_tier": "TIER_A" if pit_ok else "TIER_C_UNVERIFIED",
                "source_id": sec_summary.get("source_id") or "sec_edgar_xbrl",
                "instrument_id": inst_id,
                "symbol": canonical_sym,
                "venue_scope": "OFFICIAL_FILING" if pit_ok else "BAR_APPROXIMATION",
                "available_at_utc": sec_summary.get("available_at_utc"),
                "pit_verified": pit_ok,
                "copyright_class": "PUBLIC_DOMAIN" if pit_ok else "PERSONAL_NON_COMMERCIAL",
                "ai_training_allowed": pit_ok,
                "metric_key": "gross_margin",
                "value": metrics.get("gross_margin"),
                "unit": "ratio",
                "derivation": str(sec_summary.get("pit_status") or "AS_REPORTED_PIT"),
                "local_snapshot_sha256": sec_digest,
            }
        )

    return refs


@router.get("/research/{symbol}", response_model=V2SecurityResearchResponse)
def get_v2_security_research(
    symbol: str,
    tf: str = Query(default="1d", description="Primary timeframe (1d, 4h, 1h, 15m, 1wk)"),
    split: bool = Query(default=False, description="Include split 4h secondary pane"),
    replay_cutoff_utc: Optional[str] = Query(
        default=None,
        description="Strict anti-lookahead UTC replay barrier (ISO-8601)",
    ),
) -> Dict[str, Any]:
    """Security Research Terminal payload with strict causal replay barrier and zero subjective scores."""
    try:
        identity = resolve_symbol_identity(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc

    try:
        norm_tf = normalize_snapshot_interval(tf)
        cutoff_iso = validate_iso_date_or_timestamp(replay_cutoff_utc, param_name="replay_cutoff_utc")
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_QUERY_PARAM", "message": str(exc)},
        ) from exc

    cutoff_dt = parse_utc_datetime(cutoff_iso, end_of_day_if_date=True) if cutoff_iso else None
    cutoff_rfc3339 = _format_utc_iso(cutoff_dt) if cutoff_dt is not None else None
    store_cutoff_iso = _polars_cutoff_bound(cutoff_dt)
    replay_mode = cutoff_dt is not None
    canonical_sym = str(identity["canonical"])

    store = _get_market_store()
    bars, primary_snap = _load_local_bars_for_tf(
        store,
        canonical_sym,
        interval=norm_tf,
        cutoff_iso=store_cutoff_iso,
        cutoff_dt=cutoff_dt,
    )
    indicators = _compute_canonical_indicators(bars)
    regime = _compute_causal_regime(bars, indicators)
    strategy_matches = _compute_causal_strategy_matches(bars, indicators, regime)
    trade_plan = _compute_causal_trade_plan(bars, indicators, replay_mode=replay_mode)

    secondary_tf = "1d" if norm_tf == "4h" else "4h"
    secondary_bars_4h: List[Dict[str, Any]] = []
    secondary_indicators: Optional[Dict[str, Any]] = None
    secondary_available = False
    preloaded_tfs: Dict[str, Tuple[Sequence[Mapping[str, Any]], Mapping[str, Any]]] = {}
    if split:
        secondary_bars_4h, _ = _load_local_bars_for_tf(
            store,
            canonical_sym,
            interval=secondary_tf,
            cutoff_iso=store_cutoff_iso,
            cutoff_dt=cutoff_dt,
        )
        secondary_available = len(secondary_bars_4h) > 0
        secondary_indicators = _compute_canonical_indicators(secondary_bars_4h)
        preloaded_tfs[secondary_tf] = (secondary_bars_4h, secondary_indicators)

    resonance_matrix = _build_resonance_matrix(
        store,
        canonical_sym,
        primary_tf=norm_tf,
        primary_bars=bars,
        primary_indicators=indicators,
        cutoff_iso=store_cutoff_iso,
        cutoff_dt=cutoff_dt,
        preloaded_by_tf=preloaded_tfs,
    )

    sec_summary = _load_sec_pit_summary(canonical_sym, cutoff_dt=cutoff_dt)
    data_quality = _build_data_quality_metadata(primary_snap)

    if replay_mode:
        ai_research: Dict[str, Any] = {
            "fail_closed": True,
            "status": "REPLAY_FAIL_CLOSED",
            "external_search_disabled": True,
            "non_pit_blocked": True,
            "disclosure_zh": (
                "已屏蔽截点后本地数据与检索工具；但大模型预训练权重可能含公开历史记忆，"
                "严格无泄露盲测请以确定性回测引擎为准。"
            ),
            "disclosure_en": (
                "Post-cutoff local data and live retrieval tools are strictly blocked; "
                "pretrained LLM weights may still contain public historical memory. "
                "Use the deterministic backtest engine for leak-free blind testing."
            ),
        }
        evidence_refs: List[Dict[str, Any]] = _build_evidence_refs(
            identity=identity,
            tf=norm_tf,
            bars=bars,
            snap=primary_snap,
            indicators=indicators,
            sec_summary=sec_summary,
        )
    else:
        ai_research = {
            "fail_closed": False,
            "status": "READY_DETERMINISTIC",
            "external_search_disabled": False,
            "non_pit_blocked": False,
            "fred_cloud_blocked": True,
            "ollama_guard": default_ollama_guard.get_status(),
        }
        evidence_refs = _build_evidence_refs(
            identity=identity,
            tf=norm_tf,
            bars=bars,
            snap=primary_snap,
            indicators=indicators,
            sec_summary=sec_summary,
        )

    return {
        "symbol": canonical_sym,
        "market": identity.get("market"),
        "currency": identity.get("currency"),
        "tf": norm_tf,
        "split": bool(split),
        "available": len(bars) > 0,
        "unavailable_reason": None if bars else "LOCAL_BARS_NOT_SYNCED",
        "replay_mode": replay_mode,
        "replay_cutoff_utc": cutoff_rfc3339,
        "paper_order_locked": replay_mode,
        "paper_order_lock_reason": "REPLAY_BARRIER_ACTIVE" if replay_mode else None,
        "live_execution_locked_off": True,
        "bar_count": len(bars),
        "bars": bars,
        "indicators": indicators,
        "trade_plan": trade_plan,
        "secondary_tf": secondary_tf if split else None,
        "secondary_available": secondary_available if split else None,
        "secondary_bars_4h": secondary_bars_4h if split else [],
        "secondary_indicators": secondary_indicators if split else None,
        "regime": regime,
        "resonance_matrix": resonance_matrix,
        "strategy_matches": strategy_matches,
        "sec_fundamentals": sec_summary,
        "ai_research": ai_research,
        "evidence_refs": evidence_refs,
        "data_quality": data_quality,
    }


# ---------------------------------------------------------------------------
# 3-Table Immutable Hypothesis Ledger APIs
# ---------------------------------------------------------------------------


def _serialize_hypothesis(
    hyp: InvestmentHypothesis,
    *,
    check_runs: Sequence[HypothesisCheckRun] = (),
    postmortem: Optional[HypothesisPostmortem] = None,
) -> Dict[str, Any]:
    try:
        rules = json.loads(hyp.invalidation_rules_json or "[]")
    except Exception:
        rules = []
    try:
        trade_ids = json.loads(hyp.linked_trade_ids_json or "[]")
    except Exception:
        trade_ids = []

    return {
        "id": hyp.id,
        "symbol": hyp.symbol,
        "direction": hyp.direction,
        "thesis_text": hyp.thesis_text,
        "invalidation_rules": rules,
        "invalidation_rules_json": hyp.invalidation_rules_json,
        "horizon_days": int(hyp.horizon_days),
        "status": hyp.status,
        "book_type": hyp.book_type,
        "linked_snapshot_id": hyp.linked_snapshot_id,
        "linked_opportunity_id": hyp.linked_opportunity_id,
        "linked_plan_id": hyp.linked_plan_id,
        "linked_trade_ids": trade_ids,
        "anchor_price": _safe_float(hyp.anchor_price),
        "frozen_judgment_hash": hyp.frozen_judgment_hash,
        "created_at_utc": hyp.created_at_utc,
        "check_runs": [
            {
                "id": run.id,
                "hypothesis_id": run.hypothesis_id,
                "checked_at_utc": run.checked_at_utc,
                "outcome": run.outcome,
                "details": json.loads(run.details_json or "{}"),
            }
            for run in check_runs
        ],
        "postmortem": (
            {
                "id": postmortem.id,
                "hypothesis_id": postmortem.hypothesis_id,
                "note_text": postmortem.note_text,
                "attribution_tag": postmortem.attribution_tag,
                "updated_at_utc": postmortem.updated_at_utc,
            }
            if postmortem is not None
            else None
        ),
    }


@router.get("/hypotheses", response_model=V2HypothesisListResponse)
def list_v2_hypotheses(
    symbol: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    book_type: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """List investment hypotheses with check runs and decoupled postmortem notes."""
    ensure_v2_hypothesis_tables()
    db = database.SessionLocal()
    try:
        q = db.query(InvestmentHypothesis)
        if symbol and symbol.strip():
            q = q.filter(InvestmentHypothesis.symbol == symbol.strip().upper())
        if status and status.strip():
            q = q.filter(InvestmentHypothesis.status == status.strip().upper())
        if book_type and book_type.strip():
            q = q.filter(InvestmentHypothesis.book_type == book_type.strip().upper())
        rows = q.order_by(InvestmentHypothesis.created_at_utc.desc()).all()

        hyp_ids = [r.id for r in rows]
        runs_by_hyp: Dict[str, List[HypothesisCheckRun]] = {hid: [] for hid in hyp_ids}
        pm_by_hyp: Dict[str, HypothesisPostmortem] = {}
        if hyp_ids:
            for run in (
                db.query(HypothesisCheckRun)
                .filter(HypothesisCheckRun.hypothesis_id.in_(hyp_ids))
                .order_by(HypothesisCheckRun.checked_at_utc.desc())
                .all()
            ):
                runs_by_hyp.setdefault(run.hypothesis_id, []).append(run)
            for pm in (
                db.query(HypothesisPostmortem)
                .filter(HypothesisPostmortem.hypothesis_id.in_(hyp_ids))
                .all()
            ):
                pm_by_hyp[pm.hypothesis_id] = pm

        items = [
            _serialize_hypothesis(
                row,
                check_runs=runs_by_hyp.get(row.id, ()),
                postmortem=pm_by_hyp.get(row.id),
            )
            for row in rows
        ]
        return {
            "count": len(items),
            "allowed_invalidation_rule_types": sorted(ALLOWED_INVALIDATION_RULE_TYPES),
            "items": items,
        }
    finally:
        db.close()


@router.post("/hypotheses", status_code=201, response_model=V2HypothesisRecord)
def create_v2_hypothesis(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Create a new immutable investment hypothesis with validated objective invalidation rules."""
    ensure_v2_hypothesis_tables()

    raw_symbol = str(payload.get("symbol") or "").strip()
    if not raw_symbol:
        raise HTTPException(
            status_code=422,
            detail={"code": "MISSING_SYMBOL", "message": "symbol is required."},
        )
    try:
        canonical_sym = str(resolve_symbol_identity(raw_symbol)["canonical"])
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc

    thesis_text = str(payload.get("thesis_text") or "").strip()
    if not thesis_text:
        raise HTTPException(
            status_code=422,
            detail={"code": "MISSING_THESIS", "message": "thesis_text must be non-empty."},
        )

    try:
        direction = normalize_hypothesis_direction(payload.get("direction") or "BULL")
        book_type = normalize_hypothesis_book_type(payload.get("book_type") or "RESEARCH_ONLY")
        status_val = normalize_hypothesis_status(payload.get("status") or "ACTIVE")
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_HYPOTHESIS_FIELD", "message": str(exc)},
        ) from exc

    raw_rules = payload.get("invalidation_rules")
    if raw_rules is None and isinstance(payload.get("invalidation_rules_json"), str):
        try:
            raw_rules = json.loads(payload["invalidation_rules_json"])
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_INVALIDATION_RULE", "message": f"Malformed invalidation_rules_json: {exc}"},
            ) from exc

    try:
        validated_rules = validate_invalidation_rules(raw_rules)
    except InvalidationRuleError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc

    horizon_days_raw = payload.get("horizon_days", 90)
    try:
        horizon_days = int(horizon_days_raw)
        if horizon_days <= 0 or horizon_days > 3650:
            raise ValueError("horizon_days must be in 1..3650")
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_HORIZON_DAYS", "message": str(exc)},
        ) from exc

    anchor_price_raw = payload.get("anchor_price")
    anchor_price: Optional[float] = None
    if anchor_price_raw is not None:
        anchor_price = _safe_float(anchor_price_raw)
        if anchor_price is None or anchor_price <= 0:
            raise HTTPException(
                status_code=422,
                detail={"code": "INVALID_ANCHOR_PRICE", "message": "anchor_price must be a positive finite number."},
            )

    rules_json = canonical_rules_json(validated_rules)
    frozen_hash = compute_frozen_judgment_hash(thesis_text, rules_json, anchor_price)
    linked_trades = payload.get("linked_trade_ids")
    linked_trades_list = [str(t) for t in linked_trades] if isinstance(linked_trades, list) else []

    hyp_id = str(payload.get("id") or "").strip()[:64] or generate_hypothesis_id(canonical_sym)
    row = InvestmentHypothesis(
        id=hyp_id,
        symbol=canonical_sym,
        direction=direction,
        thesis_text=thesis_text,
        invalidation_rules_json=rules_json,
        horizon_days=horizon_days,
        status=status_val,
        book_type=book_type,
        linked_snapshot_id=(str(payload["linked_snapshot_id"]).strip()[:128] if payload.get("linked_snapshot_id") else None),
        linked_opportunity_id=(str(payload["linked_opportunity_id"]).strip()[:128] if payload.get("linked_opportunity_id") else None),
        linked_plan_id=(str(payload["linked_plan_id"]).strip()[:128] if payload.get("linked_plan_id") else None),
        linked_trade_ids_json=json.dumps(linked_trades_list, ensure_ascii=False),
        anchor_price=anchor_price,
        frozen_judgment_hash=frozen_hash,
        created_at_utc=utc_now_iso(),
    )

    db = database.SessionLocal()
    try:
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_hypothesis(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/hypotheses/{hypothesis_id}", response_model=V2HypothesisRecord)
def patch_v2_hypothesis(
    hypothesis_id: str,
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Update mutable lifecycle/link fields only; reject thesis/rules mutations with 409 IMMUTABLE_THESIS_ERROR."""
    ensure_v2_hypothesis_tables()

    attempted_immutable = sorted(k for k in payload.keys() if k in IMMUTABLE_HYPOTHESIS_FIELDS)
    if attempted_immutable:
        raise HTTPException(
            status_code=409,
            detail={
                "code": IMMUTABLE_THESIS_ERROR_CODE,
                "message": (
                    f"{IMMUTABLE_THESIS_ERROR_CODE}: cannot mutate frozen hypothesis fields "
                    f"{attempted_immutable}. Write post-trade reflections via POST /api/v2/hypotheses/{{id}}/postmortem."
                ),
            },
        )

    db = database.SessionLocal()
    try:
        row = db.query(InvestmentHypothesis).filter_by(id=hypothesis_id).first()
        if row is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "HYPOTHESIS_NOT_FOUND", "message": f"Hypothesis {hypothesis_id!r} not found."},
            )

        if "status" in payload and payload["status"] is not None:
            try:
                row.status = normalize_hypothesis_status(payload["status"])
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "INVALID_STATUS", "message": str(exc)},
                ) from exc
        if "linked_snapshot_id" in payload:
            row.linked_snapshot_id = str(payload["linked_snapshot_id"]).strip()[:128] if payload["linked_snapshot_id"] else None
        if "linked_opportunity_id" in payload:
            row.linked_opportunity_id = str(payload["linked_opportunity_id"]).strip()[:128] if payload["linked_opportunity_id"] else None
        if "linked_plan_id" in payload:
            row.linked_plan_id = str(payload["linked_plan_id"]).strip()[:128] if payload["linked_plan_id"] else None
        if "linked_trade_ids" in payload and isinstance(payload["linked_trade_ids"], list):
            row.linked_trade_ids_json = json.dumps([str(t) for t in payload["linked_trade_ids"]], ensure_ascii=False)

        try:
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            if IMMUTABLE_THESIS_ERROR_CODE in str(exc):
                raise HTTPException(
                    status_code=409,
                    detail={"code": IMMUTABLE_THESIS_ERROR_CODE, "message": str(exc)},
                ) from exc
            raise

        db.refresh(row)
        pm = db.query(HypothesisPostmortem).filter_by(hypothesis_id=row.id).first()
        runs = (
            db.query(HypothesisCheckRun)
            .filter_by(hypothesis_id=row.id)
            .order_by(HypothesisCheckRun.checked_at_utc.desc())
            .all()
        )
        return _serialize_hypothesis(row, check_runs=runs, postmortem=pm)
    finally:
        db.close()


@router.post("/hypotheses/{hypothesis_id}/postmortem", response_model=V2HypothesisPostmortemResponse)
def upsert_v2_hypothesis_postmortem(
    hypothesis_id: str,
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Create or update decoupled postmortem note while verifying `frozen_judgment_hash` stays immutable."""
    ensure_v2_hypothesis_tables()

    note_text = str(payload.get("note_text") or "").strip()
    if not note_text:
        raise HTTPException(
            status_code=422,
            detail={"code": "MISSING_NOTE_TEXT", "message": "note_text must be non-empty."},
        )

    attr_tag = str(payload.get("attribution_tag") or "UNATTRIBUTED").strip().upper()
    if attr_tag not in VALID_POSTMORTEM_ATTRIBUTIONS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_ATTRIBUTION_TAG",
                "message": f"attribution_tag {attr_tag!r} not in {sorted(VALID_POSTMORTEM_ATTRIBUTIONS)}",
            },
        )

    db = database.SessionLocal()
    try:
        hyp = db.query(InvestmentHypothesis).filter_by(id=hypothesis_id).first()
        if hyp is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "HYPOTHESIS_NOT_FOUND", "message": f"Hypothesis {hypothesis_id!r} not found."},
            )

        pre_hash = hyp.frozen_judgment_hash
        now_iso = utc_now_iso()
        pm = db.query(HypothesisPostmortem).filter_by(hypothesis_id=hyp.id).first()
        if pm is None:
            pm = HypothesisPostmortem(
                id=f"pm_{uuid.uuid4().hex[:12]}",
                hypothesis_id=hyp.id,
                note_text=note_text,
                attribution_tag=attr_tag,
                updated_at_utc=now_iso,
            )
            db.add(pm)
        else:
            pm.note_text = note_text
            pm.attribution_tag = attr_tag
            pm.updated_at_utc = now_iso

        if payload.get("close_hypothesis"):
            hyp.status = "CLOSED_POSTMORTEM"

        db.commit()
        db.refresh(pm)
        db.refresh(hyp)

        recomputed_hash = compute_frozen_judgment_hash(
            hyp.thesis_text,
            hyp.invalidation_rules_json,
            hyp.anchor_price,
        )
        preserved = (hyp.frozen_judgment_hash == pre_hash) and (hyp.frozen_judgment_hash == recomputed_hash)
        if not preserved:
            raise HTTPException(
                status_code=500,
                detail={
                    "code": IMMUTABLE_THESIS_ERROR_CODE,
                    "message": "Frozen judgment hash integrity verification failed.",
                },
            )

        return {
            "status": "SAVED",
            "hypothesis_id": hyp.id,
            "frozen_judgment_hash": hyp.frozen_judgment_hash,
            "frozen_judgment_preserved": True,
            "postmortem": {
                "id": pm.id,
                "hypothesis_id": pm.hypothesis_id,
                "note_text": pm.note_text,
                "attribution_tag": pm.attribution_tag,
                "updated_at_utc": pm.updated_at_utc,
            },
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------------------
# AI Privacy & Egress Audit Status
# ---------------------------------------------------------------------------


@router.get("/ai/privacy-status", response_model=V2AiPrivacyStatusResponse)
def get_v2_ai_privacy_status() -> Dict[str, Any]:
    """Return `OllamaLoopbackGuard` status, FRED cloud-block policy, and recent 10 egress audits."""
    audit_entries = get_egress_audit_log()
    return {
        "ollama_guard": default_ollama_guard.get_status(),
        "fred_cloud_blocked": True,
        "macro_compliance_policy": {
            "required_copyright_class": "PUBLIC_DOMAIN",
            "require_ai_training_allowed": True,
            "fred_blocked_for_cloud_llm": True,
            "fred_blocked_for_ml": True,
        },
        "l2_private_execution_default": "DENY",
        "egress_audit_ring_capacity": 10,
        "egress_audit_count": len(audit_entries),
        "egress_audit_log": audit_entries,
    }


__all__ = ["router"]
