"""Dual-mode cache layer: In-Memory TTL LRU (zero-config default) + Redis.

Differentiates TTLs by data class per PRD V2.1 §3.1.3:
- Real-time quote: 45s
- Daily / Weekly / Monthly OHLCV: 900s (15 min)
- Financial / Fundamental statements: 21600s (6 hours)
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Optional

from app.config import settings

logger = logging.getLogger(__name__)

TTL_QUOTE = 45
TTL_KLINE = 900
TTL_FUNDAMENTALS = 21600
TTL_SCORES = 300


class DualModeCache:
    """Thread-safe cache supporting Redis with seamless fallback to in-memory LRU."""

    def __init__(self, redis_url: str = "", max_memory_items: int = 2048) -> None:
        self._lock = threading.RLock()
        self._max_items = max_memory_items
        self._store: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._sets = 0
        self._redis = None
        self._backend_mode = "memory"

        if redis_url:
            self._init_redis(redis_url)

    def _init_redis(self, redis_url: str) -> None:
        try:
            import redis

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
            client.ping()
            self._redis = client
            self._backend_mode = "redis"
            logger.info("QuantPilot cache connected to Redis.")
        except Exception as exc:
            logger.warning("Redis unavailable (%s); falling back to in-memory TTL cache.", exc)
            self._redis = None
            self._backend_mode = "memory_fallback"

    def get(self, key: str) -> Optional[Any]:
        if self._redis is not None:
            try:
                raw = self._redis.get(f"qp:{key}")
                if raw is not None:
                    with self._lock:
                        self._hits += 1
                    return json.loads(raw)
                with self._lock:
                    self._misses += 1
                return None
            except Exception as exc:
                logger.warning("Redis GET error (%s); degrading to memory cache.", exc)
                self._redis = None
                self._backend_mode = "memory_fallback"

        now = time.time()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            expires_at, payload = entry
            if now >= expires_at:
                self._store.pop(key, None)
                self._misses += 1
                return None
            self._store.move_to_end(key)
            self._hits += 1
            return json.loads(payload)

    def set(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        serialized = json.dumps(value, ensure_ascii=False, default=str)
        if self._redis is not None:
            try:
                self._redis.setex(f"qp:{key}", max(1, int(ttl_seconds)), serialized)
                with self._lock:
                    self._sets += 1
                return
            except Exception as exc:
                logger.warning("Redis SETEX error (%s); degrading to memory cache.", exc)
                self._redis = None
                self._backend_mode = "memory_fallback"

        expires_at = time.time() + max(1, int(ttl_seconds))
        with self._lock:
            self._store[key] = (expires_at, serialized)
            self._store.move_to_end(key)
            self._sets += 1
            while len(self._store) > self._max_items:
                self._store.popitem(last=False)

    def invalidate_prefix(self, prefix: str) -> int:
        removed = 0
        if self._redis is not None:
            try:
                keys = list(self._redis.scan_iter(f"qp:{prefix}*"))
                if keys:
                    removed += int(self._redis.delete(*keys))
            except Exception:
                pass
        with self._lock:
            to_delete = [k for k in self._store if k.startswith(prefix)]
            for k in to_delete:
                self._store.pop(k, None)
                removed += 1
        return removed

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            hit_rate = round(self._hits / total, 4) if total > 0 else 0.0
            return {
                "backend": self._backend_mode,
                "redis_configured": bool(settings.redis_url),
                "memory_entries": len(self._store),
                "hits": self._hits,
                "misses": self._misses,
                "sets": self._sets,
                "hit_rate": hit_rate,
                "ttls": {
                    "quote_seconds": TTL_QUOTE,
                    "kline_seconds": TTL_KLINE,
                    "fundamentals_seconds": TTL_FUNDAMENTALS,
                    "scores_seconds": TTL_SCORES,
                },
            }


cache = DualModeCache(redis_url=settings.redis_url)
