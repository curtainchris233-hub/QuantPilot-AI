"""Shared fixtures, per-test DB/cache/env isolation, and external-boundary harness
for QuantPilot-AI Phase 2 opaque-box E2E tests (Tiers 1–4).

Design rules:
- Mocks ONLY true external boundaries: HTTP wire transport (`httpx`, `requests`,
  `urllib`), `yfinance.Ticker`/`download`, `redis.from_url`/`redis.Redis`, and
  `apscheduler.BackgroundScheduler` lifecycle hooks.
- NEVER mocks internal QuantPilot gateway, cache, scoring, adapter, decision,
  backtest, or research logic.
- All newly introduced M2–M5 modules are imported lazily inside functions/fixtures
  so `pytest --collect-only` succeeds with zero errors before M2–M5 land.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import email.message
import fnmatch
import inspect
import io
import json
import math
import os
import re
import socket
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd
import pytest
import redis
import requests
import yfinance as yf
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker


# ---------------------------------------------------------------------------
# Pytest marker registration (zero edits to backend/pyproject.toml required)
# ---------------------------------------------------------------------------
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "tier1: Tier 1 isolated happy-path feature coverage")
    config.addinivalue_line("markers", "tier2: Tier 2 boundary, corner, and negative cases")
    config.addinivalue_line("markers", "tier3: Tier 3 cross-feature pairwise combinations")
    config.addinivalue_line("markers", "tier4: Tier 4 real-world end-to-end application scenarios")


# ---------------------------------------------------------------------------
# Repo paths & contract constants
# ---------------------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = Path(__file__).resolve().parents[3]

VALID_QUALITY_STATUSES = {"REALTIME", "DELAYED", "EOD", "STALE", "UNAVAILABLE"}

LLM_ENV_VARS = (
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "QP_LLM_API_KEY",
    "DEFAULT_LLM_PROVIDER",
)

SCREENER_UNIVERSE_SYMBOLS = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AMD", "AVGO", "COST", "NFLX", "PLTR", "QCOM", "TXN",
    "CRM", "INTC", "MU", "SMCI", "UBER", "PANW", "COIN",
]

ACTIVE_BACKEND_PREFIXES = (
    "database",
    "runtime_config",
    "config",
    "main",
    "api",
    "data_gateway",
    "scoring",
    "decision",
    "backtest",
    "adapters",
    "research",
    "models",
    # 这些包里的模块也会在 import 时捕获 SessionLocal；不重绑的话，
    # e2e 隔离库只对 API 生效，后台服务仍读写真实库（已实际踩到）。
    "trading",
    "services",
    "sentinel",
    "engine",
)


# ---------------------------------------------------------------------------
# Deterministic OHLCV & fundamentals generators
# ---------------------------------------------------------------------------
def latest_weekday(anchor: Optional[date] = None) -> date:
    """Return the most recent Monday–Friday date on or before `anchor` (US Eastern today so daily bars are never FUTURE_BAR)."""
    from zoneinfo import ZoneInfo

    d = anchor or datetime.now(ZoneInfo("America/New_York")).date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def generate_trading_dates(count: int, end_date: Optional[date] = None) -> List[str]:
    """Generate `count` ascending Mon–Fri ISO date strings ending at `end_date`."""
    cur = latest_weekday(end_date)
    dates: List[str] = []
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur.strftime("%Y-%m-%d"))
        cur -= timedelta(days=1)
    dates.reverse()
    return dates


def generate_ohlcv_bars(
    count: int = 260,
    start_price: float = 100.0,
    daily_return: float = 0.0012,
    volatility: float = 0.010,
    base_volume: float = 25_000_000.0,
    end_date: Optional[date] = None,
    flat: bool = False,
    drawdown_depth: float = 0.0,
    zero_volume: bool = False,
    breakout_tail: bool = False,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    """Generate deterministic, valid ascending OHLCV bars."""
    if count <= 0:
        return []
    dates = generate_trading_dates(count, end_date=end_date)
    rng = np.random.default_rng(seed)
    bars: List[Dict[str, Any]] = []
    price = float(start_price)

    peak_idx = int(count * 0.55)
    trough_idx = int(count * 0.78)

    for i, day_str in enumerate(dates):
        if flat:
            o = h = l = c = round(float(start_price), 4)
        else:
            if i == 0:
                c = float(start_price)
            else:
                if drawdown_depth > 0.0 and peak_idx <= i <= trough_idx:
                    steps = max(1, trough_idx - peak_idx)
                    per_step = (1.0 - drawdown_depth) ** (1.0 / steps) - 1.0
                    ret = per_step + float(rng.normal(0.0, volatility * 0.35))
                elif breakout_tail and i >= count - 10:
                    ret = abs(daily_return) + 0.015
                else:
                    ret = daily_return + float(rng.normal(0.0, volatility))
                c = max(0.01, price * (1.0 + ret))
            o = max(0.01, price * (1.0 + float(rng.normal(0.0, volatility * 0.25))))
            spread = max(0.002, abs(float(rng.normal(0.0, volatility * 0.6))) + 0.004)
            h = max(o, c) * (1.0 + spread)
            l = max(0.005, min(o, c) * (1.0 - spread))
            o, h, l, c = round(o, 4), round(h, 4), round(l, 4), round(c, 4)
            price = c

        if zero_volume:
            vol = 0.0
        elif breakout_tail and i >= count - 5:
            vol = round(base_volume * 1.9, 2)
        else:
            vol = round(max(100.0, base_volume * (0.85 + 0.3 * float(rng.random()))), 2)

        bars.append(
            {
                "date": day_str,
                "open": o,
                "high": max(h, o, c),
                "low": min(l, o, c),
                "close": c,
                "volume": vol,
            }
        )
    return bars


def scale_bars(bars: List[Dict[str, Any]], factor: float) -> List[Dict[str, Any]]:
    """Scale OHLC prices by a constant positive factor while keeping dates & volumes."""
    out: List[Dict[str, Any]] = []
    for b in bars:
        out.append(
            {
                "date": b["date"],
                "open": round(b["open"] * factor, 4),
                "high": round(b["high"] * factor, 4),
                "low": round(b["low"] * factor, 4),
                "close": round(b["close"] * factor, 4),
                "volume": b["volume"],
            }
        )
    return out


def make_strong_yf_info(
    symbol: str = "NVDA",
    name: str = "NVIDIA Corporation",
    price: float = 140.0,
    currency: str = "USD",
    exchange: str = "NMS",
    next_earnings_days: Optional[int] = 25,
) -> Dict[str, Any]:
    """Full strong real financial metrics preset (matches T1-F11-01)."""
    info: Dict[str, Any] = {
        "symbol": symbol,
        "shortName": name,
        "longName": name,
        "exchange": exchange,
        "currency": currency,
        "sector": "Technology",
        "industry": "Semiconductors",
        "marketCap": 3_200_000_000_000,
        "regularMarketPrice": price,
        "previousClose": round(price * 0.99, 4),
        "open": round(price * 0.995, 4),
        "dayHigh": round(price * 1.015, 4),
        "dayLow": round(price * 0.985, 4),
        "volume": 42_000_000,
        "fiftyTwoWeekHigh": round(price * 1.12, 4),
        "fiftyTwoWeekLow": round(price * 0.65, 4),
        "trailingPE": 28.0,
        "forwardPE": 22.0,
        "priceToBook": 18.0,
        "priceToSalesTrailing12Months": 16.0,
        "enterpriseToEbitda": 24.5,
        "pegRatio": 1.1,
        "returnOnEquity": 0.90,
        "grossMargins": 0.72,
        "operatingMargins": 0.60,
        "revenueGrowth": 0.55,
        "earningsGrowth": 0.65,
        "debtToEquity": 40.0,
        "currentRatio": 3.2,
        "freeCashflow": 45_000_000_000,
        "totalRevenue": 100_000_000_000,
        "dividendYield": 0.0003,
        "beta": 1.25,
    }
    if next_earnings_days is not None:
        ts = int(time.time()) + int(next_earnings_days) * 86400 + 3600
        info["earningsTimestamp"] = ts
        info["earningsTimestampStart"] = ts
    return info


def make_weak_yf_info(
    symbol: str = "WEAK",
    name: str = "Weak Fundamentals Corp",
    price: float = 25.0,
) -> Dict[str, Any]:
    """Weak real financial metrics preset (matches T1-F11-02)."""
    return {
        "symbol": symbol,
        "shortName": name,
        "longName": name,
        "exchange": "NYQ",
        "currency": "USD",
        "sector": "Industrials",
        "industry": "Legacy Manufacturing",
        "marketCap": 5_000_000_000,
        "regularMarketPrice": price,
        "previousClose": round(price * 1.01, 4),
        "open": price,
        "dayHigh": round(price * 1.02, 4),
        "dayLow": round(price * 0.98, 4),
        "volume": 3_500_000,
        "trailingPE": 95.0,
        "forwardPE": 88.0,
        "priceToBook": 5.5,
        "priceToSalesTrailing12Months": 4.2,
        "enterpriseToEbitda": 42.0,
        "pegRatio": 4.5,
        "returnOnEquity": 0.03,
        "grossMargins": 0.10,
        "operatingMargins": 0.02,
        "revenueGrowth": -0.08,
        "earningsGrowth": -0.15,
        "debtToEquity": 320.0,
        "currentRatio": 0.6,
        "freeCashflow": -500_000_000,
        "totalRevenue": 10_000_000_000,
        "dividendYield": 0.0,
        "beta": 1.85,
    }


def make_partial_yf_info(
    symbol: str = "PART",
    name: str = "Partial Financials Inc",
    price: float = 100.0,
    pe_ttm: Optional[float] = 22.0,
    roe: Optional[float] = 0.18,
) -> Dict[str, Any]:
    """Partial financial snapshot: only PE & ROE present, all else missing."""
    info: Dict[str, Any] = {
        "symbol": symbol,
        "shortName": name,
        "exchange": "NMS",
        "currency": "USD",
        "regularMarketPrice": price,
        "previousClose": round(price * 0.995, 4),
        "marketCap": 60_000_000_000,
    }
    if pe_ttm is not None:
        info["trailingPE"] = pe_ttm
    if roe is not None:
        info["returnOnEquity"] = roe
    return info


def make_zero_metrics_yf_info(
    symbol: str = "ZERO",
    name: str = "Real Zero Metrics Inc",
    price: float = 55.0,
) -> Dict[str, Any]:
    """Real zero financial metrics (MD-6 / SC-1 / SC-2 / INV-02)."""
    return {
        "symbol": symbol,
        "shortName": name,
        "exchange": "NMS",
        "currency": "USD",
        "regularMarketPrice": price,
        "previousClose": price,
        "marketCap": 25_000_000_000,
        "trailingPE": 20.0,
        "dividendYield": 0.0,
        "debtToEquity": 0.0,
        "revenueGrowth": 0.0,
        "earningsGrowth": 0.0,
        "grossMargins": 0.0,
        "operatingMargins": 0.05,
        "returnOnEquity": 0.12,
        "currentRatio": 2.0,
        "freeCashflow": 0.0,
        "totalRevenue": 5_000_000_000,
    }


def make_negative_earnings_yf_info(
    symbol: str = "LOSS",
    name: str = "Negative Earnings Corp",
    price: float = 18.0,
) -> Dict[str, Any]:
    """Negative PE / negative growth / negative FCF preset (T2-F11-04)."""
    return {
        "symbol": symbol,
        "shortName": name,
        "exchange": "NMS",
        "currency": "USD",
        "regularMarketPrice": price,
        "previousClose": round(price * 1.02, 4),
        "marketCap": 4_000_000_000,
        "trailingPE": -15.0,
        "revenueGrowth": -0.20,
        "earningsGrowth": -0.30,
        "freeCashflow": -1_000_000_000,
        "totalRevenue": 10_000_000_000,
        "grossMargins": 0.25,
        "operatingMargins": -0.10,
        "returnOnEquity": -0.15,
        "debtToEquity": 180.0,
        "currentRatio": 1.1,
    }


# ---------------------------------------------------------------------------
# Fake Redis (shared in-memory TTL-aware backend for DualModeCache & /health)
# ---------------------------------------------------------------------------
class FakeRedisState:
    """Thread-safe in-memory Redis server fake with TTL and failure injection."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._store: Dict[str, Tuple[bytes, Optional[float]]] = {}
        self.fail_error: Optional[Exception] = None
        self.ping_count: int = 0
        self.get_count: int = 0
        self.set_count: int = 0
        self.delete_count: int = 0
        self.scan_count: int = 0

    def reset(self) -> None:
        with self._lock:
            self._store.clear()
            self.fail_error = None
            self.ping_count = 0
            self.get_count = 0
            self.set_count = 0
            self.delete_count = 0
            self.scan_count = 0

    def set_error(self, exc: Optional[Exception]) -> None:
        with self._lock:
            self.fail_error = exc

    def clear_error(self) -> None:
        with self._lock:
            self.fail_error = None

    def total_ops(self) -> int:
        with self._lock:
            return (
                self.ping_count
                + self.get_count
                + self.set_count
                + self.delete_count
                + self.scan_count
            )

    @staticmethod
    def _norm_key(key: Any) -> str:
        if isinstance(key, (bytes, bytearray)):
            return key.decode("utf-8", errors="replace")
        return str(key)

    @staticmethod
    def _norm_ttl(val: Any) -> float:
        if isinstance(val, timedelta):
            return float(val.total_seconds())
        return float(val)

    def _check_error(self) -> None:
        if self.fail_error is not None:
            raise self.fail_error

    def _purge_if_expired(self, key: str) -> None:
        item = self._store.get(key)
        if item is not None:
            _, exp = item
            if exp is not None and time.monotonic() >= exp:
                self._store.pop(key, None)

    def ping(self) -> bool:
        with self._lock:
            self.ping_count += 1
            self._check_error()
            return True

    def get(self, key: Any, decode_responses: bool = False) -> Any:
        with self._lock:
            self.get_count += 1
            self._check_error()
            k = self._norm_key(key)
            self._purge_if_expired(k)
            item = self._store.get(k)
            if item is None:
                return None
            raw, _ = item
            return raw.decode("utf-8") if decode_responses else raw

    def set(
        self,
        key: Any,
        value: Any,
        ex: Any = None,
        px: Any = None,
    ) -> bool:
        with self._lock:
            self.set_count += 1
            self._check_error()
            k = self._norm_key(key)
            raw = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8")
            raw = bytes(raw)
            exp: Optional[float] = None
            if ex is not None:
                exp = time.monotonic() + self._norm_ttl(ex)
            elif px is not None:
                if isinstance(px, timedelta):
                    exp = time.monotonic() + float(px.total_seconds())
                else:
                    exp = time.monotonic() + float(px) / 1000.0
            self._store[k] = (raw, exp)
            return True

    def delete(self, *keys: Any) -> int:
        with self._lock:
            self.delete_count += 1
            self._check_error()
            removed = 0
            for raw_k in keys:
                k = self._norm_key(raw_k)
                if k in self._store:
                    del self._store[k]
                    removed += 1
            return removed

    def exists(self, *keys: Any) -> int:
        with self._lock:
            self._check_error()
            count = 0
            for raw_k in keys:
                k = self._norm_key(raw_k)
                self._purge_if_expired(k)
                if k in self._store:
                    count += 1
            return count

    def ttl(self, key: Any) -> int:
        with self._lock:
            self._check_error()
            k = self._norm_key(key)
            self._purge_if_expired(k)
            item = self._store.get(k)
            if item is None:
                return -2
            _, exp = item
            if exp is None:
                return -1
            remaining = exp - time.monotonic()
            return max(0, int(math.ceil(remaining)))

    def matching_keys(self, pattern: Any = "*", decode_responses: bool = False) -> List[Any]:
        with self._lock:
            self.scan_count += 1
            self._check_error()
            pat = self._norm_key(pattern)
            now = time.monotonic()
            expired = [k for k, (_, exp) in self._store.items() if exp is not None and now >= exp]
            for k in expired:
                self._store.pop(k, None)
            matched = [k for k in list(self._store.keys()) if fnmatch.fnmatch(k, pat)]
            return matched if decode_responses else [k.encode("utf-8") for k in matched]


