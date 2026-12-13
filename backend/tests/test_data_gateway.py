import pytest
from data_gateway.quality import assess_data_quality, QualityStatus
from data_gateway.gateway import gateway

def test_assess_data_quality_valid():
    from datetime import datetime, timedelta, timezone

    sample = {
        "price": 150.25,
        "updated_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    }
    status = assess_data_quality(sample)
    assert status in [QualityStatus.REALTIME, QualityStatus.DELAYED, QualityStatus.EOD]

def test_assess_data_quality_invalid_price():
    sample = {
        "price": -10.0
    }
    status = assess_data_quality(sample)
    assert status == QualityStatus.UNAVAILABLE

def test_market_overview_structure(monkeypatch):
    def fake_quote(symbol, force_refresh=False):
        return {
            "symbol": symbol,
            "price": 18.5 if symbol == "^VIX" else 500.0,
            "change_percent": 0.5,
            "quality_status": QualityStatus.DELAYED,
            "updated_at": "2026-11-18T10:00:00Z",
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    overview = gateway.get_market_overview()
    assert "indices" in overview
    assert overview["market_regime"] == "NORMAL"
    assert overview["vix_level"] == 18.5
    assert overview["vix_available"] is True


def test_market_overview_missing_vix_returns_none(monkeypatch):
    def fake_quote(symbol, force_refresh=False):
        if symbol == "^VIX":
            return {
                "symbol": "^VIX",
                "price": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
            }
        return {
            "symbol": symbol,
            "price": 500.0,
            "change_percent": 0.2,
            "quality_status": QualityStatus.DELAYED,
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    overview = gateway.get_market_overview()
    assert overview["vix_available"] is False
    assert overview["vix_level"] is None
    assert overview["market_regime"] is None


def test_market_overview_real_vix_regimes(monkeypatch):
    for vix_val, expected in [(28.5, "HIGH_VOLATILITY"), (12.5, "COMPLACENT"), (19.0, "NORMAL")]:
        monkeypatch.setattr(
            gateway,
            "get_quote",
            lambda sym, force_refresh=False, _v=vix_val: {
                "symbol": sym,
                "price": _v if sym == "^VIX" else 400.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.REALTIME,
            },
        )
        overview = gateway.get_market_overview()
        assert overview["vix_available"] is True
        assert overview["vix_level"] == vix_val
        assert overview["market_regime"] == expected


# ======================================================================
# Milestone M2 Comprehensive Offline-Mocked Test Suite (F3–F8, MD-1..MD-10)
# ======================================================================

import concurrent.futures
import fnmatch
import math
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, inspect, text

from data_gateway import cache as cache_mod
from data_gateway import providers as providers_mod
from data_gateway.cache import (
    DualModeCache,
    TTL_FUNDAMENTALS,
    TTL_KLINE,
    TTL_QUOTE,
    TTL_SCORES,
)
from data_gateway.gateway import FUNDAMENTAL_22_FIELDS, MarketDataGateway
from data_gateway.providers import BarFetchResult
from data_gateway.symbols import (
    InvalidSymbolError,
    default_exchange_for,
    resolve_symbol_identity,
)
from database import SessionLocal, _ADDED_COLUMNS, _migrate_columns, ensure_market_tables
from models.market import (
    DataSourceHealth,
    FundamentalSnapshotRecord,
    HistoricalBar,
    StockQuote,
)


class FakeRedis:
    """Offline controllable Redis test double."""

    def __init__(self, fail_ping: bool = False, fail_ops: bool = False) -> None:
        self.store: dict[str, str] = {}
        self.fail_ping = fail_ping
        self.fail_ops = fail_ops
        self.ping_count = 0
        self.get_count = 0
        self.set_count = 0
        self.delete_count = 0

    def ping(self) -> bool:
        self.ping_count += 1
        if self.fail_ping:
            raise ConnectionError("redis://:supersecret@fakehost:6379/0 refused")
        return True

    def get(self, key: str):
        self.get_count += 1
        if self.fail_ops:
            raise ConnectionError("redis read failure")
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: str) -> bool:
        self.set_count += 1
        if self.fail_ops:
            raise ConnectionError("redis write failure")
        self.store[key] = value
        return True

    def scan_iter(self, match: str = "*"):
        if self.fail_ops:
            raise ConnectionError("redis scan failure")
        for k in list(self.store.keys()):
            if fnmatch.fnmatch(k, match):
                yield k

    def delete(self, *keys: str) -> int:
        self.delete_count += 1
        if self.fail_ops:
            raise ConnectionError("redis delete failure")
        removed = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                removed += 1
        return removed


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data=None, text: str = "", content: bytes = b""):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.content = content

    def json(self):
        if isinstance(self._json, Exception):
            raise self._json
        return self._json


def _make_daily_bars(start: date, count: int, base_price: float = 100.0) -> list[dict]:
    """Generate clean ascending weekday OHLCV bars."""
    bars = []
    cur = start
    idx = 0
    while len(bars) < count:
        if cur.weekday() < 5:
            c = round(base_price + idx * 0.25, 4)
            o = round(c - 0.5, 4)
            h = round(c + 1.0, 4)
            l = round(max(0.5, o - 1.0), 4)
            bars.append(
                {
                    "date": cur.isoformat(),
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "volume": float(1_000_000 + idx * 1000),
                }
            )
            idx += 1
        cur += timedelta(days=1)
    return bars


def _cleanup_symbols(*canonical_symbols: str) -> None:
    ensure_market_tables()
    db = SessionLocal()
    try:
        for sym in canonical_symbols:
            db.query(StockQuote).filter_by(symbol=sym).delete(synchronize_session=False)
            db.query(HistoricalBar).filter_by(symbol=sym).delete(synchronize_session=False)
            db.query(FundamentalSnapshotRecord).filter_by(symbol=sym).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _cleanup_health(*source_names: str) -> None:
    ensure_market_tables()
    db = SessionLocal()
    try:
        for name in source_names:
            db.query(DataSourceHealth).filter_by(source_name=name).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _restore_data_source_health():
    """Keep quantpilot.db free of synthetic test error counts after mocked-failure tests."""
    ensure_market_tables()
    db = SessionLocal()
    try:
        before = [
            {
                "source_name": r.source_name,
                "status": r.status,
                "latency_ms": r.latency_ms,
                "success_rate": r.success_rate,
                "error_count": r.error_count,
                "last_sync_at": r.last_sync_at,
                "details": r.details,
            }
            for r in db.query(DataSourceHealth).all()
        ]
    finally:
        db.close()

    yield

    db_restore = SessionLocal()
    try:
        db_restore.query(DataSourceHealth).delete(synchronize_session=False)
        for item in before:
            db_restore.add(DataSourceHealth(**item))
        db_restore.commit()
    finally:
        db_restore.close()


# ---- F3: Cross-Market Symbol Normalization & MD-7 BSE Fix ----


def test_resolve_symbol_us_hk_cn_and_indices():
    nvda = resolve_symbol_identity(" nvda ")
    assert nvda == {
        "input": "NVDA",
        "canonical": "NVDA",
        "yahoo": "NVDA",
        "tencent": "usNVDA",
        "stooq": "nvda.us",
        "market": "us_equity",
        "timezone": "America/New_York",
        "currency": "USD",
    }
    assert default_exchange_for(nvda) == "US"

    aapl = resolve_symbol_identity("aapl.us")
    assert aapl["canonical"] == "AAPL"
    assert aapl["yahoo"] == "AAPL"
    assert aapl["tencent"] == "usAAPL"
    assert aapl["stooq"] == "aapl.us"

    brk = resolve_symbol_identity("BRK.B")
    assert brk["canonical"] == "BRK.B"
    assert brk["yahoo"] == "BRK-B"
    assert brk["tencent"] == "usBRK.B"
    assert brk["stooq"] == "brk-b.us"

    vix = resolve_symbol_identity("^vix")
    assert vix == {
        "input": "^VIX",
        "canonical": "^VIX",
        "yahoo": "^VIX",
        "tencent": "",
        "stooq": "",
        "market": "us_equity",
        "timezone": "America/New_York",
        "currency": "USD",
    }

    for hk_raw in ("700.HK", "0700.HK", "00700.hk"):
        hk = resolve_symbol_identity(hk_raw)
        assert hk["canonical"] == "0700.HK"
        assert hk["yahoo"] == "0700.HK"
        assert hk["tencent"] == "hk00700"
        assert hk["stooq"] == "0700.hk"
        assert hk["market"] == "hk_equity"
        assert hk["timezone"] == "Asia/Hong_Kong"
        assert hk["currency"] == "HKD"
        assert default_exchange_for(hk) == "HKEX"

    for sh_raw in ("600519", "600519.SH", "600519.SS"):
        sh = resolve_symbol_identity(sh_raw)
        assert sh["canonical"] == "600519.SH"
        assert sh["yahoo"] == "600519.SS"
        assert sh["tencent"] == "sh600519"
        assert sh["stooq"] == ""
        assert sh["market"] == "a_share"
        assert sh["timezone"] == "Asia/Shanghai"
        assert sh["currency"] == "CNY"
        assert default_exchange_for(sh) == "SSE"

    for sz_raw in ("000858", "000858.SZ"):
        sz = resolve_symbol_identity(sz_raw)
        assert sz["canonical"] == "000858.SZ"
        assert sz["yahoo"] == "000858.SZ"
        assert sz["tencent"] == "sz000858"
        assert default_exchange_for(sz) == "SZSE"


def test_resolve_symbol_bse_md7():
    for code in ("920001", "830799", "870299", "800001", "430047"):
        ident = resolve_symbol_identity(code)
        assert ident["canonical"] == f"{code}.BJ"
        assert ident["yahoo"] == f"{code}.BJ"
        assert ident["tencent"] == f"bj{code}"
        assert ident["market"] == "a_share"
        assert ident["timezone"] == "Asia/Shanghai"
        assert ident["currency"] == "CNY"
        assert default_exchange_for(ident) == "BSE"

    explicit_bj = resolve_symbol_identity("430047.bj")
    assert explicit_bj["canonical"] == "430047.BJ"
    assert explicit_bj["tencent"] == "bj430047"

    # Ensure 900xxx SSE B-shares still route to SH (not caught by 92 prefix).
    sse_b = resolve_symbol_identity("900901")
    assert sse_b["canonical"] == "900901.SH"


@pytest.mark.parametrize(
    "bad_sym",
    [
        None,
        12345,
        "",
        "   ",
        "AAPL\n",
        "AAPL\r\n",
        "AAPL\t",
        "AAPL\x00",
        "AAPL;DROP",
        "NVDA; DROP TABLE",
        "../etc/passwd",
        "$NVDA",
        "BAD$$SYM",
        "^",
        "^123",
        "^VIX.US",
        "0.HK",
        "0000.HK",
        "00000.HK",
        "123456.HK",
        "AAPL.HK",
        ".HK",
        "60051.SH",
        "6005199.SH",
        "AAPL.SH",
        "12345",
        "1234567",
        "700",
        "0",
        "AAPL.",
        "A..B",
        "A--B",
        "A" * 17,
        ".US",
        "123456.US",
        "123ABC",
        "A.B.C",
    ],
)
def test_resolve_symbol_invalid_raises(bad_sym):
    with pytest.raises(InvalidSymbolError):
        resolve_symbol_identity(bad_sym)  # type: ignore[arg-type]


# ---- F4: Multi-Source Fallback Chains, MD-1, MD-3, MD-4, MD-5, H1/H2/INV-01 ----


def test_fallback_chain_order_by_market(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    test_syms = ("ZZUSX", "9991.HK", "600991.SH", "^ZZIX")
    _cleanup_symbols(*test_syms)
    try:
        for raw_sym, expected_order in [
            # ADR-05: stooq automated CSV fetching is permanently retired (live JS anti-bot gate)
            ("ZZUSX", ["yahoo_v8", "yfinance", "cboe_cdn", "nasdaq_api", "tencent"]),
            ("9991.HK", ["yahoo_v8", "tencent", "yfinance"]),
            ("600991.SH", ["tencent", "yahoo_v8", "yfinance"]),
            ("^ZZIX", ["yahoo_v8", "yfinance"]),  # skips unsupported cboe/nasdaq/tencent/stooq
        ]:
            calls = []

            def _fail(name):
                def _inner(*args, **kwargs):
                    calls.append(name)
                    raise RuntimeError(f"{name} offline")

                return _inner

            monkeypatch.setattr(gw, "_fetch_yahoo_v8_bars", _fail("yahoo_v8"))
            monkeypatch.setattr(gw, "_fetch_yfinance_bars", _fail("yfinance"))
            monkeypatch.setattr(gw, "_fetch_cboe_bars", _fail("cboe_cdn"))
            monkeypatch.setattr(gw, "_fetch_nasdaq_bars", _fail("nasdaq_api"))
            monkeypatch.setattr(gw, "_fetch_tencent_bars", _fail("tencent"))
            monkeypatch.setattr(gw, "_fetch_stooq_bars", _fail("stooq"))

            bars, prov = gw.get_bars_with_provenance(raw_sym, period="1mo")
            assert bars == []
            assert calls == expected_order
            assert prov["fallback_chain_tried"] == expected_order
            assert prov["quality_status"] == QualityStatus.UNAVAILABLE
    finally:
        _cleanup_symbols(*test_syms)


def test_yahoo_v8_adjclose_consistency_md1(monkeypatch):
    ident = resolve_symbol_identity("NVDA")
    # 2:1 split scenario: raw close=200.0, adjclose=100.0 -> ratio=0.5 applied to O/H/L/C
    ts = int(datetime(2026, 3, 10, 14, 30, tzinfo=timezone.utc).timestamp())
    payload_adj = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "NVDA"},
                    "timestamp": [ts],
                    "indicators": {
                        "quote": [
                            {
                                "open": [196.0],
                                "high": [204.0],
                                "low": [194.0],
                                "close": [200.0],
                                "volume": [123456],
                            }
                        ],
                        "adjclose": [{"adjclose": [100.0]}],
                    },
                }
            ]
        }
    }
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(200, json_data=payload_adj),
    )
    res = providers_mod.fetch_yahoo_v8_bars(ident, range_str="5d")
    assert res.adjustment_mode == "adjusted"
    assert len(res.bars) == 1
    b = res.bars[0]
    assert (b["open"], b["high"], b["low"], b["close"]) == (98.0, 102.0, 97.0, 100.0)

    # Index without adjclose -> unadjusted mode using raw OHLC cleanly
    vix_ident = resolve_symbol_identity("^VIX")
    payload_unadj = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "^VIX"},
                    "timestamp": [ts],
                    "indicators": {
                        "quote": [
                            {
                                "open": [18.0],
                                "high": [19.5],
                                "low": [17.5],
                                "close": [18.8],
                                "volume": [0],
                            }
                        ],
                    },
                }
            ]
        }
    }
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(200, json_data=payload_unadj),
    )
    res_vix = providers_mod.fetch_yahoo_v8_bars(vix_ident, range_str="5d")
    assert res_vix.adjustment_mode == "unadjusted"
    assert res_vix.bars[0]["close"] == 18.8


