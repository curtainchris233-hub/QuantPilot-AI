"""4-Layer Data Provider Resilience Controller.

Implements original, thread-safe resilience primitives for financial market data
gateways:
1. In-flight request coalescing (deduplicates concurrent identical upstream fetches).
2. Per-provider circuit-breaker cooldown (skips rate-limited or repeatedly failing
   providers for a bounded cooldown window instead of hammering them).
3. Per-provider concurrency slot limiting (prevents thundering-herd burst 429s).
4. Optional multi-key API pool with round-robin + HTTP 429 rotation and non-blocking
   Stale-While-Revalidate (SWR) background refresh helpers.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_COOLDOWN_SECONDS = 60.0
DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS = 75.0
DEFAULT_FAILURE_THRESHOLD = 5


class ProviderCooldownError(RuntimeError):
    """Raised internally when a provider is temporarily skipped due to active cooldown."""


class ApiKeyPool:
    """Thread-safe multi-key pool with round-robin selection and per-key 429 cooldown."""

    def __init__(self, keys: Optional[List[str]] = None, cooldown_seconds: float = 65.0) -> None:
        self._lock = threading.Lock()
        self._cooldown_seconds = float(cooldown_seconds)
        self._keys: List[str] = []
        self._cooldowns: Dict[str, float] = {}
        self._cursor: int = 0
        self._rotations: int = 0
        if keys:
            self.set_keys(keys)

    def set_keys(self, keys: List[str]) -> None:
        cleaned = list(dict.fromkeys(k.strip() for k in keys if isinstance(k, str) and k.strip()))
        with self._lock:
            self._keys = cleaned
            self._cursor = 0
            self._cooldowns = {k: ts for k, ts in self._cooldowns.items() if k in cleaned}

    def has_keys(self) -> bool:
        with self._lock:
            return bool(self._keys)

    def key_count(self) -> int:
        with self._lock:
            return len(self._keys)

    def acquire(self) -> Optional[str]:
        """Return the next non-cooled-down API key using round-robin, or None if none available."""
        now = time.monotonic()
        with self._lock:
            n = len(self._keys)
            if n == 0:
                return None
            for offset in range(n):
                idx = (self._cursor + offset) % n
                key = self._keys[idx]
                until = self._cooldowns.get(key, 0.0)
                if until <= now:
                    self._cursor = (idx + 1) % n
                    return key
            return None

    def mark_rate_limited(self, key: str, cooldown_seconds: Optional[float] = None) -> None:
        ttl = float(cooldown_seconds if cooldown_seconds is not None else self._cooldown_seconds)
        with self._lock:
            if key in self._keys:
                self._cooldowns[key] = time.monotonic() + ttl
                self._rotations += 1

    def stats(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            active = sum(1 for k in self._keys if self._cooldowns.get(k, 0.0) <= now)
            return {
                "configured": bool(self._keys),
                "total_keys": len(self._keys),
                "active_keys": active,
                "cooled_down_keys": len(self._keys) - active,
                "rotations": self._rotations,
            }


def load_finnhub_key_pool() -> ApiKeyPool:
    """Build an ApiKeyPool from FINNHUB_API_KEYS, FINNHUB_API_KEY, and encrypted vault."""
    from config import settings

    raw_multi = os.environ.get("FINNHUB_API_KEYS") or settings.FINNHUB_API_KEYS or ""
    raw_single = os.environ.get("FINNHUB_API_KEY") or settings.FINNHUB_API_KEY or ""
    parts = [p.strip() for p in raw_multi.split(",") if p.strip()]
    if raw_single.strip():
        parts.append(raw_single.strip())
    try:
        from services.service_connections import get_decrypted_provider_credentials

        vault_key = str(get_decrypted_provider_credentials("finnhub").get("api_key") or "").strip()
        if vault_key and vault_key not in parts:
            parts.append(vault_key)
    except Exception:
        pass
    return ApiKeyPool(parts)


class _InFlightCall:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.result: Any = None
        self.error: Optional[BaseException] = None


class ProviderResilienceController:
    """Coordinates coalescing, concurrency caps, cooldown circuit breakers, and SWR."""

    def __init__(
        self,
        *,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        rate_limit_cooldown_seconds: float = DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        default_max_concurrency: int = 4,
        global_max_concurrency: int = 4,
    ) -> None:
        self._cooldown_seconds = float(cooldown_seconds)
        self._rate_limit_cooldown_seconds = float(rate_limit_cooldown_seconds)
        self._failure_threshold = max(1, int(failure_threshold))
        self._default_max_concurrency = max(1, int(default_max_concurrency))
        self._global_max_concurrency = max(1, int(global_max_concurrency))
        self._global_semaphore = threading.BoundedSemaphore(self._global_max_concurrency)
        self._global_in_use = 0

        self._lock = threading.Lock()
        self._inflight: Dict[str, _InFlightCall] = {}
        self._semaphores: Dict[str, threading.BoundedSemaphore] = {}
        self._provider_limits: Dict[str, int] = {
            "yahoo_v8": 12,
            "yfinance": 8,
            "cboe_cdn": 10,
            "nasdaq_api": 8,
            "sec_edgar": 2,
            "federal_reserve": 4,
            "finnhub": 4,
            "sina_us_rt": 16,
            "sina_hk_rt": 16,
            "eastmoney_push2": 12,
            "tencent": 8,
            "tencent_rt": 16,
            "stooq": 4,
            "okx_public": 12,
            "binance_public": 12,
        }
        self._provider_state: Dict[str, Dict[str, Any]] = {}
        self._coalesced_hits: int = 0
        self._cooldown_skips: int = 0
        self._swr_refreshes: int = 0
        self._swr_inflight: set[str] = set()
        self._swr_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="qp-swr")

    def _get_or_create_state(self, provider: str) -> Dict[str, Any]:
        return self._provider_state.setdefault(
            provider,
            {
                "consecutive_failures": 0,
                "cooldown_until": 0.0,
                "cooldown_reason": None,
                "last_failure_at": None,
                "last_success_at": None,
                "cooldown_triggers": 0,
            },
        )

    def is_in_cooldown(self, provider: str) -> bool:
        now = time.monotonic()
        with self._lock:
            st = self._provider_state.get(provider)
            if not st:
                return False
            if st["cooldown_until"] > now:
                self._cooldown_skips += 1
                return True
            if st["cooldown_until"] > 0.0:
                # Cooldown expired: allow half-open probe
                st["cooldown_until"] = 0.0
                st["cooldown_reason"] = None
            return False

    def cooldown_remaining(self, provider: str) -> float:
        now = time.monotonic()
        with self._lock:
            st = self._provider_state.get(provider)
            if not st:
                return 0.0
            return round(max(0.0, st["cooldown_until"] - now), 1)

    def record_success(self, provider: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            st = self._get_or_create_state(provider)
            st["consecutive_failures"] = 0
            st["cooldown_until"] = 0.0
            st["cooldown_reason"] = None
            st["last_success_at"] = now_iso

    def record_failure(self, provider: str, error_msg: str = "", *, rate_limited: bool = False) -> None:
        now = time.monotonic()
        now_iso = datetime.now(timezone.utc).isoformat()
        msg_lower = (error_msg or "").lower()
        is_429 = rate_limited or ("429" in msg_lower) or ("too many requests" in msg_lower) or ("rate limit" in msg_lower)

        with self._lock:
            st = self._get_or_create_state(provider)
            st["consecutive_failures"] = int(st["consecutive_failures"]) + 1
            st["last_failure_at"] = now_iso
            if is_429:
                st["cooldown_until"] = now + self._rate_limit_cooldown_seconds
                st["cooldown_reason"] = "HTTP 429 / 限流冷却中"
                st["cooldown_triggers"] = int(st["cooldown_triggers"]) + 1
            elif st["consecutive_failures"] >= self._failure_threshold:
                st["cooldown_until"] = now + self._cooldown_seconds
                st["cooldown_reason"] = f"连续失败 {st['consecutive_failures']} 次自动熔断"
                st["cooldown_triggers"] = int(st["cooldown_triggers"]) + 1

    def reset(self, provider: Optional[str] = None) -> None:
        with self._lock:
            if provider is None:
                self._provider_state.clear()
                self._coalesced_hits = 0
                self._cooldown_skips = 0
                self._swr_refreshes = 0
            else:
                self._provider_state.pop(provider, None)

    @contextmanager
    def acquire_slot(self, provider: str, timeout: float = 10.0) -> Iterator[None]:
        """Acquire both the process-wide request slot and the provider slot.

        The process-wide cap is what prevents two background scans and two
        interactive requests from multiplying their concurrency when they use
        different providers.  The provider cap remains the tighter limit for
        chatty upstreams.  Both semaphores are always released in reverse order.
        """
        acquired_global = self._global_semaphore.acquire(timeout=max(0.0, float(timeout)))
        if not acquired_global:
            raise TimeoutError("Global upstream request queue saturated")
        with self._lock:
            self._global_in_use += 1
        with self._lock:
            sem = self._semaphores.get(provider)
            if sem is None:
                limit = self._provider_limits.get(provider, self._default_max_concurrency)
                sem = threading.BoundedSemaphore(limit)
                self._semaphores[provider] = sem
        acquired = sem.acquire(timeout=max(0.0, float(timeout)))
        if not acquired:
            with self._lock:
                self._global_in_use = max(0, self._global_in_use - 1)
            self._global_semaphore.release()
            raise TimeoutError(f"Provider {provider} concurrency queue saturated")
        try:
            yield
        finally:
            sem.release()
            with self._lock:
                self._global_in_use = max(0, self._global_in_use - 1)
            self._global_semaphore.release()

    def run_coalesced(self, key: str, fn: Callable[[], T]) -> Tuple[T, bool]:
        """Deduplicate identical in-flight calls across threads.

        Returns `(result, was_coalesced)`.
        """
        with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                self._coalesced_hits += 1
                is_owner = False
                call = existing
            else:
                call = _InFlightCall()
                self._inflight[key] = call
                is_owner = True

        if not is_owner:
            call.event.wait(timeout=20.0)
            if call.error is not None:
                raise call.error
            return call.result, True

        try:
            result = fn()
            call.result = result
            return result, False
        except BaseException as exc:
            call.error = exc
            raise
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            call.event.set()

    def schedule_swr_refresh(self, key: str, fn: Callable[[], Any]) -> bool:
        """Schedule a non-blocking background refresh if one is not already running for `key`."""
        with self._lock:
            if key in self._swr_inflight:
                return False
            self._swr_inflight.add(key)
            self._swr_refreshes += 1

        def _runner() -> None:
            try:
                fn()
            except Exception as exc:
                logger.debug("SWR background refresh failed for %s: %s", key, exc)
            finally:
                with self._lock:
                    self._swr_inflight.discard(key)

        try:
            self._swr_executor.submit(_runner)
            return True
        except Exception:
            with self._lock:
                self._swr_inflight.discard(key)
            return False

    def snapshot(self) -> Dict[str, Any]:
        """Return live resilience metrics safe for /api/settings/health and /api/market/providers/catalog."""
        now = time.monotonic()
        with self._lock:
            providers_out: Dict[str, Dict[str, Any]] = {}
            for name, st in sorted(self._provider_state.items()):
                remaining = max(0.0, st["cooldown_until"] - now)
                providers_out[name] = {
                    "in_cooldown": remaining > 0.0,
                    "cooldown_remaining_s": round(remaining, 1),
                    "cooldown_reason": st["cooldown_reason"] if remaining > 0.0 else None,
                    "consecutive_failures": int(st["consecutive_failures"]),
                    "cooldown_triggers": int(st["cooldown_triggers"]),
                    "last_success_at": st["last_success_at"],
                    "last_failure_at": st["last_failure_at"],
                    "max_concurrency": self._provider_limits.get(name, self._default_max_concurrency),
                }
            return {
                "coalesced_hits": self._coalesced_hits,
                "cooldown_skips": self._cooldown_skips,
                "swr_refreshes": self._swr_refreshes,
                "inflight_keys": len(self._inflight),
                "global_max_concurrency": self._global_max_concurrency,
                "global_in_use": self._global_in_use,
                "failure_threshold": self._failure_threshold,
                "cooldown_seconds": self._cooldown_seconds,
                "providers": providers_out,
            }
