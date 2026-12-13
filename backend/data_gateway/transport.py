"""Unified policy-gated HTTP transport for toolkit data sources (M1b).

Centralizes connection pooling, access-policy enforcement, per-domain rate
limiting, Eastmoney serial jitter lock with zero-retry 403 circuit break,
SEC/BLS contact User-Agent validation, BLS 1-hour caching & 25/day quota cap,
and Tencent 3-host K-line failover with 120s cooldown.
"""

from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable, Dict, Mapping, Optional, Tuple
from urllib.parse import urlparse

if TYPE_CHECKING:
    import httpx

from config import settings
from data_gateway.access_policy import AccessOperation, assert_source_access_allowed

logger = logging.getLogger(__name__)

DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

TENCENT_KLINE_HOSTS: Tuple[str, ...] = (
    "https://web.ifzq.gtimg.cn",
    "https://proxy.finance.qq.com/ifzqgtimg",
    "https://ifzq.gtimg.cn",
)

BLS_DAILY_REQUEST_LIMIT = 25
BLS_CACHE_TTL_SECONDS = 3600.0
EASTMONEY_MIN_INTERVAL_SECONDS = 1.0
SEC_BLS_MIN_INTERVAL_SECONDS = 0.125


class UpstreamTransportError(RuntimeError):
    """Raised when an upstream HTTP request fails or returns invalid data."""


class UpstreamBlockedError(UpstreamTransportError):
    """Raised immediately when an upstream blocks the client (e.g. Eastmoney 403)."""


class RateLimitExceededError(UpstreamTransportError):
    """Raised when a hard upstream quota limit (e.g. BLS 25/day) is reached."""


@dataclass(frozen=True)
class HttpRequestSpec:
    method: str
    url: str
    params: Optional[Mapping[str, Any]] = None
    headers: Dict[str, str] = field(default_factory=dict)
    json_body: Optional[Any] = None
    data: Optional[Any] = None
    timeout: float = 8.0
    source_id: Optional[str] = None
    capability: Optional[str] = None


@dataclass(frozen=True)
class HttpResponseData:
    status_code: int
    content: bytes
    headers: Dict[str, str] = field(default_factory=dict)
    url: str = ""

    def text(self, encoding: Optional[str] = None) -> str:
        if encoding:
            return self.content.decode(encoding, errors="replace")
        for enc in ("utf-8", "gb18030", "gbk", "latin-1"):
            try:
                return self.content.decode(enc)
            except UnicodeDecodeError:
                continue
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text("utf-8"))


RawExecutor = Callable[[HttpRequestSpec], HttpResponseData]

_CLIENT_LOCK = threading.Lock()
_SHARED_CLIENT: Optional[httpx.Client] = None

_EASTMONEY_LOCK = threading.Lock()
_EASTMONEY_LAST_TS: float = 0.0

_SEC_BLS_LOCK = threading.Lock()
_SEC_BLS_LAST_TS: float = 0.0

_BLS_STATE_LOCK = threading.Lock()
_BLS_CACHE: Dict[str, Tuple[float, HttpResponseData]] = {}
_BLS_DAILY_DATE: str = ""
_BLS_DAILY_COUNT: int = 0

_TENCENT_COOLDOWN_LOCK = threading.Lock()
_TENCENT_HOST_COOLDOWN_UNTIL: Dict[str, float] = {}


def reset_transport_state() -> None:
    """Reset in-memory caches, rate limit timers, and cooldowns (for tests)."""
    global _EASTMONEY_LAST_TS, _SEC_BLS_LAST_TS, _BLS_DAILY_DATE, _BLS_DAILY_COUNT
    with _EASTMONEY_LOCK:
        _EASTMONEY_LAST_TS = 0.0
    with _SEC_BLS_LOCK:
        _SEC_BLS_LAST_TS = 0.0
    with _BLS_STATE_LOCK:
        _BLS_CACHE.clear()
        _BLS_DAILY_DATE = ""
        _BLS_DAILY_COUNT = 0
    with _TENCENT_COOLDOWN_LOCK:
        _TENCENT_HOST_COOLDOWN_UNTIL.clear()


