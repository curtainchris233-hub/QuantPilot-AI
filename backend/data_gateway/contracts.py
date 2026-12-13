"""Unified data-result and error contract for the data gateway.

Every adapter result, including failures, must carry the same six top-level
fields:

``source``, ``data_time``, ``fetched_at``, ``currency``, ``market``, ``status``

The helper is intentionally dependency-free so it can be used by offline
fixture tests and failure-injection tests without touching a provider.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from typing import (
    Any,
    AsyncIterator,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    Union,
    runtime_checkable,
)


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


# ===========================================================================
# QuantPilot AI 2.0 Tiered Market Data Quality Contracts (ADR-05 & §8.3)
# ===========================================================================


class TapeScopeEnum(str, Enum):
    SIP = "SIP"
    IEX = "IEX"
    SINGLE_EXCHANGE = "SINGLE_EXCHANGE"
    PROXY = "PROXY"


class LatencyClassEnum(str, Enum):
    REALTIME_EXCHANGE = "REALTIME_EXCHANGE"
    DELAYED_15M = "DELAYED_15M"
    EOD = "EOD"


class OptionsCoverageEnum(str, Enum):
    NONE = "NONE"
    SNAPSHOT_EOD = "SNAPSHOT_EOD"
    OPRA_LIVE_TICKS = "OPRA_LIVE_TICKS"


class OrderflowFidelityEnum(str, Enum):
    NONE = "NONE"
    BAR_PROXY = "BAR_PROXY"
    L1_TRADES = "L1_TRADES"
    L2_MBP10 = "L2_MBP10"
    L3_MBO = "L3_MBO"


class LicensingCostTierEnum(str, Enum):
    FREE_PUBLIC = "FREE_PUBLIC"
    FREE_PERSONAL = "FREE_PERSONAL"
    PERSONAL_NONPRO_PAID = "PERSONAL_NONPRO_PAID"
    BROKER_ENTITLED = "BROKER_ENTITLED"


# Accepts canonical 2.0 literals plus §8.3 specification aliases cleanly.
TapeScope = Literal[
    "SIP",
    "IEX",
    "SINGLE_EXCHANGE",
    "PROXY",
    "FULL_US_SIP",
    "IEX_PARTIAL",
    "DELAYED_CONSOLIDATED",
    "OFFICIAL_FILING",
]

LatencyClass = Literal[
    "REALTIME_EXCHANGE",
    "DELAYED_15M",
    "EOD",
    "REALTIME_IEX",
    "REALTIME_SIP_OR_EXCHANGE",
]

OptionsCoverage = Literal[
    "NONE",
    "SNAPSHOT_EOD",
    "OPRA_LIVE_TICKS",
    "EOD_OR_DELAYED_SNAPSHOT",
    "OPRA_LIVE_CHAIN",
]

OrderflowFidelity = Literal[
    "NONE",
    "BAR_PROXY",
    "L1_TRADES",
    "L2_MBP10",
    "L3_MBO",
    "SINGLE_EXCHANGE_TRADES",
]

LicensingCostTier = Literal[
    "FREE_PUBLIC",
    "FREE_PERSONAL",
    "PERSONAL_NONPRO_PAID",
    "BROKER_ENTITLED",
    "PAID_PERSONAL",
    "COMMERCIAL_REDIST",
]

CopyrightClass = Literal[
    "PUBLIC_DOMAIN",
    "PERSONAL_NON_COMMERCIAL",
    "THIRD_PARTY_RESTRICTED",
    "EXCHANGE_LICENSED",
]

_TAPE_RANK: Dict[str, int] = {
    "PROXY": 0,
    "OFFICIAL_FILING": 0,
    "SINGLE_EXCHANGE": 1,
    "IEX": 2,
    "IEX_PARTIAL": 2,
    "DELAYED_CONSOLIDATED": 3,
    "SIP": 4,
    "FULL_US_SIP": 4,
}

_LATENCY_RANK: Dict[str, int] = {
    "EOD": 1,
    "DELAYED_15M": 2,
    "REALTIME_IEX": 3,
    "REALTIME_EXCHANGE": 4,
    "REALTIME_SIP_OR_EXCHANGE": 4,
}

_OPTIONS_RANK: Dict[str, int] = {
    "NONE": 0,
    "SNAPSHOT_EOD": 1,
    "EOD_OR_DELAYED_SNAPSHOT": 1,
    "OPRA_LIVE_CHAIN": 2,
    "OPRA_LIVE_TICKS": 3,
}

_ORDERFLOW_RANK: Dict[str, int] = {
    "NONE": 0,
    "BAR_PROXY": 1,
    "L1_TRADES": 2,
    "SINGLE_EXCHANGE_TRADES": 2,
    "L2_MBP10": 3,
    "L3_MBO": 4,
}


def _enum_val(val: Any) -> str:
    return str(val.value if isinstance(val, Enum) else val)


@dataclass(frozen=True)
class DataQualityCapabilities:
    """Immutable capability passport declared by every Tier 0 / Tier 1 market data adapter."""

    provider_id: str
    display_name: str
    tape_scope: TapeScope
    latency_class: LatencyClass
    options_coverage: OptionsCoverage
    orderflow_fidelity: OrderflowFidelity
    licensing_cost_tier: LicensingCostTier
    exchange_entitlement_required: bool = False
    redistribution_allowed: bool = False
    ai_training_allowed: bool = True
    active_in_tier0: bool = True
    cost_note: str = "$0/月"
    status: str = "ACTIVE_TIER0"  # "ACTIVE_TIER0" | "PREWIRED_NOT_PURCHASED"
    copyright_class: CopyrightClass = "PERSONAL_NON_COMMERCIAL"
    exchange_entitlements: Tuple[str, ...] = ()
    protocol_interface: str = "HistoricalBarAdapter"
    licensing_notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "tape_scope": _enum_val(self.tape_scope),
            "latency_class": _enum_val(self.latency_class),
            "options_coverage": _enum_val(self.options_coverage),
            "orderflow_fidelity": _enum_val(self.orderflow_fidelity),
            "licensing_cost_tier": _enum_val(self.licensing_cost_tier),
            "exchange_entitlement_required": bool(self.exchange_entitlement_required),
            "redistribution_allowed": bool(self.redistribution_allowed),
            "ai_training_allowed": bool(self.ai_training_allowed),
            "active_in_tier0": bool(self.active_in_tier0),
            "cost_note": self.cost_note,
            "status": self.status,
            "copyright_class": self.copyright_class,
            "exchange_entitlements": list(self.exchange_entitlements),
            "protocol_interface": self.protocol_interface,
            "licensing_notes": self.licensing_notes,
        }


@dataclass(frozen=True)
class DataCapabilityRequirement:
    """Minimum quality contract demanded by a strategy, chart overlay, or feature."""

    min_tape_scope: Optional[TapeScope] = None
    min_latency_class: Optional[LatencyClass] = None
    min_options_coverage: Optional[OptionsCoverage] = None
    min_orderflow_fidelity: Optional[OrderflowFidelity] = None
    require_redistribution: bool = False
    require_ai_training_allowed: bool = False
    require_active_in_tier0: bool = False
    feature_name: str = ""


class CapabilityGateError(RuntimeError):
    """Zero-Silent-Downgrade error raised when an active adapter cannot satisfy a feature."""

    def __init__(
        self,
        feature_name: str,
        current: DataQualityCapabilities,
        gaps: Sequence[str],
    ) -> None:
        self.feature_name = feature_name
        self.current = current
        self.gaps = tuple(gaps)
        self.code = "DATA_CAPABILITY_UNSATISFIED"
        self.http_status = 422
        detail = "; ".join(self.gaps)
        super().__init__(
            f"预留接口未接入授权源：功能 [{feature_name}] 已被能力门禁拦截，"
            f"当前源 [{current.provider_id}] 不满足质量契约 ({detail})；"
            "系统禁止静默降级至 IEX 或柱内代理伪造结果。"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "http_status": self.http_status,
            "feature_name": self.feature_name,
            "provider_id": self.current.provider_id,
            "gaps": list(self.gaps),
            "message": str(self),
        }


def require_capabilities(
    adapter_caps: DataQualityCapabilities,
    req_or_feature: Union[DataCapabilityRequirement, str],
    requirement: Optional[DataCapabilityRequirement] = None,
    *,
    feature_name: Optional[str] = None,
) -> None:
    """Enforce Zero-Silent-Downgrade before executing SIP/OPRA/L2/AI-training-dependent features.

    Supports both calling conventions:
      - ``require_capabilities(adapter_caps, req)``
      - ``require_capabilities(adapter_caps, "feature_name", req)``
    """
    if isinstance(req_or_feature, str):
        if requirement is None:
            raise TypeError("requirement must be provided when second argument is feature_name")
        eff_req = requirement
        eff_feature = req_or_feature
    else:
        eff_req = req_or_feature
        eff_feature = feature_name or eff_req.feature_name or "requested_feature"

    gaps: List[str] = []

    if eff_req.min_tape_scope is not None:
        cur_k = _enum_val(adapter_caps.tape_scope)
        req_k = _enum_val(eff_req.min_tape_scope)
        if _TAPE_RANK.get(cur_k, -1) < _TAPE_RANK[req_k]:
            gaps.append(f"tape_scope={cur_k} < required {req_k}")

    if eff_req.min_latency_class is not None:
        cur_k = _enum_val(adapter_caps.latency_class)
        req_k = _enum_val(eff_req.min_latency_class)
        if _LATENCY_RANK.get(cur_k, -1) < _LATENCY_RANK[req_k]:
            gaps.append(f"latency_class={cur_k} < required {req_k}")

    if eff_req.min_options_coverage is not None:
        cur_k = _enum_val(adapter_caps.options_coverage)
        req_k = _enum_val(eff_req.min_options_coverage)
        if _OPTIONS_RANK.get(cur_k, -1) < _OPTIONS_RANK[req_k]:
            gaps.append(f"options_coverage={cur_k} < required {req_k}")

    if eff_req.min_orderflow_fidelity is not None:
        cur_k = _enum_val(adapter_caps.orderflow_fidelity)
        req_k = _enum_val(eff_req.min_orderflow_fidelity)
        if _ORDERFLOW_RANK.get(cur_k, -1) < _ORDERFLOW_RANK[req_k]:
            gaps.append(f"orderflow_fidelity={cur_k} < required {req_k}")

    if eff_req.require_redistribution and not adapter_caps.redistribution_allowed:
        gaps.append("redistribution_allowed=False")

    if eff_req.require_ai_training_allowed and not adapter_caps.ai_training_allowed:
        gaps.append("ai_training_allowed=False")

    if eff_req.require_active_in_tier0 and not adapter_caps.active_in_tier0:
        gaps.append(f"active_in_tier0=False (status={adapter_caps.status})")

    if gaps:
        raise CapabilityGateError(feature_name=eff_feature, current=adapter_caps, gaps=gaps)


@dataclass(frozen=True)
class EquityTickEvent:
    instrument_id: str
    symbol: str
    event_ts_utc: datetime
    received_ts_utc: datetime
    price: float
    size: float
    bid: Optional[float]
    ask: Optional[float]
    tape_scope: TapeScope
    exchange_code: str


@dataclass(frozen=True)
class OptionContractQuote:
    underlying_symbol: str
    occ_symbol: str
    expiration_date: str
    strike: float
    right: Literal["C", "P"]
    quote_ts_utc: datetime
    bid: Optional[float]
    ask: Optional[float]
    last: Optional[float]
    volume: Optional[int]
    open_interest: Optional[int]
    implied_vol: Optional[float]
    delta: Optional[float]
    gamma: Optional[float]
    theta: Optional[float]
    vega: Optional[float]
    coverage: OptionsCoverage


@dataclass(frozen=True)
class OrderBookLevel:
    price: float
    size: float
    order_count: Optional[int] = None


@dataclass(frozen=True)
class OrderBookSnapshot:
    instrument_id: str
    symbol: str
    event_ts_utc: datetime
    received_ts_utc: datetime
    bids: Tuple[OrderBookLevel, ...]
    asks: Tuple[OrderBookLevel, ...]
    fidelity: OrderflowFidelity
    venue_scope: str


@runtime_checkable
class HistoricalBarAdapter(Protocol):
    """Pre-wired contract for canonical BarIdentity historical bars."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_bars(
        self,
        instrument_id: str,
        interval: Literal["1m", "15m", "1h", "1d"],
        start_utc: datetime,
        end_utc: datetime,
    ) -> List[Dict[str, Any]]: ...


