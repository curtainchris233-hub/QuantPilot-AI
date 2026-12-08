"""First-Batch US/HK/Macro Data Sources adapted from global-stock-data v2.3.0 (M2).

All network calls flow through ``data_gateway.transport`` with explicit
``source_id="global_stock_data"`` and capability gates, and accept an optional
``executor`` for 100% offline deterministic testing.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from data_gateway.bar_validation import validate_bar_series
from data_gateway.providers import BarFetchResult, safe_float, safe_str, sanitize_ohlcv_bar
from data_gateway.quality import QualityStatus, assess_data_quality
from data_gateway.symbols import default_exchange_for
from data_gateway.transport import (
    HttpRequestSpec,
    RawExecutor,
    UpstreamTransportError,
    execute_request,
    request_tencent_kline,
)

_SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/"}
_ET_TZ = ZoneInfo("America/New_York")
_OCC_OPTION_RE = re.compile(r"^([A-Z0-9^]+?)(\d{6})([CP])(\d{8})$")

BLS_CITATION_DISCLAIMER = (
    "U.S. Bureau of Labor Statistics (BLS) Public Data API v1. "
    "BLS cannot vouch for the data or analyses derived from these data "
    "after the data have been retrieved from BLS.gov."
)

# 23 core US macro indicators (single BLS v1 batch <= 25 series).
BLS_CORE_SERIES: Tuple[Tuple[str, str, str, str], ...] = (
    ("CES0000000001", "nonfarm_payrolls", "美国非农就业人数", "千人"),
    ("LNS14000000", "unemployment_rate", "美国失业率 (U-3)", "%"),
    ("LNS13327709", "u6_unemployment_rate", "美国广义失业率 (U-6)", "%"),
    ("LNS11300000", "labor_force_participation", "劳动参与率", "%"),
    ("CES0500000003", "avg_hourly_earnings", "平均时薪", "美元"),
    ("CES0500000002", "avg_weekly_hours", "平均每周工时", "小时"),
    ("CUUR0000SA0", "cpi_all_urban", "CPI-U 总体消费者物价指数", "指数"),
    ("CUUR0000SA0L1E", "core_cpi", "核心 CPI（剔除食品能源）", "指数"),
    ("CUSR0000SA0", "cpi_sa", "季调 CPI-U", "指数"),
    ("CUSR0000SA0L1E", "core_cpi_sa", "季调核心 CPI", "指数"),
    ("CUUR0000SAH1", "cpi_shelter", "CPI 住房分项", "指数"),
    ("CUUR0000SAF1", "cpi_food", "CPI 食品分项", "指数"),
    ("CUUR0000SA0E", "cpi_energy", "CPI 能源分项", "指数"),
    ("WPSFD4", "ppi_final_demand", "PPI 最终需求", "指数"),
    ("WPSFD49116", "core_ppi", "核心 PPI", "指数"),
    ("WPUFD49104", "ppi_goods", "PPI 商品分项", "指数"),
    ("WPUFD49116", "ppi_services", "PPI 服务分项", "指数"),
    ("JTS000000000000000JOL", "jolts_job_openings", "JOLTS 职位空缺数", "千人"),
    ("JTS000000000000000QUR", "jolts_quits_rate", "JOLTS 主动离职率", "%"),
    ("CIU1010000000000A", "eci_total_comp", "雇佣成本指数 (ECI)", "指数"),
    ("EIUIR", "import_price_index", "美国进口物价指数", "指数"),
    ("EIUIQ", "export_price_index", "美国出口物价指数", "指数"),
    ("PRS85006092", "nonfarm_productivity", "非农商业劳动生产率", "季率%"),
)

_VIX_TERM_INDICES: Tuple[Tuple[str, str], ...] = (
    ("VIX9D", "vix9d"),
    ("VIX", "vix"),
    ("VIX3M", "vix3m"),
    ("VIX6M", "vix6m"),
    ("VIX1Y", "vix1y"),
)


def _us_ticker_for_sina(ident: Dict[str, str]) -> str:
    canon = (ident.get("canonical") or ident.get("input") or "").strip().lower()
    if not canon or canon.startswith("^") or "=" in canon:
        return ""
    return canon.replace("-", ".")


def _hk_code_5(ident: Dict[str, str]) -> str:
    raw = (ident.get("canonical") or ident.get("input") or "").strip().upper()
    if raw.endswith(".HK"):
        raw = raw[:-3]
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return ""
    return digits.zfill(5)


def _parse_sina_quote_line(text: str) -> Optional[List[str]]:
    start = text.find('"')
    end = text.rfind('"')
    if start < 0 or end <= start:
        return None
    body = text[start + 1 : end].strip()
    if not body:
        return None
    return body.split(",")


def fetch_sina_us_quote(
    ident: Dict[str, str],
    *,
    timeout: float = 6.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch US equity quote from Sina (`gb_{ticker}`, 36 fields)."""
    if ident.get("market") != "us_equity":
        raise UpstreamTransportError(f"Sina US quote only supports us_equity: {ident.get('canonical')}")
    ticker = _us_ticker_for_sina(ident)
    if not ticker:
        raise UpstreamTransportError(f"Unsupported Sina US symbol: {ident.get('canonical')}")

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://hq.sinajs.cn/list=gb_{ticker}",
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="global_stock_data",
            capability="us_quote",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina US quote HTTP {resp.status_code}")

    fields = _parse_sina_quote_line(resp.text("gb18030"))
    if not fields or len(fields) < 27:
        raise UpstreamTransportError(f"Sina US quote malformed for {ticker}")

    price = safe_float(fields[1])
    prev_close = safe_float(fields[26])
    if price is None or price <= 0 or prev_close is None or prev_close <= 0:
        raise UpstreamTransportError(f"Sina US quote invalid price for {ticker}")

    open_p = safe_float(fields[5]) or price
    high_p = max(safe_float(fields[6]) or price, open_p, price)
    low_p = min(safe_float(fields[7]) or price, open_p, price)
    w52_high = safe_float(fields[8])
    w52_low = safe_float(fields[9])
    volume = max(0.0, safe_float(fields[10]) or 0.0)
    mcap = safe_float(fields[12])
    pe_ratio = safe_float(fields[14])
    change = safe_float(fields[4])
    if change is None:
        change = price - prev_close
    change_pct = safe_float(fields[2])
    if change_pct is None:
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0

    updated_at = datetime.now(timezone.utc).isoformat()
    raw_dt = safe_str(fields[3])
    parsed_ts: Optional[str] = None
    if raw_dt:
        try:
            dt = datetime.strptime(raw_dt[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=_ET_TZ)
            parsed_ts = dt.astimezone(timezone.utc).isoformat()
            updated_at = parsed_ts
        except ValueError:
            parsed_ts = None

    quality = assess_data_quality({"price": price, "updated_at": parsed_ts}, market_type="us_equity")
    return {
        "symbol": ident["input"],
        "name": safe_str(fields[0]) or ident["canonical"],
        "exchange": default_exchange_for(ident),
        "currency": ident["currency"],
        "price": round(price, 4),
        "change": round(change, 4),
        "change_percent": round(change_pct, 2),
        "open": round(open_p, 4),
        "high": round(high_p, 4),
        "low": round(low_p, 4),
        "previous_close": round(prev_close, 4),
        "volume": round(volume, 2),
        "amount": None,
        "turnover_rate": None,
        "market_cap": round(mcap, 2) if (mcap is not None and mcap > 0) else None,
        "pe_ratio": pe_ratio if (pe_ratio is not None and pe_ratio != 0.0) else None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": round(w52_high, 4) if (w52_high is not None and w52_high > 0) else None,
        "fifty_two_week_low": round(w52_low, 4) if (w52_low is not None and w52_low > 0) else None,
        "source": "sina_us_rt",
        "quality_status": quality,
        "updated_at": updated_at,
    }


def fetch_sina_hk_quote(
    ident: Dict[str, str],
    *,
    timeout: float = 6.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch HK equity quote from Sina (`rt_hk{code5}`, 25 fields incl. amount)."""
    if ident.get("market") != "hk_equity":
        raise UpstreamTransportError(f"Sina HK quote only supports hk_equity: {ident.get('canonical')}")
    code5 = _hk_code_5(ident)
    if not code5:
        raise UpstreamTransportError(f"Unsupported Sina HK symbol: {ident.get('canonical')}")

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://hq.sinajs.cn/list=rt_hk{code5}",
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="global_stock_data",
            capability="hk_quote",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina HK quote HTTP {resp.status_code}")

    fields = _parse_sina_quote_line(resp.text("gb18030"))
    if not fields or len(fields) < 19:
        raise UpstreamTransportError(f"Sina HK quote malformed for {code5}")

    price = safe_float(fields[6])
    prev_close = safe_float(fields[3])
    if price is None or price <= 0 or prev_close is None or prev_close <= 0:
        raise UpstreamTransportError(f"Sina HK quote invalid price for {code5}")

    open_p = safe_float(fields[2]) or price
    high_p = max(safe_float(fields[4]) or price, open_p, price)
    low_p = min(safe_float(fields[5]) or price, open_p, price)
    change = safe_float(fields[7])
    if change is None:
        change = price - prev_close
    change_pct = safe_float(fields[8])
    if change_pct is None:
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
    amount = safe_float(fields[11])
    volume = max(0.0, safe_float(fields[12]) or 0.0)
    pe_ratio = safe_float(fields[13])
    w52_high = safe_float(fields[15])
    w52_low = safe_float(fields[16])

    updated_at = datetime.now(timezone.utc).isoformat()
    parsed_ts: Optional[str] = None
    d_str = safe_str(fields[17])
    t_str = safe_str(fields[18])
    if d_str and t_str:
        try:
            dt = datetime.strptime(f"{d_str} {t_str}", "%Y/%m/%d %H:%M").replace(
                tzinfo=ZoneInfo("Asia/Hong_Kong")
            )
            parsed_ts = dt.astimezone(timezone.utc).isoformat()
            updated_at = parsed_ts
        except ValueError:
            parsed_ts = None

    quality = assess_data_quality({"price": price, "updated_at": parsed_ts}, market_type="hk_equity")
    return {
        "symbol": ident["input"],
        "name": safe_str(fields[1]) or safe_str(fields[0]) or ident["canonical"],
        "exchange": default_exchange_for(ident),
        "currency": ident["currency"],
        "price": round(price, 4),
        "change": round(change, 4),
        "change_percent": round(change_pct, 2),
        "open": round(open_p, 4),
        "high": round(high_p, 4),
        "low": round(low_p, 4),
        "previous_close": round(prev_close, 4),
        "volume": round(volume, 2),
        "amount": round(amount, 2) if (amount is not None and amount >= 0.0) else None,
        "turnover_rate": None,
        "market_cap": None,
        "pe_ratio": pe_ratio if (pe_ratio is not None and pe_ratio != 0.0) else None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": round(w52_high, 4) if (w52_high is not None and w52_high > 0) else None,
        "fifty_two_week_low": round(w52_low, 4) if (w52_low is not None and w52_low > 0) else None,
        "source": "sina_hk_rt",
        "quality_status": quality,
        "updated_at": updated_at,
    }


def _eastmoney_secid_candidates(ident: Dict[str, str]) -> List[str]:
    market = ident.get("market")
    if market == "hk_equity":
        code5 = _hk_code_5(ident)
        return [f"116.{code5}"] if code5 else []
    if market == "us_equity":
        canon = (ident.get("canonical") or "").strip().upper()
        if not canon or canon.startswith("^") or "=" in canon:
            return []
        em_sym = canon.replace("-", ".")
        return [f"105.{em_sym}", f"106.{em_sym}", f"107.{em_sym}"]
    return []


def fetch_eastmoney_us_hk_quote(
    ident: Dict[str, str],
    *,
    timeout: float = 6.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch US/HK quote from Eastmoney push2 with precision scaling, amount & turnover_rate."""
    candidates = _eastmoney_secid_candidates(ident)
    if not candidates:
        raise UpstreamTransportError(f"Eastmoney push2 unsupported for {ident.get('canonical')}")

    last_err = "empty response"
    for secid in candidates:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://push2.eastmoney.com/api/qt/stock/get",
                params={
                    "secid": secid,
                    "fields": "f43,f44,f45,f46,f47,f48,f55,f57,f58,f59,f60,f170",
                },
                timeout=timeout,
                source_id="global_stock_data",
                capability="us_hk_fundamentals",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            last_err = f"HTTP {resp.status_code} ({secid})"
            continue
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or data.get("f43") in (None, "-"):
            last_err = f"empty data ({secid})"
            continue

        decimals = int(safe_float(data.get("f59")) or 2)
        scale = float(10 ** max(0, min(6, decimals)))

        def _scaled(key: str) -> Optional[float]:
            v = safe_float(data.get(key))
            if v is None:
                return None
            return v / scale

        price = _scaled("f43")
        prev_close = _scaled("f60")
        if price is None or price <= 0 or prev_close is None or prev_close <= 0:
            last_err = f"invalid price ({secid})"
            continue

        open_p = _scaled("f46") or price
        high_p = max(_scaled("f44") or price, open_p, price)
        low_p = min(_scaled("f45") or price, open_p, price)
        volume = max(0.0, safe_float(data.get("f47")) or 0.0)
        amount = safe_float(data.get("f48"))
        raw_tr = safe_float(data.get("f55"))
        turnover_rate = round(raw_tr, 4) if (raw_tr is not None and raw_tr >= 0.0) else None
        raw_chg_pct = safe_float(data.get("f170"))
        change = price - prev_close
        change_pct = (
            raw_chg_pct / 100.0
            if raw_chg_pct is not None and abs(raw_chg_pct) > 100.0
            else (raw_chg_pct if raw_chg_pct is not None else (change / prev_close * 100.0))
        )

        return {
            "symbol": ident["input"],
            "name": safe_str(data.get("f58")) or ident["canonical"],
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "price": round(price, 4),
            "change": round(change, 4),
            "change_percent": round(change_pct, 2),
            "open": round(open_p, 4),
            "high": round(high_p, 4),
            "low": round(low_p, 4),
            "previous_close": round(prev_close, 4),
            "volume": round(volume, 2),
            "amount": round(amount, 2) if (amount is not None and amount >= 0.0) else None,
            "turnover_rate": turnover_rate,
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "source": "eastmoney_push2",
            "quality_status": QualityStatus.DELAYED,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    raise UpstreamTransportError(f"Eastmoney push2 quote failed for {ident.get('canonical')}: {last_err}")


def fetch_sina_us_daily_bars(
    ident: Dict[str, str],
    count: int = 520,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> BarFetchResult:
    """Fetch US daily OHLCV bars from Sina JSONP (1984+ history)."""
    if ident.get("market") != "us_equity":
        raise UpstreamTransportError(f"Sina US daily bars only supports us_equity: {ident.get('canonical')}")
    ticker = (ident.get("canonical") or "").strip().upper().replace("-", ".")
    if not ticker or ticker.startswith("^") or "=" in ticker:
        raise UpstreamTransportError(f"Unsupported Sina US K-line symbol: {ident.get('canonical')}")

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://stock.finance.sina.com.cn/usstock/api/jsonp.php/var/US_MinKService.getDailyK",
            params={"symbol": ticker, "num": str(max(30, int(count)))},
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="global_stock_data",
            capability="us_hk_bars_toolkit",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina US daily K-line HTTP {resp.status_code}")

    text = resp.text("utf-8")
    m = re.search(r"(\[.+\])", text, re.S)
    if not m:
        raise UpstreamTransportError(f"Sina US daily K-line JSONP missing array for {ticker}")
    raw_rows = json.loads(m.group(1))
    if not isinstance(raw_rows, list) or not raw_rows:
        raise UpstreamTransportError(f"Sina US daily K-line empty for {ticker}")

    bars_raw: List[Dict[str, Any]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            continue
        bar = sanitize_ohlcv_bar(
            str(item.get("d") or "")[:10],
            item.get("o"),
            item.get("h"),
            item.get("l"),
            item.get("c"),
            item.get("v"),
        )
        if bar is not None:
            bars_raw.append(bar)

    validation = validate_bar_series(
        bars_raw,
        market=ident["market"],
        interval="1d",
        timezone_name=ident["timezone"],
        require_closed=False,
    )
    if not validation.valid_bars:
        raise UpstreamTransportError(f"Sina US daily K-line zero valid bars for {ticker}")
    return BarFetchResult(
        bars=validation.valid_bars,
        source="sina_us_daily",
        adjustment_mode="unadjusted",
        meta=validation.metadata(),
    )


def fetch_tencent_hk_bars(
    ident: Dict[str, str],
    interval: str = "1d",
    count: int = 520,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> BarFetchResult:
    """Fetch HK daily/week/month (qfq) or intraday (m5..m60) bars via 3-host Tencent failover."""
    if ident.get("market") != "hk_equity":
        raise UpstreamTransportError(f"Tencent HK toolkit bars only supports hk_equity: {ident.get('canonical')}")
    code5 = _hk_code_5(ident)
    if not code5:
        raise UpstreamTransportError(f"Unsupported HK symbol: {ident.get('canonical')}")
    tc_code = f"hk{code5}"
    iv = (interval or "1d").strip().lower()

    if iv in ("1d", "1wk", "1mo", "day", "week", "month"):
        period_key = {"1d": "day", "day": "day", "1wk": "week", "week": "week", "1mo": "month", "month": "month"}[iv]
        resp = request_tencent_kline(
            "/appstock/app/fqkline/get",
            {"param": f"{tc_code},{period_key},,,{max(20, int(count))},qfq"},
            source_id="global_stock_data",
            capability="us_hk_bars_toolkit",
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        payload = resp.json()
        node = ((payload.get("data") or {}).get(tc_code)) if isinstance(payload, dict) else None
        if not isinstance(node, dict):
            raise UpstreamTransportError(f"Tencent HK kline empty node for {tc_code}")
        raw_rows = node.get(f"qfq{period_key}") or node.get(period_key) or []
        adj_mode = "qfq" if node.get(f"qfq{period_key}") else "unadjusted"
        norm_iv = {"day": "1d", "week": "1wk", "month": "1mo"}[period_key]
    else:
        m_key = {"1m": "m1", "5m": "m5", "15m": "m15", "30m": "m30", "60m": "m60", "1h": "m60"}.get(iv)
        if not m_key:
            raise UpstreamTransportError(f"Unsupported HK intraday interval: {interval}")
        resp = request_tencent_kline(
            "/appstock/app/kline/mkline",
            {"param": f"{tc_code},{m_key},,{max(20, int(count))}"},
            source_id="global_stock_data",
            capability="us_hk_bars_toolkit",
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        payload = resp.json()
        node = ((payload.get("data") or {}).get(tc_code)) if isinstance(payload, dict) else None
        if not isinstance(node, dict):
            raise UpstreamTransportError(f"Tencent HK mkline empty node for {tc_code}")
        raw_rows = node.get(m_key) or []
        adj_mode = "unadjusted"
        norm_iv = "60m" if m_key == "m60" else iv

    bars_raw: List[Dict[str, Any]] = []
    for r in raw_rows:
        if not isinstance(r, (list, tuple)) or len(r) < 6:
            continue
        raw_dt = str(r[0]).strip()
        if len(raw_dt) == 12 and raw_dt.isdigit():
            raw_dt = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]} {raw_dt[8:10]}:{raw_dt[10:12]}"
        else:
            raw_dt = raw_dt[:10]
        intraday_row = len(raw_dt) > 10
        bar = sanitize_ohlcv_bar(
            raw_dt,
            r[1],
            r[3],
            r[4],
            r[2],
            r[5],
            volume_multiplier=1.0,
            intraday=intraday_row,
        )
        if bar is not None:
            if len(r) > 8:
                raw_amt = safe_float(r[8])
                if raw_amt is not None and raw_amt >= 0.0:
                    bar["amount"] = round(raw_amt, 4)
            bars_raw.append(bar)

    validation = validate_bar_series(
        bars_raw,
        market=ident["market"],
        interval=norm_iv,
        timezone_name=ident["timezone"],
        require_closed=False,
    )
    if not validation.valid_bars:
        raise UpstreamTransportError(f"Tencent HK toolkit kline zero valid bars for {tc_code}")
    return BarFetchResult(
        bars=validation.valid_bars,
        source="tencent_hk_toolkit",
        adjustment_mode=adj_mode,
        meta=validation.metadata(),
    )


def fetch_eastmoney_us_hk_fundamentals(
    ident: Dict[str, str],
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch US/HK audited core financial indicators from Eastmoney GMAININDICATOR with PIT date."""
    market = ident.get("market")
    if market == "us_equity":
        report_name = "RPT_USF10_FN_GMAININDICATOR"
        sym = (ident.get("canonical") or "").strip().upper().replace("-", ".")
        secucode_candidates = [f"{sym}.O", f"{sym}.N", f"{sym}.A"]
    elif market == "hk_equity":
        report_name = "RPT_HKF10_FN_GMAININDICATOR"
        code5 = _hk_code_5(ident)
        secucode_candidates = [f"{code5}.HK"] if code5 else []
    else:
        raise UpstreamTransportError(f"Eastmoney GMAININDICATOR unsupported market: {market}")

    last_err = "no rows"
    for secucode in secucode_candidates:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://datacenter-web.eastmoney.com/api/data/v1/get",
                params={
                    "reportName": report_name,
                    "columns": "ALL",
                    "filter": f'(SECUCODE="{secucode}")',
                    "pageNumber": "1",
                    "pageSize": "4",
                    "sortColumns": "REPORT_DATE",
                    "sortTypes": "-1",
                },
                timeout=timeout,
                source_id="global_stock_data",
                capability="us_hk_fundamentals",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            last_err = f"HTTP {resp.status_code} ({secucode})"
            continue
        payload = resp.json()
        rows = ((payload.get("result") or {}).get("data")) if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not rows:
            last_err = f"empty rows ({secucode})"
            continue
        row = rows[0] if isinstance(rows[0], dict) else {}
        if not row:
            continue

        def _pct_to_ratio(keys: Sequence[str]) -> Optional[float]:
            for k in keys:
                val = safe_float(row.get(k))
                if val is not None:
                    return round(val / 100.0, 6)
            return None

        def _first_num(keys: Sequence[str]) -> Optional[float]:
            for k in keys:
                val = safe_float(row.get(k))
                if val is not None:
                    return round(val, 4)
            return None

        disclosed_raw = safe_str(row.get("NOTICE_DATE")) or safe_str(row.get("REPORT_DATE"))
        disclosed_iso: Optional[str] = None
        if disclosed_raw:
            disclosed_iso = f"{disclosed_raw[:10]}T00:00:00Z"

        return {
            "name": safe_str(row.get("SECURITY_NAME_ABBR")) or ident["canonical"],
            "roe": _pct_to_ratio(("ROE_AVG", "ROE_WEIGHT", "ROE")),
            "gross_margin": _pct_to_ratio(("GROSS_PROFIT_RATIO", "XSMLL")),
            "operating_margin": _pct_to_ratio(("OPERATING_PROFIT_RATIO", "NET_PROFIT_RATIO")),
            "revenue_growth_yoy": _pct_to_ratio(("OPERATE_INCOME_YOY", "TOTALOPERATEREVETZ")),
            "earnings_growth_yoy": _pct_to_ratio(("PARENT_HOLDER_NETPROFIT_YOY", "NETPROFIT_YOY")),
            "debt_to_equity": _first_num(("DEBT_ASSET_RATIO",)),
            "current_ratio": _first_num(("CURRENT_RATIO",)),
            "total_revenue": _first_num(("OPERATE_INCOME", "TOTAL_OPERATE_INCOME")),
            "net_income": _first_num(("PARENT_HOLDER_NETPROFIT", "HOLDER_PROFIT")),
            "operating_cash_flow": _first_num(("OPERATE_CASH_FLOW", "NETCASH_OPERATE")),
            "report_date": (safe_str(row.get("REPORT_DATE")) or "")[:10] or None,
            "disclosed_at_utc": disclosed_iso,
            "available_at_utc": disclosed_iso,
            "source": "eastmoney_gmain",
        }

    raise UpstreamTransportError(
        f"Eastmoney GMAININDICATOR failed for {ident.get('canonical')}: {last_err}"
    )


def fetch_cboe_vix_term_structure(
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch CBOE VIX term structure (VIX9D, VIX, VIX3M, VIX6M, VIX1Y) from CBOE CDN."""
    points: Dict[str, Optional[float]] = {}
    dates: Dict[str, Optional[str]] = {}
    errors: List[str] = []

    for idx_name, key in _VIX_TERM_INDICES:
        url = f"https://cdn.cboe.com/api/global/us_indices/daily_prices/{idx_name}_History.csv"
        try:
            resp = execute_request(
                HttpRequestSpec(
                    method="GET",
                    url=url,
                    timeout=timeout,
                    source_id="global_stock_data",
                    capability="cboe_vol_options",
                ),
                executor=executor,
                environment=environment,
            )
            if resp.status_code != 200:
                errors.append(f"{idx_name}:HTTP {resp.status_code}")
                points[key] = None
                dates[key] = None
                continue
            reader = csv.DictReader(io.StringIO(resp.text("utf-8")))
            last_close: Optional[float] = None
            last_date: Optional[str] = None
            for row in reader:
                raw_c = row.get("CLOSE") or row.get("Close") or row.get(idx_name)
                c_val = safe_float(raw_c)
                raw_d = (row.get("DATE") or row.get("Date") or "").strip()
                if c_val is None or c_val <= 0 or not raw_d:
                    continue
                iso_d = raw_d[:10]
                if "/" in raw_d:
                    try:
                        iso_d = datetime.strptime(raw_d, "%m/%d/%Y").strftime("%Y-%m-%d")
                    except ValueError:
                        iso_d = raw_d[:10]
                last_close = round(c_val, 2)
                last_date = iso_d
            points[key] = last_close
            dates[key] = last_date
        except Exception as exc:
            if type(exc).__name__ == "SourceAccessDenied":
                raise
            errors.append(f"{idx_name}:{type(exc).__name__}")
            points[key] = None
            dates[key] = None

    vix = points.get("vix")
    vix9d = points.get("vix9d")
    vix3m = points.get("vix3m")
    vix6m = points.get("vix6m")
    vix1y = points.get("vix1y")

    spread_3m = round(vix3m - vix, 2) if (vix is not None and vix3m is not None) else None
    ratio_9d = round(vix9d / vix, 4) if (vix9d is not None and vix is not None and vix > 0) else None

    ordered = [v for v in (vix9d, vix, vix3m, vix6m, vix1y) if v is not None]
    if len(ordered) < 2 or vix is None or vix3m is None:
        structure = "unavailable"
        structure_zh = "波动率期限结构暂不可用"
    elif vix < vix3m and (vix6m is None or vix3m <= vix6m):
        structure = "contango"
        structure_zh = "正常升水（Contango，远月高于近月，恐慌可控）"
    elif vix > vix3m and (vix9d is None or vix9d >= vix):
        structure = "backwardation"
        structure_zh = "倒挂贴水（Backwardation，短期避险情绪高涨）"
    else:
        structure = "mixed"
        structure_zh = "震荡过渡（期限结构分化）"

    available = vix is not None
    return {
        "available": available,
        "structure": structure,
        "structure_zh": structure_zh,
        "vix9d": vix9d,
        "vix": vix,
        "vix3m": vix3m,
        "vix6m": vix6m,
        "vix1y": vix1y,
        "vix3m_minus_vix": spread_3m,
        "vix9d_to_vix_ratio": ratio_9d,
        "as_of_date": dates.get("vix") or next((d for d in dates.values() if d), None),
        "dates": dates,
        "source": "cboe_cdn",
        "errors": errors,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _parse_occ_option_symbol(raw_opt: str) -> Optional[Tuple[str, str, float]]:
    m = _OCC_OPTION_RE.match((raw_opt or "").strip().upper())
    if not m:
        return None
    _, yymmdd, cp, strike_raw = m.groups()
    exp_iso = f"20{yymmdd[:2]}-{yymmdd[2:4]}-{yymmdd[4:6]}"
    strike = int(strike_raw) / 1000.0
    return exp_iso, cp, strike


def fetch_cboe_delayed_options_chain(
    symbol: str,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Tuple[Optional[str], Optional[float], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Fetch CBOE delayed options chain (with Greeks) compatible with options_wall.analyze_options_chain."""
    from services.options_wall import select_main_expiration

    clean = symbol.strip().upper().lstrip("^")
    candidates = [f"{clean}.json", f"_{clean}.json"]
    payload: Optional[Dict[str, Any]] = None
    last_err = "no response"

    for fname in candidates:
        url = f"https://cdn.cboe.com/api/global/delayed_quotes/options/{fname}"
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=url,
                timeout=timeout,
                source_id="global_stock_data",
                capability="cboe_vol_options",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            last_err = f"HTTP {resp.status_code} ({fname})"
            continue
        parsed = resp.json()
        if isinstance(parsed, dict) and isinstance(parsed.get("data"), dict):
            payload = parsed["data"]
            break
        last_err = f"malformed payload ({fname})"

    if payload is None:
        raise UpstreamTransportError(f"CBOE delayed options unavailable for {symbol}: {last_err}")

    spot = safe_float(payload.get("current_price")) or safe_float(payload.get("close"))
    raw_options = payload.get("options") or []
    if not isinstance(raw_options, list) or not raw_options:
        return None, spot, [], []

    by_exp: Dict[str, Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]] = {}
    for row in raw_options:
        if not isinstance(row, dict):
            continue
        parsed_occ = _parse_occ_option_symbol(str(row.get("option") or ""))
        if parsed_occ is None:
            continue
        exp_iso, cp, strike = parsed_occ
        item = {
            "contractSymbol": row.get("option"),
            "strike": strike,
            "volume": safe_float(row.get("volume")) or 0.0,
            "openInterest": safe_float(row.get("open_interest")) or 0.0,
            "lastPrice": safe_float(row.get("last_trade_price")) or 0.0,
            "bid": safe_float(row.get("bid")) or 0.0,
            "ask": safe_float(row.get("ask")) or 0.0,
            "impliedVolatility": safe_float(row.get("iv")) or 0.0,
            "delta": safe_float(row.get("delta")),
            "gamma": safe_float(row.get("gamma")),
            "theta": safe_float(row.get("theta")),
            "vega": safe_float(row.get("vega")),
        }
        calls_list, puts_list = by_exp.setdefault(exp_iso, ([], []))
        if cp == "C":
            calls_list.append(item)
        else:
            puts_list.append(item)

    if not by_exp:
        return None, spot, [], []
    selected_exp = select_main_expiration(sorted(by_exp.keys()))
    if not selected_exp or selected_exp not in by_exp:
        selected_exp = sorted(by_exp.keys())[0]
    calls, puts = by_exp[selected_exp]
    return selected_exp, spot, calls, puts


def normalize_finra_symbol(symbol: str) -> str:
    """Normalize US ticker to FINRA Reg SHO daily file symbol (e.g. BRK.B / BRK-B -> BRKB)."""
    return symbol.strip().upper().replace(".", "").replace("-", "")


def fetch_finra_regsho_short_volume(
    symbol: str,
    trade_date: Optional[date] = None,
    *,
    max_lookback_days: int = 5,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch FINRA Reg SHO daily short volume ratio (`CNMSshvol{YYYYMMDD}.txt`)."""
    target_sym = normalize_finra_symbol(symbol)
    if not target_sym:
        raise UpstreamTransportError("Empty symbol for FINRA Reg SHO")

    start_d = trade_date or datetime.now(_ET_TZ).date()
    checked_dates: List[str] = []

    for offset in range(max(1, int(max_lookback_days))):
        d = start_d - timedelta(days=offset)
        if d.weekday() >= 5 and trade_date is None:
            continue
        ymd = d.strftime("%Y%m%d")
        checked_dates.append(ymd)
        url = f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt"
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=url,
                timeout=timeout,
                source_id="global_stock_data",
                capability="finra_short_volume",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            if trade_date is not None:
                break
            continue

        lines = resp.text("utf-8").splitlines()
        for line in lines[1:]:
            parts = line.strip().split("|")
            if len(parts) < 5:
                continue
            if parts[1].strip().upper() != target_sym:
                continue
            short_vol = safe_float(parts[2])
            exempt_vol = safe_float(parts[3])
            total_vol = safe_float(parts[4])
            if short_vol is None or total_vol is None or total_vol <= 0:
                continue
            ratio = round(short_vol / total_vol, 6)
            return {
                "symbol": symbol.strip().upper(),
                "finra_symbol": target_sym,
                "available": True,
                "trade_date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}",
                "short_volume": round(short_vol, 2),
                "short_exempt_volume": round(exempt_vol, 2) if exempt_vol is not None else 0.0,
                "total_volume": round(total_vol, 2),
                "short_ratio": ratio,
                "short_ratio_pct": round(ratio * 100.0, 2),
                "market": parts[5].strip() if len(parts) > 5 else "CNMS",
                "source": "finra_regsho",
                "note_zh": "当日做空成交量占比（非做空总仓位/Short Interest，仅供研究复盘参考）。",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }

    return {
        "symbol": symbol.strip().upper(),
        "finra_symbol": target_sym,
        "available": False,
        "trade_date": None,
        "short_volume": None,
        "short_exempt_volume": None,
        "total_volume": None,
        "short_ratio": None,
        "short_ratio_pct": None,
        "market": "CNMS",
        "source": "finra_regsho",
        "checked_dates": checked_dates,
        "note_zh": "最近交易日 FINRA Reg SHO 文件中暂未匹配到该标的数据。",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_bls_us_macro_latest(
    *,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch 23 core US macro series in a single BLS Public API v1 batch call."""
    now_utc = datetime.now(timezone.utc)
    ey = int(end_year or now_utc.year)
    sy = int(start_year or max(2015, ey - 2))
    series_ids = [item[0] for item in BLS_CORE_SERIES]
    meta_by_id = {sid: (slug, label_zh, unit) for sid, slug, label_zh, unit in BLS_CORE_SERIES}

    resp = execute_request(
        HttpRequestSpec(
            method="POST",
            url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
            json_body={
                "seriesid": series_ids,
                "startyear": str(sy),
                "endyear": str(ey),
            },
            headers={"Content-Type": "application/json"},
            timeout=timeout,
            source_id="global_stock_data",
            capability="us_macro",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"BLS Public API HTTP {resp.status_code}")

    payload = resp.json()
    if not isinstance(payload, dict) or payload.get("status") != "REQUEST_SUCCEEDED":
        raise UpstreamTransportError(f"BLS API status={payload.get('status') if isinstance(payload, dict) else 'invalid'}")

    series_rows = ((payload.get("Results") or {}).get("series")) or []
    indicators: Dict[str, Dict[str, Any]] = {}
    for s_obj in series_rows:
        if not isinstance(s_obj, dict):
            continue
        sid = str(s_obj.get("seriesID") or "").strip()
        if sid not in meta_by_id:
            continue
        slug, label_zh, unit = meta_by_id[sid]
        data_pts = s_obj.get("data") or []
        valid_pts: List[Tuple[str, str, float]] = []
        for pt in data_pts:
            if not isinstance(pt, dict):
                continue
            period = str(pt.get("period") or "").strip()
            if period == "M13":
                continue
            val = safe_float(pt.get("value"))
            yr = str(pt.get("year") or "").strip()
            if val is None or not yr:
                continue
            valid_pts.append((yr, period, val))
        if not valid_pts:
            continue
        valid_pts.sort(key=lambda x: (x[0], x[1]), reverse=True)
        latest_yr, latest_period, latest_val = valid_pts[0]
        prev_val = valid_pts[1][2] if len(valid_pts) > 1 else None
        mom_change = round(latest_val - prev_val, 4) if prev_val is not None else None
        mom_pct = (
            round((latest_val - prev_val) / prev_val * 100.0, 2)
            if (prev_val is not None and prev_val != 0.0)
            else None
        )
        indicators[slug] = {
            "series_id": sid,
            "slug": slug,
            "label_zh": label_zh,
            "unit": unit,
            "value": round(latest_val, 4),
            "previous_value": round(prev_val, 4) if prev_val is not None else None,
            "change": mom_change,
            "change_pct": mom_pct,
            "year": latest_yr,
            "period": latest_period,
        }

    retrieved_at = now_utc.isoformat()
    return {
        "available": bool(indicators),
        "series_count": len(indicators),
        "indicators": indicators,
        "retrieved_at": retrieved_at,
        "citation": BLS_CITATION_DISCLAIMER,
        "source": "bls_public_api_v1",
    }


def _unfold_ics_lines(raw_text: str) -> List[str]:
    out: List[str] = []
    for line in raw_text.replace("\r\n", "\n").split("\n"):
        if line.startswith((" ", "\t")) and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _classify_bls_event(summary: str) -> Tuple[str, str, str]:
    s = summary.lower()
    if "consumer price index" in s:
        return "CPI", "美国 CPI 消费者物价指数", "HIGH"
    if "employment situation" in s:
        return "NFP", "美国非农就业与失业率", "HIGH"
    if "producer price index" in s:
        return "PPI", "美国 PPI 生产者物价指数", "HIGH"
    if "job openings and labor turnover" in s or "jolts" in s:
        return "JOLTS", "美国 JOLTS 职位空缺", "MEDIUM"
    if "employment cost index" in s:
        return "ECI", "美国雇佣成本指数 (ECI)", "MEDIUM"
    return "MACRO_BLS", f"美国劳工部公布：{summary.strip()}", "MEDIUM"


def fetch_bls_release_calendar(
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Parse official BLS iCalendar (`bls.ics`) release schedule into UTC event dicts."""
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://www.bls.gov/schedule/news_release/bls.ics",
            timeout=timeout,
            source_id="global_stock_data",
            capability="us_macro",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"BLS calendar ICS HTTP {resp.status_code}")

    lines = _unfold_ics_lines(resp.text("utf-8"))
    events: List[Dict[str, Any]] = []
    in_event = False
    cur: Dict[str, str] = {}

    for line in lines:
        stripped = line.strip()
        if stripped == "BEGIN:VEVENT":
            in_event = True
            cur = {}
            continue
        if stripped == "END:VEVENT":
            in_event = False
            summary = cur.get("SUMMARY", "").strip()
            dt_key = next((k for k in cur if k.startswith("DTSTART")), "")
            raw_dt = cur.get(dt_key, "").strip()
            if summary and raw_dt:
                dt_utc: Optional[datetime] = None
                try:
                    if raw_dt.endswith("Z"):
                        dt_utc = datetime.strptime(raw_dt, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                    elif "T" in raw_dt:
                        dt_local = datetime.strptime(raw_dt[:15], "%Y%m%dT%H%M%S").replace(tzinfo=_ET_TZ)
                        dt_utc = dt_local.astimezone(timezone.utc)
                    elif len(raw_dt) == 8 and raw_dt.isdigit():
                        dt_local = datetime.strptime(raw_dt, "%Y%m%d").replace(hour=8, minute=30, tzinfo=_ET_TZ)
                        dt_utc = dt_local.astimezone(timezone.utc)
                except ValueError:
                    dt_utc = None
                if dt_utc is not None:
                    code, title_zh, impact = _classify_bls_event(summary)
                    events.append(
                        {
                            "event_code": code,
                            "title": summary,
                            "title_zh": title_zh,
                            "country": "USD",
                            "impact": impact,
                            "scheduled_utc": dt_utc.isoformat(),
                            "source": "bls_ics",
                        }
                    )
            cur = {}
            continue
        if in_event and ":" in line:
            key, val = line.split(":", 1)
            cur[key.strip().upper()] = val.strip()

    events.sort(key=lambda item: item["scheduled_utc"])
    return events


def is_finite_non_negative(value: Any) -> bool:
    v = safe_float(value)
    return v is not None and math.isfinite(v) and v >= 0.0