def _get_shared_client() -> httpx.Client:
    global _SHARED_CLIENT
    with _CLIENT_LOCK:
        if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
            import httpx

            _SHARED_CLIENT = httpx.Client(
                follow_redirects=True,
                timeout=10.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return _SHARED_CLIENT


def _effective_data_environment(explicit_env: Optional[str] = None) -> str:
    if explicit_env is not None and explicit_env.strip():
        return explicit_env.strip().lower()
    env_override = (os.getenv("QUANTPILOT_DATA_ENV") or "").strip().lower()
    if env_override:
        return env_override
    runtime_mode = (os.getenv("RUNTIME_MODE") or settings.RUNTIME_MODE or "").strip().lower()
    app_env = (os.getenv("ENVIRONMENT") or settings.ENVIRONMENT or "").strip().lower()
    if runtime_mode in ("cloud", "production", "prod") or app_env == "production":
        return "production"
    return "research"


def _require_contact_user_agent() -> str:
    ua = (os.getenv("SEC_EDGAR_USER_AGENT") or getattr(settings, "SEC_EDGAR_USER_AGENT", "") or "").strip()
    if not ua or "@" not in ua:
        raise UpstreamTransportError(
            "SEC_EDGAR_USER_AGENT with contact email is required for SEC/BLS requests"
        )
    return ua


def _is_eastmoney_host(host: str) -> bool:
    h = host.lower()
    return h == "eastmoney.com" or h.endswith(".eastmoney.com")


def _is_sec_or_bls_host(host: str) -> bool:
    h = host.lower()
    return h in ("data.sec.gov", "www.sec.gov", "api.bls.gov", "www.bls.gov")


def _is_bls_api_host(host: str) -> bool:
    return host.lower() == "api.bls.gov"


def _default_raw_executor(spec: HttpRequestSpec) -> HttpResponseData:
    import httpx

    client = _get_shared_client()
    try:
        resp = client.request(
            method=spec.method,
            url=spec.url,
            params=dict(spec.params) if spec.params else None,
            headers=dict(spec.headers) if spec.headers else None,
            json=spec.json_body,
            data=spec.data,
            timeout=spec.timeout,
        )
    except httpx.HTTPError as exc:
        raise UpstreamTransportError(f"HTTP error for {spec.url}: {exc}") from exc
    return HttpResponseData(
        status_code=int(resp.status_code),
        content=bytes(resp.content),
        headers={str(k).lower(): str(v) for k, v in resp.headers.items()},
        url=str(resp.url),
    )


def _bls_cache_key(spec: HttpRequestSpec) -> str:
    body_part = json.dumps(spec.json_body, sort_keys=True, separators=(",", ":")) if spec.json_body is not None else ""
    params_part = json.dumps(dict(spec.params), sort_keys=True, separators=(",", ":")) if spec.params else ""
    return f"{spec.method.upper()}|{spec.url}|{params_part}|{body_part}"


def execute_request(
    spec: HttpRequestSpec,
    *,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    clock_fn: Callable[[], float] = time.monotonic,
    utc_date_fn: Optional[Callable[[], str]] = None,
) -> HttpResponseData:
    """Execute one policy-gated, domain-rate-limited HTTP request."""
    if spec.source_id and spec.capability:
        assert_source_access_allowed(
            source_id=spec.source_id,
            capability=spec.capability,
            operation=AccessOperation.RESEARCH_NETWORK,
            environment=_effective_data_environment(environment),
        )

    parsed = urlparse(spec.url)
    host = (parsed.hostname or "").lower()
    headers = dict(spec.headers)
    if "User-Agent" not in headers and "user-agent" not in headers:
        headers["User-Agent"] = DEFAULT_BROWSER_USER_AGENT

    if _is_sec_or_bls_host(host):
        headers["User-Agent"] = _require_contact_user_agent()

    effective_spec = HttpRequestSpec(
        method=spec.method.upper(),
        url=spec.url,
        params=spec.params,
        headers=headers,
        json_body=spec.json_body,
        data=spec.data,
        timeout=spec.timeout,
        source_id=spec.source_id,
        capability=spec.capability,
    )
    run_fn = executor or _default_raw_executor

    # BLS API: 1-hour cache + strict 25 live queries per UTC day
    if _is_bls_api_host(host):
        cache_key = _bls_cache_key(effective_spec)
        now_m = clock_fn()
        today_utc = (
            utc_date_fn()
            if utc_date_fn is not None
            else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        )
        with _BLS_STATE_LOCK:
            cached = _BLS_CACHE.get(cache_key)
            if cached is not None and (now_m - cached[0]) < BLS_CACHE_TTL_SECONDS:
                return cached[1]
            global _BLS_DAILY_DATE, _BLS_DAILY_COUNT
            if _BLS_DAILY_DATE != today_utc:
                _BLS_DAILY_DATE = today_utc
                _BLS_DAILY_COUNT = 0
            if _BLS_DAILY_COUNT >= BLS_DAILY_REQUEST_LIMIT:
                raise RateLimitExceededError(
                    f"BLS daily quota reached ({BLS_DAILY_REQUEST_LIMIT}/day on {today_utc})"
                )
            _BLS_DAILY_COUNT += 1

        _throttle_sec_bls(sleep_fn=sleep_fn, clock_fn=clock_fn)
        resp = run_fn(effective_spec)
        if resp.status_code == 200:
            with _BLS_STATE_LOCK:
                _BLS_CACHE[cache_key] = (clock_fn(), resp)
        return resp

    if _is_sec_or_bls_host(host):
        _throttle_sec_bls(sleep_fn=sleep_fn, clock_fn=clock_fn)
        return run_fn(effective_spec)

    if _is_eastmoney_host(host):
        return _execute_eastmoney_serial(
            effective_spec,
            run_fn=run_fn,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )

    return run_fn(effective_spec)


def _throttle_sec_bls(
    *,
    sleep_fn: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> None:
    global _SEC_BLS_LAST_TS
    with _SEC_BLS_LOCK:
        now = clock_fn()
        wait = SEC_BLS_MIN_INTERVAL_SECONDS - (now - _SEC_BLS_LAST_TS)
        if _SEC_BLS_LAST_TS > 0.0 and wait > 0.0:
            sleep_fn(wait)
        _SEC_BLS_LAST_TS = clock_fn()


def _execute_eastmoney_serial(
    spec: HttpRequestSpec,
    *,
    run_fn: RawExecutor,
    sleep_fn: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> HttpResponseData:
    """Serialize all Eastmoney requests with >=1.0s spacing + jitter; never retry 403."""
    global _EASTMONEY_LAST_TS
    with _EASTMONEY_LOCK:
        now = clock_fn()
        if _EASTMONEY_LAST_TS > 0.0:
            jitter = random.uniform(0.05, 0.30)
            target_gap = EASTMONEY_MIN_INTERVAL_SECONDS + jitter
            elapsed = now - _EASTMONEY_LAST_TS
            if elapsed < target_gap:
                sleep_fn(target_gap - elapsed)
        _EASTMONEY_LAST_TS = clock_fn()
        resp = run_fn(spec)
    if resp.status_code == 403:
        raise UpstreamBlockedError(f"Eastmoney returned HTTP 403 for {spec.url}; zero-retry fail-closed")
    return resp


def request_tencent_kline(
    path: str,
    params: Mapping[str, Any],
    *,
    source_id: str,
    capability: str,
    timeout: float = 8.0,
    cooldown_sec: float = 120.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
    clock_fn: Callable[[], float] = time.monotonic,
) -> HttpResponseData:
    """Try Tencent K-line across 3 redundant hosts with 120s per-host cooldown."""
    clean_path = path if path.startswith("/") else f"/{path}"
    now = clock_fn()
    active_hosts = []
    cooled_hosts = []
    with _TENCENT_COOLDOWN_LOCK:
        for base in TENCENT_KLINE_HOSTS:
            until = _TENCENT_HOST_COOLDOWN_UNTIL.get(base, 0.0)
            if now >= until:
                active_hosts.append(base)
            else:
                cooled_hosts.append(base)
    ordered_hosts = active_hosts + cooled_hosts
    last_err: Optional[Exception] = None

    for base in ordered_hosts:
        url = f"{base}{clean_path}"
        spec = HttpRequestSpec(
            method="GET",
            url=url,
            params=params,
            headers={"Referer": "https://gu.qq.com/"},
            timeout=timeout,
            source_id=source_id,
            capability=capability,
        )
        try:
            resp = execute_request(
                spec,
                executor=executor,
                environment=environment,
                clock_fn=clock_fn,
            )
            if resp.status_code == 200:
                return resp
            if resp.status_code in (403, 429) or resp.status_code >= 500:
                with _TENCENT_COOLDOWN_LOCK:
                    _TENCENT_HOST_COOLDOWN_UNTIL[base] = clock_fn() + cooldown_sec
            last_err = UpstreamTransportError(f"Tencent K-line HTTP {resp.status_code} ({base})")
        except Exception as exc:
            # Propagate policy denials immediately instead of cycling hosts.
            if type(exc).__name__ == "SourceAccessDenied":
                raise
            with _TENCENT_COOLDOWN_LOCK:
                _TENCENT_HOST_COOLDOWN_UNTIL[base] = clock_fn() + cooldown_sec
            last_err = exc

    raise UpstreamTransportError(f"All Tencent K-line hosts failed: {last_err}")
