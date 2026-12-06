"""Multi-domain opaque-box E2E test harness for QuantPilot-AI v4.5 (Tiers 1–4).

Design & Isolation Guarantees:
- Interacts with the backend strictly through FastAPI `TestClient(main.app)`,
  documented CLI scripts (`subprocess.run`), real Node 22 execution of Next.js BFF
  and Electron Preload, and cached TypeScript AST / YAML / JSON artifact checks.
- Mocks ONLY external outbound wire boundaries (`httpx`, `requests`, `urllib`,
  `yfinance`, `redis`, `APScheduler` background threads, and external sockets via
  `OFFLINE_E2E_GUARD`). Internal QuantPilot modules are NEVER mocked out.
- Rebinds all 28 `ACTIVE_BACKEND_PREFIXES`, resets `database.*_ready_engine_id`,
  enables SQLite `WAL` + `busy_timeout=30000`, and redirects all storage/vault/R2
  paths into `pytest` `tmp_path` so zero files pollute `backend/data/`.
"""

from __future__ import annotations

import ast
import copy
import email.message
import fnmatch
import hashlib
import io
import json
import logging
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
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
import yaml
import yfinance as yf
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

# ---------------------------------------------------------------------------
# Pytest marker registration
# ---------------------------------------------------------------------------
def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "tier1: Tier 1 happy-path feature coverage (F01-F23)")
    config.addinivalue_line("markers", "tier2: Tier 2 boundary, negative, and corner cases (F01-F23, EC01-EC13)")
    config.addinivalue_line("markers", "tier3: Tier 3 cross-feature pairwise & multi-feature combinations")
    config.addinivalue_line("markers", "tier4: Tier 4 real-world end-to-end application workloads (A01-A48)")
    config.addinivalue_line("markers", "tier5: Tier 5 adversarial security, isolation, and chaos verification")


# ---------------------------------------------------------------------------
# Repository paths & constants
# ---------------------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = Path(__file__).resolve().parents[3]
for _sys_dir in (str(REPO_ROOT), str(BACKEND_DIR)):
    if _sys_dir not in sys.path:
        sys.path.insert(0, _sys_dir)

NODE_BIN = shutil.which("node") or "/opt/nvm/current/bin/node"
NPX_BIN = shutil.which("npx") or "/opt/nvm/current/bin/npx"

ACTIVE_BACKEND_PREFIXES: Tuple[str, ...] = (
    "database",
    "runtime_config",
    "config",
    "main",
    "worker",
    "api",
    "schemas",
    "security",
    "observability",
    "data_gateway",
    "storage",
    "jobs",
    "sync",
    "scoring",
    "decision",
    "backtest",
    "strategy_lab",
    "ml",
    "adapters",
    "research",
    "intelligence",
    "trend",
    "orderflow",
    "sentinel",
    "services",
    "trading",
    "onchain",
    "models",
)

LLM_ENV_VARS: Tuple[str, ...] = (
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "QP_LLM_API_KEY",
    "DEFAULT_LLM_PROVIDER",
)

SCREENER_UNIVERSE_SYMBOLS: List[str] = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AMD", "AVGO", "COST", "NFLX", "PLTR", "QCOM", "TXN",
    "CRM", "INTC", "MU", "SMCI", "UBER", "PANW", "COIN",
]

CANONICAL_18_BAR_IDENTITY_FIELDS: Tuple[str, ...] = (
    "instrument_id",
    "market",
    "symbol",
    "venue",
    "quote_currency",
    "asset_type",
    "interval",
    "source_id",
    "adjustment",
    "exchange_timezone",
    "session_date",
    "bar_start_utc",
    "bar_end_utc",
    "available_at_utc",
    "fetched_at_utc",
    "closed",
    "quality",
    "dataset_version",
)

SUBSYSTEMS_V2_KEYS: Tuple[str, ...] = (
    "auth",
    "local_engine",
    "data_feeds",
    "cloud_api",
    "background_scan",
    "daily_report_scheduler",
    "notification_channels",
    "broker_execution",
    "database",
)


# ---------------------------------------------------------------------------
# Deterministic OHLCV, Intraday, Coinflip & Fundamentals Builders
# ---------------------------------------------------------------------------
def latest_weekday(anchor: Optional[date] = None) -> date:
    d = anchor or datetime.now(timezone.utc).date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def generate_trading_dates(count: int, end_date: Optional[date] = None) -> List[str]:
    cur = latest_weekday(end_date)
    dates: List[str] = []
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur.strftime("%Y-%m-%d"))
        cur -= timedelta(days=1)
    dates.reverse()
    return dates


def generate_ohlcv_bars(
    count: int = 280,
    start_price: float = 100.0,
    daily_return: float = 0.0012,
    volatility: float = 0.010,
    base_volume: float = 25_000_000.0,
    end_date: Optional[date] = None,
    flat: bool = False,
    drawdown_depth: float = 0.0,
    zero_volume: bool = False,
    breakout_tail: bool = False,
    precision_decimals: int = 4,
    seed: int = 42,
) -> List[Dict[str, Any]]:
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
            o = h = l = c = round(float(start_price), precision_decimals)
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
            o = round(o, precision_decimals)
            h = round(h, precision_decimals)
            l = round(l, precision_decimals)
            c = round(c, precision_decimals)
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


