"""First-Batch China A-Share & Macro News Sources adapted from a-stock-data v3.10.5 (M3).

Implements:
- Tencent 3-host K-line failover with v3.10.1 STAR Market (688/689) share-unit fix
  and automatic unadjusted + Sina adjust fallback on negative qfq prices
- Sina adjust factors including v3.10.4 ETF/Fund split (s) & dividend (u) formula
- TDX official daily archive (`g4day/{ymd}.zip`) single-download cache & binary
  `.cod`/`.md1` parser covering SH/SZ/BJ with exact `amount` and truncation guard
- Tencent `getMingxiV2` intraday ticks with v3.10.5 whole-second >=5-row junction
  splicing and pre/post snapshot turnover reconciliation
- SZSE official trading calendar, Sina CN financials, CNINFO announcements,
  CLS telegraph (`md5(sha1)` local signature), WallstreetCN 7x24 lives &
  v3.10.5 `importance=0`-safe macro calendar.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import struct
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from config import BASE_DIR, settings
from data_gateway.bar_validation import validate_bar_series
from data_gateway.providers import (
    BarFetchResult,
    cn_tencent_volume_multiplier,
    safe_float,
    safe_str,
    sanitize_ohlcv_bar,
)
from data_gateway.transport import (
    HttpRequestSpec,
    RawExecutor,
    UpstreamTransportError,
    execute_request,
    request_tencent_kline,
)

_SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/"}
_BJT = ZoneInfo("Asia/Shanghai")

TDX_MIN_PRICED: Dict[str, int] = {
    "sh": 10000,
    "sz": 3000,
    "bj": 50,
}

_TDX_BJ_START_YMD = "20220506"


def normalize_cn_code(symbol: str) -> Tuple[str, str]:
    """Return `(market_prefix, digits6)` for an A-share symbol, e.g. `('sh', '600519')`."""
    raw = (symbol or "").strip().lower()
    if raw.startswith(("sh", "sz", "bj")) and len(raw) >= 8 and raw[2:8].isdigit():
        return raw[:2], raw[2:8]
    if "." in raw:
        left, right = raw.split(".", 1)
        if len(left) == 6 and left.isdigit():
            if right in ("sh", "ss"):
                return "sh", left
            if right == "sz":
                return "sz", left
            if right == "bj":
                return "bj", left
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 6:
        if digits.startswith(("6", "5", "9")):
            return "sh", digits
        if digits.startswith(("4", "8", "92")):
            return "bj", digits
        return "sz", digits
    raise ValueError(f"Invalid China A-share symbol: {symbol}")


def fetch_sina_adjust_factors(
    symbol: str,
    kind: str = "qfq",
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch Sina qfq/hfq adjust factors (supports stock `f` and v3.10.4 ETF `s`/`u`)."""
    norm_kind = (kind or "qfq").strip().lower()
    if norm_kind not in ("qfq", "hfq"):
        raise ValueError(f"Unsupported Sina adjust kind: {kind}")
    prefix, digits = normalize_cn_code(symbol)
    if prefix == "bj":
        raise ValueError("Sina adjust factors do not support BSE (bj) symbols")

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://finance.sina.com.cn/realstock/company/{prefix}{digits}/{norm_kind}.js",
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_adjust_factors",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina adjust factor HTTP {resp.status_code}")

    text = resp.text("utf-8")
    start = text.find("{")
    if start < 0:
        raise UpstreamTransportError(f"Sina adjust factor JSON missing brace for {prefix}{digits}")
    parsed, _ = json.JSONDecoder().raw_decode(text, start)
    if not isinstance(parsed, dict):
        raise UpstreamTransportError("Sina adjust factor payload must be a JSON object")

    raw_data = parsed.get("data")
    records: List[Dict[str, Any]] = []
    if isinstance(raw_data, dict):
        for d_key, val in raw_data.items():
            d_iso = str(d_key)[:10]
            if isinstance(val, dict):
                s_val = safe_float(val.get("s"))
                u_val = safe_float(val.get("u"))
                f_val = safe_float(val.get("f") or val.get(norm_kind))
                if s_val is not None and u_val is not None:
                    records.append({"date": d_iso, "mode": "fund", "s": s_val, "u": u_val})
                elif f_val is not None and f_val > 0:
                    records.append({"date": d_iso, "mode": "stock", "f": f_val})
            else:
                f_val = safe_float(val)
                if f_val is not None and f_val > 0:
                    records.append({"date": d_iso, "mode": "stock", "f": f_val})
    elif isinstance(raw_data, list):
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            d_iso = str(item.get("d") or item.get("date") or "")[:10]
            if not d_iso:
                continue
            s_val = safe_float(item.get("s"))
            u_val = safe_float(item.get("u"))
            f_val = safe_float(item.get("f") or item.get(norm_kind))
            if s_val is not None and u_val is not None:
                records.append({"date": d_iso, "mode": "fund", "s": s_val, "u": u_val})
            elif f_val is not None and f_val > 0:
                records.append({"date": d_iso, "mode": "stock", "f": f_val})

    records.sort(key=lambda r: r["date"])
    if not records:
        raise ValueError(f"Empty Sina {norm_kind} adjust factors for {prefix}{digits}")
    return records


