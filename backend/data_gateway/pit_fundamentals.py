"""Point-in-Time (PIT) disclosure & availability guard for financial fundamentals (v4.5 B02 / A12).

Enforces two non-negotiable invariants from Manual v1.1 §5.1 & §8.3:
1. Missing / unavailable / PIT-excluded metrics MUST be represented as ``None`` (JSON ``null``),
   NEVER coerced to ``0`` or ``0.0`` (while genuine reported ``0.0`` values are preserved).
2. Historical / ``as_of_utc`` evaluations MUST exclude any fundamental snapshot whose
   ``available_at_utc`` (or ``disclosed_at_utc``) is later than the evaluation cutoff, or lacks
   verifiable availability on or before ``as_of_utc``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Dict, Optional, Tuple

FUNDAMENTAL_METRIC_KEYS: Tuple[str, ...] = (
    "sector",
    "industry",
    "market_cap",
    "pe_ttm",
    "forward_pe",
    "pb",
    "ps_ttm",
    "ev_ebitda",
    "peg_ratio",
    "roe",
    "gross_margin",
    "operating_margin",
    "revenue_growth_yoy",
    "earnings_growth_yoy",
    "debt_to_equity",
    "current_ratio",
    "free_cash_flow",
    "total_revenue",
    "fcf_to_revenue",
    "dividend_yield",
    "beta",
    "next_earnings_days",
)

_STRING_METRIC_KEYS = frozenset({"sector", "industry"})
_INT_METRIC_KEYS = frozenset({"next_earnings_days"})


def parse_utc_datetime(
    ts: Any,
    *,
    end_of_day_if_date: bool = False,
) -> Optional[datetime]:
    """Parse datetime or ISO-8601 string into timezone-aware UTC datetime."""
    if ts is None:
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    raw = str(ts).strip()
    if not raw:
        return None
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        suffix = "T23:59:59+00:00" if end_of_day_if_date else "T00:00:00+00:00"
        raw = f"{raw}{suffix}"
    elif raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_utc_iso(ts: Any, *, end_of_day_if_date: bool = False) -> Optional[str]:
    dt = parse_utc_datetime(ts, end_of_day_if_date=end_of_day_if_date)
    return dt.isoformat() if dt is not None else None


def to_naive_utc(ts: Any) -> Optional[datetime]:
    dt = parse_utc_datetime(ts)
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _sanitize_metric_value(key: str, val: Any) -> Any:
    if val is None:
        return None
    if key in _STRING_METRIC_KEYS:
        s = str(val).strip()
        return s if s else None
    if isinstance(val, bool):
        return None
    if key in _INT_METRIC_KEYS:
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(f):
            return None
        return int(round(f))
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def attach_pit_metadata(
    snapshot: Dict[str, Any],
    *,
    disclosed_at_utc: Any = None,
    available_at_utc: Any = None,
) -> Dict[str, Any]:
    """Attach canonical disclosed_at_utc / available_at_utc metadata and sanitize NaN/Inf -> None."""
    out = dict(snapshot)
    prov = dict(out.get("provenance") or {})

    for k in FUNDAMENTAL_METRIC_KEYS:
        if k in out:
            out[k] = _sanitize_metric_value(k, out.get(k))

    disc_dt = parse_utc_datetime(
        disclosed_at_utc
        if disclosed_at_utc is not None
        else (out.get("disclosed_at_utc") or prov.get("disclosed_at_utc"))
    )
    avail_dt = parse_utc_datetime(
        available_at_utc
        if available_at_utc is not None
        else (out.get("available_at_utc") or prov.get("available_at_utc"))
    )

    if disc_dt is not None and avail_dt is not None:
        if avail_dt < disc_dt:
            avail_dt = disc_dt
    elif avail_dt is None and disc_dt is not None:
        avail_dt = disc_dt
    elif avail_dt is None:
        mkt = str(out.get("market") or "").lower()
        q_status = str(prov.get("quality_status") or "").upper()
        if mkt != "crypto" and q_status != "UNAVAILABLE":
            avail_dt = parse_utc_datetime(prov.get("fetched_at"))

    disc_iso = disc_dt.isoformat() if disc_dt is not None else None
    avail_iso = avail_dt.isoformat() if avail_dt is not None else None

    out["disclosed_at_utc"] = disc_iso
    out["available_at_utc"] = avail_iso
    prov["disclosed_at_utc"] = disc_iso
    prov["available_at_utc"] = avail_iso

    mkt_lower = str(out.get("market") or "").lower()
    q_upper = str(prov.get("quality_status") or "").upper()
    default_status = (
        "NOT_APPLICABLE_CRYPTO"
        if mkt_lower == "crypto"
        else ("UNAVAILABLE" if q_upper == "UNAVAILABLE" else "LIVE_LATEST")
    )
    out.setdefault("pit_filtered", False)
    out.setdefault("pit_status", default_status)
    prov.setdefault("pit_filtered", bool(out["pit_filtered"]))
    prov.setdefault("pit_status", out["pit_status"])
    out["provenance"] = prov
    return out


def validate_as_of_utc(as_of_utc: Optional[Any]) -> Optional[str]:
    """Validate optional as_of_utc cutoff; return normalized ISO-8601 UTC string or None."""
    if as_of_utc is None:
        return None
    if isinstance(as_of_utc, str) and as_of_utc.strip() == "":
        raise ValueError(f"Invalid as_of_utc timestamp: {as_of_utc!r}")
    cutoff_dt = parse_utc_datetime(as_of_utc, end_of_day_if_date=True)
    if cutoff_dt is None:
        raise ValueError(f"Invalid as_of_utc timestamp: {as_of_utc!r}")
    return cutoff_dt.isoformat()


def apply_fundamentals_pit_guard(
    snapshot: Optional[Dict[str, Any]],
    as_of_utc: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """Enforce point-in-time cutoff on a fundamentals snapshot without ever coercing None to 0."""
    cutoff_iso = validate_as_of_utc(as_of_utc)
    if not isinstance(snapshot, dict):
        return snapshot

    out = attach_pit_metadata(snapshot)
    if cutoff_iso is None:
        return out

    cutoff_dt = parse_utc_datetime(cutoff_iso)
    assert cutoff_dt is not None
    prov = dict(out.get("provenance") or {})
    out["as_of_utc"] = cutoff_iso
    prov["as_of_utc"] = cutoff_iso

    q_upper = str(prov.get("quality_status") or out.get("quality_status") or "").upper()
    src_lower = str(prov.get("source") or out.get("source") or "").strip().lower()
    has_any_metric = any(out.get(k) is not None for k in FUNDAMENTAL_METRIC_KEYS)
    if q_upper == "UNAVAILABLE" or (src_lower in ("none", "unavailable") and not has_any_metric):
        for k in FUNDAMENTAL_METRIC_KEYS:
            out[k] = None
        out["pit_filtered"] = False
        out["pit_status"] = "UNAVAILABLE"
        prov["quality_status"] = "UNAVAILABLE"
        prov["pit_filtered"] = False
        prov["pit_status"] = "UNAVAILABLE"
        out["provenance"] = prov
        return out

    mkt_lower = str(out.get("market") or "").lower()
    disc_dt = parse_utc_datetime(out.get("disclosed_at_utc"))
    avail_dt = parse_utc_datetime(out.get("available_at_utc"))
    candidates = [dt for dt in (disc_dt, avail_dt) if dt is not None]
    effective_avail = (
        max(candidates)
        if candidates
        else parse_utc_datetime(prov.get("fetched_at"))
    )

    if mkt_lower == "crypto":
        if effective_avail is None or effective_avail > cutoff_dt:
            out["market_cap"] = None
            out["beta"] = None
        out["pit_filtered"] = False
        out["pit_status"] = "NOT_APPLICABLE_CRYPTO"
        prov["pit_filtered"] = False
        prov["pit_status"] = "NOT_APPLICABLE_CRYPTO"
        out["provenance"] = prov
        return out

    if effective_avail is None or effective_avail > cutoff_dt:
        for k in FUNDAMENTAL_METRIC_KEYS:
            out[k] = None
        out["pit_filtered"] = True
        out["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["pit_filtered"] = True
        prov["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["quality_status"] = "PIT_FILTERED"
    else:
        out["pit_filtered"] = False
        out["pit_status"] = "PIT_PASS"
        prov["pit_filtered"] = False
        prov["pit_status"] = "PIT_PASS"

    out["provenance"] = prov
    return out


enforce_fundamentals_pit = apply_fundamentals_pit_guard