@runtime_checkable
class RealtimeEquityStreamAdapter(Protocol):
    """Pre-wired contract for licensed US SIP or broker-entitled real-time streams."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def subscribe_ticks(
        self,
        symbols: Sequence[str],
    ) -> AsyncIterator[EquityTickEvent]: ...

    async def unsubscribe(self, symbols: Sequence[str]) -> None: ...


@runtime_checkable
class OptionsChainAndTickAdapter(Protocol):
    """Pre-wired contract for OPRA real-time option chain, Greeks, and sweep flow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_option_chain(
        self,
        underlying_symbol: str,
        as_of_utc: Optional[datetime] = None,
    ) -> List[OptionContractQuote]: ...

    async def stream_option_trades(
        self,
        underlying_symbols: Sequence[str],
    ) -> AsyncIterator[OptionContractQuote]: ...


@runtime_checkable
class OrderflowDepthAdapter(Protocol):
    """Pre-wired contract for L2 MBP-10 / L3 MBO order book and true tick orderflow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_book_snapshot(
        self,
        instrument_id: str,
        depth_levels: int = 10,
    ) -> OrderBookSnapshot: ...

    async def stream_depth_updates(
        self,
        instrument_ids: Sequence[str],
    ) -> AsyncIterator[OrderBookSnapshot]: ...


_CANONICAL_PROVIDER_CAPABILITIES: Tuple[DataQualityCapabilities, ...] = (
    # --- Active Tier 0 Free / Official Adapters ($0/月) ---
    DataQualityCapabilities(
        provider_id="yfinance",
        display_name="Yahoo Finance (yfinance 1.8.0 · Zero-Config Fallback)",
        tape_scope="PROXY",
        latency_class="DELAYED_15M",
        options_coverage="SNAPSHOT_EOD",
        orderflow_fidelity="BAR_PROXY",
        licensing_cost_tier="FREE_PERSONAL",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（零配置冷启动与日线/60m兜底；强制 auto_adjust=False；仅限个人桌面本地研究，禁止商用与公开展示）",
        status="ACTIVE_TIER0",
        copyright_class="PERSONAL_NON_COMMERCIAL",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="Apache-2.0 client code only; upstream Yahoo data restricted to personal desktop research, non-redistribution.",
    ),
    DataQualityCapabilities(
        provider_id="alpaca_free_iex",
        display_name="Alpaca Market Data (Free Basic · IEX / 15m Delayed REST)",
        tape_scope="IEX",
        latency_class="DELAYED_15M",
        options_coverage="NONE",
        orderflow_fidelity="BAR_PROXY",
        licensing_cost_tier="FREE_PERSONAL",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（免费注册 Key，200 req/min，7+年历史；仅 IEX ~2–3% 成交量，REST 自动钳位 end <= now-16m）",
        status="ACTIVE_TIER0",
        copyright_class="PERSONAL_NON_COMMERCIAL",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="Free Basic tier covers IEX (~2-3% US volume) and 15m-delayed historical bars; NOT full US SIP.",
    ),
    DataQualityCapabilities(
        provider_id="sec_edgar_pit",
        display_name="SEC EDGAR Official API (4D PIT XBRL & Submissions)",
        tape_scope="PROXY",
        latency_class="EOD",
        options_coverage="NONE",
        orderflow_fidelity="BAR_PROXY",
        licensing_cost_tier="FREE_PUBLIC",
        exchange_entitlement_required=False,
        redistribution_allowed=True,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（美国证监会官方公共域，免 Key，<=8 req/s，需合规 User-Agent）",
        status="ACTIVE_TIER0",
        copyright_class="PUBLIC_DOMAIN",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="US federal public domain filings (10-K/10-Q/8-K/20-F); requires compliant User-Agent header <=10 req/s.",
    ),
    DataQualityCapabilities(
        provider_id="us_treasury_cboe",
        display_name="US Treasury Fiscal Data & CBOE Public CDN (Rates + VIX OHLC)",
        tape_scope="PROXY",
        latency_class="EOD",
        options_coverage="SNAPSHOT_EOD",
        orderflow_fidelity="BAR_PROXY",
        licensing_cost_tier="FREE_PUBLIC",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（美财政部公共域利率/TGA + CBOE Public CDN VIX 完整 OHLC 1.67s 直连；AI 合规）",
        status="ACTIVE_TIER0",
        copyright_class="PUBLIC_DOMAIN",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="US Treasury Fiscal Data is public domain; CBOE Public CDN VIX history is personal research non-redistribution.",
    ),
    DataQualityCapabilities(
        provider_id="binance_vision_16us",
        display_name="Binance Public Data Vision (16-Digit µs S3 Archive)",
        tape_scope="SINGLE_EXCHANGE",
        latency_class="EOD",
        options_coverage="NONE",
        orderflow_fidelity="L1_TRADES",
        licensing_cost_tier="FREE_PUBLIC",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（data.binance.vision S3 归档，无 HTTP 451 地域封锁；16 位微秒时间戳 + .CHECKSUM；CC BY-NC-SA 4.0 非商用）",
        status="ACTIVE_TIER0",
        copyright_class="PERSONAL_NON_COMMERCIAL",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="Single-exchange Binance Spot archive under CC BY-NC-SA 4.0 (non-commercial attribution, share-alike).",
    ),
    DataQualityCapabilities(
        provider_id="coinbase_public",
        display_name="Coinbase Exchange Public API (Single-Exchange Candles & Ticker)",
        tape_scope="SINGLE_EXCHANGE",
        latency_class="REALTIME_EXCHANGE",
        options_coverage="NONE",
        orderflow_fidelity="L1_TRADES",
        licensing_cost_tier="FREE_PUBLIC",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=True,
        active_in_tier0=True,
        cost_note="$0/月（免 Key，10 req/s，北美/全球直连 200 OK，用于加密当日补洞与单所实时报价）",
        status="ACTIVE_TIER0",
        copyright_class="PERSONAL_NON_COMMERCIAL",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="Single-exchange Coinbase public feed; raw market data redistribution prohibited under developer terms.",
    ),
    DataQualityCapabilities(
        provider_id="fred_research_only",
        display_name="FRED / ALFRED Macro (Local Research Only · AI Training Blocked)",
        tape_scope="PROXY",
        latency_class="EOD",
        options_coverage="NONE",
        orderflow_fidelity="BAR_PROXY",
        licensing_cost_tier="FREE_PUBLIC",
        exchange_entitlement_required=False,
        redistribution_allowed=False,
        ai_training_allowed=False,
        active_in_tier0=True,
        cost_note="$0/月（仅限本地非训练宏观图表与 ALFRED 历史修正版核验；条款严禁 ML/LLM 训练与外部 AI 上下文注入）",
        status="ACTIVE_TIER0",
        copyright_class="THIRD_PARTY_RESTRICTED",
        protocol_interface="HistoricalBarAdapter",
        licensing_notes="FRED/ALFRED ToS strictly prohibits ML/LLM training or fine-tuning and includes third-party copyrighted series (e.g. VIXCLS).",
    ),
    # --- Pre-Wired Tier 1 Licensed Adapter Slots ($0/月 — NOT purchased yet) ---
    DataQualityCapabilities(
        provider_id="us_sip_realtime",
        display_name="US Consolidated SIP Real-Time Stream (CTA + UTP) [预留接口未购买]",
        tape_scope="SIP",
        latency_class="REALTIME_EXCHANGE",
        options_coverage="NONE",
        orderflow_fidelity="L1_TRADES",
        licensing_cost_tier="PERSONAL_NONPRO_PAID",
        exchange_entitlement_required=True,
        redistribution_allowed=False,
        ai_training_allowed=False,
        active_in_tier0=False,
        cost_note="$0/月（预留接口未购买；未来个人非专业可通过持牌券商 IBKR/Longbridge 或 Alpaca Plus / Massive / Databento 按需接入）",
        status="PREWIRED_NOT_PURCHASED",
        copyright_class="EXCHANGE_LICENSED",
        exchange_entitlements=("CTA_NETWORK_A", "CTA_NETWORK_B", "UTP_NETWORK_C"),
        protocol_interface="RealtimeEquityStreamAdapter",
        licensing_notes=(
            "Pre-wired Tier 1 slot ($0/mo while unpurchased). Requires non-professional personal exchange "
            "entitlement via licensed broker pass-through or personal aggregator (Massive / Alpaca Algo Trader Plus / Databento). "
            "Multi-user display or commercial redistribution requires direct CTA/UTP vendor agreements."
        ),
    ),
    DataQualityCapabilities(
        provider_id="opra_options_ticks",
        display_name="OPRA Full US Options Chain & Live Ticks [预留接口未购买]",
        tape_scope="SIP",
        latency_class="REALTIME_EXCHANGE",
        options_coverage="OPRA_LIVE_TICKS",
        orderflow_fidelity="L1_TRADES",
        licensing_cost_tier="PERSONAL_NONPRO_PAID",
        exchange_entitlement_required=True,
        redistribution_allowed=False,
        ai_training_allowed=False,
        active_in_tier0=False,
        cost_note="$0/月（预留接口未购买；未来个人非专业可通过券商或 ThetaData / Massive Options / Databento 接入，无免费替代品）",
        status="PREWIRED_NOT_PURCHASED",
        copyright_class="EXCHANGE_LICENSED",
        exchange_entitlements=("OPRA_NON_PRO",),
        protocol_interface="OptionsChainAndTickAdapter",
        licensing_notes=(
            "Pre-wired Tier 1 slot ($0/mo while unpurchased). OPRA is the sole statutory consolidated US options feed; "
            "non-professional personal subscriptions via broker (IBKR) or ThetaData / Massive / Databento cannot be redistributed."
        ),
    ),
    DataQualityCapabilities(
        provider_id="nasdaq_itch_l2_orderflow",
        display_name="Nasdaq TotalView ITCH / L2 MBP-10 & L3 MBO Depth [预留接口未购买]",
        tape_scope="SINGLE_EXCHANGE",
        latency_class="REALTIME_EXCHANGE",
        options_coverage="NONE",
        orderflow_fidelity="L3_MBO",
        licensing_cost_tier="PERSONAL_NONPRO_PAID",
        exchange_entitlement_required=True,
        redistribution_allowed=False,
        ai_training_allowed=False,
        active_in_tier0=False,
        cost_note="$0/月（预留接口未购买；未来个人非专业可通过 Databento 按量计费或持牌券商深度附加包按需接入）",
        status="PREWIRED_NOT_PURCHASED",
        copyright_class="EXCHANGE_LICENSED",
        exchange_entitlements=("NASDAQ_TOTALVIEW_ITCH_NON_PRO", "NYSE_INTEGRATED_NON_PRO"),
        protocol_interface="OrderflowDepthAdapter",
        licensing_notes=(
            "Pre-wired Tier 1 slot ($0/mo while unpurchased). Non-professional personal L2 MBP-10 / L3 MBO depth "
            "via Databento pay-as-you-go or broker depth add-on; BAR_PROXY cannot substitute for true order-book depth."
        ),
    ),
)

_PROVIDER_CAPABILITY_BY_ID: Dict[str, DataQualityCapabilities] = {
    cap.provider_id: cap for cap in _CANONICAL_PROVIDER_CAPABILITIES
}


def get_provider_capability_catalog() -> Dict[str, DataQualityCapabilities]:
    """Return the canonical registry of active Tier 0 adapters and pre-wired Tier 1 slots."""
    return dict(_PROVIDER_CAPABILITY_BY_ID)


def get_provider_capabilities(provider_id: str) -> Optional[DataQualityCapabilities]:
    """Look up an adapter's DataQualityCapabilities passport by canonical provider_id."""
    return _PROVIDER_CAPABILITY_BY_ID.get(str(provider_id or "").strip())


def list_provider_capability_catalog() -> List[Dict[str, Any]]:
    """Return JSON-serializable capability cards for Settings / Local Data Manager UIs."""
    return [cap.to_dict() for cap in _CANONICAL_PROVIDER_CAPABILITIES]