def test_yahoo_v8_and_yfinance_timezone_dates_md3(monkeypatch):
    # 2026-03-09 16:00:00 UTC == 2026-03-10 00:00:00 Asia/Shanghai
    cn_ts = int(datetime(2026, 3, 9, 16, 0, tzinfo=timezone.utc).timestamp())
    cn_ident = resolve_symbol_identity("600519.SH")
    payload_cn = {
        "chart": {
            "result": [
                {
                    "timestamp": [cn_ts],
                    "indicators": {
                        "quote": [{"open": [1500], "high": [1520], "low": [1490], "close": [1510], "volume": [1000]}],
                        "adjclose": [{"adjclose": [1510]}],
                    },
                }
            ]
        }
    }
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, json_data=payload_cn),
    )
    res_cn = providers_mod.fetch_yahoo_v8_bars(cn_ident, range_str="5d")
    assert res_cn.bars[0]["date"] == "2026-03-10"

    # 2026-03-11 00:00:00 UTC == 2026-03-10 20:00:00 America/New_York
    us_ts = int(datetime(2026, 3, 11, 0, 0, tzinfo=timezone.utc).timestamp())
    us_ident = resolve_symbol_identity("NVDA")
    payload_us = {
        "chart": {
            "result": [
                {
                    "timestamp": [us_ts],
                    "indicators": {
                        "quote": [{"open": [120], "high": [125], "low": [119], "close": [124], "volume": [5000]}],
                        "adjclose": [{"adjclose": [124]}],
                    },
                }
            ]
        }
    }
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, json_data=payload_us),
    )
    res_us = providers_mod.fetch_yahoo_v8_bars(us_ident, range_str="5d")
    assert res_us.bars[0]["date"] == "2026-03-10"

    # tz-aware yfinance index converts to market timezone
    idx = pd.DatetimeIndex([pd.Timestamp("2026-03-11 00:30:00+00:00")])
    df = pd.DataFrame(
        {"Open": [120.0], "High": [125.0], "Low": [119.0], "Close": [124.0], "Volume": [5000.0]},
        index=idx,
    )

    class _FakeTicker:
        def history(self, **kwargs):
            return df

    monkeypatch.setattr(providers_mod.yf, "Ticker", lambda sym: _FakeTicker())
    res_yf = providers_mod.fetch_yfinance_bars(us_ident, period="5d")
    assert res_yf.bars[0]["date"] == "2026-03-10"