class FakeRedisClient:
    """Drop-in client returned by patched `redis.from_url` / `redis.Redis`."""

    def __init__(self, state: FakeRedisState, decode_responses: bool = False) -> None:
        self._state = state
        self._decode_responses = decode_responses

    def ping(self) -> bool:
        return self._state.ping()

    def get(self, key: Any) -> Any:
        return self._state.get(key, decode_responses=self._decode_responses)

    def set(self, key: Any, value: Any, ex: Any = None, px: Any = None, **_: Any) -> bool:
        return self._state.set(key, value, ex=ex, px=px)

    def setex(self, key: Any, time_val: Any, value: Any) -> bool:
        return self._state.set(key, value, ex=time_val)

    def delete(self, *keys: Any) -> int:
        return self._state.delete(*keys)

    def unlink(self, *keys: Any) -> int:
        return self._state.delete(*keys)

    def exists(self, *keys: Any) -> int:
        return self._state.exists(*keys)

    def ttl(self, key: Any) -> int:
        return self._state.ttl(key)

    def keys(self, pattern: Any = "*") -> List[Any]:
        return self._state.matching_keys(pattern=pattern, decode_responses=self._decode_responses)

    def scan(
        self,
        cursor: int = 0,
        match: Optional[Any] = None,
        count: Optional[int] = None,
        **_: Any,
    ) -> Tuple[int, List[Any]]:
        pattern = match if match is not None else "*"
        return 0, self._state.matching_keys(pattern=pattern, decode_responses=self._decode_responses)

    def scan_iter(self, match: Optional[Any] = None, count: Optional[int] = None, **_: Any) -> Iterable[Any]:
        pattern = match if match is not None else "*"
        return iter(self._state.matching_keys(pattern=pattern, decode_responses=self._decode_responses))

    def close(self) -> None:
        return None

    def __enter__(self) -> "FakeRedisClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# External-Boundary Provider Harness (Yahoo v8, yfinance, Tencent, Stooq, LLM)
# ---------------------------------------------------------------------------
@dataclass
class SymbolProfile:
    canonical: str
    name: str
    exchange: str
    currency: str
    timezone: str
    market: str
    bars: List[Dict[str, Any]]
    quote_price: Optional[float] = None
    prev_close: Optional[float] = None
    open_price: Optional[float] = None
    high_price: Optional[float] = None
    low_price: Optional[float] = None
    volume: Optional[float] = None
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    market_cap: Optional[float] = None
    yf_info: Optional[Dict[str, Any]] = None
    yf_info_error: Optional[Exception] = None
    yf_calendar: Dict[str, Any] = field(default_factory=dict)
    adj_factor: Optional[float] = None
    custom_timestamps: Optional[List[int]] = None
    raw_yahoo_override: Optional[Any] = None
    raw_tencent_quote_override: Optional[Any] = None
    raw_tencent_kline_override: Optional[Any] = None
    raw_stooq_override: Optional[Any] = None


class _FakeFastInfo:
    """Minimal yfinance Ticker.fast_info compatible container."""

    def __init__(self, data: Dict[str, Any]) -> None:
        self._data = data

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return self._data.get(key)


class _FakeUrllibResponse:
    """Minimal urllib response object."""

    def __init__(self, status: int, body: bytes, headers: Dict[str, str], url: str) -> None:
        self.status = status
        self._body = body
        self.headers = headers
        self.url = url

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self.status

    def close(self) -> None:
        return None

    def __enter__(self) -> "_FakeUrllibResponse":
        return self

    def __exit__(self, *_: Any) -> None:
        return None


def _period_to_bar_count(period: Optional[str]) -> int:
    mapping = {
        "1d": 2,
        "5d": 5,
        "1mo": 22,
        "3mo": 65,
        "6mo": 130,
        "1y": 255,
        "2y": 510,
        "3y": 760,
        "5y": 1260,
        "ytd": 180,
        "max": 5000,
    }
    if not period:
        return 510
    return mapping.get(str(period).lower().strip(), 510)


