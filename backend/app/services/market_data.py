"""Unified Data Gateway for QuantPilot AI.

Strictly adheres to PRD V2.1 §3.1.4 & §6:
- Multi-source live fallback chain (Yahoo v8 -> yfinance -> Tencent -> Stooq -> DB cache)
- Records source, UTC timestamp, market timezone, currency, latency, and quality_status
- Incremental OHLCV persistence (avoids redundant full-history fetches)
- NEVER fabricates synthetic or mock prices when data sources fail; raises explicit
  DataUnavailableError instead.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import yfinance as yf

from app.adapters.vibe_trading_adapter import vibe_trading_adapter
from app.cache import TTL_FUNDAMENTALS, TTL_KLINE, TTL_QUOTE, cache
from app.db import db, utc_now_iso
from app.models.schemas import (
    DataProvenance,
    FundamentalSnapshot,
    KlineSeriesResponse,
    OhlcvBar,
    QuoteSnapshot,
)

logger = logging.getLogger(__name__)

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}


class InvalidSymbolError(ValueError):
    """Raised when a ticker symbol fails syntax validation."""


class DataUnavailableError(RuntimeError):
    """Raised when all live providers and local cache cannot serve real data."""

    def __init__(self, symbol: str, tried: List[str], detail: str) -> None:
        self.symbol = symbol
        self.tried = tried
        self.detail = detail
        super().__init__(f"Data unavailable for {symbol} after trying {tried}: {detail}")


_SYMBOL_CLEAN_RE = re.compile(r"^[\^A-Z0-9][A-Z0-9.\-=]{0,15}$")


def resolve_symbol_identity(raw_symbol: str) -> Dict[str, str]:
    """Normalize user ticker into canonical symbol, market, timezone, currency, and provider codes."""
    if not raw_symbol or not isinstance(raw_symbol, str):
        raise InvalidSymbolError("Ticker symbol cannot be empty.")
    s = raw_symbol.strip().upper()
    if not _SYMBOL_CLEAN_RE.match(s):
        raise InvalidSymbolError(f"Invalid ticker format: {raw_symbol!r}")

    # A-share patterns: 600519, 600519.SH, 600519.SS, 000858.SZ, 300750.SZ
    m_cn = re.match(r"^(\d{6})(?:\.(SH|SS|SZ|BJ))?$", s)
    if m_cn:
        digits, suffix = m_cn.group(1), m_cn.group(2)
        if suffix in ("SZ",):
            exch = "SZ"
        elif suffix in ("BJ",):
            exch = "BJ"
        elif suffix in ("SH", "SS"):
            exch = "SH"
        else:
            exch = "SH" if digits.startswith(("5", "6", "9")) else "SZ"
        yahoo_sym = f"{digits}.{'SS' if exch == 'SH' else exch}"
        tencent_sym = f"{exch.lower()}{digits}"
        canonical = f"{digits}.{exch}"
        return {
            "input": s,
            "canonical": canonical,
            "yahoo": yahoo_sym,
            "tencent": tencent_sym,
            "stooq": "",
            "market": "a_share",
            "timezone": "Asia/Shanghai",
            "currency": "CNY",
        }

    # HK equity patterns: 0700.HK, 00700.HK, 9988.HK
    m_hk = re.match(r"^(\d{1,5})\.HK$", s)
    if m_hk:
        num = int(m_hk.group(1))
        yahoo_sym = f"{num:04d}.HK"
        tencent_sym = f"hk{num:05d}"
        return {
            "input": s,
            "canonical": yahoo_sym,
            "yahoo": yahoo_sym,
            "tencent": tencent_sym,
            "stooq": f"{num:04d}.hk",
            "market": "hk_equity",
            "timezone": "Asia/Hong_Kong",
            "currency": "HKD",
        }

    # US / Global Index or Equity (e.g., AAPL, NVDA, BRK-B, SPY, ^VIX, ^GSPC)
    clean_us = s[:-3] if s.endswith(".US") else s
    yahoo_sym = clean_us.replace(".", "-") if not clean_us.startswith("^") else clean_us
    tencent_sym = "" if clean_us.startswith("^") else f"us{clean_us}"
    stooq_sym = "" if clean_us.startswith("^") else f"{clean_us.lower()}.us"
    return {
        "input": s,
        "canonical": clean_us,
        "yahoo": yahoo_sym,
        "tencent": tencent_sym,
        "stooq": stooq_sym,
        "market": "us_equity",
        "timezone": "America/New_York",
        "currency": "USD",
    }


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


class ProviderHealthRegistry:
    """Real-time telemetry of data provider calls, latencies, errors, and fallbacks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats: Dict[str, Dict[str, Any]] = {}

    def record(self, provider: str, ok: bool, latency_ms: int, error: str = "", was_fallback: bool = False) -> None:
        now = utc_now_iso()
        with self._lock:
            entry = self._stats.setdefault(
                provider,
                {
                    "provider": provider,
                    "success_count": 0,
                    "failure_count": 0,
                    "fallback_triggers": 0,
                    "avg_latency_ms": 0.0,
                    "last_status": "idle",
                    "last_error": "",
                    "last_checked_at": now,
                },
            )
            total_prev = entry["success_count"] + entry["failure_count"]
            if ok:
                entry["success_count"] += 1
                entry["last_status"] = "healthy"
            else:
                entry["failure_count"] += 1
                entry["last_status"] = "degraded"
                entry["last_error"] = error[:200]
            if was_fallback:
                entry["fallback_triggers"] += 1
            entry["avg_latency_ms"] = round(
                (entry["avg_latency_ms"] * total_prev + latency_ms) / (total_prev + 1), 1
            )
            entry["last_checked_at"] = now

    def snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._stats.values()]