def test_tencent_gbk_us_suffix_cn_lot_and_fallback_md4(monkeypatch):
    def _build_qt_parts(name: str, price: str, prev: str, vol: str, pe: str = "22.5", mcap: str = "20000", pb: str = "6.0") -> bytes:
        parts = ["0"] * 50
        parts[1] = name
        parts[3] = price
        parts[4] = prev
        parts[5] = prev
        parts[6] = vol
        parts[30] = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d%H%M%S")
        parts[33] = price
        parts[34] = prev
        parts[39] = pe
        parts[45] = mcap
        parts[46] = pb
        line = 'v_code="' + "~".join(parts) + '";'
        return line.encode("gbk")

    # (a) GBK Chinese name + A-share 100-share lot -> shares conversion
    cn_ident = resolve_symbol_identity("600519.SH")
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, content=_build_qt_parts("贵州茅台", "1520.0", "1500.0", "1234")),
    )
    cn_q = providers_mod.fetch_tencent_rt_quote(cn_ident)
    assert cn_q["name"] == "贵州茅台"
    assert cn_q["volume"] == 123400.0  # 1234 lots * 100 shares

    # HK & US do NOT multiply volume by 100
    hk_ident = resolve_symbol_identity("0700.HK")
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, content=_build_qt_parts("腾讯控股", "400.0", "395.0", "5000")),
    )
    hk_q = providers_mod.fetch_tencent_rt_quote(hk_ident)
    assert hk_q["name"] == "腾讯控股"
    assert hk_q["volume"] == 5000.0

    # (b) US suffix probing including dotted ticker BRK.B
    seen_urls = []

    def _fake_us_get(url, **kwargs):
        seen_urls.append(url)
        if url.endswith("usBRK.B.N"):
            return _FakeResponse(200, content=_build_qt_parts("Berkshire", "460.0", "455.0", "8800"))
        return _FakeResponse(200, content=b'v_empty="";')

    monkeypatch.setattr(providers_mod.requests, "get", _fake_us_get)
    brk_ident = resolve_symbol_identity("BRK.B")
    brk_q = providers_mod.fetch_tencent_rt_quote(brk_ident)
    assert brk_q["price"] == 460.0
    assert brk_q["volume"] == 8800.0
    assert seen_urls[0].endswith("usBRK.B.OQ")
    assert seen_urls[1].endswith("usBRK.B.N")

    # (c) A-share K-line volume lot conversion + qfq adjustment mode
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(
            200,
            json_data={
                "data": {
                    "sh600519": {
                        "qfqday": [["2026-11-23", "1500", "1520", "1530", "1495", "250"]]
                    }
                }
            },
        ),
    )
    cn_bars = providers_mod.fetch_tencent_bars(cn_ident, count=10)
    assert cn_bars.adjustment_mode == "qfq"
    assert cn_bars.bars[0]["volume"] == 25000.0

    # (d) HTTP 200 empty/malformed payload raises RuntimeError -> gateway logs DEGRADED,
    #     keeps tencent_rt in fallback_chain_tried, and bar fallback yields honest EOD status.
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    test_sym = "600992.SH"
    _cleanup_symbols(test_sym)
    try:
        monkeypatch.setattr(
            providers_mod.requests,
            "get",
            lambda *a, **kw: _FakeResponse(200, content=b'v_sh600992="";'),
        )
        monkeypatch.setattr(gw, "_fetch_yahoo_v8_quote", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        monkeypatch.setattr(gw, "_fetch_yfinance_quote", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        today_cn = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        recent_bars = _make_daily_bars(today_cn - timedelta(days=5), 3, base_price=1500.0)
        monkeypatch.setattr(
            gw,
            "_fetch_tencent_bars",
            lambda ident, count=520: BarFetchResult(bars=recent_bars, source="tencent", adjustment_mode="qfq"),
        )
        q = gw.get_quote(test_sym)
        assert "tencent_rt" in q["fallback_chain_tried"]
        assert "tencent" in q["fallback_chain_tried"]
        assert q["source"] == "tencent"
        assert q["quality_status"] in (QualityStatus.EOD, QualityStatus.STALE)
        assert q["quality_status"] != QualityStatus.REALTIME

        db = SessionLocal()
        try:
            rec = db.query(DataSourceHealth).filter_by(source_name="tencent_rt").first()
            assert rec is not None
            assert rec.status == "DEGRADED"
            assert rec.error_count >= 1
        finally:
            db.close()
    finally:
        _cleanup_symbols(test_sym)


def test_stooq_ohlc_validation_md5(monkeypatch):
    csv_body = "\n".join(
        [
            "Date,Open,High,Low,Close,Volume",
            "2026-11-18,100.0,105.0,99.0,104.0,10000",     # valid
            "2026-11-19,-1.0,105.0,99.0,104.0,10000",      # open <= 0 -> drop
            "2026-11-20,100.0,95.0,99.0,98.0,10000",       # high < low -> drop
            "2026-11-21,100.0,105.0,0.0,104.0,10000",      # low <= 0 -> drop
            "2026-11-22,NaN,105.0,99.0,104.0,10000",       # NaN -> drop
            "2026-02-30,100.0,105.0,99.0,104.0,10000",     # impossible date -> drop
            "2026-11-23,102.0,101.0,100.0,103.0,-50",      # impossible high + negative vol -> reject
        ]
    )
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(200, text=csv_body),
    )
    res = providers_mod.fetch_stooq_bars(resolve_symbol_identity("NVDA"))
    assert res.source == "stooq"
    assert res.adjustment_mode == "adjusted"
    assert [b["date"] for b in res.bars] == ["2026-11-18"]
    assert res.bars[0]["high"] == 105.0
    assert res.bars[0]["low"] == 99.0
    assert res.bars[0]["volume"] == 10000.0


def test_quote_contract_h1_h2_stale_and_unavailable_inv01(monkeypatch):
    from data_gateway.quality import assess_data_quality

    assert assess_data_quality({"price": True}) == QualityStatus.UNAVAILABLE

    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    test_sym = "ZZQTE"
    _cleanup_symbols(test_sym)
    try:
        # 1) All providers fail on cold DB -> explicit UNAVAILABLE (never cached, never persisted)
        for attr in (
            "_fetch_yahoo_v8_quote",
            "_fetch_yfinance_quote",
            "_fetch_cboe_quote",
            "_fetch_nasdaq_quote",
            "_fetch_tencent_rt_quote",
        ):
            monkeypatch.setattr(gw, attr, lambda ident: (_ for _ in ()).throw(RuntimeError("offline")))
        for attr in (
            "_fetch_yahoo_v8_bars",
            "_fetch_yfinance_bars",
            "_fetch_cboe_bars",
            "_fetch_nasdaq_bars",
            "_fetch_tencent_bars",
            "_fetch_stooq_bars",
        ):
            monkeypatch.setattr(gw, attr, lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))

        unavail = gw.get_quote(test_sym)
        assert unavail["quality_status"] == QualityStatus.UNAVAILABLE
        assert unavail["price"] == 0.0
        assert unavail["source"] == "none"
        assert "error" in unavail
        assert gw.cache.get(f"quote:{test_sym}") is None

        # 2) Live success preserves ALL H1 active keys + additive keys
        now_iso = datetime.now(timezone.utc).isoformat()
        monkeypatch.setattr(
            gw,
            "_fetch_yahoo_v8_quote",
            lambda ident: {
                "symbol": ident["input"],
                "name": "Test Equity Inc.",
                "exchange": "NMS",
                "currency": "USD",
                "price": 123.45,
                "change": 2.45,
                "change_percent": 2.02,
                "open": 121.0,
                "high": 124.0,
                "low": 120.5,
                "previous_close": 121.0,
                "volume": 500000.0,
                "market_cap": 1e11,
                "pe_ratio": 25.0,
                "pb_ratio": 4.2,
                "dividend_yield": 0.01,
                "fifty_two_week_high": 150.0,
                "fifty_two_week_low": 90.0,
                "source": "yahoo_v8",
                "quality_status": QualityStatus.REALTIME,
                "updated_at": now_iso,
            },
        )
        live = gw.get_quote(test_sym)
        required_keys = {
            "symbol", "canonical_symbol", "name", "exchange", "currency",
            "market", "market_timezone", "price", "change", "change_percent",
            "open", "high", "low", "previous_close", "volume",
            "market_cap", "pe_ratio", "pb_ratio", "dividend_yield",
            "fifty_two_week_high", "fifty_two_week_low",
            "source", "quality_status", "updated_at",
            "fallback_chain_tried", "cache_hit", "latency_ms",
        }
        assert required_keys.issubset(live.keys())
        assert live["quality_status"] == QualityStatus.REALTIME
        assert live["cache_hit"] is False

        # Second call hits DualModeCache
        cached = gw.get_quote(test_sym)
        assert cached["cache_hit"] is True
        assert cached["price"] == 123.45

        # 3) Live outage falls back to persisted StockQuote with STALE status
        gw.cache.clear_memory()
        monkeypatch.setattr(
            gw, "_fetch_yahoo_v8_quote", lambda ident: (_ for _ in ()).throw(RuntimeError("down"))
        )
        stale = gw.get_quote(test_sym)
        assert stale["quality_status"] == QualityStatus.STALE
        assert stale["price"] == 123.45
        assert "local_db_cache" in stale["fallback_chain_tried"]
    finally:
        _cleanup_symbols(test_sym)


# ---- F5: Legacy Migration, Transactional Upsert, MD-2 Incremental Sync & Resampling ----


def test_migrate_columns_legacy_dedup_and_postgres_ddl_md10(tmp_path):
    # Verify PostgreSQL DDL uses TIMESTAMP / DOUBLE PRECISION and NEVER SQLite-only DATETIME.
    for table, cols in _ADDED_COLUMNS.items():
        for col_name, (sqlite_ddl, pg_ddl) in cols.items():
            assert "DATETIME" not in pg_ddl.upper(), f"Postgres DDL for {table}.{col_name} uses DATETIME!"

    db_file = tmp_path / "legacy_quantpilot.db"
    tmp_eng = create_engine(f"sqlite:///{db_file}", future=True)
    try:
        with tmp_eng.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE portfolio_holdings ("
                    "  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol VARCHAR(32)"
                    ")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE historical_bars ("
                    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "  symbol VARCHAR(32) NOT NULL,"
                    "  date VARCHAR(32) NOT NULL,"
                    "  open FLOAT NOT NULL, high FLOAT NOT NULL,"
                    "  low FLOAT NOT NULL, close FLOAT NOT NULL,"
                    "  adj_close FLOAT, volume FLOAT NOT NULL, source VARCHAR(64)"
                    ")"
                )
            )
            # Insert duplicate (symbol, date) rows — highest id (105.0) must survive.
            conn.execute(
                text(
                    "INSERT INTO historical_bars (symbol, date, open, high, low, close, volume, source) VALUES "
                    "('NVDA', '2026-11-20', 100, 102, 99, 101, 1000, 'yfinance'),"
                    "('NVDA', '2026-11-20', 100, 106, 99, 105, 1200, 'yahoo_v8'),"
                    "('NVDA', '2026-11-21', 105, 108, 104, 107, 1500, 'yahoo_v8')"
                )
            )

        _migrate_columns(tmp_eng)

        insp = inspect(tmp_eng)
        hb_cols = {c["name"] for c in insp.get_columns("historical_bars")}
        assert {"adjustment_mode", "market_tz", "currency", "updated_at", "interval", "bar_end", "is_closed"}.issubset(hb_cols)
        ph_cols = {c["name"] for c in insp.get_columns("portfolio_holdings")}
        assert "price_updated_at" in ph_cols

        unique_indexes = [
            idx for idx in insp.get_indexes("historical_bars")
            if idx.get("unique") and tuple(idx.get("column_names") or ()) == ("symbol", "interval", "date")
        ]
        assert len(unique_indexes) >= 1

        with tmp_eng.connect() as conn:
            rows = conn.execute(
                text("SELECT date, close FROM historical_bars WHERE symbol='NVDA' ORDER BY date ASC")
            ).fetchall()
            assert rows == [("2026-11-20", 105.0), ("2026-11-21", 107.0)]
    finally:
        tmp_eng.dispose()