class ProviderHarness:
    """Configurable external wire-protocol fake for all market & LLM providers."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.profiles: Dict[str, SymbolProfile] = {}
        self.provider_failures: Dict[Any, Any] = {}
        self.call_log: List[Dict[str, Any]] = []
        self.llm_calls: List[Dict[str, Any]] = []
        self.llm_mode: str = "ok"
        self.llm_response_text: str = (
            "综合 [E1] 与 [E2] 的确定性证据，该标的盈利能力与技术趋势呈现结构化特征，"
            "仍需持续跟踪 [E3] 估值消化与 [E4] 波动率证伪条件。"
        )
        self.llm_custom_handler: Optional[Callable[[str, Dict[str, str], bytes], Tuple[int, bytes, Dict[str, str]]]] = None

    def reset_call_log(self) -> None:
        with self._lock:
            self.call_log.clear()
            self.llm_calls.clear()

    def count_calls(self, provider: Optional[str] = None, symbol: Optional[str] = None) -> int:
        with self._lock:
            norm_sym = self._canonical_key(symbol) if symbol else None
            total = 0
            for entry in self.call_log:
                if provider and entry["provider"] != provider:
                    continue
                if norm_sym and entry.get("canonical") != norm_sym:
                    continue
                total += 1
            return total

    def fail_provider(self, provider: str, error: Any = 500, symbol: Optional[str] = None) -> None:
        with self._lock:
            key = (provider, self._canonical_key(symbol)) if symbol else provider
            self.provider_failures[key] = error

    def clear_failures(self) -> None:
        with self._lock:
            self.provider_failures.clear()

    def fail_all_live_providers(self, symbol: Optional[str] = None, error: Any = 503) -> None:
        for p in ("yahoo_v8", "yfinance", "yfinance_info", "tencent", "tencent_rt", "tencent_kline", "stooq"):
            self.fail_provider(p, error=error, symbol=symbol)

    def _get_failure(self, provider: str, canonical: Optional[str] = None) -> Any:
        with self._lock:
            if canonical and (provider, canonical) in self.provider_failures:
                return self.provider_failures[(provider, canonical)]
            if provider in self.provider_failures:
                return self.provider_failures[provider]
            if provider in ("tencent_rt", "tencent_kline"):
                if canonical and ("tencent", canonical) in self.provider_failures:
                    return self.provider_failures[("tencent", canonical)]
                if "tencent" in self.provider_failures:
                    return self.provider_failures["tencent"]
            return None

    @staticmethod
    def _canonical_key(raw: str) -> str:
        raw_unquoted = urllib.parse.unquote(str(raw or "")).strip()
        if not raw_unquoted:
            return ""
        s = raw_unquoted.upper()
        # Strip Tencent US prefix ONLY when raw started with lowercase "us" (e.g., usNVDA, usBRK-B.N)
        # OR carries a Tencent US exchange suffix (.OQ / .N / .AM). Never strip "US" from "USB"/"USO".
        has_tc_us_suffix = any(s.endswith(suf) for suf in (".OQ", ".N", ".AM"))
        if (raw_unquoted.startswith("us") and len(raw_unquoted) > 2) or (s.startswith("US") and has_tc_us_suffix):
            body = s[2:] if s.startswith("US") else s
            for suffix in (".OQ", ".N", ".AM", ".US"):
                if body.endswith(suffix):
                    body = body[: -len(suffix)]
                    break
            if "-" in body and not body.startswith("^") and "." not in body:
                body = body.replace("-", ".")
            return body
        if s.startswith("SH") and len(s) == 8 and s[2:].isdigit():
            return f"{s[2:]}.SH"
        if s.startswith("SZ") and len(s) == 8 and s[2:].isdigit():
            return f"{s[2:]}.SZ"
        if s.startswith("BJ") and len(s) == 8 and s[2:].isdigit():
            return f"{s[2:]}.BJ"
        if s.startswith("HK") and s[2:].isdigit():
            return f"{int(s[2:]):04d}.HK"
        # Stooq suffixes
        if s.endswith(".US"):
            body = s[:-3]
            if "-" in body and not body.startswith("^"):
                body = body.replace("-", ".")
            return body
        if s.endswith(".HK"):
            code = s[:-3]
            if code.isdigit():
                return f"{int(code):04d}.HK"
            return s
        if s.endswith(".SS"):
            return f"{s[:-3]}.SH"
        if s.endswith(".SH") or s.endswith(".SZ") or s.endswith(".BJ"):
            return s
        if len(s) == 6 and s.isdigit():
            # Check BSE ("4", "8", "92") BEFORE Shanghai ("6", "9") so "920001" -> "920001.BJ"
            if s.startswith(("4", "8", "92")):
                return f"{s}.BJ"
            if s.startswith(("6", "9")):
                return f"{s}.SH"
            return f"{s}.SZ"
        # Yahoo BRK-B -> BRK.B
        if "-" in s and not s.startswith("^") and "." not in s:
            return s.replace("-", ".")
        return s

    def register_symbol(
        self,
        symbol: str,
        bars: Optional[List[Dict[str, Any]]] = None,
        name: Optional[str] = None,
        exchange: Optional[str] = None,
        currency: Optional[str] = None,
        timezone_name: Optional[str] = None,
        market: Optional[str] = None,
        quote_price: Optional[float] = None,
        prev_close: Optional[float] = None,
        pe_ratio: Optional[float] = 28.0,
        pb_ratio: Optional[float] = 6.0,
        market_cap: Optional[float] = 500_000_000_000.0,
        volume: Optional[float] = None,
        yf_info: Optional[Dict[str, Any]] = None,
        yf_info_error: Optional[Exception] = None,
        yf_calendar: Optional[Dict[str, Any]] = None,
        adj_factor: Optional[float] = None,
        custom_timestamps: Optional[List[int]] = None,
        raw_yahoo_override: Optional[Any] = None,
        raw_tencent_quote_override: Optional[Any] = None,
        raw_tencent_kline_override: Optional[Any] = None,
        raw_stooq_override: Optional[Any] = None,
    ) -> SymbolProfile:
        canonical = self._canonical_key(symbol)
        if canonical.endswith(".HK"):
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = (
                "hk_equity", "Asia/Hong_Kong", "HKD", "HKG",
            )
        elif canonical.endswith((".SH", ".SZ", ".BJ")):
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = (
                "a_share", "Asia/Shanghai", "CNY", "SSE" if canonical.endswith(".SH") else "SZSE",
            )
        else:
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = (
                "us_equity", "America/New_York", "USD", "NMS",
            )

        bars_data = copy.deepcopy(bars) if bars is not None else generate_ohlcv_bars(count=260, seed=abs(hash(canonical)) % 10000)
        last_close = quote_price if quote_price is not None else (bars_data[-1]["close"] if bars_data else 100.0)
        prev_c = prev_close if prev_close is not None else (bars_data[-2]["close"] if len(bars_data) >= 2 else last_close)
        vol = volume if volume is not None else (bars_data[-1]["volume"] if bars_data else 10_000_000.0)

        if yf_info is None:
            yf_info = make_strong_yf_info(
                symbol=canonical,
                name=name or f"{canonical} Corp",
                price=last_close,
                currency=currency or inferred_ccy,
                exchange=exchange or inferred_exch,
            )
            if pe_ratio is not None:
                yf_info["trailingPE"] = pe_ratio
            if pb_ratio is not None:
                yf_info["priceToBook"] = pb_ratio
            if market_cap is not None:
                yf_info["marketCap"] = market_cap

        profile = SymbolProfile(
            canonical=canonical,
            name=name or yf_info.get("shortName") or canonical,
            exchange=exchange or inferred_exch,
            currency=currency or inferred_ccy,
            timezone=timezone_name or inferred_tz,
            market=market or inferred_market,
            bars=bars_data,
            quote_price=last_close,
            prev_close=prev_c,
            open_price=bars_data[-1]["open"] if bars_data else last_close,
            high_price=bars_data[-1]["high"] if bars_data else last_close,
            low_price=bars_data[-1]["low"] if bars_data else last_close,
            volume=vol,
            pe_ratio=pe_ratio,
            pb_ratio=pb_ratio,
            market_cap=market_cap,
            yf_info=copy.deepcopy(yf_info),
            yf_info_error=yf_info_error,
            yf_calendar=copy.deepcopy(yf_calendar or {}),
            adj_factor=adj_factor,
            custom_timestamps=list(custom_timestamps) if custom_timestamps else None,
            raw_yahoo_override=raw_yahoo_override,
            raw_tencent_quote_override=raw_tencent_quote_override,
            raw_tencent_kline_override=raw_tencent_kline_override,
            raw_stooq_override=raw_stooq_override,
        )
        with self._lock:
            self.profiles[canonical] = profile
        return profile

    def set_vix(self, price: Optional[float]) -> None:
        """Set ^VIX to a specific price or make ^VIX unavailable across all providers."""
        if price is None:
            self.fail_all_live_providers(symbol="^VIX", error=503)
            with self._lock:
                self.profiles.pop("^VIX", None)
        else:
            with self._lock:
                for p in ("yahoo_v8", "yfinance", "yfinance_info", "tencent", "tencent_rt", "tencent_kline", "stooq"):
                    self.provider_failures.pop((p, "^VIX"), None)
            vix_bars = generate_ohlcv_bars(count=60, start_price=float(price), flat=True, base_volume=0.0)
            self.register_symbol(
                "^VIX",
                bars=vix_bars,
                name="CBOE Volatility Index",
                exchange="WCB",
                currency="USD",
                timezone_name="America/New_York",
                market="us_equity",
                quote_price=float(price),
                prev_close=float(price),
                pe_ratio=None,
                pb_ratio=None,
                market_cap=None,
                yf_info={
                    "symbol": "^VIX",
                    "shortName": "CBOE Volatility Index",
                    "regularMarketPrice": float(price),
                    "previousClose": float(price),
                    "currency": "USD",
                },
            )

    def register_default_market(self) -> None:
        """Populate default US indices, screener universe, and cross-market equities."""
        # Indices
        for idx_sym, base_p, seed in (
            ("SPY", 520.0, 101),
            ("QQQ", 460.0, 102),
            ("DIA", 400.0, 103),
        ):
            self.register_symbol(
                idx_sym,
                bars=generate_ohlcv_bars(count=280, start_price=base_p, daily_return=0.0005, volatility=0.008, seed=seed),
                name=f"{idx_sym} ETF",
                pe_ratio=22.0,
                pb_ratio=4.0,
                market_cap=500_000_000_000.0,
            )
        self.set_vix(16.5)

        # Primary US screener universe (21 symbols)
        for idx, sym in enumerate(SCREENER_UNIVERSE_SYMBOLS):
            base_p = 80.0 + idx * 15.0
            daily_ret = 0.0016 if sym in ("NVDA", "AAPL", "MSFT", "AVGO", "COST") else 0.0006
            bars = generate_ohlcv_bars(
                count=280,
                start_price=base_p,
                daily_return=daily_ret,
                volatility=0.011,
                breakout_tail=(sym == "NVDA"),
                seed=200 + idx,
            )
            info = make_strong_yf_info(
                symbol=sym,
                name=f"{sym} Corporation",
                price=bars[-1]["close"],
                next_earnings_days=28,
            )
            self.register_symbol(
                sym,
                bars=bars,
                name=f"{sym} Corporation",
                pe_ratio=28.0,
                pb_ratio=12.0,
                market_cap=1_500_000_000_000.0 if sym in ("NVDA", "AAPL", "MSFT") else 250_000_000_000.0,
                yf_info=info,
            )

        # Dotted US ticker
        brk_bars = generate_ohlcv_bars(count=260, start_price=410.0, daily_return=0.0007, volatility=0.007, seed=301)
        self.register_symbol(
            "BRK.B",
            bars=brk_bars,
            name="Berkshire Hathaway Inc.",
            pe_ratio=19.5,
            pb_ratio=1.6,
            market_cap=950_000_000_000.0,
            yf_info=make_strong_yf_info(symbol="BRK-B", name="Berkshire Hathaway Inc.", price=brk_bars[-1]["close"]),
        )

        # HK equities
        hk_bars = generate_ohlcv_bars(count=260, start_price=360.0, daily_return=0.0009, volatility=0.013, seed=401)
        self.register_symbol(
            "0700.HK",
            bars=hk_bars,
            name="腾讯控股",
            currency="HKD",
            timezone_name="Asia/Hong_Kong",
            market="hk_equity",
            pe_ratio=18.5,
            pb_ratio=3.8,
            market_cap=3_800_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="0700.HK", name="腾讯控股", price=hk_bars[-1]["close"], currency="HKD", exchange="HKG",
            ),
        )
        baba_bars = generate_ohlcv_bars(count=260, start_price=85.0, daily_return=0.0005, volatility=0.015, seed=402)
        self.register_symbol(
            "9988.HK",
            bars=baba_bars,
            name="阿里巴巴-W",
            currency="HKD",
            timezone_name="Asia/Hong_Kong",
            market="hk_equity",
            pe_ratio=14.0,
            pb_ratio=1.8,
            market_cap=1_600_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="9988.HK", name="阿里巴巴-W", price=baba_bars[-1]["close"], currency="HKD", exchange="HKG",
            ),
        )

        # A-Share & BSE equities
        mt_bars = generate_ohlcv_bars(count=260, start_price=1500.0, daily_return=0.0006, volatility=0.010, base_volume=1_500_000.0, seed=501)
        self.register_symbol(
            "600519.SH",
            bars=mt_bars,
            name="贵州茅台",
            currency="CNY",
            timezone_name="Asia/Shanghai",
            market="a_share",
            volume=1_500_000.0,
            pe_ratio=24.0,
            pb_ratio=8.5,
            market_cap=2_100_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="600519.SS", name="贵州茅台", price=mt_bars[-1]["close"], currency="CNY", exchange="SHH",
            ),
        )
        wly_bars = generate_ohlcv_bars(count=260, start_price=135.0, daily_return=0.0005, volatility=0.012, base_volume=8_000_000.0, seed=502)
        self.register_symbol(
            "000858.SZ",
            bars=wly_bars,
            name="五粮液",
            currency="CNY",
            timezone_name="Asia/Shanghai",
            market="a_share",
            volume=8_000_000.0,
            pe_ratio=17.5,
            pb_ratio=4.2,
            market_cap=550_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="000858.SZ", name="五粮液", price=wly_bars[-1]["close"], currency="CNY", exchange="SHZ",
            ),
        )
        bse_bars = generate_ohlcv_bars(count=260, start_price=18.0, daily_return=0.0008, volatility=0.016, base_volume=2_000_000.0, seed=503)
        self.register_symbol(
            "430047.BJ",
            bars=bse_bars,
            name="诺思兰德",
            currency="CNY",
            timezone_name="Asia/Shanghai",
            market="a_share",
            volume=2_000_000.0,
            pe_ratio=32.0,
            pb_ratio=4.0,
            market_cap=5_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="430047.BJ", name="诺思兰德", price=bse_bars[-1]["close"], currency="CNY", exchange="BSE",
            ),
        )

        # HK & A-Share market benchmarks (mirroring SPY/QQQ/DIA for US)
        hk_bench_bars = generate_ohlcv_bars(count=260, start_price=20.0, daily_return=0.0004, volatility=0.009, seed=499)
        self.register_symbol(
            "2800.HK",
            bars=hk_bench_bars,
            name="盈富基金",
            currency="HKD",
            timezone_name="Asia/Hong_Kong",
            market="hk_equity",
            pe_ratio=11.0,
            pb_ratio=1.1,
            market_cap=150_000_000_000.0,
            yf_info=make_strong_yf_info(
                symbol="2800.HK", name="盈富基金", price=hk_bench_bars[-1]["close"], currency="HKD", exchange="HKG",
            ),
        )
        cn_bench_bars = generate_ohlcv_bars(count=260, start_price=3800.0, daily_return=0.0003, volatility=0.009, base_volume=25_000_000.0, seed=599)
        self.register_symbol(
            "000300.SH",
            bars=cn_bench_bars,
            name="沪深300",
            currency="CNY",
            timezone_name="Asia/Shanghai",
            market="a_share",
            volume=25_000_000.0,
            pe_ratio=12.5,
            pb_ratio=1.4,
            market_cap=None,
            yf_info=make_strong_yf_info(
                symbol="000300.SS", name="沪深300", price=cn_bench_bars[-1]["close"], currency="CNY", exchange="SHH",
            ),
        )

    # -- Builders for external wire payloads ---------------------------------
    def _build_yahoo_v8_response(
        self, raw_sym: str, params: Dict[str, str]
    ) -> Tuple[int, bytes, Dict[str, str]]:
        canonical = self._canonical_key(raw_sym)
        with self._lock:
            self.call_log.append(
                {"provider": "yahoo_v8", "symbol": raw_sym, "canonical": canonical, "params": dict(params)}
            )
            profile = self.profiles.get(canonical)

        fail = self._get_failure("yahoo_v8", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, json.dumps({"chart": {"result": None, "error": {"description": f"HTTP {fail}"}}}).encode("utf-8"), {"Content-Type": "application/json"}
        if fail == "empty":
            return 200, json.dumps({"chart": {"result": [], "error": None}}).encode("utf-8"), {"Content-Type": "application/json"}

        if profile is None:
            return 404, json.dumps({"chart": {"result": None, "error": {"description": "Not Found"}}}).encode("utf-8"), {"Content-Type": "application/json"}

        if profile.raw_yahoo_override is not None:
            ov = profile.raw_yahoo_override
            if callable(ov):
                return ov(raw_sym, params)
            if isinstance(ov, tuple) and len(ov) == 3:
                return ov
            return 200, json.dumps(ov).encode("utf-8"), {"Content-Type": "application/json"}

        range_str = params.get("range", "2y")
        take = _period_to_bar_count(range_str)
        bars = profile.bars[-take:] if profile.bars else []

        tz = ZoneInfo(profile.timezone)
        timestamps: List[int] = []
        if profile.custom_timestamps and len(profile.custom_timestamps) >= len(bars):
            timestamps = list(profile.custom_timestamps[-len(bars):])
        else:
            for b in bars:
                y, m, d = (int(x) for x in b["date"].split("-"))
                # Market-local 15:00 guarantees exact market-timezone date round-trip.
                local_dt = datetime(y, m, d, 15, 0, 0, tzinfo=tz)
                timestamps.append(int(local_dt.astimezone(timezone.utc).timestamp()))

        opens = [b["open"] for b in bars]
        highs = [b["high"] for b in bars]
        lows = [b["low"] for b in bars]
        closes = [b["close"] for b in bars]
        volumes = [b["volume"] for b in bars]
        adj_factor = profile.adj_factor if profile.adj_factor is not None else 1.0
        adjcloses = [round(c * adj_factor, 4) for c in closes]

        last_price = profile.quote_price if profile.quote_price is not None else (closes[-1] if closes else 0.0)
        prev_close = profile.prev_close if profile.prev_close is not None else (closes[-2] if len(closes) >= 2 else last_price)
        high_52w = max(highs) if highs else last_price
        low_52w = min(lows) if lows else last_price

        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "symbol": urllib.parse.unquote(raw_sym),
                            "shortName": profile.name,
                            "longName": profile.name,
                            "exchangeName": profile.exchange,
                            "currency": profile.currency,
                            "exchangeTimezoneName": profile.timezone,
                            "regularMarketPrice": round(last_price * adj_factor, 4) if profile.adj_factor else last_price,
                            "previousClose": round(prev_close * adj_factor, 4) if profile.adj_factor else prev_close,
                            "chartPreviousClose": round(prev_close * adj_factor, 4) if profile.adj_factor else prev_close,
                            "regularMarketDayHigh": profile.high_price or last_price,
                            "regularMarketDayLow": profile.low_price or last_price,
                            "regularMarketVolume": profile.volume or 0.0,
                            "fiftyTwoWeekHigh": high_52w,
                            "fiftyTwoWeekLow": low_52w,
                        },
                        "timestamp": timestamps,
                        "indicators": {
                            "quote": [
                                {
                                    "open": opens,
                                    "high": highs,
                                    "low": lows,
                                    "close": closes,
                                    "volume": volumes,
                                }
                            ],
                            "adjclose": [{"adjclose": adjcloses}],
                        },
                    }
                ],
                "error": None,
            }
        }
        return 200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_tencent_quote_response(self, query_q: str) -> Tuple[int, bytes, Dict[str, str]]:
        codes = [c.strip() for c in query_q.split(",") if c.strip()]
        first_code = codes[0] if codes else ""
        canonical = self._canonical_key(first_code)
        with self._lock:
            self.call_log.append(
                {"provider": "tencent_rt", "symbol": first_code, "canonical": canonical, "params": {"q": query_q}}
            )

        fail = self._get_failure("tencent_rt", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, b"error", {"Content-Type": "text/plain; charset=GBK"}

        lines: List[str] = []
        for code in codes:
            c_key = self._canonical_key(code)
            c_fail = self._get_failure("tencent_rt", c_key)
            if isinstance(c_fail, Exception):
                raise c_fail
            if isinstance(c_fail, int):
                return c_fail, b"error", {"Content-Type": "text/plain; charset=GBK"}

            with self._lock:
                profile = self.profiles.get(c_key)

            if profile is None:
                lines.append('v_pv_none_match="1";')
                continue

            if profile.raw_tencent_quote_override is not None:
                ov = profile.raw_tencent_quote_override
                if callable(ov):
                    return ov(code)
                if isinstance(ov, bytes):
                    return 200, ov, {"Content-Type": "application/x-javascript; charset=GBK"}
                return 200, str(ov).encode("gbk", errors="replace"), {"Content-Type": "application/x-javascript; charset=GBK"}

            parts = [""] * 55
            is_cn = code.lower().startswith(("sh", "sz", "bj"))
            parts[0] = "1" if code.lower().startswith("sh") else ("51" if code.lower().startswith("sz") else ("100" if code.lower().startswith("hk") else "200"))
            parts[1] = profile.name
            parts[2] = code
            price = profile.quote_price if profile.quote_price is not None else 0.0
            prev = profile.prev_close if profile.prev_close is not None else price
            chg = round(price - prev, 4)
            chg_pct = round((chg / prev) * 100.0, 2) if prev > 0 else 0.0
            raw_vol = profile.volume or 0.0
            # Authentic Tencent convention: CN A-share volume at idx 6 is in lots (1 lot = 100 shares).
            tc_vol = int(round(raw_vol / 100.0)) if is_cn else int(round(raw_vol))
            parts[3] = f"{price:.4f}"
            parts[4] = f"{prev:.4f}"
            parts[5] = f"{(profile.open_price or price):.4f}"
            parts[6] = str(tc_vol)
            parts[31] = f"{chg:.4f}"
            parts[32] = f"{chg_pct:.2f}"
            parts[33] = f"{(profile.high_price or price):.4f}"
            parts[34] = f"{(profile.low_price or price):.4f}"
            parts[36] = str(tc_vol)
            parts[39] = f"{profile.pe_ratio:.2f}" if profile.pe_ratio is not None else ""
            if profile.market_cap is not None:
                mkt_yi = profile.market_cap / 1e8
                parts[44] = f"{mkt_yi:.2f}"
                parts[45] = f"{mkt_yi:.2f}"
            parts[46] = f"{profile.pb_ratio:.2f}" if profile.pb_ratio is not None else ""
            if profile.bars:
                parts[48] = f"{max(b['high'] for b in profile.bars):.4f}"
                parts[49] = f"{min(b['low'] for b in profile.bars):.4f}"

            lines.append(f'v_{code}="{"~".join(parts)}";')

        body = "\n".join(lines).encode("gbk", errors="replace")
        return 200, body, {"Content-Type": "application/x-javascript; charset=GBK"}

    def _build_tencent_kline_response(self, param: str) -> Tuple[int, bytes, Dict[str, str]]:
        segments = param.split(",")
        code = segments[0].strip() if segments else ""
        count = 520
        if len(segments) >= 5 and segments[4].isdigit():
            count = int(segments[4])
        canonical = self._canonical_key(code)

        with self._lock:
            self.call_log.append(
                {"provider": "tencent_kline", "symbol": code, "canonical": canonical, "params": {"param": param}}
            )
            profile = self.profiles.get(canonical)

        fail = self._get_failure("tencent_kline", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, b"{}", {"Content-Type": "application/json"}

        if profile is None:
            return 200, json.dumps({"code": 0, "msg": "", "data": {}}).encode("utf-8"), {"Content-Type": "application/json"}

        if profile.raw_tencent_kline_override is not None:
            ov = profile.raw_tencent_kline_override
            if callable(ov):
                return ov(code, param)
            return 200, json.dumps(ov).encode("utf-8"), {"Content-Type": "application/json"}

        bars = profile.bars[-count:] if profile.bars else []
        is_cn = code.lower().startswith(("sh", "sz", "bj"))
        rows = [
            [
                b["date"],
                f"{b['open']:.4f}",
                f"{b['close']:.4f}",
                f"{b['high']:.4f}",
                f"{b['low']:.4f}",
                f"{(b['volume'] / 100.0 if is_cn else b['volume']):.2f}",
            ]
            for b in bars
        ]
        payload = {"code": 0, "msg": "", "data": {code: {"qfqday": rows, "day": rows}}}
        return 200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_stooq_response(self, sym_param: str) -> Tuple[int, bytes, Dict[str, str]]:
        canonical = self._canonical_key(sym_param)
        with self._lock:
            self.call_log.append(
                {"provider": "stooq", "symbol": sym_param, "canonical": canonical, "params": {"s": sym_param}}
            )
            profile = self.profiles.get(canonical)

        fail = self._get_failure("stooq", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, b"error", {"Content-Type": "text/plain"}

        if profile is None:
            return 200, b"No data", {"Content-Type": "text/plain"}

        if profile.raw_stooq_override is not None:
            ov = profile.raw_stooq_override
            if callable(ov):
                return ov(sym_param)
            return 200, str(ov).encode("utf-8"), {"Content-Type": "text/csv"}

        lines = ["Date,Open,High,Low,Close,Volume"]
        for b in profile.bars:
            lines.append(f"{b['date']},{b['open']},{b['high']},{b['low']},{b['close']},{b['volume']}")
        return 200, "\n".join(lines).encode("utf-8"), {"Content-Type": "text/csv"}

    def _build_llm_response(
        self, url: str, method: str, headers: Dict[str, str], body: bytes
    ) -> Tuple[int, bytes, Dict[str, str]]:
        body_text = body.decode("utf-8", errors="replace") if body else ""
        try:
            parsed_body = json.loads(body_text) if body_text else {}
        except Exception:
            parsed_body = {"raw": body_text}

        with self._lock:
            self.llm_calls.append(
                {
                    "url": url,
                    "method": method,
                    "headers": dict(headers),
                    "body": parsed_body,
                }
            )
            mode = self.llm_mode
            resp_text = self.llm_response_text
            custom = self.llm_custom_handler

        if custom is not None:
            return custom(url, headers, body)

        if mode == "timeout":
            raise httpx.ReadTimeout("Mocked LLM request timed out")
        if mode == "http_500":
            err = {"error": {"message": "Upstream LLM 500 internal error", "type": "server_error"}}
            return 500, json.dumps(err).encode("utf-8"), {"Content-Type": "application/json"}
        if mode == "http_500_echo_secret":
            auth_val = headers.get("Authorization") or headers.get("authorization") or headers.get("x-api-key") or ""
            err = {"error": {"message": f"Upstream failed while authenticating {auth_val}", "type": "auth_error"}}
            return 500, json.dumps(err).encode("utf-8"), {"Content-Type": "application/json"}
        if mode == "http_401":
            err = {"error": {"message": "Unauthorized API key", "type": "invalid_api_key"}}
            return 401, json.dumps(err).encode("utf-8"), {"Content-Type": "application/json"}
        if mode == "malformed_json":
            return 200, b"not-valid-json{{{", {"Content-Type": "application/json"}

        payload = {
            "id": "chatcmpl-e2e-deterministic",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": parsed_body.get("model", "deepseek-chat"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": resp_text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 48, "total_tokens": 168},
        }
        return 200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), {"Content-Type": "application/json"}

    def dispatch_http(
        self, url: str, method: str = "GET", headers: Optional[Dict[str, str]] = None, body: bytes = b""
    ) -> Tuple[int, bytes, Dict[str, str]]:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items() if v}

        # 1. Yahoo Finance v8 chart API
        if host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com") and "/v8/finance/chart/" in path:
            raw_sym = path.split("/v8/finance/chart/", 1)[1].strip("/")
            return self._build_yahoo_v8_response(raw_sym, query)

        # 2. Tencent Quote API (real URL uses path `/q=sh600519`, or query `?q=...`)
        if host == "qt.gtimg.cn":
            q_val = query.get("q", "")
            if not q_val and "q=" in path:
                q_val = path.split("q=", 1)[1].split("&", 1)[0]
            elif not q_val and "q=" in parsed.query:
                q_val = parsed.query.split("q=", 1)[1].split("&", 1)[0]
            return self._build_tencent_quote_response(q_val)

        # 3. Tencent Kline API
        if host == "web.ifzq.gtimg.cn":
            return self._build_tencent_kline_response(query.get("param", ""))

        # 4. Stooq CSV API (accept both `/q/d/l/` and `/q/d/l`)
        if host in ("stooq.com", "www.stooq.com") and path.rstrip("/") == "/q/d/l":
            return self._build_stooq_response(query.get("s", ""))

        # 5. OpenAI-compatible / DeepSeek / Anthropic LLM endpoints
        if (
            "/chat/completions" in path
            or "/v1/messages" in path
            or host in ("api.deepseek.com", "api.openai.com", "api.anthropic.com", "llm.e2e.local")
        ):
            return self._build_llm_response(url, method, headers or {}, body)

        raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked external network call to {url}")

    # -- yfinance.Ticker boundary fake ---------------------------------------
    def make_yf_ticker(self, raw_sym: str) -> Any:
        harness = self
        canonical = self._canonical_key(raw_sym)

        class _FakeTicker:
            def __init__(self, symbol: str) -> None:
                self.ticker = symbol
                self._canonical = canonical

            def history(
                self,
                period: str = "1y",
                interval: str = "1d",
                auto_adjust: bool = True,
                start: Any = None,
                end: Any = None,
                **_: Any,
            ) -> pd.DataFrame:
                with harness._lock:
                    harness.call_log.append(
                        {
                            "provider": "yfinance",
                            "symbol": self.ticker,
                            "canonical": self._canonical,
                            "params": {"period": period, "interval": interval},
                        }
                    )
                    profile = harness.profiles.get(self._canonical)

                fail = harness._get_failure("yfinance", self._canonical)
                if isinstance(fail, Exception):
                    raise fail
                if fail is not None:
                    raise RuntimeError(f"Mocked yfinance history failure: {fail}")
                if profile is None or not profile.bars:
                    return pd.DataFrame()

                take = _period_to_bar_count(period)
                bars = profile.bars[-take:]
                idx = pd.to_datetime([b["date"] for b in bars])
                return pd.DataFrame(
                    {
                        "Open": [b["open"] for b in bars],
                        "High": [b["high"] for b in bars],
                        "Low": [b["low"] for b in bars],
                        "Close": [b["close"] for b in bars],
                        "Volume": [b["volume"] for b in bars],
                    },
                    index=idx,
                )

            @property
            def info(self) -> Dict[str, Any]:
                with harness._lock:
                    harness.call_log.append(
                        {
                            "provider": "yfinance_info",
                            "symbol": self.ticker,
                            "canonical": self._canonical,
                            "params": {},
                        }
                    )
                    profile = harness.profiles.get(self._canonical)

                for key in ("yfinance_info", "yfinance"):
                    fail = harness._get_failure(key, self._canonical)
                    if isinstance(fail, Exception):
                        raise fail
                    if fail is not None:
                        raise RuntimeError(f"Mocked yfinance info failure: {fail}")

                if profile is None:
                    return {}
                if profile.yf_info_error is not None:
                    raise profile.yf_info_error
                return copy.deepcopy(profile.yf_info or {})

            @property
            def fast_info(self) -> _FakeFastInfo:
                with harness._lock:
                    profile = harness.profiles.get(self._canonical)
                fail = harness._get_failure("yfinance", self._canonical)
                if isinstance(fail, Exception):
                    raise fail
                if fail is not None:
                    raise RuntimeError(f"Mocked yfinance fast_info failure: {fail}")
                if profile is None:
                    return _FakeFastInfo({})
                high_52 = max((b["high"] for b in profile.bars), default=profile.quote_price)
                low_52 = min((b["low"] for b in profile.bars), default=profile.quote_price)
                return _FakeFastInfo(
                    {
                        "last_price": profile.quote_price,
                        "previous_close": profile.prev_close,
                        "open": profile.open_price,
                        "day_high": profile.high_price,
                        "day_low": profile.low_price,
                        "last_volume": profile.volume,
                        "market_cap": profile.market_cap,
                        "currency": profile.currency,
                        "exchange": profile.exchange,
                        "year_high": high_52,
                        "year_low": low_52,
                    }
                )

            @property
            def calendar(self) -> Dict[str, Any]:
                with harness._lock:
                    profile = harness.profiles.get(self._canonical)
                return copy.deepcopy(profile.yf_calendar) if profile else {}

        return _FakeTicker(raw_sym)


# ---------------------------------------------------------------------------
# Contract-safe helper utilities exposed to tests via `e2e_helpers`
# ---------------------------------------------------------------------------
def _iter_active_backend_modules() -> Iterator[Tuple[str, types.ModuleType]]:
    """Yield `(mod_name, module)` for all loaded active backend modules."""
    for mod_name, mod in list(sys.modules.items()):
        if mod is None:
            continue
        if any(mod_name == p or mod_name.startswith(f"{p}.") for p in ACTIVE_BACKEND_PREFIXES):
            yield mod_name, mod


def _get_loaded_dual_mode_cache_cls() -> Optional[type]:
    cache_mod = sys.modules.get("data_gateway.cache")
    if cache_mod is None:
        return None
    cls = getattr(cache_mod, "DualModeCache", None)
    return cls if isinstance(cls, type) else None


def clear_runtime_caches() -> None:
    """Clear all in-memory / DualModeCache instances across loaded active backend modules."""
    dual_cls = _get_loaded_dual_mode_cache_cls()
    known_mod_cache_attrs = (
        "cache",
        "dual_cache",
        "default_cache",
        "market_cache",
        "_cache",
        "_score_cache",
        "score_cache",
        "_research_cache",
    )
    known_gw_cache_attrs = (
        "cache",
        "_cache",
        "_quote_cache",
        "_bars_cache",
        "_fundamentals_cache",
        "_memory_cache",
    )

    seen_ids: set[int] = set()
    candidates: List[Any] = []

    def _add_candidate(obj: Any) -> None:
        if obj is None or isinstance(obj, type):
            return
        oid = id(obj)
        if oid not in seen_ids:
            seen_ids.add(oid)
            candidates.append(obj)

    for _, mod in _iter_active_backend_modules():
        try:
            mod_vars = vars(mod)
        except TypeError:
            continue
        for attr_name, attr_val in list(mod_vars.items()):
            if dual_cls is not None and isinstance(attr_val, dual_cls):
                _add_candidate(attr_val)
            elif attr_name in known_mod_cache_attrs:
                _add_candidate(attr_val)
            if attr_name == "gateway" and attr_val is not None and not isinstance(attr_val, type):
                for gw_attr in known_gw_cache_attrs:
                    _add_candidate(getattr(attr_val, gw_attr, None))
                try:
                    gw_vars = vars(attr_val)
                except TypeError:
                    gw_vars = {}
                for _, gv in list(gw_vars.items()):
                    if dual_cls is not None and isinstance(gv, dual_cls):
                        _add_candidate(gv)

    for obj in candidates:
        if hasattr(obj, "invalidate_prefix") and callable(obj.invalidate_prefix):
            try:
                obj.invalidate_prefix("")
            except Exception:
                pass
        if hasattr(obj, "clear") and callable(obj.clear):
            try:
                obj.clear()
            except Exception:
                pass
        for inner_attr in ("_memory", "_store", "_data"):
            inner = getattr(obj, inner_attr, None)
            if isinstance(inner, dict):
                inner.clear()


def _safe_patch_setting(monkeypatch: pytest.MonkeyPatch, settings_obj: Any, attr: str, value: Any) -> None:
    """Safely patch a Pydantic v2 BaseSettings field only if defined on the model."""
    if hasattr(settings_obj, attr):
        monkeypatch.setattr(settings_obj, attr, value)


def make_dual_mode_cache(
    monkeypatch: pytest.MonkeyPatch,
    use_redis: bool = False,
    redis_url: str = "redis://localhost:6379/0",
    max_memory_items: Optional[int] = None,
    reconnect_cooldown_seconds: Optional[float] = None,
) -> Any:
    """Construct `DualModeCache` via signature inspection + `settings` patching."""
    from config import settings
    from data_gateway.cache import DualModeCache

    _safe_patch_setting(monkeypatch, settings, "USE_REDIS", use_redis)
    _safe_patch_setting(monkeypatch, settings, "REDIS_URL", redis_url)

    sig = inspect.signature(DualModeCache.__init__)
    params = sig.parameters
    kwargs: Dict[str, Any] = {}
    if "use_redis" in params:
        kwargs["use_redis"] = use_redis
    if "redis_url" in params:
        kwargs["redis_url"] = redis_url if use_redis else ""
    if max_memory_items is not None:
        for name in ("max_memory_items", "max_items", "max_size", "capacity"):
            if name in params:
                kwargs[name] = max_memory_items
                break
    if reconnect_cooldown_seconds is not None:
        for name in ("reconnect_cooldown_seconds", "redis_cooldown_seconds", "cooldown_seconds"):
            if name in params:
                kwargs[name] = reconnect_cooldown_seconds
                break
    return DualModeCache(**kwargs)


def reconfigure_gateway_cache(
    monkeypatch: pytest.MonkeyPatch,
    use_redis: bool,
    redis_url: str = "redis://localhost:6379/0",
    reconnect_cooldown_seconds: Optional[float] = None,
) -> Any:
    """Switch ALL active backend `DualModeCache` bindings between memory LRU and Redis cleanly."""
    from config import settings
    from data_gateway.cache import DualModeCache

    _safe_patch_setting(monkeypatch, settings, "USE_REDIS", use_redis)
    _safe_patch_setting(monkeypatch, settings, "REDIS_URL", redis_url)
    monkeypatch.setenv("USE_REDIS", "true" if use_redis else "false")
    monkeypatch.setenv("REDIS_URL", redis_url)

    fresh_cache = make_dual_mode_cache(
        monkeypatch,
        use_redis=use_redis,
        redis_url=redis_url,
        reconnect_cooldown_seconds=reconnect_cooldown_seconds,
    )

    # Scan ALL loaded active backend modules & gateway singletons for ANY DualModeCache binding.
    for _, mod in _iter_active_backend_modules():
        try:
            mod_vars = vars(mod)
        except TypeError:
            continue
        for attr_name, attr_val in list(mod_vars.items()):
            if isinstance(attr_val, DualModeCache):
                monkeypatch.setattr(mod, attr_name, fresh_cache)
            elif attr_name == "gateway" and attr_val is not None and not isinstance(attr_val, type):
                for gw_attr in ("cache", "_cache"):
                    if hasattr(attr_val, gw_attr):
                        monkeypatch.setattr(attr_val, gw_attr, fresh_cache)
                if hasattr(attr_val, "resilience") and hasattr(attr_val.resilience, "reset"):
                    attr_val.resilience.reset()
                try:
                    gw_vars = vars(attr_val)
                except TypeError:
                    gw_vars = {}
                for k, v in list(gw_vars.items()):
                    if isinstance(v, DualModeCache):
                        monkeypatch.setattr(attr_val, k, fresh_cache)

    cache_mod = sys.modules.get("data_gateway.cache")
    if cache_mod is not None:
        for attr in ("cache", "dual_cache", "default_cache", "market_cache"):
            if hasattr(cache_mod, attr):
                monkeypatch.setattr(cache_mod, attr, fresh_cache)
    return fresh_cache


_UNSET = object()


def inspect_vibe_trading_adapter(adapter: Any) -> Dict[str, Any]:
    """Contract-flexible inspection of `VibeTradingAdapter` fallback chains & brokers."""
    collected: Dict[str, Any] = {}
    for attr in ("get_status", "status"):
        if hasattr(adapter, attr):
            val = getattr(adapter, attr)
            res = val() if callable(val) else val
            if res is not None:
                collected[attr] = res
                break
    if hasattr(adapter, "get_fallback_chains") and callable(adapter.get_fallback_chains):
        collected["fallback_chains"] = adapter.get_fallback_chains()
    elif hasattr(adapter, "fallback_chains"):
        collected["fallback_chains"] = getattr(adapter, "fallback_chains")
    elif hasattr(adapter, "get_fallback_chain") and callable(adapter.get_fallback_chain):
        collected["fallback_chains"] = {
            mkt: adapter.get_fallback_chain(mkt) for mkt in ("us_equity", "hk_equity", "a_share")
        }
    for attr in ("get_brokers", "get_broker_matrix", "broker_matrix", "brokers"):
        if hasattr(adapter, attr):
            val = getattr(adapter, attr)
            res = val() if callable(val) else val
            if res is not None:
                collected["brokers"] = res
                break
    return collected


def discover_indicator_compute_fn() -> Callable[..., Any]:
    """Discover the public snapshot/compute function in `scoring.indicators`."""
    import importlib

    ind_mod = importlib.import_module("scoring.indicators")
    preferred = (
        "compute_technical_indicators",
        "compute_indicators",
        "calculate_indicators",
        "compute_technical_snapshot",
        "compute_indicator_snapshot",
        "calculate_technical_indicators",
        "extract_indicators",
    )
    for fn_name in preferred:
        fn = getattr(ind_mod, fn_name, None)
        if callable(fn):
            return fn
    for fn_name, fn in inspect.getmembers(ind_mod, inspect.isfunction):
        if fn_name.startswith("_") or fn.__module__ != ind_mod.__name__:
            continue
        params = list(inspect.signature(fn).parameters.values())
        if params and any(tok in fn_name.lower() for tok in ("indicator", "snapshot", "technical", "compute", "calculate")):
            return fn
    raise AssertionError("scoring.indicators must expose a public technical indicator snapshot/compute function")


def normalize_indicator_output(result: Any) -> Dict[str, Any]:
    """Normalize dict, dataclass, Pydantic model, or object indicator outputs to a dict."""
    if isinstance(result, dict):
        return result
    if dataclasses.is_dataclass(result) and not isinstance(result, type):
        return dataclasses.asdict(result)
    if hasattr(result, "model_dump") and callable(result.model_dump):
        return result.model_dump()
    if hasattr(result, "__dict__"):
        return {k: v for k, v in vars(result).items() if not k.startswith("_")}
    raise AssertionError(f"Unsupported indicator snapshot return type: {type(result)!r}")


def invoke_indicator_fn(
    compute_fn: Callable[..., Any],
    bars: List[Dict[str, Any]],
    benchmark_bars: Any = _UNSET,
) -> Dict[str, Any]:
    """Invoke `scoring.indicators` compute fn supporting benchmark kwarg or 2nd positional arg."""
    if benchmark_bars is _UNSET:
        return normalize_indicator_output(compute_fn(bars))

    sig = inspect.signature(compute_fn)
    params = sig.parameters
    bench_param = next(
        (
            name
            for name in ("benchmark_bars", "benchmark", "bench_bars", "market_bars", "index_bars", "spy_bars")
            if name in params
        ),
        None,
    )
    if bench_param is not None:
        return normalize_indicator_output(compute_fn(bars, **{bench_param: benchmark_bars}))

    positional = [
        p
        for p in params.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    if len(positional) >= 2:
        return normalize_indicator_output(compute_fn(bars, benchmark_bars))

    raise AssertionError(
        f"{compute_fn.__name__} must accept a benchmark bars parameter for 60D RS; signature={sig}"
    )


def pick_indicator(snap: Dict[str, Any], *aliases: str) -> Tuple[Optional[str], Any]:
    """Locate the first matching indicator key from `aliases` in `snap`."""
    for alias in aliases:
        if alias in snap:
            return alias, snap[alias]
    return None, None


def _collect_docstring_node_ids(tree: ast.AST) -> set[int]:
    """Collect `id()` of `ast.Constant` nodes that are module/class/function docstrings."""
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    doc_ids.add(id(val))
    return doc_ids


def scan_backend_ast_imports(
    backend_dir: Path,
    forbidden_modules: Sequence[str],
    *,
    subdir: Optional[str] = None,
    include_unit_tests: bool = True,
) -> List[str]:
    """Parse Python ASTs and detect forbidden `import` / `from ... import` statements."""
    root_dir = backend_dir / subdir if subdir else backend_dir
    offenders: List[str] = []

    def _matches(mod_name: str, target: str) -> bool:
        return mod_name == target or mod_name.startswith(f"{target}.")

    for py_file in sorted(root_dir.rglob("*.py")):
        rel = py_file.relative_to(backend_dir)
        parts = set(rel.parts)
        if ".venv" in parts or "__pycache__" in parts:
            continue
        if len(rel.parts) >= 2 and rel.parts[0] == "tests" and rel.parts[1] == "e2e":
            continue
        if not include_unit_tests and rel.parts[0] == "tests":
            continue
        source = py_file.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for forb in forbidden_modules:
                        if _matches(alias.name, forb):
                            offenders.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                for alias in node.names:
                    full = f"{base}.{alias.name}" if base else alias.name
                    for forb in forbidden_modules:
                        if (base and _matches(base, forb)) or _matches(full, forb):
                            offenders.append(f"{rel}:{node.lineno}: from {base} import {alias.name}")
    return offenders


def scan_production_ast_strings(
    backend_dir: Path,
    pattern: re.Pattern[str],
    *,
    subdir: Optional[str] = None,
) -> List[str]:
    """Scan non-test production Python AST string literals & identifiers (excluding comments & docstrings)."""
    root_dir = backend_dir / subdir if subdir else backend_dir
    offenders: List[str] = []
    for py_file in sorted(root_dir.rglob("*.py")):
        rel = py_file.relative_to(backend_dir)
        parts = set(rel.parts)
        if ".venv" in parts or "__pycache__" in parts or rel.parts[0] == "tests":
            continue
        source = py_file.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=str(py_file))
        doc_ids = _collect_docstring_node_ids(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                if pattern.search(node.value):
                    offenders.append(f"{rel}:{node.lineno}: str({node.value[:60]!r})")
            elif isinstance(node, ast.Name) and pattern.search(node.id):
                offenders.append(f"{rel}:{node.lineno}: name({node.id})")
            elif isinstance(node, ast.Attribute) and pattern.search(node.attr):
                offenders.append(f"{rel}:{node.lineno}: attr({node.attr})")
    return offenders


def configure_llm_env(
    monkeypatch: pytest.MonkeyPatch,
    api_key: str,
    provider: str = "deepseek",
    base_url: str = "https://api.deepseek.com/v1",
    model: str = "deepseek-chat",
) -> None:
    """Configure server-side LLM credentials cleanly on both `os.environ` & `settings`."""
    from config import settings

    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_API_KEY", api_key)
    monkeypatch.setenv("LLM_BASE_URL", base_url)
    monkeypatch.setenv("LLM_MODEL", model)
    if provider == "deepseek":
        monkeypatch.setenv("DEEPSEEK_API_KEY", api_key)
    elif provider == "openai":
        monkeypatch.setenv("OPENAI_API_KEY", api_key)
    elif provider == "anthropic":
        monkeypatch.setenv("ANTHROPIC_API_KEY", api_key)

    _safe_patch_setting(monkeypatch, settings, "DEFAULT_LLM_PROVIDER", provider)
    _safe_patch_setting(monkeypatch, settings, "LLM_API_KEY", api_key)
    _safe_patch_setting(monkeypatch, settings, "LLM_BASE_URL", base_url)
    _safe_patch_setting(monkeypatch, settings, "LLM_MODEL", model)
    if provider == "deepseek":
        _safe_patch_setting(monkeypatch, settings, "DEEPSEEK_API_KEY", api_key)
    elif provider == "openai":
        _safe_patch_setting(monkeypatch, settings, "OPENAI_API_KEY", api_key)
    elif provider == "anthropic":
        _safe_patch_setting(monkeypatch, settings, "ANTHROPIC_API_KEY", api_key)


def extract_consensus(score_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Locate additive UZI consensus block from top-level or `calculation_trace`."""
    for key in ("consensus", "uzi_consensus"):
        if isinstance(score_payload.get(key), dict):
            return score_payload[key]
    adapters = score_payload.get("adapters")
    if isinstance(adapters, dict):
        for key in ("uzi_skill", "uzi_consensus", "consensus"):
            if isinstance(adapters.get(key), dict):
                return adapters[key]
    trace = score_payload.get("calculation_trace") or {}
    if isinstance(trace, dict):
        for key in ("consensus", "uzi_consensus", "uzi_skill"):
            if isinstance(trace.get(key), dict):
                return trace[key]
        t_adapters = trace.get("adapters")
        if isinstance(t_adapters, dict):
            for key in ("uzi_skill", "uzi_consensus", "consensus"):
                if isinstance(t_adapters.get(key), dict):
                    return t_adapters[key]
    return None