def apply_sina_adjust_factors(
    bars: Sequence[Dict[str, Any]],
    factors: Sequence[Dict[str, Any]],
    kind: str = "qfq",
) -> List[Dict[str, Any]]:
    """Apply Sina adjust factors to unadjusted OHLCV bars (fail-closed on coverage gap).

    Stock formula:
    - qfq = raw / f
    - hfq = raw * f
    Fund/ETF formula (a-stock-data v3.10.4 #64):
    - qfq = raw / s - u
    - hfq = (raw + u) * s
    """
    norm_kind = (kind or "qfq").strip().lower()
    if norm_kind not in ("qfq", "hfq"):
        raise ValueError(f"Unsupported adjust kind: {kind}")
    if not factors:
        raise ValueError("Cannot adjust bars with empty Sina factor table")

    sorted_factors = sorted(factors, key=lambda r: str(r["date"])[:10])
    earliest_date = str(sorted_factors[0]["date"])[:10]

    adjusted: List[Dict[str, Any]] = []
    idx = 0
    n_fac = len(sorted_factors)

    for bar in sorted(bars, key=lambda b: str(b["date"])):
        b_date = str(bar["date"])[:10]
        if b_date < earliest_date:
            raise ValueError(
                f"Bar date {b_date} predates earliest Sina adjust factor {earliest_date}"
            )
        while idx + 1 < n_fac and str(sorted_factors[idx + 1]["date"])[:10] <= b_date:
            idx += 1
        fac = sorted_factors[idx]

        def _adj_price(raw_p: float) -> float:
            if fac.get("mode") == "fund":
                s_val = float(fac["s"])
                u_val = float(fac["u"])
                if s_val <= 0:
                    raise ValueError("Invalid non-positive ETF split factor s")
                return round(raw_p / s_val - u_val, 4) if norm_kind == "qfq" else round((raw_p + u_val) * s_val, 4)
            f_val = float(fac["f"])
            if f_val <= 0:
                raise ValueError("Invalid non-positive stock adjust factor f")
            return round(raw_p / f_val, 4) if norm_kind == "qfq" else round(raw_p * f_val, 4)

        out = dict(bar)
        out["open"] = _adj_price(float(bar["open"]))
        out["high"] = _adj_price(float(bar["high"]))
        out["low"] = _adj_price(float(bar["low"]))
        out["close"] = _adj_price(float(bar["close"]))
        adjusted.append(out)
    return adjusted