def test_bars_upsert_no_duplicates_and_chunking_h9_md10():
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZUPS"
    _cleanup_symbols(sym)
    try:
        # 260 bars exercises 200-row chunking; append a duplicate date inside batch to verify in-memory dedup.
        batch1 = _make_daily_bars(date(2025, 1, 2), 260, base_price=50.0)
        dup_bar = dict(batch1[-1], close=999.0, high=1000.0)
        written = gw._upsert_bars_to_db(sym, batch1 + [dup_bar], source="yahoo_v8", adjustment_mode="adjusted")
        assert written == 260

        # Second overlapping upsert updates close in-place without duplicating rows.
        revised = [dict(batch1[-2], close=777.0, high=780.0)]
        gw._upsert_bars_to_db(sym, revised, source="yfinance", adjustment_mode="adjusted")

        db = SessionLocal()
        try:
            rows = db.query(HistoricalBar).filter_by(symbol=sym).order_by(HistoricalBar.date.asc()).all()
            assert len(rows) == 260
            assert rows[-1].close == 999.0
            assert rows[-2].close == 777.0
        finally:
            db.close()

        # replace_incompatible=True removes prior incompatible rows atomically
        unadj_bar = [{"date": "2026-11-23", "open": 10.0, "high": 12.0, "low": 9.0, "close": 11.0, "volume": 500.0}]
        gw._upsert_bars_to_db(
            sym, unadj_bar, source="tencent", adjustment_mode="unadjusted", replace_incompatible=True
        )
        loaded, meta = gw._load_bars_from_db(sym)
        assert len(loaded) == 1
        assert meta["adjustment_modes"] == {"unadjusted"}
    finally:
        _cleanup_symbols(sym)


def test_incremental_sync_gap_5y_expansion_and_md1_guard_md2(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZINC"
    _cleanup_symbols(sym)
    try:
        today_ny = datetime.now(ZoneInfo("America/New_York")).date()
        # Seed 2y+ of fresh adjusted bars ending today (or last trading day)
        bars_2y = _make_daily_bars(today_ny - timedelta(days=760), 545, base_price=100.0)
        bars_2y = [b for b in bars_2y if b["date"] <= today_ny.isoformat()]
        # Guarantee latest bar is today (fresh)
        if bars_2y[-1]["date"] != today_ny.isoformat():
            bars_2y.append(
                {
                    "date": today_ny.isoformat(),
                    "open": 250.0,
                    "high": 255.0,
                    "low": 248.0,
                    "close": 252.0,
                    "volume": 2_000_000.0,
                }
            )
        gw._upsert_bars_to_db(sym, bars_2y, source="yahoo_v8", adjustment_mode="adjusted")

        # 1) Fresh DB -> requesting 3mo skips live fetch completely
        called_ranges = []
        monkeypatch.setattr(
            gw,
            "_fetch_yahoo_v8_bars",
            lambda ident, range_str="2y", interval="1d": (
                called_ranges.append(range_str),
                BarFetchResult(bars=bars_2y, source="yahoo_v8", adjustment_mode="adjusted"),
            )[1],
        )
        bars_3mo, prov_3mo = gw.get_bars_with_provenance(sym, period="3mo")
        assert called_ranges == []
        assert prov_3mo["cache_hit"] is True
        assert prov_3mo["fallback_chain_tried"] == ["local_db_cache"]
        assert 40 <= len(bars_3mo) <= 80

        # 2) Same 2y DB -> requesting 5y triggers full "5y" fetch (NOT "1mo"!)
        gw.cache.clear_memory()
        bars_5y_full = _make_daily_bars(today_ny - timedelta(days=1850), 1300, base_price=40.0)
        bars_5y_full = [b for b in bars_5y_full if b["date"] <= today_ny.isoformat()]
        monkeypatch.setattr(
            gw,
            "_fetch_yahoo_v8_bars",
            lambda ident, range_str="2y", interval="1d": (
                called_ranges.append(range_str),
                BarFetchResult(bars=bars_5y_full, source="yahoo_v8", adjustment_mode="adjusted"),
            )[1],
        )
        bars_5y, prov_5y = gw.get_bars_with_provenance(sym, period="5y")
        assert called_ranges == ["5y"]
        assert len(bars_5y) > len(bars_2y)

        # 3) Period "3y" requests "5y" from Yahoo and slices strictly to 3y
        _cleanup_symbols(sym)
        gw.cache.clear_memory()
        called_ranges.clear()
        bars_3y, _ = gw.get_bars_with_provenance(sym, period="3y")
        assert called_ranges == ["5y"]
        assert bars_3y[0]["date"] >= (today_ny - timedelta(days=1100)).isoformat()
        assert len(bars_3y) < len(bars_5y_full)

        # 4) Stale DB (latest bar 45 days old) -> triggers "3mo" incremental fetch (NOT "1mo")
        _cleanup_symbols(sym)
        gw.cache.clear_memory()
        stale_end = today_ny - timedelta(days=45)
        stale_bars = [b for b in bars_2y if b["date"] <= stale_end.isoformat()]
        gw._upsert_bars_to_db(sym, stale_bars, source="yahoo_v8", adjustment_mode="adjusted")
        called_ranges.clear()
        gw.get_bars_with_provenance(sym, period="1y")
        assert called_ranges == ["3mo"]

        # 5) MD-1 guard: DB holds "adjusted" bars stale by 3 days; Yahoo & yfinance fail;
        #    Tencent US ("unadjusted") succeeds -> DB MUST remain purely "adjusted" (no mixed rows!).
        _cleanup_symbols(sym)
        gw.cache.clear_memory()
        cutoff_3d = (today_ny - timedelta(days=3)).isoformat()
        adj_db_bars = [b for b in bars_2y if b["date"] <= cutoff_3d]
        gw._upsert_bars_to_db(sym, adj_db_bars, source="yahoo_v8", adjustment_mode="adjusted")
        monkeypatch.setattr(gw, "_fetch_yahoo_v8_bars", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("down")))
        monkeypatch.setattr(gw, "_fetch_yfinance_bars", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("down")))
        tencent_counts = []
        unadj_series = [dict(b, close=round(b["close"] * 2.0, 4), high=round(b["high"] * 2.0, 4)) for b in bars_2y[-60:]]
        monkeypatch.setattr(
            gw,
            "_fetch_tencent_bars",
            lambda ident, count=520: (
                tencent_counts.append(count),
                BarFetchResult(bars=unadj_series[-min(count, len(unadj_series)):], source="tencent", adjustment_mode="unadjusted"),
            )[1],
        )
        returned_bars, prov = gw.get_bars_with_provenance(sym, period="1mo")
        assert prov["source"] == "tencent"
        assert prov["adjustment_mode"] == "unadjusted"
        assert len(returned_bars) > 0
        # Full self-consistent refetch triggered on incompatible incremental tail
        assert max(tencent_counts) >= 30
        # Verify DB still holds ONLY clean "adjusted" rows (zero unadjusted contamination!)
        _, meta_after = gw._load_bars_from_db(sym)
        assert meta_after["adjustment_modes"] == {"adjusted"}
    finally:
        _cleanup_symbols(sym)


def test_period_slicing_resampling_and_provenance_h3(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZRSP"
    _cleanup_symbols(sym)
    try:
        today_ny = datetime.now(ZoneInfo("America/New_York")).date()
        bars_2y = _make_daily_bars(today_ny - timedelta(days=760), 545, base_price=100.0)
        bars_2y = [b for b in bars_2y if b["date"] <= today_ny.isoformat()]
        if bars_2y[-1]["date"] != today_ny.isoformat():
            bars_2y.append(
                {
                    "date": today_ny.isoformat(),
                    "open": 250.0,
                    "high": 255.0,
                    "low": 248.0,
                    "close": 252.0,
                    "volume": 2_000_000.0,
                }
            )
        gw._upsert_bars_to_db(sym, bars_2y, source="yahoo_v8", adjustment_mode="adjusted")

        b_1mo = gw.get_historical_bars(sym, period="1mo", interval="1d")
        b_3mo = gw.get_historical_bars(sym, period="3mo", interval="1D")
        b_6mo = gw.get_historical_bars(sym, period="6mo", interval="1d")
        b_1y = gw.get_historical_bars(sym, period="1y", interval="1d")
        b_2y, prov_2y = gw.get_bars_with_provenance(sym, period="2y", interval="1d")
        assert len(b_1mo) < len(b_3mo) < len(b_6mo) < len(b_1y) < len(b_2y)

        # Weekly & monthly resampling (pandas 3.x W-FRI & ME)
        b_wk = gw.get_historical_bars(sym, period="6mo", interval="1W")
        b_mo = gw.get_historical_bars(sym, period="2y", interval="1M")
        assert 20 <= len(b_wk) <= 30
        assert 20 <= len(b_mo) <= 26
        for bar in (*b_wk, *b_mo):
            assert set(bar.keys()) == {"date", "open", "high", "low", "close", "volume"}
            assert bar["high"] >= max(bar["open"], bar["close"])
            assert bar["low"] <= min(bar["open"], bar["close"])

        # Exact 10 provenance keys from PROJECT.md:124
        expected_prov_keys = {
            "source", "quality_status", "fetched_at", "fallback_chain_tried",
            "cache_hit", "canonical_symbol", "market", "timezone", "currency", "adjustment_mode",
        }
        assert expected_prov_keys.issubset(prov_2y.keys())
        assert prov_2y["quality_status"] == QualityStatus.EOD

        # Force refresh when all live providers fail -> DB STALE fallback
        for attr in (
            "_fetch_yahoo_v8_bars",
            "_fetch_yfinance_bars",
            "_fetch_cboe_bars",
            "_fetch_nasdaq_bars",
            "_fetch_tencent_bars",
            "_fetch_stooq_bars",
        ):
            monkeypatch.setattr(gw, attr, lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))
        stale_bars, stale_prov = gw.get_bars_with_provenance(sym, period="3mo", force_refresh=True)
        assert len(stale_bars) > 0
        assert stale_prov["quality_status"] == QualityStatus.STALE
        assert "local_db_cache" in stale_prov["fallback_chain_tried"]
    finally:
        _cleanup_symbols(sym)


