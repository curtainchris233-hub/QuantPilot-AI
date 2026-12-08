import json
import logging
import math
import threading
import time
from collections import OrderedDict
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional

from config import settings

logger = logging.getLogger(__name__)

TTL_QUOTE: int = 45
TTL_BENCHMARK_QUOTE: int = 300
TTL_KLINE: int = 900
TTL_FUNDAMENTALS: int = 21600
TTL_SCORES: int = 300


def _resolve_cache_permission_scope(permission_scope: Optional[str] = None) -> str:
    if permission_scope and str(permission_scope).strip():
        return str(permission_scope).strip().upper()
    try:
        from config import get_effective_runtime_mode

        mode = get_effective_runtime_mode()
        if mode == "local_research":
            return "LOCAL_RESEARCH"
        if mode == "cloud":
            return "CLOUD"
        return "DEV"
    except Exception:
        return "PUBLIC"


def build_composite_market_cache_key(
    namespace: str,
    *,
    canonical_symbol: str,
    market: str,
    instrument_id: str,
    interval: str = "1d",
    source_id: str = "auto",
    adjustment: str = "raw",
    currency: str = "USD",
    range_or_version: str = "latest",
    permission_scope: Optional[str] = None,
) -> str:
    """Build prefix-compatible composite market cache key (Manual v1.1 §5.2.1 L372 / A40)."""
    scope = _resolve_cache_permission_cache(permission_scope)
    return (
        f"{namespace}:{canonical_symbol}:{market}:{instrument_id}:"
        f"{interval}:{source_id}:{adjustment}:{currency}:{range_or_version}:{scope}"
    )


def _resolve_cache_permission_cache(permission_scope: Optional[str] = None) -> str:
    return _resolve_cache_permission_scope(permission_scope)


def build_composite_compute_cache_key(
    engine_or_strategy: str,
    *,
    params_hash: str,
    calendar_version: str = "v1",
    cost_spec: str = "default",
    input_snapshot_sha256: str = "latest",
) -> str:
    """Build deterministic composite compute cache key isolating params, calendar, costs & snapshot."""
    return (
        f"compute:{engine_or_strategy}:{params_hash}:"
        f"{calendar_version}:{cost_spec}:{input_snapshot_sha256}"
    )


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        val = float(obj)
        if math.isnan(val) or math.isinf(val):
            raise ValueError("Non-finite Decimal is not JSON serializable")
        return val
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, Enum):
        return obj.value
    if hasattr(obj, "item") and callable(obj.item) and type(obj).__module__.startswith("numpy"):
        return obj.item()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _serialize_payload(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=_json_default)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant is not allowed: {token!r}")


