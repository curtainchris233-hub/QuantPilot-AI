"""Closed-bar retrieval and intraday series resampling."""

from __future__ import annotations

import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd

from data_gateway.closed_bars import select_closed_bars
from quant_core.markets import normalize_interval_token, to_contract_interval
from storage.local_market_store import LocalMarketStore, local_market_store


def get_market_store() -> LocalMarketStore:
    """Read the replaceable store from the public API when it is loaded."""
    return getattr(sys.modules.get("api.v2_strategy"), "local_market_store", local_market_store)


def _extract_bar_day_key(bar: Mapping[str, Any]) -> Optional[str]:
    """Extract canonical `YYYY-MM-DD` session/UTC date key from an intraday bar."""
    for field in ("session_date", "date", "bar_start_utc", "bar_end_utc", "available_at_utc"):
        raw = str(bar.get(field) or "").strip()
        if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
            return raw[:10]
    return None


def _resample_intraday_bars_to_daily(
    raw_bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    source_interval: str,
) -> List[Dict[str, Any]]:
    """Causally aggregate closed intraday (`1h`/`4h`) bars into `1d` OHLCV bars grouped by date."""
    unclosed_days = {
        day_key
        for bar in raw_bars
        if isinstance(bar, Mapping)
        and (bar.get("closed") is False or bar.get("is_closed") is False)
        for day_key in (_extract_bar_day_key(bar),)
        if day_key is not None
    }
    closed_intraday = select_closed_bars(
        [dict(b) for b in raw_bars if isinstance(b, Mapping)],
        symbol=symbol,
        interval=source_interval,
    )
    if not closed_intraday:
        return []

    ordered = sorted(
        closed_intraday,
        key=lambda b: (
            str(b.get("bar_start_utc") or b.get("date") or b.get("session_date") or ""),
            str(b.get("bar_end_utc") or b.get("available_at_utc") or ""),
        ),
    )

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for bar in ordered:
        day_key = _extract_bar_day_key(bar)
        if day_key is None or day_key in unclosed_days:
            continue
        grouped.setdefault(day_key, []).append(bar)

    daily_bars: List[Dict[str, Any]] = []
    for day_key in sorted(grouped.keys()):
        chunk = grouped[day_key]
        if not chunk:
            continue
        first_b = chunk[0]
        last_b = chunk[-1]
        open_px = float(first_b.get("open", first_b.get("close", 0.0)))
        close_px = float(last_b.get("close", 0.0))
        high_px = max(
            max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
            open_px,
            close_px,
        )
        low_px = min(
            min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
            open_px,
            close_px,
        )
        vol_sum = sum(float(b.get("volume", 0.0) or 0.0) for b in chunk)
        daily_bars.append(
            {
                **last_b,
                "date": day_key,
                "session_date": day_key,
                "bar_start_utc": first_b.get("bar_start_utc") or last_b.get("bar_start_utc"),
                "bar_end_utc": last_b.get("bar_end_utc") or last_b.get("available_at_utc"),
                "available_at_utc": last_b.get("available_at_utc") or last_b.get("bar_end_utc"),
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": vol_sum,
                "interval": "1d",
                "closed": True,
            }
        )
    return daily_bars


def _load_closed_bars_for_symbol(
    symbol: str,
    *,
    interval: str = "1d",
    adjustment: str = "raw",
    include_user_imported: bool = True,
) -> Optional[Tuple[pd.DataFrame, List[str], List[Dict[str, Any]], str]]:
    """Load strictly closed local Parquet bars with causal intraday-to-daily/4h resampling."""
    norm_iv = to_contract_interval(normalize_interval_token(interval))
    snap = get_market_store().query_snapshot(
        symbol,
        interval=norm_iv,
        adjustment=adjustment,
        include_user_imported=include_user_imported,
    )
    if (not snap or not snap.get("bars")) and norm_iv == "1d":
        best_daily_snap: Optional[Dict[str, Any]] = None
        best_daily_count = 0
        for fallback_iv in ("1h", "4h"):
            src_snap = get_market_store().query_snapshot(
                symbol,
                interval=fallback_iv,
                adjustment=adjustment,
                include_user_imported=include_user_imported,
            )
            if not src_snap or not src_snap.get("bars"):
                continue
            resampled_1d = _resample_intraday_bars_to_daily(
                src_snap["bars"],
                symbol=symbol,
                source_interval=fallback_iv,
            )
            if not resampled_1d:
                continue
            candidate = {**src_snap, "bars": resampled_1d, "interval": "1d"}
            if len(resampled_1d) > best_daily_count:
                best_daily_snap = candidate
                best_daily_count = len(resampled_1d)
            if len(resampled_1d) >= 30:
                snap = candidate
                break
        if (not snap or not snap.get("bars")) and best_daily_snap is not None:
            snap = best_daily_snap

    if (not snap or not snap.get("bars")) and norm_iv == "4h":
        snap_1h = get_market_store().query_snapshot(
            symbol,
            interval="1h",
            adjustment=adjustment,
            include_user_imported=include_user_imported,
        )
        if snap_1h and snap_1h.get("bars"):
            h1_bars = select_closed_bars(list(snap_1h["bars"]), symbol=symbol, interval="1h")
            resampled: List[Dict[str, Any]] = []
            for idx in range(0, len(h1_bars), 4):
                chunk = h1_bars[idx : idx + 4]
                if not chunk:
                    continue
                first_b = chunk[0]
                last_b = chunk[-1]
                resampled.append(
                    {
                        **last_b,
                        "open": float(first_b.get("open", first_b.get("close", 0.0))),
                        "high": max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
                        "low": min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
                        "close": float(last_b.get("close", 0.0)),
                        "volume": sum(float(b.get("volume", 0.0) or 0.0) for b in chunk),
                        "interval": "4h",
                    }
                )
            if resampled:
                snap = {**snap_1h, "bars": resampled}

    if not snap or not snap.get("bars"):
        return None

    closed_bars = select_closed_bars(list(snap["bars"]), symbol=symbol, interval=norm_iv)
    if not closed_bars:
        return None

    df = pd.DataFrame(closed_bars)
    dates = [str(b.get("date") or b.get("session_date") or "") for b in closed_bars]
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df = df.reset_index(drop=True)
    return df, dates, closed_bars, norm_iv
