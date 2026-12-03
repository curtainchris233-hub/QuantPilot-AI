"""Unified Market Data Integrity, OHLCV Anomaly Detection & Quality Audit Engine (V2.0 Phase 1).

Deterministic, pure-logic anomaly checks over OHLCV bars, quotes, and fundamental snapshots:
- OHLC structural invariants (`high >= max(open, close)`, `low <= min(open, close)`, prices > 0, volume >= 0)
- Timestamp monotonicity & duplicate detection
- Extreme single-bar jump outliers (cross-referenced with `split_guard` metadata)
- Unexpected calendar trading gaps on daily bar series
- Freshness & fundamental coverage scoring
- Honest status grading (`HEALTHY` | `WARN` | `DEGRADED` | `UNAVAILABLE`), never fabricating missing data
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from data_gateway.quality import QualityStatus, normalize_quality_status

CORE_FUNDAMENTAL_CHECK_FIELDS = (
    "market_cap",
    "pe_ttm",
    "pb",
    "ps_ttm",
    "ev_ebitda",
    "roe",
    "gross_margin",
    "operating_margin",
    "revenue_growth_yoy",
    "earnings_growth_yoy",
    "debt_to_equity",
    "current_ratio",
    "free_cash_flow",
    "total_revenue",
    "net_income",
    "operating_cash_flow",
    "total_assets",
    "total_liabilities",
    "shareholders_equity",
    "roic",
)


def _finite_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _bar_key(bar: Mapping[str, Any]) -> str:
    raw_time = bar.get("time")
    if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool) and raw_time > 0:
        return str(int(raw_time))
    return str(bar.get("date") or bar.get("label") or "").strip()


def audit_ohlcv_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    market: str = "us_equity",
    interval: str = "1d",
    timezone_name: str = "America/New_York",
    source: str = "unknown",
    quality_status: str = QualityStatus.EOD,
    split_guard_meta: Optional[Mapping[str, Any]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Run deterministic OHLCV structural, ordering, outlier, gap, and freshness audits."""
    norm_quality = normalize_quality_status(quality_status)
    anomalies: List[Dict[str, Any]] = []
    bars_list = list(bars or [])
    if not bars_list:
        anomalies.append(
            {
                "code": "EMPTY_SERIES",
                "severity": "HIGH",
                "date": None,
                "detail_zh": f"{symbol} 未获取到任何有效 {interval} 历史 K 线。",
            }
        )
        return {
            "symbol": symbol,
            "market": market,
            "interval": interval,
            "timezone": timezone_name,
            "source": source,
            "quality_status": QualityStatus.UNAVAILABLE,
            "bar_count": 0,
            "date_start": None,
            "date_end": None,
            "status": "UNAVAILABLE",
            "score": 0,
            "anomaly_count": len(anomalies),
            "checks": {
                "ohlc_structure_errors": 0,
                "timestamp_order_errors": 0,
                "price_outlier_count": 0,
                "trading_gap_count": 0,
                "stale_data": True,
            },
            "anomalies": anomalies,
        }

    is_crypto = market == "crypto"
    is_daily = str(interval or "1d").strip().lower() in ("1d", "1day")
    jump_threshold = 0.45 if is_crypto else 0.25
    max_gap_days = 2 if is_crypto else 6

    structure_errors = 0
    order_errors = 0
    outlier_count = 0
    gap_count = 0

    prev_key: Optional[str] = None
    prev_close: Optional[float] = None
    prev_date: Optional[date] = None

    split_healed_date = (
        str(split_guard_meta.get("split_date") or "")[:10]
        if isinstance(split_guard_meta, Mapping) and split_guard_meta.get("split_healed")
        else None
    )

    for idx, bar in enumerate(bars_list):
        d_str = str(bar.get("date") or bar.get("label") or "").strip()
        k_str = _bar_key(bar)
        o_v = _finite_float(bar.get("open"))
        h_v = _finite_float(bar.get("high"))
        l_v = _finite_float(bar.get("low"))
        c_v = _finite_float(bar.get("close"))
        v_v = _finite_float(bar.get("volume"))

        # 1. OHLC structural & positivity invariants
        struct_bad = False
        if o_v is None or h_v is None or l_v is None or c_v is None:
            struct_bad = True
            reason = "存在空值或非有限价格字段"
        elif o_v <= 0 or h_v <= 0 or l_v <= 0 or c_v <= 0:
            struct_bad = True
            reason = "存在零值或负值价格"
        elif h_v + 1e-9 < max(o_v, c_v) or l_v - 1e-9 > min(o_v, c_v) or l_v - 1e-9 > h_v:
            struct_bad = True
            reason = f"OHLC 高低价倒挂 (O={o_v}, H={h_v}, L={l_v}, C={c_v})"
        elif v_v is not None and v_v < 0:
            struct_bad = True
            reason = f"成交量为负值 ({v_v})"
        else:
            reason = ""

        if struct_bad:
            structure_errors += 1
            if len(anomalies) < 25:
                anomalies.append(
                    {
                        "code": "OHLC_STRUCTURE_INVALID",
                        "severity": "HIGH",
                        "date": d_str or None,
                        "detail_zh": f"第 {idx + 1} 根 K 线结构异常：{reason}。",
                    }
                )

        # 2. Timestamp ordering & duplicate detection
        if prev_key is not None and k_str:
            if k_str == prev_key:
                order_errors += 1
                if len(anomalies) < 25:
                    anomalies.append(
                        {
                            "code": "DUPLICATE_TIMESTAMP",
                            "severity": "MEDIUM",
                            "date": d_str or None,
                            "detail_zh": f"检测到重复时间戳 {d_str}。",
                        }
                    )
            elif k_str < prev_key:
                order_errors += 1
                if len(anomalies) < 25:
                    anomalies.append(
                        {
                            "code": "NON_MONOTONIC_TIMESTAMP",
                            "severity": "HIGH",
                            "date": d_str or None,
                            "detail_zh": f"时间戳乱序：{d_str} 早于前一根 K 线。",
                        }
                    )
        if k_str:
            prev_key = k_str

        # 3. Single-bar extreme price outlier check
        if prev_close is not None and prev_close > 0 and c_v is not None and c_v > 0:
            ret_abs = abs(c_v - prev_close) / prev_close
            if ret_abs >= jump_threshold and d_str[:10] != split_healed_date:
                outlier_count += 1
                if len(anomalies) < 25:
                    anomalies.append(
                        {
                            "code": "PRICE_JUMP_OUTLIER",
                            "severity": "MEDIUM",
                            "date": d_str or None,
                            "detail_zh": (
                                f"{d_str} 单根涨跌幅达 {ret_abs * 100:.1f}%（超过"
                                f" {jump_threshold * 100:.0f}% 复核阈值），建议核对拆股或公告事件。"
                            ),
                        }
                    )
        if c_v is not None and c_v > 0:
            prev_close = c_v

        # 4. Daily trading calendar gap check
        if is_daily and len(d_str) >= 10:
            try:
                curr_date = date.fromisoformat(d_str[:10])
                if prev_date is not None:
                    gap_days = (curr_date - prev_date).days
                    if gap_days > max_gap_days:
                        gap_count += 1
                        if len(anomalies) < 25:
                            anomalies.append(
                                {
                                    "code": "TRADING_DAY_GAP",
                                    "severity": "LOW",
                                    "date": d_str[:10],
                                    "detail_zh": (
                                        f"{prev_date.isoformat()} 至 {curr_date.isoformat()} "
                                        f"间隔 {gap_days} 个自然日，可能存在停牌或行情缺口。"
                                    ),
                                }
                            )
                prev_date = curr_date
            except ValueError:
                pass

    if isinstance(split_guard_meta, Mapping) and split_guard_meta.get("split_suspect_unhealed"):
        anomalies.append(
            {
                "code": "UNHEALED_SPLIT_SUSPECT",
                "severity": "HIGH",
                "date": str(split_guard_meta.get("split_date") or "") or None,
                "detail_zh": str(
                    split_guard_meta.get("warning_zh")
                    or "检测到疑似未复权拆合股跳变，已标记待人工复核。"
                ),
            }
        )

    # 5. Freshness audit
    stale_data = norm_quality in (QualityStatus.STALE, QualityStatus.UNAVAILABLE)
    latest_str = str(bars_list[-1].get("date") or bars_list[-1].get("label") or "")[:10]
    if is_daily and len(latest_str) == 10:
        try:
            latest_d = date.fromisoformat(latest_str)
            ref_utc = now_utc or datetime.now(timezone.utc)
            today_local = ref_utc.astimezone(ZoneInfo(timezone_name)).date()
            age_days = (today_local - latest_d).days
            if age_days > (3 if is_crypto else 6):
                stale_data = True
                anomalies.append(
                    {
                        "code": "STALE_BAR_SERIES",
                        "severity": "MEDIUM",
                        "date": latest_str,
                        "detail_zh": f"最新 K 线日期为 {latest_str}（距今 {age_days} 天），行情可能滞后。",
                    }
                )
        except Exception:
            pass

    penalty = (
        structure_errors * 25
        + order_errors * 15
        + min(outlier_count, 4) * 6
        + min(gap_count, 4) * 4
        + (20 if stale_data else 0)
        + (25 if isinstance(split_guard_meta, Mapping) and split_guard_meta.get("split_suspect_unhealed") else 0)
    )
    score = max(0, min(100, 100 - penalty))

    has_high = any(a.get("severity") == "HIGH" for a in anomalies)
    if norm_quality == QualityStatus.UNAVAILABLE:
        status = "UNAVAILABLE"
    elif has_high or score < 60:
        status = "DEGRADED"
    elif anomalies or score < 90:
        status = "WARN"
    else:
        status = "HEALTHY"

    return {
        "symbol": symbol,
        "market": market,
        "interval": interval,
        "timezone": timezone_name,
        "source": source,
        "quality_status": norm_quality,
        "bar_count": len(bars_list),
        "date_start": str(bars_list[0].get("date") or bars_list[0].get("label") or "") or None,
        "date_end": str(bars_list[-1].get("date") or bars_list[-1].get("label") or "") or None,
        "status": status,
        "score": score,
        "anomaly_count": len(anomalies),
        "checks": {
            "ohlc_structure_errors": structure_errors,
            "timestamp_order_errors": order_errors,
            "price_outlier_count": outlier_count,
            "trading_gap_count": gap_count,
            "stale_data": stale_data,
        },
        "anomalies": anomalies,
    }