# ---- F6: DualModeCache & MD-9 Fixes ----


def test_cache_memory_lru_ttl_eviction_and_prefix_invalidation(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(cache_mod.time, "monotonic", lambda: clock[0])

    c = DualModeCache(use_redis=False, max_memory_items=2)
    assert (TTL_QUOTE, TTL_KLINE, TTL_FUNDAMENTALS, TTL_SCORES) == (45, 900, 21600, 300)
    assert (c.TTL_QUOTE, c.TTL_KLINE, c.TTL_FUNDAMENTALS, c.TTL_SCORES) == (45, 900, 21600, 300)

    assert c.set("quote:NVDA", {"price": 130.0}, ttl_seconds=10) is True
    assert c.set("quote:AAPL", {"price": 220.0}, ttl_seconds=10) is True
    # Promote quote:NVDA via get(), then insert 3rd key -> quote:AAPL evicted
    assert c.get("quote:NVDA") == {"price": 130.0}
    assert c.set("kline:NVDA", [1, 2, 3], ttl_seconds=30) is True
    assert c.get("quote:AAPL") is None
    assert c.get("quote:NVDA") == {"price": 130.0}

    st = c.stats()
    assert st["backend_mode"] == "memory_lru"
    assert st["redis_configured"] is False
    assert st["redis_connected"] is None
    assert st["evictions"] == 1
    assert st["ttls"] == {
        "quote_seconds": 45,
        "kline_seconds": 900,
        "fundamentals_seconds": 21600,
        "scores_seconds": 300,
    }

    # TTL expiration
    clock[0] += 15.0
    assert c.get("quote:NVDA") is None
    assert c.get("kline:NVDA") == [1, 2, 3]

    # Prefix invalidation
    c.set("quote:MSFT", {"price": 410.0}, ttl_seconds=60)
    removed = c.invalidate_prefix("quote:")
    assert removed == 1
    assert c.get("quote:MSFT") is None
    assert c.get("kline:NVDA") == [1, 2, 3]


def test_cache_json_safety_datetime_nan_and_non_json():
    c = DualModeCache(use_redis=False)
    dt = datetime(2026, 11, 24, 12, 30, tzinfo=timezone.utc)
    assert c.set("dt_key", {"ts": dt, "np_val": np.float64(42.5)}, ttl_seconds=60) is True
    val = c.get("dt_key")
    assert val == {"ts": dt.isoformat(), "np_val": 42.5}

    assert c.set("nan_key", {"price": float("nan")}, ttl_seconds=60) is False
    assert c.set("inf_key", {"price": float("inf")}, ttl_seconds=60) is False
    assert c.set("obj_key", {"bad": object()}, ttl_seconds=60) is False
    assert c.set("bad_ttl", {"ok": 1}, ttl_seconds=0) is False
    assert c.set("bool_ttl", {"ok": 1}, ttl_seconds=True) is False
    assert c.get("nan_key") is None
    assert c.get("obj_key") is None


def test_cache_redis_live_degrade_cooldown_corruption_and_reconnect_md9(monkeypatch):
    clock = [500.0]
    monkeypatch.setattr(cache_mod.time, "monotonic", lambda: clock[0])

    fake = FakeRedis()
    c = DualModeCache(use_redis=True, redis_client=fake, reconnect_cooldown_seconds=30.0)
    st = c.stats()
    assert st["backend_mode"] == "redis"
    assert st["redis_configured"] is True
    assert st["redis_connected"] is True
    assert st["redis_error"] is None

    # Normal Redis read/write/prefix invalidation
    assert c.set("quote:NVDA", {"price": 140.0}, ttl_seconds=45) is True
    assert c.get("quote:NVDA") == {"price": 140.0}

    # Corrupted JSON in Redis is isolated as a miss WITHOUT degrading Redis
    fake.store[f"{c.KEY_PREFIX}bad_json"] = "{not-valid-json"
    assert c.get("bad_json") is None
    assert c.stats()["backend_mode"] == "redis"
    assert c.stats()["redis_connected"] is True

    # Transport error degrades cleanly to LRU & falls through without losing write
    fake.fail_ops = True
    fake.fail_ping = True
    pings_before = fake.ping_count
    assert c.set("quote:AAPL", {"price": 230.0}, ttl_seconds=45) is True
    st_deg = c.stats()
    assert st_deg["backend_mode"] == "memory_lru"
    assert st_deg["redis_connected"] is False
    assert st_deg["redis_error"] == "ConnectionError"
    assert "supersecret" not in str(st_deg["redis_error"])
    assert c.get("quote:AAPL") == {"price": 230.0}

    # Cooldown prevents retry storm (<30s)
    clock[0] += 10.0
    assert c.get("quote:AAPL") == {"price": 230.0}
    assert fake.ping_count == pings_before

    # After cooldown expires and Redis recovers -> automatic reconnect!
    fake.fail_ops = False
    fake.fail_ping = False
    clock[0] += 25.0
    assert c.set("quote:MSFT", {"price": 420.0}, ttl_seconds=45) is True
    st_rec = c.stats()
    assert st_rec["backend_mode"] == "redis"
    assert st_rec["redis_connected"] is True
    assert st_rec["redis_error"] is None
    assert fake.ping_count > pings_before

    # invalidate_prefix cleans BOTH Redis & memory and degrades cleanly on failure (MD-9d)
    assert c.invalidate_prefix("quote:") >= 2
    fake.fail_ops = True
    c.invalidate_prefix("quote:")
    assert c.stats()["backend_mode"] == "memory_lru"
    assert c.stats()["redis_error"] == "ConnectionError"


def test_cache_stats_instance_bound_and_thread_safe_md9(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "USE_REDIS", True)
    mem_only = DualModeCache(use_redis=False)
    st = mem_only.stats()
    assert st["redis_configured"] is False
    assert st["redis_connected"] is None
    assert st["backend_mode"] == "memory_lru"

    fake = FakeRedis()
    shared = DualModeCache(use_redis=True, redis_client=fake, reconnect_cooldown_seconds=0.0)

    def _worker(tid: int):
        for i in range(25):
            if i % 7 == 0:
                fake.fail_ops = not fake.fail_ops
            shared.set(f"k:{tid}:{i}", {"tid": tid, "i": i}, ttl_seconds=30)
            shared.get(f"k:{tid}:{i}")
            if i % 10 == 0:
                shared.invalidate_prefix(f"k:{tid}:")
            shared.stats()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker, t) for t in range(8)]
        for f in futs:
            f.result()


# ---- F7: Real Financial Fundamentals Snapshot & MD-6 Fixes ----


def test_fundamentals_full_snapshot_cache_and_db_persistence(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZFND"
    _cleanup_symbols(sym)
    try:
        future_ets = time.time() + 14 * 86400 + 3600
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {
                "shortName": "Full Fundamental Corp",
                "sector": "Technology",
                "industry": "Semiconductors",
                "marketCap": 2_500_000_000_000.0,
                "trailingPE": 42.0,
                "forwardPE": 30.0,
                "priceToBook": 28.5,
                "priceToSalesTrailing12Months": 22.0,
                "enterpriseToEbitda": 35.0,
                "pegRatio": 1.4,
                "returnOnEquity": 0.85,
                "grossMargins": 0.74,
                "operatingMargins": 0.61,
                "revenueGrowth": 0.65,
                "earningsGrowth": 0.80,
                "debtToEquity": 18.5,
                "currentRatio": 3.4,
                "freeCashflow": 60_000_000_000.0,
                "totalRevenue": 120_000_000_000.0,
                "dividendYield": 0.0003,
                "beta": 1.65,
                "earningsTimestamp": future_ets,
                "financialCurrency": "USD",
            },
        )
        snap = gw.get_fundamentals(sym)
        for field_name in FUNDAMENTAL_22_FIELDS:
            assert field_name in snap
            assert snap[field_name] is not None
        assert snap["fcf_to_revenue"] == 0.5
        assert snap["next_earnings_days"] == 14
        assert snap["provenance"]["source"] == "yfinance"
        assert snap["provenance"]["quality_status"] == QualityStatus.DELAYED
        assert snap["provenance"]["cache_hit"] is False

        # Second call hits DualModeCache
        snap2 = gw.get_fundamentals(sym)
        assert snap2["provenance"]["cache_hit"] is True

        # Verify persisted in SQLAlchemy fundamentals_snapshots
        db = SessionLocal()
        try:
            rec = db.query(FundamentalSnapshotRecord).filter_by(symbol=sym).first()
            assert rec is not None
            assert rec.pe_ttm == 42.0
            assert rec.next_earnings_days == 14
        finally:
            db.close()
    finally:
        _cleanup_symbols(sym)