provider_health = ProviderHealthRegistry()


class UnifiedMarketDataGateway:
    """Unified Data Gateway with retry, incremental DB storage, and multi-source fallback."""

    def _fetch_yahoo_v8_bars(self, yahoo_symbol: str, range_str: str = "2y", interval: str = "1d") -> Tuple[List[OhlcvBar], Dict[str, Any]]:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
        resp = requests.get(
            url,
            params={"interval": interval, "range": range_str, "includeAdjustedClose": "true"},
            headers=HTTP_HEADERS,
            timeout=8,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Yahoo v8 HTTP {resp.status_code}")
        payload = resp.json()
        results = (payload.get("chart") or {}).get("result")
        if not results:
            err = ((payload.get("chart") or {}).get("error") or {}).get("description", "empty result")
            raise RuntimeError(f"Yahoo v8 chart error: {err}")
        res = results[0]
        meta = res.get("meta") or {}
        timestamps = res.get("timestamp") or []
        quote_list = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        opens = quote_list.get("open") or []
        highs = quote_list.get("high") or []
        lows = quote_list.get("low") or []
        closes = quote_list.get("close") or []
        volumes = quote_list.get("volume") or []

        by_date: Dict[str, OhlcvBar] = {}
        for i, ts in enumerate(timestamps):
            o = _safe_float(opens[i] if i < len(opens) else None)
            h = _safe_float(highs[i] if i < len(highs) else None)
            l = _safe_float(lows[i] if i < len(lows) else None)
            c = _safe_float(closes[i] if i < len(closes) else None)
            v = _safe_float(volumes[i] if i < len(volumes) else 0.0) or 0.0
            if None in (o, h, l, c) or c <= 0 or o <= 0 or l <= 0 or h < l:
                continue
            assert o is not None and h is not None and l is not None and c is not None
            h_clean = max(h, o, c)
            l_clean = min(l, o, c)
            day_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
            by_date[day_str] = OhlcvBar(
                date=day_str,
                open=round(o, 4),
                high=round(h_clean, 4),
                low=round(l_clean, 4),
                close=round(c, 4),
                volume=round(max(0.0, v), 2),
            )
        bars = [by_date[d] for d in sorted(by_date)]
        if not bars:
            raise RuntimeError("Yahoo v8 returned 0 valid OHLCV bars")
        return bars, meta

    def _fetch_yfinance_bars(self, yahoo_symbol: str, period: str = "2y") -> List[OhlcvBar]:
        hist = yf.Ticker(yahoo_symbol).history(period=period, interval="1d", auto_adjust=True)
        if hist is None or hist.empty:
            raise RuntimeError("yfinance returned empty DataFrame")
        bars: List[OhlcvBar] = []
        seen = set()
        for idx, row in hist.iterrows():
            day_str = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
            if day_str in seen:
                continue
            o = _safe_float(row.get("Open"))
            h = _safe_float(row.get("High"))
            l = _safe_float(row.get("Low"))
            c = _safe_float(row.get("Close"))
            v = _safe_float(row.get("Volume")) or 0.0
            if None in (o, h, l, c) or c <= 0 or o <= 0 or l <= 0:
                continue
            assert o is not None and h is not None and l is not None and c is not None
            seen.add(day_str)
            bars.append(
                OhlcvBar(
                    date=day_str,
                    open=round(o, 4),
                    high=round(max(h, o, c), 4),
                    low=round(min(l, o, c), 4),
                    close=round(c, 4),
                    volume=round(max(0.0, v), 2),
                )
            )
        bars.sort(key=lambda b: b.date)
        if not bars:
            raise RuntimeError("yfinance produced 0 valid bars")
        return bars

    def _fetch_tencent_bars(self, tencent_symbol: str, market: str, count: int = 520) -> List[OhlcvBar]:
        if not tencent_symbol:
            raise RuntimeError("Symbol not supported on Tencent endpoint")
        candidates = [tencent_symbol]
        if market == "us_equity" and "." not in tencent_symbol:
            candidates = [f"{tencent_symbol}.OQ", f"{tencent_symbol}.N", f"{tencent_symbol}.AM", tencent_symbol]

        last_err = "no data"
        for code in candidates:
            adj = "qfq" if market in ("a_share", "hk_equity") else ""
            param = f"{code},day,,,{count},{adj}"
            resp = requests.get(
                "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                params={"param": param},
                headers=HTTP_HEADERS,
                timeout=8,
            )
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}"
                continue
            data = (resp.json().get("data") or {}).get(code)
            if not isinstance(data, dict):
                continue
            raw_rows = data.get("qfqday") or data.get("day") or []
            bars: List[OhlcvBar] = []
            for r in raw_rows:
                if not isinstance(r, list) or len(r) < 6:
                    continue
                day_str = str(r[0])[:10]
                o = _safe_float(r[1])
                c = _safe_float(r[2])
                h = _safe_float(r[3])
                l = _safe_float(r[4])
                v = _safe_float(r[5]) or 0.0
                if None in (o, h, l, c) or c <= 0 or o <= 0 or l <= 0:
                    continue
                assert o is not None and h is not None and l is not None and c is not None
                bars.append(
                    OhlcvBar(
                        date=day_str,
                        open=round(o, 4),
                        high=round(max(h, o, c), 4),
                        low=round(min(l, o, c), 4),
                        close=round(c, 4),
                        volume=round(max(0.0, v), 2),
                    )
                )
            if bars:
                bars.sort(key=lambda b: b.date)
                return bars
        raise RuntimeError(f"Tencent K-line empty ({last_err})")

    def _fetch_stooq_bars(self, stooq_symbol: str) -> List[OhlcvBar]:
        if not stooq_symbol:
            raise RuntimeError("Stooq symbol unavailable")
        resp = requests.get(
            "https://stooq.com/q/d/l/",
            params={"s": stooq_symbol, "i": "d"},
            headers=HTTP_HEADERS,
            timeout=8,
        )
        if resp.status_code != 200 or "No data" in resp.text:
            raise RuntimeError("Stooq returned no data")
        reader = csv.DictReader(io.StringIO(resp.text))
        bars: List[OhlcvBar] = []
        for row in reader:
            day_str = (row.get("Date") or "")[:10]
            o = _safe_float(row.get("Open"))
            h = _safe_float(row.get("High"))
            l = _safe_float(row.get("Low"))
            c = _safe_float(row.get("Close"))
            v = _safe_float(row.get("Volume")) or 0.0
            if not day_str or None in (o, h, l, c) or c <= 0:
                continue
            assert o is not None and h is not None and l is not None and c is not None
            bars.append(
                OhlcvBar(
                    date=day_str,
                    open=round(o, 4),
                    high=round(max(h, o, c), 4),
                    low=round(min(l, o, c), 4),
                    close=round(c, 4),
                    volume=round(max(0.0, v), 2),
                )
            )
        bars.sort(key=lambda b: b.date)
        if not bars:
            raise RuntimeError("Stooq parsed 0 bars")
        return bars[-600:]

    def _upsert_bars_to_db(
        self,
        canonical_symbol: str,
        bars: List[OhlcvBar],
        source: str,
        market_tz: str,
        currency: str,
        quality_status: str = "ok",
    ) -> int:
        if not bars:
            return 0
        now = utc_now_iso()
        if db.is_postgres:
            sql = """
                INSERT INTO ohlcv_bars
                (symbol, interval, bar_date, open, high, low, close, volume, source, market_tz, currency, quality_status, updated_at)
                VALUES (?, '1D', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol, interval, bar_date) DO UPDATE SET
                    open = EXCLUDED.open,
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    volume = EXCLUDED.volume,
                    source = EXCLUDED.source,
                    updated_at = EXCLUDED.updated_at
            """
        else:
            sql = """
                INSERT INTO ohlcv_bars
                (symbol, interval, bar_date, open, high, low, close, volume, source, market_tz, currency, quality_status, updated_at)
                VALUES (?, '1D', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, interval, bar_date) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    source = excluded.source,
                    updated_at = excluded.updated_at
            """
        params = [
            (
                canonical_symbol,
                b.date,
                b.open,
                b.high,
                b.low,
                b.close,
                b.volume,
                source,
                market_tz,
                currency,
                quality_status,
                now,
            )
            for b in bars
        ]
        db.executemany(sql, params)
        return len(params)

    def _load_bars_from_db(self, canonical_symbol: str) -> Tuple[List[OhlcvBar], Optional[Dict[str, Any]]]:
        rows = db.fetchall(
            """
            SELECT bar_date, open, high, low, close, volume, source, market_tz, currency, quality_status, updated_at
            FROM ohlcv_bars
            WHERE symbol = ? AND interval = '1D'
            ORDER BY bar_date ASC
            """,
            (canonical_symbol,),
        )
        if not rows:
            return [], None
        bars = [
            OhlcvBar(
                date=r["bar_date"],
                open=float(r["open"]),
                high=float(r["high"]),
                low=float(r["low"]),
                close=float(r["close"]),
                volume=float(r["volume"]),
            )
            for r in rows
        ]
        last = rows[-1]
        meta = {
            "source": last["source"],
            "updated_at": last["updated_at"],
            "market_tz": last["market_tz"],
            "currency": last["currency"],
        }
        return bars, meta

    @staticmethod
    def _resample_bars(daily_bars: List[OhlcvBar], interval: str) -> List[OhlcvBar]:
        if interval == "1D" or not daily_bars:
            return daily_bars
        df = pd.DataFrame([b.model_dump() for b in daily_bars])
        df["dt"] = pd.to_datetime(df["date"])
        df = df.set_index("dt").sort_index()
        rule = "W-FRI" if interval == "1W" else "ME"
        agg = (
            df.resample(rule)
            .agg(
                {
                    "date": "last",
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }
            )
            .dropna(subset=["open", "close"])
        )
        return [
            OhlcvBar(
                date=str(row["date"])[:10],
                open=round(float(row["open"]), 4),
                high=round(float(row["high"]), 4),
                low=round(float(row["low"]), 4),
                close=round(float(row["close"]), 4),
                volume=round(float(row["volume"]), 2),
            )
            for _, row in agg.iterrows()
        ]

    def get_daily_bars(
        self,
        raw_symbol: str,
        lookback_years: int = 3,
        incremental_only: bool = False,
        force_refresh: bool = False,
    ) -> Tuple[List[OhlcvBar], DataProvenance]:
        ident = resolve_symbol_identity(raw_symbol)
        canonical = ident["canonical"]
        market = ident["market"]
        cache_key = f"bars:1D:{canonical}:{lookback_years}"

        if not force_refresh and not incremental_only:
            cached = cache.get(cache_key)
            if cached:
                prov = DataProvenance(**cached["provenance"])
                prov.cache_hit = True
                return [OhlcvBar(**b) for b in cached["bars"]], prov

        existing_bars, db_meta = self._load_bars_from_db(canonical)
        has_rich_history = len(existing_bars) >= 240 * max(1, min(lookback_years, 2))
        yahoo_range = "1mo" if (incremental_only or has_rich_history) else f"{max(2, lookback_years)}y"
        tencent_count = 40 if (incremental_only or has_rich_history) else max(500, lookback_years * 260)

        if market == "a_share":
            providers = ["tencent", "yahoo_v8", "yfinance"]
        elif market == "hk_equity":
            providers = ["yahoo_v8", "tencent", "yfinance"]
        else:
            providers = ["yahoo_v8", "yfinance", "tencent", "stooq"]

        tried: List[str] = []
        errors: List[str] = []
        fetched_bars: Optional[List[OhlcvBar]] = None
        winning_source = ""
        total_latency = 0

        for idx, prov_name in enumerate(providers):
            tried.append(prov_name)
            t0 = time.perf_counter()
            try:
                if prov_name == "yahoo_v8":
                    fetched_bars, _ = self._fetch_yahoo_v8_bars(ident["yahoo"], range_str=yahoo_range, interval="1d")
                elif prov_name == "yfinance":
                    fetched_bars = self._fetch_yfinance_bars(ident["yahoo"], period=yahoo_range)
                elif prov_name == "tencent":
                    fetched_bars = self._fetch_tencent_bars(ident["tencent"], market=market, count=tencent_count)
                elif prov_name == "stooq":
                    fetched_bars = self._fetch_stooq_bars(ident["stooq"])
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                total_latency += elapsed_ms
                provider_health.record(prov_name, ok=True, latency_ms=elapsed_ms, was_fallback=(idx > 0))
                winning_source = prov_name
                break
            except Exception as exc:
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                total_latency += elapsed_ms
                err_msg = f"{prov_name}: {exc}"
                errors.append(err_msg)
                provider_health.record(prov_name, ok=False, latency_ms=elapsed_ms, error=str(exc), was_fallback=(idx > 0))

        if fetched_bars:
            self._upsert_bars_to_db(
                canonical_symbol=canonical,
                bars=fetched_bars,
                source=winning_source,
                market_tz=ident["timezone"],
                currency=ident["currency"],
                quality_status="ok",
            )
            merged_bars, _ = self._load_bars_from_db(canonical)
            final_bars = merged_bars if merged_bars else fetched_bars
            prov = DataProvenance(
                source=winning_source,
                fetched_at=utc_now_iso(),
                market_timezone=ident["timezone"],
                currency=ident["currency"],
                quality_status="ok",
                fallback_chain_tried=tried,
                cache_hit=False,
                latency_ms=total_latency,
                notes="Incremental tail sync merged with persisted time-series" if has_rich_history else None,
            )
            cache.set(
                cache_key,
                {"bars": [b.model_dump() for b in final_bars], "provenance": prov.model_dump()},
                ttl_seconds=TTL_KLINE,
            )
            return final_bars, prov

        # All live providers failed -> serve persisted real historical bars ONLY if present, explicitly flagged degraded_cached
        if existing_bars and db_meta:
            tried.append("local_db_cache")
            prov = DataProvenance(
                source=f"{db_meta['source']} (persisted_cache)",
                fetched_at=db_meta["updated_at"],
                market_timezone=ident["timezone"],
                currency=ident["currency"],
                quality_status="degraded_cached",
                fallback_chain_tried=tried,
                cache_hit=True,
                latency_ms=total_latency,
                notes=f"Live providers unreachable ({'; '.join(errors[:2])}); serving last verified DB snapshot.",
            )
            return existing_bars, prov

        raise DataUnavailableError(canonical, tried=tried, detail="; ".join(errors))

    def get_klines(
        self,
        raw_symbol: str,
        interval: str = "1D",
        limit: int = 300,
    ) -> KlineSeriesResponse:
        from app.services.indicators import compute_chart_overlays

        norm_interval = interval.upper()
        if norm_interval not in ("1D", "1W", "1M"):
            raise ValueError(f"Unsupported interval {interval!r}; choose 1D, 1W, or 1M.")
        ident = resolve_symbol_identity(raw_symbol)
        lookback_years = 5 if norm_interval in ("1W", "1M") else 2
        daily_bars, prov = self.get_daily_bars(raw_symbol, lookback_years=lookback_years)
        resampled = self._resample_bars(daily_bars, norm_interval)
        trimmed = resampled[-max(10, min(limit, 1500)):]
        overlays = compute_chart_overlays(trimmed)
        return KlineSeriesResponse(
            symbol=raw_symbol.strip().upper(),
            canonical_symbol=ident["canonical"],
            market=ident["market"],
            interval=norm_interval,  # type: ignore[arg-type]
            bars=trimmed,
            indicators=overlays,
            provenance=prov,
        )

    def get_quote(self, raw_symbol: str) -> QuoteSnapshot:
        ident = resolve_symbol_identity(raw_symbol)
        canonical = ident["canonical"]
        cache_key = f"quote:{canonical}"
        cached = cache.get(cache_key)
        if cached:
            snap = QuoteSnapshot(**cached)
            snap.provenance.cache_hit = True
            return snap

        t0 = time.perf_counter()
        tried: List[str] = []

        # Attempt fast Tencent real-time quote for CN / HK / US equities
        if ident["tencent"]:
            tried.append("tencent_rt")
            try:
                resp = requests.get(
                    f"https://qt.gtimg.cn/q={ident['tencent']}",
                    headers=HTTP_HEADERS,
                    timeout=5,
                )
                if resp.status_code == 200 and "~" in resp.text:
                    parts = resp.text.split("~")
                    if len(parts) > 35:
                        price = _safe_float(parts[3])
                        prev_close = _safe_float(parts[4])
                        open_p = _safe_float(parts[5])
                        vol = _safe_float(parts[6])
                        high_p = _safe_float(parts[33])
                        low_p = _safe_float(parts[34])
                        name = parts[1].strip() or canonical
                        if price and price > 0 and prev_close and prev_close > 0:
                            chg = round(price - prev_close, 4)
                            chg_pct = round((price - prev_close) / prev_close * 100.0, 3)
                            latency = int((time.perf_counter() - t0) * 1000)
                            provider_health.record("tencent_rt", ok=True, latency_ms=latency)
                            snap = QuoteSnapshot(
                                symbol=raw_symbol.strip().upper(),
                                canonical_symbol=canonical,
                                name=name,
                                market=ident["market"],
                                price=price,
                                prev_close=prev_close,
                                change=chg,
                                change_pct=chg_pct,
                                open=open_p,
                                high=high_p,
                                low=low_p,
                                volume=vol,
                                provenance=DataProvenance(
                                    source="tencent_rt",
                                    fetched_at=utc_now_iso(),
                                    market_timezone=ident["timezone"],
                                    currency=ident["currency"],
                                    quality_status="ok",
                                    fallback_chain_tried=tried,
                                    latency_ms=latency,
                                ),
                            )
                            cache.set(cache_key, snap.model_dump(), ttl_seconds=TTL_QUOTE)
                            return snap
            except Exception as exc:
                provider_health.record("tencent_rt", ok=False, latency_ms=int((time.perf_counter() - t0) * 1000), error=str(exc))

        # Fallback to Yahoo v8 / daily bars
        bars, prov = self.get_daily_bars(raw_symbol, lookback_years=1)
        if len(bars) < 1:
            raise DataUnavailableError(canonical, tried=tried + prov.fallback_chain_tried, detail="No bars for quote")
        last = bars[-1]
        prev = bars[-2] if len(bars) >= 2 else bars[-1]
        chg = round(last.close - prev.close, 4)
        chg_pct = round((last.close - prev.close) / prev.close * 100.0, 3) if prev.close > 0 else 0.0
        snap = QuoteSnapshot(
            symbol=raw_symbol.strip().upper(),
            canonical_symbol=canonical,
            name=canonical,
            market=ident["market"],
            price=last.close,
            prev_close=prev.close,
            change=chg,
            change_pct=chg_pct,
            open=last.open,
            high=last.high,
            low=last.low,
            volume=last.volume,
            provenance=prov,
        )
        cache.set(cache_key, snap.model_dump(), ttl_seconds=TTL_QUOTE)
        return snap

    def get_fundamentals(self, raw_symbol: str, force_refresh: bool = False) -> FundamentalSnapshot:
        ident = resolve_symbol_identity(raw_symbol)
        canonical = ident["canonical"]
        cache_key = f"fundamentals:{canonical}"

        if not force_refresh:
            cached = cache.get(cache_key)
            if cached:
                snap = FundamentalSnapshot(**cached)
                snap.provenance.cache_hit = True
                return snap

        tried: List[str] = ["yfinance_fundamentals"]
        t0 = time.perf_counter()
        info: Dict[str, Any] = {}
        yf_ok = False
        try:
            info = yf.Ticker(ident["yahoo"]).info or {}
            yf_ok = bool(info.get("shortName") or info.get("marketCap") or info.get("trailingPE") or info.get("regularMarketPrice"))
            latency = int((time.perf_counter() - t0) * 1000)
            provider_health.record("yfinance_fundamentals", ok=yf_ok, latency_ms=latency, error="" if yf_ok else "sparse info")
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            provider_health.record("yfinance_fundamentals", ok=False, latency_ms=latency, error=str(exc))

        # Supplement / fallback with Tencent quote valuation fields for CN/HK/US if needed
        tc_fields: Dict[str, Any] = {}
        if not yf_ok and ident["tencent"]:
            tried.append("tencent_valuation")
            try:
                r = requests.get(f"https://qt.gtimg.cn/q={ident['tencent']}", headers=HTTP_HEADERS, timeout=5)
                if r.status_code == 200 and "~" in r.text:
                    p = r.text.split("~")
                    if len(p) > 46:
                        tc_fields["name"] = p[1].strip()
                        tc_fields["pe_ttm"] = _safe_float(p[39])
                        tc_fields["market_cap"] = (_safe_float(p[45]) or 0.0) * 1e8 if _safe_float(p[45]) else None
                        tc_fields["pb"] = _safe_float(p[46])
            except Exception:
                pass

        if not yf_ok and not tc_fields:
            db_row = db.fetchone("SELECT payload_json, fetched_at FROM fundamentals_snapshots WHERE symbol = ?", (canonical,))
            if db_row:
                saved = json.loads(db_row["payload_json"])
                snap = FundamentalSnapshot(**saved)
                snap.provenance.quality_status = "degraded_cached"
                snap.provenance.cache_hit = True
                return snap
            raise DataUnavailableError(canonical, tried=tried, detail="Fundamental data unavailable from live providers.")

        fcf = _safe_float(info.get("freeCashflow"))
        tot_rev = _safe_float(info.get("totalRevenue"))
        fcf_to_rev = round(fcf / tot_rev, 4) if (fcf is not None and tot_rev and tot_rev > 0) else None

        pe_ttm = _safe_float(info.get("trailingPE")) or tc_fields.get("pe_ttm")
        rev_growth = _safe_float(info.get("revenueGrowth"))
        earn_growth = _safe_float(info.get("earningsGrowth"))
        peg = _safe_float(info.get("pegRatio"))
        if peg is None and pe_ttm and pe_ttm > 0:
            g_pct = (earn_growth or rev_growth or 0.0) * 100.0
            if g_pct > 1.0:
                peg = round(pe_ttm / g_pct, 3)

        # Estimate days to next earnings if earningsTimestamp exists
        next_earnings_days: Optional[int] = None
        ets = info.get("earningsTimestamp") or info.get("earningsTimestampStart")
        if isinstance(ets, (int, float)) and ets > 0:
            diff_days = int((ets - time.time()) / 86400)
            if -5 <= diff_days <= 180:
                next_earnings_days = diff_days

        has_core_financials = any(
            x is not None
            for x in (
                pe_ttm,
                _safe_float(info.get("returnOnEquity")),
                _safe_float(info.get("grossMargins")),
                rev_growth,
            )
        )
        q_status = "ok" if has_core_financials else "partial"

        snap = FundamentalSnapshot(
            symbol=raw_symbol.strip().upper(),
            canonical_symbol=canonical,
            name=str(info.get("shortName") or info.get("longName") or tc_fields.get("name") or canonical),
            market=ident["market"],
            sector=info.get("sector"),
            industry=info.get("industry"),
            market_cap=_safe_float(info.get("marketCap")) or tc_fields.get("market_cap"),
            pe_ttm=pe_ttm,
            forward_pe=_safe_float(info.get("forwardPE")),
            pb=_safe_float(info.get("priceToBook")) or tc_fields.get("pb"),
            ps_ttm=_safe_float(info.get("priceToSalesTrailing12Months")),
            ev_ebitda=_safe_float(info.get("enterpriseToEbitda")),
            peg_ratio=peg,
            roe=_safe_float(info.get("returnOnEquity")),
            gross_margin=_safe_float(info.get("grossMargins")),
            operating_margin=_safe_float(info.get("operatingMargins")),
            revenue_growth_yoy=rev_growth,
            earnings_growth_yoy=earn_growth,
            debt_to_equity=_safe_float(info.get("debtToEquity")),
            current_ratio=_safe_float(info.get("currentRatio")),
            free_cash_flow=fcf,
            total_revenue=tot_rev,
            fcf_to_revenue=fcf_to_rev,
            dividend_yield=_safe_float(info.get("dividendYield")),
            beta=_safe_float(info.get("beta")),
            next_earnings_days=next_earnings_days,
            provenance=DataProvenance(
                source="yfinance" if yf_ok else "tencent_valuation",
                fetched_at=utc_now_iso(),
                market_timezone=ident["timezone"],
                currency=str(info.get("financialCurrency") or info.get("currency") or ident["currency"]),
                quality_status=q_status,  # type: ignore[arg-type]
                fallback_chain_tried=tried,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            ),
        )

        payload_str = json.dumps(snap.model_dump(), ensure_ascii=False)
        now = utc_now_iso()
        if db.is_postgres:
            sql = """
                INSERT INTO fundamentals_snapshots (symbol, payload_json, source, market_tz, quality_status, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol) DO UPDATE SET
                    payload_json = EXCLUDED.payload_json,
                    source = EXCLUDED.source,
                    quality_status = EXCLUDED.quality_status,
                    fetched_at = EXCLUDED.fetched_at
            """
        else:
            sql = """
                INSERT INTO fundamentals_snapshots (symbol, payload_json, source, market_tz, quality_status, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    source = excluded.source,
                    quality_status = excluded.quality_status,
                    fetched_at = excluded.fetched_at
            """
        db.execute(sql, (canonical, payload_str, snap.provenance.source, ident["timezone"], q_status, now))
        cache.set(cache_key, snap.model_dump(), ttl_seconds=TTL_FUNDAMENTALS)
        return snap

    def gateway_health(self) -> Dict[str, Any]:
        return {
            "providers": provider_health.snapshot(),
            "fallback_chains": vibe_trading_adapter.status()["fallback_chains"],
            "cache": cache.stats(),
            "database": db.diagnostics(),
        }


market_gateway = UnifiedMarketDataGateway()