def generate_intraday_bars(
    daily_bars: List[Dict[str, Any]],
    tz_name: str = "America/New_York",
    interval: str = "60m",
    max_bars: int = 360,
) -> List[Dict[str, Any]]:
    """Expand daily bars into deterministic intraday 1h or 4h bars with Unix timestamps."""
    if not daily_bars:
        return []
    tz = ZoneInfo(tz_name)
    is_4h = interval.lower() in ("4h", "240m")
    if tz_name == "UTC":
        slot_hours = [0, 4, 8, 12, 16, 20] if is_4h else list(range(24))
        slot_minute = 0
    elif tz_name in ("Asia/Shanghai", "Asia/Hong_Kong"):
        slot_hours = [9, 13] if is_4h else [9, 10, 11, 13, 14]
        slot_minute = 30
    else:
        slot_hours = [9, 13] if is_4h else [9, 10, 11, 12, 13, 14, 15]
        slot_minute = 30

    days_needed = max(20, (max_bars // max(1, len(slot_hours))) + 4)
    src_days = daily_bars[-days_needed:]
    out: List[Dict[str, Any]] = []
    now_utc_ts = int(datetime.now(timezone.utc).timestamp()) - 7200
    is_crypto = tz_name == "UTC"
    volume_unit = "base_unit" if is_crypto else "share"
    volume_semantics = (
        "base_asset_quantity" if is_crypto else "traded_shares"
    )

    for d_idx, b in enumerate(src_days):
        y, m, d = (int(x) for x in str(b["date"])[:10].split("-"))
        day_o = float(b["open"])
        day_h = float(b["high"])
        day_l = float(b["low"])
        day_c = float(b["close"])
        day_v = float(b["volume"])
        n_slots = len(slot_hours)
        for s_idx, hr in enumerate(slot_hours):
            local_dt = datetime(y, m, d, hr, slot_minute, 0, tzinfo=tz)
            ts = int(local_dt.astimezone(timezone.utc).timestamp())
            if ts > now_utc_ts:
                continue
            if day_o == day_h == day_l == day_c:
                o = h = l = c = round(max(0.01, day_c), 4)
            else:
                frac0 = s_idx / n_slots
                frac1 = (s_idx + 1) / n_slots
                wave = math.sin((d_idx * n_slots + s_idx) * 0.45) * 0.004
                o = round(max(0.01, (day_o + (day_c - day_o) * frac0) * (1.0 + wave)), 4)
                c = round(max(0.01, (day_o + (day_c - day_o) * frac1) * (1.0 - wave * 0.5)), 4)
                span = max(0.0015, (day_h - day_l) / max(day_o, 1.0) / max(1, n_slots))
                h = round(max(o, c) * (1.0 + span), 4)
                l = round(max(0.005, min(o, c) * (1.0 - span)), 4)
            v = round(max(10.0, day_v / n_slots), 2)
            out.append(
                {
                    "time": ts,
                    "date": local_dt.strftime("%Y-%m-%d %H:%M"),
                    "open": o,
                    "high": max(h, o, c),
                    "low": min(l, o, c),
                    "close": c,
                    "volume": v,
                    "raw_volume": v,
                    "volume_unit": volume_unit,
                    "volume_unit_raw": volume_unit,
                    "volume_multiplier": 1.0,
                    "volume_semantics": volume_semantics,
                    "closed": True,
                }
            )
    return out[-max_bars:]


def generate_coinflip_bars(count: int = 620, start_price: float = 100.0, seed: int = 777) -> List[Dict[str, Any]]:
    """Generate i.i.d. zero-edge bars so OOS directional ML models stay near random (ROC-AUC ~ 0.50)."""
    dates = generate_trading_dates(count)
    rng = np.random.default_rng(seed)
    bars: List[Dict[str, Any]] = []
    price = float(start_price)
    for day_str in dates:
        step = 0.012 if rng.random() >= 0.5 else -0.0118
        c = round(max(2.0, price * (1.0 + step)), 4)
        o = round(price, 4)
        h = round(max(o, c) * 1.006, 4)
        l = round(min(o, c) * 0.994, 4)
        price = c
        bars.append(
            {
                "date": day_str,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 12_000_000.0,
            }
        )
    return bars


def scale_bars(bars: List[Dict[str, Any]], factor: float) -> List[Dict[str, Any]]:
    return [
        {
            "date": b["date"],
            "open": round(b["open"] * factor, 6),
            "high": round(b["high"] * factor, 6),
            "low": round(b["low"] * factor, 6),
            "close": round(b["close"] * factor, 6),
            "volume": b["volume"],
        }
        for b in bars
    ]


def make_strong_yf_info(
    symbol: str = "NVDA",
    name: str = "NVIDIA Corporation",
    price: float = 140.0,
    currency: str = "USD",
    exchange: str = "NMS",
    next_earnings_days: Optional[int] = 25,
    disclosed_at_utc: str = "2026-08-28T20:20:00Z",
    available_at_utc: str = "2026-08-28T20:25:00Z",
) -> Dict[str, Any]:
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
        "disclosed_at_utc": disclosed_at_utc,
        "available_at_utc": available_at_utc,
    }
    if next_earnings_days is not None:
        ts = int(time.time()) + int(next_earnings_days) * 86400 + 3600
        info["earningsTimestamp"] = ts
        info["earningsTimestampStart"] = ts
    return info


def make_partial_yf_info(
    symbol: str = "PART",
    name: str = "Partial Financials Inc",
    price: float = 100.0,
    pe_ttm: Optional[float] = 22.0,
    roe: Optional[float] = 0.18,
) -> Dict[str, Any]:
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


def make_15_field_experiment_manifest(
    *,
    experiment_id: str = "exp-v45-001",
    strategy_version_id: str = "ma_trend_cross:v1",
    instrument_id: str = "US:NMS:NVDA",
    timeframe: str = "1d",
    snapshot_id: str = "snap-nvda-1d-v1",
    snapshot_sha256: Optional[str] = None,
    parameters_sha256: Optional[str] = None,
    result_sha256: Optional[str] = None,
    status: str = "LOCAL_RESEARCH",
    extra_fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the canonical 15-field ExperimentManifest defined in Manual v1.1 §7.2 & PROJECT.md §4."""
    snap_hash = snapshot_sha256 or hashlib.sha256(snapshot_id.encode("utf-8")).hexdigest()
    param_hash = parameters_sha256 or hashlib.sha256(b'{"fast_period":10,"slow_period":30}').hexdigest()
    res_hash = result_sha256 or hashlib.sha256(f"{experiment_id}:{snap_hash}".encode("utf-8")).hexdigest()
    manifest: Dict[str, Any] = {
        "schema_version": "1.1",
        "experiment_id": experiment_id,
        "strategy_version_id": strategy_version_id,
        "engine_commit": "efb445d",
        "instrument_id": instrument_id,
        "timeframe": timeframe,
        "snapshot_id": snapshot_id,
        "snapshot_sha256": snap_hash,
        "calendar_version": "exchange_calendars_2026.1",
        "execution_model_version": "conservative_v45_1",
        "parameters_sha256": param_hash,
        "trial_batch_id": f"batch-{experiment_id}",
        "result_sha256": res_hash,
        "status": status,
        "created_at_utc": "2026-11-28T07:00:00Z",
    }
    if extra_fields:
        manifest.update(extra_fields)
    return manifest


# ---------------------------------------------------------------------------
# Fake Redis (TTL-aware in-memory backend)
# ---------------------------------------------------------------------------
class FakeRedisState:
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

    @staticmethod
    def _norm_key(key: Any) -> str:
        if isinstance(key, (bytes, bytearray)):
            return key.decode("utf-8", errors="replace")
        return str(key)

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

    def set(self, key: Any, value: Any, ex: Any = None, px: Any = None) -> bool:
        with self._lock:
            self.set_count += 1
            self._check_error()
            k = self._norm_key(key)
            raw = bytes(value) if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8")
            exp: Optional[float] = None
            if ex is not None:
                sec = float(ex.total_seconds()) if isinstance(ex, timedelta) else float(ex)
                exp = time.monotonic() + sec
            elif px is not None:
                sec = float(px.total_seconds()) if isinstance(px, timedelta) else float(px) / 1000.0
                exp = time.monotonic() + sec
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
            return max(0, int(math.ceil(exp - time.monotonic())))

    def matching_keys(self, pattern: Any = "*", decode_responses: bool = False) -> List[Any]:
        with self._lock:
            self.scan_count += 1
            self._check_error()
            pat = self._norm_key(pattern)
            now = time.monotonic()
            for k, (_, exp) in list(self._store.items()):
                if exp is not None and now >= exp:
                    self._store.pop(k, None)
            matched = [k for k in self._store if fnmatch.fnmatch(k, pat)]
            return matched if decode_responses else [k.encode("utf-8") for k in matched]


class FakeRedisClient:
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

    def scan(self, cursor: int = 0, match: Optional[Any] = None, **_: Any) -> Tuple[int, List[Any]]:
        return 0, self._state.matching_keys(pattern=match or "*", decode_responses=self._decode_responses)

    def scan_iter(self, match: Optional[Any] = None, **_: Any) -> Iterable[Any]:
        return iter(self._state.matching_keys(pattern=match or "*", decode_responses=self._decode_responses))

    def close(self) -> None:
        return None

    def __enter__(self) -> "FakeRedisClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Stateful OKX V5 Demo OMS Venue Ledger + V45ProviderHarness
# ---------------------------------------------------------------------------
@dataclass
class OkxPaperVenueState:
    """Stateful external wire simulation for OKX V5 Demo Trading (/api/v5/trade/*)."""

    usdt_balance: float = 100_000.0
    spot_holdings: Dict[str, float] = field(default_factory=dict)
    orders_by_id: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    orders_by_cl_id: Dict[str, str] = field(default_factory=dict)
    fills: List[Dict[str, Any]] = field(default_factory=list)
    place_order_calls: List[Dict[str, Any]] = field(default_factory=list)
    cancel_order_calls: List[Dict[str, Any]] = field(default_factory=list)
    reconcile_queries: List[Dict[str, Any]] = field(default_factory=list)
    fail_next_place_order: Optional[Exception] = None
    accept_behind_timeout: bool = False
    on_cancel: str = "normal"  # "normal" | "already_filled" | "cancel_pending"
    next_ord_seq: int = 90001

    def reset(self) -> None:
        self.usdt_balance = 100_000.0
        self.spot_holdings.clear()
        self.orders_by_id.clear()
        self.orders_by_cl_id.clear()
        self.fills.clear()
        self.place_order_calls.clear()
        self.cancel_order_calls.clear()
        self.reconcile_queries.clear()
        self.fail_next_place_order = None
        self.accept_behind_timeout = False
        self.on_cancel = "normal"
        self.next_ord_seq = 90001

    def record_fill(
        self,
        ord_id: str,
        cl_ord_id: str,
        inst_id: str,
        side: str,
        fill_sz: float,
        fill_px: float,
        fill_id: str,
        fee: float = -0.25,
    ) -> Dict[str, Any]:
        entry = {
            "instType": "SPOT",
            "instId": inst_id,
            "ordId": str(ord_id),
            "clOrdId": str(cl_ord_id),
            "tradeId": str(fill_id),
            "fillId": str(fill_id),
            "side": side.lower(),
            "fillSz": str(fill_sz),
            "fillPx": str(fill_px),
            "fee": str(fee),
            "feeCcy": "USDT",
            "ts": str(int(time.time() * 1000)),
        }
        self.fills.append(entry)
        ord_row = self.orders_by_id.get(str(ord_id))
        if ord_row is not None:
            prev_acc = float(ord_row.get("accFillSz") or 0.0)
            # Venue fill total tracks unique tradeIds
            seen_ids = ord_row.setdefault("_seen_fill_ids", set())
            if fill_id not in seen_ids:
                seen_ids.add(fill_id)
                new_acc = round(prev_acc + fill_sz, 8)
                ord_row["accFillSz"] = str(new_acc)
                ord_row["avgPx"] = str(fill_px)
                total_sz = float(ord_row.get("sz") or fill_sz)
                ord_row["state"] = "filled" if new_acc >= total_sz - 1e-9 else "partially_filled"
                base_ccy = inst_id.split("-")[0]
                if side.upper() == "BUY":
                    self.spot_holdings[base_ccy] = round(self.spot_holdings.get(base_ccy, 0.0) + fill_sz, 8)
                    self.usdt_balance = max(0.0, round(self.usdt_balance - fill_sz * fill_px, 4))
        return entry


@dataclass
class SymbolProfile:
    canonical: str
    name: str
    exchange: str
    currency: str
    timezone: str
    market: str
    bars: List[Dict[str, Any]]
    intraday_1h_bars: Optional[List[Dict[str, Any]]] = None
    intraday_4h_bars: Optional[List[Dict[str, Any]]] = None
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
    yf_news: Optional[List[Dict[str, Any]]] = None
    pit_filings: List[Dict[str, Any]] = field(default_factory=list)
    adj_factor: Optional[float] = None
    splits_payload: Optional[Dict[str, Any]] = None
    custom_timestamps: Optional[List[int]] = None
    delay_seconds: float = 0.0
    updated_at_override: Optional[str] = None
    raw_yahoo_override: Optional[Any] = None


class _FakeFastInfo:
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


class V45ProviderHarness:
    """100% offline external wire boundary harness for QuantPilot-AI v4.5."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.profiles: Dict[str, SymbolProfile] = {}
        self.provider_failures: Dict[Any, Any] = {}
        self.call_log: List[Dict[str, Any]] = []
        self.llm_calls: List[Dict[str, Any]] = []
        self.llm_mode: str = "ok"
        self.llm_response_text: str = (
            "综合 [E1] 与 [E2] 的确定性证据，该标的盈利能力与多周期结构保持一致，"
            "仍需持续跟踪 [E3] 估值消化与 [E4] 证伪触发条件。"
        )
        self.okx_venue = OkxPaperVenueState()
        self.resend_calls: List[Dict[str, Any]] = []
        self.resend_queue: List[Any] = []
        self.resend_messages: Dict[str, Dict[str, Any]] = {}
        self.push_calls: List[Dict[str, Any]] = []
        self.news_articles: List[Dict[str, Any]] = [
            {
                "title": "NVIDIA Blackwell GPU Data Center Revenue Beats Q3 Consensus Guidance",
                "summary": "NVIDIA Corporation (NVDA) reported record AI accelerator shipments and strong data center margins.",
                "link": "https://finance.example.com/news/nvda-blackwell-q3",
                "publisher": "FinancialWire",
                "published_ts": int(time.time()) - 1800,
                "symbols": ["NVDA"],
            },
            {
                "title": "PacSun Summer Apparel Mall Foot Traffic Seasonal Retail Update",
                "summary": "Teen mall apparel retailer reports back-to-school denim inventory trends in suburban outlets.",
                "link": "https://finance.example.com/news/pacsun-apparel-mall",
                "publisher": "RetailDaily",
                "published_ts": int(time.time()) - 3600,
                "symbols": [],
            },
        ]
        self.allow_loopback_tcp: bool = False

    def reset_call_log(self) -> None:
        with self._lock:
            self.call_log.clear()
            self.llm_calls.clear()
            self.resend_calls.clear()
            self.push_calls.clear()

    def fail_provider(self, provider: str, error: Any = 503, symbol: Optional[str] = None) -> None:
        with self._lock:
            key = (provider, self._canonical_key(symbol)) if symbol else provider
            self.provider_failures[key] = error

    def clear_failures(self) -> None:
        with self._lock:
            self.provider_failures.clear()

    def fail_all_live_providers(self, symbol: Optional[str] = None, error: Any = 503) -> None:
        for p in (
            "yahoo_v8",
            "yfinance",
            "yfinance_info",
            "tencent",
            "tencent_rt",
            "tencent_kline",
            "stooq",
            "okx_public",
            "binance_public",
        ):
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

    def _canonical_key(self, raw: Optional[str]) -> str:
        raw_unquoted = urllib.parse.unquote(str(raw or "")).strip()
        if not raw_unquoted:
            return ""
        s = raw_unquoted.upper()
        # Crypto pairs & stablecoin FX aliases: USDT-USDT -> USDT-USD, USDC-USDT -> USDC-USD
        if s in ("USDT-USDT", "USDTUSDT"):
            return "USDT-USD"
        if s in ("USDC-USDT", "USDCUSDT"):
            return "USDC-USD"
        if s in ("USDT-USDC", "USDTUSDC"):
            return "USDT-USDC"
        if s.endswith(("-USDT", "-USDC")):
            return s
        if s in ("USDT-USD", "USDC-USD"):
            return s
        if s.endswith("-USD") and len(s) > 4:
            cand = f"{s[:-4]}-USDT"
            with self._lock:
                if cand in self.profiles:
                    return cand
            return cand
        if s.endswith(("USDT", "USDC")) and "-" not in s and "." not in s and len(s) > 4:
            quote = s[-4:]
            return f"{s[:-4]}-{quote}"

        has_tc_us_suffix = any(s.endswith(suf) for suf in (".OQ", ".N", ".AM"))
        if (raw_unquoted.startswith("us") and len(raw_unquoted) > 2) or (s.startswith("US") and has_tc_us_suffix):
            body = s[2:] if s.startswith("US") else s
            for suffix in (".OQ", ".N", ".AM", ".US"):
                if body.endswith(suffix):
                    body = body[: -len(suffix)]
                    break
            if "-" in body and not body.startswith("^") and "." not in body and "=" not in body:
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
        if s.endswith(".US"):
            body = s[:-3]
            if "-" in body and not body.startswith("^"):
                body = body.replace("-", ".")
            return body
        if s.endswith(".HK"):
            code = s[:-3]
            return f"{int(code):04d}.HK" if code.isdigit() else s
        if s.endswith(".SS"):
            return f"{s[:-3]}.SH"
        if s.endswith((".SH", ".SZ", ".BJ")) or "=" in s or s.startswith("^"):
            return s
        if len(s) == 6 and s.isdigit():
            if s.startswith(("4", "8", "92")):
                return f"{s}.BJ"
            if s.startswith(("5", "6", "9")):
                return f"{s}.SH"
            return f"{s}.SZ"
        if "-" in s and "." not in s:
            return s.replace("-", ".")
        return s

    def register_symbol(
        self,
        symbol: str,
        bars: Optional[List[Dict[str, Any]]] = None,
        intraday_1h_bars: Optional[List[Dict[str, Any]]] = None,
        intraday_4h_bars: Optional[List[Dict[str, Any]]] = None,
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
        yf_news: Optional[List[Dict[str, Any]]] = None,
        pit_filings: Optional[List[Dict[str, Any]]] = None,
        adj_factor: Optional[float] = None,
        splits_payload: Optional[Dict[str, Any]] = None,
        custom_timestamps: Optional[List[int]] = None,
        delay_seconds: float = 0.0,
        updated_at_override: Optional[str] = None,
        raw_yahoo_override: Optional[Any] = None,
    ) -> SymbolProfile:
        canonical = self._canonical_key(symbol)
        if canonical.endswith(("-USDT", "-USDC")) or canonical in ("USDT-USD", "USDC-USD"):
            q_ccy = canonical.split("-")[-1]
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = ("crypto", "UTC", q_ccy, "OKX")
        elif canonical.endswith(".HK"):
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = ("hk_equity", "Asia/Hong_Kong", "HKD", "HKG")
        elif canonical.endswith((".SH", ".SZ", ".BJ")):
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = (
                "a_share",
                "Asia/Shanghai",
                "CNY",
                "SSE" if canonical.endswith(".SH") else "SZSE",
            )
        else:
            inferred_market, inferred_tz, inferred_ccy, inferred_exch = ("us_equity", "America/New_York", "USD", "NMS")

        eff_tz = timezone_name or inferred_tz
        eff_market = market or inferred_market
        eff_ccy = currency or inferred_ccy
        eff_exch = exchange or inferred_exch

        bars_data = (
            copy.deepcopy(bars)
            if bars is not None
            else generate_ohlcv_bars(count=300, seed=abs(hash(canonical)) % 10000)
        )
        last_close = quote_price if quote_price is not None else (bars_data[-1]["close"] if bars_data else 100.0)
        prev_c = prev_close if prev_close is not None else (bars_data[-2]["close"] if len(bars_data) >= 2 else last_close)
        vol = volume if volume is not None else (bars_data[-1]["volume"] if bars_data else 10_000_000.0)

        if yf_info is None:
            if eff_market == "crypto":
                yf_info = {
                    "symbol": canonical,
                    "shortName": name or f"{canonical} Spot",
                    "longName": name or f"{canonical} Spot",
                    "exchange": eff_exch,
                    "currency": eff_ccy,
                    "regularMarketPrice": last_close,
                    "previousClose": prev_c,
                    "volume": vol,
                }
            else:
                yf_info = make_strong_yf_info(
                    symbol=canonical,
                    name=name or f"{canonical} Corp",
                    price=last_close,
                    currency=eff_ccy,
                    exchange=eff_exch,
                )
                yf_info["trailingPE"] = pe_ratio
                yf_info["priceToBook"] = pb_ratio
                yf_info["marketCap"] = market_cap

        profile = SymbolProfile(
            canonical=canonical,
            name=name or (yf_info.get("shortName") if yf_info else None) or canonical,
            exchange=eff_exch,
            currency=eff_ccy,
            timezone=eff_tz,
            market=eff_market,
            bars=bars_data,
            intraday_1h_bars=copy.deepcopy(intraday_1h_bars) if intraday_1h_bars is not None else None,
            intraday_4h_bars=copy.deepcopy(intraday_4h_bars) if intraday_4h_bars is not None else None,
            quote_price=last_close,
            prev_close=prev_c,
            open_price=bars_data[-1]["open"] if bars_data else last_close,
            high_price=bars_data[-1]["high"] if bars_data else last_close,
            low_price=bars_data[-1]["low"] if bars_data else last_close,
            volume=vol,
            pe_ratio=None if eff_market == "crypto" else pe_ratio,
            pb_ratio=None if eff_market == "crypto" else pb_ratio,
            market_cap=market_cap,
            yf_info=copy.deepcopy(yf_info),
            yf_info_error=yf_info_error,
            yf_calendar=copy.deepcopy(yf_calendar or {}),
            yf_news=copy.deepcopy(yf_news) if yf_news is not None else None,
            pit_filings=copy.deepcopy(pit_filings or []),
            adj_factor=adj_factor,
            splits_payload=copy.deepcopy(splits_payload) if splits_payload else None,
            custom_timestamps=list(custom_timestamps) if custom_timestamps else None,
            delay_seconds=delay_seconds,
            updated_at_override=updated_at_override,
            raw_yahoo_override=raw_yahoo_override,
        )
        with self._lock:
            self.profiles[canonical] = profile
        return profile

    def set_vix(self, price: Optional[float]) -> None:
        if price is None:
            self.fail_all_live_providers(symbol="^VIX", error=503)
            with self._lock:
                self.profiles.pop("^VIX", None)
            return
        with self._lock:
            for p in ("yahoo_v8", "yfinance", "yfinance_info", "tencent", "tencent_rt", "tencent_kline", "stooq"):
                self.provider_failures.pop((p, "^VIX"), None)
        vix_bars = generate_ohlcv_bars(count=90, start_price=float(price), flat=True, base_volume=0.0)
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
        # US & Macro benchmarks
        for idx_sym, base_p, seed in (
            ("SPY", 525.0, 101),
            ("QQQ", 465.0, 102),
            ("DIA", 402.0, 103),
            ("GLD", 235.0, 104),
            ("TLT", 94.0, 105),
            ("^GSPC", 5260.0, 106),
            ("^IXIC", 16800.0, 107),
            ("^DJI", 39800.0, 108),
            ("^TNX", 4.25, 109),
            ("^VIX3M", 18.2, 110),
        ):
            self.register_symbol(
                idx_sym,
                bars=generate_ohlcv_bars(count=300, start_price=base_p, daily_return=0.0005, volatility=0.008, seed=seed),
                name=f"{idx_sym} Benchmark",
                pe_ratio=22.0 if not idx_sym.startswith("^") else None,
                pb_ratio=4.0 if not idx_sym.startswith("^") else None,
                market_cap=500_000_000_000.0 if not idx_sym.startswith("^") else None,
            )
        # US SPDR Sector ETFs queried by daily report / macro sector breadth
        for sec_idx, (sec_sym, sec_p) in enumerate(
            (
                ("XLK", 225.0),
                ("XLC", 92.0),
                ("XLI", 135.0),
                ("XLP", 81.0),
                ("XLU", 78.0),
                ("XLRE", 43.0),
                ("XLV", 148.0),
                ("XLF", 47.0),
                ("XLE", 91.0),
                ("XLB", 94.0),
                ("XLY", 205.0),
            )
        ):
            self.register_symbol(
                sec_sym,
                bars=generate_ohlcv_bars(
                    count=300,
                    start_price=sec_p,
                    daily_return=0.0005,
                    volatility=0.008,
                    seed=120 + sec_idx,
                ),
                name=f"{sec_sym} Sector SPDR ETF",
                pe_ratio=21.0,
                pb_ratio=3.8,
                market_cap=65_000_000_000.0,
            )
        self.set_vix(16.5)

        # FX pairs for cross-currency portfolio attribution
        for fx_sym, rate in (
            ("CNY=X", 7.24),
            ("HKD=X", 7.78),
            ("USDT-USD", 1.0),
            ("USDC-USD", 1.0),
            ("USDT-USDC", 1.0),
        ):
            fx_bars = generate_ohlcv_bars(count=90, start_price=rate, flat=True, base_volume=1000.0)
            self.register_symbol(
                fx_sym,
                bars=fx_bars,
                name=fx_sym,
                quote_price=rate,
                prev_close=rate,
                pe_ratio=None,
                pb_ratio=None,
                market_cap=None,
            )

        # US Screener Universe
        for idx, sym in enumerate(SCREENER_UNIVERSE_SYMBOLS):
            base_p = 110.0 + idx * 12.0
            daily_ret = 0.0016 if sym in ("NVDA", "AAPL", "MSFT", "AVGO", "COST") else 0.0006
            bars = generate_ohlcv_bars(
                count=320,
                start_price=base_p,
                daily_return=daily_ret,
                volatility=0.011,
                breakout_tail=(sym == "NVDA"),
                seed=200 + idx,
            )
            self.register_symbol(
                sym,
                bars=bars,
                name="NVIDIA Corporation" if sym == "NVDA" else f"{sym} Corporation",
                pe_ratio=28.0,
                pb_ratio=12.0,
                market_cap=2_800_000_000_000.0 if sym in ("NVDA", "AAPL", "MSFT") else 250_000_000_000.0,
            )

        # HK Equities & Benchmarks
        for hk_sym, hk_name, base_p, seed in (
            ("0700.HK", "腾讯控股", 380.0, 401),
            ("9988.HK", "阿里巴巴-W", 86.0, 402),
            ("2800.HK", "盈富基金", 20.5, 499),
            ("3033.HK", "恒生科技ETF", 4.2, 498),
        ):
            hk_bars = generate_ohlcv_bars(count=300, start_price=base_p, daily_return=0.0008, volatility=0.012, seed=seed)
            self.register_symbol(
                hk_sym,
                bars=hk_bars,
                name=hk_name,
                currency="HKD",
                timezone_name="Asia/Hong_Kong",
                market="hk_equity",
                pe_ratio=17.5,
                pb_ratio=3.2,
                market_cap=3_500_000_000_000.0,
            )

        # CN A-Shares & Benchmarks
        for cn_sym, cn_name, base_p, seed in (
            ("600519.SH", "贵州茅台", 1520.0, 501),
            ("000858.SZ", "五粮液", 136.0, 502),
            ("000300.SH", "沪深300", 3850.0, 599),
            ("399006.SZ", "创业板指", 2150.0, 598),
        ):
            cn_bars = generate_ohlcv_bars(
                count=300, start_price=base_p, daily_return=0.0006, volatility=0.010, base_volume=2_500_000.0, seed=seed
            )
            self.register_symbol(
                cn_sym,
                bars=cn_bars,
                name=cn_name,
                currency="CNY",
                timezone_name="Asia/Shanghai",
                market="a_share",
                pe_ratio=22.0 if not cn_sym.startswith(("000300", "399")) else 13.0,
                pb_ratio=6.5 if not cn_sym.startswith(("000300", "399")) else 1.5,
                market_cap=1_900_000_000_000.0,
            )

        # Crypto Spot Pairs (24x7 UTC, high-precision float64)
        for cr_sym, base_p, seed in (
            ("BTC-USDT", 68500.123456, 701),
            ("ETH-USDT", 2650.543210, 702),
            ("SOL-USDT", 165.25, 703),
            ("BNB-USDT", 590.50, 704),
        ):
            cr_bars = generate_ohlcv_bars(
                count=320,
                start_price=base_p,
                daily_return=0.0014,
                volatility=0.016,
                base_volume=18_500.0,
                precision_decimals=6,
                seed=seed,
            )
            self.register_symbol(
                cr_sym,
                bars=cr_bars,
                name=f"{cr_sym} Spot",
                exchange="OKX",
                currency="USDT",
                timezone_name="UTC",
                market="crypto",
                pe_ratio=None,
                pb_ratio=None,
                market_cap=None,
            )

    def _get_intraday_for_profile(self, profile: SymbolProfile, interval: str) -> List[Dict[str, Any]]:
        iv = interval.lower().strip()
        if iv in ("4h", "240m"):
            if profile.intraday_4h_bars is None:
                profile.intraday_4h_bars = generate_intraday_bars(
                    profile.bars, tz_name=profile.timezone, interval="4h", max_bars=320
                )
            return profile.intraday_4h_bars
        if profile.intraday_1h_bars is None:
            profile.intraday_1h_bars = generate_intraday_bars(
                # Four 4h bars can require up to four times as many 60m inputs.
                # Keep enough genuine hourly sessions for strict local
                # aggregation without falling back to synthetic native 4h data.
                profile.bars, tz_name=profile.timezone, interval="60m", max_bars=1200
            )
        return profile.intraday_1h_bars

    def _build_yahoo_v8_response(self, raw_sym: str, params: Dict[str, str]) -> Tuple[int, bytes, Dict[str, str]]:
        canonical = self._canonical_key(raw_sym)
        with self._lock:
            self.call_log.append(
                {"provider": "yahoo_v8", "symbol": raw_sym, "canonical": canonical, "params": dict(params)}
            )
            profile = self.profiles.get(canonical)

        if profile is not None and profile.delay_seconds > 0:
            time.sleep(profile.delay_seconds)

        fail = self._get_failure("yahoo_v8", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return (
                fail,
                json.dumps({"chart": {"result": None, "error": {"description": f"HTTP {fail}"}}}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
        if profile is None:
            return (
                404,
                json.dumps({"chart": {"result": None, "error": {"description": "Not Found"}}}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
        if profile.raw_yahoo_override is not None:
            ov = profile.raw_yahoo_override
            if callable(ov):
                return ov(raw_sym, params)
            return 200, json.dumps(ov).encode("utf-8"), {"Content-Type": "application/json"}

        interval = (params.get("interval") or "1d").lower().strip()
        is_intraday = interval in ("60m", "1h", "240m", "4h", "30m", "15m", "5m")

        if is_intraday:
            ibars = self._get_intraday_for_profile(profile, interval)
            timestamps = [int(b["time"]) for b in ibars]
            opens = [b["open"] for b in ibars]
            highs = [b["high"] for b in ibars]
            lows = [b["low"] for b in ibars]
            closes = [b["close"] for b in ibars]
            volumes = [b["volume"] for b in ibars]
            adjcloses = list(closes)
        else:
            range_str = params.get("range", "2y")
            take = _period_to_bar_count(range_str)
            bars = profile.bars[-take:] if profile.bars else []
            tz = ZoneInfo(profile.timezone)
            if profile.custom_timestamps and len(profile.custom_timestamps) >= len(bars):
                timestamps = list(profile.custom_timestamps[-len(bars) :])
            else:
                timestamps = []
                for b in bars:
                    y, m, d = (int(x) for x in str(b["date"])[:10].split("-"))
                    local_dt = datetime(y, m, d, 15, 0, 0, tzinfo=tz)
                    timestamps.append(int(local_dt.astimezone(timezone.utc).timestamp()))
            opens = [b["open"] for b in bars]
            highs = [b["high"] for b in bars]
            lows = [b["low"] for b in bars]
            closes = [b["close"] for b in bars]
            volumes = [b["volume"] for b in bars]
            adj_factor = profile.adj_factor if profile.adj_factor is not None else 1.0
            adjcloses = [round(c * adj_factor, 6) for c in closes]

        last_price = profile.quote_price if profile.quote_price is not None else (closes[-1] if closes else 0.0)
        prev_close = profile.prev_close if profile.prev_close is not None else (closes[-2] if len(closes) >= 2 else last_price)
        market_time = int(time.time())
        if profile.updated_at_override:
            dt_ov = datetime.fromisoformat(profile.updated_at_override.replace("Z", "+00:00"))
            market_time = int(dt_ov.timestamp())

        result_entry: Dict[str, Any] = {
            "meta": {
                "symbol": urllib.parse.unquote(raw_sym),
                "shortName": profile.name,
                "longName": profile.name,
                "exchangeName": profile.exchange,
                "currency": profile.currency,
                "exchangeTimezoneName": profile.timezone,
                "regularMarketTime": market_time,
                "regularMarketPrice": last_price,
                "previousClose": prev_close,
                "chartPreviousClose": prev_close,
                "regularMarketDayHigh": profile.high_price or last_price,
                "regularMarketDayLow": profile.low_price or last_price,
                "regularMarketVolume": profile.volume or 0.0,
                "fiftyTwoWeekHigh": max(highs) if highs else last_price,
                "fiftyTwoWeekLow": min(lows) if lows else last_price,
            },
            "timestamp": timestamps,
            "indicators": {
                "quote": [{"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}],
                "adjclose": [{"adjclose": adjcloses}],
            },
        }
        if profile.splits_payload:
            result_entry["events"] = {"splits": profile.splits_payload}

        return (
            200,
            json.dumps({"chart": {"result": [result_entry], "error": None}}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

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
            with self._lock:
                profile = self.profiles.get(c_key)
            if profile is None:
                lines.append('v_pv_none_match="1";')
                continue
            parts = [""] * 55
            is_cn = code.lower().startswith(("sh", "sz", "bj"))
            parts[0] = "1" if code.lower().startswith("sh") else ("51" if code.lower().startswith("sz") else "200")
            parts[1] = profile.name
            parts[2] = code
            price = profile.quote_price if profile.quote_price is not None else 0.0
            prev = profile.prev_close if profile.prev_close is not None else price
            chg = round(price - prev, 4)
            chg_pct = round((chg / prev) * 100.0, 2) if prev > 0 else 0.0
            raw_vol = profile.volume or 0.0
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
            lines.append(f'v_{code}="{"~".join(parts)}";')
        return 200, "\n".join(lines).encode("gbk", errors="replace"), {"Content-Type": "application/x-javascript; charset=GBK"}

    def _build_tencent_kline_response(self, param: str) -> Tuple[int, bytes, Dict[str, str]]:
        segments = param.split(",")
        code = segments[0].strip() if segments else ""
        count = int(segments[4]) if len(segments) >= 5 and segments[4].isdigit() else 520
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
        return (
            200,
            json.dumps({"code": 0, "msg": "", "data": {code: {"qfqday": rows, "day": rows}}}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )

    def _build_stooq_response(self, sym_param: str) -> Tuple[int, bytes, Dict[str, str]]:
        canonical = self._canonical_key(sym_param)
        with self._lock:
            self.call_log.append({"provider": "stooq", "symbol": sym_param, "canonical": canonical})
            profile = self.profiles.get(canonical)
        fail = self._get_failure("stooq", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, b"error", {"Content-Type": "text/plain"}
        if profile is None:
            return 200, b"No data", {"Content-Type": "text/plain"}
        lines = ["Date,Open,High,Low,Close,Volume"] + [
            f"{b['date']},{b['open']},{b['high']},{b['low']},{b['close']},{b['volume']}" for b in profile.bars
        ]
        return 200, "\n".join(lines).encode("utf-8"), {"Content-Type": "text/csv"}

    def _build_okx_public_response(self, path: str, query: Dict[str, str]) -> Tuple[int, bytes, Dict[str, str]]:
        inst_id = query.get("instId", "BTC-USDT")
        canonical = self._canonical_key(inst_id)
        with self._lock:
            self.call_log.append({"provider": "okx_public", "symbol": inst_id, "canonical": canonical, "path": path})
            profile = self.profiles.get(canonical)
        if profile is not None and profile.delay_seconds > 0:
            time.sleep(profile.delay_seconds)
        fail = self._get_failure("okx_public", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, json.dumps({"code": "50000", "msg": "error", "data": []}).encode("utf-8"), {"Content-Type": "application/json"}
        if profile is None:
            return 404, json.dumps({"code": "51001", "msg": "Instrument does not exist", "data": []}).encode("utf-8"), {"Content-Type": "application/json"}

        if path.endswith("/market/ticker"):
            ts_ms = int(time.time() * 1000)
            if profile.updated_at_override:
                ts_ms = int(datetime.fromisoformat(profile.updated_at_override.replace("Z", "+00:00")).timestamp() * 1000)
            row = {
                "instType": "SPOT",
                "instId": inst_id,
                "last": str(profile.quote_price),
                "open24h": str(profile.prev_close or profile.quote_price),
                "high24h": str(profile.high_price or profile.quote_price),
                "low24h": str(profile.low_price or profile.quote_price),
                "vol24h": str(profile.volume or 15000.0),
                "ts": str(ts_ms),
            }
            return 200, json.dumps({"code": "0", "msg": "", "data": [row]}).encode("utf-8"), {"Content-Type": "application/json"}

        bar_param = (query.get("bar") or "1Dutc").upper()
        limit = int(query.get("limit") or 300)
        if bar_param in ("1H", "4H"):
            ibars = self._get_intraday_for_profile(profile, "4h" if bar_param == "4H" else "1h")[-limit:]
            rows = [
                [
                    str(int(b["time"]) * 1000),
                    str(b["open"]),
                    str(b["high"]),
                    str(b["low"]),
                    str(b["close"]),
                    str(b["volume"]),
                    str(b["volume"] * b["close"]),
                    str(b["volume"] * b["close"]),
                    "1" if b.get("closed", True) else "0",
                ]
                for b in reversed(ibars)
            ]
        else:
            dbars = profile.bars[-limit:]
            rows = []
            for b in reversed(dbars):
                y, m, d = (int(x) for x in str(b["date"])[:10].split("-"))
                ts_ms = int(datetime(y, m, d, 0, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
                rows.append(
                    [
                        str(ts_ms),
                        str(b["open"]),
                        str(b["high"]),
                        str(b["low"]),
                        str(b["close"]),
                        str(b["volume"]),
                        str(b["volume"] * b["close"]),
                        str(b["volume"] * b["close"]),
                        "1" if b.get("closed", True) else "0",
                    ]
                )
        return 200, json.dumps({"code": "0", "msg": "", "data": rows}).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_binance_public_response(self, path: str, query: Dict[str, str]) -> Tuple[int, bytes, Dict[str, str]]:
        pair = query.get("symbol", "BTCUSDT")
        canonical = self._canonical_key(pair)
        with self._lock:
            self.call_log.append({"provider": "binance_public", "symbol": pair, "canonical": canonical, "path": path})
            profile = self.profiles.get(canonical)
        fail = self._get_failure("binance_public", canonical)
        if isinstance(fail, Exception):
            raise fail
        if isinstance(fail, int):
            return fail, json.dumps({"code": -1000, "msg": "error"}).encode("utf-8"), {"Content-Type": "application/json"}
        if profile is None:
            return 400, json.dumps({"code": -1121, "msg": "Invalid symbol."}).encode("utf-8"), {"Content-Type": "application/json"}

        if path.endswith("/ticker/24hr"):
            px = profile.quote_price or 100.0
            prev = profile.prev_close or px
            payload = {
                "symbol": pair,
                "lastPrice": str(px),
                "prevClosePrice": str(prev),
                "openPrice": str(profile.open_price or prev),
                "highPrice": str(profile.high_price or px),
                "lowPrice": str(profile.low_price or px),
                "priceChange": str(round(px - prev, 6)),
                "priceChangePercent": str(round(((px - prev) / prev) * 100.0, 2) if prev > 0 else 0.0),
                "volume": str(profile.volume or 15000.0),
                "closeTime": int(time.time() * 1000),
            }
            return 200, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}

        iv = (query.get("interval") or "1d").lower()
        limit = int(query.get("limit") or 300)
        if iv in ("1h", "60m", "4h", "240m"):
            span_ms = 14_400_000 if iv in ("4h", "240m") else 3_600_000
            ibars = self._get_intraday_for_profile(profile, iv)[-limit:]
            rows = [
                [
                    int(b["time"]) * 1000,
                    str(b["open"]),
                    str(b["high"]),
                    str(b["low"]),
                    str(b["close"]),
                    str(b["volume"]),
                    int(b["time"]) * 1000 + span_ms - 1,
                    str(round(b["volume"] * b["close"], 4)),
                    120,
                    str(round(b["volume"] * (0.56 if b["close"] >= b["open"] else 0.44), 4)),
                    str(round(b["volume"] * b["close"] * 0.5, 4)),
                    "0",
                ]
                for b in ibars
            ]
        else:
            dbars = profile.bars[-limit:]
            rows = []
            for b in dbars:
                y, m, d = (int(x) for x in str(b["date"])[:10].split("-"))
                open_ms = int(datetime(y, m, d, 0, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
                rows.append(
                    [
                        open_ms,
                        str(b["open"]),
                        str(b["high"]),
                        str(b["low"]),
                        str(b["close"]),
                        str(b["volume"]),
                        open_ms + 86_400_000 - 1,
                        str(round(b["volume"] * b["close"], 4)),
                        450,
                        str(round(b["volume"] * (0.55 if b["close"] >= b["open"] else 0.45), 4)),
                        str(round(b["volume"] * b["close"] * 0.5, 4)),
                        "0",
                    ]
                )
        return 200, json.dumps(rows).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_okx_trading_response(
        self, path: str, method: str, query: Dict[str, str], body: bytes
    ) -> Tuple[int, bytes, Dict[str, str]]:
        v = self.okx_venue
        parsed_body = json.loads(body.decode("utf-8")) if body else {}

        if path == "/api/v5/account/balance":
            details = [
                {
                    "ccy": "USDT",
                    "eq": str(v.usdt_balance),
                    "availBal": str(v.usdt_balance),
                    "cashBal": str(v.usdt_balance),
                    "frozenBal": "0",
                    "eqUsd": str(v.usdt_balance),
                }
            ]
            total_eq = v.usdt_balance
            for ccy, qty in v.spot_holdings.items():
                if qty > 0:
                    prof = self.profiles.get(f"{ccy}-USDT")
                    px = float(prof.quote_price if prof and prof.quote_price else 68000.0)
                    eq_usd = round(qty * px, 4)
                    total_eq += eq_usd
                    details.append(
                        {
                            "ccy": ccy,
                            "eq": str(qty),
                            "availBal": str(qty),
                            "cashBal": str(qty),
                            "frozenBal": "0",
                            "eqUsd": str(eq_usd),
                        }
                    )
            return (
                200,
                json.dumps({"code": "0", "msg": "", "data": [{"totalEq": str(round(total_eq, 4)), "details": details}]}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )

        if path == "/api/v5/trade/order" and method == "POST":
            v.place_order_calls.append(copy.deepcopy(parsed_body))
            cl_id = str(parsed_body.get("clOrdId") or "")
            inst_id = str(parsed_body.get("instId") or "BTC-USDT")
            side = str(parsed_body.get("side") or "buy")
            sz = str(parsed_body.get("sz") or "0.01")
            px = str(parsed_body.get("px") or "68000")

            def _accept_order() -> str:
                if cl_id and cl_id in v.orders_by_cl_id:
                    return v.orders_by_cl_id[cl_id]
                ord_id = str(v.next_ord_seq)
                v.next_ord_seq += 1
                v.orders_by_id[ord_id] = {
                    "ordId": ord_id,
                    "clOrdId": cl_id,
                    "instId": inst_id,
                    "side": side,
                    "ordType": str(parsed_body.get("ordType") or "limit"),
                    "px": px,
                    "sz": sz,
                    "accFillSz": "0",
                    "avgPx": "0",
                    "state": "live",
                }
                if cl_id:
                    v.orders_by_cl_id[cl_id] = ord_id
                return ord_id

            if v.fail_next_place_order is not None:
                exc = v.fail_next_place_order
                v.fail_next_place_order = None
                if v.accept_behind_timeout:
                    _accept_order()
                raise exc

            ord_id = _accept_order()
            return (
                200,
                json.dumps({"code": "0", "msg": "", "data": [{"ordId": ord_id, "clOrdId": cl_id, "sCode": "0", "sMsg": ""}]}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )

        if path == "/api/v5/trade/order" and method == "GET":
            v.reconcile_queries.append({"path": path, "query": dict(query)})
            ord_id = query.get("ordId") or v.orders_by_cl_id.get(query.get("clOrdId", ""), "")
            row = v.orders_by_id.get(str(ord_id))
            if not row:
                return 200, json.dumps({"code": "51603", "msg": "Order does not exist", "data": []}).encode("utf-8"), {"Content-Type": "application/json"}
            clean = {k: val for k, val in row.items() if not k.startswith("_")}
            return 200, json.dumps({"code": "0", "msg": "", "data": [clean]}).encode("utf-8"), {"Content-Type": "application/json"}

        if path in ("/api/v5/trade/orders-pending", "/api/v5/trade/orders-history", "/api/v5/trade/orders-history-archive"):
            v.reconcile_queries.append({"path": path, "query": dict(query)})
            rows = []
            for row in v.orders_by_id.values():
                if path.endswith("orders-pending") and row.get("state") not in ("live", "partially_filled", "cancelling"):
                    continue
                rows.append({k: val for k, val in row.items() if not k.startswith("_")})
            return 200, json.dumps({"code": "0", "msg": "", "data": rows}).encode("utf-8"), {"Content-Type": "application/json"}

        if path in ("/api/v5/trade/fills", "/api/v5/trade/fills-history"):
            v.reconcile_queries.append({"path": path, "query": dict(query)})
            ord_filter = query.get("ordId")
            rows = [f for f in v.fills if not ord_filter or f.get("ordId") == str(ord_filter)]
            return 200, json.dumps({"code": "0", "msg": "", "data": rows}).encode("utf-8"), {"Content-Type": "application/json"}

        if path == "/api/v5/trade/cancel-order" and method == "POST":
            v.cancel_order_calls.append(copy.deepcopy(parsed_body))
            ord_id = str(parsed_body.get("ordId") or "")
            row = v.orders_by_id.get(ord_id)
            if v.on_cancel == "already_filled":
                if row is not None:
                    sz_f = float(row.get("sz") or 0.01)
                    px_f = float(row.get("px") or 68000.0)
                    v.record_fill(ord_id, row.get("clOrdId", ""), row.get("instId", "BTC-USDT"), row.get("side", "buy"), sz_f, px_f, f"FILL-RACE-{ord_id}")
                return (
                    200,
                    json.dumps({"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "51400", "sMsg": "Order already filled"}]}).encode("utf-8"),
                    {"Content-Type": "application/json"},
                )
            if v.on_cancel == "cancel_pending":
                if row is not None:
                    row["state"] = "cancelling"
                return (
                    200,
                    json.dumps({"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "0", "sMsg": "Cancel pending", "state": "cancelling"}]}).encode("utf-8"),
                    {"Content-Type": "application/json"},
                )
            if row is not None:
                row["state"] = "canceled"
            return (
                200,
                json.dumps({"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "0", "sMsg": ""}]}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )

        return 200, json.dumps({"code": "0", "msg": "", "data": []}).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_resend_response(
        self, url: str, path: str, method: str, headers: Dict[str, str], body: bytes
    ) -> Tuple[int, bytes, Dict[str, str]]:
        norm_headers = {k.lower(): val for k, val in headers.items()}
        parsed_body = json.loads(body.decode("utf-8")) if body else {}
        with self._lock:
            self.resend_calls.append(
                {
                    "url": url,
                    "path": path,
                    "method": method.upper(),
                    "headers": norm_headers,
                    "idempotency_key": norm_headers.get("idempotency-key"),
                    "body": parsed_body,
                }
            )
            if method.upper() == "GET":
                # Query-before-retry reconciliation endpoint
                msg_id = path.rstrip("/").split("/")[-1]
                if msg_id in self.resend_messages:
                    return 200, json.dumps(self.resend_messages[msg_id]).encode("utf-8"), {"Content-Type": "application/json"}
                return 200, json.dumps({"data": list(self.resend_messages.values())}).encode("utf-8"), {"Content-Type": "application/json"}

            idem_key = norm_headers.get("idempotency-key")
            if self.resend_queue:
                action = self.resend_queue.pop(0)
                if isinstance(action, Exception):
                    raise action
                if isinstance(action, dict):
                    status = int(action.get("status", 200))
                    resp_body = action.get("body", {"id": f"re_msg_{len(self.resend_calls):03d}"})
                    if status == 200 and isinstance(resp_body, dict) and resp_body.get("id"):
                        rec = {"id": resp_body["id"], "idempotency_key": idem_key, "last_event": "accepted"}
                        self.resend_messages[resp_body["id"]] = rec
                        if idem_key:
                            self.resend_messages[idem_key] = rec
                    return status, json.dumps(resp_body).encode("utf-8"), {"Content-Type": "application/json"}

            if idem_key and idem_key in self.resend_messages:
                existing = self.resend_messages[idem_key]
                return 200, json.dumps({"id": existing["id"]}).encode("utf-8"), {"Content-Type": "application/json"}

            msg_id = f"re_msg_{len(self.resend_calls):04d}"
            rec = {"id": msg_id, "idempotency_key": idem_key, "last_event": "accepted"}
            self.resend_messages[msg_id] = rec
            if idem_key:
                self.resend_messages[idem_key] = rec
            return 200, json.dumps({"id": msg_id}).encode("utf-8"), {"Content-Type": "application/json"}

    def _build_rss_xml_response(self) -> Tuple[int, bytes, Dict[str, str]]:
        items_xml: List[str] = []
        for art in self.news_articles:
            pub_dt = datetime.fromtimestamp(int(art.get("published_ts", time.time())), tz=timezone.utc)
            rfc_dt = pub_dt.strftime("%a, %d %b %Y %H:%M:%S +0000")
            items_xml.append(
                f"<item><title>{art['title']}</title>"
                f"<description>{art['summary']}</description>"
                f"<link>{art['link']}</link>"
                f"<pubDate>{rfc_dt}</pubDate>"
                f"<source>{art.get('publisher', 'Wire')}</source></item>"
            )
        xml_doc = f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>QuantPilot Wire</title>{"".join(items_xml)}</channel></rss>'
        return 200, xml_doc.encode("utf-8"), {"Content-Type": "application/rss+xml; charset=utf-8"}

    def _build_llm_response(
        self, url: str, method: str, headers: Dict[str, str], body: bytes
    ) -> Tuple[int, bytes, Dict[str, str]]:
        parsed_body = json.loads(body.decode("utf-8", errors="replace")) if body else {}
        with self._lock:
            self.llm_calls.append({"url": url, "method": method, "headers": dict(headers), "body": parsed_body})
            mode = self.llm_mode
            resp_text = self.llm_response_text
        if mode == "timeout":
            raise httpx.ReadTimeout("Simulated LLM timeout")
        if mode == "http_500":
            return 500, json.dumps({"error": {"message": "Upstream LLM 500"}}).encode("utf-8"), {"Content-Type": "application/json"}
        payload = {
            "id": "chatcmpl-v45-e2e",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": parsed_body.get("model", "deepseek-chat"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": resp_text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 40, "total_tokens": 140},
        }
        return 200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), {"Content-Type": "application/json"}

    def dispatch_http(
        self, url: str, method: str = "GET", headers: Optional[Dict[str, str]] = None, body: bytes = b""
    ) -> Tuple[int, bytes, Dict[str, str]]:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items() if v}

        if host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com") and "/v8/finance/chart/" in path:
            raw_sym = path.split("/v8/finance/chart/", 1)[1].strip("/")
            return self._build_yahoo_v8_response(raw_sym, query)

        if host == "qt.gtimg.cn":
            q_val = query.get("q", "")
            if not q_val and "q=" in path:
                q_val = path.split("q=", 1)[1].split("&", 1)[0]
            elif not q_val and "q=" in parsed.query:
                q_val = parsed.query.split("q=", 1)[1].split("&", 1)[0]
            return self._build_tencent_quote_response(q_val)

        if host == "web.ifzq.gtimg.cn":
            return self._build_tencent_kline_response(query.get("param", ""))

        if host in ("stooq.com", "www.stooq.com") and path.rstrip("/") == "/q/d/l":
            return self._build_stooq_response(query.get("s", ""))

        if host == "www.okx.com" and path.startswith("/api/v5/market/"):
            return self._build_okx_public_response(path, query)

        if host == "www.okx.com" and path.startswith("/api/v5/"):
            return self._build_okx_trading_response(path, method.upper(), query, body)

        if host in ("api.binance.com", "testnet.binance.vision") and path.startswith("/api/v3/"):
            return self._build_binance_public_response(path, query)

        if host == "api.resend.com" and path.startswith("/emails"):
            return self._build_resend_response(url, path, method, headers or {}, body)

        if host in ("www.pushplus.plus", "api.telegram.org", "api.day.app", "discord.com", "discordapp.com", "webhook.e2e.local"):
            with self._lock:
                self.push_calls.append({"url": url, "method": method, "body": body.decode("utf-8", errors="replace")})
            return 200, json.dumps({"code": 200, "ok": True, "id": "push_ok_01"}).encode("utf-8"), {"Content-Type": "application/json"}

        if host in ("feeds.finance.yahoo.com", "news.google.com"):
            return self._build_rss_xml_response()

        if host in ("markets.newyorkfed.org", "cdn.cboe.com", "api.nasdaq.com", "www.sec.gov", "data.sec.gov", "nfs.faireconomy.media", "finnhub.io"):
            if host == "nfs.faireconomy.media":
                return 200, json.dumps([]).encode("utf-8"), {"Content-Type": "application/json"}
            if host == "www.sec.gov":
                return 200, json.dumps({"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"}}).encode("utf-8"), {"Content-Type": "application/json"}
            return 200, json.dumps({"data": {}, "rates": []}).encode("utf-8"), {"Content-Type": "application/json"}

        if host == "www.federalreserve.gov":
            csv_txt = "Series Description,DGS2,DGS10\n2026-11-25,4.15,4.28\n2026-11-26,4.12,4.25\n"
            return 200, csv_txt.encode("utf-8"), {"Content-Type": "text/csv"}

        if "/chat/completions" in path or "/v1/messages" in path or host in ("api.deepseek.com", "api.openai.com", "api.anthropic.com", "llm.e2e.local"):
            return self._build_llm_response(url, method, headers or {}, body)

        raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked external network call to {url}")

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
                **_: Any,
            ) -> pd.DataFrame:
                with harness._lock:
                    harness.call_log.append(
                        {"provider": "yfinance", "symbol": self.ticker, "canonical": self._canonical, "params": {"period": period, "interval": interval}}
                    )
                    profile = harness.profiles.get(self._canonical)
                fail = harness._get_failure("yfinance", self._canonical)
                if isinstance(fail, Exception):
                    raise fail
                if fail is not None:
                    raise RuntimeError(f"Mocked yfinance history failure: {fail}")
                if profile is None or not profile.bars:
                    return pd.DataFrame()
                iv = interval.lower().strip()
                if iv in ("60m", "1h", "240m", "4h"):
                    ibars = harness._get_intraday_for_profile(profile, iv)
                    idx = pd.to_datetime([int(b["time"]) for b in ibars], unit="s", utc=True)
                    return pd.DataFrame(
                        {
                            "Open": [b["open"] for b in ibars],
                            "High": [b["high"] for b in ibars],
                            "Low": [b["low"] for b in ibars],
                            "Close": [b["close"] for b in ibars],
                            "Volume": [b["volume"] for b in ibars],
                        },
                        index=idx,
                    )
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
                    harness.call_log.append({"provider": "yfinance_info", "symbol": self.ticker, "canonical": self._canonical})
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
                if fail is not None or profile is None:
                    return _FakeFastInfo({})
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
                        "year_high": max((b["high"] for b in profile.bars), default=profile.quote_price),
                        "year_low": min((b["low"] for b in profile.bars), default=profile.quote_price),
                    }
                )

            @property
            def calendar(self) -> Dict[str, Any]:
                with harness._lock:
                    profile = harness.profiles.get(self._canonical)
                return copy.deepcopy(profile.yf_calendar) if profile else {}

            @property
            def news(self) -> List[Dict[str, Any]]:
                with harness._lock:
                    profile = harness.profiles.get(self._canonical)
                    custom_news = copy.deepcopy(profile.yf_news) if (profile and profile.yf_news is not None) else None
                    articles = copy.deepcopy(harness.news_articles)
                if custom_news is not None:
                    return custom_news
                out: List[Dict[str, Any]] = []
                for idx, art in enumerate(articles):
                    out.append(
                        {
                            "uuid": f"news-{idx}",
                            "title": art["title"],
                            "summary": art["summary"],
                            "publisher": art.get("publisher", "FinancialWire"),
                            "link": art["link"],
                            "providerPublishTime": int(art.get("published_ts", time.time())),
                            "relatedTickers": list(art.get("symbols", [])),
                        }
                    )
                return out

        return _FakeTicker(raw_sym)


# ---------------------------------------------------------------------------
# Multi-Domain SQLite WAL & Environment Controller (`DomainBoundTestClient`)
# ---------------------------------------------------------------------------
def _iter_active_backend_modules() -> Iterator[Tuple[str, types.ModuleType]]:
    for mod_name, mod in list(sys.modules.items()):
        if mod is None:
            continue
        if any(mod_name == p or mod_name.startswith(f"{p}.") for p in ACTIVE_BACKEND_PREFIXES):
            yield mod_name, mod


def clear_runtime_caches() -> None:
    cache_mod = sys.modules.get("data_gateway.cache")
    dual_cls = getattr(cache_mod, "DualModeCache", None) if cache_mod is not None else None
    if not isinstance(dual_cls, type):
        dual_cls = None

    known_attrs = ("cache", "dual_cache", "default_cache", "market_cache", "_cache", "_score_cache", "score_cache", "_research_cache")
    seen_ids: set[int] = set()
    candidates: List[Any] = []

    def _collect(obj: Any) -> None:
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
                _collect(attr_val)
            elif attr_name in known_attrs:
                _collect(attr_val)
            if attr_name == "gateway" and attr_val is not None and not isinstance(attr_val, type):
                for gw_attr in ("cache", "_cache", "_quote_cache", "_bars_cache", "_fundamentals_cache", "_memory_cache"):
                    _collect(getattr(attr_val, gw_attr, None))

    for obj in candidates:
        if hasattr(obj, "invalidate_prefix") and callable(obj.invalidate_prefix):
            obj.invalidate_prefix("")
        elif hasattr(obj, "clear") and callable(obj.clear):
            obj.clear()
        for inner_attr in ("_memory", "_store", "_data"):
            inner = getattr(obj, inner_attr, None)
            if isinstance(inner, dict):
                inner.clear()

    fx_mod = sys.modules.get("services.fx_rates")
    if fx_mod is not None and hasattr(fx_mod, "_FX_CACHE"):
        setattr(fx_mod, "_FX_CACHE", None)


def make_wal_sqlite_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        echo=False,
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _set_wal_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    return eng


@dataclass
class DomainContext:
    name: str
    runtime_mode: str
    environment: str
    base_dir: Path
    db_path: Path
    vault_path: Path
    r2_root: Path
    engine: Engine
    session_local: Any
    local_session_token: str = ""
    internal_service_secret: str = ""
    use_qp_data_dir_alias: bool = False
    extra_env: Dict[str, str] = field(default_factory=dict)
    initialized: bool = False


class DomainBoundTestClient:
    """Opaque-box FastAPI TestClient proxy that activates its isolated domain before each HTTP call."""

    def __init__(
        self,
        workspace: "RuntimeDomainWorkspace",
        domain: DomainContext,
        default_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.workspace = workspace
        self.domain = domain
        self.default_headers: Dict[str, str] = dict(default_headers or {})

    def _merged_headers(self, headers: Optional[Dict[str, str]]) -> Dict[str, str]:
        merged = dict(self.default_headers)
        if headers:
            for k, v in headers.items():
                if v is None:
                    merged.pop(k, None)
                else:
                    merged[k] = v
        return merged

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self.workspace.activate(self.domain)
        kwargs["headers"] = self._merged_headers(kwargs.get("headers"))
        return self.workspace.raw_test_client.request(method, url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url, **kwargs)

    def head(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("HEAD", url, **kwargs)


class RuntimeDomainWorkspace:
    """Manages isolated `local_research` and `cloud` SQLite WAL worlds within a single pytest test."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import config as config_mod
        import database as db_mod
        from fastapi.testclient import TestClient
        from main import app

        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self._lock = threading.RLock()
        self._config_mod = config_mod
        self._db_mod = db_mod
        self._orig_engine = db_mod.engine
        self._orig_session_local = db_mod.SessionLocal
        self._created_engines: List[Engine] = []
        self._active_domain_key: Optional[str] = None
        self._active_domain: Optional[DomainContext] = None

        # Redirect r2_client default root & singleton into tmp_path so zero files touch backend/data/r2_local
        r2_fallback = tmp_path / "shared_r2_local"
        r2_fallback.mkdir(parents=True, exist_ok=True)
        try:
            import importlib

            r2_mod = importlib.import_module("storage.r2_client")
            monkeypatch.setattr(r2_mod, "_default_writable_r2_root", lambda: r2_fallback)
            if hasattr(r2_mod, "r2_client") and hasattr(r2_mod.r2_client, "local_root"):
                monkeypatch.setattr(r2_mod.r2_client, "local_root", r2_fallback)
        except ImportError:
            pass

        self.local_token = "qp_local_v45_session_" + secrets.token_hex(16)
        self.cloud_secret = "qp-placeholder-cloud-secret-0001"

        local_ud = tmp_path / "local_ud"
        self.local_domain = self._create_domain(
            name="local_default",
            runtime_mode="local_research",
            environment="development",
            base_dir=local_ud,
            db_rel="state/quantpilot_local.db",
            local_session_token=self.local_token,
            internal_service_secret="",
        )

        cloud_root = tmp_path / "cloud_state"
        self.cloud_domain = self._create_domain(
            name="cloud_default",
            runtime_mode="cloud",
            environment="production",
            base_dir=cloud_root,
            db_rel="quantpilot_cloud.db",
            local_session_token="",
            internal_service_secret=self.cloud_secret,
        )

        # Activate local domain prior to entering TestClient lifespan
        self.activate(self.local_domain)
        self._tc_cm = TestClient(app, raise_server_exceptions=False)
        self.raw_test_client = self._tc_cm.__enter__()

        self.local_client = DomainBoundTestClient(
            self,
            self.local_domain,
            default_headers={
                "X-QuantPilot-Local-Token": self.local_token,
                "Origin": "http://127.0.0.1:3000",
            },
        )
        self.local_unauth_client = DomainBoundTestClient(
            self,
            self.local_domain,
            default_headers={"Origin": "http://127.0.0.1:3000"},
        )
        self.local_evil_origin_client = DomainBoundTestClient(
            self,
            self.local_domain,
            default_headers={
                "X-QuantPilot-Local-Token": self.local_token,
                "Origin": "https://evil-attacker.example.org",
            },
        )
        self.cloud_admin_client = DomainBoundTestClient(
            self,
            self.cloud_domain,
            default_headers={
                "X-QuantPilot-Service-Secret": self.cloud_secret,
                "X-QuantPilot-User-Role": "admin",
                "Origin": "https://app.quantpilot.example.com",
            },
        )
        self.cloud_public_client = DomainBoundTestClient(
            self,
            self.cloud_domain,
            default_headers={
                "X-QuantPilot-Service-Secret": self.cloud_secret,
                "X-QuantPilot-User-Role": "public",
            },
        )
        self.cloud_unauth_client = DomainBoundTestClient(self, self.cloud_domain, default_headers={})

    def _create_domain(
        self,
        *,
        name: str,
        runtime_mode: str,
        environment: str,
        base_dir: Path,
        db_rel: str,
        local_session_token: str,
        internal_service_secret: str,
        use_qp_data_dir_alias: bool = False,
        extra_env: Optional[Dict[str, str]] = None,
    ) -> DomainContext:
        db_path = base_dir / db_rel
        vault_path = base_dir / "state" / "vault.key"
        r2_root = self.tmp_path / "r2_domains" / name
        r2_root.mkdir(parents=True, exist_ok=True)
        eng = make_wal_sqlite_engine(db_path)
        self._created_engines.append(eng)
        sess_local = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        return DomainContext(
            name=name,
            runtime_mode=runtime_mode,
            environment=environment,
            base_dir=base_dir,
            db_path=db_path,
            vault_path=vault_path,
            r2_root=r2_root,
            engine=eng,
            session_local=sess_local,
            local_session_token=local_session_token,
            internal_service_secret=internal_service_secret,
            use_qp_data_dir_alias=use_qp_data_dir_alias,
            extra_env=dict(extra_env or {}),
        )

    def make_local_client(
        self,
        user_data_dir: Path,
        *,
        runtime_mode: str = "local_research",
        local_token: Optional[str] = None,
        use_qp_data_dir_alias: bool = False,
        default_headers: Optional[Dict[str, str]] = None,
        extra_env: Optional[Dict[str, str]] = None,
    ) -> DomainBoundTestClient:
        tok = self.local_token if local_token is None else local_token
        dom = self._create_domain(
            name=f"custom_{len(self._created_engines)}_{user_data_dir.name[:16]}",
            runtime_mode=runtime_mode,
            environment="development",
            base_dir=user_data_dir,
            db_rel="state/quantpilot_local.db",
            local_session_token=tok,
            internal_service_secret="",
            use_qp_data_dir_alias=use_qp_data_dir_alias,
            extra_env=extra_env,
        )
        hdrs = (
            dict(default_headers)
            if default_headers is not None
            else ({"X-QuantPilot-Local-Token": tok, "Origin": "http://127.0.0.1:3000"} if tok else {})
        )
        return DomainBoundTestClient(self, dom, default_headers=hdrs)

    def make_broken_db_client(
        self,
        user_data_dir: Path,
        *,
        runtime_mode: str = "local_research",
    ) -> DomainBoundTestClient:
        """Create an opaque-box client whose SQLite path is replaced by a directory so engine.connect() raises OperationalError."""
        if runtime_mode == "cloud":
            dom = self._create_domain(
                name=f"broken_cloud_{len(self._created_engines)}",
                runtime_mode="cloud",
                environment="production",
                base_dir=user_data_dir,
                db_rel="state/quantpilot_cloud_broken.db",
                local_session_token="",
                internal_service_secret=self.cloud_secret,
            )
            client = DomainBoundTestClient(
                self,
                dom,
                default_headers={
                    "X-QuantPilot-Service-Secret": self.cloud_secret,
                    "X-QuantPilot-User-Role": "admin",
                },
            )
        else:
            client = self.make_local_client(user_data_dir, runtime_mode=runtime_mode)
        self.activate(client.domain)
        client.domain.engine.dispose()
        for candidate in (
            client.domain.db_path,
            Path(f"{client.domain.db_path}-wal"),
            Path(f"{client.domain.db_path}-shm"),
        ):
            if candidate.is_file() or candidate.is_symlink():
                candidate.unlink(missing_ok=True)
        client.domain.db_path.mkdir(parents=True, exist_ok=True)
        return client

    def switch_user_data_dir(self, user_data_dir: Path) -> DomainBoundTestClient:
        client = self.make_local_client(user_data_dir)
        self.local_domain = client.domain
        self.local_client = client
        return client

    def _set_env_and_setting(self, key: str, str_val: str, typed_val: Any = None) -> None:
        self.monkeypatch.setenv(key, str_val)
        settings_obj = self._config_mod.settings
        val = str_val if typed_val is None else typed_val
        if hasattr(settings_obj, key):
            self.monkeypatch.setattr(settings_obj, key, val)

    def activate(self, domain: DomainContext) -> None:
        import runtime_config as rc_mod

        with self._lock:
            if self._active_domain is domain:
                return

            db_url = f"sqlite:///{domain.db_path}"
            self._set_env_and_setting("DATABASE_URL", db_url, db_url)
            self._set_env_and_setting("RUNTIME_MODE", domain.runtime_mode, domain.runtime_mode)
            self._set_env_and_setting("ENVIRONMENT", domain.environment, domain.environment)
            self._set_env_and_setting("ENABLE_SCHEDULER", "false", False)
            self._set_env_and_setting("LOCAL_SESSION_TOKEN", domain.local_session_token, domain.local_session_token)
            self._set_env_and_setting(
                "INTERNAL_SERVICE_SECRET", domain.internal_service_secret, domain.internal_service_secret
            )
            self.monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(domain.vault_path))

            if domain.runtime_mode in ("local_research", "local-research"):
                if domain.use_qp_data_dir_alias:
                    self._set_env_and_setting("QUANTPILOT_USER_DATA_DIR", "", "")
                    self._set_env_and_setting("QP_DATA_DIR", str(domain.base_dir), str(domain.base_dir))
                else:
                    self._set_env_and_setting("QUANTPILOT_USER_DATA_DIR", str(domain.base_dir), str(domain.base_dir))
                    self._set_env_and_setting("QP_DATA_DIR", "", "")
            else:
                self._set_env_and_setting("QUANTPILOT_USER_DATA_DIR", "", "")
                self._set_env_and_setting("QP_DATA_DIR", "", "")

            for ek, ev in domain.extra_env.items():
                self._set_env_and_setting(ek, ev, ev)

            try:
                import importlib

                r2_mod = importlib.import_module("storage.r2_client")
                self.monkeypatch.setattr(r2_mod, "_default_writable_r2_root", lambda root=domain.r2_root: root)
                if hasattr(r2_mod, "r2_client") and hasattr(r2_mod.r2_client, "local_root"):
                    self.monkeypatch.setattr(r2_mod.r2_client, "local_root", domain.r2_root)
            except ImportError:
                pass

            db_mod = self._db_mod
            if self._active_domain_key != domain.name:
                # Reset cached engine-id guards so ensure_*_tables runs cleanly on the target engine
                for attr_name in list(vars(db_mod).keys()):
                    if attr_name.endswith("_ready_engine_id"):
                        setattr(db_mod, attr_name, None)

                setattr(db_mod, "engine", domain.engine)
                setattr(db_mod, "SessionLocal", domain.session_local)

                for _, mod in _iter_active_backend_modules():
                    try:
                        mod_vars = vars(mod)
                    except TypeError:
                        continue
                    for attr_name, attr_val in list(mod_vars.items()):
                        if attr_name == "engine" and isinstance(attr_val, Engine):
                            setattr(mod, attr_name, domain.engine)
                        elif attr_name == "SessionLocal" and isinstance(attr_val, sessionmaker):
                            setattr(mod, attr_name, domain.session_local)

                clear_runtime_caches()
                if not domain.initialized:
                    db_mod.init_db()
                    domain.initialized = True
                    rc_mod.reset_runtime_config()
                self._active_domain_key = domain.name
            self._active_domain = domain

    def close(self) -> None:
        try:
            self._tc_cm.__exit__(None, None, None)
        finally:
            with self._lock:
                try:
                    clear_runtime_caches()
                except Exception:
                    pass
                db_mod = self._db_mod
                for attr_name in list(vars(db_mod).keys()):
                    if attr_name.endswith("_ready_engine_id"):
                        setattr(db_mod, attr_name, None)

                created_set = set(self._created_engines)
                for _, mod in _iter_active_backend_modules():
                    try:
                        mod_vars = vars(mod)
                    except TypeError:
                        continue
                    for attr_name, attr_val in list(mod_vars.items()):
                        if isinstance(attr_val, Engine) and attr_val in created_set:
                            setattr(mod, attr_name, self._orig_engine)
                        elif attr_name == "SessionLocal" and isinstance(attr_val, sessionmaker):
                            setattr(mod, attr_name, self._orig_session_local)

                setattr(db_mod, "engine", self._orig_engine)
                setattr(db_mod, "SessionLocal", self._orig_session_local)
                self._active_domain = None
                self._active_domain_key = None

                # Remove and close any root logger FileHandler attached to disposable userData dirs
                root_logger = logging.getLogger()
                tmp_prefix = str(self.tmp_path.resolve())
                for handler in list(root_logger.handlers):
                    log_target = getattr(handler, "_quantpilot_user_log_path", None)
                    base_fn = getattr(handler, "baseFilename", None)
                    matches_tmp = isinstance(base_fn, str) and str(Path(base_fn).resolve()).startswith(tmp_prefix)
                    if log_target is not None or matches_tmp:
                        root_logger.removeHandler(handler)
                        try:
                            handler.close()
                        except Exception:
                            pass

                for eng in self._created_engines:
                    eng.dispose()


# ---------------------------------------------------------------------------
# Opaque-Box CLI, Next.js BFF, Electron Preload, TS AST Closure & Error Helpers
# ---------------------------------------------------------------------------
def extract_error_code(resp_or_json: Any) -> Optional[str]:
    body = resp_or_json.json() if hasattr(resp_or_json, "json") else resp_or_json
    if not isinstance(body, dict):
        return None
    if isinstance(body.get("code"), str) and body["code"]:
        return body["code"]
    detail = body.get("detail")
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        return detail["code"]
    if isinstance(detail, str) and detail:
        return detail
    return None


def assert_error_code(resp: httpx.Response, expected_status: int, expected_code: str) -> Dict[str, Any]:
    assert resp.status_code == expected_status, (
        f"Expected HTTP {expected_status} ({expected_code}), got {resp.status_code}: {resp.text[:400]}"
    )
    body = resp.json()
    actual_code = extract_error_code(body)
    assert actual_code == expected_code, (
        f"Expected error code {expected_code!r}, got {actual_code!r} in payload {body}"
    )
    return body


def reconcile_account_orders(client: DomainBoundTestClient, account_id: int) -> httpx.Response:
    """Call M4 account reconcile contract, falling back to /orders/reconcile only if /accounts/{id}/reconcile is 404."""
    resp = client.post(f"/api/trading/accounts/{account_id}/reconcile")
    if resp.status_code == 404:
        resp = client.post(f"/api/trading/orders/reconcile?account_id={account_id}")
    assert resp.status_code == 200, f"Order reconciliation failed ({resp.status_code}): {resp.text[:300]}"
    return resp


def configure_email_env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    resend_api_key: str = "re_placeholder_resend_v45_000001",
    sender: str = "digest@quantpilot.example.com",
    recipients: str = "pilot@quantpilot.example.com",
) -> None:
    from config import settings

    pairs = {
        "RESEND_API_KEY": resend_api_key,
        "ALERT_EMAIL_FROM": sender,
        "ALERT_EMAIL_TO": recipients,
        "DAILY_REPORT_RECIPIENTS": recipients,
        "EMAIL_PROVIDER": "resend",
        "DAILY_REPORT_ENABLED": "true",
    }
    for k, v in pairs.items():
        monkeypatch.setenv(k, v)
        if hasattr(settings, k):
            monkeypatch.setattr(settings, k, True if v == "true" else v)


def configure_llm_env(
    monkeypatch: pytest.MonkeyPatch,
    api_key: str = "sk-placeholder-llm-secret-key-00000001",
    provider: str = "deepseek",
    base_url: str = "https://api.deepseek.com/v1",
    model: str = "deepseek-chat",
) -> None:
    from config import settings

    for k, v in (
        ("DEFAULT_LLM_PROVIDER", provider),
        ("LLM_API_KEY", api_key),
        ("DEEPSEEK_API_KEY", api_key),
        ("LLM_BASE_URL", base_url),
        ("LLM_MODEL", model),
    ):
        monkeypatch.setenv(k, v)
        if hasattr(settings, k):
            monkeypatch.setattr(settings, k, v)


def create_domain_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RuntimeDomainWorkspace:
    """Create a standalone RuntimeDomainWorkspace (allowing tests to verify full setup + .close() isolation)."""
    return RuntimeDomainWorkspace(tmp_path=tmp_path, monkeypatch=monkeypatch)


def assert_valid_model_card(card: Any) -> None:
    """Validate required ModelCard dimensions via normalized key aliases without brittle naming lock-in."""
    assert isinstance(card, dict) and len(card) > 0, f"Expected non-empty ModelCard dict, got {card!r}"
    flat_keys = " ".join(str(k).lower() for k in card.keys())
    for val in card.values():
        if isinstance(val, dict):
            flat_keys += " " + " ".join(str(sk).lower() for sk in val.keys())
    required_groups = {
        "train_window": ("train",),
        "oos_window": ("oos", "val", "out_of_sample", "test_window"),
        "sample_count": ("sample", "count", "n_obs", "rows"),
        "missingness": ("missing", "null_rate", "nan_rate"),
        "null_baseline": ("baseline", "null", "naive"),
        "calibration": ("brier", "ece", "calibrat"),
        "confidence_interval": ("ci", "bootstrap", "confidence"),
    }
    for dim, aliases in required_groups.items():
        assert any(tok in flat_keys for tok in aliases), (
            f"ModelCard missing required dimension {dim!r} (aliases={aliases}) in keys={list(card.keys())}"
        )


def run_repo_python_script(
    rel_script: str,
    args: Sequence[str] = (),
    *,
    extra_env: Optional[Dict[str, str]] = None,
    timeout: float = 180.0,
) -> subprocess.CompletedProcess[str]:
    script_path = REPO_ROOT / rel_script
    assert script_path.is_file(), f"Missing required v4.5 CLI script: {rel_script}"
    env = os.environ.copy()
    for k in ("RESEND_API_KEY", "PUSHPLUS_TOKEN", "DISCORD_WEBHOOK_URL", "INTERNAL_SERVICE_SECRET", "LOCAL_SESSION_TOKEN"):
        env.pop(k, None)
    py_paths = [str(BACKEND_DIR), str(REPO_ROOT)]
    if env.get("PYTHONPATH"):
        py_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(py_paths)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(script_path), *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def extract_benchmark_metrics(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    candidates = (
        payload.get("benchmarks")
        or payload.get("workloads")
        or payload.get("results")
        or payload.get("suites")
        or payload
    )
    if isinstance(candidates, list):
        return {
            str(item.get("name") or item.get("workload") or item.get("id")): item
            for item in candidates
            if isinstance(item, dict)
        }
    if isinstance(candidates, dict):
        return {k: v for k, v in candidates.items() if isinstance(v, dict) and "p50_ms" in v}
    return {}


_BFF_RUNNER_JS = r"""
const fs = require("fs");
const path = require("path");
const http = require("http");
const Module = require("module");

const payload = JSON.parse(process.argv[1]);
const repoRoot = payload.repoRoot;
const frontendRoot = path.join(repoRoot, "frontend");
const ts = require(path.join(frontendRoot, "node_modules/typescript"));
const { NextRequest } = require(path.join(frontendRoot, "node_modules/next/server"));

const origResolve = Module._resolveFilename;
Module._resolveFilename = function (request, parent, isMain, options) {
  if (request.startsWith("@/")) {
    const base = path.join(frontendRoot, "src", request.slice(2));
    for (const ext of ["", ".ts", ".tsx", ".js", "/index.ts", "/index.tsx"]) {
      if (fs.existsSync(base + ext) && fs.statSync(base + ext).isFile()) return base + ext;
    }
  }
  const extraOpts = (!request.startsWith(".") && !path.isAbsolute(request))
    ? { ...options, paths: [...(options?.paths || []), path.join(frontendRoot, "node_modules")] }
    : options;
  return origResolve.call(this, request, parent, isMain, extraOpts);
};

for (const ext of [".ts", ".tsx"]) {
  Module._extensions[ext] = function (mod, filename) {
    const src = fs.readFileSync(filename, "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        jsx: ts.JsxEmit.ReactJSX,
        esModuleInterop: true,
      },
      fileName: filename,
    });
    mod._compile(out.outputText, filename);
  };
}

(async () => {
  let capturedUpstream = null;
  let server = null;
  if (payload.mockUpstream) {
    server = http.createServer((req, res) => {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        capturedUpstream = {
          method: req.method,
          url: req.url,
          headers: req.headers,
          body: Buffer.concat(chunks).toString("utf8"),
        };
        const status = payload.mockUpstream.status || 200;
        const respHeaders = {
          "content-type": "application/json",
          ...(payload.mockUpstream.headers || {}),
        };
        res.writeHead(status, respHeaders);
        res.end(JSON.stringify(payload.mockUpstream.body ?? { ok: true }));
      });
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const port = server.address().port;
    process.env.BACKEND_URL = `http://127.0.0.1:${port}`;
  }

  for (const [k, v] of Object.entries(payload.env || {})) {
    if (v === null) delete process.env[k];
    else process.env[k] = String(v);
  }

  try {
    const route = require(path.join(frontendRoot, "src/app/api/qp/[...path]/route.ts"));
    const handler = route[payload.method.toUpperCase()];
    const reqInit = { method: payload.method.toUpperCase(), headers: payload.headers || {} };
    if (payload.body !== undefined && payload.body !== null) {
      reqInit.body = typeof payload.body === "string" ? payload.body : JSON.stringify(payload.body);
    }
    const req = new NextRequest(payload.url, reqInit);
    const resp = await handler(req, { params: Promise.resolve({ path: payload.pathSegments }) });
    const text = await resp.text();
    let json = null;
    try { json = JSON.parse(text); } catch (_err) { json = null; }
    const headersObj = {};
    resp.headers.forEach((v, k) => { headersObj[k.toLowerCase()] = v; });
    console.log(JSON.stringify({
      status: resp.status,
      headers: headersObj,
      text,
      json,
      capturedUpstream,
    }));
  } finally {
    if (server) server.close();
  }
})();
"""


def invoke_bff_route(
    path_segments: Sequence[str],
    *,
    method: str = "GET",
    query: str = "",
    headers: Optional[Dict[str, str]] = None,
    body: Any = None,
    env: Optional[Dict[str, Optional[str]]] = None,
    mock_upstream: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    seg_part = "/".join(path_segments)
    url = f"http://127.0.0.1:3000/api/qp/{seg_part}{('?' + query.lstrip('?')) if query else ''}"
    request_headers = dict(headers or {})
    if not any(key.lower() == "host" for key in request_headers):
        # A real HTTP client always sends Host. Keep the test transport faithful so
        # local-only routes exercise their production security contract.
        request_headers["host"] = urllib.parse.urlsplit(url).netloc
    arg = json.dumps(
        {
            "repoRoot": str(REPO_ROOT),
            "method": method,
            "url": url,
            "pathSegments": list(path_segments),
            "headers": request_headers,
            "body": body,
            "env": env or {},
            "mockUpstream": mock_upstream,
        }
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", _BFF_RUNNER_JS, arg],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=25.0,
        check=False,
    )
    assert proc.returncode == 0, f"Next.js BFF execution failed: {proc.stderr}"
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


_PRELOAD_RUNNER_JS = r"""
const fs = require("fs");
const path = require("path");
const Module = require("module");

const { repoRoot, preloadFile } = JSON.parse(process.argv[1]);
const ts = require(path.join(repoRoot, "frontend/node_modules/typescript"));

const exposedMainWorld = {};
const ipcInvocations = [];
const mockElectron = {
  contextBridge: {
    exposeInMainWorld(key, api) {
      exposedMainWorld[key] = api;
    },
  },
  ipcRenderer: {
    invoke(channel, ...args) {
      ipcInvocations.push({ channel, args });
      return Promise.resolve({ ok: true, channel, args });
    },
    on() {},
    removeListener() {},
  },
};

const origResolve = Module._resolveFilename;
Module._resolveFilename = function (request, parent, isMain, options) {
  if (parent && parent.filename && (request.startsWith("./") || request.startsWith("../"))) {
    const baseDir = path.dirname(parent.filename);
    const direct = path.resolve(baseDir, request);
    if (!fs.existsSync(direct)) {
      const extMap = {
        ".js": [".ts", ".tsx"],
        ".mjs": [".mts", ".ts"],
        ".cjs": [".cts", ".ts"],
      };
      const reqExt = path.extname(request);
      if (extMap[reqExt]) {
        const stem = direct.slice(0, -reqExt.length);
        for (const altExt of extMap[reqExt]) {
          if (fs.existsSync(stem + altExt) && fs.statSync(stem + altExt).isFile()) {
            return stem + altExt;
          }
        }
      }
    }
  }
  return origResolve.call(this, request, parent, isMain, options);
};

const origLoad = Module._load;
Module._load = function (request, parent, isMain) {
  if (request === "electron") return mockElectron;
  return origLoad.call(this, request, parent, isMain);
};

for (const ext of [".ts", ".tsx", ".mts", ".cts", ".mjs"]) {
  Module._extensions[ext] = function (mod, filename) {
    const src = fs.readFileSync(filename, "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.CommonJS,
        target: ts.ScriptTarget.ES2022,
        esModuleInterop: true,
      },
      fileName: filename,
    });
    mod._compile(out.outputText, filename);
  };
}

(async () => {
  require(preloadFile);
  const api = exposedMainWorld.quantpilotDesktop;
  const describeVal = (v) => {
    if (typeof v === "function") return "function";
    if (v && typeof v === "object") {
      const out = {};
      for (const k of Object.keys(v)) out[k] = describeVal(v[k]);
      return out;
    }
    return typeof v;
  };
  let runtimeSample = null;
  if (api && typeof api.getRuntimeInfo === "function") {
    runtimeSample = await api.getRuntimeInfo();
  }
  if (api && typeof api.openSecondaryChartWindow === "function") {
    await api.openSecondaryChartWindow("NVDA", "4h");
  }
  if (api && api.cloudTokenStore && typeof api.cloudTokenStore.getStatus === "function") {
    await api.cloudTokenStore.getStatus();
  }
  console.log(JSON.stringify({
    exposedKeys: Object.keys(exposedMainWorld),
    shape: api ? describeVal(api) : null,
    ipcInvocations,
    runtimeSample,
  }));
})();
"""


def inspect_desktop_preload() -> Dict[str, Any]:
    preload_dir = REPO_ROOT / "desktop" / "preload"
    assert preload_dir.is_dir(), f"Missing required M5 desktop preload directory: {preload_dir}"
    candidates = [
        preload_dir / name
        for name in ("index.ts", "preload.ts", "index.js", "preload.js", "index.cjs", "index.mjs")
        if (preload_dir / name).is_file()
    ]
    if not candidates:
        candidates = sorted(preload_dir.glob("*.ts")) + sorted(preload_dir.glob("*.js"))
    assert candidates, f"No preload entrypoint found in {preload_dir}"
    arg = json.dumps({"repoRoot": str(REPO_ROOT), "preloadFile": str(candidates[0])})
    proc = subprocess.run(
        [NODE_BIN, "-e", _PRELOAD_RUNNER_JS, arg],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20.0,
        check=False,
    )
    assert proc.returncode == 0, f"Desktop preload execution failed: {proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


_TS_CLOSURE_JS = r"""
const fs = require("fs");
const path = require("path");
const { repoRoot, baseDir, entryRel, excludeTypeOnly, skipLibApi } = JSON.parse(process.argv[1]);
const ts = require(path.join(repoRoot, "frontend/node_modules/typescript"));

const root = path.join(repoRoot, baseDir);
const startFile = path.join(root, entryRel);
if (!fs.existsSync(startFile)) {
  console.error("MISSING_ENTRY:" + startFile);
  process.exit(2);
}

const visited = new Set();
const queue = [startFile];
const stringLiterals = new Set();
const numericLiterals = new Set();
const callNames = new Set();
const propertyNames = new Set();
const identifiers = new Set();
const importedPackages = new Set();
const objectProps = {};

function resolveLocal(spec, fromFile) {
  if (skipLibApi && (spec === "@/lib/api" || spec.endsWith("/lib/api"))) return null;
  let base = null;
  if (spec.startsWith("@/")) base = path.join(root, "src", spec.slice(2));
  else if (spec.startsWith(".")) base = path.resolve(path.dirname(fromFile), spec);
  else { importedPackages.add(spec); return null; }
  const bases = [base];
  if (/\.(m|c)?js$/.test(base)) {
    bases.push(base.replace(/\.(m|c)?js$/, ""));
  }
  for (const cand of bases) {
    for (const ext of ["", ".ts", ".tsx", ".mts", ".cts", ".js", ".mjs", "/index.ts", "/index.tsx"]) {
      const p = cand + ext;
      if (fs.existsSync(p) && fs.statSync(p).isFile()) return p;
    }
  }
  return null;
}

while (queue.length) {
  const file = queue.shift();
  if (!file || visited.has(file)) continue;
  visited.add(file);
  const src = fs.readFileSync(file, "utf8");
  const sf = ts.createSourceFile(
    file,
    src,
    ts.ScriptTarget.Latest,
    true,
    file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  );
  function visit(node) {
    if (ts.isImportDeclaration(node) && node.moduleSpecifier && ts.isStringLiteralLike(node.moduleSpecifier)) {
      const isType = Boolean(node.importClause && node.importClause.isTypeOnly);
      if (!excludeTypeOnly || !isType) {
        const next = resolveLocal(node.moduleSpecifier.text, file);
        if (next) queue.push(next);
      }
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier && ts.isStringLiteralLike(node.moduleSpecifier)) {
      const isType = Boolean(node.isTypeOnly);
      if (!excludeTypeOnly || !isType) {
        const next = resolveLocal(node.moduleSpecifier.text, file);
        if (next) queue.push(next);
      }
    } else if (ts.isStringLiteralLike(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      stringLiterals.add(node.text);
    } else if (ts.isTemplateSpan(node)) {
      if (node.parent && ts.isTemplateExpression(node.parent)) {
        stringLiterals.add(node.parent.head.text);
      }
      stringLiterals.add(node.literal.text);
    } else if (ts.isNumericLiteral(node)) {
      numericLiterals.add(Number(node.text));
    } else if (ts.isCallExpression(node)) {
      if (
        node.expression &&
        node.expression.kind === ts.SyntaxKind.ImportKeyword &&
        node.arguments.length > 0 &&
        ts.isStringLiteralLike(node.arguments[0])
      ) {
        const next = resolveLocal(node.arguments[0].text, file);
        if (next) queue.push(next);
      } else if (ts.isIdentifier(node.expression)) {
        callNames.add(node.expression.text);
      } else if (ts.isPropertyAccessExpression(node.expression)) {
        callNames.add(node.expression.name.text);
      }
    } else if (ts.isPropertyAssignment(node) && node.name) {
      const key = node.name.getText(sf).replace(/^['"]|['"]$/g, "");
      propertyNames.add(key);
      const valText = node.initializer.getText(sf).trim();
      if (!objectProps[key]) objectProps[key] = [];
      if (objectProps[key].length < 8) objectProps[key].push(valText);
    } else if (ts.isIdentifier(node)) {
      identifiers.add(node.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(sf);
}

console.log(JSON.stringify({
  files: [...visited].map((f) => path.relative(repoRoot, f)),
  strings: [...stringLiterals],
  numbers: [...numericLiterals],
  calls: [...callNames],
  properties: [...propertyNames],
  identifiers: [...identifiers],
  packages: [...importedPackages],
  objectProps,
}));
"""

_TS_CLOSURE_CACHE: Dict[Tuple[str, str, bool, bool, int], Dict[str, Any]] = {}


def inspect_ts_closure(
    base_dir: str,
    entry_rel: str,
    *,
    exclude_type_only: bool = False,
    skip_lib_api: bool = False,
) -> Dict[str, Any]:
    entry_path = REPO_ROOT / base_dir / entry_rel
    assert entry_path.is_file(), f"Missing required TypeScript entrypoint: {base_dir}/{entry_rel}"
    mtime_ns = entry_path.stat().st_mtime_ns
    cache_key = (base_dir, entry_rel, exclude_type_only, skip_lib_api, mtime_ns)
    if cache_key in _TS_CLOSURE_CACHE:
        return _TS_CLOSURE_CACHE[cache_key]
    arg = json.dumps(
        {
            "repoRoot": str(REPO_ROOT),
            "baseDir": base_dir,
            "entryRel": entry_rel,
            "excludeTypeOnly": exclude_type_only,
            "skipLibApi": skip_lib_api,
        }
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", _TS_CLOSURE_JS, arg],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=25.0,
        check=False,
    )
    assert proc.returncode == 0, f"TypeScript AST closure failed for {base_dir}/{entry_rel}: {proc.stderr}"
    parsed = json.loads(proc.stdout.strip().splitlines()[-1])
    _TS_CLOSURE_CACHE[cache_key] = parsed
    return parsed


def compile_ts_file(ts_file: Path) -> Dict[str, Any]:
    """Validate a standalone TypeScript file via TypeScript 5.9 compiler diagnostics in Node 22."""
    assert ts_file.is_file(), f"Missing TypeScript file to compile: {ts_file}"
    script = r"""
    const fs = require("fs");
    const path = require("path");
    const ts = require(path.join(process.argv[1], "frontend/node_modules/typescript"));
    const target = process.argv[2];
    const src = fs.readFileSync(target, "utf8");
    const res = ts.transpileModule(src, {
      compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, strict: true },
      reportDiagnostics: true,
      fileName: target,
    });
    console.log(JSON.stringify({ diagnostics: (res.diagnostics || []).map(d => d.messageText), outputLength: res.outputText.length }));
    """
    proc = subprocess.run(
        [NODE_BIN, "-e", script, str(REPO_ROOT), str(ts_file)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20.0,
        check=False,
    )
    assert proc.returncode == 0, f"TypeScript transpile check failed: {proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def load_workflow_yaml(rel_path: str) -> Tuple[Dict[str, Any], Any, str]:
    wf_path = REPO_ROOT / rel_path
    assert wf_path.is_file(), f"Missing required GitHub workflow: {rel_path}"
    raw = wf_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert isinstance(data, dict), f"Invalid YAML object in {rel_path}"
    triggers = data.get("on") if "on" in data else data.get(True)
    return data, triggers, raw


def poll_job_until_terminal(
    client: DomainBoundTestClient,
    job_id: str,
    *,
    timeout_s: float = 15.0,
    poll_interval_s: float = 0.05,
) -> Dict[str, Any]:
    """Poll GET /api/jobs/{job_id} until status reaches SUCCEEDED, FAILED, or CANCELLED."""
    deadline = time.monotonic() + timeout_s
    last_body: Dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200, f"GET /api/jobs/{job_id} failed ({resp.status_code}): {resp.text[:300]}"
        last_body = resp.json()
        if str(last_body.get("status") or "").upper() in ("SUCCEEDED", "FAILED", "CANCELLED"):
            return last_body
        time.sleep(poll_interval_s)
    raise AssertionError(f"Job {job_id} did not reach terminal status within {timeout_s}s: {last_body}")


def submit_dataset_import(
    client: DomainBoundTestClient,
    *,
    symbol: str,
    content_bytes: bytes,
    fmt: str = "csv",
    market: str = "US",
    interval: str = "1d",
    quote_currency: str = "USD",
    exchange_timezone: str = "America/New_York",
    adjustment: str = "raw",
) -> httpx.Response:
    """Invoke POST /api/market/datasets/import supporting multipart UploadFile or JSON payload."""
    filename = f"{symbol.lower().replace('.', '_')}.{fmt}"
    mime = "application/octet-stream" if fmt == "parquet" else "text/csv"
    meta = {
        "symbol": symbol,
        "market": market,
        "interval": interval,
        "quote_currency": quote_currency,
        "exchange_timezone": exchange_timezone,
        "adjustment": adjustment,
        "format": fmt,
    }
    resp = client.post(
        "/api/market/datasets/import",
        data=meta,
        files={"file": (filename, content_bytes, mime)},
    )
    untyped_validation_codes = (None, "VALIDATION_ERROR", "REQUEST_VALIDATION_ERROR")
    if resp.status_code == 422 and extract_error_code(resp) in untyped_validation_codes:
        # Fallback if endpoint accepts JSON body rather than multipart form
        import base64

        json_body = dict(meta)
        if fmt == "csv":
            json_body["content"] = content_bytes.decode("utf-8", errors="replace")
            json_body["csv_content"] = json_body["content"]
        else:
            json_body["content_base64"] = base64.b64encode(content_bytes).decode("ascii")
        resp2 = client.post("/api/market/datasets/import", json=json_body)
        if resp2.status_code in (200, 201) or (
            resp2.status_code != 404 and extract_error_code(resp2) not in untyped_validation_codes
        ):
            return resp2
    return resp


_DESKTOP_SKIP_DIRS = frozenset({"node_modules", ".next", "dist", "out", "release", ".git", "__pycache__"})


def read_desktop_sources(subdir: str = "main") -> str:
    """Read and concatenate all source files under desktop/<subdir> (fails honestly if desktop/ not landed)."""
    target_dir = REPO_ROOT / "desktop" / subdir
    assert target_dir.is_dir(), f"Missing required M5 desktop directory: {target_dir}"
    files = sorted(
        p
        for p in target_dir.rglob("*")
        if p.is_file()
        and _DESKTOP_SKIP_DIRS.isdisjoint(p.relative_to(target_dir).parts)
        and p.suffix in (".ts", ".tsx", ".js", ".mjs", ".cjs", ".json")
    )
    assert files, f"No source files found in {target_dir}"
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)


# ---------------------------------------------------------------------------
# Pytest Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def fake_redis_state(monkeypatch: pytest.MonkeyPatch) -> FakeRedisState:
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
def env_and_scheduler_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings

    for var in LLM_ENV_VARS + ("USE_REDIS", "REDIS_URL"):
        monkeypatch.delenv(var, raising=False)
    for k, v in (
        ("USE_REDIS", False),
        ("REDIS_URL", "redis://localhost:6379/0"),
        ("DEEPSEEK_API_KEY", ""),
        ("OPENAI_API_KEY", ""),
        ("ANTHROPIC_API_KEY", ""),
        ("LLM_API_KEY", ""),
        ("LLM_BASE_URL", ""),
        ("LLM_MODEL", ""),
        ("QP_LLM_API_KEY", ""),
        ("DEFAULT_LLM_PROVIDER", "deepseek"),
    ):
        if hasattr(settings, k):
            monkeypatch.setattr(settings, k, v)

    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        monkeypatch.setattr(BackgroundScheduler, "start", lambda self, *a, **k: None)
        monkeypatch.setattr(BackgroundScheduler, "shutdown", lambda self, *a, **k: None)
        monkeypatch.setattr(BackgroundScheduler, "add_job", lambda self, *a, **k: None)
    except ImportError:
        pass


@pytest.fixture(autouse=True)
def provider_harness(monkeypatch: pytest.MonkeyPatch) -> V45ProviderHarness:
    from data_gateway import source_guard as _source_guard
    from data_gateway.access_policy import AccessDecision
    from data_gateway.source_guard import normalize_provider_name

    try:
        from data_gateway.gateway import gateway as _gw

        if hasattr(_gw, "resilience") and hasattr(_gw.resilience, "reset"):
            _gw.resilience.reset()
    except ImportError:
        pass

    harness = V45ProviderHarness()
    harness.register_default_market()

    injected_providers = {
        "alpha_vantage",
        "binance_public",
        "cboe_cdn",
        "federal_reserve",
        "finnhub",
        "fmp",
        "forexfactory_calendar",
        "fred",
        "google_news_rss",
        "nasdaq_api",
        "nasdaq_fundamentals",
        "nyfed",
        "okx_public",
        "polygon",
        "sec_edgar",
        "stooq",
        "tencent",
        "tencent_kline",
        "tencent_rt",
        "tencent_valuation",
        "treasury",
        "yahoo_rss",
        "yahoo_v8",
        "yfinance",
        "yfinance_info",
        "yfinance_news",
    }
    original_evaluate = _source_guard.evaluate_provider_access
    original_provider_allowed = _source_guard.provider_source_allowed
    original_stored_allowed = _source_guard.stored_source_allowed

    def _injected_evaluate(provider_name: str, **kwargs: Any) -> AccessDecision:
        decision = original_evaluate(provider_name, **kwargs)
        provider = normalize_provider_name(provider_name)
        if decision.code == "UNKNOWN_PROVIDER" or provider not in injected_providers:
            return decision
        return AccessDecision(
            True,
            "ALLOWED_TEST_INJECTED_EXTERNAL_FAKE",
            "测试夹具已拦截该提供方的全部外部网络请求，仅返回本地注入数据。",
            decision.source_id,
            decision.capability,
            decision.operation,
            "test",
            decision.source_version,
            decision.data_authorization,
        )

    def _injected_provider_allowed(provider_name: str, **kwargs: Any) -> bool:
        return _injected_evaluate(provider_name, **kwargs).allowed

    def _injected_stored_allowed(source: Optional[str], **kwargs: Any) -> bool:
        parts = [
            part.strip()
            for part in str(source or "").replace("/", "+").replace(",", "+").split("+")
            if part.strip()
        ]
        return bool(parts) and all(
            normalize_provider_name(part) in injected_providers
            for part in parts
        )

    for _module in list(sys.modules.values()):
        try:
            if getattr(_module, "evaluate_provider_access", None) is original_evaluate:
                monkeypatch.setattr(_module, "evaluate_provider_access", _injected_evaluate)
            if getattr(_module, "provider_source_allowed", None) is original_provider_allowed:
                monkeypatch.setattr(_module, "provider_source_allowed", _injected_provider_allowed)
            if getattr(_module, "stored_source_allowed", None) is original_stored_allowed:
                monkeypatch.setattr(_module, "stored_source_allowed", _injected_stored_allowed)
        except (AttributeError, TypeError):
            continue

    orig_httpx_send = httpx.Client.send
    orig_httpx_async_send = httpx.AsyncClient.send

    def _is_inprocess_asgi(client_obj: Any, request: httpx.Request) -> bool:
        if request.url.host in ("testserver",):
            return True
        if harness.allow_loopback_tcp and request.url.host in ("127.0.0.1", "localhost"):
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
        self: requests.Session,
        method: str,
        url: str,
        params: Any = None,
        headers: Any = None,
        data: Any = None,
        json: Any = None,
        **_: Any,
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

    def _is_allowed_loopback(address: Any) -> bool:
        return bool(
            harness.allow_loopback_tcp
            and isinstance(address, tuple)
            and len(address) >= 2
            and address[0] in ("127.0.0.1", "::1", "localhost")
        )

    def _guarded_socket_connect(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_allowed_loopback(address):
            raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")
        return orig_socket_connect(self, address)

    def _guarded_socket_connect_ex(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_allowed_loopback(address):
            raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")
        return orig_socket_connect_ex(self, address)

    def _guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        if not _is_allowed_loopback(address):
            raise RuntimeError(f"OFFLINE_E2E_GUARD: unmocked raw socket connection blocked to {address!r}")
        return socket._orig_create_connection(address, *args, **kwargs)  # type: ignore[attr-defined]

    if not hasattr(socket, "_orig_create_connection"):
        setattr(socket, "_orig_create_connection", socket.create_connection)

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
def domain_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider_harness: V45ProviderHarness
) -> Iterator[RuntimeDomainWorkspace]:
    ws = RuntimeDomainWorkspace(tmp_path=tmp_path, monkeypatch=monkeypatch)
    yield ws
    ws.close()


@pytest.fixture
def local_research_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.local_client


@pytest.fixture
def local_unauth_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.local_unauth_client


@pytest.fixture
def local_evil_origin_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.local_evil_origin_client


@pytest.fixture
def cloud_admin_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.cloud_admin_client


@pytest.fixture
def cloud_public_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.cloud_public_client


@pytest.fixture
def cloud_unauth_client(domain_workspace: RuntimeDomainWorkspace) -> DomainBoundTestClient:
    return domain_workspace.cloud_unauth_client


@pytest.fixture
def v45_helpers() -> types.SimpleNamespace:
    return types.SimpleNamespace(
        BACKEND_DIR=BACKEND_DIR,
        REPO_ROOT=REPO_ROOT,
        NODE_BIN=NODE_BIN,
        NPX_BIN=NPX_BIN,
        SCREENER_UNIVERSE_SYMBOLS=SCREENER_UNIVERSE_SYMBOLS,
        CANONICAL_18_BAR_IDENTITY_FIELDS=CANONICAL_18_BAR_IDENTITY_FIELDS,
        SUBSYSTEMS_V2_KEYS=SUBSYSTEMS_V2_KEYS,
        latest_weekday=latest_weekday,
        generate_trading_dates=generate_trading_dates,
        generate_ohlcv_bars=generate_ohlcv_bars,
        generate_intraday_bars=generate_intraday_bars,
        generate_coinflip_bars=generate_coinflip_bars,
        scale_bars=scale_bars,
        make_strong_yf_info=make_strong_yf_info,
        make_partial_yf_info=make_partial_yf_info,
        make_15_field_experiment_manifest=make_15_field_experiment_manifest,
        clear_runtime_caches=clear_runtime_caches,
        extract_error_code=extract_error_code,
        assert_error_code=assert_error_code,
        assert_valid_model_card=assert_valid_model_card,
        create_domain_workspace=create_domain_workspace,
        reconcile_account_orders=reconcile_account_orders,
        configure_email_env=configure_email_env,
        configure_llm_env=configure_llm_env,
        run_repo_python_script=run_repo_python_script,
        extract_benchmark_metrics=extract_benchmark_metrics,
        invoke_bff_route=invoke_bff_route,
        inspect_desktop_preload=inspect_desktop_preload,
        inspect_ts_closure=inspect_ts_closure,
        compile_ts_file=compile_ts_file,
        load_workflow_yaml=load_workflow_yaml,
        poll_job_until_terminal=poll_job_until_terminal,
        submit_dataset_import=submit_dataset_import,
        read_desktop_sources=read_desktop_sources,
    )
