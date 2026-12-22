"""Stable classification for market-data provider failures.

The health ledger intentionally keeps a cumulative error counter for forensic
history.  That counter is not a current error rate, so API consumers need a
separate classification of the most recent failure and an explicit
``is_current_failure`` flag.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping, Optional


FAULT_RATE_LIMITED = "RATE_LIMITED"
FAULT_PERMISSION_DENIED = "PERMISSION_DENIED"
FAULT_AUTH_REQUIRED = "AUTH_REQUIRED"
FAULT_TIMEOUT = "TIMEOUT"
FAULT_EMPTY_RESPONSE = "EMPTY_RESPONSE"
FAULT_UPSTREAM_5XX = "UPSTREAM_5XX"
FAULT_NETWORK = "NETWORK"
FAULT_INVALID_PAYLOAD = "INVALID_PAYLOAD"
FAULT_UNKNOWN = "UNKNOWN"

_FAULT_LABELS = {
    FAULT_RATE_LIMITED: "上游限流",
    FAULT_PERMISSION_DENIED: "无行情权限",
    FAULT_AUTH_REQUIRED: "凭据缺失或失效",
    FAULT_TIMEOUT: "请求超时",
    FAULT_EMPTY_RESPONSE: "空响应",
    FAULT_UPSTREAM_5XX: "上游服务异常",
    FAULT_NETWORK: "网络连接异常",
    FAULT_INVALID_PAYLOAD: "响应格式异常",
    FAULT_UNKNOWN: "未分类异常",
}

_RETRYABLE = {
    FAULT_RATE_LIMITED,
    FAULT_TIMEOUT,
    FAULT_UPSTREAM_5XX,
    FAULT_NETWORK,
    FAULT_UNKNOWN,
}

_SECRET_PATTERNS = (
    re.compile(r"(?i)(bearer\s+)[a-z0-9._~+/=-]+"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)=)[^&\s]+"),
    re.compile(r"(?i)(https?://[^/\s:]+:)[^@\s/]+@"),
)


def sanitize_failure_detail(details: Any, *, limit: int = 512) -> Optional[str]:
    """Return a bounded diagnostic string with common credential shapes removed."""
    if details is None:
        return None
    text = str(details).strip()
    if not text:
        return None
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda match: match.group(1) + "[REDACTED]", text)
    return text[: max(1, int(limit))]


def is_rate_limited(details: Any) -> bool:
    """Handle HTTP status, exception types such as YFRateLimitError and plain diagnostics."""
    response = getattr(details, "response", None)
    if getattr(response, "status_code", None) == 429 or getattr(details, "status_code", None) == 429:
        return True
    message = f"{type(details).__name__} {details}".lower()
    return any(token in message for token in ("429", "too many requests", "rate limit", "ratelimit", "限流"))


def classify_provider_fault(details: Any) -> Optional[str]:
    """Map one recorded provider error to a stable, non-secret fault class."""
    if is_rate_limited(details):
        return FAULT_RATE_LIMITED
    text = sanitize_failure_detail(details, limit=2048)
    if not text:
        return FAULT_UNKNOWN
    low = text.lower()
    if "403" in low or "forbidden" in low or "permission denied" in low or "无权限" in text:
        return FAULT_PERMISSION_DENIED
    if (
        "401" in low
        or "407" in low
        or "unauthorized" in low
        or "api key" in low
        or "credential" in low
        or "凭据" in text
    ):
        return FAULT_AUTH_REQUIRED
    if (
        "timeout" in low
        or "timed out" in low
        or "timedout" in low
        or "超时" in text
    ):
        return FAULT_TIMEOUT
    if (
        "empty" in low
        or "no usable" in low
        or "returned none" in low
        or "零条" in text
        or "空响应" in text
    ):
        return FAULT_EMPTY_RESPONSE
    if any(code in low for code in ("500", "502", "503", "504")) or "upstream error" in low:
        return FAULT_UPSTREAM_5XX
    if (
        "connection" in low
        or "connect" in low
        or "dns" in low
        or "network" in low
        or "unreachable" in low
        or "连接" in text
    ):
        return FAULT_NETWORK
    if (
        "invalid payload" in low
        or "parse" in low
        or "json" in low
        or "schema" in low
        or "格式" in text
    ):
        return FAULT_INVALID_PAYLOAD
    return FAULT_UNKNOWN


def _parse_iso(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _age_seconds(value: Any, now: datetime) -> Optional[float]:
    parsed = _parse_iso(value)
    if parsed is None:
        return None
    return round(max(0.0, (now - parsed).total_seconds()), 1)


def describe_provider_health(
    *,
    source: str,
    status: Any,
    details: Any,
    error_count: Any = 0,
    last_sync: Any = None,
    live_state: Optional[Mapping[str, Any]] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Build a public-safe provider health projection.

    ``error_count`` is always labelled cumulative.  The only signal treated as a
    current failure is the provider's latest recorded status.
    """
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    status_upper = str(status or "").strip().upper()
    healthy = status_upper in {"HEALTHY", "OK", "ONLINE"}
    failure = None if healthy else classify_provider_fault(details)
    live = dict(live_state or {})
    last_success = live.get("last_success_at")
    last_failure = live.get("last_failure_at")
    cooldown_remaining = live.get("cooldown_remaining_s")
    if not healthy and last_failure is None:
        last_failure = last_sync
    if healthy and last_success is None:
        last_success = last_sync

    safe_detail = None if healthy else sanitize_failure_detail(details)
    current_wording = (
        "最近一次请求成功"
        if healthy
        else f"最近一次请求失败：{_FAULT_LABELS.get(failure, _FAULT_LABELS[FAULT_UNKNOWN])}"
    )
    return {
        "source": source,
        "status": str(status or "UNKNOWN").upper(),
        "current_state": "available" if healthy else ("unknown" if not safe_detail else "degraded"),
        "is_current_failure": not healthy,
        "fault_class": failure,
        "fault_label_zh": None if healthy else _FAULT_LABELS.get(failure, _FAULT_LABELS[FAULT_UNKNOWN]),
        "retryable": None if healthy else bool(failure in _RETRYABLE),
        "cooldown_remaining_s": (
            round(float(cooldown_remaining), 1)
            if cooldown_remaining is not None
            else None
        ),
        "last_success": last_success,
        "last_failure": last_failure,
        "last_success_age_seconds": _age_seconds(last_success, now_utc),
        "last_failure_age_seconds": _age_seconds(last_failure, now_utc),
        "error_count": max(0, int(error_count or 0)),
        "error_count_is_cumulative": True,
        "cumulative_error_count_note_zh": "累计错误次数只用于历史诊断，不代表当前错误率。",
        "message_zh": current_wording,
        "details": safe_detail,
    }
