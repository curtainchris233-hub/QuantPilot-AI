"""Phase 2 Global Expansion Sources adapted from global-stock-data v2.3.0 (M7).

Covers:
- SEC EDGAR Form 4 XML insider trades (10b5-1 aware, issuerCik verified)
- SEC EDGAR 13F-HR XML institutional holdings (pre-2023 x1000 unit normalization)
- Taiwan Stock Exchange (TWSE) & Taipei Exchange (TPEx) official OpenAPI
- U.S. Energy Information Administration (EIA) weekly WPSR/WNGSR inventories & spot prices
- BIS global central bank policy rates & ECB key policy rates / reference FX.
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from data_gateway.providers import safe_float, safe_str
from data_gateway.transport import (
    HttpRequestSpec,
    RawExecutor,
    UpstreamTransportError,
    execute_request,
)

BIS_CITATION = "Source: Bank for International Settlements (BIS) Central Bank Policy Rates."
ECB_CITATION = "Source: ECB statistics (unmodified)."
EIA_INVENTORY_CITATION = "Source: U.S. Energy Information Administration (EIA)."
TWSE_ATTRIBUTION = "资料来源：台湾证券交易所"
TPEX_ATTRIBUTION = "资料来源：证券柜台买卖中心"

_F4_CODE_LABELS_ZH: Dict[str, str] = {
    "P": "公开市场买入",
    "S": "公开市场卖出",
    "A": "公司授予",
    "M": "期权行权转股",
    "F": "缴税扣股",
    "G": "赠与",
    "D": "卖回给公司",
    "C": "衍生品转换",
    "X": "行权（价内）",
    "O": "行权（价外）",
    "J": "其他",
    "W": "继承",
    "I": "自主交易",
    "E": "衍生品到期作废",
    "H": "衍生品到期（多头）",
    "K": "互换",
    "L": "小额买入",
    "U": "要约收购",
    "V": "自愿提前申报",
    "Z": "存取有表决权信托",
}

_TW_CONFIG: Dict[str, Dict[str, str]] = {
    "twse": {
        "base": "https://openapi.twse.com.tw/v1",
        "quotes": "/exchangeReport/STOCK_DAY_ALL",
        "valuation": "/exchangeReport/BWIBBU_ALL",
        "revenue": "/opendata/t187ap05_L",
        "profile": "/opendata/t187ap03_L",
        "margin": "/exchangeReport/MI_MARGN",
        "exdividend": "/exchangeReport/TWT48U_ALL",
        "dividend": "/opendata/t187ap45_L",
    },
    "tpex": {
        "base": "https://www.tpex.org.tw/openapi/v1",
        "quotes": "/tpex_mainboard_daily_close_quotes",
        "valuation": "/tpex_mainboard_peratio_analysis",
        "revenue": "/mopsfin_t187ap05_O",
        "profile": "/mopsfin_t187ap03_O",
        "margin": "/tpex_mainboard_margin_balance",
        "exdividend": "/tpex_exright_prepost",
    },
}

_TW_QUOTE_MAP: Dict[str, Tuple[str, str]] = {
    "code": ("Code", "SecuritiesCompanyCode"),
    "name": ("Name", "CompanyName"),
    "open": ("OpeningPrice", "Open"),
    "high": ("HighestPrice", "High"),
    "low": ("LowestPrice", "Low"),
    "close": ("ClosingPrice", "Close"),
    "change": ("Change", "Change"),
    "volume": ("TradeVolume", "TradingShares"),
    "turnover": ("TradeValue", "TransactionAmount"),
    "trades": ("Transaction", "TransactionNumber"),
}
_TW_VAL_MAP: Dict[str, Tuple[str, str]] = {
    "code": ("Code", "SecuritiesCompanyCode"),
    "name": ("Name", "CompanyName"),
    "pe": ("PEratio", "PriceEarningRatio"),
    "pb": ("PBratio", "PriceBookRatio"),
    "dividend_yield": ("DividendYield", "YieldRatio"),
}
_TW_CODE_KEYS = ("Code", "SecuritiesCompanyCode", "公司代號", "股票代號")
_TW_CODE_RE = re.compile(r"^[0-9][0-9A-Z]{3,5}$")

_EIA_PRICE_URLS: Dict[str, str] = {
    "WTI": "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=RWTC&f=D",
    "BRENT": "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=RBRTE&f=D",
    "HENRY_HUB": "https://www.eia.gov/dnav/ng/hist/rngwhhdD.htm",
}
_EIA_ROW_RE = re.compile(r"<td class='B6'>(.*?)</td>(.*?)</tr>", re.S)
_EIA_CELL_RE = re.compile(r"<td class='B3'>(.*?)</td>", re.S)
_EIA_WEEK_RE = re.compile(r"(\d{4})\s+([A-Z][a-z]{2})-\s*(\d{1,2})")

_ECB_FX_DEFAULT: Tuple[str, ...] = ("USD", "JPY", "GBP", "CHF", "CNY", "HKD", "AUD", "CAD")

_CACHE_LOCK = threading.Lock()
_SEC_TICKERS_CACHE: Optional[Dict[str, str]] = None
_TW_SNAPSHOT_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def reset_global_phase2_caches() -> None:
    """Clear in-memory SEC ticker & TWSE/TPEx caches (for tests)."""
    global _SEC_TICKERS_CACHE
    with _CACHE_LOCK:
        _SEC_TICKERS_CACHE = None
        _TW_SNAPSHOT_CACHE.clear()


def _parse_safe_xml(raw_bytes: bytes) -> ET.Element:
    if b"<!DOCTYPE" in raw_bytes or b"<!ENTITY" in raw_bytes:
        raise UpstreamTransportError("Rejected XML containing DOCTYPE or ENTITY declaration")
    try:
        root = ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise UpstreamTransportError(f"SEC XML parse error: {exc}") from exc
    for elem in root.iter():
        if "}" in elem.tag:
            elem.tag = elem.tag.rsplit("}", 1)[-1]
    return root


def _xv(el: Optional[ET.Element], path: str) -> Optional[str]:
    if el is None:
        return None
    node = el.find(path)
    if node is None:
        return None
    val = node.find("value")
    raw = (val.text if val is not None else node.text) or ""
    cleaned = raw.strip()
    return cleaned or None


def _xf(el: Optional[ET.Element], path: str) -> Optional[float]:
    s = _xv(el, path)
    if s is None:
        return None
    return safe_float(s.replace(",", ""))


def _xb(el: Optional[ET.Element], path: str) -> Optional[bool]:
    s = _xv(el, path)
    if s is None:
        return None
    return s.lower() in ("1", "true")


def _resolve_sec_cik10(
    symbol_or_cik: str,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> str:
    global _SEC_TICKERS_CACHE
    raw = str(symbol_or_cik or "").strip().upper()
    if not raw:
        raise ValueError("symbol_or_cik must be non-empty")
    if raw.isdigit() and len(raw) <= 10:
        return raw.zfill(10)

    ticker = raw.replace(".", "-")
    with _CACHE_LOCK:
        mapping = _SEC_TICKERS_CACHE
    if mapping is None or executor is not None:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://www.sec.gov/files/company_tickers.json",
                timeout=timeout,
                source_id="global_stock_data",
                capability="sec_edgar",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            raise UpstreamTransportError(f"SEC company_tickers.json HTTP {resp.status_code}")
        payload = resp.json()
        built: Dict[str, str] = {}
        if isinstance(payload, dict):
            for entry in payload.values():
                if isinstance(entry, dict) and entry.get("ticker") and entry.get("cik_str") is not None:
                    built[str(entry["ticker"]).strip().upper()] = str(entry["cik_str"]).strip().zfill(10)
        mapping = built
        if executor is None:
            with _CACHE_LOCK:
                _SEC_TICKERS_CACHE = built

    cik10 = mapping.get(ticker)
    if not cik10:
        raise ValueError(f"Ticker {ticker!r} not found in SEC EDGAR company_tickers.json")
    return cik10


def _sec_extract_rows(rec: Dict[str, Any]) -> List[Dict[str, Optional[str]]]:
    forms = rec.get("form") or []
    n = len(forms)
    fields = ("form", "filingDate", "reportDate", "accessionNumber", "primaryDocument")
    out: List[Dict[str, Optional[str]]] = []
    for i in range(n):
        row: Dict[str, Optional[str]] = {}
        for f in fields:
            arr = rec.get(f) or []
            val = arr[i] if i < len(arr) else None
            row[f] = str(val).strip() if val is not None else None
        out.append(row)
    return out


def fetch_sec_form4_insider_trades(
    symbol_or_cik: str,
    *,
    days: int = 90,
    max_filings: int = 15,
    codes: Optional[Sequence[str]] = None,
    today_utc: Optional[date] = None,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch & parse SEC Form 4 XML non-derivative insider transactions (10b5-1 aware)."""
    days_clamped = max(1, min(3650, int(days)))
    max_f = max(1, min(200, int(max_filings)))
    code_filter: Optional[set[str]] = None
    if codes is not None:
        code_filter = {str(c).strip().upper() for c in codes if str(c).strip()}
        bad = sorted(code_filter - set(_F4_CODE_LABELS_ZH))
        if not code_filter or bad:
            raise ValueError(f"Invalid Form 4 transaction codes: {bad}")

    cik10 = _resolve_sec_cik10(symbol_or_cik, timeout=timeout, executor=executor, environment=environment)
    since = ((today_utc or datetime.now(timezone.utc).date()) - timedelta(days=days_clamped)).isoformat()

    sub_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://data.sec.gov/submissions/CIK{cik10}.json",
            timeout=timeout,
            source_id="global_stock_data",
            capability="sec_edgar",
        ),
        executor=executor,
        environment=environment,
    )
    if sub_resp.status_code != 200:
        raise UpstreamTransportError(f"SEC submissions CIK{cik10} HTTP {sub_resp.status_code}")
    sub_json = sub_resp.json()
    company_name = safe_str(sub_json.get("name")) or symbol_or_cik.upper()
    recent_rows = _sec_extract_rows(((sub_json.get("filings") or {}).get("recent")) or {})
    f4_rows = [r for r in recent_rows if r.get("form") == "4" and (r.get("filingDate") or "") >= since]

    trades: List[Dict[str, Any]] = []
    scanned = 0
    cik_int = int(cik10)

    for row in f4_rows[:max_f]:
        acc = row.get("accessionNumber") or ""
        doc = (row.get("primaryDocument") or "").rsplit("/", 1)[-1]
        if not acc or not doc.lower().endswith(".xml"):
            continue
        url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc.replace('-', '')}/{doc}"
        xml_resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=url,
                timeout=timeout,
                source_id="global_stock_data",
                capability="sec_edgar",
            ),
            executor=executor,
            environment=environment,
        )
        if xml_resp.status_code != 200:
            continue
        root = _parse_safe_xml(xml_resp.content)
        scanned += 1

        issuer_cik = (root.findtext("issuer/issuerCik") or "").strip()
        if not issuer_cik.isdigit() or int(issuer_cik) != cik_int:
            # Skip filings where this CIK is the reporting filer rather than the issuer.
            continue
        company_name = (root.findtext("issuer/issuerName") or company_name).strip()

        owners: List[str] = []
        roles: set[str] = set()
        for owner_el in root.findall("reportingOwner"):
            o_name = (owner_el.findtext("reportingOwnerId/rptOwnerName") or "").strip()
            if o_name:
                owners.append(o_name)
            rel = owner_el.find("reportingOwnerRelationship")
            if _xb(rel, "isDirector"):
                roles.add("董事")
            if _xb(rel, "isOfficer"):
                roles.add(_xv(rel, "officerTitle") or "高管")
            if _xb(rel, "isTenPercentOwner"):
                roles.add("10%大股东")
            if _xb(rel, "isOther"):
                roles.add(_xv(rel, "otherText") or "其他")

        plan_10b5_1 = _xb(root, "aff10b5One")
        for txn in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
            tx_code = (txn.findtext("transactionCoding/transactionCode") or "").strip().upper()
            if code_filter and tx_code not in code_filter:
                continue
            shares = _xf(txn, "transactionAmounts/transactionShares")
            price = _xf(txn, "transactionAmounts/transactionPricePerShare")
            value = round(shares * price, 2) if (shares is not None and price is not None) else None
            trades.append(
                {
                    "filed": row.get("filingDate"),
                    "accession": acc,
                    "owner": " / ".join(owners),
                    "role": "、".join(sorted(roles)),
                    "date": _xv(txn, "transactionDate"),
                    "security": _xv(txn, "securityTitle"),
                    "code": tx_code,
                    "code_label_zh": _F4_CODE_LABELS_ZH.get(tx_code, tx_code),
                    "acquired_disposed": _xv(txn, "transactionAmounts/transactionAcquiredDisposedCode"),
                    "shares": shares,
                    "price": price,
                    "value": value,
                    "owned_after": _xf(txn, "postTransactionAmounts/sharesOwnedFollowingTransaction"),
                    "direct": _xv(txn, "ownershipNature/directOrIndirectOwnership") == "D",
                    "filing_10b5_1": plan_10b5_1,
                    "url": url,
                }
            )

    summary: Dict[str, Any] = {}
    for prefix, tx_c in (("buy", "P"), ("sell", "S")):
        matched = [t for t in trades if t["code"] == tx_c]
        summary[f"{prefix}_trades"] = len(matched)
        summary[f"{prefix}_shares"] = round(sum(t["shares"] or 0.0 for t in matched), 2)
        summary[f"{prefix}_value"] = round(sum(t["value"] or 0.0 for t in matched), 2)

    return {
        "available": True,
        "symbol": symbol_or_cik.strip().upper(),
        "cik": cik10,
        "company": company_name,
        "days": days_clamped,
        "form4_in_window": len(f4_rows),
        "filings_scanned": scanned,
        "trades": trades,
        "summary": summary,
        "source": "sec_edgar_form4",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_sec_13f_holdings(
    cik: str,
    *,
    period: Optional[str] = None,
    top: Optional[int] = 50,
    timeout: float = 10.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch & parse SEC 13F-HR XML institutional holdings with pre-2023 unit normalization."""
    if period is not None:
        p_str = str(period).strip()
        if len(p_str) != 10 or p_str[5:] not in ("03-31", "06-30", "09-30", "12-31"):
            raise ValueError(f"period must be quarter-end YYYY-MM-DD, got {period!r}")
        date.fromisoformat(p_str)
    cik10 = _resolve_sec_cik10(str(cik), timeout=timeout, executor=executor, environment=environment)

    sub_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://data.sec.gov/submissions/CIK{cik10}.json",
            timeout=timeout,
            source_id="global_stock_data",
            capability="sec_edgar",
        ),
        executor=executor,
        environment=environment,
    )
    if sub_resp.status_code != 200:
        raise UpstreamTransportError(f"SEC submissions CIK{cik10} HTTP {sub_resp.status_code}")
    sub_json = sub_resp.json()
    manager = safe_str(sub_json.get("name")) or cik10
    rows = _sec_extract_rows(((sub_json.get("filings") or {}).get("recent")) or {})
    cands = [r for r in rows if r.get("form") == "13F-HR"]
    if period:
        cands = [r for r in cands if r.get("reportDate") == period]
    if not cands:
        raise ValueError(f"No 13F-HR filing found for CIK {cik10}" + (f" period {period}" if period else ""))

    chosen = max(cands, key=lambda r: (r.get("reportDate") or "", r.get("filingDate") or ""))
    acc = chosen.get("accessionNumber") or ""
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik10)}/{acc.replace('-', '')}"

    idx_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"{base}/index.json",
            timeout=timeout,
            source_id="global_stock_data",
            capability="sec_edgar",
        ),
        executor=executor,
        environment=environment,
    )
    if idx_resp.status_code != 200:
        raise UpstreamTransportError(f"SEC 13F index.json HTTP {idx_resp.status_code}")
    items = ((idx_resp.json().get("directory") or {}).get("item")) or []
    xml_files = [
        str(i.get("name"))
        for i in items
        if isinstance(i, dict)
        and str(i.get("name") or "").lower().endswith(".xml")
        and str(i.get("name") or "").lower() != "primary_doc.xml"
    ]
    if not xml_files:
        raise ValueError(f"13F-HR {acc} has no XML infoTable (pre-2013Q2 text format unsupported)")

    info_nodes: Optional[List[ET.Element]] = None
    for xname in xml_files:
        xresp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=f"{base}/{xname}",
                timeout=timeout,
                source_id="global_stock_data",
                capability="sec_edgar",
            ),
            executor=executor,
            environment=environment,
        )
        if xresp.status_code != 200:
            continue
        found = _parse_safe_xml(xresp.content).findall(".//infoTable")
        if found:
            info_nodes = found
            break
    if not info_nodes:
        raise UpstreamTransportError(f"No infoTable entries found in 13F-HR {acc}")

    # SEC changed 13F value units from thousands of USD to exact USD on 2023-01-03.
    mult = 1000.0 if (chosen.get("filingDate") or "") < "2023-01-03" else 1.0
    agg: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for node in info_nodes:
        cusip = (node.findtext("cusip") or "").strip().upper()
        put_call = (node.findtext("putCall") or "").strip().upper()
        key = (cusip, put_call)
        val_usd = (_xf(node, "value") or 0.0) * mult
        shares = _xf(node, "shrsOrPrnAmt/sshPrnamt") or 0.0
        cur = agg.get(key)
        if cur is None:
            agg[key] = {
                "name": (node.findtext("nameOfIssuer") or "").strip(),
                "title_of_class": (node.findtext("titleOfClass") or "").strip(),
                "cusip": cusip,
                "put_call": put_call or None,
                "value": round(val_usd, 2),
                "shares": round(shares, 2),
                "share_type": (node.findtext("shrsOrPrnAmt/sshPrnamtType") or "").strip(),
            }
        else:
            cur["value"] = round(cur["value"] + val_usd, 2)
            cur["shares"] = round(cur["shares"] + shares, 2)

    holdings = sorted(agg.values(), key=lambda h: -h["value"])
    total_value = round(sum(h["value"] for h in holdings), 2)
    for h in holdings:
        h["weight"] = round(h["value"] / total_value, 4) if total_value > 0 else None

    reported_total: Optional[float] = None
    try:
        p_resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=f"{base}/primary_doc.xml",
                timeout=timeout,
                source_id="global_stock_data",
                capability="sec_edgar",
            ),
            executor=executor,
            environment=environment,
        )
        if p_resp.status_code == 200:
            rv = _parse_safe_xml(p_resp.content).findtext(".//tableValueTotal")
            if rv and rv.strip():
                v_num = safe_float(rv.replace(",", ""))
                if v_num is not None:
                    reported_total = round(v_num * mult, 2)
    except Exception:
        reported_total = None

    sliced = holdings[: max(1, int(top))] if top is not None else holdings
    return {
        "available": True,
        "cik": cik10,
        "manager": manager,
        "period": chosen.get("reportDate"),
        "filed": chosen.get("filingDate"),
        "accession": acc,
        "rows": len(info_nodes),
        "positions": len(holdings),
        "total_value": total_value,
        "reported_total": reported_total,
        "holdings": sliced,
        "source": "sec_edgar_13f",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _roc_to_iso_date(raw: Any) -> Optional[str]:
    s = str(raw or "").strip()
    if s.isdigit() and len(s) in (7, 5):
        yr = int(s[:3]) + 1911
        return f"{yr}-{s[3:5]}-{s[5:]}" if len(s) == 7 else f"{yr}-{s[3:5]}"
    return s or None


def _tw_num(raw: Any) -> Optional[float]:
    s = str(raw or "").strip().replace(",", "")
    if s in ("", "-", "--", "N/A", "X"):
        return None
    return safe_float(s)


def fetch_tw_market_snapshot(
    dataset: str = "quotes",
    market: str = "twse",
    code: Optional[str] = None,
    *,
    timeout: float = 20.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch latest Taiwan TWSE/TPEx OpenAPI snapshot with 10-minute cache."""
    mkt = (market or "twse").strip().lower()
    if mkt not in _TW_CONFIG:
        raise ValueError("market must be 'twse' or 'tpex'")
    ds = (dataset or "quotes").strip().lower()
    if ds == "base" or ds not in _TW_CONFIG[mkt]:
        raise ValueError(f"Unsupported dataset {dataset!r} for {mkt}")

    url = _TW_CONFIG[mkt]["base"] + _TW_CONFIG[mkt][ds]
    now = time.monotonic()
    rows: Optional[List[Dict[str, Any]]] = None
    if executor is None:
        with _CACHE_LOCK:
            hit = _TW_SNAPSHOT_CACHE.get(url)
            if hit is not None and (now - hit[0]) < 600.0:
                rows = hit[1]

    if rows is None:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=url,
                timeout=timeout,
                source_id="global_stock_data",
                capability="tw_openapi",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            raise UpstreamTransportError(f"TW {mkt}/{ds} HTTP {resp.status_code}")
        parsed = resp.json()
        if not isinstance(parsed, list) or not parsed:
            raise UpstreamTransportError(f"TW {mkt}/{ds} returned empty array")
        rows = [r for r in parsed if isinstance(r, dict)]
        if executor is None:
            with _CACHE_LOCK:
                _TW_SNAPSHOT_CACHE[url] = (time.monotonic(), rows)

    code_clean = code.strip().upper() if isinstance(code, str) and code.strip() else None
    if code_clean is not None:
        rows = [
            r
            for r in rows
            if any(str(r.get(k, "")).strip().upper() == code_clean for k in _TW_CODE_KEYS)
        ]

    if ds not in ("quotes", "valuation"):
        return [dict(r) for r in rows]

    idx = 0 if mkt == "twse" else 1
    spec = _TW_QUOTE_MAP if ds == "quotes" else _TW_VAL_MAP
    attribution = TWSE_ATTRIBUTION if mkt == "twse" else TPEX_ATTRIBUTION
    out: List[Dict[str, Any]] = []
    for r in rows:
        item: Dict[str, Any] = {
            "date": _roc_to_iso_date(r.get("Date")),
            "market": mkt,
            "attribution": attribution,
        }
        for out_k, pair in spec.items():
            raw_v = r.get(pair[idx])
            item[out_k] = str(raw_v or "").strip() if out_k in ("code", "name") else _tw_num(raw_v)
        # Preserve honesty: when close is missing, official change=0 does NOT mean flat.
        if ds == "quotes" and item.get("close") is None:
            item["change"] = None
        out.append(item)
    return out


def fetch_tw_stock_overview(
    code: str,
    *,
    timeout: float = 20.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch latest quote + PE/PB/dividend yield for a single Taiwan stock (auto TWSE/TPEx)."""
    clean = str(code or "").strip().upper()
    for suffix in (".TWO", ".TW"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
            break
    if not _TW_CODE_RE.fullmatch(clean):
        raise ValueError(f"Invalid Taiwan stock code: {code!r}")

    for mkt in ("twse", "tpex"):
        q_rows = fetch_tw_market_snapshot(
            "quotes", mkt, clean, timeout=timeout, executor=executor, environment=environment
        )
        if q_rows:
            v_rows = fetch_tw_market_snapshot(
                "valuation", mkt, clean, timeout=timeout, executor=executor, environment=environment
            )
            out = dict(q_rows[0])
            for k in ("pe", "pb", "dividend_yield"):
                out[k] = v_rows[0].get(k) if v_rows else None
            out["valuation_date"] = v_rows[0].get("date") if v_rows else None
            out["available"] = True
            out["source"] = f"{mkt}_openapi"
            return out

    return {
        "available": False,
        "code": clean,
        "source": "twse_tpex_openapi",
        "note_zh": f"台湾证交所与柜买中心当日快照中未查到 {clean}。",
    }


def _eia_num(raw: Any) -> Optional[float]:
    cleaned = re.sub(r"<[^>]+>|&nbsp;", "", str(raw or "")).strip().replace(",", "")
    if cleaned in ("", "-", "--", "NA", "W"):
        return None
    return safe_float(cleaned)


def _eia_week_date(raw: str) -> Optional[str]:
    try:
        return datetime.strptime(raw.strip(), "%m/%d/%y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def fetch_eia_weekly_inventories(
    *,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch EIA official weekly WPSR petroleum & WNGSR natural gas inventories (S-tier)."""
    pet_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://ir.eia.gov/wpsr/table1.csv",
            timeout=timeout,
            source_id="global_stock_data",
            capability="eia_energy",
        ),
        executor=executor,
        environment=environment,
    )
    if pet_resp.status_code != 200:
        raise UpstreamTransportError(f"EIA WPSR table1.csv HTTP {pet_resp.status_code}")

    csv_rows = list(csv.reader(io.StringIO(pet_resp.text("utf-8").lstrip("\ufeff"))))
    if not csv_rows or len(csv_rows[0]) < 8 or csv_rows[0][0].strip() != "STUB_1":
        raise UpstreamTransportError("EIA WPSR table1.csv unexpected header")

    head = csv_rows[0]
    petroleum_rows: List[Dict[str, Any]] = []
    for row in csv_rows[1:]:
        if not row or row[0].strip() == "STUB_1":
            break
        vals = [_eia_num(x) for x in row[1:8]] + [None] * 7
        petroleum_rows.append(
            {
                "item": row[0].strip(),
                "value": vals[0],
                "week_ago": vals[1],
                "change": vals[2],
                "change_pct": vals[3],
                "year_ago": vals[4],
                "change_vs_year_ago": vals[5],
                "pct_vs_year_ago": vals[6],
            }
        )

    gas_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://ir.eia.gov/ngs/wngsr.json",
            timeout=timeout,
            source_id="global_stock_data",
            capability="eia_energy",
        ),
        executor=executor,
        environment=environment,
    )
    if gas_resp.status_code != 200:
        raise UpstreamTransportError(f"EIA WNGSR wngsr.json HTTP {gas_resp.status_code}")
    gas_json = json.loads(gas_resp.text("utf-8").lstrip("\ufeff"))
    gas_rows: List[Dict[str, Any]] = []
    for se in gas_json.get("series") or []:
        if not isinstance(se, dict):
            continue
        series_map = {
            d[0]: d[1] for d in (se.get("data") or []) if isinstance(d, list) and len(d) == 2
        }
        calc = se.get("calculated") or {}
        gas_rows.append(
            {
                "region": se.get("name"),
                "value": series_map.get(gas_json.get("current_week")),
                "week_ago": series_map.get(gas_json.get("week_ago")),
                "year_ago": series_map.get(gas_json.get("year_ago")),
                "net_change": calc.get("net_change"),
                "five_year_avg": calc.get("5yr-avg"),
                "pct_vs_year_ago": calc.get("pct-change_yrago"),
                "pct_vs_five_year_avg": calc.get("pct-chg_5yr-avg"),
            }
        )

    return {
        "available": bool(petroleum_rows or gas_rows),
        "petroleum": {
            "week": _eia_week_date(head[1]),
            "week_ago": _eia_week_date(head[2]),
            "year_ago": _eia_week_date(head[5]),
            "unit": "million barrels",
            "rows": petroleum_rows,
        },
        "natural_gas": {
            "week": gas_json.get("current_week"),
            "release_date": str(gas_json.get("release_date") or "")[:11] or None,
            "unit": "bcf",
            "rows": gas_rows,
        },
        "citation": EIA_INVENTORY_CITATION,
        "source": "eia_weekly_inventories",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_eia_energy_spot_prices(
    series: str = "WTI",
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch EIA spot daily prices (WTI / BRENT / HENRY_HUB; preserves negative WTI prices)."""
    key = (series or "WTI").strip().upper()
    if key not in _EIA_PRICE_URLS:
        raise ValueError(f"Unsupported EIA spot series {series!r}; expected WTI/BRENT/HENRY_HUB")
    if start and end and start > end:
        raise ValueError(f"start {start} is after end {end}")

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=_EIA_PRICE_URLS[key],
            timeout=timeout,
            source_id="global_stock_data",
            capability="eia_energy",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"EIA spot {key} HTTP {resp.status_code}")

    html_text = resp.text("utf-8")
    points: List[Dict[str, Any]] = []
    for label, cells_html in _EIA_ROW_RE.findall(html_text):
        m = _EIA_WEEK_RE.search(label.replace("&nbsp;", " "))
        if not m:
            continue
        d0 = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%Y %b %d").date()
        monday = d0 - timedelta(days=d0.weekday())
        for idx, raw_cell in enumerate(_EIA_CELL_RE.findall(cells_html)[:5]):
            price = _eia_num(raw_cell)
            if price is None:
                continue
            d_iso = (monday + timedelta(days=idx)).isoformat()
            if (start and d_iso < start) or (end and d_iso > end):
                continue
            points.append({"date": d_iso, "price": price})

    points.sort(key=lambda item: item["date"])
    return {
        "available": bool(points),
        "series": key,
        "unit": "USD/MMBtu" if key == "HENRY_HUB" else "USD/barrel",
        "count": len(points),
        "latest": points[-1] if points else None,
        "points": points,
        "tier_notice_zh": "现货日价由 EIA 转载自第三方（B 级），仅供个人研究，不可商用再分发。",
        "source": "eia_spot_prices",
    }


def _sdmx_num(raw: Any) -> Optional[float]:
    s = str(raw or "").strip()
    if s in ("", "NaN", "ND", "NA", "null"):
        return None
    return safe_float(s)


def fetch_bis_policy_rates(
    areas: Optional[Sequence[str]] = None,
    *,
    last: int = 1,
    start: Optional[str] = None,
    end: Optional[str] = None,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch BIS global central bank policy rates via SDMX CSV (S-tier)."""
    area_list = [str(a).strip().upper() for a in (areas or []) if str(a).strip()]
    for a in area_list:
        if len(a) != 2 or not a.isascii() or not a.isalpha():
            raise ValueError(f"Invalid BIS ISO-2 area code: {a!r}")
    key = "D." + "+".join(area_list)
    params: Dict[str, str] = {"format": "csv"}
    if start or end:
        if start:
            params["startPeriod"] = start
        if end:
            params["endPeriod"] = end
    else:
        params["lastNObservations"] = str(max(1, int(last)) + 10)

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://stats.bis.org/api/v1/data/WS_CBPOL/{key}/all",
            params=params,
            timeout=timeout,
            source_id="global_stock_data",
            capability="global_central_bank_rates",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"BIS policy rates HTTP {resp.status_code}")

    by_area: Dict[str, List[Dict[str, Any]]] = {}
    for row in csv.DictReader(io.StringIO(resp.text("utf-8"))):
        rate = _sdmx_num(row.get("OBS_VALUE"))
        area = (row.get("REF_AREA") or "").strip().upper()
        period = (row.get("TIME_PERIOD") or "").strip()
        if rate is None or not area or not period:
            continue
        title_parts = (row.get("TITLE") or "").split(" - ")
        name = title_parts[1].strip() if len(title_parts) > 2 else area
        by_area.setdefault(area, []).append(
            {
                "area": area,
                "name": name,
                "date": period,
                "rate": rate,
                "source_ref": (row.get("SOURCE_REF") or "").strip(),
            }
        )

    rates: List[Dict[str, Any]] = []
    for area in sorted(by_area):
        obs = sorted(by_area[area], key=lambda x: x["date"])
        rates.extend(obs if (start or end) else obs[-max(1, int(last)) :])

    return {
        "available": bool(rates),
        "count": len(rates),
        "rates": rates,
        "citation": BIS_CITATION,
        "source": "bis_policy_rates",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_ecb_rates_and_fx(
    *,
    currencies: Optional[Sequence[str]] = None,
    last: int = 1,
    timeout: float = 12.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch ECB key policy rates (DFR/MRR/MLFR) and Euro reference FX rates (S-tier)."""
    cur_list = [str(c).strip().upper() for c in (currencies or _ECB_FX_DEFAULT) if str(c).strip()]
    for c in cur_list:
        if len(c) != 3 or not c.isascii() or not c.isalpha():
            raise ValueError(f"Invalid ISO-3 currency code: {c!r}")

    fx_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://data-api.ecb.europa.eu/service/data/EXR/D.{'+'.join(cur_list)}.EUR.SP00.A",
            params={"lastNObservations": str(max(1, int(last))), "format": "csvdata"},
            timeout=timeout,
            source_id="global_stock_data",
            capability="global_central_bank_rates",
        ),
        executor=executor,
        environment=environment,
    )
    if fx_resp.status_code != 200:
        raise UpstreamTransportError(f"ECB EXR HTTP {fx_resp.status_code}")

    fx_rows: List[Dict[str, Any]] = []
    for r in csv.DictReader(io.StringIO(fx_resp.text("utf-8"))):
        val = _sdmx_num(r.get("OBS_VALUE"))
        key_str = (r.get("KEY") or "").strip()
        parts = key_str.split(".")
        if val is None or len(parts) < 3:
            continue
        fx_rows.append(
            {
                "currency": parts[2],
                "date": (r.get("TIME_PERIOD") or "").strip(),
                "rate_per_eur": val,
            }
        )

    rate_resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://data-api.ecb.europa.eu/service/data/FM/B.U2.EUR.4F.KR.DFR+MRR_FR+MLFR.LEV",
            params={"lastNObservations": str(max(1, int(last))), "format": "csvdata"},
            timeout=timeout,
            source_id="global_stock_data",
            capability="global_central_bank_rates",
        ),
        executor=executor,
        environment=environment,
    )
    key_rates: List[Dict[str, Any]] = []
    if rate_resp.status_code == 200:
        by_date: Dict[str, Dict[str, Any]] = {}
        name_map = {
            "DFR": "deposit_facility",
            "MRR_FR": "main_refinancing",
            "MLFR": "marginal_lending",
        }
        for r in csv.DictReader(io.StringIO(rate_resp.text("utf-8"))):
            val = _sdmx_num(r.get("OBS_VALUE"))
            d = (r.get("TIME_PERIOD") or "").strip()
            parts = (r.get("KEY") or "").split(".")
            if val is None or not d or len(parts) < 7:
                continue
            col = name_map.get(parts[6])
            if col:
                by_date.setdefault(d, {"date": d})[col] = val
        key_rates = [by_date[d] for d in sorted(by_date)]

    return {
        "available": bool(fx_rows or key_rates),
        "key_rates": key_rates,
        "fx": fx_rows,
        "citation": ECB_CITATION,
        "source": "ecb_statistics",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