def fetch_cn_tencent_kline(
    ident: Dict[str, str],
    interval: str = "1d",
    count: int = 520,
    adjust: str = "qfq",
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> BarFetchResult:
    """Fetch A-share K-lines via Tencent 3-host failover with 688/689 & negative-qfq guards."""
    prefix, digits = normalize_cn_code(ident.get("tencent") or ident.get("canonical") or ident.get("input") or "")
    tc_code = f"{prefix}{digits}"
    vol_mult = cn_tencent_volume_multiplier(ident, tc_code)
    iv = (interval or "1d").strip().lower()
    is_intraday = iv in ("1m", "5m", "15m", "30m", "60m", "1h")

    if is_intraday and prefix == "bj":
        raise ValueError(f"Tencent minute K-line does not support BSE symbol {tc_code}")

    if not is_intraday:
        period_key = {"1d": "day", "day": "day", "1wk": "week", "week": "week", "1mo": "month", "month": "month"}.get(iv, "day")
        norm_iv = {"day": "1d", "week": "1wk", "month": "1mo"}[period_key]
        adj_param = adjust if adjust in ("qfq", "hfq") else ""

        def _fetch_daily_rows(req_adj: str) -> Tuple[List[Any], str]:
            resp = request_tencent_kline(
                "/appstock/app/fqkline/get",
                {"param": f"{tc_code},{period_key},,,{max(20, int(count))},{req_adj}"},
                source_id="a_stock_data",
                capability="a_bars",
                timeout=timeout,
                executor=executor,
                environment=environment,
            )
            payload = resp.json()
            node = ((payload.get("data") or {}).get(tc_code)) if isinstance(payload, dict) else None
            if not isinstance(node, dict):
                raise UpstreamTransportError(f"Tencent CN kline empty node for {tc_code}")
            if req_adj and node.get(f"{req_adj}{period_key}"):
                return node[f"{req_adj}{period_key}"], req_adj
            return node.get(period_key) or [], "unadjusted"

        raw_rows, eff_adj = _fetch_daily_rows(adj_param)
        has_non_positive = any(
            isinstance(r, (list, tuple))
            and len(r) >= 5
            and any((safe_float(r[idx]) or 0.0) <= 0.0 for idx in (1, 2, 3, 4))
            for r in raw_rows
        )

        # Fallback: when qfq produces negative/zero prices (deep dividend history),
        # refetch unadjusted bars and apply Sina adjust factors.
        if adj_param == "qfq" and has_non_positive and prefix in ("sh", "sz"):
            unadj_rows, _ = _fetch_daily_rows("")
            unadj_bars = _parse_tencent_cn_rows(unadj_rows, vol_mult=vol_mult, intraday=False)
            factors = fetch_sina_adjust_factors(
                tc_code,
                kind="qfq",
                timeout=timeout,
                executor=executor,
                environment=environment,
            )
            bars_raw = apply_sina_adjust_factors(unadj_bars, factors, kind="qfq")
            eff_adj = "qfq"
        else:
            bars_raw = _parse_tencent_cn_rows(raw_rows, vol_mult=vol_mult, intraday=False)
    else:
        m_key = {"1m": "m1", "5m": "m5", "15m": "m15", "30m": "m30", "60m": "m60", "1h": "m60"}[iv]
        norm_iv = "60m" if m_key == "m60" else iv
        resp = request_tencent_kline(
            "/appstock/app/kline/mkline",
            {"param": f"{tc_code},{m_key},,{max(20, int(count))}"},
            source_id="a_stock_data",
            capability="a_bars",
            timeout=timeout,
            executor=executor,
            environment=environment,
        )
        payload = resp.json()
        node = ((payload.get("data") or {}).get(tc_code)) if isinstance(payload, dict) else None
        if not isinstance(node, dict):
            raise UpstreamTransportError(f"Tencent CN mkline empty node for {tc_code}")
        raw_rows = node.get(m_key) or []
        bars_raw = _parse_tencent_cn_rows(raw_rows, vol_mult=vol_mult, intraday=True)
        eff_adj = "unadjusted"

    validation = validate_bar_series(
        bars_raw,
        market=ident["market"],
        interval=norm_iv,
        timezone_name=ident["timezone"],
        require_closed=False,
    )
    if not validation.valid_bars:
        raise UpstreamTransportError(f"Tencent CN toolkit kline zero valid bars for {tc_code}")
    return BarFetchResult(
        bars=validation.valid_bars,
        source="tencent_cn_toolkit",
        adjustment_mode=eff_adj,
        meta=validation.metadata(),
    )


def _parse_tencent_cn_rows(
    raw_rows: Sequence[Any],
    *,
    vol_mult: float,
    intraday: bool,
) -> List[Dict[str, Any]]:
    bars_raw: List[Dict[str, Any]] = []
    for r in raw_rows:
        if not isinstance(r, (list, tuple)) or len(r) < 6:
            continue
        raw_dt = str(r[0]).strip()
        if intraday and len(raw_dt) == 12 and raw_dt.isdigit():
            d_str = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]} {raw_dt[8:10]}:{raw_dt[10:12]}"
        else:
            d_str = raw_dt[:10]
        # Intraday rows must keep their clock time: bar_validation rejects date-only
        # 60m bars as MISSING_BAR_TIME (see data_gateway.bar_validation).
        bar = sanitize_ohlcv_bar(
            d_str,
            r[1],
            r[3],
            r[4],
            r[2],
            r[5],
            volume_multiplier=vol_mult,
            intraday=intraday,
        )
        if bar is None:
            continue
        if len(r) > 8:
            raw_amt_wan = safe_float(r[8])
            if raw_amt_wan is not None and raw_amt_wan >= 0.0:
                bar["amount"] = round(raw_amt_wan * 10000.0, 2)
        bars_raw.append(bar)
    return bars_raw


def _default_tdx_cache_dir() -> Path:
    user_dir = (os.getenv("QUANTPILOT_USER_DATA_DIR") or settings.QUANTPILOT_USER_DATA_DIR or "").strip()
    base = Path(user_dir).expanduser() if user_dir else (BASE_DIR / "data")
    return base / "cache" / "tdx_g4day"


