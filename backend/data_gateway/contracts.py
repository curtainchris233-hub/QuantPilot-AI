"""Unified data-result and error contract for the data gateway.

Every adapter result, including failures, must carry the same six top-level
fields:

``source``, ``data_time``, ``fetched_at``, ``currency``, ``market``, ``status``

The helper is intentionally dependency-free so it can be used by offline
fixture tests and failure-injection tests without touching a provider.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional


STATUS_OK = "OK"
STATUS_PARTIAL = "PARTIAL"
STATUS_EMPTY = "EMPTY"
STATUS_UNSUPPORTED = "UNSUPPORTED"
STATUS_DENIED = "DENIED"
STATUS_RATE_LIMITED = "RATE_LIMITED"
STATUS_FORBIDDEN = "FORBIDDEN"
STATUS_AUTH_REQUIRED = "AUTH_REQUIRED"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_UPSTREAM_ERROR = "UPSTREAM_ERROR"
STATUS_UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
STATUS_INVALID_PAYLOAD = "INVALID_PAYLOAD"
STATUS_UNAVAILABLE = "UNAVAILABLE"
STATUS_STALE = "STALE"
STATUS_DELAYED = "DELAYED"

VALID_STATUSES = frozenset(
    {
        STATUS_OK,
        STATUS_PARTIAL,
        STATUS_EMPTY,
        STATUS_UNSUPPORTED,
        STATUS_DENIED,
        STATUS_RATE_LIMITED,
        STATUS_FORBIDDEN,
        STATUS_AUTH_REQUIRED,
        STATUS_TIMEOUT,
        STATUS_UPSTREAM_ERROR,
        STATUS_UPSTREAM_UNAVAILABLE,
        STATUS_INVALID_PAYLOAD,
        STATUS_UNAVAILABLE,
        STATUS_STALE,
        STATUS_DELAYED,
    }
)

REQUIRED_CONTRACT_FIELDS = (
    "source",
    "data_time",
    "fetched_at",
    "currency",
    "market",
    "status",
)


class UpstreamHTTPError(RuntimeError):
    """Provider/HTTP failure that can be mapped to a stable contract status."""

    def __init__(
        self,
        status_code: int,
        message: str = "",
        *,
        retry_after: Optional[float] = None,
    ) -> None:
        self.status_code = int(status_code)
        self.retry_after = retry_after
        super().__init__(message or f"Upstream HTTP {self.status_code}")


class DataContractError(ValueError):
    """Raised when a result cannot satisfy the mandatory data contract."""

    def __init__(self, message: str, *, fields: Optional[Mapping[str, Any]] = None) -> None:
        self.fields = dict(fields or {})
        super().__init__(message)


def utc_now_iso(now_utc: Optional[datetime] = None) -> str:
    dt = now_utc or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_data_time(value: Any) -> Optional[str]:
    """Normalize a provider timestamp to ISO-8601 UTC when it is parseable."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return f"{value.isoformat()}T00:00:00Z"
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def build_data_result(
    *,
    source: Optional[str],
    market: Optional[str],
    currency: Optional[str],
    data_time: Any = None,
    status: str = STATUS_OK,
    data: Any = None,
    error: Optional[Mapping[str, Any]] = None,
    fetched_at: Optional[str] = None,
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Build and validate a successful/partial/error data envelope."""
    result: Dict[str, Any] = {
        "source": source,
        "data_time": normalize_data_time(data_time),
        "fetched_at": fetched_at or utc_now_iso(now_utc),
        "currency": currency,
        "market": market,
        "status": str(status or "").strip().upper(),
        "data": data,
        "error": dict(error) if isinstance(error, Mapping) else None,
        "source_version": source_version,
        "metadata": dict(metadata) if isinstance(metadata, Mapping) else {},
    }
    validate_data_contract(result)
    return result


def build_error_result(
    *,
    source: Optional[str],
    market: Optional[str],
    currency: Optional[str],
    status: str,
    code: str,
    message: str,
    data_time: Any = None,
    retryable: bool = False,
    http_status: Optional[int] = None,
    retry_after: Optional[float] = None,
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    fetched_at: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    error: Dict[str, Any] = {
        "code": str(code or "UPSTREAM_ERROR"),
        "message": str(message or "Upstream data unavailable"),
        "retryable": bool(retryable),
    }
    if http_status is not None:
        error["http_status"] = int(http_status)
    if retry_after is not None:
        error["retry_after"] = float(retry_after)
    result = build_data_result(
        source=source,
        market=market,
        currency=currency,
        data_time=data_time,
        status=status,
        data=None,
        error=error,
        fetched_at=fetched_at,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )
    result["ok"] = False
    return result


def ok_result(
    *,
    source: str,
    market: str,
    currency: str,
    data: Any,
    data_time: Any = None,
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    status: str = STATUS_OK,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    result = build_data_result(
        source=source,
        market=market,
        currency=currency,
        data_time=data_time,
        status=status,
        data=data,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )
    result["ok"] = status in (STATUS_OK, STATUS_PARTIAL)
    return result


def denied_result(
    *,
    source: str,
    market: Optional[str],
    currency: Optional[str],
    code: str,
    message: str,
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    return build_error_result(
        source=source,
        market=market,
        currency=currency,
        status=STATUS_DENIED,
        code=code,
        message=message,
        retryable=False,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )


def unsupported_result(
    *,
    source: Optional[str],
    market: Optional[str],
    currency: Optional[str],
    code: str,
    message: str,
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    return build_error_result(
        source=source,
        market=market,
        currency=currency,
        status=STATUS_UNSUPPORTED,
        code=code,
        message=message,
        retryable=False,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )


def error_result_from_exception(
    exc: BaseException,
    *,
    source: str,
    market: Optional[str],
    currency: Optional[str],
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Map provider exceptions to stable fault-injection-friendly statuses."""
    message = str(exc).strip() or exc.__class__.__name__
    name = exc.__class__.__name__.lower()
    http_status: Optional[int] = getattr(exc, "status_code", None)
    retry_after: Optional[float] = getattr(exc, "retry_after", None)

    if isinstance(exc, UpstreamHTTPError):
        http_status = exc.status_code
    if http_status is not None:
        try:
            http_status = int(http_status)
        except (TypeError, ValueError):
            http_status = None

    if http_status == 429:
        status = STATUS_RATE_LIMITED
        code = "UPSTREAM_RATE_LIMITED"
        retryable = True
    elif http_status == 403:
        status = STATUS_FORBIDDEN
        code = "UPSTREAM_FORBIDDEN"
        retryable = False
    elif http_status in (401, 407):
        status = STATUS_AUTH_REQUIRED
        code = "UPSTREAM_AUTH_REQUIRED"
        retryable = False
    elif http_status is not None and 500 <= http_status <= 599:
        status = STATUS_UPSTREAM_ERROR
        code = "UPSTREAM_5XX"
        retryable = True
    elif http_status is not None and 400 <= http_status <= 499:
        status = STATUS_UPSTREAM_ERROR
        code = "UPSTREAM_4XX"
        retryable = False
    elif "timeout" in name or "timedout" in name or "timed out" in message.lower():
        status = STATUS_TIMEOUT
        code = "UPSTREAM_TIMEOUT"
        retryable = True
    elif "connection" in name or "connect" in name or "network" in name:
        status = STATUS_UPSTREAM_UNAVAILABLE
        code = "UPSTREAM_CONNECTION_ERROR"
        retryable = True
    elif isinstance(exc, (KeyError, IndexError, TypeError, ValueError)):
        status = STATUS_INVALID_PAYLOAD
        code = "UPSTREAM_INVALID_PAYLOAD"
        retryable = False
    else:
        status = STATUS_UPSTREAM_ERROR
        code = "UPSTREAM_ERROR"
        retryable = True

    return build_error_result(
        source=source,
        market=market,
        currency=currency,
        status=status,
        code=code,
        message=message,
        retryable=retryable,
        http_status=http_status,
        retry_after=retry_after,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )


def empty_result(
    *,
    source: str,
    market: Optional[str],
    currency: Optional[str],
    message: str = "Upstream returned no usable records",
    source_version: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    return build_error_result(
        source=source,
        market=market,
        currency=currency,
        status=STATUS_EMPTY,
        code="UPSTREAM_EMPTY",
        message=message,
        retryable=False,
        source_version=source_version,
        metadata=metadata,
        now_utc=now_utc,
    )


def validate_data_contract(payload: Mapping[str, Any]) -> None:
    """Validate presence and basic shape of the mandatory six fields."""
    missing = [field for field in REQUIRED_CONTRACT_FIELDS if field not in payload]
    if missing:
        raise DataContractError(
            f"Data contract missing fields: {', '.join(missing)}",
            fields={"missing": missing},
        )
    status = str(payload.get("status") or "").strip().upper()
    if status not in VALID_STATUSES:
        raise DataContractError(f"Unknown data status: {payload.get('status')!r}")
    fetched_at = normalize_data_time(payload.get("fetched_at"))
    if fetched_at is None:
        raise DataContractError("fetched_at must be a valid ISO-8601 timestamp")
    if payload.get("data_time") is not None and normalize_data_time(payload.get("data_time")) is None:
        raise DataContractError("data_time must be null or a valid timestamp")
    if payload.get("source") is not None and not str(payload.get("source")).strip():
        raise DataContractError("source must be null or a non-empty string")
    if payload.get("market") is not None and not str(payload.get("market")).strip():
        raise DataContractError("market must be null or a non-empty string")
    if payload.get("currency") is not None and not str(payload.get("currency")).strip():
        raise DataContractError("currency must be null or a non-empty string")


def contract_required_fields(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the six mandatory fields for logs/adapters that need a compact view."""
    return {field: payload.get(field) for field in REQUIRED_CONTRACT_FIELDS}
