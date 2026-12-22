"""Single-flight status snapshots. Only refresh_sync may wait for the loader."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import math
import threading
import time
from typing import Callable, Generic, TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class StatusSnapshot(Generic[T]):
    value: T | None
    computing: bool
    stale: bool
    last_error: str | None
    last_success_at: str | None


class TtlStatusCache(Generic[T]):
    """Publish immutable-by-convention results; never hold the state lock during I/O."""

    def __init__(
        self, loader: Callable[[], T], *, ttl_seconds: float, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive and finite")
        self._loader = loader
        self._ttl = ttl_seconds
        self._clock = clock
        self._condition = threading.Condition()
        self._value: T | None = None
        self._expires = -math.inf
        self._retry_at = -math.inf
        self._computing = False
        self._generation = 0
        self._last_error: str | None = None
        self._last_success_at: str | None = None

    def snapshot(self) -> StatusSnapshot[T]:
        """Observe state without starting work."""
        with self._condition:
            return StatusSnapshot(
                value=self._value,
                computing=self._computing,
                stale=self._last_success_at is not None and self._clock() >= self._expires,
                last_error=self._last_error,
                last_success_at=self._last_success_at,
            )

    def invalidate(self) -> None:
        """Expire the value and prevent an older in-flight refresh from publishing."""
        with self._condition:
            self._generation += 1
            self._expires = -math.inf
            self._retry_at = -math.inf

    def get(self) -> StatusSnapshot[T]:
        with self._condition:
            if self._computing or self._clock() < max(self._expires, self._retry_at):
                return self.snapshot()
            self._computing = True
            generation = self._generation
            # Even an instantly completing loader must give the first reader a coherent snapshot.
            pending = self.snapshot()
        try:
            threading.Thread(
                target=self._refresh, args=(generation,), name="qp-status-refresh", daemon=True,
            ).start()
        except RuntimeError as exc:
            self._finish(generation, None, exc)
            logger.exception("Could not start status refresh")
            return self.snapshot()
        return pending

    def refresh_sync(self) -> StatusSnapshot[T]:
        """Force one refresh or join the current one (for explicit warmup and tests)."""
        with self._condition:
            if self._computing:
                self._condition.wait_for(lambda: not self._computing)
                return self.snapshot()
            self._computing = True
            generation = self._generation
        self._refresh(generation)
        return self.snapshot()

    def _refresh(self, generation: int) -> None:
        try:
            value = self._loader()
        except Exception as exc:
            self._finish(generation, None, exc)
            logger.exception("Status refresh failed")
        else:
            self._finish(generation, value, None)

    def _finish(self, generation: int, value: T | None, error: Exception | None) -> None:
        with self._condition:
            if generation == self._generation:
                if error is None:
                    self._value = value
                    self._expires = self._clock() + self._ttl
                    self._retry_at = -math.inf
                    self._last_success_at = datetime.now(timezone.utc).isoformat()
                    self._last_error = None
                else:
                    self._last_error = f"{type(error).__name__}: {error}"
                    # Polling clients must not continuously restart a failing disk scan.
                    self._retry_at = self._clock() + self._ttl
            self._computing = False
            self._condition.notify_all()
