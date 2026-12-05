"""Durable full-universe scan with item-level status and restart-safe progress.

The personal watchlist is the source of scope. No implicit cap is applied when
``scope_type`` is ``all_watchlist``; an explicit limit is recorded in both the run
and its summary so callers can never present a truncated scan as complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional
import uuid

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import database
from database import Base
from models.universe_scan import UniverseScanItem, UniverseScanRun
from services.market_calendar import (
    QUOTE_FRESHNESS_EXPIRED,
    QUOTE_FRESHNESS_FRESH,
    assess_quote_freshness,
)

logger = logging.getLogger(__name__)

MIN_ANALYSIS_BARS = 250
DEFAULT_BATCH_SIZE = 40
DEFAULT_MAX_WORKERS = 4
DEFAULT_ITEM_TIMEOUT_SECONDS = 30.0
TERMINAL_RUN_STATUSES = frozenset({"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED"})
TERMINAL_ITEM_STATUSES = frozenset(
    {"SUCCESS", "PARTIAL", "FAILED", "UNSUPPORTED", "PERMISSION_MISSING", "UNRESOLVED", "CANCELLED"}
)
UNAVAILABLE_VALUES = frozenset(
    {"", "UNAVAILABLE", "ERROR", "INVALID", "INVALID_PAYLOAD", "EMPTY", "UNKNOWN", "TIMEOUT", "DENIED", "FORBIDDEN"}
)
UNFRESH_QUOTE_VALUES = frozenset({"STALE", "EXPIRED"})

_ACTIVE_LOCK = threading.RLock()
_ACTIVE_EVENTS: Dict[str, threading.Event] = {}
_ACTIVE_THREADS: Dict[str, threading.Thread] = {}
_ACTIVE_RUNS: set[str] = set()


@dataclass(frozen=True)
class ScanTarget:
    position: int
    source_symbol: str
    display_name: str
    source_market: str
    group_name: str
    pinned: bool
    source_rank: Optional[int] = None


@dataclass
class _FetchAttempt:
    position: int
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    result: Any = None
    error: Optional[BaseException] = None


def ensure_universe_scan_tables(target_engine: Any = None) -> None:
    Base.metadata.create_all(
        bind=target_engine or database.engine,
        tables=[UniverseScanRun.__table__, UniverseScanItem.__table__],
        checkfirst=True,
    )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def _definition_digest(items: Iterable[ScanTarget]) -> str:
    body = [
        {
            "position": item.position,
            "source_symbol": item.source_symbol,
            "source_market": item.source_market,
            "group": item.group_name,
            "source_rank": item.source_rank,
        }
        for item in items
    ]
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def resolve_watchlist_targets(
    *,
    scope_type: str = "all_watchlist",
    scope_key: str = "all",
    explicit_limit: Optional[int] = None,
) -> tuple[List[ScanTarget], int]:
    from intelligence.workbench_service import get_watchlist

    raw_items = list(get_watchlist().get("items") or [])
    selected: List[Mapping[str, Any]]
    normalized_scope = str(scope_type or "all_watchlist").strip().lower()
    if normalized_scope in {"all_watchlist", "watchlist", "all"}:
        selected = raw_items
    elif normalized_scope in {"group", "watchlist_group"}:
        key = str(scope_key or "").strip()
        if not key:
            raise ValueError("group scope requires a non-empty scope_key")
        selected = [
            item
            for item in raw_items
            if str(item.get("group") or "").strip() == key
        ]
    else:
        raise ValueError(f"unsupported scan scope: {scope_type}")

    source_total = len(selected)
    if explicit_limit is not None:
        if explicit_limit <= 0:
            raise ValueError("explicit_limit must be positive")
        selected = selected[:explicit_limit]

    targets: List[ScanTarget] = []
    seen = set()
    for item in selected:
        source_symbol = str(
            item.get("source_symbol")
            or item.get("original_symbol")
            or item.get("symbol")
            or item.get("canonical_symbol")
            or ""
        ).strip()
        if not source_symbol:
            continue
        source_market = str(item.get("source_market") or item.get("market") or "").strip()
        group = str(item.get("group") or "").strip()
        raw_source_rank = item.get("source_rank")
        try:
            source_rank = int(raw_source_rank) if raw_source_rank is not None else None
        except (TypeError, ValueError):
            source_rank = None
        identity_tuple = (source_symbol.upper(), source_market.upper(), group)
        if identity_tuple in seen:
            continue
        seen.add(identity_tuple)
        targets.append(
            ScanTarget(
                position=len(targets) + 1,
                source_symbol=source_symbol,
                display_name=str(item.get("name") or item.get("display_name") or "").strip(),
                source_market=source_market,
                group_name=group,
                pinned=bool(item.get("pinned")),
                source_rank=source_rank,
            )
        )
    return targets, source_total


def _serialize_run(row: UniverseScanRun, *, include_definition: bool = True) -> Dict[str, Any]:
    summary = {}
    if row.summary_json:
        try:
            summary = json.loads(row.summary_json)
        except Exception:
            summary = {}
    definition = None
    if include_definition and row.definition_json:
        try:
            definition = json.loads(row.definition_json)
        except Exception:
            definition = None
    return {
        "run_id": row.run_id,
        "idempotency_key": row.idempotency_key,
        "scope_type": row.scope_type,
        "scope_key": row.scope_key,
        "status": row.status,
        "stage": row.stage,
        "total_count": int(row.total_count),
        "processed_count": int(row.processed_count),
        "success_count": int(row.success_count),
        "partial_count": int(row.partial_count),
        "failed_count": int(row.failed_count),
        "unsupported_count": int(row.unsupported_count),
        "permission_missing_count": int(row.permission_missing_count),
        "unresolved_count": int(row.unresolved_count),
        "pending_count": int(row.pending_count),
        "explicit_limit": row.explicit_limit,
        "truncated": bool(row.truncated),
        "batch_size": int(row.batch_size),
        "max_workers": int(row.max_workers),
        "source_digest": row.source_digest,
        "summary": summary,
        "definition": definition,
        "last_error": row.last_error,
        "created_at": _iso(row.created_at),
        "started_at": _iso(row.started_at),
        "heartbeat_at": _iso(row.heartbeat_at),
        "finished_at": _iso(row.finished_at),
        "cancel_requested_at": _iso(row.cancel_requested_at),
    }


def _serialize_item(row: UniverseScanItem) -> Dict[str, Any]:
    detail = {}
    if row.detail_json:
        try:
            detail = json.loads(row.detail_json)
        except Exception:
            detail = {}
    return {
        "position": int(row.position),
        "source_symbol": row.source_symbol,
        "canonical_symbol": row.canonical_symbol,
        "display_name": row.display_name,
        "source_market": row.source_market,
        "market": row.market,
        "venue": row.venue,
        "instrument_type": row.instrument_type,
        "currency": row.currency,
        "timezone": row.timezone,
        "group_name": row.group_name,
        "pinned": bool(row.pinned),
        "status": row.status,
        "attempts": int(row.attempts or 0),
        "identity_status": row.identity_status,
        "identity_reason": row.identity_reason,
        "quote_status": row.quote_status,
        "quote_source": row.quote_source,
        "quote_time": row.quote_time,
        "quote_quality": row.quote_quality,
        "history_status": row.history_status,
        "history_source": row.history_source,
        "history_bar_count": row.history_bar_count,
        "history_expected_bars": row.history_expected_bars,
        "history_sufficient": row.history_sufficient,
        "simulation_eligible": row.simulation_eligible,
        "latency_ms": row.latency_ms,
        "error_code": row.error_code,
        "error_detail": row.error_detail,
        "detail": detail,
        "updated_at": _iso(row.updated_at),
    }


def create_scan_run(
    *,
    scope_type: str = "all_watchlist",
    scope_key: str = "all",
    idempotency_key: Optional[str] = None,
    explicit_limit: Optional[int] = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_workers: int = DEFAULT_MAX_WORKERS,
) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    targets, source_total = resolve_watchlist_targets(
        scope_type=scope_type,
        scope_key=scope_key,
        explicit_limit=explicit_limit,
    )
    if not targets:
        raise ValueError("scan scope contains no items")
    digest = _definition_digest(targets)
    clean_idem = (idempotency_key or "").strip() or None
    batch_size = max(1, min(int(batch_size), 100))
    max_workers = max(1, min(int(max_workers), 8))

    with database.SessionLocal() as db:
        if clean_idem:
            existing = db.query(UniverseScanRun).filter_by(idempotency_key=clean_idem).first()
            if existing is not None:
                if existing.source_digest != digest:
                    raise ValueError("IDEMPOTENCY_KEY_CONFLICT")
                return {**_serialize_run(existing), "reused": True}

        run_id = f"scan_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:10]}"
        definition = {
            "scope_type": scope_type,
            "scope_key": scope_key,
            "source_total_count": source_total,
            "scheduled_count": len(targets),
            "source_identity_count": sum(1 for target in targets if target.source_rank is not None),
            "additional_local_count": sum(1 for target in targets if target.source_rank is None),
            "explicit_limit": explicit_limit,
            "truncated": explicit_limit is not None and len(targets) < source_total,
            "first_symbol": targets[0].source_symbol,
            "position_41": targets[40].source_symbol if len(targets) >= 41 else None,
            "position_61": targets[60].source_symbol if len(targets) >= 61 else None,
            "last_symbol": targets[-1].source_symbol,
        }
        row = UniverseScanRun(
            run_id=run_id,
            idempotency_key=clean_idem,
            scope_type=scope_type,
            scope_key=scope_key,
            status="QUEUED",
            stage="QUEUED",
            total_count=len(targets),
            pending_count=len(targets),
            explicit_limit=explicit_limit,
            truncated=bool(definition["truncated"]),
            batch_size=batch_size,
            max_workers=max_workers,
            source_digest=digest,
            definition_json=json.dumps(definition, ensure_ascii=False, sort_keys=True),
        )
        try:
            db.add(row)
            db.flush()
            for target in targets:
                db.add(
                    UniverseScanItem(
                        run_id=run_id,
                        position=target.position,
                        source_symbol=target.source_symbol,
                        display_name=target.display_name or None,
                        source_market=target.source_market or None,
                        group_name=target.group_name or None,
                        pinned=target.pinned,
                        status="PENDING",
                    )
                )
            db.commit()
        except IntegrityError:
            db.rollback()
            if not clean_idem:
                raise
            existing = None
            for attempt in range(3):
                existing = db.query(UniverseScanRun).filter_by(idempotency_key=clean_idem).first()
                if existing is not None or attempt == 2:
                    break
                time.sleep(0.01)
            if existing is None:
                raise
            if existing.source_digest != digest:
                raise ValueError("IDEMPOTENCY_KEY_CONFLICT")
            return {**_serialize_run(existing), "reused": True}
        db.refresh(row)
        return {**_serialize_run(row), "reused": False}


def _safe_error(exc: BaseException) -> tuple[str, str]:
    text = str(exc).strip() or type(exc).__name__
    first = text.splitlines()[0][:480]
    upper = f"{type(exc).__name__}: {first}".upper()
    if "/USERS/" in upper or "/HOME/" in upper or "/TMP/" in upper:
        first = "internal path redacted"
    if "PERMISSION" in upper or "UNAUTHORIZED" in upper or " 403" in upper:
        return "PERMISSION_MISSING", first
    if "RATE" in upper or " 429" in upper:
        return "RATE_LIMITED", first
    if "TIMEOUT" in upper:
        return "PROVIDER_TIMEOUT", first
    if "NOT SUPPORTED" in upper or "UNSUPPORTED" in upper:
        return "UNSUPPORTED", first
    return "PROVIDER_FAILURE", first


def _positive_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def fetch_market_snapshot(item: UniverseScanItem | Mapping[str, Any]) -> Dict[str, Any]:
    """Fetch one real snapshot/history pair; never synthesize a price on failure."""
    from data_gateway.gateway import gateway
    from data_gateway.symbols import (
        SUPPORT_NEEDS_OPTION,
        SUPPORT_SUPPORTED,
        SUPPORT_UNRESOLVED,
        classify_instrument,
    )

    if isinstance(item, UniverseScanItem):
        source_symbol = item.source_symbol
        source_market = item.source_market or ""
    else:
        source_symbol = str(item.get("source_symbol") or "")
        source_market = str(item.get("source_market") or "")

    started = time.perf_counter()
    identity = classify_instrument(source_symbol, source_market)
    identity_data = {
        "identity_status": identity["support_status"],
        "identity_reason": identity["reason_zh"],
        "canonical_symbol": identity["canonical"],
        "market": identity["market_code"],
        "venue": identity["venue"],
        "instrument_type": identity["instrument_type"],
        "currency": identity["currency"],
        "timezone": identity["timezone"],
    }
    if identity["support_status"] != SUPPORT_SUPPORTED:
        terminal = (
            "UNRESOLVED"
            if identity["support_status"] == SUPPORT_UNRESOLVED
            else (
                "PERMISSION_MISSING"
                if identity["support_status"] == SUPPORT_NEEDS_OPTION
                else "UNSUPPORTED"
            )
        )
        return {
            **identity_data,
            "status": terminal,
            "error_code": identity["support_status"].upper(),
            "error_detail": identity["reason_zh"] or "instrument is not supported by the current data contract",
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
            "simulation_eligible": False,
        }

    canonical = identity["canonical"]
    quote: Dict[str, Any] = {}
    quote_status = "UNAVAILABLE"
    quote_error_code: Optional[str] = None
    quote_error_detail: Optional[str] = None
    try:
        raw_quote = gateway.get_quote(canonical, force_refresh=True)
        if not isinstance(raw_quote, Mapping):
            quote_error_code = "INVALID_QUOTE_PAYLOAD"
            quote_error_detail = "quote provider returned a non-object payload"
        else:
            quote = dict(raw_quote)
    except Exception as exc:
        quote_error_code, quote_error_detail = _safe_error(exc)

    price = _positive_number(quote.get("price"))
    raw_quote_status = str(quote.get("status") or quote.get("quality_status") or "UNKNOWN").upper()
    quote_time = (
        quote.get("as_of")
        or quote.get("quote_time")
        or quote.get("timestamp")
        or quote.get("updated_at")
    )
    quote_freshness = assess_quote_freshness(
        identity["market_code"],
        quote_time,
        quality_status=quote.get("quality_status") or raw_quote_status,
    )
    quote_freshness_status = str(quote_freshness.get("status") or "STALE").upper()
    if price is not None and raw_quote_status not in UNAVAILABLE_VALUES:
        if quote_freshness.get("fresh"):
            quote_status = raw_quote_status
        else:
            quote_status = quote_freshness_status
            quote_error_code = (
                "QUOTE_EXPIRED"
                if quote_freshness_status == QUOTE_FRESHNESS_EXPIRED
                else "QUOTE_STALE"
            )
            quote_error_detail = str(quote_freshness.get("reason_zh") or "").strip() or None
    elif quote_error_code is None:
        quote_freshness_status = "UNAVAILABLE"
        quote_error_code = "QUOTE_UNAVAILABLE"
        quote_error_detail = "provider returned no usable positive quote"

    history_status = "UNAVAILABLE"
    history_source = None
    bar_count = 0
    expected_bars = MIN_ANALYSIS_BARS
    bars: List[Dict[str, Any]] = []
    history_error_code: Optional[str] = None
    history_error_detail: Optional[str] = None
    try:
        bars, provenance = gateway.get_bars_with_provenance(canonical, period="2y", interval="1d")
        if not isinstance(provenance, Mapping):
            provenance = {}
        bar_count = len(bars or [])
        history_source = (provenance or {}).get("source")
        raw_history_status = str(provenance.get("quality_status") or "UNKNOWN").upper()
        if bar_count > 0 and raw_history_status not in UNAVAILABLE_VALUES:
            history_status = raw_history_status
        elif bar_count > 0:
            history_status = "AVAILABLE"
        else:
            history_status = raw_history_status if raw_history_status in UNAVAILABLE_VALUES else "EMPTY"
            history_error_code = "HISTORY_EMPTY"
            history_error_detail = "provider returned zero daily bars"
    except Exception as exc:
        history_error_code, history_error_detail = _safe_error(exc)
        logger.info("History unavailable for %s: %s", canonical, history_error_code)

    quote_available = (
        price is not None
        and quote_freshness_status == QUOTE_FRESHNESS_FRESH
        and quote_status not in UNAVAILABLE_VALUES
    )
    history_available = bar_count > 0 and history_status not in UNAVAILABLE_VALUES
    history_sufficient = bar_count >= MIN_ANALYSIS_BARS
    if history_available and not history_sufficient and history_error_code is None:
        history_error_code = "HISTORY_INSUFFICIENT"
        history_error_detail = f"{bar_count}/{MIN_ANALYSIS_BARS} closed daily bars"
    simulation_eligible = (
        identity["market_code"] in {"US", "HK", "CN", "CRYPTO"}
        and identity["instrument_type"] in {"equity", "etf", "crypto"}
        and quote_available
        and history_sufficient
    )
    if quote_available and history_sufficient:
        status = "SUCCESS"
    elif quote_available or history_available:
        status = "PARTIAL"
    elif quote_error_code == "PERMISSION_MISSING" and history_error_code == "PERMISSION_MISSING":
        status = "PERMISSION_MISSING"
    else:
        status = "FAILED"

    error_code = quote_error_code or history_error_code
    error_details = [
        detail for detail in (quote_error_detail, history_error_detail) if detail
    ]
    if status == "SUCCESS":
        error_code = None
        error_details = []
    return {
        **identity_data,
        "status": status,
        "quote_status": quote_status,
        "quote_source": quote.get("source"),
        "quote_time": quote_time,
        "quote_quality": quote.get("quality_status"),
        "quote_freshness_status": quote_freshness_status,
        "quote_freshness_reason_zh": quote_freshness.get("reason_zh"),
        "quote_last_valid_at": quote_freshness.get("last_valid_at") or quote_time,
        "quote_age_seconds": quote_freshness.get("age_seconds"),
        "quote_max_age_seconds": quote_freshness.get("max_age_seconds"),
        "quote_session_status": quote_freshness.get("session_status"),
        "history_status": history_status,
        "history_source": history_source,
        "history_bar_count": bar_count,
        "history_expected_bars": expected_bars,
        "history_sufficient": history_sufficient,
        "simulation_eligible": simulation_eligible,
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
        "error_code": error_code,
        "error_detail": "; ".join(error_details) if error_details else None,
        "quote_error_code": quote_error_code,
        "history_error_code": history_error_code,
    }


def _normalize_fetch_result(result: Any) -> Dict[str, Any]:
    """Convert any fetcher return into a ledger-safe terminal result."""
    if not isinstance(result, Mapping):
        return {
            "status": "FAILED",
            "error_code": "INVALID_FETCH_RESULT",
            "error_detail": "item fetcher returned a non-object result",
        }
    normalized = dict(result)
    status = str(normalized.get("status") or "").strip().upper()
    if status not in TERMINAL_ITEM_STATUSES:
        return {
            **normalized,
            "status": "FAILED",
            "error_code": "INVALID_ITEM_STATUS",
            "error_detail": f"unsupported item status: {status or '<missing>'}",
        }
    normalized["status"] = status
    if status == "FAILED" and not normalized.get("error_code"):
        normalized["error_code"] = "PROVIDER_FAILURE"
        normalized.setdefault("error_detail", "item fetcher reported failure without a reason code")
    return normalized


def _result_from_exception(exc: BaseException) -> Dict[str, Any]:
    code, detail = _safe_error(exc)
    status = "PERMISSION_MISSING" if code == "PERMISSION_MISSING" else "FAILED"
    return {"status": status, "error_code": code, "error_detail": detail}


def _apply_item_result(db: Any, row: UniverseScanItem, result: Mapping[str, Any]) -> None:
    for key in (
        "canonical_symbol",
        "market",
        "venue",
        "instrument_type",
        "currency",
        "timezone",
        "identity_status",
        "identity_reason",
        "quote_status",
        "quote_source",
        "quote_time",
        "quote_quality",
        "history_status",
        "history_source",
        "history_bar_count",
        "history_expected_bars",
        "history_sufficient",
        "simulation_eligible",
        "latency_ms",
        "error_code",
        "error_detail",
    ):
        if key in result:
            setattr(row, key, result[key])
    row.status = str(result.get("status") or "FAILED")
    row.attempts = int(row.attempts or 0) + 1
    row.detail_json = json.dumps(dict(result), ensure_ascii=False, sort_keys=True)
    row.updated_at = _utc_now()


def _status_is_available(value: Any) -> bool:
    return str(value or "").strip().upper() not in UNAVAILABLE_VALUES


def _market_stats_for_run(db: Any, run_id: str) -> Dict[str, Dict[str, Any]]:
    rows = db.query(UniverseScanItem).filter_by(run_id=run_id).all()
    stats: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        market = str(row.market or row.source_market or "UNKNOWN").strip().upper() or "UNKNOWN"
        bucket = stats.setdefault(
            market,
            {
                "total": 0,
                "status_counts": {status: 0 for status in sorted(TERMINAL_ITEM_STATUSES | {"PENDING"})},
                "quote_available": 0,
                "history_available": 0,
                "history_sufficient": 0,
                "simulation_eligible": 0,
                "error_code_counts": {},
                "quote_source_counts": {},
                "history_source_counts": {},
                "_latency_total_ms": 0.0,
                "_latency_samples": 0,
                "_latency_max_ms": 0.0,
            },
        )
        bucket["total"] += 1
        status = str(row.status or "UNKNOWN").upper()
        if status not in bucket["status_counts"]:
            bucket["status_counts"][status] = 0
        bucket["status_counts"][status] += 1
        if (
            _status_is_available(row.quote_status)
            and str(row.quote_status or "").strip().upper() not in UNFRESH_QUOTE_VALUES
        ):
            bucket["quote_available"] += 1
        if int(row.history_bar_count or 0) > 0 and _status_is_available(row.history_status):
            bucket["history_available"] += 1
        if bool(row.history_sufficient):
            bucket["history_sufficient"] += 1
        if bool(row.simulation_eligible):
            bucket["simulation_eligible"] += 1
        if row.error_code:
            code = str(row.error_code)
            bucket["error_code_counts"][code] = int(bucket["error_code_counts"].get(code, 0)) + 1
        if row.quote_source:
            source = str(row.quote_source)
            bucket["quote_source_counts"][source] = (
                int(bucket["quote_source_counts"].get(source, 0)) + 1
            )
        if row.history_source:
            source = str(row.history_source)
            bucket["history_source_counts"][source] = (
                int(bucket["history_source_counts"].get(source, 0)) + 1
            )
        if row.latency_ms is not None:
            latency_ms = max(0.0, float(row.latency_ms))
            bucket["_latency_total_ms"] += latency_ms
            bucket["_latency_samples"] += 1
            bucket["_latency_max_ms"] = max(float(bucket["_latency_max_ms"]), latency_ms)

    for bucket in stats.values():
        total = max(1, int(bucket["total"]))
        for key in ("quote_available", "history_available", "history_sufficient", "simulation_eligible"):
            bucket[f"{key}_pct"] = round(100.0 * int(bucket[key]) / total, 2)
        bucket["error_code_counts"] = dict(sorted(bucket["error_code_counts"].items()))
        bucket["quote_source_counts"] = dict(sorted(bucket["quote_source_counts"].items()))
        bucket["history_source_counts"] = dict(sorted(bucket["history_source_counts"].items()))
        samples = int(bucket.pop("_latency_samples"))
        latency_total = float(bucket.pop("_latency_total_ms"))
        latency_max = float(bucket.pop("_latency_max_ms"))
        bucket["latency_ms_avg"] = round(latency_total / samples, 2) if samples else None
        bucket["latency_ms_max"] = round(latency_max, 2) if samples else None
    return dict(sorted(stats.items()))


def _coverage_totals(market_stats: Mapping[str, Mapping[str, Any]]) -> Dict[str, int]:
    keys = ("quote_available", "history_available", "history_sufficient", "simulation_eligible")
    return {
        key: sum(int(bucket.get(key) or 0) for bucket in market_stats.values())
        for key in keys
    }


def _recompute_counts(db: Any, run_id: str) -> Dict[str, int]:
    rows = (
        db.query(UniverseScanItem.status, func.count(UniverseScanItem.id))
        .filter(UniverseScanItem.run_id == run_id)
        .group_by(UniverseScanItem.status)
        .all()
    )
    counts = {str(status): int(count) for status, count in rows}
    return {
        "SUCCESS": counts.get("SUCCESS", 0),
        "PARTIAL": counts.get("PARTIAL", 0),
        "FAILED": counts.get("FAILED", 0),
        "UNSUPPORTED": counts.get("UNSUPPORTED", 0),
        "PERMISSION_MISSING": counts.get("PERMISSION_MISSING", 0),
        "UNRESOLVED": counts.get("UNRESOLVED", 0),
        "PENDING": counts.get("PENDING", 0),
        "CANCELLED": counts.get("CANCELLED", 0),
    }


def _update_run_counts(db: Any, run: UniverseScanRun) -> None:
    counts = _recompute_counts(db, run.run_id)
    terminal = (
        counts["SUCCESS"]
        + counts["PARTIAL"]
        + counts["FAILED"]
        + counts["UNSUPPORTED"]
        + counts["PERMISSION_MISSING"]
        + counts["UNRESOLVED"]
        + counts["CANCELLED"]
    )
    run.success_count = counts["SUCCESS"]
    run.partial_count = counts["PARTIAL"]
    run.failed_count = counts["FAILED"]
    run.unsupported_count = counts["UNSUPPORTED"]
    run.permission_missing_count = counts["PERMISSION_MISSING"]
    run.unresolved_count = counts["UNRESOLVED"]
    run.pending_count = counts["PENDING"]
    run.processed_count = terminal
    run.heartbeat_at = _utc_now()


def _failure_detail(exc: BaseException) -> str:
    _, detail = _safe_error(exc)
    return f"{type(exc).__name__}: {detail}"[:500]


def _mark_scan_failed_after_error(
    run_id: str,
    exc: BaseException,
    *,
    scan_started_monotonic: float,
    item_timeout_seconds: float,
) -> None:
    failure_code = (
        "RESULT_PERSIST_FAILED"
        if isinstance(exc, (SQLAlchemyError, OSError))
        else "SCAN_INTERNAL_FAILED"
    )
    detail = _failure_detail(exc)
    try:
        with database.SessionLocal() as db:
            run = db.query(UniverseScanRun).filter_by(run_id=run_id).first()
            if run is None:
                return
            failed_at = _utc_now()
            pending_rows = (
                db.query(UniverseScanItem)
                .filter_by(run_id=run_id, status="PENDING")
                .order_by(UniverseScanItem.position.asc())
                .all()
            )
            for row in pending_rows:
                row.status = "FAILED"
                row.error_code = failure_code
                row.error_detail = detail
                row.detail_json = json.dumps(
                    {"status": "FAILED", "error_code": failure_code, "error_detail": detail},
                    ensure_ascii=False,
                    sort_keys=True,
                )
                row.updated_at = failed_at
            run.status = "FAILED"
            run.stage = "FAILED"
            run.finished_at = failed_at
            run.heartbeat_at = failed_at
            run.last_error = f"{failure_code}: {detail}"[:500]
            db.flush()
            _update_run_counts(db, run)
            counts = _recompute_counts(db, run_id)
            terminal_total = (
                counts["SUCCESS"]
                + counts["PARTIAL"]
                + counts["FAILED"]
                + counts["UNSUPPORTED"]
                + counts["PERMISSION_MISSING"]
                + counts["UNRESOLVED"]
                + counts["CANCELLED"]
            )
            run.summary_json = json.dumps(
                {
                    "counts": counts,
                    "target_count": int(run.total_count),
                    "terminal_total": terminal_total,
                    "accounting_balanced": terminal_total == int(run.total_count),
                    "item_timeout_seconds": float(item_timeout_seconds),
                    "duration_ms": round((time.monotonic() - scan_started_monotonic) * 1000.0, 2),
                    "queue_backlog_at_completion": counts["PENDING"],
                    "failure_code": failure_code,
                    "failure_detail": detail,
                    "completed_at": _iso(failed_at),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            db.commit()
    except Exception:
        logger.exception("Failed to persist terminal FAILED state for universe scan %s", run_id)


def _fetch_batch(
    *,
    fetch_one: Callable[[UniverseScanItem | Mapping[str, Any]], Mapping[str, Any]],
    snapshots: List[Dict[str, Any]],
    positions: List[int],
    max_workers: int,
    item_timeout_seconds: float,
    physical_slots: threading.BoundedSemaphore,
) -> Dict[int, Dict[str, Any]]:
    """Fetch one batch with an independent deadline for every started item.

    A timed-out attempt releases its logical worker slot immediately, so queued
    items are still executed and are never failed merely because another item
    in the same batch is slow.
    """
    results: Dict[int, Dict[str, Any]] = {}
    queued = list(zip(snapshots, positions))
    if not queued:
        return results
    timeout_seconds = max(0.001, float(item_timeout_seconds))
    worker_limit = max(1, min(int(max_workers), len(queued)))
    condition = threading.Condition()
    attempts: Dict[int, _FetchAttempt] = {}
    next_index = 0

    def run_attempt(attempt: _FetchAttempt, snapshot: Dict[str, Any]) -> None:
        result = None
        error = None
        try:
            with condition:
                attempt.started_at = time.monotonic()
                condition.notify_all()
            try:
                result = fetch_one(snapshot)
            except Exception as exc:
                error = exc
        finally:
            physical_slots.release()
            finished_at = time.monotonic()
            with condition:
                attempt.finished_at = finished_at
                attempt.result = result
                attempt.error = error
                condition.notify_all()

    def start_next_locked() -> bool:
        nonlocal next_index
        if next_index >= len(queued):
            return False
        if not physical_slots.acquire(blocking=False):
            return False
        snapshot, position = queued[next_index]
        next_index += 1
        attempt = _FetchAttempt(position=position, created_at=time.monotonic())
        attempts[position] = attempt
        threading.Thread(
            target=run_attempt,
            args=(attempt, snapshot),
            name=f"qp-universe-scan-{position}",
            daemon=True,
        ).start()
        return True

    def timeout_result() -> Dict[str, Any]:
        return {
            "status": "FAILED",
            "error_code": "ITEM_TIMEOUT",
            "error_detail": f"single-item fetch exceeded {timeout_seconds:g}s deadline",
        }

    with condition:
        while len(attempts) < worker_limit and start_next_locked():
            pass
        while attempts or next_index < len(queued):
            for position, attempt in list(attempts.items()):
                if attempt.finished_at is None or attempt.started_at is None:
                    continue
                attempts.pop(position, None)
                if attempt.finished_at - attempt.started_at >= timeout_seconds:
                    results[position] = timeout_result()
                elif attempt.error is not None:
                    results[position] = _normalize_fetch_result(_result_from_exception(attempt.error))
                else:
                    results[position] = _normalize_fetch_result(attempt.result)

            now = time.monotonic()
            for position, attempt in list(attempts.items()):
                if attempt.started_at is not None and now - attempt.started_at >= timeout_seconds:
                    attempts.pop(position, None)
                    results[position] = timeout_result()

            while len(attempts) < worker_limit and start_next_locked():
                pass
            if not attempts and next_index < len(queued):
                # Timed-out worker threads cannot be force-killed. Wait one bounded
                # grace period for a physical slot, then fail unstarted items instead
                # of deadlocking the batch forever behind hung provider calls.
                condition.wait(timeout=timeout_seconds)
                while len(attempts) < worker_limit and start_next_locked():
                    pass
                if not attempts and next_index < len(queued):
                    while next_index < len(queued):
                        _, position = queued[next_index]
                        next_index += 1
                        results[position] = {
                            "status": "FAILED",
                            "error_code": "ITEM_TIMEOUT",
                            "error_detail": (
                                "item could not start because every physical fetch slot "
                                "remained occupied by timed-out requests"
                            ),
                        }
            if not attempts and next_index >= len(queued):
                break
            started_attempts = [
                attempt
                for attempt in attempts.values()
                if attempt.started_at is not None
            ]
            if started_attempts:
                next_deadline = min(
                    attempt.started_at + timeout_seconds
                    for attempt in started_attempts
                    if attempt.started_at is not None
                )
                wait_seconds = max(0.0, next_deadline - time.monotonic())
            else:
                wait_seconds = 0.05
            condition.wait(timeout=wait_seconds)
    return results


def run_scan(
    run_id: str,
    *,
    fetcher: Optional[Callable[[UniverseScanItem | Mapping[str, Any]], Mapping[str, Any]]] = None,
    retry_failed: bool = False,
    item_timeout_seconds: float = DEFAULT_ITEM_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    scan_started_monotonic = time.monotonic()
    with _ACTIVE_LOCK:
        if run_id in _ACTIVE_RUNS:
            payload = get_scan_run(run_id, include_items=True)
            payload["already_running"] = True
            return payload
        _ACTIVE_RUNS.add(run_id)
    try:
        return _run_scan_impl(
            run_id,
            fetcher=fetcher,
            retry_failed=retry_failed,
            item_timeout_seconds=item_timeout_seconds,
            scan_started_monotonic=scan_started_monotonic,
        )
    except Exception as exc:
        _mark_scan_failed_after_error(
            run_id,
            exc,
            scan_started_monotonic=scan_started_monotonic,
            item_timeout_seconds=item_timeout_seconds,
        )
        raise
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_RUNS.discard(run_id)
            _ACTIVE_EVENTS.pop(run_id, None)
            _ACTIVE_THREADS.pop(run_id, None)


def _run_scan_impl(
    run_id: str,
    *,
    fetcher: Optional[Callable[[UniverseScanItem | Mapping[str, Any]], Mapping[str, Any]]] = None,
    retry_failed: bool = False,
    item_timeout_seconds: float = DEFAULT_ITEM_TIMEOUT_SECONDS,
    scan_started_monotonic: float,
) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    fetch_one = fetcher or fetch_market_snapshot

    with database.SessionLocal() as db:
        run = db.query(UniverseScanRun).filter_by(run_id=run_id).first()
        if run is None:
            raise LookupError("SCAN_RUN_NOT_FOUND")
        if run.status in TERMINAL_RUN_STATUSES and not retry_failed:
            return {**_serialize_run(run), "items": _list_items(db, run_id, limit=5000)}
        if retry_failed:
            db.query(UniverseScanItem).filter(
                UniverseScanItem.run_id == run_id,
                UniverseScanItem.status.in_(("FAILED", "PARTIAL")),
            ).update({"status": "PENDING"}, synchronize_session=False)
        run.status = "RUNNING"
        run.stage = "SCANNING"
        run.started_at = run.started_at or _utc_now()
        run.heartbeat_at = _utc_now()
        run.finished_at = None
        run.last_error = None
        _update_run_counts(db, run)
        db.commit()
        batch_size = int(run.batch_size)
        max_workers = int(run.max_workers)

    with _ACTIVE_LOCK:
        cancel_event = _ACTIVE_EVENTS.setdefault(run_id, threading.Event())
    physical_slots = threading.BoundedSemaphore(max_workers)

    while True:
        if cancel_event.is_set():
            break
        with database.SessionLocal() as db:
            rows = (
                db.query(UniverseScanItem)
                .filter_by(run_id=run_id, status="PENDING")
                .order_by(UniverseScanItem.position.asc())
                .limit(batch_size)
                .all()
            )
            snapshots = [
                {
                    "source_symbol": row.source_symbol,
                    "source_market": row.source_market,
                }
                for row in rows
            ]
            positions = [row.position for row in rows]
        if not rows:
            break

        results = _fetch_batch(
            fetch_one=fetch_one,
            snapshots=snapshots,
            positions=positions,
            max_workers=max_workers,
            item_timeout_seconds=item_timeout_seconds,
            physical_slots=physical_slots,
        )

        with database.SessionLocal() as db:
            for row in db.query(UniverseScanItem).filter(
                UniverseScanItem.run_id == run_id,
                UniverseScanItem.position.in_(positions),
            ).all():
                _apply_item_result(
                    db,
                    row,
                    results.get(
                        row.position,
                        {"status": "FAILED", "error_code": "NO_RESULT"},
                    ),
                )
            run = db.query(UniverseScanRun).filter_by(run_id=run_id).one()
            _update_run_counts(db, run)
            db.commit()
        if cancel_event.is_set():
            break

    with database.SessionLocal() as db:
        run = db.query(UniverseScanRun).filter_by(run_id=run_id).one()
        cancelled = cancel_event.is_set() or run.cancel_requested_at is not None
        if cancelled:
            db.query(UniverseScanItem).filter_by(run_id=run_id, status="PENDING").update(
                {"status": "CANCELLED"}, synchronize_session=False
            )
        _update_run_counts(db, run)
        counts = _recompute_counts(db, run_id)
        if cancelled:
            final_status = "CANCELLED"
        elif counts["PENDING"]:
            final_status = "FAILED"
        elif counts["SUCCESS"] and not any(
            counts[key]
            for key in ("PARTIAL", "FAILED", "UNSUPPORTED", "PERMISSION_MISSING", "UNRESOLVED")
        ):
            final_status = "SUCCEEDED"
        elif counts["SUCCESS"] or counts["PARTIAL"]:
            final_status = "PARTIAL"
        else:
            final_status = "FAILED"
        run.status = final_status
        run.stage = "COMPLETED" if final_status in {"SUCCEEDED", "PARTIAL"} else final_status
        run.finished_at = _utc_now()
        run.heartbeat_at = run.finished_at
        terminal_total = (
            counts["SUCCESS"]
            + counts["PARTIAL"]
            + counts["FAILED"]
            + counts["UNSUPPORTED"]
            + counts["PERMISSION_MISSING"]
            + counts["UNRESOLVED"]
            + counts["CANCELLED"]
        )
        market_stats = _market_stats_for_run(db, run_id)
        coverage_totals = _coverage_totals(market_stats)
        run.summary_json = json.dumps(
            {
                "counts": counts,
                "target_count": int(run.total_count),
                "terminal_total": terminal_total,
                "accounting_balanced": terminal_total == int(run.total_count),
                "min_analysis_bars": MIN_ANALYSIS_BARS,
                "item_timeout_seconds": float(item_timeout_seconds),
                "duration_ms": round((time.monotonic() - scan_started_monotonic) * 1000.0, 2),
                "queue_backlog_at_completion": counts["PENDING"],
                "coverage": coverage_totals,
                "market_stats": market_stats,
                "completed_at": _iso(run.finished_at),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        db.commit()
        db.refresh(run)
        payload = {**_serialize_run(run), "items": _list_items(db, run_id, limit=5000)}

    return payload


def start_scan(
    run_id: str,
    *,
    fetcher: Optional[Callable[[UniverseScanItem | Mapping[str, Any]], Mapping[str, Any]]] = None,
    retry_failed: bool = False,
) -> Dict[str, Any]:
    with _ACTIVE_LOCK:
        current = _ACTIVE_THREADS.get(run_id)
        if current is not None and current.is_alive():
            return get_scan_run(run_id, include_items=False)
        _ACTIVE_EVENTS.setdefault(run_id, threading.Event())
        thread = threading.Thread(
            target=run_scan,
            kwargs={"run_id": run_id, "fetcher": fetcher, "retry_failed": retry_failed},
            name=f"qp-scan-{run_id[-10:]}",
            daemon=True,
        )
        _ACTIVE_THREADS[run_id] = thread
        thread.start()
    return get_scan_run(run_id, include_items=False)


def _list_items(db: Any, run_id: str, *, limit: int, offset: int = 0) -> List[Dict[str, Any]]:
    rows = (
        db.query(UniverseScanItem)
        .filter_by(run_id=run_id)
        .order_by(UniverseScanItem.position.asc())
        .offset(max(0, int(offset)))
        .limit(max(1, min(int(limit), 1000)))
        .all()
    )
    return [_serialize_item(row) for row in rows]


def get_scan_run(
    run_id: str,
    *,
    include_items: bool = True,
    item_limit: int = 200,
    item_offset: int = 0,
) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    with database.SessionLocal() as db:
        run = db.query(UniverseScanRun).filter_by(run_id=run_id).first()
        if run is None:
            raise LookupError("SCAN_RUN_NOT_FOUND")
        payload = _serialize_run(run)
        if include_items:
            payload["items"] = _list_items(db, run_id, limit=item_limit, offset=item_offset)
            payload["items_total"] = (
                db.query(UniverseScanItem).filter_by(run_id=run_id).count()
            )
        return payload


def list_scan_runs(limit: int = 20) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    with database.SessionLocal() as db:
        total = db.query(UniverseScanRun).count()
        rows = (
            db.query(UniverseScanRun)
            .order_by(UniverseScanRun.id.desc())
            .limit(max(1, min(int(limit), 100)))
            .all()
        )
        return {"items": [_serialize_run(row, include_definition=False) for row in rows], "total": total}


def cancel_scan(run_id: str) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    with _ACTIVE_LOCK:
        event = _ACTIVE_EVENTS.get(run_id)
        if event is not None:
            event.set()
    with database.SessionLocal() as db:
        run = db.query(UniverseScanRun).filter_by(run_id=run_id).first()
        if run is None:
            raise LookupError("SCAN_RUN_NOT_FOUND")
        if run.status in TERMINAL_RUN_STATUSES:
            return _serialize_run(run)
        run.cancel_requested_at = _utc_now()
        run.status = "CANCELLED"
        run.stage = "CANCELLED"
        run.finished_at = _utc_now()
        db.query(UniverseScanItem).filter_by(run_id=run_id, status="PENDING").update(
            {"status": "CANCELLED"}, synchronize_session=False
        )
        _update_run_counts(db, run)
        db.commit()
        db.refresh(run)
        return _serialize_run(run)


def retry_scan_failures(run_id: str) -> Dict[str, Any]:
    ensure_universe_scan_tables()
    with database.SessionLocal() as db:
        run = db.query(UniverseScanRun).filter_by(run_id=run_id).first()
        if run is None:
            raise LookupError("SCAN_RUN_NOT_FOUND")
        reset = db.query(UniverseScanItem).filter(
            UniverseScanItem.run_id == run_id,
            UniverseScanItem.status.in_(("FAILED", "PARTIAL")),
        ).update({"status": "PENDING"}, synchronize_session=False)
        if reset == 0:
            raise ValueError("no failed or partial items to retry")
        run.status = "QUEUED"
        run.stage = "QUEUED"
        run.finished_at = None
        run.last_error = None
        _update_run_counts(db, run)
        db.commit()
    return start_scan(run_id, retry_failed=True)
