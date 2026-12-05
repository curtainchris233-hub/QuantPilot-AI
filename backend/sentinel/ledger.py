import re
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from models.alert import AlertLedger
from sentinel.delivery_status import PROVIDER_ACCEPTED, is_accepted_delivery

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_TOKEN_RE = re.compile(r"(Bearer\s+\S+|token=\S+|key=\S+)", re.IGNORECASE)


def sanitize_error_message(raw: str) -> str:
    """Remove any URLs or auth tokens before logging or persisting alert errors."""
    cleaned = _URL_RE.sub("[REDACTED_URL]", raw or "")
    cleaned = _TOKEN_RE.sub("[REDACTED_SECRET]", cleaned)
    return cleaned[:250]


def build_dedupe_key(
    market_date: str, symbol: str, alert_type: str, channel: str
) -> str:
    """Build canonical `<MARKET_DATE>:<SYMBOL>:<ALERT_TYPE>:<CHANNEL>` dedupe key."""
    return (
        f"{market_date.strip()}:"
        f"{symbol.strip().upper()}:"
        f"{alert_type.strip().upper()}:"
        f"{channel.strip().lower()}"
    )


# A PENDING slot older than this is treated as a crashed in-flight send and may be reclaimed.
STALE_PENDING_SECONDS = 600


def _is_stale_pending(record: AlertLedger, now: Optional[datetime] = None) -> bool:
    ref = getattr(record, "updated_at", None) or record.created_at
    if ref is None:
        return True
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    cur = now or datetime.now(timezone.utc)
    return (cur - ref).total_seconds() >= STALE_PENDING_SECONDS


class AlertLedgerService:
    """Database-backed idempotent ledger for outbound Sentinel alerts."""

    @staticmethod
    def claim_slot(
        db: Session,
        market_date: str,
        symbol: str,
        alert_type: str,
        channel: str,
        title: str,
        payload_summary: str,
    ) -> Tuple[bool, Optional[AlertLedger]]:
        """Claim an idempotent dispatch slot.

        Returns `(True, record)` if the caller should proceed to send, or
        `(False, existing_record)` if already sent or in-flight.
        """
        dedupe_key = build_dedupe_key(market_date, symbol, alert_type, channel)
        existing = db.query(AlertLedger).filter_by(dedupe_key=dedupe_key).first()
        if existing is not None:
            if is_accepted_delivery(existing.status):
                return False, existing
            if existing.status == "PENDING" and not _is_stale_pending(existing):
                return False, existing
            # Retry previously FAILED (or crashed/stale PENDING) slot without creating a duplicate row
            existing.status = "PENDING"
            existing.title = title[:256]
            existing.payload_summary = payload_summary
            existing.error_message = None
            existing.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(existing)
            return True, existing

        record = AlertLedger(
            dedupe_key=dedupe_key,
            market_date=market_date.strip(),
            symbol=symbol.strip().upper(),
            alert_type=alert_type.strip().upper(),
            channel=channel.strip().lower(),
            status="PENDING",
            title=title[:256],
            payload_summary=payload_summary,
        )
        db.add(record)
        try:
            db.commit()
            db.refresh(record)
            return True, record
        except IntegrityError:
            db.rollback()
            existing = db.query(AlertLedger).filter_by(dedupe_key=dedupe_key).first()
            return False, existing

    @staticmethod
    def mark_provider_accepted(db: Session, record: AlertLedger) -> None:
        record.status = PROVIDER_ACCEPTED
        record.sent_at = datetime.now(timezone.utc)
        record.error_message = None
        db.commit()

    @staticmethod
    def mark_failed(db: Session, record: AlertLedger, error_message: str) -> None:
        record.status = "FAILED"
        record.error_message = sanitize_error_message(error_message)
        db.commit()

    @staticmethod
    def list_recent(db: Session, limit: int = 50) -> List[AlertLedger]:
        return (
            db.query(AlertLedger)
            .order_by(AlertLedger.id.desc())
            .limit(limit)
            .all()
        )