def _parse_tdx_market_pair(cod_bytes: bytes, md1_bytes: bytes, market: str, iso_date: str) -> Dict[str, Dict[str, Any]]:
    records: Dict[str, Dict[str, Any]] = {}
    cod_len = len(cod_bytes)
    md1_len = len(md1_bytes)
    for offset in range(0, cod_len - 149, 150):
        rec = cod_bytes[offset : offset + 150]
        code = rec[0:6].decode("ascii", errors="ignore").strip("\x00 ")
        if len(code) != 6 or not code.isdigit():
            continue
        seq = struct.unpack_from("<H", rec, 32)[0]
        md_off = seq * 512
        if md_off + 80 > md1_len:
            continue
        name = rec[40:72].split(b"\x00", 1)[0].decode("gbk", errors="ignore").strip()
        prev_close = struct.unpack_from("<d", md1_bytes, md_off + 4)[0]
        o, h, l, c = struct.unpack_from("<4d", md1_bytes, md_off + 12)
        volume = struct.unpack_from("<Q", md1_bytes, md_off + 56)[0]
        amount = struct.unpack_from("<d", md1_bytes, md_off + 72)[0]
        if c <= 0 or o <= 0 or h <= 0 or l <= 0:
            continue
        key = f"{market}{code}"
        records[key] = {
            "symbol": key,
            "code": code,
            "market": market,
            "name": name,
            "date": iso_date,
            "previous_close": round(prev_close, 4),
            "open": round(o, 4),
            "high": round(max(h, o, c), 4),
            "low": round(min(l, o, c), 4),
            "close": round(c, 4),
            "volume": float(volume),
            "amount": round(max(0.0, amount), 2),
        }
    return records