def extract_valuation_digestion(score_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Locate additive Vibe-Research valuation digestion block from top-level or trace."""
    if isinstance(score_payload.get("valuation_digestion"), dict):
        return score_payload["valuation_digestion"]
    adapters = score_payload.get("adapters")
    if isinstance(adapters, dict):
        if isinstance(adapters.get("valuation_digestion"), dict):
            return adapters["valuation_digestion"]
        vr = adapters.get("vibe_research")
        if isinstance(vr, dict) and isinstance(vr.get("valuation_digestion"), dict):
            return vr["valuation_digestion"]
    trace = score_payload.get("calculation_trace") or {}
    if isinstance(trace, dict):
        if isinstance(trace.get("valuation_digestion"), dict):
            return trace["valuation_digestion"]
        t_adapters = trace.get("adapters")
        if isinstance(t_adapters, dict) and isinstance(t_adapters.get("valuation_digestion"), dict):
            return t_adapters["valuation_digestion"]
    return None


def compute_expected_composite(
    inv: float,
    tim: float,
    rsk: float,
    inv_w: float,
    tim_w: float,
    risk_pen: float,
) -> float:
    """Exact contracted composite formula from `PROJECT.md § Interface Contracts`."""
    total = inv_w + tim_w
    ni = inv_w / total
    nt = tim_w / total
    raw_opp = inv * ni + tim * nt
    pen_factor = max(0.2, (100.0 - rsk) / 100.0)
    return round(raw_opp * ((1.0 - risk_pen) + risk_pen * pen_factor), 1)


def call_risk_scorer(
    symbol: str,
    quote: Dict[str, Any],
    bars: List[Dict[str, Any]],
    market_vix: Optional[float] = None,
    fundamentals: Optional[Dict[str, Any]] = None,
    next_earnings_days: Optional[int] = None,
    custom_weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Call contracted `RiskScorer.evaluate` cleanly across supported optional kwargs."""
    from scoring.risk import RiskScorer

    sig = inspect.signature(RiskScorer.evaluate)
    params = sig.parameters
    kwargs: Dict[str, Any] = {"market_vix": market_vix}
    if custom_weights is not None:
        kwargs["custom_weights"] = custom_weights

    eff_fund = dict(fundamentals) if fundamentals is not None else {}
    if next_earnings_days is not None:
        eff_fund["next_earnings_days"] = next_earnings_days

    passed_earns = False
    if "fundamentals" in params:
        kwargs["fundamentals"] = eff_fund if (fundamentals is not None or next_earnings_days is not None) else None
        passed_earns = True
    if "next_earnings_days" in params and next_earnings_days is not None:
        kwargs["next_earnings_days"] = next_earnings_days
        passed_earns = True
    if not passed_earns and (fundamentals is not None or next_earnings_days is not None):
        # Intentionally pass `fundamentals` so pre-M3 RiskScorer fails genuinely instead of silently dropping it.
        kwargs["fundamentals"] = eff_fund

    return RiskScorer.evaluate(symbol, quote, bars, **kwargs)


# ---------------------------------------------------------------------------
# Autouse Isolation & Boundary Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def fake_redis_state(monkeypatch: pytest.MonkeyPatch) -> FakeRedisState:
    """Intercept `redis.from_url`, `redis.Redis`, and `redis.Redis.from_url` with a clean class fake."""
    state = FakeRedisState()

    class _BoundFakeRedis(FakeRedisClient):
        def __init__(self, *args: Any, decode_responses: bool = False, **kwargs: Any) -> None:
            super().__init__(state, decode_responses=decode_responses)

        @classmethod
        def from_url(cls, url: str, decode_responses: bool = False, **kwargs: Any) -> "_BoundFakeRedis":
            return cls(decode_responses=decode_responses)

    monkeypatch.setattr(redis, "Redis", _BoundFakeRedis)
    monkeypatch.setattr(redis, "from_url", _BoundFakeRedis.from_url)
    return state


@pytest.fixture(autouse=True)
def env_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear LLM/Redis env vars & silence APScheduler background threads per test."""
    from config import settings

    for var in LLM_ENV_VARS + ("USE_REDIS", "REDIS_URL"):
        monkeypatch.delenv(var, raising=False)

    _safe_patch_setting(monkeypatch, settings, "USE_REDIS", False)
    _safe_patch_setting(monkeypatch, settings, "REDIS_URL", "redis://localhost:6379/0")
    _safe_patch_setting(monkeypatch, settings, "DEEPSEEK_API_KEY", "")
    _safe_patch_setting(monkeypatch, settings, "OPENAI_API_KEY", "")
    _safe_patch_setting(monkeypatch, settings, "ANTHROPIC_API_KEY", "")
    _safe_patch_setting(monkeypatch, settings, "LLM_API_KEY", "")
    _safe_patch_setting(monkeypatch, settings, "LLM_BASE_URL", "")
    _safe_patch_setting(monkeypatch, settings, "LLM_MODEL", "")
    _safe_patch_setting(monkeypatch, settings, "QP_LLM_API_KEY", "")
    _safe_patch_setting(monkeypatch, settings, "DEFAULT_LLM_PROVIDER", "deepseek")

    # Prevent external APScheduler library from spawning background daemon threads during TestClient runs.
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        monkeypatch.setattr(BackgroundScheduler, "start", lambda self, *a, **k: None)
        monkeypatch.setattr(BackgroundScheduler, "shutdown", lambda self, *a, **k: None)
        monkeypatch.setattr(BackgroundScheduler, "add_job", lambda self, *a, **k: None)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Dict[str, Any]]:
    """Bind every test to its own fresh temporary SQLite DB and restore all module bindings on teardown."""
    import config as config_mod
    import database as db_mod
    import runtime_config as rc_mod

    orig_engine = db_mod.engine
    orig_session_local = db_mod.SessionLocal

    db_path = tmp_path / "e2e_quantpilot.db"
    db_url = f"sqlite:///{db_path}"
    test_engine = create_engine(
        db_url,
        connect_args={"check_same_thread": False},
        echo=False,
        future=True,
    )
    test_session_local = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    _safe_patch_setting(monkeypatch, config_mod.settings, "DATABASE_URL", db_url)
    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(db_mod, "SessionLocal", test_session_local)

    # Rebind any already-imported backend modules holding direct `engine` / `SessionLocal` refs.
    for _, mod in _iter_active_backend_modules():
        try:
            mod_vars = vars(mod)
        except TypeError:
            continue
        for attr_name, attr_val in list(mod_vars.items()):
            if attr_val is orig_engine or (attr_name == "engine" and isinstance(attr_val, Engine)):
                monkeypatch.setattr(mod, attr_name, test_engine)
            elif attr_val is orig_session_local or (attr_name == "SessionLocal" and isinstance(attr_val, sessionmaker)):
                monkeypatch.setattr(mod, attr_name, test_session_local)

    # Reset any cached DualModeCache on gateway to default memory LRU before test runs.
    clear_runtime_caches()
    db_mod.init_db()
    rc_mod.reset_runtime_config()

    yield {"db_path": db_path, "db_url": db_url, "engine": test_engine, "SessionLocal": test_session_local}

    clear_runtime_caches()
    try:
        rc_mod.reset_runtime_config()
    except Exception:
        pass

    # Restore EVERY module (including modules imported lazily during the test!) before disposing test_engine
    # so zero disposed temp-DB engine/SessionLocal bindings ever leak into subsequent non-E2E tests.
    for _, mod in _iter_active_backend_modules():
        try:
            mod_vars = vars(mod)
        except TypeError:
            continue
        for attr_name, attr_val in list(mod_vars.items()):
            if attr_val is test_engine:
                setattr(mod, attr_name, orig_engine)
            elif attr_val is test_session_local:
                setattr(mod, attr_name, orig_session_local)

    test_engine.dispose()


@pytest.fixture(autouse=True)
def provider_harness(monkeypatch: pytest.MonkeyPatch) -> ProviderHarness:
    """Strict offline network guard + configurable external provider boundary fakes."""
    try:
        from data_gateway.gateway import gateway as _gw

        if hasattr(_gw, "resilience") and hasattr(_gw.resilience, "reset"):
            _gw.resilience.reset()
    except Exception:
        pass

    harness = ProviderHarness()
    harness.register_default_market()

    orig_httpx_send = httpx.Client.send
    orig_httpx_async_send = httpx.AsyncClient.send

    def _is_inprocess_asgi(client_obj: Any, request: httpx.Request) -> bool:
        if request.url.host in ("testserver",):
            return True
        transport = getattr(client_obj, "_transport", None)
        if transport is None:
            return False
        t_name = type(transport).__name__
        return t_name in ("_TestClientTransport", "ASGITransport", "WSGITransport") or isinstance(
            transport, (httpx.ASGITransport, httpx.WSGITransport)
        )

    def _patched_httpx_send(self: httpx.Client, request: httpx.Request, *args: Any, **kwargs: Any) -> httpx.Response:
        if _is_inprocess_asgi(self, request):
            return orig_httpx_send(self, request, *args, **kwargs)
        status, content, resp_headers = harness.dispatch_http(
            url=str(request.url),
            method=request.method,
            headers=dict(request.headers),
            body=request.content,
        )
        return httpx.Response(status_code=status, content=content, headers=resp_headers, request=request)

    async def _patched_httpx_async_send(
        self: httpx.AsyncClient, request: httpx.Request, *args: Any, **kwargs: Any
    ) -> httpx.Response:
        if _is_inprocess_asgi(self, request):
            return await orig_httpx_async_send(self, request, *args, **kwargs)
        status, content, resp_headers = harness.dispatch_http(
            url=str(request.url),
            method=request.method,
            headers=dict(request.headers),
            body=request.content,
        )
        return httpx.Response(status_code=status, content=content, headers=resp_headers, request=request)

    def _patched_requests_request(
        self: requests.Session, method: str, url: str, params: Any = None, headers: Any = None,
        data: Any = None, json: Any = None, **_: Any
    ) -> requests.Response:
        full_url = url
        if params:
            qs = urllib.parse.urlencode(params, doseq=True)
            sep = "&" if "?" in full_url else "?"
            full_url = f"{full_url}{sep}{qs}"
        body_bytes = b""
        if json is not None:
            import json as json_lib
            body_bytes = json_lib.dumps(json).encode("utf-8")
        elif isinstance(data, bytes):
            body_bytes = data
        elif isinstance(data, str):
            body_bytes = data.encode("utf-8")
        elif isinstance(data, dict):
            body_bytes = urllib.parse.urlencode(data).encode("utf-8")

        status, content, resp_headers = harness.dispatch_http(
            url=full_url,
            method=method.upper(),
            headers=dict(headers or {}),
            body=body_bytes,
        )
        resp = requests.Response()
        resp.status_code = status
        resp._content = content
        resp.url = full_url
        resp.headers.update(resp_headers)
        ct = resp_headers.get("Content-Type", "")
        resp.encoding = "gbk" if "gbk" in ct.lower() else "utf-8"
        return resp

    def _patched_urlopen(url_or_req: Any, data: Any = None, timeout: Any = None, **_: Any) -> _FakeUrllibResponse:
        if isinstance(url_or_req, urllib.request.Request):
            url = url_or_req.full_url
            method = url_or_req.get_method()
            hdrs = dict(url_or_req.header_items())
            body = url_or_req.data or b""
        else:
            url = str(url_or_req)
            method = "POST" if data is not None else "GET"
            hdrs = {}
            body = data if isinstance(data, bytes) else (str(data).encode("utf-8") if data else b"")
        status, content, resp_headers = harness.dispatch_http(url=url, method=method, headers=hdrs, body=body)
        if status >= 400:
            hdrs_msg = email.message.Message()
            for k, v in resp_headers.items():
                hdrs_msg[k] = v
            raise urllib.error.HTTPError(url, status, f"HTTP {status}", hdrs_msg, io.BytesIO(content))
        return _FakeUrllibResponse(status=status, body=content, headers=resp_headers, url=url)

    def _blocked_yf_download(*args: Any, **kwargs: Any) -> pd.DataFrame:
        raise RuntimeError("OFFLINE_E2E_GUARD: unmocked yfinance.download call blocked")

    orig_socket_connect = socket.socket.connect
    orig_socket_connect_ex = socket.socket.connect_ex

    def _guarded_socket_connect(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")
        return orig_socket_connect(self, address)

    def _guarded_socket_connect_ex(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")
        return orig_socket_connect_ex(self, address)

    def _guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")

    monkeypatch.setattr(httpx.Client, "send", _patched_httpx_send)
    monkeypatch.setattr(httpx.AsyncClient, "send", _patched_httpx_async_send)
    monkeypatch.setattr(requests.Session, "request", _patched_requests_request)
    monkeypatch.setattr(urllib.request, "urlopen", _patched_urlopen)
    monkeypatch.setattr(yf, "Ticker", harness.make_yf_ticker)
    monkeypatch.setattr(yf, "download", _blocked_yf_download)
    monkeypatch.setattr(socket.socket, "connect", _guarded_socket_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_socket_connect_ex)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)

    return harness


@pytest.fixture
def client(isolated_db: Dict[str, Any], provider_harness: ProviderHarness) -> Iterator[Any]:
    """FastAPI TestClient backed by isolated SQLite DB and offline provider harness."""
    from fastapi.testclient import TestClient
    from main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def e2e_helpers() -> types.SimpleNamespace:
    """Convenience namespace of pure test builders & contract-safe helpers."""
    return types.SimpleNamespace(
        BACKEND_DIR=BACKEND_DIR,
        REPO_ROOT=REPO_ROOT,
        VALID_QUALITY_STATUSES=VALID_QUALITY_STATUSES,
        SCREENER_UNIVERSE_SYMBOLS=SCREENER_UNIVERSE_SYMBOLS,
        latest_weekday=latest_weekday,
        generate_trading_dates=generate_trading_dates,
        generate_ohlcv_bars=generate_ohlcv_bars,
        scale_bars=scale_bars,
        make_strong_yf_info=make_strong_yf_info,
        make_weak_yf_info=make_weak_yf_info,
        make_partial_yf_info=make_partial_yf_info,
        make_zero_metrics_yf_info=make_zero_metrics_yf_info,
        make_negative_earnings_yf_info=make_negative_earnings_yf_info,
        clear_runtime_caches=clear_runtime_caches,
        make_dual_mode_cache=make_dual_mode_cache,
        reconfigure_gateway_cache=reconfigure_gateway_cache,
        configure_llm_env=configure_llm_env,
        extract_consensus=extract_consensus,
        extract_valuation_digestion=extract_valuation_digestion,
        compute_expected_composite=compute_expected_composite,
        call_risk_scorer=call_risk_scorer,
        inspect_vibe_trading_adapter=inspect_vibe_trading_adapter,
        discover_indicator_compute_fn=discover_indicator_compute_fn,
        normalize_indicator_output=normalize_indicator_output,
        invoke_indicator_fn=invoke_indicator_fn,
        pick_indicator=pick_indicator,
        scan_backend_ast_imports=scan_backend_ast_imports,
        scan_production_ast_strings=scan_production_ast_strings,
    )
