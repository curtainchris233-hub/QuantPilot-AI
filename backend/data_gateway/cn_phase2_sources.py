"""Phase 2 China A-Share Expansion Sources adapted from a-stock-data v3.10.5 (M7).

Covers:
- Limit-up / broken-limit / limit-down / yesterday-limit-up 4 pools & sentiment ladder
- Market-wide & per-stock dragon-tiger board (TOP5 buy/sell seats + institutional net)
- Convertible bonds full table with Beijing-date status & real-time premium ratio
- Domestic commodity/index futures realtime & daily K-lines (all 6 exchanges incl. DCE),
  FTSE China A50 futures, and Shanghai Gold Exchange (SGE) daily spot
- SZSE CNINFO IRM (互动易) & SSE e-Interaction (上证e互动) investor Q&A.
"""

from __future__ import annotations

import html as _html
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from data_gateway.cn_sources import normalize_cn_code
from data_gateway.providers import safe_float, safe_str
from data_gateway.transport import (
    HttpRequestSpec,
    RawExecutor,
    UpstreamTransportError,
    execute_request,
)

_BJT = ZoneInfo("Asia/Shanghai")
_SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/"}
_EM_QUOTE_HEADERS = {"Referer": "https://quote.eastmoney.com/"}

_ZTB_UT = "7eea3edcaed734bea9cbfc24409ed989"
_LIMIT_POOL_SPECS: Dict[str, Tuple[str, str]] = {
    "zt": ("getTopicZTPool", "fbt:asc"),
    "zb": ("getTopicZBPool", "fbt:asc"),
    "dt": ("getTopicDTPool", "fund:asc"),
    "yzt": ("getYesterdayZTPool", "zs:desc"),
}

_CB_QUOTES = (
    "f2~01~CONVERT_STOCK_CODE~CONVERT_STOCK_PRICE,"
    "f235~10~SECURITY_CODE~TRANSFER_PRICE,"
    "f236~10~SECURITY_CODE~TRANSFER_VALUE,"
    "f2~10~SECURITY_CODE~CURRENT_BOND_PRICE,"
    "f237~10~SECURITY_CODE~TRANSFER_PREMIUM_RATIO"
)

_CFFEX_SINA_PRODUCTS = frozenset({"IF", "IH", "IC", "IM", "TS", "TF", "T", "TL"})
_FUT_CODE_RE = re.compile(r"^[A-Za-z]{1,2}\d{1,4}$")

_SSE_E_BASE = "https://sns.sseinfo.com"
_SSE_LOCK = threading.Lock()
_SSE_UID_CACHE: Dict[str, str] = {}
_SSE_COMPANY_PAGES: Dict[int, List[Tuple[str, str]]] = {}
_SSE_COMPANY_END = "没有任何上市公司的信息"
_SSE_EMPTY_NOTE = re.compile(r'class="m_feed_note"[^>]*>[^<]*(暂无|暂时没有)[^<]*<')
_SSE_ABS_TIME = re.compile(r"(\d{4})\s*[年\-/]\s*(\d{1,2})\s*[月\-/]\s*(\d{1,2})\s*日?\s*(\d{1,2}):(\d{2})")
_SSE_DAY_WORD_TIME = re.compile(r"^(今天|昨天|前天)\s*(\d{1,2}):(\d{2})$")
_SSE_MONTH_DAY_TIME = re.compile(r"^(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})$")
_SSE_AGO_TIME = re.compile(r"^(\d+)\s*(秒|分钟|小时|天)前$")
_SSE_CLOCK_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")
_SSE_DAY_WORD = {"今天": 0, "昨天": 1, "前天": 2}
_SSE_AGO_UNIT = {"秒": "seconds", "分钟": "minutes", "小时": "hours", "天": "days"}
_SSE_KIND_CODE = {"answered": 11, "questions": 10}


def reset_cn_phase2_caches() -> None:
    """Clear in-memory SSE e-interaction uid/page caches (for tests)."""
    with _SSE_LOCK:
        _SSE_UID_CACHE.clear()
        _SSE_COMPANY_PAGES.clear()


def _bjt_today_iso() -> str:
    return datetime.now(_BJT).date().isoformat()


def _bjt_today_ymd() -> str:
    return datetime.now(_BJT).strftime("%Y%m%d")


def _fmt_zt_time(raw_val: Any) -> str:
    if raw_val in (None, "", 0, "0"):
        return ""
    s = str(int(float(raw_val))).zfill(6)
    return f"{s[0:2]}:{s[2:4]}:{s[4:6]}"


def _em_day(val: Any) -> Optional[str]:
    text = safe_str(val)
    if not text or len(text) < 10:
        return None
    d = text[:10]
    return d if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else None


def _fut_price(val: Any) -> Optional[float]:
    num = safe_float(val)
    if num is None or num == 0.0:
        return None
    return round(num, 4)