def test_fundamentals_md6_tencent_supplement_zero_growth_and_earnings_window(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "600993.SH"
    _cleanup_symbols(sym)
    try:
        # 1) Sparse yfinance (shortName + earningsGrowth=0.0 + past earningsTimestamp) triggers Tencent supplement
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {
                "shortName": "Moutai",
                "trailingPE": None,
                "earningsGrowth": 0.0,
                "revenueGrowth": 0.30,
                "earningsTimestamp": time.time() - 3600,  # 1 hour ago -> MUST be None (not 0!)
            },
        )
        monkeypatch.setattr(
            gw,
            "_fetch_tencent_valuation",
            lambda ident: {"name": "贵州茅台", "pe_ttm": 22.5, "pb": 6.0, "market_cap": 2e12},
        )
        snap = gw.get_fundamentals(sym)
        assert snap["pe_ttm"] == 22.5
        assert snap["pb"] == 6.0
        assert snap["market_cap"] == 2e12
        assert snap["earnings_growth_yoy"] == 0.0  # preserved real 0.0
        assert snap["peg_ratio"] is None           # did NOT fall back to revenueGrowth=0.30!
        assert snap["next_earnings_days"] is None  # past timestamp rejected!
        assert snap["provenance"]["source"] == "yfinance+tencent_rt"

        # 2) Explicit trailingPE=0.0 is NEVER overwritten by Tencent supplement
        gw.cache.clear_memory()
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {
                "shortName": "ZeroPE",
                "trailingPE": 0.0,
                "priceToBook": None,
                "marketCap": 1e10,
                "earningsTimestamp": time.time() + 1800,  # 30 mins in future -> day 0
            },
        )
        monkeypatch.setattr(
            gw,
            "_fetch_tencent_valuation",
            lambda ident: {"name": "ZeroPE", "pe_ttm": 99.0, "pb": 3.2, "market_cap": 9e10},
        )
        snap_zero = gw.get_fundamentals(sym, force_refresh=True)
        assert snap_zero["pe_ttm"] == 0.0
        assert snap_zero["pb"] == 3.2
        assert snap_zero["market_cap"] == 1e10
        assert snap_zero["next_earnings_days"] == 0

        # 3) PEG uses revenueGrowth ONLY when earningsGrowth is None, and >180d earnings rejected
        gw.cache.clear_memory()
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {
                "trailingPE": 30.0,
                "priceToBook": 5.0,
                "marketCap": 5e10,
                "earningsGrowth": None,
                "revenueGrowth": 0.25,
                "earningsTimestamp": time.time() + 200 * 86400,
            },
        )
        snap_peg = gw.get_fundamentals(sym, force_refresh=True)
        assert snap_peg["peg_ratio"] == 1.2
        assert snap_peg["next_earnings_days"] is None
    finally:
        _cleanup_symbols(sym)


def test_fundamentals_db_stale_fallback_and_unavailable_inv02(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZFNA"
    _cleanup_symbols(sym)
    try:
        # Cold DB + live failure -> explicit UNAVAILABLE with all 22 fields strictly None
        monkeypatch.setattr(gw, "_fetch_yfinance_info", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        monkeypatch.setattr(gw, "_fetch_tencent_valuation", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        monkeypatch.setattr(gw, "_fetch_sec_edgar_fundamentals", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        monkeypatch.setattr(gw, "_fetch_nasdaq_fundamentals", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))

        unavail = gw.get_fundamentals(sym)
        assert unavail["provenance"]["quality_status"] == QualityStatus.UNAVAILABLE
        assert unavail["provenance"]["source"] == "none"
        for field_name in FUNDAMENTAL_22_FIELDS:
            assert unavail[field_name] is None

        # Persist a real snapshot, then fail live providers -> STALE DB fallback
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {"trailingPE": 18.5, "priceToBook": 2.4, "marketCap": 1e11},
        )
        live = gw.get_fundamentals(sym, force_refresh=True)
        assert live["pe_ttm"] == 18.5

        gw.cache.clear_memory()
        monkeypatch.setattr(gw, "_fetch_yfinance_info", lambda ident: (_ for _ in ()).throw(RuntimeError("down")))
        stale = gw.get_fundamentals(sym)
        assert stale["pe_ttm"] == 18.5
        assert stale["provenance"]["quality_status"] == QualityStatus.STALE
        assert "local_db_cache" in stale["provenance"]["fallback_chain_tried"]
    finally:
        _cleanup_symbols(sym)


# ---- F8: Telemetry First-Failure Bug Fix (H10) & ZoneInfo ----


def test_record_health_first_failure_and_uppercase_status_h10():
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    src = "test_m2_probe_provider"
    _cleanup_health(src)
    try:
        # First call is a failure on a brand-new provider row (previously threw NoneType += 1 TypeError!)
        gw._record_health(src, latency_ms=123.4, success=False, err_msg="connection timed out")
        db = SessionLocal()
        try:
            rec = db.query(DataSourceHealth).filter_by(source_name=src).first()
            assert rec is not None
            assert rec.status == "DEGRADED"
            assert rec.error_count == 1
            assert rec.latency_ms == 123.4
        finally:
            db.close()

        gw._record_health(src, latency_ms=45.6, success=True)
        db = SessionLocal()
        try:
            rec = db.query(DataSourceHealth).filter_by(source_name=src).first()
            assert rec is not None
            assert rec.status == "HEALTHY"
            assert rec.error_count == 1
            assert rec.details == "Operational"
        finally:
            db.close()
    finally:
        _cleanup_health(src)


def test_zoneinfo_market_timezones_available():
    for tz_name in ("America/New_York", "Asia/Hong_Kong", "Asia/Shanghai"):
        tz = ZoneInfo(tz_name)
        assert tz.key == tz_name


def test_provider_quote_parsers_and_overview_json_serializable(monkeypatch):
    import json

    ident = resolve_symbol_identity("NVDA")
    now_ts = int(time.time())

    # 1) Yahoo v8 quote: regularMarketPrice path
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(
            200,
            json_data={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "shortName": "NVIDIA Corp",
                                "exchangeName": "NMS",
                                "currency": "USD",
                                "regularMarketPrice": 145.5,
                                "previousClose": 140.0,
                                "regularMarketOpen": 141.0,
                                "regularMarketDayHigh": 146.0,
                                "regularMarketDayLow": 140.5,
                                "regularMarketVolume": 12_000_000,
                                "regularMarketTime": now_ts,
                            }
                        }
                    ]
                }
            },
        ),
    )
    yv8_q = providers_mod.fetch_yahoo_v8_quote(ident)
    assert yv8_q["price"] == 145.5
    assert yv8_q["source"] == "yahoo_v8"
    assert yv8_q["quality_status"] == QualityStatus.REALTIME

    # 2) Yahoo v8 quote: bar fallback marks honest EOD (NEVER REALTIME)
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *a, **kw: _FakeResponse(
            200,
            json_data={
                "chart": {
                    "result": [
                        {
                            "meta": {"shortName": "NVIDIA Corp"},
                            "timestamp": [now_ts - 86400, now_ts],
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [138.0, 141.0],
                                        "high": [141.0, 146.0],
                                        "low": [137.0, 140.0],
                                        "close": [140.0, 145.0],
                                        "volume": [1000, 2000],
                                    }
                                ],
                                "adjclose": [{"adjclose": [140.0, 145.0]}],
                            },
                        }
                    ]
                }
            },
        ),
    )
    yv8_bar_q = providers_mod.fetch_yahoo_v8_quote(ident)
    assert yv8_bar_q["price"] == 145.0
    assert yv8_bar_q["quality_status"] == QualityStatus.EOD

    # 3) yfinance quote: missing fast_info attribute raising KeyError does NOT discard valid last_price
    class _PartialFastInfo:
        last_price = 148.25

        def __getattr__(self, name):
            raise KeyError(name)

    class _FakeYFTicker:
        fast_info = _PartialFastInfo()
        info = {"shortName": "NVIDIA Corp", "trailingPE": 42.0}

    monkeypatch.setattr(providers_mod.yf, "Ticker", lambda sym: _FakeYFTicker())
    yf_q = providers_mod.fetch_yfinance_quote(ident)
    assert yf_q["price"] == 148.25
    assert yf_q["pe_ratio"] == 42.0

    # 4) Tencent valuation supplement: GBK decoding & US suffix probing
    parts = ["0"] * 50
    parts[1] = "英伟达"
    parts[39] = "41.5"
    parts[45] = "35000"
    parts[46] = "38.2"
    gbk_bytes = ('v_usNVDA.OQ="' + "~".join(parts) + '";').encode("gbk")
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda url, **kw: _FakeResponse(200, content=gbk_bytes if url.endswith(".OQ") else b""),
    )
    tc_val = providers_mod.fetch_tencent_valuation(ident)
    assert tc_val["name"] == "英伟达"
    assert tc_val["pe_ttm"] == 41.5
    assert tc_val["pb"] == 38.2
    assert tc_val["market_cap"] == 35000 * 1e8

    # 5) get_market_overview output is strictly JSON-serializable (daily_brief compatibility)
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "price": 17.5 if sym == "^VIX" else 510.0,
            "change_percent": 0.4,
            "quality_status": QualityStatus.DELAYED,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    overview = gateway.get_market_overview()
    serialized = json.dumps(overview)
    assert '"vix_available": true' in serialized


# ======================================================================
# Milestone M2 Iteration 2 Regression Tests (C1-BUG-1..7, C2-BUG-2..3, ADV-1..2)
# ======================================================================


@pytest.mark.parametrize(
    "bad_sym",
    [
        "NVDA\u2028",
        "NVDA\u2029",
        "NVDA\u0085",
        "\u00a0NVDA",
        "NVDA\u3000",
        "NVDA\x0b",
        "NVDA\x0c",
        "NVDA\x7f",
        "NVDA\x80",
        "AAPL.US.US",
        "AAPL.US.US.US",
    ],
)
def test_resolve_symbol_rejects_unicode_whitespace_controls_and_double_us_c1_bug1(bad_sym):
    with pytest.raises(InvalidSymbolError):
        resolve_symbol_identity(bad_sym)


