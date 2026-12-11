"""S3-C2: Resend delivery receipts must advance the daily-report ledger too.

The webhook receiver used to update only `notification_deliveries`; `daily_report_deliveries`
stayed at PROVIDER_ACCEPTED/SENT forever, so "受理≠送达" could not be proven for the daily
research report. This module applies the same receipt to both ledgers, with explicit
monotonic ranking (a delayed/out-of-order event never regresses a delivered row) and
bounce/complaint stamped as FAILED with a reason.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict

logger = logging.getLogger(__name__)

# Monotonic daily-report delivery status ranks (higher = further in the delivery lifecycle).
_DAILY_STATUS_RANK = {
    "NOT_CONFIGURED": 0,
    "PENDING": 1,
    "SENT": 2,
    "DELIVERED": 3,
}


def _map_daily_status(event_type: str, mapped_status: str) -> Dict[str, Any]:
    et = str(event_type or "").strip().lower()
    status = str(mapped_status or "").strip().upper()
    if et == "email.delivered" or status == "DELIVERED":
        return {"status": "DELIVERED", "error_detail": None, "terminal_failure": False}
    if et in ("email.bounced", "email.complained") or status in ("BOUNCED", "COMPLAINED"):
        return {
            "status": "FAILED",
            "error_detail": f"RESEND_{status or et.upper()}: provider receipt reported {et or status}",
            "terminal_failure": True,
        }
    if status == "PROVIDER_ACCEPTED":
        return {"status": "SENT", "error_detail": None, "terminal_failure": False}
    return {"status": "", "error_detail": None, "terminal_failure": False}


def apply_resend_receipt(
    db,
    *,
    provider_message_id: str,
    mapped_status: str,
    event_type: str = "",
) -> Dict[str, Any]:
    """Apply one signed Resend receipt to `daily_report_deliveries`.

    Returns counts; never raises for a missing/unknown row (provider webhook must ack).
    """
    from models.signal import DailyReportDelivery

    msg_id = str(provider_message_id or "").strip()
    if not msg_id:
        return {"updated_rows": 0, "skipped_regression": 0, "reason": "MISSING_PROVIDER_MESSAGE_ID"}
    mapped = _map_daily_status(event_type, mapped_status)
    target = mapped["status"]
    if not target:
        return {"updated_rows": 0, "skipped_regression": 0, "reason": "UNSUPPORTED_EVENT_TYPE"}

    rows = (
        db.query(DailyReportDelivery)
        .filter(DailyReportDelivery.provider_message_id == msg_id)
        .all()
    )
    updated = 0
    skipped = 0
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for row in rows:
        current = str(row.status or "PENDING").upper()
        target_rank = _DAILY_STATUS_RANK.get(target)
        current_rank = _DAILY_STATUS_RANK.get(current)
        if mapped["terminal_failure"]:
            # Bounce/complaint is terminal and may override SENT/DELIVERED.
            if current == "FAILED":
                skipped += 1
                continue
        elif target_rank is not None and current_rank is not None and target_rank <= current_rank:
            skipped += 1
            continue
        row.status = target
        row.error_detail = mapped["error_detail"]
        row.updated_at = now
        updated += 1
    return {
        "updated_rows": updated,
        "skipped_regression": skipped,
        "target_status": target,
        "matched_rows": len(rows),
    }
