"""Unified protocol & normalized data structures for all broker and exchange adapters."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

import httpx

_T = TypeVar("_T")


class BrokerAdapterError(RuntimeError):
    """Raised on sanitized upstream broker/exchange failures."""

    def __init__(self, message: str, code: str = "BROKER_ERROR"):
        super().__init__(message)
        self.code = code


def retry_readonly(
    fn: Callable[[], _T],
    *,
    retries: int = 2,
    base_delay: float = 0.25,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> _T:
    """Retry transient network/429/5xx errors ONLY on idempotent read-only broker calls.

    NEVER wrap non-idempotent order submission calls in blind retries.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(max(0, int(retries)) + 1):
        try:
            return fn()
        except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError) as exc:
            last_exc = exc
        except BrokerAdapterError as exc:
            if exc.code not in ("RATE_LIMIT", "UPSTREAM_5XX", "NETWORK_ERROR"):
                raise
            last_exc = exc
        if attempt < retries:
            sleep_fn(base_delay * (2 ** attempt))
    assert last_exc is not None
    raise last_exc


@dataclass
class BrokerHealth:
    ok: bool
    broker: str
    environment: str
    latency_ms: float
    message: str
    account_summary: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BrokerBalance:
    currency: str
    total: float
    available: float
    frozen: float = 0.0
    usd_equivalent: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BrokerPosition:
    symbol: str
    market: str
    currency: str
    quantity: float
    avg_cost: float
    market_price: float
    market_value: float
    unrealized_pnl: float
    pnl_percent: float
    # P0 mark-to-market provenance: never let a cached fill price masquerade as
    # the current market value. `price_stale=True` means no trustworthy fresh
    # price existed, so downstream risk logic must fail closed on new exposure.
    price_stale: bool = False
    price_source: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OrderRequest:
    client_order_id: str
    symbol: str
    market: str
    side: str  # BUY | SELL
    order_type: str  # LIMIT | MARKET
    quantity: float
    reference_price: float
    limit_price: Optional[float] = None
    stop_loss_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    currency: str = "USD"
    note: str = ""


@dataclass
class OrderAck:
    broker_order_id: str
    status: str  # SUBMITTED | FILLED | CANCELLED | FAILED
    filled_qty: float = 0.0
    filled_avg_price: Optional[float] = None
    fee: float = 0.0
    message: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class BaseBrokerAdapter(ABC):
    """Unified execution & portfolio sync interface across paper, crypto, and equities venues."""

    broker_id: str = "unknown"
    display_name: str = "Unknown Broker"
    supported_markets: Tuple[str, ...] = ()

    def __init__(
        self,
        *,
        environment: str = "PAPER",
        credentials: Optional[Dict[str, str]] = None,
        config: Optional[Dict[str, Any]] = None,
    ):
        self.environment = (environment or "PAPER").strip().upper()
        self.credentials = dict(credentials or {})
        self.config = dict(config or {})

    @abstractmethod
    def test_connection(self) -> BrokerHealth:
        """Probe connectivity and credential validity without modifying account state."""

    @abstractmethod
    def fetch_balances(self) -> List[BrokerBalance]:
        """Return normalized cash/asset balances."""

    @abstractmethod
    def fetch_positions(self) -> List[BrokerPosition]:
        """Return normalized open holdings/positions."""

    @abstractmethod
    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return currently open/pending orders on the venue."""

    @abstractmethod
    def place_order(self, req: OrderRequest) -> OrderAck:
        """Submit an order to the venue (always invoked AFTER RiskGuard passes)."""

    @abstractmethod
    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Cancel an open order on the venue."""