class DualModeCache:
    """Thread-safe dual-mode cache (Redis primary with automatic memory-LRU fallback).

    Fixes MD-9:
    - Single RLock protects both `_memory` and Redis connection/degrade transitions.
    - Failed-client identity check prevents stale threads from clobbering freshly reconnected clients.
    - Monotonic reconnect cooldown prevents retry storms and recovers automatically once Redis returns.
    - Strict RFC-8259 JSON (`allow_nan=False`) rejects NaN/Inf and arbitrary non-JSON objects safely.
    - Corrupted JSON stored in Redis is isolated as a cache miss without disabling Redis.
    - Instance-bound `stats()` never reads stale global `settings` or leaks credentialed URLs.
    """

    TTL_QUOTE: int = TTL_QUOTE
    TTL_BENCHMARK_QUOTE: int = TTL_BENCHMARK_QUOTE
    TTL_KLINE: int = TTL_KLINE
    TTL_FUNDAMENTALS: int = TTL_FUNDAMENTALS
    TTL_SCORES: int = TTL_SCORES
    KEY_PREFIX: str = "qp:"

    def __init__(
        self,
        use_redis: Optional[bool] = None,
        redis_url: Optional[str] = None,
        max_memory_items: int = 2048,
        reconnect_cooldown_seconds: float = 60.0,
        redis_client: Optional[Any] = None,
        socket_timeout: float = 1.0,
    ) -> None:
        if use_redis is None:
            self._use_redis = True if redis_client is not None else bool(settings.USE_REDIS)
        else:
            self._use_redis = bool(use_redis)

        raw_url = settings.REDIS_URL if redis_url is None else (redis_url or "")
        self._redis_url: str = raw_url.strip()
        self._injected_redis_client: Optional[Any] = redis_client
        self._redis_configured: bool = bool(
            self._use_redis and (self._redis_url or self._injected_redis_client is not None)
        )

        self._max_items: int = max(1, int(max_memory_items))
        self._reconnect_cooldown_seconds: float = max(0.0, float(reconnect_cooldown_seconds))
        self._socket_timeout: float = max(0.1, float(socket_timeout))

        self._lock = threading.RLock()
        self._memory: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._redis: Optional[Any] = None
        self._last_redis_error: Optional[str] = None
        self._next_retry_at: float = 0.0

        self._hits: int = 0
        self._misses: int = 0
        self._sets: int = 0
        self._evictions: int = 0

        if self._redis_configured:
            with self._lock:
                self._connect_redis_locked()

    def _connect_redis_locked(self) -> Optional[Any]:
        """Connect and ping Redis. Caller MUST hold `self._lock`."""
        if not self._redis_configured:
            return None
        try:
            if self._injected_redis_client is not None:
                client = self._injected_redis_client
            else:
                import redis as redis_lib

                client = redis_lib.from_url(
                    self._redis_url,
                    decode_responses=True,
                    socket_connect_timeout=self._socket_timeout,
                    socket_timeout=self._socket_timeout,
                )
            client.ping()
            self._redis = client
            self._last_redis_error = None
            self._next_retry_at = 0.0
            logger.info("DualModeCache connected to Redis.")
            return client
        except Exception as exc:
            self._redis = None
            self._last_redis_error = type(exc).__name__
            self._next_retry_at = time.monotonic() + self._reconnect_cooldown_seconds
            # NEVER log self._redis_url (may embed password credentials).
            logger.warning(
                "Redis unavailable (%s); falling back to memory LRU for %.0fs.",
                type(exc).__name__,
                self._reconnect_cooldown_seconds,
            )
            return None

    def _get_active_redis_client(self) -> Optional[Any]:
        with self._lock:
            if not self._redis_configured:
                return None
            if self._redis is not None:
                return self._redis
            if time.monotonic() < self._next_retry_at:
                return None
            return self._connect_redis_locked()

    def _degrade_redis(self, failed_client: Any, exc: Exception, operation: str) -> None:
        with self._lock:
            if self._redis is failed_client:
                self._redis = None
                self._last_redis_error = type(exc).__name__
                self._next_retry_at = time.monotonic() + self._reconnect_cooldown_seconds
        logger.warning(
            "Redis %s error (%s); degraded to memory LRU (retry in %.0fs).",
            operation,
            type(exc).__name__,
            self._reconnect_cooldown_seconds,
        )

    def get(self, key: str) -> Optional[Any]:
        client = self._get_active_redis_client()
        if client is not None:
            try:
                raw = client.get(f"{self.KEY_PREFIX}{key}")
            except Exception as exc:
                self._degrade_redis(client, exc, "GET")
            else:
                if raw is None:
                    with self._lock:
                        self._misses += 1
                    return None
                # Isolate JSON decoding outside the Redis transport except block
                # so corrupted cached data never disables a healthy Redis server.
                try:
                    if isinstance(raw, (bytes, bytearray)):
                        raw = bytes(raw).decode("utf-8")
                    parsed = json.loads(raw, parse_constant=_reject_json_constant)
                except (ValueError, TypeError, UnicodeDecodeError) as exc:
                    logger.warning(
                        "Corrupted JSON payload in Redis for key=%s (%s); treating as miss.",
                        key,
                        type(exc).__name__,
                    )
                    with self._lock:
                        self._misses += 1
                    return None
                with self._lock:
                    self._hits += 1
                return parsed

        now = time.monotonic()
        with self._lock:
            entry = self._memory.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, payload = entry
            if now >= expires_at:
                self._memory.pop(key, None)
                self._misses += 1
                return None
            self._memory.move_to_end(key)
            self._hits += 1
        return json.loads(payload, parse_constant=_reject_json_constant)

    def set(self, key: str, value: Any, ttl_seconds: float = 300) -> bool:
        if ttl_seconds is None or isinstance(ttl_seconds, bool):
            return False
        try:
            ttl_float = float(ttl_seconds)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(ttl_float) or ttl_float <= 0:
            return False

        try:
            serialized = _serialize_payload(value)
        except (TypeError, ValueError) as exc:
            logger.warning(
                "DualModeCache refused non-JSON/non-finite payload for key=%s (%s).",
                key,
                type(exc).__name__,
            )
            return False

        redis_ttl = max(1, int(math.ceil(ttl_float)))
        client = self._get_active_redis_client()
        if client is not None:
            try:
                client.setex(f"{self.KEY_PREFIX}{key}", redis_ttl, serialized)
                with self._lock:
                    self._sets += 1
                return True
            except Exception as exc:
                self._degrade_redis(client, exc, "SETEX")

        expires_at = time.monotonic() + ttl_float
        with self._lock:
            self._memory[key] = (expires_at, serialized)
            self._memory.move_to_end(key)
            self._sets += 1
            while len(self._memory) > self._max_items:
                self._memory.popitem(last=False)
                self._evictions += 1
        return True

    def invalidate_prefix(self, prefix: str) -> int:
        removed = 0
        client = self._get_active_redis_client()
        if client is not None:
            try:
                keys = list(client.scan_iter(f"{self.KEY_PREFIX}{prefix}*"))
                for i in range(0, len(keys), 500):
                    chunk = keys[i : i + 500]
                    if chunk:
                        removed += int(client.delete(*chunk))
            except Exception as exc:
                self._degrade_redis(client, exc, "INVALIDATE")

        with self._lock:
            to_delete = [k for k in self._memory if k.startswith(prefix)]
            for k in to_delete:
                self._memory.pop(k, None)
                removed += 1
        return removed

    def clear_memory(self) -> None:
        with self._lock:
            self._memory.clear()

    def clear(self) -> None:
        self.invalidate_prefix("")

    def probe_redis(self) -> Dict[str, Any]:
        """Actively probe Redis reachability and return live connection status."""
        with self._lock:
            if not self._redis_configured:
                return {
                    "redis_configured": False,
                    "redis_connected": None,
                    "redis_error": None,
                    "backend_mode": "memory_lru",
                }
            if self._redis is not None:
                try:
                    self._redis.ping()
                    self._last_redis_error = None
                    return {
                        "redis_configured": True,
                        "redis_connected": True,
                        "redis_error": None,
                        "backend_mode": "redis",
                    }
                except Exception as exc:
                    self._redis = None
                    self._last_redis_error = type(exc).__name__
                    self._next_retry_at = time.monotonic() + self._reconnect_cooldown_seconds
                    return {
                        "redis_configured": True,
                        "redis_connected": False,
                        "redis_error": self._last_redis_error,
                        "backend_mode": "memory_lru",
                    }

            # Previously degraded: perform active reconnect attempt on explicit health probe.
            self._connect_redis_locked()
            connected = self._redis is not None
            return {
                "redis_configured": True,
                "redis_connected": connected,
                "redis_error": None if connected else self._last_redis_error,
                "backend_mode": "redis" if connected else "memory_lru",
            }

    def stats(self) -> Dict[str, Any]:
        """Return instance-bound telemetry matching PROJECT.md cache contract."""
        now = time.monotonic()
        with self._lock:
            expired_keys = [k for k, (exp, _) in self._memory.items() if now >= exp]
            for k in expired_keys:
                self._memory.pop(k, None)

            total = self._hits + self._misses
            connected: Optional[bool] = (
                None if not self._redis_configured else (self._redis is not None)
            )
            redis_err: Optional[str] = (
                None if (not self._redis_configured or connected) else self._last_redis_error
            )
            return {
                "backend_mode": "redis" if self._redis is not None else "memory_lru",
                "redis_configured": self._redis_configured,
                "redis_connected": connected,
                "redis_error": redis_err,
                "hits": self._hits,
                "misses": self._misses,
                "sets": self._sets,
                "hit_rate": round(self._hits / total, 4) if total > 0 else 0.0,
                "evictions": self._evictions,
                "memory_entries": len(self._memory),
                "max_memory_items": self._max_items,
                "ttls": {
                    "quote_seconds": self.TTL_QUOTE,
                    "kline_seconds": self.TTL_KLINE,
                    "fundamentals_seconds": self.TTL_FUNDAMENTALS,
                    "scores_seconds": self.TTL_SCORES,
                },
            }
