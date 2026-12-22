"""Frozen scope resolution, freshness and market data loading."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from data_gateway.gateway import gateway
from engine.universe_scope import SCOPE_MODE_LIMITED, resolve_universe_scope, scope_declaration_from_spec

from .common import DEPLOYMENT_SCOPE_CEILING, logger


def _resolve_frozen_scope(
    *,
    universe_ref: str,
    source_code: Optional[str] = None,
    frozen_params: Optional[Mapping[str, Any]] = None,
    ceiling: int = DEPLOYMENT_SCOPE_CEILING,
    custom_symbols: Optional[Sequence[str]] = None,
):
    """Resolve the scope frozen into a strategy version.

    The frozen version (not the live, editable source) decides which symbols a
    virtual paper run sees, so editing a strategy cannot silently change an
    already-running deployment.
    """
    mode, limit = scope_declaration_from_spec(source_code)
    if mode is None and limit is None and isinstance(frozen_params, Mapping):
        raw_mode = frozen_params.get("scope_mode")
        raw_limit = frozen_params.get("scope_limit")
        mode = str(raw_mode) if raw_mode not in (None, "") else None
        limit = raw_limit if raw_limit not in (None, "") else None
    return resolve_universe_scope(
        universe_ref=universe_ref,
        custom_symbols=custom_symbols,
        scope_mode=mode,
        scope_limit=limit,
        fallback_mode=SCOPE_MODE_LIMITED,
        fallback_limit=ceiling,
        ceiling=ceiling,
    )


def _frozen_universe_freshness_issues(
    prepared: Any,
    expected_symbols: Sequence[str],
    *,
    reference_date: str,
    max_stale_days: int,
) -> List[Dict[str, Any]]:
    """Return per-member closed-bar freshness gaps for the frozen universe."""
    try:
        reference = datetime.strptime(str(reference_date)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return [
            {
                "symbol": symbol,
                "latest_bar_date": None,
                "lag_days": None,
                "issue": "INVALID_REFERENCE_DATE",
            }
            for symbol in sorted({str(s).strip().upper() for s in expected_symbols if str(s).strip()})
        ]

    threshold = max(2, int(max_stale_days))
    issues: List[Dict[str, Any]] = []
    by_symbol = getattr(prepared, "ohlcv_by_symbol", {}) or {}
    normalized_frames = {str(symbol).upper(): frame for symbol, frame in by_symbol.items()}
    for symbol in sorted({str(s).strip().upper() for s in expected_symbols if str(s).strip()}):
        frame = normalized_frames.get(symbol)
        if frame is None or getattr(frame, "empty", True):
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": None,
                    "lag_days": None,
                    "issue": "MISSING_BARS",
                }
            )
            continue
        try:
            latest_text = max(str(value)[:10] for value in frame.index)
            latest_date = datetime.strptime(latest_text, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": None,
                    "lag_days": None,
                    "issue": "INVALID_BAR_DATE",
                }
            )
            continue
        lag_days = max(0, (reference - latest_date).days)
        if lag_days > threshold:
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": latest_text,
                    "lag_days": lag_days,
                    "issue": "STALE_BARS",
                }
            )
    return issues


def _fetch_bars_parallel(symbols: Sequence[str], *, period: str = "1y") -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    unique_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not unique_syms:
        return out

    def _one(sym: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(sym, period=period, interval="1d") or []
            return sym, bars
        except Exception as exc:
            logger.debug("Deployment bar fetch skipped for %s: %s", sym, exc)
            return sym, []

    with ThreadPoolExecutor(max_workers=min(8, len(unique_syms))) as pool:
        futs = [pool.submit(_one, s) for s in unique_syms]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out