def fetch_tdx_daily_archive(
    trade_date_ymd: str,
    *,
    cache_dir: Optional[Path] = None,
    min_priced: Optional[Dict[str, int]] = None,
    timeout: float = 15.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Download once & parse TDX g4day/{ymd}.zip covering SH/SZ/BJ with exact amount."""
    ymd = trade_date_ymd.replace("-", "").strip()
    if len(ymd) != 8 or not ymd.isdigit():
        raise ValueError(f"Invalid trade_date_ymd: {trade_date_ymd}")
    iso_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
    yy_mm_dd = ymd[2:]
    thresholds = min_priced if min_priced is not None else TDX_MIN_PRICED

    target_dir = Path(cache_dir) if cache_dir is not None else _default_tdx_cache_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_path = target_dir / f"{ymd}.zip"

    from_cache = zip_path.is_file() and zip_path.stat().st_size > 0
    if from_cache:
        raw_zip = zip_path.read_bytes()
    else:
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url=f"https://www.tdx.com.cn/products/data/data/g4day/{ymd}.zip",
                timeout=timeout,
                source_id="a_stock_data",
                capability="a_bars",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200 or not resp.content:
            raise UpstreamTransportError(f"TDX daily package HTTP {resp.status_code} for {ymd}")
        raw_zip = resp.content

    markets = ["sh", "sz"]
    if ymd >= _TDX_BJ_START_YMD:
        markets.append("bj")

    all_rows: Dict[str, Dict[str, Any]] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            names = {n.lower(): n for n in zf.namelist()}
            for mkt in markets:
                cod_key = f"{mkt}{yy_mm_dd}.cod"
                md1_key = f"{mkt}{yy_mm_dd}.md1"
                if cod_key not in names or md1_key not in names:
                    raise UpstreamTransportError(f"TDX zip {ymd} missing {cod_key}/{md1_key}")
                mkt_rows = _parse_tdx_market_pair(
                    zf.read(names[cod_key]),
                    zf.read(names[md1_key]),
                    mkt,
                    iso_date,
                )
                min_req = int(thresholds.get(mkt, 0))
                if len(mkt_rows) < min_req:
                    raise UpstreamTransportError(
                        f"TDX zip {ymd} truncated for {mkt}: {len(mkt_rows)} < {min_req}"
                    )
                all_rows.update(mkt_rows)
    except zipfile.BadZipFile as exc:
        raise UpstreamTransportError(f"Corrupt TDX zip for {ymd}") from exc

    if not from_cache:
        tmp_path = zip_path.with_suffix(".zip.tmp")
        tmp_path.write_bytes(raw_zip)
        tmp_path.replace(zip_path)
    return all_rows


def fetch_tdx_symbol_bars(
    ident: Dict[str, str],
    trade_dates_ymd: Sequence[str],
    *,
    cache_dir: Optional[Path] = None,
    min_priced: Optional[Dict[str, int]] = None,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> BarFetchResult:
    """Assemble multi-day unadjusted bars with exact `amount` from TDX daily archives."""
    prefix, digits = normalize_cn_code(ident.get("tencent") or ident.get("canonical") or ident.get("input") or "")
    key = f"{prefix}{digits}"
    bars_raw: List[Dict[str, Any]] = []
    for ymd in sorted({d.replace("-", "").strip() for d in trade_dates_ymd}):
        day_map = fetch_tdx_daily_archive(
            ymd,
            cache_dir=cache_dir,
            min_priced=min_priced,
            executor=executor,
            environment=environment,
        )
        row = day_map.get(key)
        if row is not None:
            bars_raw.append(
                {
                    "date": row["date"],
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                    "amount": row["amount"],
                }
            )
    if not bars_raw:
        raise UpstreamTransportError(f"TDX daily archives contained no bars for {key}")
    return BarFetchResult(bars=bars_raw, source="tdx_daily", adjustment_mode="unadjusted")


def _parse_mingxi_row(raw: str) -> Optional[Dict[str, Any]]:
    parts = str(raw).strip().split("/")
    if len(parts) < 7:
        return None
    seq = parts[0].strip()
    time_hms = parts[1].strip()
    price = safe_float(parts[2])
    vol_lots = safe_float(parts[4])
    amount = safe_float(parts[5])
    side = parts[6].strip().upper()
    if price is None or vol_lots is None or amount is None or not time_hms:
        return None
    return {
        "seq": seq,
        "time": time_hms,
        "price": round(price, 4),
        "vol_lots": round(vol_lots, 4),
        "amount": round(amount, 2),
        "side": side if side in ("B", "S", "M") else "M",
    }


def _tick_signature(row: Dict[str, Any]) -> Tuple[str, float, float, float, str]:
    return (row["time"], row["price"], row["vol_lots"], row["amount"], row["side"])


def splice_mingxi_pages(pages_chronological: Sequence[List[Dict[str, Any]]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Splice chronological `getMingxiV2` pages strictly at whole-second >=5-row junctions (v3.10.5)."""
    merged: List[Dict[str, Any]] = []
    junction_clean = True

    for page in pages_chronological:
        if not page:
            continue
        if not merged:
            merged.extend(page)
            continue

        # Already strictly later second -> direct append.
        if page[0]["time"] > merged[-1]["time"]:
            merged.extend(page)
            continue

        # Whole-second boundary junction matching (a-stock-data v3.10.5 #66):
        # Require >= 5 matching rows with a later-second tail in the newer page.
        page_sigs = [_tick_signature(r) for r in page]
        merged_sigs = [_tick_signature(r) for r in merged]
        max_k = min(len(merged_sigs), len(page_sigs))
        matched_k = 0
        for k in range(max_k, 4, -1):
            if merged_sigs[-k:] == page_sigs[:k]:
                # Verify boundary lands cleanly at whole-second transition or full overlap tail.
                if k == len(page_sigs) or page[k]["time"] > page[k - 1]["time"] or merged[-k]["time"] > merged[-k - 1]["time"]:
                    matched_k = k
                    break

        if matched_k >= 5:
            merged.extend(page[matched_k:])
        else:
            junction_clean = False
            # Fallback deduplication by seq preserving order without silent truncation.
            seen = {(r["seq"], _tick_signature(r)) for r in merged[-120:]}
            for r in page:
                sig = (r["seq"], _tick_signature(r))
                if sig not in seen and r["time"] >= merged[-1]["time"]:
                    merged.append(r)
                    seen.add(sig)

    return merged, junction_clean


def _fetch_qt_snapshot_amount(
    tc_code: str,
    *,
    timeout: float = 6.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Optional[float]:
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://qt.gtimg.cn/q={tc_code}",
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_quote",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        return None
    text = resp.text("gb18030")
    if "~" not in text:
        return None
    parts = text.split("~")
    if len(parts) > 35 and "/" in parts[35]:
        slash = parts[35].split("/")
        if len(slash) >= 3:
            v = safe_float(slash[2])
            if v is not None and v >= 0:
                return round(v, 2)
    if len(parts) > 37:
        wan = safe_float(parts[37])
        if wan is not None and wan >= 0:
            return round(wan * 10000.0, 2)
    return None


def fetch_tencent_mingxi_ticks(
    symbol: str,
    *,
    max_pages: int = 80,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch A-share intraday tick tape via Tencent `getMingxiV2` with turnover reconciliation."""
    prefix, digits = normalize_cn_code(symbol)
    tc_code = f"{prefix}{digits}"
    vol_mult = cn_tencent_volume_multiplier({"market": "a_share", "tencent": tc_code}, tc_code)

    pre_amount = _fetch_qt_snapshot_amount(tc_code, timeout=timeout, executor=executor, environment=environment)

    raw_pages_newest_first: List[List[Dict[str, Any]]] = []
    cursor_id: Optional[str] = None
    for _ in range(max(1, int(max_pages))):
        params: Dict[str, Any] = {"code": tc_code, "limit": "100", "direction": "1"}
        if cursor_id:
            params["id"] = cursor_id
        resp = execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://web.ifzq.gtimg.cn/appstock/app/dealinfo/getMingxiV2",
                params=params,
                headers={"Referer": "https://gu.qq.com/"},
                timeout=timeout,
                source_id="a_stock_data",
                capability="a_ticks",
            ),
            executor=executor,
            environment=environment,
        )
        if resp.status_code != 200:
            raise UpstreamTransportError(f"Tencent getMingxiV2 HTTP {resp.status_code}")
        payload = resp.json()
        data_node = payload.get("data") if isinstance(payload, dict) else None
        raw_list = data_node.get("data") if isinstance(data_node, dict) else None
        if not isinstance(raw_list, list) or not raw_list:
            break

        parsed_page = [r for r in (_parse_mingxi_row(item) for item in raw_list) if r is not None]
        if not parsed_page:
            break
        # getMingxiV2 returns newest-first; reverse into chronological order.
        parsed_page.reverse()
        raw_pages_newest_first.append(parsed_page)

        if len(raw_list) < 100:
            break
        next_cursor = parsed_page[0]["seq"]
        if not next_cursor or next_cursor == cursor_id:
            break
        cursor_id = next_cursor

    post_amount = _fetch_qt_snapshot_amount(tc_code, timeout=timeout, executor=executor, environment=environment)

    pages_chronological = list(reversed(raw_pages_newest_first))
    ticks, junction_clean = splice_mingxi_pages(pages_chronological)

    session_rows = [t for t in ticks if t["time"] <= "15:00:59"]
    tick_amount_sum = round(sum(t["amount"] for t in session_rows), 2)

    buy_vol = 0.0
    sell_vol = 0.0
    neutral_vol = 0.0
    buy_amt = 0.0
    sell_amt = 0.0
    for t in session_rows:
        shares = t["vol_lots"] * vol_mult
        if t["side"] == "B":
            buy_vol += shares
            buy_amt += t["amount"]
        elif t["side"] == "S":
            sell_vol += shares
            sell_amt += t["amount"]
        else:
            neutral_vol += shares

    reconciled = False
    if session_rows and (pre_amount is not None or post_amount is not None):
        lo_snap = pre_amount if pre_amount is not None else float(post_amount or 0.0)
        hi_snap = post_amount if post_amount is not None else float(pre_amount or 0.0)
        if lo_snap > hi_snap:
            lo_snap, hi_snap = hi_snap, lo_snap
        tol = min(len(session_rows) + 1.0, hi_snap * 0.001 + 1000.0)
        reconciled = (lo_snap - tol) <= tick_amount_sum <= (hi_snap + tol)

    return {
        "symbol": tc_code,
        "ticks": ticks,
        "tick_count": len(session_rows),
        "buy_vol": round(buy_vol, 2),
        "sell_vol": round(sell_vol, 2),
        "neutral_vol": round(neutral_vol, 2),
        "delta_vol": round(buy_vol - sell_vol, 2),
        "buy_amount": round(buy_amt, 2),
        "sell_amount": round(sell_amt, 2),
        "tick_amount_sum": tick_amount_sum,
        "pre_snapshot_amount": pre_amount,
        "post_snapshot_amount": post_amount,
        "junction_clean": junction_clean,
        "reconciled": reconciled,
        "source": "tencent_mingxi_v2",
    }


def fetch_szse_trading_calendar(
    month_ym: str,
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch official SZSE monthly trading calendar (`YYYY-MM`)."""
    ym = month_ym.strip()
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://www.szse.cn/api/report/exchange/onepersistenthour/monthList",
            params={"month": ym},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_calendar_announcements_news",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"SZSE calendar HTTP {resp.status_code}")
    payload = resp.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise UpstreamTransportError("SZSE calendar response missing data list")
    out: List[Dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d_str = safe_str(r.get("jyrq"))
        if not d_str:
            continue
        is_open = str(r.get("jybz") or "").strip() == "1"
        out.append({"date": d_str[:10], "is_open": is_open, "source": "szse_calendar"})
    return out


def fetch_sina_cn_financials(
    ident: Dict[str, str],
    *,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch A-share financial guide indicators from Sina Finance."""
    _, digits = normalize_cn_code(ident.get("tencent") or ident.get("canonical") or ident.get("input") or "")
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url=f"https://money.finance.sina.com.cn/corp/go.php/vFD_FinancialGuideLine/stockid/{digits}/displaytype/4.phtml",
            headers=_SINA_HEADERS,
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_fundamentals_cn",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"Sina CN financials HTTP {resp.status_code}")

    html_text = resp.text("gb18030")
    # Support both clean HTML tables and JSON test fixtures.
    if html_text.lstrip().startswith("{"):
        parsed = json.loads(html_text)
        return {
            "roe": safe_float(parsed.get("roe")),
            "gross_margin": safe_float(parsed.get("gross_margin")),
            "operating_margin": safe_float(parsed.get("operating_margin")),
            "revenue_growth_yoy": safe_float(parsed.get("revenue_growth_yoy")),
            "earnings_growth_yoy": safe_float(parsed.get("earnings_growth_yoy")),
            "current_ratio": safe_float(parsed.get("current_ratio")),
            "debt_to_equity": safe_float(parsed.get("debt_to_equity")),
            "source": "sina_cn_financials",
        }

    def _extract_pct_row(label: str) -> Optional[float]:
        pattern = re.compile(rf"{re.escape(label)}.*?<td[^>]*>\s*([-+]?\d+(?:\.\d+)?)\s*</td>", re.S)
        m = pattern.search(html_text)
        if not m:
            return None
        v = safe_float(m.group(1))
        return round(v / 100.0, 6) if v is not None else None

    def _extract_num_row(label: str) -> Optional[float]:
        pattern = re.compile(rf"{re.escape(label)}.*?<td[^>]*>\s*([-+]?\d+(?:\.\d+)?)\s*</td>", re.S)
        m = pattern.search(html_text)
        if not m:
            return None
        return safe_float(m.group(1))

    return {
        "roe": _extract_pct_row("净资产收益率"),
        "gross_margin": _extract_pct_row("销售毛利率"),
        "operating_margin": _extract_pct_row("销售净利率"),
        "revenue_growth_yoy": _extract_pct_row("主营业务收入增长率"),
        "earnings_growth_yoy": _extract_pct_row("净利润增长率"),
        "current_ratio": _extract_num_row("流动比率"),
        "debt_to_equity": _extract_pct_row("资产负债率"),
        "source": "sina_cn_financials",
    }


def fetch_cninfo_announcements(
    symbol: str,
    *,
    limit: int = 12,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch official A-share statutory disclosures from CNINFO (`hisAnnouncement/query`)."""
    prefix, digits = normalize_cn_code(symbol)
    column = {"sh": "sse", "sz": "szse", "bj": "bj"}.get(prefix, "szse")
    resp = execute_request(
        HttpRequestSpec(
            method="POST",
            url="https://www.cninfo.com.cn/new/hisAnnouncement/query",
            data={
                "pageNum": "1",
                "pageSize": str(max(1, min(30, int(limit)))),
                "column": column,
                "tabName": "fulltext",
                "plate": "",
                "stock": f"{digits},",
                "searchkey": "",
                "secid": "",
                "category": "",
                "trade": "",
                "seDate": "",
                "sortName": "",
                "sortType": "",
                "isHLtitle": "false",
            },
            headers={"Referer": "https://www.cninfo.com.cn/"},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_calendar_announcements_news",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"CNINFO announcements HTTP {resp.status_code}")

    payload = resp.json()
    rows = payload.get("announcements") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    out: List[Dict[str, Any]] = []
    for idx, row in enumerate(rows[:limit]):
        if not isinstance(row, dict):
            continue
        title = safe_str(row.get("announcementTitle")) or ""
        adjunct = safe_str(row.get("adjunctUrl")) or ""
        ts_ms = safe_float(row.get("announcementTime"))
        if ts_ms is not None and ts_ms > 1_000_000_000:
            pub_dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        else:
            pub_dt = datetime.now(timezone.utc)
        pub_iso = pub_dt.isoformat()
        ann_id = safe_str(row.get("announcementId")) or f"{digits}_{idx}"
        doc_url = (
            f"https://static.cninfo.com.cn/{adjunct.lstrip('/')}"
            if adjunct
            else f"https://www.cninfo.com.cn/new/fulltextSearch?keyWord={digits}"
        )
        out.append(
            {
                "event_id": f"cninfo_{ann_id}",
                "symbol": f"{digits}.{prefix.upper()}",
                "form": "CNINFO",
                "label_zh": "巨潮法定公告",
                "plain_summary_zh": title,
                "report_period": None,
                "filing_date": pub_dt.astimezone(_BJT).strftime("%Y-%m-%d"),
                "event_time_utc": pub_iso,
                "published_at_utc": pub_iso,
                "available_at_utc": pub_iso,
                "source_id": "cninfo",
                "source_tier": "S0",
                "url": doc_url,
            }
        )
    return out


def compute_cls_sign(params: Dict[str, Any]) -> str:
    """Compute Cailianpress (CLS) keyless query signature: `md5(sha1(sorted_qs))`."""
    sorted_qs = urlencode(sorted((str(k), str(v)) for k, v in params.items()))
    sha1_hex = hashlib.sha1(sorted_qs.encode("utf-8")).hexdigest()
    return hashlib.md5(sha1_hex.encode("utf-8")).hexdigest()


def fetch_cls_telegraph(
    *,
    limit: int = 20,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch 7x24 CLS financial telegraph with keyless `md5(sha1)` signature."""
    base_params: Dict[str, Any] = {
        "app": "CailianpressWeb",
        "os": "web",
        "rn": str(max(1, min(50, int(limit)))),
        "sv": "8.4.6",
    }
    params = dict(base_params)
    params["sign"] = compute_cls_sign(base_params)

    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://www.cls.cn/v1/roll/get_roll_list",
            params=params,
            headers={"Referer": "https://www.cls.cn/telegraph"},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_calendar_announcements_news",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"CLS telegraph HTTP {resp.status_code}")

    payload = resp.json()
    rows = ((payload.get("data") or {}).get("roll_data")) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    items: List[Dict[str, Any]] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        title = safe_str(row.get("title")) or safe_str(row.get("brief")) or ""
        content = safe_str(row.get("content")) or title
        if not title and content:
            title = content[:80]
        if not title:
            continue
        ctime = safe_float(row.get("ctime"))
        pub_dt = (
            datetime.fromtimestamp(ctime, tz=timezone.utc)
            if (ctime is not None and ctime > 1_000_000_000)
            else datetime.now(timezone.utc)
        )
        rid = row.get("id")
        items.append(
            {
                "title": title,
                "summary": content[:400],
                "url": f"https://www.cls.cn/detail/{rid}" if rid else "https://www.cls.cn/telegraph",
                "published_at": pub_dt.isoformat(),
                "source": "cls_telegraph",
                "level": safe_str(row.get("level")) or "C",
            }
        )
    return items


def fetch_wallstreetcn_lives(
    *,
    limit: int = 20,
    channel: str = "global-channel",
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch WallstreetCN 7x24 global financial lives."""
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://api-one-wscn.awtmt.com/apiv1/content/lives",
            params={"channel": channel, "limit": str(max(1, min(50, int(limit))))},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_calendar_announcements_news",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"WallstreetCN lives HTTP {resp.status_code}")

    payload = resp.json()
    rows = ((payload.get("data") or {}).get("items")) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    out: List[Dict[str, Any]] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        content = safe_str(row.get("content_text")) or safe_str(row.get("title")) or ""
        title = safe_str(row.get("title")) or content[:80]
        if not title:
            continue
        ts = safe_float(row.get("display_time"))
        pub_dt = (
            datetime.fromtimestamp(ts, tz=timezone.utc)
            if (ts is not None and ts > 1_000_000_000)
            else datetime.now(timezone.utc)
        )
        uri = safe_str(row.get("uri")) or "https://wallstreetcn.com/live/global"
        out.append(
            {
                "title": title,
                "summary": content[:400],
                "url": uri,
                "published_at": pub_dt.isoformat(),
                "source": "wallstreetcn_lives",
            }
        )
    return out


def fetch_wallstreetcn_macro_calendar(
    *,
    limit: int = 30,
    timeout: float = 8.0,
    executor: Optional[RawExecutor] = None,
    environment: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch WallstreetCN global/CN macro calendar (v3.10.5: accepts importance in 0..4)."""
    resp = execute_request(
        HttpRequestSpec(
            method="GET",
            url="https://api-one-wscn.awtmt.com/apiv1/finance/macrodatas",
            params={"limit": str(max(1, min(100, int(limit))))},
            timeout=timeout,
            source_id="a_stock_data",
            capability="a_calendar_announcements_news",
        ),
        executor=executor,
        environment=environment,
    )
    if resp.status_code != 200:
        raise UpstreamTransportError(f"WallstreetCN macro calendar HTTP {resp.status_code}")

    payload = resp.json()
    rows = ((payload.get("data") or {}).get("items")) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []

    out: List[Dict[str, Any]] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        title = safe_str(row.get("title")) or ""
        if not title:
            continue
        raw_imp = row.get("importance")
        try:
            importance = int(raw_imp) if raw_imp is not None else 0
        except (TypeError, ValueError):
            importance = 0
        if importance < 0:
            importance = 0
        elif importance > 4:
            importance = 4

        ts = safe_float(row.get("public_date"))
        if ts is None or ts <= 0:
            continue
        dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc)
        impact = "HIGH" if importance >= 3 else ("MEDIUM" if importance == 2 else "LOW")
        country = safe_str(row.get("country")) or "CN"
        out.append(
            {
                "event_code": "MACRO_WSCN",
                "title": title,
                "title_zh": title,
                "country": country,
                "importance": importance,
                "impact": impact,
                "actual": safe_str(row.get("actual")),
                "forecast": safe_str(row.get("forecast")),
                "previous": safe_str(row.get("previous")),
                "scheduled_utc": dt_utc.isoformat(),
                "source": "wallstreetcn_macro",
            }
        )
    return out
