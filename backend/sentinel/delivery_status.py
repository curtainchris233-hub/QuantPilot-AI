"""Canonical outbound delivery states and legacy-history helpers."""

from __future__ import annotations

from typing import Optional

NOT_CONFIGURED = "NOT_CONFIGURED"
PENDING = "PENDING"
PROVIDER_ACCEPTED = "PROVIDER_ACCEPTED"
DELIVERED = "DELIVERED"
FAILED = "FAILED"

# Historical rows used SENT for a mixture of weak 2xx checks, fabricated ids and
# provider acceptance. They cannot be treated as verified acceptance on read.
LEGACY_SENT = "SENT"
LEGACY_SENT_UNVERIFIED = "LEGACY_SENT_UNVERIFIED"

CURRENT_STATUSES = frozenset(
    {
        NOT_CONFIGURED,
        PENDING,
        PROVIDER_ACCEPTED,
        DELIVERED,
        FAILED,
        LEGACY_SENT_UNVERIFIED,
    }
)
ACCEPTED_STATUSES = frozenset({PROVIDER_ACCEPTED, DELIVERED})


def normalize_delivery_status(
    status: Optional[str],
    *,
    provider_message_id: Optional[str] = None,
) -> str:
    """Return the current status, mapping only legacy history when necessary.

    ``provider_message_id`` is kept for call-site compatibility but never proves
    acceptance or delivery. Historical ``SENT`` rows remain explicitly unverified
    because older code also wrote them for ordinary 2xx responses and synthetic ids.
    """
    _ = provider_message_id
    normalized = str(status or "").strip().upper()
    if normalized == LEGACY_SENT:
        return LEGACY_SENT_UNVERIFIED
    if normalized in CURRENT_STATUSES:
        return normalized
    return normalized


def is_accepted_delivery(
    status: Optional[str],
    *,
    provider_message_id: Optional[str] = None,
) -> bool:
    """Whether a provider accepted the message (or a delivery receipt exists)."""
    return (
        normalize_delivery_status(
            status,
            provider_message_id=provider_message_id,
        )
        in ACCEPTED_STATUSES
    )