def _em_datacenter_query(
    report_name: str,
    *,
    filter_str: str = "",
    sort_columns: str = "",
    sort_types: str = "",
    page_size: int = 200,
    extra_params: Optional[Dict[str, str]] = None,
    capability: str,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    params: Dict[str, str] = {
        "reportName": report_name,
        "columns": "ALL",
        "pageNumber": "1",
        "pageSize": str(page_size),
    }
    if filter_str:
        params["filter"] = filter_str
    if sort_columns:
        params["sortColumns"] = sort_columns
    if sort_types:
        params["sortTypes"] = sort_types
    if extra_params:
        params.update(extra_params)

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://datacenter-web.eastmoney.com/api/data/v1/get",
            params=params,
            timeout=timeout,
            source_id="a_stock_data",
            capability=capability,
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Eastmoney datacenter {report_name} HTTP {resp.status_code}")
    payload = resp.json()
    if not isinstance(payload, dict):
        raise UpstreamTransportError(f"Eastmoney datacenter {report_name} returned non-object payload")
    result = payload.get("result")
    if result is None:
        return []
    rows = result.get("data") if isinstance(result, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def fetch_cn_limit_pool(
    pool_type: str,
    trade_date_ymd: Optional[str] = None,
    *,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch one Eastmoney limit-board pool (`zt` / `zb` / `dt` / `yzt`) for YYYYMMDD."""
    kind = (pool_type or "zt").strip().lower()
    if kind not in _LIMIT_POOL_SPECS:
        raise ValueError(f"Unsupported limit pool_type: {pool_type!r}; expected zt/zb/dt/yzt")
    ymd = (trade_date_ymd or _bjt_today_ymd()).replace("-", "").strip()
    if len(ymd) != 8 or not ymd.isdigit():
        raise ValueError(f"Invalid trade_date_ymd: {trade_date_ymd!r}")

    endpoint, sort_expr = _LIMIT_POOL_SPECS[kind]
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://push2ex.eastmoney.com/{endpoint}",
            params={
                "ut": _ZTB_UT,
                "dpt": "wz.ztzt",
                "Pageindex": "0",
                "pagesize": "10000",
                "sort": sort_expr,
                "date": ymd,
            },
            headers=_EM_QUOTE_HEADERS,
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_limit_pools",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Eastmoney {endpoint} HTTP {resp.status_code}")

    payload = resp.json()
    pool = ((payload.get("data") or {}).get("pool")) if isinstance(payload, dict) else None
    if not isinstance(pool, list):
        return []

    out: List[Dict[str, Any]] = []
    for p in pool:
        if not isinstance(p, dict):
            continue
        raw_p = safe_float(p.get("p"))
        price = round(raw_p / 1000.0, 4) if raw_p is not None else None
        zttj = p.get("zttj") if isinstance(p.get("zttj"), dict) else {}
        zt_stat = f"{zttj.get('days', '?')}天{zttj.get('ct', '?')}板" if zttj else ""
        base_item: Dict[str, Any] = {
            "code": safe_str(p.get("c")) or "",
            "name": safe_str(p.get("n")) or "",
            "price": price,
            "pct": round(safe_float(p.get("zdp")) or 0.0, 2),
            "turnover": round(safe_float(p.get("hs")) or 0.0, 2),
            "industry": safe_str(p.get("hybk")) or "",
        }
        if kind == "zt":
            base_item.update(
                {
                    "amount": safe_float(p.get("amount")),
                    "float_cap": safe_float(p.get("ltsz")),
                    "limit_days": int(safe_float(p.get("lbc")) or 1),
                    "first_seal": _fmt_zt_time(p.get("fbt")),
                    "last_seal": _fmt_zt_time(p.get("lbt")),
                    "seal_fund": safe_float(p.get("fund")),
                    "break_times": int(safe_float(p.get("zbc")) or 0),
                    "zt_stat": zt_stat,
                }
            )
        elif kind == "zb":
            raw_ztp = safe_float(p.get("ztp"))
            base_item.update(
                {
                    "limit_price": round(raw_ztp / 1000.0, 4) if raw_ztp is not None else None,
                    "first_seal": _fmt_zt_time(p.get("fbt")),
                    "break_times": int(safe_float(p.get("zbc")) or 0),
                    "amplitude": round(safe_float(p.get("zf")) or 0.0, 2),
                    "speed": round(safe_float(p.get("zs")) or 0.0, 2),
                    "zt_stat": zt_stat,
                }
            )
        elif kind == "dt":
            base_item.update(
                {
                    "pe": safe_float(p.get("pe")),
                    "seal_fund": safe_float(p.get("fund")),
                    "last_seal": _fmt_zt_time(p.get("lbt")),
                    "board_amount": safe_float(p.get("fba")),
                    "dt_days": int(safe_float(p.get("days")) or 1),
                    "open_times": int(safe_float(p.get("oc")) or 0),
                }
            )
        else:
            base_item.update(
                {
                    "amplitude": round(safe_float(p.get("zf")) or 0.0, 2),
                    "speed": round(safe_float(p.get("zs")) or 0.0, 2),
                    "y_first_seal": _fmt_zt_time(p.get("yfbt")),
                    "y_limit_days": int(safe_float(p.get("ylbc")) or 1),
                    "zt_stat": zt_stat,
                }
            )
        out.append(base_item)
    return out


def fetch_cn_limit_up_sentiment(
    trade_date_ymd: Optional[str] = None,
    *,
    include_pools: bool = False,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute A-share limit-up sentiment thermometer across all 4 Eastmoney pools."""
    ymd = (trade_date_ymd or _bjt_today_ymd()).replace("-", "").strip()
    iso_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}" if len(ymd) == 8 else ymd

    zt = fetch_cn_limit_pool("zt", ymd, timeout=timeout, executor=executor, environment=environment)
    zb = fetch_cn_limit_pool("zb", ymd, timeout=timeout, executor=executor, environment=environment)
    dt = fetch_cn_limit_pool("dt", ymd, timeout=timeout, executor=executor, environment=environment)
    yzt = fetch_cn_limit_pool("yzt", ymd, timeout=timeout, executor=executor, environment=environment)

    ladder_int: Dict[int, int] = {}
    for row in zt:
        days = int(row.get("limit_days") or 1)
        ladder_int[days] = ladder_int.get(days, 0) + 1

    zt_n, zb_n, dt_n, yzt_n = len(zt), len(zb), len(dt), len(yzt)
    break_rate = round(zb_n / (zt_n + zb_n) * 100.0, 1) if (zt_n + zb_n) > 0 else 0.0
    promoted = sum(1 for row in yzt if (safe_float(row.get("pct")) or 0.0) >= 9.8)
    promotion_rate = round(promoted / yzt_n * 100.0, 1) if yzt_n > 0 else None
    max_height = max(ladder_int.keys(), default=0)

    result: Dict[str, Any] = {
        "available": (zt_n + zb_n + dt_n + yzt_n) > 0,
        "date": iso_date,
        "zt_count": zt_n,
        "zb_count": zb_n,
        "dt_count": dt_n,
        "yzt_count": yzt_n,
        "break_rate_pct": break_rate,
        "promotion_rate_pct": promotion_rate,
        "max_height": max_height,
        "ladder": {str(k): ladder_int[k] for k in sorted(ladder_int)},
        "source": "eastmoney_limit_pools",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if include_pools:
        result["pools"] = {"zt": zt, "zb": zb, "dt": dt, "yzt": yzt}
    return result


def fetch_cn_daily_dragon_tiger(
    trade_date: Optional[str] = None,
    min_net_buy_wan: Optional[float] = None,
    *,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch market-wide A-share dragon-tiger board ranked by net buy (10k CNY)."""
    d_str = (trade_date or _bjt_today_iso()).strip()[:10]
    rows = _em_datacenter_query(
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        filter_str=f"(TRADE_DATE>='{d_str}')(TRADE_DATE<='{d_str}')",
        sort_columns="BILLBOARD_NET_AMT",
        sort_types="-1",
        page_size=500,
        capability="a_dragon_tiger",
        timeout=timeout,
        executor=executor,
        environment=environment,
    )
    if not rows:
        return {
            "available": False,
            "date": d_str,
            "total_records": 0,
            "stocks": [],
            "source": "eastmoney_dragon_tiger",
            "note_zh": "当日暂无龙虎榜数据（非交易日或盘后尚未更新）。",
        }

    actual_date = _em_day(rows[0].get("TRADE_DATE")) or d_str
    stocks: List[Dict[str, Any]] = []
    for row in rows:
        net_buy = (safe_float(row.get("BILLBOARD_NET_AMT")) or 0.0) / 10000.0
        if min_net_buy_wan is not None and net_buy < float(min_net_buy_wan):
            continue
        stocks.append(
            {
                "code": safe_str(row.get("SECURITY_CODE")) or "",
                "name": safe_str(row.get("SECURITY_NAME_ABBR")) or "",
                "reason": safe_str(row.get("EXPLANATION")) or "",
                "close": safe_float(row.get("CLOSE_PRICE")),
                "change_pct": round(safe_float(row.get("CHANGE_RATE")) or 0.0, 2),
                "net_buy_wan": round(net_buy, 1),
                "buy_wan": round((safe_float(row.get("BILLBOARD_BUY_AMT")) or 0.0) / 10000.0, 1),
                "sell_wan": round((safe_float(row.get("BILLBOARD_SELL_AMT")) or 0.0) / 10000.0, 1),
                "turnover_pct": round(safe_float(row.get("TURNOVERRATE")) or 0.0, 2),
            }
        )
    return {
        "available": True,
        "date": actual_date,
        "total_records": len(stocks),
        "stocks": stocks,
        "source": "eastmoney_dragon_tiger",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_cn_symbol_dragon_tiger(
    symbol: str,
    trade_date: Optional[str] = None,
    lookback_days: int = 30,
    *,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch per-stock dragon-tiger appearances, TOP5 buy/sell seats & institutional net."""
    prefix, digits = normalize_cn_code(symbol)
    end_str = (trade_date or _bjt_today_iso()).strip()[:10]
    end_dt = datetime.strptime(end_str, "%Y-%m-%d").date()
    start_str = (end_dt - timedelta(days=max(1, int(lookback_days)))).isoformat()

    raw_records = _em_datacenter_query(
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        filter_str=f'(TRADE_DATE>=\'{start_str}\')(TRADE_DATE<=\'{end_str}\')(SECURITY_CODE="{digits}")',
        sort_columns="TRADE_DATE",
        sort_types="-1",
        page_size=50,
        capability="a_dragon_tiger",
        timeout=timeout,
        executor=executor,
        environment=environment,
    )
    records = [
        {
            "date": _em_day(r.get("TRADE_DATE")) or "",
            "reason": safe_str(r.get("EXPLANATION")) or "",
            "net_buy_wan": round((safe_float(r.get("BILLBOARD_NET_AMT")) or 0.0) / 10000.0, 1),
            "turnover_pct": round(safe_float(r.get("TURNOVERRATE")) or 0.0, 2),
        }
        for r in raw_records
    ]

    # Always initialize seat lists before conditional fetch (a-stock-data #45 guard).
    buy_rows: List[Dict[str, Any]] = []
    sell_rows: List[Dict[str, Any]] = []
    seats: Dict[str, List[Dict[str, Any]]] = {"buy": [], "sell": []}

    if records and records[0]["date"]:
        latest_date = records[0]["date"]
        buy_rows = _em_datacenter_query(
            "RPT_BILLBOARD_DAILYDETAILSBUY",
            filter_str=f'(TRADE_DATE=\'{latest_date}\')(SECURITY_CODE="{digits}")',
            sort_columns="BUY",
            sort_types="-1",
            page_size=10,
            capability="a_dragon_tiger",
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        for row in buy_rows[:5]:
            seats["buy"].append(
                {
                    "name": safe_str(row.get("OPERATEDEPT_NAME")) or "",
                    "is_institution": str(row.get("OPERATEDEPT_CODE", "")) == "0",
                    "buy_wan": round((safe_float(row.get("BUY")) or 0.0) / 10000.0, 1),
                    "sell_wan": round((safe_float(row.get("SELL")) or 0.0) / 10000.0, 1),
                    "net_wan": round((safe_float(row.get("NET")) or 0.0) / 10000.0, 1),
                }
            )
        sell_rows = _em_datacenter_query(
            "RPT_BILLBOARD_DAILYDETAILSSELL",
            filter_str=f'(TRADE_DATE=\'{latest_date}\')(SECURITY_CODE="{digits}")',
            sort_columns="SELL",
            sort_types="-1",
            page_size=10,
            capability="a_dragon_tiger",
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        for row in sell_rows[:5]:
            seats["sell"].append(
                {
                    "name": safe_str(row.get("OPERATEDEPT_NAME")) or "",
                    "is_institution": str(row.get("OPERATEDEPT_CODE", "")) == "0",
                    "buy_wan": round((safe_float(row.get("BUY")) or 0.0) / 10000.0, 1),
                    "sell_wan": round((safe_float(row.get("SELL")) or 0.0) / 10000.0, 1),
                    "net_wan": round((safe_float(row.get("NET")) or 0.0) / 10000.0, 1),
                }
            )

    inst_buy = 0.0
    inst_sell = 0.0
    for row in buy_rows:
        if str(row.get("OPERATEDEPT_CODE", "")) == "0":
            inst_buy += safe_float(row.get("BUY")) or 0.0
    for row in sell_rows:
        if str(row.get("OPERATEDEPT_CODE", "")) == "0":
            inst_sell += safe_float(row.get("SELL")) or 0.0

    inst_buy_wan = round(inst_buy / 10000.0, 1)
    inst_sell_wan = round(inst_sell / 10000.0, 1)

    return {
        "available": bool(records),
        "symbol": f"{digits}.{prefix.upper()}",
        "date": records[0]["date"] if records else end_str,
        "lookback_days": int(lookback_days),
        "records": records,
        "seats": seats,
        "institution": {
            "buy_wan": inst_buy_wan,
            "sell_wan": inst_sell_wan,
            "net_wan": round(inst_buy_wan - inst_sell_wan, 1),
        },
        "source": "eastmoney_dragon_tiger",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_cn_convertible_bonds(
    *,
    include_delisted: bool = False,
    code: Optional[str] = None,
    stock_code: Optional[str] = None,
    today_bjt: Optional[str] = None,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch Eastmoney convertible bond terms, live bond/stock prices & premium ratio."""
    rows = _em_datacenter_query(
        "RPT_BOND_CB_LIST",
        sort_columns="PUBLIC_START_DATE,SECURITY_CODE",
        sort_types="-1,1",
        page_size=500,
        extra_params={"quoteColumns": _CB_QUOTES, "quoteType": "0"},
        capability="a_convertible_bonds",
        timeout=timeout,
        executor=executor,
        environment=environment,
    )
    if not rows:
        raise UpstreamTransportError("Eastmoney RPT_BOND_CB_LIST returned empty list")

    today = (today_bjt or _bjt_today_iso())[:10]
    code_filter = code.strip() if isinstance(code, str) and code.strip() else None
    stock_filter = stock_code.strip() if isinstance(stock_code, str) and stock_code.strip() else None

    seen_codes: set[str] = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        cb_code = safe_str(r.get("SECURITY_CODE")) or ""
        if not cb_code:
            continue
        if cb_code in seen_codes:
            raise UpstreamTransportError(f"Duplicate convertible bond code in Eastmoney payload: {cb_code}")
        seen_codes.add(cb_code)

        listing = _em_day(r.get("LISTING_DATE"))
        delist = _em_day(r.get("DELIST_DATE"))
        market = safe_str(r.get("TRADE_MARKET")) or ""

        if (delist and delist <= today) or market == "STAS00":
            status = "delisted"
        elif market not in ("CNSESH", "CNSESZ"):
            status = "unknown"
        elif listing and listing <= today:
            status = "listed"
        elif listing or r.get("PUBLIC_START_DATE"):
            status = "upcoming"
        else:
            status = "unknown"

        if status == "delisted" and not include_delisted:
            continue
        under_code = safe_str(r.get("CONVERT_STOCK_CODE")) or ""
        if code_filter and cb_code != code_filter:
            continue
        if stock_filter and under_code != stock_filter:
            continue

        out.append(
            {
                "code": cb_code,
                "name": safe_str(r.get("SECURITY_NAME_ABBR")),
                "status": status,
                "stock_code": under_code or None,
                "stock_name": safe_str(r.get("SECURITY_SHORT_NAME")),
                "rating": safe_str(r.get("RATING")),
                "issue_size_100m": safe_float(r.get("ACTUAL_ISSUE_SCALE")),
                "apply_date": _em_day(r.get("PUBLIC_START_DATE")),
                "listing_date": listing,
                "delist_date": delist,
                "expire_date": _em_day(r.get("EXPIRE_DATE")),
                "convert_start": _em_day(r.get("TRANSFER_START_DATE")),
                "initial_convert_price": safe_float(r.get("INITIAL_TRANSFER_PRICE")),
                "convert_price": safe_float(r.get("TRANSFER_PRICE")),
                "bond_price": safe_float(r.get("CURRENT_BOND_PRICE")),
                "stock_price": safe_float(r.get("CONVERT_STOCK_PRICE")),
                "convert_value": safe_float(r.get("TRANSFER_VALUE")),
                "premium_pct": safe_float(r.get("TRANSFER_PREMIUM_RATIO")),
            }
        )
    return out


def _sina_hq_batch(
    codes: Sequence[str],
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, List[str]]:
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://hq.sinajs.cn/list=" + ",".join(codes),
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_futures_gold",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina futures HQ HTTP {resp.status_code}")
    text = resp.text("gb18030")
    out: Dict[str, List[str]] = {}
    for key, body in re.findall(r'var hq_str_([^=]+)="([^"]*)"', text):
        out[key.strip()] = body.split(",") if body else []
    if not out:
        raise UpstreamTransportError("Sina futures HQ returned zero hq_str entries")
    return out


def fetch_cn_futures_realtime(
    symbols: Sequence[str] | str,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch domestic commodity/index futures realtime quotes via Sina (all 6 exchanges)."""
    raw_list = [symbols] if isinstance(symbols, str) else list(symbols)
    if not raw_list:
        raise ValueError("symbols must be a non-empty contract code or list")
    codes: List[str] = []
    for raw in raw_list:
        c = str(raw).strip()
        if c.lower().startswith("nf_"):
            c = c[3:]
        if not _FUT_CODE_RE.fullmatch(c):
            raise ValueError(f"Invalid domestic futures code: {raw!r}")
        codes.append(c.upper())

    data = _sina_hq_batch([f"nf_{c}" for c in codes], timeout=timeout, executor=executor, environment=environment)
    rows: List[Dict[str, Any]] = []
    for code in codes:
        fields = data.get(f"nf_{code}")
        if not fields:
            raise ValueError(f"Sina returned empty futures quote for {code}")
        prod_m = re.match(r"^[A-Za-z]+", code)
        product = prod_m.group(0) if prod_m else ""
        if product in _CFFEX_SINA_PRODUCTS:
            if len(fields) < 50:
                raise UpstreamTransportError(f"Sina CFFEX futures {code} field count {len(fields)} < 50")
            rows.append(
                {
                    "symbol": code,
                    "product": product,
                    "exchange_group": "CFFEX",
                    "name": fields[49].strip(),
                    "datetime": f"{fields[36].strip()} {fields[37].strip()}".strip(),
                    "open": _fut_price(fields[0]),
                    "high": _fut_price(fields[1]),
                    "low": _fut_price(fields[2]),
                    "last": _fut_price(fields[3]),
                    "bid": _fut_price(fields[16]),
                    "ask": _fut_price(fields[26]),
                    "volume": safe_float(fields[4]),
                    "open_interest": safe_float(fields[6]),
                    "pre_settle": _fut_price(fields[14]),
                    "pre_close": _fut_price(fields[13]),
                    "upper_limit": _fut_price(fields[9]),
                    "lower_limit": _fut_price(fields[10]),
                }
            )
        else:
            if len(fields) < 28:
                raise UpstreamTransportError(f"Sina commodity futures {code} field count {len(fields)} < 28")
            clock = fields[1].strip().zfill(6)
            rows.append(
                {
                    "symbol": code,
                    "product": product,
                    "exchange_group": "COMMODITY",
                    "name": fields[0].strip(),
                    "datetime": f"{fields[17].strip()} {clock[:2]}:{clock[2:4]}:{clock[4:6]}".strip(),
                    "open": _fut_price(fields[2]),
                    "high": _fut_price(fields[3]),
                    "low": _fut_price(fields[4]),
                    "last": _fut_price(fields[8]),
                    "bid": _fut_price(fields[6]),
                    "ask": _fut_price(fields[7]),
                    "volume": safe_float(fields[14]),
                    "open_interest": safe_float(fields[13]),
                    "pre_settle": _fut_price(fields[10]),
                    "pre_close": None,
                    "upper_limit": None,
                    "lower_limit": None,
                }
            )
    return rows


def fetch_cn_futures_kline(
    symbol: str,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch domestic futures daily K-line JSONP from Sina (contracts & continuous mains)."""
    code = str(symbol or "").strip()
    if code.lower().startswith("nf_"):
        code = code[3:]
    if not _FUT_CODE_RE.fullmatch(code):
        raise ValueError(f"Invalid domestic futures code: {symbol!r}")
    code = code.upper()
    if start and end and start > end:
        raise ValueError(f"start {start} is after end {end}")

    url = (
        f"https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
        f"var%20_{code}=/InnerFuturesNewService.getDailyKLine"
    )
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=url,
            params={"symbol": code},
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_futures_gold",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina futures daily K-line HTTP {resp.status_code}")

    text = resp.text("gb18030")
    m = re.search(rf"var _{re.escape(code)}=\((.*)\);?\s*$", text, re.S)
    if not m:
        raise UpstreamTransportError(f"Sina futures daily K-line unexpected JSONP format for {code}")
    body = m.group(1).strip()
    if body == "null":
        raise ValueError(f"Sina futures daily K-line has no data for {code}")
    items = json.loads(body)
    if not isinstance(items, list):
        raise UpstreamTransportError(f"Sina futures daily K-line payload is not a list for {code}")

    rows: List[Dict[str, Any]] = []
    seen_dates: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        day = str(item.get("d") or "")[:10]
        if not day:
            continue
        if day in seen_dates:
            raise UpstreamTransportError(f"Duplicate date {day} in Sina futures K-line for {code}")
        seen_dates.add(day)
        if (start and day < start) or (end and day > end):
            continue
        rows.append(
            {
                "date": day,
                "symbol": code,
                "open": _fut_price(item.get("o")),
                "high": _fut_price(item.get("h")),
                "low": _fut_price(item.get("l")),
                "close": _fut_price(item.get("c")),
                "settle": _fut_price(item.get("s")),
                "volume": safe_float(item.get("v")),
                "open_interest": safe_float(item.get("p")),
            }
        )
    if not rows:
        raise ValueError(f"Sina futures {code} returned zero bars in requested window")
    rows.sort(key=lambda r: r["date"])
    return rows


def fetch_ftse_a50_futures(
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch FTSE China A50 continuous futures quote via Sina (`hf_CHA50CFD`)."""
    data = _sina_hq_batch(["hf_CHA50CFD"], timeout=timeout, executor=executor, environment=environment)
    fields = data.get("hf_CHA50CFD")
    if not fields or len(fields) < 14:
        raise UpstreamTransportError("Sina FTSE A50 quote empty or truncated")
    last_p = _fut_price(fields[0])
    if last_p is None:
        raise UpstreamTransportError("Sina FTSE A50 last price missing")
    return {
        "symbol": "CHA50",
        "name": fields[13].strip() or "富时中国A50期指",
        "datetime": f"{fields[12].strip()} {fields[6].strip()}".strip(),
        "last": last_p,
        "open": _fut_price(fields[8]),
        "high": _fut_price(fields[4]),
        "low": _fut_price(fields[5]),
        "bid": _fut_price(fields[2]),
        "ask": _fut_price(fields[3]),
        "pre_settle": _fut_price(fields[7]),
        "source": "sina_a50",
    }


def fetch_sge_gold_spot(
    instrument: str = "Au99.99",
    *,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch official Shanghai Gold Exchange (SGE) daily spot OHLC bars."""
    resp = execute_request(
        HttpRequestSpec(
            method="POST",
            url="https://www.sge.com.cn/graph/Dailyhq",
            data={"instid": instrument},
            headers={"Referer": "https://www.sge.com.cn/"},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_futures_gold",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"SGE spot HTTP {resp.status_code}")
    payload = resp.json()
    series = payload.get("time") if isinstance(payload, dict) else None
    if not isinstance(series, list):
        raise UpstreamTransportError("SGE spot response missing time array")

    bars: List[Dict[str, Any]] = []
    for rec in series:
        if not isinstance(rec, list) or len(rec) != 5:
            raise UpstreamTransportError(f"Unexpected SGE spot record shape: {rec!r}")
        prices = [safe_float(v) for v in rec[1:]]
        if any(p is None for p in prices):
            raise UpstreamTransportError(f"SGE spot record contains null/non-finite value: {rec!r}")
        if not all(prices):
            continue
        open_p, close_p, low_p, high_p = float(prices[0]), float(prices[1]), float(prices[2]), float(prices[3])
        bars.append(
            {
                "date": str(rec[0])[:10],
                "instrument": instrument,
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
            }
        )
    if not bars:
        raise ValueError(f"SGE spot returned zero valid bars for {instrument}")

    anomalies = [
        b["date"]
        for b in bars
        if not (b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"])
    ]
    if len(anomalies) > 0.05 * len(bars):
        raise UpstreamTransportError(
            f"SGE spot OHLC anomaly ratio exceeded 5% ({len(anomalies)}/{len(bars)}) for {instrument}"
        )
    return {
        "available": True,
        "instrument": instrument,
        "count": len(bars),
        "latest": bars[-1],
        "bars": bars,
        "ohlc_anomaly_dates": anomalies,
        "source": "sge_spot",
    }


def fetch_cninfo_irm_qa(
    symbol: str,
    *,
    page_size: int = 20,
    page_num: int = 1,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch SZSE investor Q&A from CNINFO IRM (互动易; step-2 uses query params)."""
    _, digits = normalize_cn_code(symbol)
    r1 = execute_request(
        HttpRequestSpec(
            method="POST",
            url="https://irm.cninfo.com.cn/newircs/index/queryKeyboardInfo",
            data={"keyWord": digits},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_investor_qa",
        ),
        executor=executor,
        environment=environment,
    )
    if r1.status_code != 200:
        raise UpstreamTransportError(f"CNINFO IRM lookup HTTP {r1.status_code}")
    d1 = (r1.json() or {}).get("data") or []
    if not isinstance(d1, list) or not d1:
        return []
    org_id = safe_str(d1[0].get("secid"))
    if not org_id:
        return []

    # Step 2 requires query string params with empty POST body (a-stock-data §10.1 pitfall #1).
    r2 = execute_request(
        HttpRequestSpec(
            method="POST",
            url="https://irm.cninfo.com.cn/newircs/company/question",
            params={
                "_t": "1",
                "stockcode": digits,
                "orgId": org_id,
                "pageSize": str(max(1, min(50, int(page_size)))),
                "pageNum": str(max(1, int(page_num))),
                "keyWord": "",
                "startDay": "",
                "endDay": "",
            },
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_investor_qa",
        ),
        executor=executor,
        environment=environment,
    )
    if r2.status_code != 200:
        raise UpstreamTransportError(f"CNINFO IRM question HTTP {r2.status_code}")
    rows = (r2.json() or {}).get("rows") or []
    if not isinstance(rows, list):
        return []

    out: List[Dict[str, Any]] = []
    for it in rows:
        if not isinstance(it, dict):
            continue
        pd_ms = safe_float(it.get("pubDate"))
        ask_time = (
            datetime.fromtimestamp(pd_ms / 1000.0, tz=_BJT).strftime("%Y-%m-%d %H:%M")
            if (pd_ms is not None and pd_ms > 1_000_000_000)
            else ""
        )
        out.append(
            {
                "code": safe_str(it.get("stockCode")) or digits,
                "company": safe_str(it.get("companyShortName")) or "",
                "question": safe_str(it.get("mainContent")) or "",
                "answer": safe_str(it.get("attachedContent")),
                "answerer": safe_str(it.get("attachedAuthor")),
                "ask_time": ask_time,
                "platform": "cninfo_irm",
            }
        )
    return out


def parse_sse_relative_time(text: str, *, now_bjt: Optional[datetime] = None) -> Optional[str]:
    """Normalize SSE e-interaction absolute or relative Beijing timestamps to YYYY-MM-DD HH:MM."""
    cleaned = (text or "").strip()
    now_naive = (now_bjt or datetime.now(_BJT)).replace(tzinfo=None)

    m = _SSE_ABS_TIME.search(cleaned)
    if m:
        yr, mo, dy, hr, mn = (int(g) for g in m.groups())
        try:
            return datetime(yr, mo, dy, hr, mn).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return None

    m = _SSE_DAY_WORD_TIME.match(cleaned)
    if m:
        when = now_naive - timedelta(days=_SSE_DAY_WORD[m.group(1)])
        try:
            return when.replace(hour=int(m.group(2)), minute=int(m.group(3)), second=0, microsecond=0).strftime(
                "%Y-%m-%d %H:%M"
            )
        except ValueError:
            return None

    m = _SSE_MONTH_DAY_TIME.match(cleaned)
    if m:
        mo, dy, hr, mn = (int(g) for g in m.groups())
        try:
            when = datetime(now_naive.year, mo, dy, hr, mn)
        except ValueError:
            return None
        if when - now_naive > timedelta(days=1):
            try:
                when = when.replace(year=now_naive.year - 1)
            except ValueError:
                return None
        return when.strftime("%Y-%m-%d %H:%M")

    m = _SSE_AGO_TIME.match(cleaned)
    if m:
        try:
            delta = timedelta(**{_SSE_AGO_UNIT[m.group(2)]: int(m.group(1))})
            return (now_naive - delta).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, ValueError):
            return None

    if cleaned in ("刚刚", "刚才"):
        return now_naive.strftime("%Y-%m-%d %H:%M")

    m = _SSE_CLOCK_TIME.match(cleaned)
    if m:
        try:
            return now_naive.replace(
                hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0
            ).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return None
    return None


def _sse_strip_html(fragment: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def _sse_fetch_company_page(
    page: int,
    *,
    timeout: float,
    executor: Optional[RawExecutor],
    environment: Optional[str],
) -> List[Tuple[str, str]]:
    with _SSE_LOCK:
        cached = _SSE_COMPANY_PAGES.get(page)
        if cached is not None:
            return cached

    resp = execute_request(
        HttpRequestSpec(
            method="POST",
            url=f"{_SSE_E_BASE}/allcompany.do",
            data={"code": "0", "order": "2", "areaId": "0", "page": str(page)},
            headers={"Referer": f"{_SSE_E_BASE}/"},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_investor_qa",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"SSE e-interaction company list HTTP {resp.status_code}")
    payload = resp.json()
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, str):
        raise UpstreamTransportError(f"SSE e-interaction page {page} missing content string")
    pairs = [
        (code, uid)
        for uid, code in re.findall(r"uid=['\"]?(\d+)['\"]?[^>]*>\s*<img[^>]*company/(\d{6})\.png", content)
    ]
    if not pairs and (page == 1 or _SSE_COMPANY_END not in content):
        raise UpstreamTransportError(f"SSE e-interaction page {page} parsed 0 companies without end marker")
    with _SSE_LOCK:
        _SSE_COMPANY_PAGES[page] = pairs
        for code, uid in pairs:
            _SSE_UID_CACHE[code] = uid
    return pairs


def _sse_resolve_uid(
    digits: str,
    *,
    timeout: float,
    executor: Optional[RawExecutor],
    environment: Optional[str],
) -> str:
    with _SSE_LOCK:
        if digits in _SSE_UID_CACHE:
            return _SSE_UID_CACHE[digits]

    low, high = 1, 1
    while True:
        pairs = _sse_fetch_company_page(high, timeout=timeout, executor=executor, environment=environment)
        if not pairs or pairs[-1][0] >= digits:
            break
        low, high = high, high * 2

    while low <= high:
        mid = (low + high) // 2
        pairs = _sse_fetch_company_page(mid, timeout=timeout, executor=executor, environment=environment)
        if not pairs or digits < pairs[0][0]:
            high = mid - 1
        elif digits > pairs[-1][0]:
            low = mid + 1
        else:
            break

    with _SSE_LOCK:
        uid = _SSE_UID_CACHE.get(digits)
    if not uid:
        raise ValueError(f"SSE e-interaction does not list company {digits}")
    return uid


def _parse_sse_feed_html(text: str, *, now_bjt: Optional[datetime] = None) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for chunk in re.split(r'<div class="m_feed_item[^"]*" id="item-', text)[1:]:
        id_m = re.match(r"(\d+)", chunk)
        if not id_m:
            raise UpstreamTransportError("SSE e-interaction item id missing")
        item_id = id_m.group(1)
        ask_part, _, ans_part = chunk.partition('class="m_feed_detail m_qa"')
        q_m = re.search(
            r'<div class="m_feed_txt"[^>]*>\s*<a[^>]*>:(.*?)\((\d{6})\)</a>(.*?)</div>',
            ask_part,
            re.S,
        )
        t_m = re.search(r'<div class="m_feed_from"[^>]*>\s*<span>([^<]+)</span>', ask_part)
        if not q_m or not t_m:
            raise UpstreamTransportError(f"SSE e-interaction item {item_id} missing question or timestamp")
        ask_time = parse_sse_relative_time(t_m.group(1), now_bjt=now_bjt)
        if ask_time is None:
            raise UpstreamTransportError(f"SSE e-interaction item {item_id} unparseable ask time: {t_m.group(1)!r}")

        answer: Optional[str] = None
        answer_time: Optional[str] = None
        if ans_part:
            body_m = re.search(r'<div class="m_feed_txt"[^>]*>(.*?)</div>', ans_part, re.S)
            at_m = re.search(r'<div class="m_feed_from"[^>]*>\s*<span>([^<]+)</span>', ans_part)
            if not body_m or not at_m:
                raise UpstreamTransportError(f"SSE e-interaction item {item_id} malformed answer block")
            answer = _sse_strip_html(body_m.group(1))
            answer_time = parse_sse_relative_time(at_m.group(1), now_bjt=now_bjt)
            if answer_time is None:
                raise UpstreamTransportError(
                    f"SSE e-interaction item {item_id} unparseable answer time: {at_m.group(1)!r}"
                )

        rows.append(
            {
                "id": item_id,
                "code": q_m.group(2),
                "company": _sse_strip_html(q_m.group(1)),
                "question": _sse_strip_html(q_m.group(3)),
                "answer": answer,
                "ask_time": ask_time,
                "answer_time": answer_time,
                "platform": "sse_e_interaction",
            }
        )
    return rows


def fetch_sse_e_interaction_qa(
    symbol: Optional[str] = None,
    *,
    kind: str = "answered",
    page: int = 1,
    page_size: int = 10,
    now_bjt: Optional[datetime] = None,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch SSE e-Interaction (上证e互动) investor Q&A for Shanghai-listed companies."""
    if kind not in _SSE_KIND_CODE:
        raise ValueError("kind must be 'answered' or 'questions'")
    target_digits: Optional[str] = None
    if symbol is None:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=f"{_SSE_E_BASE}/ajax/feeds.do",
                params={
                    "type": str(_SSE_KIND_CODE[kind]),
                    "pageSize": str(max(1, min(50, int(page_size)))),
                    "lastid": "-1",
                    "show": "1",
                    "page": str(max(1, int(page))),
                },
                headers={"Referer": f"{_SSE_E_BASE}/"},
                timeout=timeout,
                source_id="a_stock_data",
                capability="a_investor_qa",
            ),
            executor=executor,
            environment=environment,
        )
    else:
        prefix, target_digits = normalize_cn_code(symbol)
        if prefix != "sh":
            raise ValueError(f"{symbol} is not a Shanghai-listed stock; use cninfo_irm for Shenzhen")
        uid = _sse_resolve_uid(target_digits, timeout=timeout, executor=executor, environment=environment)
        resp = execute_request(
            HttpRequestSpec(
                method="POST",
                url=f"{_SSE_E_BASE}/ajax/userfeeds.do",
                data={
                    "typeCode": "company",
                    "type": str(_SSE_KIND_CODE[kind]),
                    "pageSize": str(max(1, min(50, int(page_size)))),
                    "uid": uid,
                    "page": str(max(1, int(page))),
                },
                headers={"Referer": f"{_SSE_E_BASE}/"},
                timeout=timeout,
                source_id="a_stock_data",
                capability="a_investor_qa",
            ),
            executor=executor,
            environment=environment,
        )

    if resp.status_code != 200:
        raise UpstreamTransportError(f"SSE e-interaction feed HTTP {resp.status_code}")
    text = resp.text("utf-8")
    rows = _parse_sse_feed_html(text, now_bjt=now_bjt)
    if not rows and not _SSE_EMPTY_NOTE.search(text):
        raise UpstreamTransportError("SSE e-interaction returned 0 items without empty-note marker")
    if target_digits is not None and any(r["code"] != target_digits for r in rows):
        raise UpstreamTransportError("SSE e-interaction returned mismatched company rows")
    return rows


def fetch_cn_investor_qa(
    symbol: str,
    *,
    limit: int = 15,
    now_bjt: Optional[datetime] = None,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Unified A-share investor Q&A router (SZ -> CNINFO IRM, SH -> SSE e-Interaction, BJ -> unsupported)."""
    prefix, digits = normalize_cn_code(symbol)
    if prefix == "bj":
        return {
            "available": False,
            "symbol": f"{digits}.BJ",
            "platform": "none",
            "items": [],
            "note_zh": "北交所上市公司暂未接入巨潮互动易或上证 e 互动问答平台。",
        }
    if prefix == "sz":
        items = fetch_cninfo_irm_qa(
            symbol,
            page_size=limit,
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        return {
            "available": bool(items),
            "symbol": f"{digits}.SZ",
            "platform": "cninfo_irm",
            "items": items[:limit],
            "note_zh": "来源：深交所/巨潮互动易官方问答平台。",
        }
    items = fetch_sse_e_interaction_qa(
        symbol,
        kind="answered",
        page_size=limit,
        now_bjt=now_bjt,
        timeout=timeout,
        executor=executor,
        environment=environment,
    )
    return {
        "available": bool(items),
        "symbol": f"{digits}.SH",
        "platform": "sse_e_interaction",
        "items": items[:limit],
        "note_zh": "来源：上交所上证 e 互动官方问答平台。",
    }