def test_plan_bar_sync_scaled_grace_and_sparse_short_spans_c1_bug2():
    from data_gateway.gateway import _plan_bar_sync

    today = date(2026, 11, 24)
    meta = {"adjustment_modes": {"adjusted"}}

    def _bar(d: date) -> dict:
        return {"date": d.isoformat(), "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100.0}

    # Severely incomplete / gapped DBs MUST trigger fetch_full, never skip_fresh.
    assert _plan_bar_sync([_bar(today)], meta, "5d", today, False)["action"] == "fetch_full"
    assert (
        _plan_bar_sync([_bar(today - timedelta(days=6)), _bar(today)], meta, "5d", today, False)["action"]
        == "fetch_full"
    )
    assert (
        _plan_bar_sync([_bar(today - timedelta(days=25)), _bar(today)], meta, "1mo", today, False)["action"]
        == "fetch_full"
    )
    assert (
        _plan_bar_sync([_bar(today - timedelta(days=85)), _bar(today)], meta, "3mo", today, False)["action"]
        == "fetch_full"
    )

    # Complete valid trading-day histories still skip_fresh cleanly.
    bars_5d = [b for b in _make_daily_bars(today - timedelta(days=7), 10) if b["date"] <= today.isoformat()]
    bars_1mo = [b for b in _make_daily_bars(today - timedelta(days=35), 30) if b["date"] <= today.isoformat()]
    bars_3mo = [b for b in _make_daily_bars(today - timedelta(days=95), 75) if b["date"] <= today.isoformat()]
    assert _plan_bar_sync(bars_5d, meta, "5d", today, False)["action"] == "skip_fresh"
    assert _plan_bar_sync(bars_1mo, meta, "1mo", today, False)["action"] == "skip_fresh"
    assert _plan_bar_sync(bars_3mo, meta, "3mo", today, False)["action"] == "skip_fresh"


def test_quote_timestamp_and_yfinance_history_honesty_c1_bug3(monkeypatch):
    ident = resolve_symbol_identity("NVDA")

    # 1) yfinance history fallback with 30-day-old bar -> STALE (never hardcoded EOD!)
    old_dt = datetime.now(ZoneInfo("America/New_York")) - timedelta(days=30)

    class _OldTicker:
        fast_info = {"last_price": None}
        info = {}

        def history(self, period="2d", auto_adjust=True):
            return pd.DataFrame(
                {"Open": [10.0], "High": [11.0], "Low": [9.5], "Close": [10.5], "Volume": [100.0]},
                index=pd.DatetimeIndex([old_dt]),
            )

    monkeypatch.setattr(providers_mod.yf, "Ticker", lambda s: _OldTicker())
    old_q = providers_mod.fetch_yfinance_quote(ident)
    assert old_q["quality_status"] == QualityStatus.STALE

    # 2) yfinance history fallback with duplicate & out-of-order dates is rejected,
    #    never silently "last wins".
    today_ny = datetime.now(ZoneInfo("America/New_York"))
    d1 = today_ny - timedelta(days=1)
    d0 = today_ny - timedelta(days=2)

    class _DupTicker:
        fast_info = {"last_price": None}
        info = {}

        def history(self, period="2d", auto_adjust=True):
            return pd.DataFrame(
                {
                    "Open": [109.0, 99.0, 110.0],
                    "High": [112.0, 102.0, 115.0],
                    "Low": [108.0, 98.0, 109.0],
                    "Close": [111.0, 100.0, 114.0],
                    "Volume": [500.0, 400.0, 900.0],
                },
                index=pd.DatetimeIndex([d1, d0, d1]),
            )

    monkeypatch.setattr(providers_mod.yf, "Ticker", lambda s: _DupTicker())
    with pytest.raises(providers_mod.BarSeriesValidationError) as dup_exc:
        providers_mod.fetch_yfinance_quote(ident)
    assert "DUPLICATE_TIMESTAMP" in " ".join(dup_exc.value.result.rejection_codes)

    # 3) Yahoo v8 quote with missing/invalid regularMarketTime -> DELAYED (never fabricated REALTIME!)
    for bad_rmt in (None, 0, "GARBAGE_TS"):
        monkeypatch.setattr(
            providers_mod.requests,
            "get",
            lambda *a, _rmt=bad_rmt, **kw: _FakeResponse(
                200,
                json_data={
                    "chart": {
                        "result": [
                            {
                                "meta": {
                                    "shortName": "NVIDIA Corp",
                                    "regularMarketPrice": 140.0,
                                    "previousClose": 138.0,
                                    "regularMarketTime": _rmt,
                                }
                            }
                        ]
                    }
                },
            ),
        )
        yv8_missing_ts = providers_mod.fetch_yahoo_v8_quote(ident)
        assert yv8_missing_ts["quality_status"] == QualityStatus.DELAYED
        assert isinstance(yv8_missing_ts["updated_at"], str) and yv8_missing_ts["updated_at"]

    # 4) Tencent RT quote with empty or corrupt parts[30] -> DELAYED (never fabricated REALTIME!)
    for bad_tc_ts in ("", "GARBAGE_TS"):
        parts = ["0"] * 50
        parts[1] = "贵州茅台"
        parts[3] = "1520.0"
        parts[4] = "1500.0"
        parts[5] = "1505.0"
        parts[6] = "1200"
        parts[30] = bad_tc_ts
        parts[33] = "1530.0"
        parts[34] = "1495.0"
        payload = ('v_sh600519="' + "~".join(parts) + '";').encode("gbk")
        monkeypatch.setattr(
            providers_mod.requests,
            "get",
            lambda *a, _p=payload, **kw: _FakeResponse(200, content=_p),
        )
        tc_missing_ts = providers_mod.fetch_tencent_rt_quote(resolve_symbol_identity("600519.SH"))
        assert tc_missing_ts["quality_status"] == QualityStatus.DELAYED
        assert isinstance(tc_missing_ts["updated_at"], str) and tc_missing_ts["updated_at"]


def test_md1_incompatible_refetch_failure_does_not_poison_multiyear_cache_c1_bug4(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZTRN"
    _cleanup_symbols(sym)
    try:
        today_ny = datetime.now(ZoneInfo("America/New_York")).date()
        # Seed 2y+ of adjusted DB bars ending 10 days ago
        all_bars = _make_daily_bars(today_ny - timedelta(days=760), 550, base_price=100.0)
        all_bars = [b for b in all_bars if b["date"] <= today_ny.isoformat()]
        cutoff_10d = (today_ny - timedelta(days=10)).isoformat()
        db_seed = [b for b in all_bars if b["date"] <= cutoff_10d]
        gw._upsert_bars_to_db(sym, db_seed, source="yahoo_v8", adjustment_mode="adjusted")

        for attr in (
            "_fetch_yahoo_v8_bars",
            "_fetch_yfinance_bars",
            "_fetch_cboe_bars",
            "_fetch_nasdaq_bars",
            "_fetch_stooq_bars",
        ):
            monkeypatch.setattr(gw, attr, lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))

        # Subcase A: secondary full refetch raises RuntimeError
        call_num = {"n": 0}
        tail_26 = [dict(b, close=round(b["close"] * 2.0, 4), high=round(b["high"] * 2.0, 4)) for b in all_bars[-26:]]

        def _tc_raise_second(ident, count=520):
            call_num["n"] += 1
            if call_num["n"] == 1:
                return BarFetchResult(bars=tail_26, source="tencent", adjustment_mode="unadjusted")
            raise RuntimeError("rate limited")

        monkeypatch.setattr(gw, "_fetch_tencent_bars", _tc_raise_second)
        bars1, prov1 = gw.get_bars_with_provenance(sym, period="2y", interval="1d")
        assert len(bars1) >= 450  # Full 2y DB history preserved (NOT truncated 26-bar tail!)
        assert prov1["quality_status"] == QualityStatus.STALE
        assert prov1["cache_hit"] is True
        assert prov1["adjustment_mode"] == "adjusted"
        assert "local_db_cache" in prov1["fallback_chain_tried"]
        assert gw.cache.get(f"bars:{sym}:2y:1d") is None  # Cache NOT poisoned!

        # Subcase B: secondary full refetch returns truncated 26-bar tail instead of full 2y
        monkeypatch.setattr(
            gw,
            "_fetch_tencent_bars",
            lambda ident, count=520: BarFetchResult(bars=tail_26, source="tencent", adjustment_mode="unadjusted"),
        )
        bars2, prov2 = gw.get_bars_with_provenance(sym, period="2y", interval="1d")
        assert len(bars2) >= 450
        assert prov2["quality_status"] == QualityStatus.STALE
        assert prov2["cache_hit"] is True
        assert "local_db_cache" in prov2["fallback_chain_tried"]
        assert gw.cache.get(f"bars:{sym}:2y:1d") is None
    finally:
        _cleanup_symbols(sym)


def test_normalize_period_interval_rejects_empty_strings_c1_bug5():
    from data_gateway.gateway import _normalize_interval, _normalize_period

    assert _normalize_period(None) == "1y"
    assert _normalize_interval(None) == "1d"
    for bad in ("", "   "):
        with pytest.raises(ValueError):
            _normalize_period(bad)
        with pytest.raises(ValueError):
            _normalize_interval(bad)


def test_sanitize_ohlcv_rounding_overflow_and_yahoo_v8_bad_timestamps_c1_bug6(monkeypatch):
    # 1) Tiny positive prices that round to 0.0 must be rejected
    assert providers_mod.sanitize_ohlcv_bar("2026-05-01", 1e-5, 2e-5, 1e-5, 1e-5, 100) is None

    # 2) Volume multiplication overflow (1e307 * 100 -> inf) must be rejected,
    #    never silently converted to a fabricated zero-volume bar.
    bar_inf = providers_mod.sanitize_ohlcv_bar("2026-03-10", 100, 105, 95, 102, 1e307, volume_multiplier=100.0)
    assert bar_inf is None

    # 3) Yahoo v8: bool timestamp rejected & invalid timestamp with adjclose=None does NOT poison valid_adj_count
    ts1 = int(datetime(2026, 3, 9, 14, 30, tzinfo=timezone.utc).timestamp())
    ts2 = int(datetime(2026, 3, 10, 14, 30, tzinfo=timezone.utc).timestamp())
    result_obj = {
        "timestamp": [True, "not_a_timestamp", ts1, ts2],
        "indicators": {
            "quote": [
                {
                    "open": [10.0, 50.0, 1180.0, 121.0],
                    "high": [11.0, 55.0, 1210.0, 123.0],
                    "low": [9.0, 45.0, 1170.0, 120.0],
                    "close": [10.5, 52.0, 1200.0, 122.0],
                    "volume": [100, 200, 300, 400],
                }
            ],
            "adjclose": [{"adjclose": [None, None, 120.0, 122.0]}],
        },
    }
    bars, adj_mode = providers_mod._parse_yahoo_v8_bars_from_result(result_obj, "America/New_York")
    assert adj_mode == "adjusted"
    assert [b["date"] for b in bars] == ["2026-03-09", "2026-03-10"]
    assert [b["close"] for b in bars] == [120.0, 122.0]

    # 4) Non-dict JSON payloads and non-list OHLC fields raise clean RuntimeError
    ident = resolve_symbol_identity("NVDA")
    for bad_payload in ([], "not-a-dict", {"chart": []}, {"chart": {"result": [{"timestamp": [ts1], "indicators": {"quote": [{"open": "bad", "high": [], "low": [], "close": []}]}}]}}):
        monkeypatch.setattr(
            providers_mod.requests,
            "get",
            lambda *a, _p=bad_payload, **kw: _FakeResponse(200, json_data=_p),
        )
        with pytest.raises(RuntimeError):
            providers_mod.fetch_yahoo_v8_bars(ident)
        if not isinstance(bad_payload, dict) or not isinstance(bad_payload.get("chart"), dict):
            with pytest.raises(RuntimeError):
                providers_mod.fetch_yahoo_v8_quote(ident)


def test_upsert_bars_failure_preserves_fresh_bars_in_memory_c1_bug7(monkeypatch):
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZUFL"
    _cleanup_symbols(sym)
    try:
        today_ny = datetime.now(ZoneInfo("America/New_York")).date()
        all_bars = _make_daily_bars(today_ny - timedelta(days=400), 290, base_price=100.0)
        all_bars = [b for b in all_bars if b["date"] <= today_ny.isoformat()]
        if all_bars[-1]["date"] != today_ny.isoformat():
            all_bars.append(
                {"date": today_ny.isoformat(), "open": 200.0, "high": 205.0, "low": 198.0, "close": 204.0, "volume": 1000.0}
            )
        stale_cutoff = (today_ny - timedelta(days=30)).isoformat()
        stale_db = [b for b in all_bars if b["date"] <= stale_cutoff]
        fresh_tail = [b for b in all_bars if b["date"] >= stale_cutoff]
        gw._upsert_bars_to_db(sym, stale_db, source="yahoo_v8", adjustment_mode="adjusted")

        # Simulate transient DB write failure returning 0 while live provider returns fresh bars up to today.
        monkeypatch.setattr(
            gw,
            "_fetch_yahoo_v8_bars",
            lambda ident, range_str="2y", interval="1d": BarFetchResult(
                bars=fresh_tail, source="yahoo_v8", adjustment_mode="adjusted"
            ),
        )
        monkeypatch.setattr(gw, "_upsert_bars_to_db", lambda *a, **kw: 0)

        returned, prov = gw.get_bars_with_provenance(sym, period="1y", interval="1d")
        assert prov["source"] == "yahoo_v8"
        assert returned[-1]["date"] == all_bars[-1]["date"]
        assert returned[-1]["close"] == all_bars[-1]["close"]
        assert len(returned) > len(fresh_tail)  # Merged existing DB bars + fresh bars in memory!
    finally:
        _cleanup_symbols(sym)


def test_fundamentals_next_earnings_days_exact_180d_boundary_c2_bug2(monkeypatch):
    import importlib

    gw_mod = importlib.import_module("data_gateway.gateway")

    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZERN"
    _cleanup_symbols(sym)
    try:
        gw._upsert_fundamentals_to_db = lambda *a, **kw: None  # type: ignore[method-assign]
        gw._record_health = lambda *a, **kw: None  # type: ignore[method-assign]

        # Live wall-clock check: now + 181d MUST be None (previously returned 180!)
        live_now = time.time()
        monkeypatch.setattr(
            gw,
            "_fetch_yfinance_info",
            lambda ident: {"trailingPE": 15.0, "priceToBook": 2.0, "marketCap": 1e9, "earningsTimestamp": live_now + 181 * 86400},
        )
        assert gw.get_fundamentals(sym, force_refresh=True)["next_earnings_days"] is None

        # Frozen clock exact boundary matrix
        fixed_now = 1800000000.0
        monkeypatch.setattr(gw_mod.time, "time", lambda: fixed_now)
        cases = [
            (fixed_now - 1, None),
            (fixed_now + 60, 0),
            (fixed_now + 180 * 86400, 180),
            (fixed_now + 180 * 86400 + 1, None),
            (fixed_now + 180 * 86400 + 86399, None),
            (fixed_now + 181 * 86400, None),
        ]
        for ets, expected in cases:
            monkeypatch.setattr(
                gw,
                "_fetch_yfinance_info",
                lambda ident, _e=ets: {
                    "trailingPE": 15.0,
                    "priceToBook": 2.0,
                    "marketCap": 1e9,
                    "earningsTimestamp": _e,
                },
            )
            res = gw.get_fundamentals(sym, force_refresh=True)
            assert res["next_earnings_days"] == expected, f"ets={ets - fixed_now}s expected {expected}, got {res['next_earnings_days']}"
    finally:
        _cleanup_symbols(sym)


def test_upsert_and_load_bars_validate_iso_dates_c2_bug3():
    from data_gateway.gateway import _plan_bar_sync

    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    sym = "ZZBDT"
    _cleanup_symbols(sym)
    try:
        n = gw._upsert_bars_to_db(
            sym,
            [
                {"date": None, "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
                {"date": "not-a-date", "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
                {"date": "   ", "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
                {"date": "2025-02-30", "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
                {"date": "20250115", "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
                {"date": "2025-01-16", "open": 1e-5, "high": 2e-5, "low": 1e-5, "close": 1e-5, "volume": 1000},
                {"date": "2025-01-15", "open": 100, "high": 105, "low": 95, "close": 102, "volume": 1000},
            ],
        )
        assert n == 1

        # Also verify _load_bars_from_db defensively skips corrupt legacy DB rows without crashing _plan_bar_sync
        db = SessionLocal()
        try:
            db.add(
                HistoricalBar(
                    symbol=sym,
                    date="   ",
                    open=100.0,
                    high=105.0,
                    low=95.0,
                    close=102.0,
                    volume=1000.0,
                    source="legacy",
                    adjustment_mode="adjusted",
                )
            )
            db.commit()
        finally:
            db.close()

        loaded, meta = gw._load_bars_from_db(sym)
        assert [b["date"] for b in loaded] == ["2025-01-15"]
        plan = _plan_bar_sync(loaded, meta, "1y", date(2025, 6, 1), False)
        assert plan["action"] == "fetch_full"
    finally:
        _cleanup_symbols(sym)


def test_record_health_concurrent_first_failures_atomic_upsert_adv1():
    import threading
    from sqlalchemy import func
    from sqlalchemy.dialects import postgresql as pg_dialect

    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    src = "z_test_adv1_concurrent_prov"
    _cleanup_health(src)
    try:
        barrier = threading.Barrier(8)
        errors = []

        def _worker():
            try:
                barrier.wait(timeout=5)
                gw._record_health(src, latency_ms=12.5, success=False, err_msg="timeout")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert errors == []
        db = SessionLocal()
        try:
            rec = db.query(DataSourceHealth).filter_by(source_name=src).first()
            assert rec is not None
            assert rec.status == "DEGRADED"
            assert rec.error_count == 8
        finally:
            db.close()

        # Verify PostgreSQL dialect compilation of DataSourceHealth upsert statement
        table = DataSourceHealth.__table__
        stmt = pg_dialect.insert(table).values(
            source_name=src, status="DEGRADED", error_count=1
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["source_name"],
            set_={
                "status": stmt.excluded.status,
                "error_count": func.coalesce(table.c.error_count, 0) + 1,
            },
        )
        compiled = str(stmt.compile(dialect=pg_dialect.dialect()))
        assert "ON CONFLICT (source_name) DO UPDATE" in compiled
        assert "coalesce(data_source_health.error_count" in compiled.lower()
    finally:
        _cleanup_health(src)


def test_cache_redis_get_rejects_nan_infinity_constants_without_degrading_adv2():
    fake = FakeRedis()
    c = DualModeCache(use_redis=True, redis_client=fake)
    for bad_key, raw_json in (
        ("ext_nan", '{"price": NaN}'),
        ("ext_inf", '{"price": Infinity}'),
        ("ext_ninf", '{"price": -Infinity}'),
    ):
        fake.store[f"{c.KEY_PREFIX}{bad_key}"] = raw_json
        assert c.get(bad_key) is None
        st = c.stats()
        assert st["backend_mode"] == "redis"
        assert st["redis_connected"] is True
        assert st["redis_error"] is None



