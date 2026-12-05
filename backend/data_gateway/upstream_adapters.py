"""Offline-testable adapters for the reviewed upstream data repositories.

The adapters in this module deliberately own no HTTP client.  Callers must
inject an executor, and every network-shaped call is checked by the
deny-by-default policy before the executor can run.  This keeps fixture tests
fully offline while allowing a future, separately-authorized transport layer
to reuse the request builders and parsers.
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Iterable, List, Mapping, Optional
from zoneinfo import ZoneInfo

from data_gateway.access_policy import (
    AccessOperation,
    SourceAccessDenied,
    evaluate_source_access,
    get_upstream_source_policy,
)
from data_gateway.bar_validation import (
    aggregate_60m_bars_to_4h_result,
    normalize_hourly_bar_timestamp_semantics,
    validate_bar_series,
)
from data_gateway.contracts import (
    STATUS_DENIED,
    STATUS_INVALID_PAYLOAD,
    STATUS_PARTIAL,
    STATUS_RATE_LIMITED,
    STATUS_OK,
    STATUS_UNSUPPORTED,
    UpstreamHTTPError,
    build_error_result,
    denied_result,
    empty_result,
    error_result_from_exception,
    ok_result,
    unsupported_result,
    utc_now_iso,
)
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from data_gateway.volume_units import tencent_volume_unit


GLOBAL_SOURCE_ID = "global_stock_data"
A_STOCK_SOURCE_ID = "a_stock_data"

_QUOTE_HEADERS: Dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (compatible; QuantPilot research adapter)",
    "Accept": "text/plain,*/*",
}
_JSON_HEADERS: Dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (compatible; QuantPilot research adapter)",
    "Accept": "application/json,text/plain,*/*",
}


class EmptyUpstreamPayload(RuntimeError):
    """The injected executor returned an empty body or empty data envelope."""


class UpstreamRateLimited(RuntimeError):
    """The local per-source limiter refused a request before egress."""

    def __init__(self, scope: str, retry_after: float) -> None:
        self.scope = scope
        self.retry_after = retry_after
        super().__init__(f"Rate limit exhausted for {scope}; retry after {retry_after:.3f}s")


@dataclass(frozen=True)
class UpstreamRequest:
    """A provider request description; constructing it never performs I/O."""

    source_id: str
    capability: str
    method: str
    url: str
    params: Mapping[str, str]
    headers: Mapping[str, str]


RawExecutor = Callable[[UpstreamRequest], Any]


class RateLimitLedger:
    """Small sliding-window limiter with injectable clock for offline tests."""

    def __init__(
        self,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        import time as _time

        self._clock = clock or _time.monotonic
        self._events: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def acquire(
        self,
        key: str,
        *,
        requests: int,
        window_seconds: float,
    ) -> Optional[float]:
        """Return None when allowed, or retry-after seconds when denied."""
        with self._lock:
            now = float(self._clock())
            window = max(float(window_seconds), 0.0)
            capacity = max(int(requests), 1)
            events = self._events.setdefault(key, deque())
            cutoff = now - window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= capacity:
                oldest = events[0]
                return max(0.0, (oldest + window) - now)
            events.append(now)
            return None


_PROCESS_RATE_LIMIT_LEDGER = RateLimitLedger()


def get_process_rate_limit_ledger() -> RateLimitLedger:
    """Return the shared process-local limiter used by all adapter instances."""
    return _PROCESS_RATE_LIMIT_LEDGER


def build_global_us_quote_request(symbol: str) -> UpstreamRequest:
    canonical = resolve_symbol_identity(symbol)["canonical"]
    return UpstreamRequest(
        source_id=GLOBAL_SOURCE_ID,
        capability="us_quote",
        method="GET",
        url=f"https://qt.gtimg.cn/q=us{canonical}",
        params={},
        headers=_QUOTE_HEADERS,
    )


def build_global_hk_quote_request(symbol: str) -> UpstreamRequest:
    ident = resolve_symbol_identity(symbol)
    code = re.sub(r"\D", "", ident["tencent"])
    return UpstreamRequest(
        source_id=GLOBAL_SOURCE_ID,
        capability="hk_quote",
        method="GET",
        url=f"https://qt.gtimg.cn/q=r_hk{code.zfill(5)}",
        params={},
        headers=_QUOTE_HEADERS,
    )


def build_a_quote_request(symbol: str) -> UpstreamRequest:
    ident = resolve_symbol_identity(symbol)
    return UpstreamRequest(
        source_id=A_STOCK_SOURCE_ID,
        capability="a_quote",
        method="GET",
        url=f"https://qt.gtimg.cn/q={ident['tencent']}",
        params={},
        headers=_QUOTE_HEADERS,
    )


def build_a_bars_request(
    symbol: str,
    *,
    interval: str = "60m",
    count: int = 240,
) -> UpstreamRequest:
    ident = resolve_symbol_identity(symbol)
    normalized = str(interval or "60m").strip().lower()
    if normalized in ("4h", "240m"):
        upstream_interval = "m60"
        upstream_count = max(4, min(int(count) * 4, 320))
    elif normalized in ("60m", "1h"):
        upstream_interval = "m60"
        upstream_count = max(1, min(int(count), 320))
    else:
        raise ValueError("A-stock adapter supports only 60m/1h and 4h/240m bars")
    return UpstreamRequest(
        source_id=A_STOCK_SOURCE_ID,
        capability="a_bars",
        method="GET",
        url="https://web.ifzq.gtimg.cn/appstock/app/kline/mkline",
        params={
            "param": f"{ident['tencent']},{upstream_interval},,{upstream_count}",
        },
        headers=_JSON_HEADERS,
    )


def _status_code(raw: Any) -> Optional[int]:
    value = getattr(raw, "status_code", None)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _retry_after(raw: Any) -> Optional[float]:
    headers = getattr(raw, "headers", None)
    value: Any = None
    if isinstance(headers, Mapping):
        value = headers.get("Retry-After") or headers.get("retry-after")
    else:
        value = getattr(raw, "retry_after", None)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _extract_payload(raw: Any) -> Any:
    status = _status_code(raw)
    if status is not None and status != 200:
        raise UpstreamHTTPError(
            status,
            f"Upstream returned HTTP {status}",
            retry_after=_retry_after(raw),
        )
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw)
    if isinstance(raw, (str, dict, list)):
        return raw
    content = getattr(raw, "content", None)
    if isinstance(content, (bytes, bytearray)) and content:
        return bytes(content)
    text = getattr(raw, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    if hasattr(raw, "json"):
        try:
            return raw.json()
        except Exception as exc:  # noqa: BLE001 - normalize provider failures
            raise ValueError(f"Upstream JSON decode failed: {exc}") from exc
    if raw is None:
        raise EmptyUpstreamPayload("Upstream returned no payload")
    return raw


def _as_text(payload: Any) -> str:
    if isinstance(payload, (bytes, bytearray)):
        raw = bytes(payload)
        for encoding in ("gbk", "utf-8"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("gbk", errors="replace")
    if isinstance(payload, str):
        return payload
    if isinstance(payload, Mapping):
        for key in ("text", "body", "content"):
            value = payload.get(key)
            if isinstance(value, str):
                return value
    return json.dumps(payload, ensure_ascii=False)


def _finite_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _non_negative_int(value: Any) -> int:
    number = _finite_float(value)
    if number is None or number < 0:
        raise ValueError("volume must be a finite non-negative number")
    return int(number)


def _quote_fields(payload: Any) -> List[str]:
    text = _as_text(payload).strip()
    if not text:
        raise EmptyUpstreamPayload("Upstream quote body is empty")
    match = re.search(r'"([^"]*)"', text, re.DOTALL)
    if not match:
        raise ValueError("Tencent quote payload has no quoted field body")
    fields = match.group(1).split("~")
    if len(fields) < 35:
        raise ValueError(f"Tencent quote payload is truncated ({len(fields)} fields)")
    return fields


def _tencent_data_time(raw_timestamp: Any, timezone_name: str) -> Optional[str]:
    text = str(raw_timestamp or "").strip()
    if not text:
        return None
    for fmt in ("%Y%m%d%H%M%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text[:19], fmt).replace(tzinfo=ZoneInfo(timezone_name))
            return utc_now_iso(dt)
        except ValueError:
            continue
    return None


def _parse_tencent_quote(
    payload: Any,
    *,
    market: str,
    symbol: str,
    timezone_name: str,
) -> Dict[str, Any]:
    fields = _quote_fields(payload)
    minimum = 52 if market == "US" else 59
    if len(fields) < minimum:
        raise ValueError(f"Tencent {market} quote payload has only {len(fields)} fields")

    price = _finite_float(fields[3])
    if price is None or price <= 0:
        raise ValueError("Tencent quote has no positive last price")
    previous_close = _finite_float(fields[4])
    open_value = _finite_float(fields[5])
    high_value = _finite_float(fields[33])
    low_value = _finite_float(fields[34])
    if any(value is not None and value < 0 for value in (previous_close, open_value, high_value, low_value)):
        raise ValueError("Tencent quote contains a negative price")
    if high_value is not None and low_value is not None and high_value < low_value:
        raise ValueError("Tencent quote high is below low")
    if high_value is not None and high_value < price:
        raise ValueError("Tencent quote high is below last price")
    if low_value is not None and low_value > price:
        raise ValueError("Tencent quote low is above last price")

    pb_index = 51 if market == "US" else 58
    currency_index = 35 if market == "US" else 75
    raw_currency = fields[currency_index].strip() if len(fields) > currency_index else ""
    expected_currency = "USD" if market == "US" else "HKD"
    currency = raw_currency or expected_currency
    if currency.upper() != expected_currency:
        raise ValueError(f"Tencent {market} quote returned unexpected currency {currency!r}")

    change = price - previous_close if previous_close is not None and previous_close > 0 else None
    change_percent = (
        _finite_float(fields[32])
        if len(fields) > 32
        else None
    )
    if change_percent is None and change is not None and previous_close and previous_close > 0:
        change_percent = change / previous_close * 100.0

    data = {
        "symbol": symbol,
        "name": fields[1].strip(),
        "name_en": fields[46].strip() if len(fields) > 46 else None,
        "price": price,
        "previous_close": previous_close,
        "open": open_value,
        "high": high_value,
        "low": low_value,
        "volume": _non_negative_int(fields[6]),
        "change": change,
        "change_percent": change_percent,
        "currency": currency.upper(),
        "market": market,
        "pe_ratio": _finite_float(fields[39]) if len(fields) > 39 else None,
        "pb_ratio": _finite_float(fields[pb_index]) if len(fields) > pb_index else None,
        "market_cap": _finite_float(fields[45]) if len(fields) > 45 else None,
        "fifty_two_week_high": _finite_float(fields[48]) if len(fields) > 48 else None,
        "fifty_two_week_low": _finite_float(fields[49]) if len(fields) > 49 else None,
        "timestamp": fields[30].strip() if len(fields) > 30 else None,
    }
    return data


def parse_global_us_quote_payload(payload: Any) -> Dict[str, Any]:
    return _parse_tencent_quote(
        payload,
        market="US",
        symbol="US",
        timezone_name="America/New_York",
    )


def parse_global_hk_quote_payload(payload: Any) -> Dict[str, Any]:
    return _parse_tencent_quote(
        payload,
        market="HK",
        symbol="HK",
        timezone_name="Asia/Hong_Kong",
    )


def parse_a_quote_payload(payload: Any) -> Dict[str, Any]:
    fields = _quote_fields(payload)
    if len(fields) < 53:
        raise ValueError(f"Tencent A-share quote payload has only {len(fields)} fields")
    price = _finite_float(fields[3])
    if price is None or price <= 0:
        raise ValueError("Tencent A-share quote has no positive last price")
    previous_close = _finite_float(fields[4])
    open_value = _finite_float(fields[5])
    high_value = _finite_float(fields[33])
    low_value = _finite_float(fields[34])
    if high_value is not None and low_value is not None and high_value < low_value:
        raise ValueError("Tencent A-share quote high is below low")
    if high_value is not None and high_value < price:
        raise ValueError("Tencent A-share quote high is below last price")
    if low_value is not None and low_value > price:
        raise ValueError("Tencent A-share quote low is above last price")
    change = price - previous_close if previous_close is not None and previous_close > 0 else None
    change_percent = _finite_float(fields[32]) if len(fields) > 32 else None
    if change_percent is None and change is not None and previous_close and previous_close > 0:
        change_percent = change / previous_close * 100.0
    return {
        "symbol": "CN",
        "name": fields[1].strip(),
        "price": price,
        "previous_close": previous_close,
        "open": open_value,
        "high": high_value,
        "low": low_value,
        "volume": _non_negative_int(fields[6]),
        "change": change,
        "change_percent": change_percent,
        "currency": "CNY",
        "market": "CN",
        "pe_ratio": _finite_float(fields[39]) if len(fields) > 39 else None,
        "pb_ratio": _finite_float(fields[46]) if len(fields) > 46 else None,
        "market_cap": _finite_float(fields[45]) if len(fields) > 45 else None,
        "timestamp": fields[30].strip() if len(fields) > 30 else None,
    }


def _find_a_bar_rows(payload: Any) -> List[Any]:
    obj = payload
    if isinstance(obj, (str, bytes, bytearray)):
        text = _as_text(obj).strip()
        if not text:
            raise EmptyUpstreamPayload("A-stock K-line body is empty")
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"A-stock K-line JSON decode failed: {exc}") from exc
    if not isinstance(obj, Mapping):
        raise ValueError("A-stock K-line payload must be an object")
    data = obj.get("data")
    if not isinstance(data, Mapping) or not data:
        raise EmptyUpstreamPayload("A-stock K-line payload has no data node")
    for node in data.values():
        if not isinstance(node, Mapping):
            continue
        rows = node.get("m60")
        if isinstance(rows, list):
            return rows
    raise EmptyUpstreamPayload("A-stock K-line payload has no m60 rows")


def parse_a_60m_bars_payload(
    payload: Any,
    *,
    ident: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    rows = _find_a_bar_rows(payload)
    if not rows:
        raise EmptyUpstreamPayload("A-stock K-line payload has zero m60 rows")
    volume_unit = tencent_volume_unit(ident or {})
    sh_tz = ZoneInfo("Asia/Shanghai")
    raw_bars: List[Dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            raw_bars.append({"invalid_row": index})
            continue
        stamp = str(row[0]).strip()
        try:
            local_dt = datetime.strptime(stamp[:12], "%Y%m%d%H%M").replace(tzinfo=sh_tz)
        except ValueError:
            raw_bars.append({"invalid_row": index})
            continue
        normalized_volume = volume_unit.normalize(row[5])
        if normalized_volume is None:
            raw_bars.append({"invalid_row": index})
            continue
        raw_bars.append(
            {
                "time": int(local_dt.timestamp()),
                "label": local_dt.strftime("%Y-%m-%d %H:%M"),
                "date": local_dt.strftime("%Y-%m-%d %H:%M"),
                "open": row[1],
                "close": row[2],
                "high": row[3],
                "low": row[4],
                "volume": normalized_volume,
                "raw_volume": float(row[5]),
                "volume_unit": volume_unit.normalized_unit,
                "volume_unit_raw": volume_unit.raw_unit,
                "volume_multiplier": volume_unit.multiplier,
                "volume_semantics": volume_unit.semantics,
                "closed": True,
                "is_closed": True,
            }
        )
    raw_bars = normalize_hourly_bar_timestamp_semantics(
        raw_bars,
        sh_tz,
        "a_share",
    )
    validation = validate_bar_series(
        raw_bars,
        interval="60m",
        market="a_share",
        timezone_name="Asia/Shanghai",
        now_utc=now_utc,
        require_closed=True,
    )
    if not validation.valid_bars:
        return {
            "bars": [],
            "validation": validation,
            "status": STATUS_INVALID_PAYLOAD,
        }
    return {
        "bars": validation.valid_bars,
        "validation": validation,
        "status": STATUS_PARTIAL if validation.rejections else STATUS_OK,
    }


def _source_metadata(
    source_id: str,
    *,
    capability: str,
    data_authorization: Optional[str] = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    policy = get_upstream_source_policy(source_id)
    meta: Dict[str, Any] = {
        "upstream_source_id": source_id,
        "capability": capability,
    }
    if policy is not None:
        meta.update(
            {
                "repository": policy.repository,
                "upstream_commit": policy.commit,
                "code_license": policy.code_license,
                "code_license_scope": policy.code_license_scope,
            }
        )
    if data_authorization is not None:
        meta["data_authorization"] = data_authorization
    if extra:
        meta.update(dict(extra))
    return meta


def _authorize_request(
    request: UpstreamRequest,
    *,
    environment: Optional[str],
    operation: str,
    fallback: bool,
) -> Optional[Dict[str, Any]]:
    raw_operation = operation.value if isinstance(operation, AccessOperation) else operation
    op = str(raw_operation or "").strip().lower()
    if op not in {
        AccessOperation.PRODUCTION_NETWORK.value,
        AccessOperation.RESEARCH_NETWORK.value,
        AccessOperation.FALLBACK.value,
    }:
        return denied_result(
            source=request.source_id,
            market=None,
            currency=None,
            code="NETWORK_OPERATION_REQUIRED",
            message="请求适配器只能执行已登记的网络访问操作；离线解析请直接调用 parse_*。",
            metadata=_source_metadata(request.source_id, capability=request.capability),
        )

    decision = evaluate_source_access(
        request.source_id,
        request.capability,
        operation=op,
        environment=environment,
        fallback=fallback,
    )
    if not decision.allowed:
        return denied_result(
            source=request.source_id,
            market=None,
            currency=None,
            code=decision.code,
            message=decision.reason_zh,
            source_version=decision.source_version,
            metadata=_source_metadata(
                request.source_id,
                capability=request.capability,
                data_authorization=decision.data_authorization,
                extra={"access_decision": decision.as_dict()},
            ),
        )
    return None


def _rate_policy_for(source_id: str, capability: str) -> Optional[Any]:
    policy = get_upstream_source_policy(source_id)
    if policy is None:
        return None
    capability_policy = policy.capability(capability)
    if capability_policy is None or not capability_policy.rate_limits:
        return None
    return capability_policy.rate_limits[0]


def _execute_request(
    request: UpstreamRequest,
    *,
    executor: Optional[RawExecutor],
    limiter: RateLimitLedger,
    market: str,
    currency: str,
) -> Any:
    if executor is None:
        raise RuntimeError("OFFLINE_EXECUTOR_REQUIRED")
    rate_policy = _rate_policy_for(request.source_id, request.capability)
    if rate_policy is not None:
        retry_after = limiter.acquire(
            f"{request.source_id}:{rate_policy.scope}",
            requests=rate_policy.requests,
            window_seconds=rate_policy.window_seconds,
        )
        if retry_after is not None:
            raise UpstreamRateLimited(rate_policy.scope, retry_after)
    return _extract_payload(executor(request))


def _failure_result(
    exc: BaseException,
    *,
    request: UpstreamRequest,
    market: str,
    currency: str,
) -> Dict[str, Any]:
    if isinstance(exc, UpstreamRateLimited):
        return build_error_result(
            source=request.source_id,
            market=market,
            currency=currency,
            status=STATUS_RATE_LIMITED,
            code="LOCAL_RATE_LIMIT",
            message=str(exc),
            retryable=True,
            retry_after=exc.retry_after,
            source_version=(
                get_upstream_source_policy(request.source_id).commit
                if get_upstream_source_policy(request.source_id)
                else None
            ),
            metadata=_source_metadata(request.source_id, capability=request.capability),
        )
    if isinstance(exc, EmptyUpstreamPayload):
        return empty_result(
            source=request.source_id,
            market=market,
            currency=currency,
            message=str(exc),
            source_version=(
                get_upstream_source_policy(request.source_id).commit
                if get_upstream_source_policy(request.source_id)
                else None
            ),
            metadata=_source_metadata(request.source_id, capability=request.capability),
        )
    return error_result_from_exception(
        exc,
        source=request.source_id,
        market=market,
        currency=currency,
        source_version=(
            get_upstream_source_policy(request.source_id).commit
            if get_upstream_source_policy(request.source_id)
            else None
        ),
        metadata=_source_metadata(request.source_id, capability=request.capability),
    )


class GlobalStockDataAdapter:
    """Parsed US/HK quote adapter for global-stock-data at a pinned commit."""

    source_id = GLOBAL_SOURCE_ID

    def __init__(
        self,
        *,
        executor: Optional[RawExecutor] = None,
        rate_limiter: Optional[RateLimitLedger] = None,
    ) -> None:
        self.executor = executor
        self.rate_limiter = rate_limiter or get_process_rate_limit_ledger()

    def fetch_us_quote(
        self,
        symbol: str,
        *,
        environment: Optional[str] = None,
        operation: str = AccessOperation.PRODUCTION_NETWORK.value,
        fallback: bool = False,
        executor: Optional[RawExecutor] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self._fetch_quote(
            symbol,
            market="us_equity",
            currency="USD",
            capability="us_quote",
            request_builder=build_global_us_quote_request,
            parser=parse_global_us_quote_payload,
            environment=environment,
            operation=operation,
            fallback=fallback,
            executor=executor,
            now_utc=now_utc,
        )

    def fetch_hk_quote(
        self,
        symbol: str,
        *,
        environment: Optional[str] = None,
        operation: str = AccessOperation.PRODUCTION_NETWORK.value,
        fallback: bool = False,
        executor: Optional[RawExecutor] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        return self._fetch_quote(
            symbol,
            market="hk_equity",
            currency="HKD",
            capability="hk_quote",
            request_builder=build_global_hk_quote_request,
            parser=parse_global_hk_quote_payload,
            environment=environment,
            operation=operation,
            fallback=fallback,
            executor=executor,
            now_utc=now_utc,
        )

    def _fetch_quote(
        self,
        symbol: str,
        *,
        market: str,
        currency: str,
        capability: str,
        request_builder: Callable[[str], UpstreamRequest],
        parser: Callable[[Any], Dict[str, Any]],
        environment: Optional[str],
        operation: str,
        fallback: bool,
        executor: Optional[RawExecutor],
        now_utc: Optional[datetime],
    ) -> Dict[str, Any]:
        try:
            ident = resolve_symbol_identity(symbol)
        except InvalidSymbolError as exc:
            return error_result_from_exception(
                exc,
                source=self.source_id,
                market=market,
                currency=currency,
            )
        if ident["market"] != market:
            return unsupported_result(
                source=self.source_id,
                market=ident["market"],
                currency=ident["currency"],
                code="MARKET_ROUTE_UNSUPPORTED",
                message=f"{capability} 不接受 {ident['market']}，不会回退到美股。",
                metadata=_source_metadata(self.source_id, capability=capability),
            )
        try:
            request = request_builder(symbol)
        except Exception as exc:  # noqa: BLE001
            return error_result_from_exception(
                exc,
                source=self.source_id,
                market=market,
                currency=currency,
            )
        denied = _authorize_request(
            request,
            environment=environment,
            operation=operation,
            fallback=fallback,
        )
        if denied is not None:
            denied["market"] = market
            denied["currency"] = currency
            return denied

        active_executor = executor or self.executor
        if active_executor is None:
            return denied_result(
                source=self.source_id,
                market=market,
                currency=currency,
                code="OFFLINE_EXECUTOR_REQUIRED",
                message="适配器不内置网络客户端，必须显式注入执行器。",
                source_version=(
                    get_upstream_source_policy(self.source_id).commit
                    if get_upstream_source_policy(self.source_id)
                    else None
                ),
                metadata=_source_metadata(self.source_id, capability=capability),
            )
        try:
            payload = _execute_request(
                request,
                executor=active_executor,
                limiter=self.rate_limiter,
                market=market,
                currency=currency,
            )
            parsed = parser(payload)
        except Exception as exc:  # noqa: BLE001
            return _failure_result(
                exc,
                request=request,
                market=market,
                currency=currency,
            )

        data_time = _tencent_data_time(
            parsed.get("timestamp"),
            ident["timezone"],
        )
        parsed["symbol"] = ident["canonical"]
        return ok_result(
            source="tencent",
            market=market,
            currency=ident["currency"],
            data=parsed,
            data_time=data_time,
            source_version=(
                get_upstream_source_policy(self.source_id).commit
                if get_upstream_source_policy(self.source_id)
                else None
            ),
            metadata=_source_metadata(
                self.source_id,
                capability=capability,
                data_authorization=(
                    get_upstream_source_policy(self.source_id)
                    .capability(capability)
                    .data_authorization.value
                    if get_upstream_source_policy(self.source_id)
                    and get_upstream_source_policy(self.source_id).capability(capability)
                    else None
                ),
            ),
            now_utc=now_utc,
        )


class AStockDataAdapter:
    """Parsed A-share quote/K-line adapter for a-stock-data at a pinned commit."""

    source_id = A_STOCK_SOURCE_ID

    def __init__(
        self,
        *,
        executor: Optional[RawExecutor] = None,
        rate_limiter: Optional[RateLimitLedger] = None,
    ) -> None:
        self.executor = executor
        self.rate_limiter = rate_limiter or get_process_rate_limit_ledger()

    def fetch_quote(
        self,
        symbol: str,
        *,
        environment: Optional[str] = None,
        operation: str = AccessOperation.PRODUCTION_NETWORK.value,
        fallback: bool = False,
        executor: Optional[RawExecutor] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        try:
            ident = resolve_symbol_identity(symbol)
        except InvalidSymbolError as exc:
            return error_result_from_exception(
                exc,
                source=self.source_id,
                market="a_share",
                currency="CNY",
            )
        if ident["market"] != "a_share":
            return unsupported_result(
                source=self.source_id,
                market=ident["market"],
                currency=ident["currency"],
                code="MARKET_ROUTE_UNSUPPORTED",
                message="A 股适配器不接受其他市场代码，也不会回退到美股。",
                metadata=_source_metadata(self.source_id, capability="a_quote"),
            )
        try:
            request = build_a_quote_request(symbol)
        except Exception as exc:  # noqa: BLE001
            return error_result_from_exception(
                exc,
                source=self.source_id,
                market="a_share",
                currency="CNY",
            )
        denied = _authorize_request(
            request,
            environment=environment,
            operation=operation,
            fallback=fallback,
        )
        if denied is not None:
            denied["market"] = "a_share"
            denied["currency"] = "CNY"
            return denied
        active_executor = executor or self.executor
        if active_executor is None:
            return denied_result(
                source=self.source_id,
                market="a_share",
                currency="CNY",
                code="OFFLINE_EXECUTOR_REQUIRED",
                message="适配器不内置网络客户端，必须显式注入执行器。",
                source_version=(
                    get_upstream_source_policy(self.source_id).commit
                    if get_upstream_source_policy(self.source_id)
                    else None
                ),
                metadata=_source_metadata(self.source_id, capability="a_quote"),
            )
        try:
            payload = _execute_request(
                request,
                executor=active_executor,
                limiter=self.rate_limiter,
                market="a_share",
                currency="CNY",
            )
            parsed = parse_a_quote_payload(payload)
        except Exception as exc:  # noqa: BLE001
            return _failure_result(
                exc,
                request=request,
                market="a_share",
                currency="CNY",
            )
        parsed["symbol"] = ident["canonical"]
        data_time = _tencent_data_time(parsed.get("timestamp"), ident["timezone"])
        return ok_result(
            source="tencent",
            market="a_share",
            currency="CNY",
            data=parsed,
            data_time=data_time,
            source_version=(
                get_upstream_source_policy(self.source_id).commit
                if get_upstream_source_policy(self.source_id)
                else None
            ),
            metadata=_source_metadata(
                self.source_id,
                capability="a_quote",
                data_authorization=(
                    get_upstream_source_policy(self.source_id)
                    .capability("a_quote")
                    .data_authorization.value
                    if get_upstream_source_policy(self.source_id)
                    and get_upstream_source_policy(self.source_id).capability("a_quote")
                    else None
                ),
            ),
            now_utc=now_utc,
        )

    def fetch_bars(
        self,
        symbol: str,
        *,
        interval: str = "60m",
        count: int = 240,
        environment: Optional[str] = None,
        operation: str = AccessOperation.PRODUCTION_NETWORK.value,
        fallback: bool = False,
        executor: Optional[RawExecutor] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        try:
            ident = resolve_symbol_identity(symbol)
        except InvalidSymbolError as exc:
            return error_result_from_exception(
                exc,
                source=self.source_id,
                market="a_share",
                currency="CNY",
            )
        if ident["market"] != "a_share":
            return unsupported_result(
                source=self.source_id,
                market=ident["market"],
                currency=ident["currency"],
                code="MARKET_ROUTE_UNSUPPORTED",
                message="A 股适配器不接受其他市场代码，也不会回退到美股。",
                metadata=_source_metadata(self.source_id, capability="a_bars"),
            )
        try:
            request = build_a_bars_request(symbol, interval=interval, count=count)
        except ValueError as exc:
            return unsupported_result(
                source=self.source_id,
                market="a_share",
                currency="CNY",
                code="UNSUPPORTED_INTERVAL",
                message=str(exc),
                metadata=_source_metadata(self.source_id, capability="a_bars"),
            )
        denied = _authorize_request(
            request,
            environment=environment,
            operation=operation,
            fallback=fallback,
        )
        if denied is not None:
            denied["market"] = "a_share"
            denied["currency"] = "CNY"
            return denied
        active_executor = executor or self.executor
        if active_executor is None:
            return denied_result(
                source=self.source_id,
                market="a_share",
                currency="CNY",
                code="OFFLINE_EXECUTOR_REQUIRED",
                message="适配器不内置网络客户端，必须显式注入执行器。",
                source_version=(
                    get_upstream_source_policy(self.source_id).commit
                    if get_upstream_source_policy(self.source_id)
                    else None
                ),
                metadata=_source_metadata(self.source_id, capability="a_bars"),
            )
        clock = now_utc or datetime.now(timezone.utc)
        if clock.tzinfo is None:
            clock = clock.replace(tzinfo=timezone.utc)
        try:
            payload = _execute_request(
                request,
                executor=active_executor,
                limiter=self.rate_limiter,
                market="a_share",
                currency="CNY",
            )
            parsed = parse_a_60m_bars_payload(payload, ident=ident, now_utc=clock)
        except Exception as exc:  # noqa: BLE001
            return _failure_result(
                exc,
                request=request,
                market="a_share",
                currency="CNY",
            )

        validation = parsed["validation"]
        bars = parsed["bars"]
        volume_unit = tencent_volume_unit(ident)
        if not bars:
            return build_error_result(
                source="tencent",
                market="a_share",
                currency="CNY",
                status=STATUS_INVALID_PAYLOAD,
                code="INVALID_OHLCV_SERIES",
                message="A-stock 60m payload contained no acceptable OHLCV bars.",
                source_version=(
                    get_upstream_source_policy(self.source_id).commit
                    if get_upstream_source_policy(self.source_id)
                    else None
                ),
                metadata=_source_metadata(
                    self.source_id,
                    capability="a_bars",
                    extra={"bar_validation": validation.metadata()},
                ),
                now_utc=now_utc,
            )

        target = str(interval or "60m").strip().lower()
        if target in ("4h", "240m"):
            aggregation = aggregate_60m_bars_to_4h_result(
                bars,
                ident["timezone"],
                market="a_share",
                now_utc=clock,
                require_closed=True,
            )
            if not aggregation.bars:
                return unsupported_result(
                    source="tencent",
                    market="a_share",
                    currency="CNY",
                    code=aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
                    message=aggregation.error_message
                    or "A-stock 60m bars cannot form complete four-hour bars.",
                    source_version=(
                        get_upstream_source_policy(self.source_id).commit
                        if get_upstream_source_policy(self.source_id)
                        else None
                    ),
                    metadata=_source_metadata(
                        self.source_id,
                        capability="a_bars",
                        extra={
                            "bar_validation": validation.metadata(),
                            "aggregation": aggregation.metadata(),
                        },
                    ),
                    now_utc=now_utc,
                )
            out_bars = aggregation.bars
            status = (
                STATUS_PARTIAL
                if validation.rejections or aggregation.status == STATUS_PARTIAL
                else STATUS_OK
            )
            meta_extra = {
                "bar_validation": validation.metadata(),
                "aggregation": aggregation.metadata(),
                "volume_unit": volume_unit.metadata(
                    raw_volume=sum(
                        float(bar.get("raw_volume", bar.get("volume", 0.0)) or 0.0)
                        for bar in aggregation.bars
                    ),
                    normalized_volume=sum(
                        float(bar.get("volume", 0.0) or 0.0)
                        for bar in aggregation.bars
                    ),
                ),
            }
            data_time = out_bars[-1].get("time") if out_bars else None
        else:
            out_bars = bars
            status = STATUS_PARTIAL if validation.rejections else STATUS_OK
            meta_extra = {
                "bar_validation": validation.metadata(),
                "volume_unit": volume_unit.metadata(
                    raw_volume=sum(float(bar.get("raw_volume", 0.0)) for bar in bars),
                    normalized_volume=sum(float(bar.get("volume", 0.0)) for bar in bars),
                ),
            }
            data_time = out_bars[-1].get("time") if out_bars else None

        return ok_result(
            source="tencent",
            market="a_share",
            currency="CNY",
            data={"bars": out_bars, "interval": "4h" if target in ("4h", "240m") else "60m"},
            data_time=data_time,
            source_version=(
                get_upstream_source_policy(self.source_id).commit
                if get_upstream_source_policy(self.source_id)
                else None
            ),
            metadata=_source_metadata(
                self.source_id,
                capability="a_bars",
                data_authorization=(
                    get_upstream_source_policy(self.source_id)
                    .capability("a_bars")
                    .data_authorization.value
                    if get_upstream_source_policy(self.source_id)
                    and get_upstream_source_policy(self.source_id).capability("a_bars")
                    else None
                ),
                extra=meta_extra,
            ),
            status=status,
            now_utc=now_utc,
        )


__all__ = [
    "A_STOCK_SOURCE_ID",
    "GLOBAL_SOURCE_ID",
    "AStockDataAdapter",
    "EmptyUpstreamPayload",
    "GlobalStockDataAdapter",
    "RateLimitLedger",
    "RawExecutor",
    "UpstreamRateLimited",
    "UpstreamRequest",
    "build_a_bars_request",
    "build_a_quote_request",
    "build_global_hk_quote_request",
    "build_global_us_quote_request",
    "get_process_rate_limit_ledger",
    "parse_a_60m_bars_payload",
    "parse_a_quote_payload",
    "parse_global_hk_quote_payload",
    "parse_global_us_quote_payload",
]
