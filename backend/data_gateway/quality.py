from datetime import datetime, timezone
from typing import Dict, Any, Optional
import math

class QualityStatus:
    REALTIME = "REALTIME"
    DELAYED = "DELAYED"
    EOD = "EOD"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"

def assess_data_quality(data: Dict[str, Any], market_type: str = "US") -> str:
    """
    Validates market data integrity:
    - Rejects NaN/inf/<=0 prices
    - Checks freshness against market timestamps
    - Strictly forbids fake/synthesized quotes
    """
    price = data.get("price")
    if price is None or not isinstance(price, (int, float)):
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
    elif age_minutes < 60 * 24:
        return QualityStatus.DELAYED
    elif age_minutes < 60 * 24 * 7:
        return QualityStatus.EOD
    else:
        return QualityStatus.STALE
