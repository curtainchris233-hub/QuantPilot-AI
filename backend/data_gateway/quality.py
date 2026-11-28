from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
import math


class QualityStatus:
    REALTIME = "REALTIME"
    DELAYED = "DELAYED"
    EOD = "EOD"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


_VALID_STATUSES = {
    QualityStatus.REALTIME,
    QualityStatus.DELAYED,
    QualityStatus.EOD,
    QualityStatus.STALE,
    QualityStatus.UNAVAILABLE,
}

_STATUS_ALIASES = {
    "OK": QualityStatus.REALTIME,
    "LIVE": QualityStatus.REALTIME,
    "REALTIME": QualityStatus.REALTIME,
    "DELAYED": QualityStatus.DELAYED,
    "PARTIAL": QualityStatus.DELAYED,
    "EOD": QualityStatus.EOD,
    "STALE": QualityStatus.STALE,
    "DEGRADED_CACHED": QualityStatus.STALE,
    "CACHED": QualityStatus.STALE,
    "UNAVAILABLE": QualityStatus.UNAVAILABLE,
}


def normalize_quality_status(status: Optional[str]) -> str:
    """Map any status label to a canonical UPPERCASE QualityStatus."""
    if not isinstance(status, str):
        return QualityStatus.UNAVAILABLE
    key = status.strip().upper()
    if key in _VALID_STATUSES:
        return key
    return _STATUS_ALIASES.get(key, QualityStatus.DELAYED)


def assess_data_quality(data: Dict[str, Any], market_type: str = "US") -> str:
    """
    Validates market data integrity:
    - Rejects NaN/inf/<=0/bool prices
    - Checks freshness against market timestamps
    - Strictly forbids fake/synthesized quotes
    """
    price = data.get("price")
    if price is None or isinstance(price, bool) or not isinstance(price, (int, float)):
        return QualityStatus.UNAVAILABLE

    if math.isnan(price) or math.isinf(price) or price <= 0:
        return QualityStatus.UNAVAILABLE

    updated_at = data.get("updated_at")
    if not updated_at:
        return QualityStatus.DELAYED

    now_utc = datetime.now(timezone.utc)
    if isinstance(updated_at, str):
        try:
            dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except Exception:
            return QualityStatus.DELAYED
    elif isinstance(updated_at, datetime):
        dt = updated_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    else:
        return QualityStatus.DELAYED

    age_minutes = (now_utc - dt).total_seconds() / 60.0
    if age_minutes < 15:
        return QualityStatus.REALTIME
    elif age_minutes < 60 * 24 * 7:
        # If the market's regular session is currently closed and the quote is from the latest
        # completed session, classify honestly as EOD (收盘) rather than DELAYED (延迟).
        try:
            from services.market_calendar import get_live_market_session, market_for_symbol_market

            mkt_code = (
                market_for_symbol_market(market_type)
                if str(market_type or "").islower()
                else str(market_type or "US").upper()
            )
            if mkt_code in ("US", "HK", "CN"):
                sess = get_live_market_session(mkt_code, now_utc=now_utc)
                if not sess.get("is_open"):
                    last_comp = sess.get("last_completed_session")
                    tz_str = sess.get("timezone") or "America/New_York"
                    quote_local_date = dt.astimezone(ZoneInfo(tz_str)).date().isoformat()
                    if last_comp and quote_local_date >= last_comp:
                        return QualityStatus.EOD
        except Exception:
            pass
        if age_minutes < 60 * 24:
            return QualityStatus.DELAYED
        return QualityStatus.EOD
    else:
        return QualityStatus.STALE


def assess_bar_series_quality(
    bars: List[Dict[str, Any]],
    tz_name: str = "America/New_York",
    from_db_cache: bool = False,
) -> str:
    """Assess UPPERCASE QualityStatus for a daily/resampled OHLCV bar series."""
    if not bars:
        return QualityStatus.UNAVAILABLE
    if from_db_cache:
        return QualityStatus.STALE
    try:
        latest_str = str(bars[-1].get("date", ""))[:10]
        latest_date = date.fromisoformat(latest_str)
        today_local = datetime.now(ZoneInfo(tz_name)).date()
        age_days = (today_local - latest_date).days
        if age_days > 7:
            return QualityStatus.STALE
        return QualityStatus.EOD
    except Exception:
        return QualityStatus.EOD