def audit_fundamentals_snapshot(snapshot: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Audit real fundamental snapshot coverage, PIT metadata, and quality status."""
    if not isinstance(snapshot, Mapping):
        return {
            "available": False,
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "applicable_fields": len(CORE_FUNDAMENTAL_CHECK_FIELDS),
            "populated_fields": 0,
            "coverage_pct": 0.0,
            "missing_fields": list(CORE_FUNDAMENTAL_CHECK_FIELDS),
            "disclosed_at_utc": None,
            "fetched_at": None,
        }

    prov = snapshot.get("provenance") if isinstance(snapshot.get("provenance"), Mapping) else {}
    na_set = set(snapshot.get("not_applicable_fields") or [])
    applicable = [f for f in CORE_FUNDAMENTAL_CHECK_FIELDS if f not in na_set]
    populated = [f for f in applicable if snapshot.get(f) is not None]
    missing = [f for f in applicable if snapshot.get(f) is None]
    cov_pct = round((len(populated) / len(applicable)) * 100.0, 1) if applicable else 100.0
    qual = normalize_quality_status(prov.get("quality_status"))

    return {
        "available": bool(populated) or qual != QualityStatus.UNAVAILABLE,
        "quality_status": qual,
        "source": str(prov.get("source") or "unknown"),
        "applicable_fields": len(applicable),
        "populated_fields": len(populated),
        "coverage_pct": cov_pct,
        "missing_fields": missing,
        "disclosed_at_utc": snapshot.get("disclosed_at_utc") or prov.get("disclosed_at_utc"),
        "fetched_at": prov.get("fetched_at"),
    }


def audit_symbol_data_quality(
    symbol: str,
    *,
    period: str = "1y",
    interval: str = "1d",
    gateway_instance: Any = None,
) -> Dict[str, Any]:
    """Run an end-to-end Phase 1 Market Data Quality & Anomaly audit for a single symbol."""
    if gateway_instance is None:
        from data_gateway.gateway import gateway as gateway_instance

    quote = gateway_instance.get_quote(symbol)
    bars, bar_prov = gateway_instance.get_bars_with_provenance(
        symbol, period=period, interval=interval
    )
    fundamentals = gateway_instance.get_fundamentals(symbol)

    bar_audit = audit_ohlcv_bars(
        bars,
        symbol=bar_prov.get("canonical_symbol") or symbol,
        market=bar_prov.get("market") or quote.get("market") or "us_equity",
        interval=interval,
        timezone_name=bar_prov.get("timezone") or quote.get("market_timezone") or "America/New_York",
        source=str(bar_prov.get("source") or "unknown"),
        quality_status=str(bar_prov.get("quality_status") or QualityStatus.UNAVAILABLE),
        split_guard_meta=bar_prov.get("split_guard"),
    )
    fund_audit = audit_fundamentals_snapshot(fundamentals)
    quote_qual = normalize_quality_status(quote.get("quality_status"))

    combined_score = int(
        round(
            bar_audit["score"] * 0.70
            + (100 if quote_qual in (QualityStatus.REALTIME, QualityStatus.EOD) else 75 if quote_qual == QualityStatus.DELAYED else 30 if quote_qual == QualityStatus.STALE else 0)
            * 0.15
            + fund_audit["coverage_pct"] * 0.15
        )
    )

    if bar_audit["status"] == "UNAVAILABLE" and quote_qual == QualityStatus.UNAVAILABLE:
        overall = "UNAVAILABLE"
    elif bar_audit["status"] == "DEGRADED" or combined_score < 60:
        overall = "DEGRADED"
    elif bar_audit["status"] == "WARN" or quote_qual in (QualityStatus.STALE, QualityStatus.UNAVAILABLE) or combined_score < 85:
        overall = "WARN"
    else:
        overall = "HEALTHY"

    summary_zh = (
        f"{bar_audit['symbol']} ({interval}/{period}) 综合数据质量 {combined_score}/100（{overall}）："
        f"共校验 {bar_audit['bar_count']} 根 K 线，发现 {bar_audit['anomaly_count']} 项异常；"
        f"行情来源 {quote.get('source') or 'none'}（{quote_qual}），"
        f"财报字段覆盖率 {fund_audit['coverage_pct']:.1f}%（{fund_audit['populated_fields']}/{fund_audit['applicable_fields']}）。"
    )

    return {
        "symbol": quote.get("symbol") or symbol,
        "canonical_symbol": bar_audit["symbol"],
        "market": bar_audit["market"],
        "market_timezone": bar_audit["timezone"],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": overall,
        "quality_score": combined_score,
        "summary_plain_zh": summary_zh,
        "quote": {
            "price": quote.get("price"),
            "source": quote.get("source"),
            "quality_status": quote_qual,
            "updated_at": quote.get("updated_at"),
        },
        "bars": bar_audit,
        "fundamentals": fund_audit,
    }
