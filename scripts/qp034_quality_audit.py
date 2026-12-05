#!/usr/bin/env python3
"""Generate read-only QP-034 market-data quality evidence.

The audit never mutates the source database or shared application data and
performs no network I/O. It selects a fixed 40-symbol cross-market sample from
the latest 20 stored target days, then verifies volume units, corporate
actions, market clocks and 4h aggregation against offline provider captures.
Yahoo/yfinance data is intentionally excluded from this audit.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
SCRIPTS_ROOT = REPO_ROOT / "scripts"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from backtest.gate import BacktestGate  # noqa: E402
from data_gateway.bar_validation import (  # noqa: E402
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.providers import (  # noqa: E402
    sanitize_intraday_bar,
)
from data_gateway.symbols import resolve_symbol_identity  # noqa: E402
from data_gateway.volume_units import provider_volume_unit  # noqa: E402
from services.market_calendar import get_live_market_session  # noqa: E402
from qp034_evidence import build_worktree_binding  # noqa: E402


SELECTED_SYMBOLS: Dict[str, List[str]] = {
    "us_equity": [
        "AAPL",
        "MSFT",
        "NVDA",
        "AMZN",
        "GOOGL",
        "META",
        "TSLA",
        "JPM",
        "V",
        "AVGO",
        "COST",
        "WMT",
        "SPY",
        "QQQ",
        "GLD",
    ],
    "a_share": [
        "600519.SH",
        "000001.SZ",
        "300750.SZ",
        "000858.SZ",
        "002594.SZ",
        "510300.SH",
        "600036.SH",
        "603986.SH",
        "000001.SH",
        "688981.SH",
    ],
    "hk_equity": [
        "0700.HK",
        "0981.HK",
        "1211.HK",
        "1810.HK",
        "2800.HK",
        "3033.HK",
        "3690.HK",
        "9618.HK",
    ],
    "crypto": [
        "ADA-USDT",
        "AVAX-USDT",
        "BNB-USDT",
        "BTC-USDT",
        "DOGE-USDT",
        "ETH-USDT",
        "LINK-USDT",
    ],
}

SOURCE_AUTHORIZATION: Dict[str, str] = {
    "okx_public": "NOT_VERIFIED",
    "tencent": "NOT_VERIFIED",
    "yfinance": "PROHIBITED",
    "yahoo_v8": "PROHIBITED",
}


def _json_dump(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _infer_market(timezone_name: str, currency: str) -> str:
    if timezone_name == "UTC" and currency == "USDT":
        return "crypto"
    if timezone_name == "Asia/Shanghai":
        return "a_share"
    if timezone_name == "Asia/Hong_Kong":
        return "hk_equity"
    if timezone_name == "America/New_York":
        return "us_equity"
    return "unknown"


def _stored_volume_unit(market: str) -> str:
    return "base_unit" if market == "crypto" else "share"


def _quote_evidence_by_symbol(inputs: Mapping[str, Any]) -> Dict[str, Mapping[str, Any]]:
    evidence: Dict[str, Mapping[str, Any]] = {}
    for quote in inputs.get("volume_quotes", []):
        if quote.get("provider") != "tencent_rt_quote":
            continue
        symbol = str(quote.get("symbol") or "")
        if symbol:
            evidence[symbol] = quote
    return evidence


def build_daily_matrix(
    db_path: Path,
    *,
    inputs: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    if not db_path.exists():
        raise FileNotFoundError(f"read-only source database does not exist: {db_path}")
    uri = f"file:{db_path.resolve()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    rows_out: List[Dict[str, Any]] = []
    symbol_summaries: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []
    strict_validation_rejection_codes: set[str] = set()
    strict_validation_rejection_count = 0
    now_utc = datetime.now(timezone.utc)
    quote_evidence = _quote_evidence_by_symbol(inputs or {})
    try:
        for selected_market, symbols in SELECTED_SYMBOLS.items():
            for symbol in symbols:
                rows = connection.execute(
                    """
                    SELECT symbol, date, open, high, low, close, volume,
                           source, adjustment_mode, market_tz, currency
                    FROM historical_bars
                    WHERE symbol = ?
                    ORDER BY date DESC
                    LIMIT 20
                    """,
                    (symbol,),
                ).fetchall()
                if len(rows) != 20:
                    issues.append(
                        {
                            "symbol": symbol,
                            "code": "INSUFFICIENT_STORED_TARGET_DAYS",
                            "actual": len(rows),
                            "required": 20,
                        }
                    )
                rows = list(reversed(rows))
                if not rows:
                    continue
                market = selected_market
                timezone_name = str(rows[-1]["market_tz"] or "UTC")
                inferred = _infer_market(timezone_name, str(rows[-1]["currency"] or ""))
                if inferred != market:
                    issues.append(
                        {
                            "symbol": symbol,
                            "code": "MARKET_TIMEZONE_CURRENCY_MISMATCH",
                            "selected_market": market,
                            "inferred_market": inferred,
                            "timezone": timezone_name,
                            "currency": rows[-1]["currency"],
                        }
                    )
                source = str(rows[-1]["source"] or "unknown")
                ident = resolve_symbol_identity(symbol)
                unit = provider_volume_unit(source, ident)
                quote = quote_evidence.get(symbol)
                quoted_stored_volume: Optional[float] = None
                quoted_normalized_volume: Optional[float] = None
                quoted_trade_date: Optional[str] = None
                symbol_volume_quarantine_reason: Optional[str] = None
                if quote is not None:
                    quoted_trade_date = str(quote.get("trade_date") or "") or None
                    if quote.get("stored_daily_volume") is not None:
                        quoted_stored_volume = float(quote["stored_daily_volume"])
                    if quote.get("raw_volume") is not None:
                        quoted_normalized_volume = unit.normalize(quote["raw_volume"])
                    matching_stored = [
                        float(row["volume"])
                        for row in rows
                        if quoted_trade_date is not None
                        and str(row["date"]) == quoted_trade_date
                    ]
                    if (
                        matching_stored
                        and quoted_normalized_volume is not None
                        and quoted_stored_volume is not None
                        and math.isclose(
                            matching_stored[0],
                            quoted_stored_volume,
                            rel_tol=0,
                            abs_tol=1e-6,
                        )
                        and not math.isclose(
                            quoted_stored_volume,
                            quoted_normalized_volume,
                            rel_tol=1e-9,
                            abs_tol=1e-6,
                        )
                    ):
                        symbol_volume_quarantine_reason = (
                            "stored daily volume disagrees with the provider's raw "
                            "volume after the documented unit normalization"
                        )
                dates = [str(row["date"]) for row in rows]
                duplicate_dates = sorted(
                    value for value, count in Counter(dates).items() if count > 1
                )
                validation = validate_bar_series(
                    [
                        {
                            "date": row["date"],
                            "open": row["open"],
                            "high": row["high"],
                            "low": row["low"],
                            "close": row["close"],
                            "volume": row["volume"],
                        }
                        for row in rows
                    ],
                    interval="1d",
                    market=market,
                    timezone_name=timezone_name,
                    now_utc=now_utc,
                    require_closed=False,
                )
                validation_codes = set(validation.rejection_codes)
                strict_validation_rejection_codes.update(validation_codes)
                strict_validation_rejection_count += len(validation.rejections)
                for row in rows:
                    o = float(row["open"])
                    h = float(row["high"])
                    l = float(row["low"])
                    c = float(row["close"])
                    v = float(row["volume"])
                    row_checks = {
                        "finite_ohlcv": all(math.isfinite(x) for x in (o, h, l, c, v)),
                        "positive_ohlc": min(o, h, l, c) > 0,
                        "high_gte_max_oc": h >= max(o, c),
                        "low_lte_min_oc": l <= min(o, c),
                        "high_gte_low": h >= l,
                        "volume_nonnegative": v >= 0,
                        "timestamp_unique": str(row["date"]) not in duplicate_dates,
                        "strict_bar_validation_accepts_row": not any(
                            str(rejection.timestamp or "").startswith(
                                str(row["date"])
                            )
                            for rejection in validation.rejections
                        ),
                    }
                    volume_unit_verification = "NOT_INDEPENDENTLY_VERIFIED"
                    volume_unit_quarantine_reason: Optional[str] = None
                    if symbol_volume_quarantine_reason:
                        volume_unit_verification = "QUARANTINED"
                        volume_unit_quarantine_reason = symbol_volume_quarantine_reason
                    elif (
                        quoted_trade_date is not None
                        and str(row["date"]) == quoted_trade_date
                        and quoted_normalized_volume is not None
                        and quoted_stored_volume is not None
                        and math.isclose(
                            v,
                            quoted_stored_volume,
                            rel_tol=0,
                            abs_tol=1e-6,
                        )
                        and math.isclose(
                            quoted_stored_volume,
                            quoted_normalized_volume,
                            rel_tol=1e-9,
                            abs_tol=1e-6,
                        )
                    ):
                        volume_unit_verification = "VERIFIED_BY_RAW_PROVIDER_VOLUME"
                    rows_out.append(
                        {
                            "market": market,
                            "symbol": symbol,
                            "date": row["date"],
                            "open": o,
                            "high": h,
                            "low": l,
                            "close": c,
                            "volume": v,
                            "currency": row["currency"],
                            "exchange_timezone": timezone_name,
                            "source": source,
                            "source_authorization": SOURCE_AUTHORIZATION.get(
                                source, "NOT_VERIFIED"
                            ),
                            "adjustment": row["adjustment_mode"],
                            "provider_raw_volume_unit": unit.raw_unit,
                            "normalized_volume_unit": unit.normalized_unit,
                            "stored_volume_unit": _stored_volume_unit(market),
                            "volume_unit_verification": volume_unit_verification,
                            "volume_unit_quarantine_reason": volume_unit_quarantine_reason,
                            "row_shape_pass": all(row_checks.values()),
                            "checks": row_checks,
                        }
                    )
                symbol_summaries.append(
                    {
                        "market": market,
                        "symbol": symbol,
                        "target_days": len(rows),
                        "source": source,
                        "source_authorization": SOURCE_AUTHORIZATION.get(
                            source, "NOT_VERIFIED"
                        ),
                        "adjustment": rows[-1]["adjustment_mode"],
                        "currency": rows[-1]["currency"],
                        "exchange_timezone": timezone_name,
                        "provider_raw_volume_unit": unit.raw_unit,
                        "normalized_volume_unit": unit.normalized_unit,
                        "stored_volume_unit": _stored_volume_unit(market),
                        "volume_unit_verification_counts": dict(
                            sorted(
                                Counter(
                                    row["volume_unit_verification"]
                                    for row in rows_out
                                    if row["symbol"] == symbol
                                ).items()
                            )
                        ),
                        "bar_validation": validation.metadata(),
                        "actual_rejection_codes": sorted(validation_codes),
                    }
                )
    finally:
        connection.close()

    by_market = Counter(row["market"] for row in rows_out)
    by_source = Counter(row["source"] for row in rows_out)
    by_source_authorization = Counter(
        row["source_authorization"] for row in rows_out
    )
    by_stored_unit = Counter(row["stored_volume_unit"] for row in rows_out)
    shape_pass = sum(1 for row in rows_out if row["row_shape_pass"])
    volume_verification_counts = Counter(
        row["volume_unit_verification"] for row in rows_out
    )
    verified_rows = volume_verification_counts.get(
        "VERIFIED_BY_RAW_PROVIDER_VOLUME", 0
    )
    quarantined = volume_verification_counts.get("QUARANTINED", 0)
    unverified = volume_verification_counts.get("NOT_INDEPENDENTLY_VERIFIED", 0)
    summary = {
        "mode": "READ_ONLY_REAL_STORED_DATA_AUDIT",
        "database": str(db_path),
        "database_sha256": _file_sha256(db_path),
        "selected_symbols": len(symbol_summaries),
        "target_days": len(rows_out),
        "minimum_required_target_days": 600,
        "minimum_requirement_pass": len(rows_out) >= 600,
        "ohlcv_shape_pass_rows": shape_pass,
        "ohlcv_shape_fail_rows": len(rows_out) - shape_pass,
        "volume_unit_verified_rows": verified_rows,
        "volume_unit_unverified_rows": unverified,
        "volume_unit_quarantined_rows": quarantined,
        "volume_unit_verification_counts": dict(
            sorted(volume_verification_counts.items())
        ),
        "rows_by_market": dict(sorted(by_market.items())),
        "rows_by_source": dict(sorted(by_source.items())),
        "rows_by_source_authorization": dict(
            sorted(by_source_authorization.items())
        ),
        "rows_by_stored_volume_unit": dict(sorted(by_stored_unit.items())),
        "rows_by_provider_raw_volume_unit": dict(
            sorted(Counter(row["provider_raw_volume_unit"] for row in rows_out).items())
        ),
        "symbol_count_by_market": dict(
            sorted(Counter(item["market"] for item in symbol_summaries).items())
        ),
        "strict_validation_rejection_count": strict_validation_rejection_count,
        "strict_validation_rejection_codes": sorted(
            strict_validation_rejection_codes
        ),
        "issues": issues,
        "ohlcv_matrix_pass": bool(
            len(rows_out) >= 600
            and shape_pass == len(rows_out)
            and not strict_validation_rejection_codes
            and not issues
        ),
        "volume_unit_matrix_pass": (
            len(rows_out) > 0
            and verified_rows == len(rows_out)
            and quarantined == 0
            and unverified == 0
        ),
        "formal_acceptance": (
            "BLOCKED_SOURCE_AUTHORIZATION"
            if by_source_authorization.get("PROHIBITED", 0)
            or by_source_authorization.get("NOT_VERIFIED", 0)
            else "PASS"
        ),
        "symbols": symbol_summaries,
    }
    return {"summary": summary, "rows": rows_out}


def _write_daily_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    fields = [
        "market",
        "symbol",
        "date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "currency",
        "exchange_timezone",
        "source",
        "adjustment",
        "provider_raw_volume_unit",
        "normalized_volume_unit",
        "stored_volume_unit",
        "volume_unit_verification",
        "volume_unit_quarantine_reason",
        "row_shape_pass",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field) for field in fields})


def _reconcile_offline_tencent_quote(case: Mapping[str, Any]) -> Dict[str, Any]:
    symbol = str(case["symbol"])
    expected = provider_volume_unit("tencent", resolve_symbol_identity(symbol))
    candidates: List[Dict[str, Any]] = []
    stored_daily_volume = (
        float(case["stored_daily_volume"])
        if case.get("stored_daily_volume") is not None
        else None
    )
    for multiplier in (1.0, 100.0):
        normalized = float(case["raw_volume"]) * multiplier
        vwap = (
            float(case["turnover_amount"]) / normalized
            if normalized > 0
            else None
        )
        in_range = bool(
            vwap is not None
            and float(case["daily_low"]) - 1e-8
            <= vwap
            <= float(case["daily_high"]) + 1e-8
        )
        stored_match = bool(
            stored_daily_volume is not None
            and math.isclose(
                normalized,
                stored_daily_volume,
                rel_tol=1e-9,
                abs_tol=1e-6,
            )
        )
        candidates.append(
            {
                "multiplier": multiplier,
                "implied_vwap": vwap,
                "vwap_inside_daily_range": in_range,
                "normalized_volume": normalized,
                "stored_daily_match": stored_match,
            }
        )
    expected_candidate = next(
        item for item in candidates if item["multiplier"] == expected.multiplier
    )
    is_index = str(case.get("asset_kind") or "") in {
        "a_share_index",
        "index",
    }
    unit_semantics_pass = bool(
        expected_candidate["vwap_inside_daily_range"]
        or (is_index and expected_candidate["stored_daily_match"])
    )
    storage_consistency_pass = (
        expected_candidate["stored_daily_match"]
        if stored_daily_volume is not None
        else None
    )
    alternatives_explained = all(
        not item["vwap_inside_daily_range"]
        for item in candidates
        if item["multiplier"] != expected.multiplier
    )
    return {
        "symbol": symbol,
        "provider": "tencent_rt_quote",
        "provider_code": case["provider_code"],
        "trade_date": case.get("trade_date"),
        "asset_kind": case.get("asset_kind") or "security",
        "quote_time": case["quote_time"],
        "price": float(case["price"]),
        "daily_high": float(case["daily_high"]),
        "daily_low": float(case["daily_low"]),
        "raw_volume": float(case["raw_volume"]),
        "stored_daily_volume": stored_daily_volume,
        "turnover_amount": float(case["turnover_amount"]),
        "raw_unit": expected.raw_unit,
        "normalized_unit": expected.normalized_unit,
        "selected_multiplier": expected.multiplier,
        "implied_vwap": expected_candidate["implied_vwap"],
        "vwap_inside_daily_range": expected_candidate["vwap_inside_daily_range"],
        "unit_semantics_pass": unit_semantics_pass,
        "storage_consistency_pass": storage_consistency_pass,
        "alternate_multiplier_rejected": alternatives_explained,
        "candidate_checks": candidates,
        "source_authorization": SOURCE_AUTHORIZATION.get(
            "tencent", "NOT_VERIFIED"
        ),
        "status": (
            "PASS"
            if (
                unit_semantics_pass
                and alternatives_explained
                and storage_consistency_pass is not False
            )
            else "FAIL"
        ),
    }


def _reconcile_offline_okx(case: Mapping[str, Any]) -> Dict[str, Any]:
    open_price = float(case["open"])
    high = float(case["high"])
    low = float(case["low"])
    close = float(case["close"])
    base_volume = float(case["raw_volume"])
    quote_volume = float(case["quote_volume"])
    vwap = quote_volume / base_volume
    return {
        "symbol": "BTC-USDT",
        "provider": "okx_public_candles",
        "timestamp_ms": int(case["timestamp_ms"]),
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "raw_volume": base_volume,
        "quote_volume": quote_volume,
        "raw_unit": "base_unit",
        "normalized_unit": "base_unit",
        "selected_multiplier": 1.0,
        "implied_vwap": vwap,
        "vwap_inside_daily_range": low <= vwap <= high,
        "source_authorization": SOURCE_AUTHORIZATION.get(
            "okx_public", "NOT_VERIFIED"
        ),
        "status": "PASS" if low <= vwap <= high else "FAIL",
    }


def build_volume_reconciliation(inputs: Mapping[str, Any]) -> Dict[str, Any]:
    cases: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    for quote in inputs.get("volume_quotes", []):
        symbol = str(quote.get("symbol") or "")
        try:
            if quote.get("provider") == "tencent_rt_quote":
                cases.append(_reconcile_offline_tencent_quote(quote))
            elif quote.get("provider") == "okx_public_candles":
                cases.append(_reconcile_offline_okx(quote))
            else:
                raise ValueError(
                    f"unsupported offline volume provider {quote.get('provider')!r}"
                )
        except Exception as exc:
            errors.append(
                {
                    "symbol": symbol,
                    "provider": quote.get("provider"),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    technical_pass = (
        len(cases) >= 4
        and all(case.get("status") == "PASS" for case in cases)
        and len({case["raw_unit"] for case in cases}) >= 3
    )
    source_authorized = bool(cases) and all(
        case.get("source_authorization") == "AUTHORIZED" for case in cases
    )
    return {
        "status": "PASS" if technical_pass else "PARTIAL",
        "acceptance_status": (
            "TECHNICAL_PASS_SOURCE_AUTHORIZED"
            if technical_pass and source_authorized
            else "TECHNICAL_PASS_SOURCE_AUTHORIZATION_NOT_VERIFIED"
            if technical_pass
            else "TECHNICAL_FAIL"
        ),
        "unit_classes_observed": sorted({case["raw_unit"] for case in cases}),
        "cases": cases,
        "errors": errors,
    }


def _adjustment_case(case: Mapping[str, Any]) -> Dict[str, Any]:
    label = str(case["label"])
    kind = str(case["kind"])
    symbol = str(case["symbol"])
    event_date = str(case["event_date"])
    previous = str(case["previous_trading_date"])
    raw = case["raw"]
    qfq = case["qfq"]
    hfq = case["hfq"]
    raw_prev_close = float(raw["previous_close"])
    raw_event_open = float(raw["event_open"])
    raw_event_close = float(raw["event_close"])
    qfq_prev_close = float(qfq["previous_close"])
    qfq_event_open = float(qfq["event_open"])
    qfq_event_close = float(qfq["event_close"])
    hfq_prev_close = float(hfq["previous_close"])
    hfq_event_open = float(hfq["event_open"])
    hfq_event_close = float(hfq["event_close"])
    raw_gap_ratio = raw_prev_close / raw_event_open if raw_event_open > 0 else None
    qfq_open_return_pct = (
        (qfq_event_open / qfq_prev_close - 1.0) * 100.0
        if qfq_prev_close > 0
        else None
    )
    hfq_open_return_pct = (
        (hfq_event_open / hfq_prev_close - 1.0) * 100.0
        if hfq_prev_close > 0
        else None
    )
    event_reference = case.get("expected_reference") or {}
    checks: Dict[str, bool] = {
        "raw_price_gap_observed": bool(
            raw_gap_ratio and abs(raw_gap_ratio - 1.0) > 0.005
        ),
        "qfq_series_positive": min(
            qfq_prev_close, qfq_event_open, qfq_event_close
        )
        > 0,
        "hfq_series_positive": min(
            hfq_prev_close, hfq_event_open, hfq_event_close
        )
        > 0,
        "raw_series_differs_from_qfq": raw_prev_close != qfq_prev_close,
        "raw_series_differs_from_hfq": raw_prev_close != hfq_prev_close,
    }
    if kind == "split":
        expected = event_reference.get("factor")
        checks["reported_split_factor_matches_price_gap"] = bool(
            expected is not None
            and raw_gap_ratio is not None
            and abs(raw_gap_ratio - float(expected)) / float(expected) <= 0.12
        )
        checks["qfq_continuity_within_10pct"] = bool(
            qfq_open_return_pct is not None
            and abs(qfq_open_return_pct) <= 10.0
        )
        checks["hfq_continuity_within_10pct"] = bool(
            hfq_open_return_pct is not None
            and abs(hfq_open_return_pct) <= 10.0
        )
    elif kind == "dividend":
        dividend = event_reference.get("cash_dividend_per_share")
        before_difference = raw_prev_close - qfq_prev_close
        after_difference = raw_event_close - qfq_event_close
        checks["raw_minus_qfq_pre_event_matches_dividend"] = bool(
            dividend is not None
            and abs(before_difference - float(dividend)) <= 0.02
        )
        checks["raw_equals_qfq_on_event_day"] = abs(after_difference) <= 0.02
        checks["raw_gap_materially_explained_by_dividend"] = bool(
            dividend is not None and float(dividend) / raw_prev_close >= 0.01
        )
    return {
        "label": label,
        "kind": kind,
        "symbol": symbol,
        "provider": case.get("provider") or "tencent_raw_qfq_hfq",
        "provider_code": case.get("provider_code"),
        "event_date": event_date,
        "previous_trading_date": previous,
        "corporate_action_note": case.get("corporate_action_note"),
        "event_reference": event_reference,
        "raw": {
            "previous_close": raw_prev_close,
            "event_open": raw_event_open,
            "event_close": raw_event_close,
            "event_volume": float(raw["event_volume"]),
        },
        "qfq": {
            "previous_close": qfq_prev_close,
            "event_open": qfq_event_open,
            "event_close": qfq_event_close,
            "open_return_pct": qfq_open_return_pct,
        },
        "hfq": {
            "previous_close": hfq_prev_close,
            "event_open": hfq_event_open,
            "event_close": hfq_event_close,
            "open_return_pct": hfq_open_return_pct,
        },
        "raw_gap_ratio": raw_gap_ratio,
        "source_authorization": SOURCE_AUTHORIZATION.get(
            "tencent", "NOT_VERIFIED"
        ),
        "checks": checks,
        "status": "PASS" if all(checks.values()) else "FAIL",
    }


def build_adjustment_cases(inputs: Mapping[str, Any]) -> Dict[str, Any]:
    cases: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    for definition in inputs.get("adjustments", []):
        try:
            cases.append(_adjustment_case(definition))
        except Exception as exc:
            errors.append(
                {
                    "label": definition.get("label"),
                    "symbol": definition.get("symbol"),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    observed = sorted({case["kind"] for case in cases if case.get("status") == "PASS"})
    categories = {
        "split": "split" in observed,
        "dividend": "dividend" in observed,
        "etf_share_conversion": any(
            case.get("status") == "PASS"
            and case.get("symbol") == "510210.SH"
            and case.get("kind") == "etf_share_conversion"
            for case in cases
        ),
    }
    source_authorized = bool(cases) and all(
        case.get("source_authorization") == "AUTHORIZED" for case in cases
    )
    technical_pass = all(categories.values())
    return {
        "status": "PASS" if technical_pass else "PARTIAL",
        "acceptance_status": (
            "TECHNICAL_PASS_SOURCE_AUTHORIZED"
            if technical_pass and source_authorized
            else "TECHNICAL_PASS_SOURCE_AUTHORIZATION_NOT_VERIFIED"
            if technical_pass
            else "TECHNICAL_FAIL"
        ),
        "required_categories": ["split", "dividend", "etf_share_conversion"],
        "category_results": categories,
        "cases": cases,
        "errors": errors,
    }


def _parquet_rows(path: Path, session_days: int = 2) -> List[Dict[str, Any]]:
    import pandas as pd

    frame = pd.read_parquet(path)
    if frame.empty:
        return []
    days = sorted({str(value)[:10] for value in frame["date"].tolist()})[-session_days:]
    selected = frame[frame["date"].astype(str).str[:10].isin(days)]
    rows: List[Dict[str, Any]] = []
    for _, row in selected.iterrows():
        bar = {
            "time": int(datetime.fromisoformat(str(row["bar_start_utc"]).replace("Z", "+00:00")).timestamp()),
            "label": str(row["date"]),
            "date": str(row["date"]),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]),
            "closed": bool(row["closed"]),
        }
        for key in (
            "raw_volume",
            "volume_unit",
            "volume_unit_raw",
            "volume_multiplier",
            "volume_semantics",
        ):
            if key in row and not pd.isna(row[key]):
                bar[key] = row[key]
        rows.append(bar)
    return rows


def _aggregate_sample(
    label: str,
    symbol: str,
    market: str,
    timezone_name: str,
    bars: Sequence[Mapping[str, Any]],
    source: str,
) -> Dict[str, Any]:
    result = aggregate_60m_bars_to_4h_result(
        [dict(bar) for bar in bars],
        timezone_name,
        market=market,
        now_utc=datetime.now(timezone.utc),
        require_closed=True,
    )
    metadata = result.metadata()
    return {
        "label": label,
        "symbol": symbol,
        "market": market,
        "exchange_timezone": timezone_name,
        "source": source,
        "input_bars": len(bars),
        "status": result.status,
        "error_code": result.error_code,
        "error_message": result.error_message,
        "aggregated_bars": len(result.bars),
        "first_aggregated_bar": result.bars[0] if result.bars else None,
        "last_aggregated_bar": result.bars[-1] if result.bars else None,
        "skipped_codes": sorted(
            {str(item.get("code")) for item in metadata.get("skipped", [])}
        ),
        "metadata": metadata,
    }


def _parse_offline_a_60m(
    payload: Mapping[str, Any],
    *,
    ident: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    data = payload.get("data")
    if not isinstance(data, Mapping) or not data:
        raise ValueError("offline A-stock payload has no data node")
    rows: List[Any] = []
    for node in data.values():
        if isinstance(node, Mapping) and isinstance(node.get("m60"), list):
            rows = node["m60"]
            break
    if not rows:
        raise ValueError("offline A-stock payload has no m60 rows")
    tz = ZoneInfo("Asia/Shanghai")
    volume_unit = provider_volume_unit(
        "tencent",
        ident or resolve_symbol_identity("600519.SH"),
    )
    bars: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            local_dt = datetime.strptime(str(row[0])[:12], "%Y%m%d%H%M").replace(
                tzinfo=tz
            )
        except ValueError:
            continue
        normalized_volume = volume_unit.normalize(row[5])
        if normalized_volume is None:
            continue
        bar = sanitize_intraday_bar(
            int(local_dt.timestamp()),
            "Asia/Shanghai",
            row[1],
            row[3],
            row[4],
            row[2],
            normalized_volume,
        )
        if bar is not None:
            bar["raw_volume"] = float(row[5])
            bar["volume_unit"] = volume_unit.normalized_unit
            bar["volume_unit_raw"] = volume_unit.raw_unit
            bar["volume_multiplier"] = volume_unit.multiplier
            bar["volume_semantics"] = volume_unit.semantics
            bar["closed"] = True
            bar["is_closed"] = True
            bars.append(bar)
    validation = validate_bar_series(
        bars,
        interval="60m",
        market="a_share",
        timezone_name="Asia/Shanghai",
        now_utc=datetime.now(timezone.utc),
        require_closed=True,
    )
    if not validation.valid_bars:
        raise ValueError("offline A-stock 60m capture has no valid bars")
    return validation.valid_bars


def build_four_hour_results(
    parquet_root: Path,
    inputs: Mapping[str, Any],
    evidence_root: Path,
) -> Dict[str, Any]:
    samples: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    aapl_path = next(parquet_root.glob("US_NMS_AAPL__1h__*.parquet"), None)
    if aapl_path is None:
        errors.append(
            {
                "market": "us_equity",
                "symbol": "AAPL",
                "error": "local stored 60m sample is unavailable",
            }
        )
    else:
        sample = _aggregate_sample(
            "US NASDAQ AAPL stored 60m (audit-only)",
            "AAPL",
            "us_equity",
            "America/New_York",
            _parquet_rows(aapl_path),
            f"local_parquet:{aapl_path.name}",
        )
        sample["source_authorization"] = "PROHIBITED"
        sample["acceptance_status"] = "BLOCKED_SOURCE_AUTHORIZATION"
        samples.append(sample)

    a_meta = inputs.get("intraday", {}).get("a_share")
    if not a_meta:
        errors.append(
            {
                "market": "a_share",
                "symbol": "600519.SH",
                "error": "offline A-stock 60m capture is unavailable",
            }
        )
    else:
        try:
            raw = _read_json(evidence_root / a_meta["file"])
            a_bars = _parse_offline_a_60m(
                raw["payload"],
                ident=resolve_symbol_identity("600519.SH"),
            )
            sample = _aggregate_sample(
                "China SSE 600519 offline reviewed 60m",
                "600519.SH",
                "a_share",
                "Asia/Shanghai",
                a_bars,
                "a_stock_data/tencent_m60",
            )
            sample["source_authorization"] = "NOT_VERIFIED"
            sample["acceptance_status"] = "BLOCKED_SOURCE_AUTHORIZATION"
            samples.append(sample)
        except Exception as exc:
            errors.append(
                {
                    "market": "a_share",
                    "symbol": "600519.SH",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    samples.append(
        {
            "label": "Hong Kong HKEX 0700 real 60m",
            "symbol": "0700.HK",
            "market": "hk_equity",
            "exchange_timezone": "Asia/Hong_Kong",
            "source": None,
            "source_authorization": "PROHIBITED_OR_UNAVAILABLE",
            "input_bars": 0,
            "status": "UNSUPPORTED",
            "error_code": "SOURCE_NOT_AVAILABLE_UNDER_POLICY",
            "error_message": (
                "No captured 60m HK series is available from a non-prohibited "
                "registered source. No daily bars were substituted."
            ),
            "aggregated_bars": 0,
            "acceptance_status": "BLOCKED_SOURCE_AUTHORIZATION",
        }
    )

    crypto_meta = inputs.get("intraday", {}).get("crypto")
    if not crypto_meta:
        errors.append(
            {
                "market": "crypto",
                "symbol": "BTC-USDT",
                "error": "offline crypto 60m capture is unavailable",
            }
        )
    else:
        try:
            raw = _read_json(evidence_root / crypto_meta["file"])
            sample = _aggregate_sample(
                "OKX crypto BTC-USDT offline 60m",
                "BTC-USDT",
                "crypto",
                "UTC",
                raw["bars"],
                "okx_public:60m",
            )
            sample["source_authorization"] = "NOT_VERIFIED"
            sample["acceptance_status"] = "BLOCKED_SOURCE_AUTHORIZATION"
            samples.append(sample)
        except Exception as exc:
            errors.append(
                {
                    "market": "crypto",
                    "symbol": "BTC-USDT",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    technical = {
        sample["market"]: {
            "status": sample["status"],
            "aggregated_bars": sample.get("aggregated_bars", 0),
            "input_bars": sample.get("input_bars", 0),
            "source_authorization": sample.get("source_authorization"),
        }
        for sample in samples
    }
    policies = {
        "us_equity": "AUDIT_ONLY_PROHIBITED_SOURCE",
        "a_share": "OFFLINE_REVIEWED_60M_WITH_SESSION_AWARE_AGGREGATION",
        "hk_equity": "NO_DAILY_SUBSTITUTION_BLOCKED_BY_SOURCE_POLICY",
        "crypto": "OFFLINE_OKX_60M_TO_4H",
    }
    return {
        "status": "PARTIAL_AUTHORIZATION_BLOCKED",
        "four_market_rows_present": len(samples) == 4,
        "technical_results": technical,
        "formal_acceptance": "BLOCKED_SOURCE_AUTHORIZATION",
        "policy": "Daily/weekly bars are never resampled into 4h.",
        "market_results": policies,
        "samples": samples,
        "errors": errors,
        "note": (
            "Yahoo/yfinance samples are not used for acceptance. A prohibited "
            "stored US sample is audit-only; Hong Kong is blocked rather than "
            "filled with daily or synthetic bars."
        ),
    }


def build_backtest_rejection_cases() -> Dict[str, Any]:
    start = date(2025, 1, 2)
    bars = [
        {
            "date": (start + timedelta(days=index)).isoformat(),
            "open": 100.0 + index,
            "high": 101.0 + index,
            "low": 99.0 + index,
            "close": 100.5 + index,
            "volume": 1_000.0,
        }
        for index in range(60)
    ]
    cases: List[Dict[str, Any]] = []
    control = BacktestGate.validate("AAPL", bars, 100_000.0, "ma_trend_cross")
    cases.append(
        {
            "case": "valid_control",
            "passed": control.passed,
            "reason": control.reason,
            "rejection_codes": control.plan_summary.get("bar_validation", {}).get(
                "rejection_codes", []
            ),
        }
    )
    mutations = [
        ("high_below_open_close", {"high": 99.0, "low": 98.0}, "OHLC_HIGH_INVALID"),
        ("low_above_open_close", {"low": 112.7}, "OHLC_LOW_INVALID"),
        ("negative_volume", {"volume": -1.0}, "NEGATIVE_VOLUME"),
        ("nan_close", {"close": float("nan")}, "INVALID_OHLCV_NUMBER"),
    ]
    for name, patch, expected in mutations:
        changed = [dict(bar) for bar in bars]
        changed[12].update(patch)
        result = BacktestGate.validate("AAPL", changed, 100_000.0, "ma_trend_cross")
        cases.append(
            {
                "case": name,
                "expected_code": expected,
                "passed": result.passed,
                "reason": result.reason,
                "rejection_codes": result.plan_summary.get("rejection_codes", []),
            }
        )
    duplicate = [dict(bar) for bar in bars]
    duplicate[13] = dict(duplicate[12])
    result = BacktestGate.validate("AAPL", duplicate, 100_000.0, "ma_trend_cross")
    cases.append(
        {
            "case": "duplicate_timestamp",
            "expected_code": "DUPLICATE_TIMESTAMP",
            "passed": result.passed,
            "reason": result.reason,
            "rejection_codes": result.plan_summary.get("rejection_codes", []),
        }
    )
    invalid_cases = [case for case in cases if case["case"] != "valid_control"]
    return {
        "status": (
            "PASS"
            if cases[0]["passed"]
            and all(
                case["passed"] is False and case["expected_code"] in case["rejection_codes"]
                for case in invalid_cases
            )
            else "FAIL"
        ),
        "control": control.reason,
        "cases": cases,
    }


def build_market_clocks() -> Dict[str, Any]:
    scenarios = [
        ("US", datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc), "PRE_MARKET"),
        ("US", datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc), "OPEN"),
        ("US", datetime(2026, 7, 15, 13, 30, tzinfo=timezone.utc), "OPEN"),
        ("US", datetime(2026, 1, 15, 21, 0, tzinfo=timezone.utc), "AFTER_HOURS"),
        ("CN", datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc), "OPEN"),
        ("CN", datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc), "LUNCH_BREAK"),
        ("CN", datetime(2026, 7, 15, 6, 0, tzinfo=timezone.utc), "OPEN"),
        ("HK", datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc), "LUNCH_BREAK"),
        ("US", datetime(2026, 7, 18, 4, 0, tzinfo=timezone.utc), "CLOSED"),
        ("CRYPTO", datetime(2026, 7, 18, 4, 0, tzinfo=timezone.utc), "OPEN"),
    ]
    results: List[Dict[str, Any]] = []
    for market, at_utc, expected in scenarios:
        session = get_live_market_session(market, at_utc)
        results.append(
            {
                "market": market,
                "at_utc": at_utc.isoformat(),
                "expected": expected,
                "actual": session["status"],
                "timezone": session.get("timezone"),
                "calendar_mode": session.get("calendar_mode"),
                "next_transition_at": session.get("next_transition_at"),
                "pass": session["status"] == expected,
            }
        )
    return {
        "status": "PASS" if len(results) == 10 and all(row["pass"] for row in results) else "FAIL",
        "scenario_count": len(results),
        "scenarios": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("/tmp/qp013-layout-check-db/qp.db"),
    )
    parser.add_argument(
        "--parquet-root",
        type=Path,
        default=Path("/tmp/qp013-layout-check-db/userdata/market_parquet/_snapshots"),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "docs/qp38/证据/QP-034-行情成交量复权4H-20261205",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    inputs = _read_json(args.out / "offline-audit-inputs.json")

    daily = build_daily_matrix(args.db, inputs=inputs)
    _json_dump(args.out / "daily-matrix.json", daily)
    _write_daily_csv(args.out / "daily-matrix.csv", daily["rows"])

    volume = build_volume_reconciliation(inputs)
    _json_dump(args.out / "volume-unit-reconciliation.json", volume)

    adjustments = build_adjustment_cases(inputs)
    _json_dump(args.out / "adjustment-cases.json", adjustments)

    four_hour = build_four_hour_results(args.parquet_root, inputs, args.out)
    _json_dump(args.out / "four-hour-results.json", four_hour)

    rejections = build_backtest_rejection_cases()
    _json_dump(args.out / "backtest-rejection-cases.json", rejections)

    clocks = build_market_clocks()
    _json_dump(args.out / "market-clock-scenarios.json", clocks)

    generated_at_utc = datetime.now(timezone.utc).isoformat()
    summary = {
        "schema_version": 2,
        "task": "QP-034",
        "generated_at_utc": generated_at_utc,
        "binding": build_worktree_binding(
            REPO_ROOT,
            generated_at_utc=generated_at_utc,
        ),
        "source_environment": {
            "database_mode": "read_only",
            "database_path": str(args.db),
            "parquet_root": str(args.parquet_root),
            "network_used": False,
            "offline_inputs": str(args.out / "offline-audit-inputs.json"),
        },
        "results": {
            "daily_matrix": daily["summary"],
            "volume_units": {
                "status": volume["status"],
                "acceptance_status": volume["acceptance_status"],
                "unit_classes_observed": volume["unit_classes_observed"],
                "case_count": len(volume["cases"]),
                "errors": volume["errors"],
            },
            "adjustments": {
                "status": adjustments["status"],
                "acceptance_status": adjustments["acceptance_status"],
                "category_results": adjustments["category_results"],
                "case_count": len(adjustments["cases"]),
                "errors": adjustments["errors"],
            },
            "four_hour": {
                "status": four_hour["status"],
                "four_market_rows_present": four_hour["four_market_rows_present"],
                "technical_results": four_hour["technical_results"],
                "formal_acceptance": four_hour["formal_acceptance"],
                "market_results": four_hour["market_results"],
                "samples": [
                    {
                        "market": sample["market"],
                        "symbol": sample["symbol"],
                        "status": sample["status"],
                        "error_code": sample.get("error_code"),
                        "aggregated_bars": sample.get("aggregated_bars", 0),
                        "input_bars": sample.get("input_bars", 0),
                        "skipped_codes": sample.get("skipped_codes", []),
                        "source_authorization": sample.get("source_authorization"),
                        "acceptance_status": sample.get("acceptance_status"),
                    }
                    for sample in four_hour["samples"]
                ],
                "errors": four_hour["errors"],
            },
            "backtest_rejections": {
                "status": rejections["status"],
                "cases": rejections["cases"],
            },
            "market_clocks": {
                "status": clocks["status"],
                "scenario_count": clocks["scenario_count"],
            },
        },
        "acceptance_boundary": {
            "stored_data_quality": "does not prove source licensing or authorization",
            "source_authorization": "YAHOO_YFINANCE_PROHIBITED; TENCENT_OKX_NOT_VERIFIED",
            "network_used": False,
            "formal_qp034_acceptance": "BLOCKED_BY_AUTHORIZATION",
        },
    }
    _json_dump(args.out / "audit-summary.json", summary)
    print(json.dumps(summary["results"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
