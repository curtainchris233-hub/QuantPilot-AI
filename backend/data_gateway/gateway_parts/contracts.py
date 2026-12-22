"""Volume normalization, data quality and source provenance."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from data_gateway.bar_validation import validate_bar_series
from data_gateway.contracts import normalize_data_time
from data_gateway.freshness import assess_bar_freshness, infer_interval_from_bars
from data_gateway.providers import cn_tencent_volume_multiplier, safe_float
from data_gateway.quality import QualityStatus


def normalize_tencent_a_share_bars(
    bars: Sequence[Dict[str, Any]],
    ident: Dict[str, str],
    *,
    raw_unit: str = "lots",
) -> List[Dict[str, Any]]:
    """Convert Tencent A-share volume from lots (手) × 100 -> shares (股) idempotently.

    Respects ``cn_tencent_volume_multiplier(ident)``:
      - Regular A-shares (SH/SZ/BJ main, ChiNext, ETFs): ``100.0`` (lots -> shares)
      - STAR Market equities (688xxx/689xxx): ``1.0`` (Tencent already reports shares)
      - Non-A-share markets (HK/US): ``1.0`` (1:1 shares)

    Bars already tagged ``volume_unit == "shares"`` are never multiplied a second time.
    """
    mult = float(cn_tencent_volume_multiplier(ident))
    unit_hint = str(raw_unit or "lots").strip().lower()
    normalized: List[Dict[str, Any]] = []
    for raw_bar in bars:
        bar = dict(raw_bar)
        existing_unit = str(bar.get("volume_unit") or "").strip().lower()
        vol = safe_float(bar.get("volume"))
        if vol is not None and vol >= 0.0:
            should_scale = (
                mult != 1.0
                and existing_unit != "shares"
                and (existing_unit == "lots" or unit_hint == "lots")
            )
            if should_scale:
                bar["volume"] = round(vol * mult, 8)
            else:
                bar["volume"] = vol
        bar["volume_unit"] = "shares"
        normalized.append(bar)
    return normalized


def detect_tencent_volume_unit_anomaly(
    tencent_volume_shares: float,
    reference_volume_shares: float,
) -> bool:
    """Return True if Tencent and reference volumes diverge by ~100x (lot/share unit mismatch)."""
    tv = safe_float(tencent_volume_shares)
    rv = safe_float(reference_volume_shares)
    if tv is None or rv is None or tv <= 0.0 or rv <= 0.0:
        return False
    ratio = tv / rv
    return ratio <= 0.02 or ratio >= 50.0


def tag_fred_macro_compliance(payload: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Enforce ADR-05 FRED copyright & non-training compliance tags on any FRED macro output."""
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    out["copyright_class"] = "THIRD_PARTY_RESTRICTED"
    out["ai_training_allowed"] = False
    out["research_scope"] = "LOCAL_NON_TRAINING_ONLY"
    return out


def _contract_status_for_quality(quality_status: Any) -> str:
    quality = str(quality_status or "").strip().upper()
    if quality == QualityStatus.UNAVAILABLE:
        return "UNAVAILABLE"
    if quality == "STALE":
        return "STALE"
    if quality == "DELAYED":
        return "DELAYED"
    if quality in ("INVALID", "INVALID_PAYLOAD"):
        return "INVALID_PAYLOAD"
    return "OK"


def _data_time_from_bars(bars: List[Dict[str, Any]]) -> Any:
    if not bars:
        return None
    last = bars[-1]
    for key in ("time", "datetime", "date", "label"):
        value = last.get(key)
        if value is not None and value != "":
            return value
    return None


def _attach_quote_contract(
    quote: Dict[str, Any],
    *,
    market: str,
    currency: str,
    data_time: Any = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    out = dict(quote)
    out["market"] = out.get("market") or market
    out["currency"] = out.get("currency") or currency
    if "source" not in out:
        out["source"] = "none"
    if "fetched_at" not in out:
        out["fetched_at"] = out.get("updated_at") or datetime.now(timezone.utc).isoformat()
    out["data_time"] = normalize_data_time(
        out.get("data_time") or data_time or out.get("updated_at")
    )
    if "status" not in out:
        out["status"] = status or _contract_status_for_quality(out.get("quality_status"))
    return out


def _attach_provenance_contract(
    provenance: Dict[str, Any],
    *,
    bars: List[Dict[str, Any]],
    market: str,
    currency: str,
    data_time: Any = None,
    status: Optional[str] = None,
    interval: Optional[str] = None,
) -> Dict[str, Any]:
    out = dict(provenance)
    out["market"] = out.get("market") or market
    out["currency"] = out.get("currency") or currency
    out.setdefault("source", "none")
    out.setdefault("fetched_at", datetime.now(timezone.utc).isoformat())
    out["data_time"] = normalize_data_time(
        data_time
        if data_time is not None
        else (_data_time_from_bars(bars) or out.get("data_time"))
    )
    fresh_interval = interval or out.get("interval") or (
        infer_interval_from_bars(bars) if bars else None
    )
    freshness: Optional[Dict[str, Any]] = None
    if fresh_interval:
        try:
            freshness = assess_bar_freshness(
                bars,
                market=out.get("market") or market,
                interval=fresh_interval,
            )
        except Exception:  # freshness must never break a data response
            freshness = None
    if freshness is not None:
        out["interval"] = fresh_interval
        out["is_stale"] = bool(freshness.get("is_stale"))
        out["expected_latest"] = freshness.get("expected_latest")
        out["actual_latest"] = freshness.get("actual_latest")
        out["freshness"] = freshness
    # 零成交量且 OHLC 完全相同的"结算打印"根数：让调用方知道序列里有多少根不是真实成交。
    if bars:
        out["synthetic_close_count"] = sum(
            1 for bar in bars if isinstance(bar, dict) and bar.get("synthetic_close")
        )
    if status is None:
        if not bars:
            status = "UNAVAILABLE"
        else:
            status = _contract_status_for_quality(out.get("quality_status"))
    out["status"] = status
    return out


def _downgrade_stale_quality(
    provenance: Dict[str, Any],
    bars: List[Dict[str, Any]],
    *,
    market: str,
    interval: Optional[str] = None,
) -> Dict[str, Any]:
    """Mark a cached/derived series STALE when it is older than the last closed bar.

    Only called on paths that serve previously persisted data, so a live response
    keeps its own quality label.
    """
    if not bars:
        return provenance
    try:
        verdict = assess_bar_freshness(bars, market=market, interval=interval)
    except Exception:
        return provenance
    if verdict.get("is_stale"):
        provenance["quality_status"] = QualityStatus.STALE
        provenance["status"] = "STALE"
    return provenance


def _strict_gateway_bars(
    bars: List[Dict[str, Any]],
    *,
    interval: str,
    ident: Dict[str, str],
    require_closed: bool,
) -> tuple[List[Dict[str, Any]], Dict[str, Any], str]:
    validation = validate_bar_series(
        bars,
        interval=interval,
        market=ident.get("market"),
        timezone_name=ident.get("timezone") or "UTC",
        require_closed=require_closed,
    )
    if not validation.valid_bars:
        status = "EMPTY" if validation.total_bars == 0 else "INVALID_PAYLOAD"
    elif validation.rejections:
        status = "PARTIAL"
    else:
        status = "OK"
    return validation.valid_bars, validation.metadata(), status
