#!/usr/bin/env python3
"""Redact QP-034 evidence to aggregate and provenance-only artifacts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qp030_release_contract import QP034_EVIDENCE_SCHEMA_VERSION  # noqa: E402
from qp034_evidence import (  # noqa: E402
    BINDING_SCHEMA_VERSION,
    SOURCE_PATHS,
    build_worktree_binding,
)


TASK = "QP-034"
SANITIZER_SCHEMA_VERSION = 1
RAW_MANIFEST_NAME = "raw-source-manifest.json"
DAILY_SUMMARY_NAME = "daily-matrix-summary.json"
EVIDENCE_PATHS = (
    "README.md",
    "commands.md",
    "SHA256SUMS",
    "adjustment-cases.json",
    "audit-run.stdout.json",
    "audit-summary.json",
    "backtest-rejection-cases.json",
    "daily-matrix.csv",
    "daily-matrix.json",
    "four-hour-results.json",
    "market-clock-scenarios.json",
    "offline-audit-inputs.json",
    "offline-samples/a-stock-600519-m60.json",
    "offline-samples/okx-btcusdt-60m.json",
    "pytest.log",
    "security-scan.log",
    "volume-unit-reconciliation.json",
)
FORBIDDEN_JSON_KEYS = frozenset(
    {
        "open",
        "high",
        "low",
        "close",
        "price",
        "daily_high",
        "daily_low",
        "raw_volume",
        "stored_daily_volume",
        "normalized_volume",
        "volume",
        "volume_raw",
        "event_volume",
        "turnover_amount",
        "quote_volume",
        "previous_close",
        "event_open",
        "event_close",
        "open_return_pct",
        "raw_gap_ratio",
        "implied_vwap",
        "selected_multiplier",
        "multiplier",
        "factor",
        "cash_dividend_per_share",
    }
)
_DEVELOPMENT_ROOTS = ("tmp", "Users", "home", "private/tmp")
PATH_MARKERS = tuple(f"/{root}/" for root in _DEVELOPMENT_ROOTS) + ("file://",)
DEVELOPMENT_PATH_RE = re.compile(
    r"(?i)(?:[a-z]:\\"
    + "Users"
    + r"\\|/(?:"
    + "|".join(_DEVELOPMENT_ROOTS)
    + r")(?:/|$))"
)
EXPECTED_REJECTION_CODES = {
    "OHLC_HIGH_INVALID",
    "OHLC_LOW_INVALID",
    "NEGATIVE_VOLUME",
    "INVALID_OHLCV_NUMBER",
    "DUPLICATE_TIMESTAMP",
}


class EvidenceSanitizationError(ValueError):
    """Raised when source evidence is inconsistent or still unsafe."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvidenceSanitizationError(f"cannot load {path.name}: {exc}") from exc


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EvidenceSanitizationError(message)


def _ordered_counts(
    counter: Counter[str],
    preferred: Iterable[str] = (),
) -> dict[str, int]:
    result: dict[str, int] = {}
    for key in preferred:
        result[key] = counter.get(key, 0)
    for key in sorted(counter):
        if key not in result:
            result[key] = counter[key]
    return result


def _count_maps_match(left: Any, right: Any) -> bool:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return left == right
    keys = set(left) | set(right)
    return all(left.get(key, 0) == right.get(key, 0) for key in keys)


def _boolean_checks(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): item
        for key, item in value.items()
        if isinstance(item, bool)
    }


def _source_manifest_entries(root: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for relative_path in EVIDENCE_PATHS:
        path = root / relative_path
        if not path.is_file() or path.name == "SHA256SUMS":
            continue
        entries.append(
            {
                "path": relative_path,
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            }
        )
    return entries


def ensure_raw_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / RAW_MANIFEST_NAME
    if manifest_path.is_file():
        payload = load_json(manifest_path)
        _require(
            isinstance(payload, dict)
            and payload.get("schema_version") == SANITIZER_SCHEMA_VERSION
            and isinstance(payload.get("entries"), list),
            f"{RAW_MANIFEST_NAME} is not a supported raw-source manifest",
        )
        return payload
    entries = _source_manifest_entries(root)
    _require(bool(entries), "no source evidence files are available to hash")
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": "RAW_FILES_REMOVED_OR_REDACTED",
        "hash_algorithm": "sha256",
        "entry_count": len(entries),
        "entries": entries,
        "note": (
            "Relative paths and hashes only. Raw market values were removed from "
            "the distributable evidence directory."
        ),
    }


def _validate_daily_csv(path: Path, expected_rows: int) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    _require(len(rows) == expected_rows, "daily matrix CSV and JSON row counts differ")
    _require(len(fieldnames) == 18, "daily matrix CSV must contain 18 columns")
    keys = {(row.get("symbol"), row.get("date")) for row in rows}
    _require(len(keys) == expected_rows, "daily matrix CSV symbol/date keys are not unique")
    return {
        "column_count": len(fieldnames),
        "row_count": len(rows),
        "unique_symbol_date_count": len(keys),
    }


def summarize_daily_matrix(payload: dict[str, Any]) -> dict[str, Any]:
    rows = payload.get("rows")
    _require(isinstance(rows, list), "daily-matrix.json must contain rows")
    _require(bool(rows), "daily-matrix.json rows must not be empty")
    raw_summary = (
        payload.get("summary")
        if isinstance(payload.get("summary"), dict)
        else {}
    )
    source_authorization: Counter[str] = Counter()
    markets: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    stored_units: Counter[str] = Counter()
    raw_units: Counter[str] = Counter()
    volume_verification: Counter[str] = Counter()
    symbols: set[str] = set()
    keys: set[tuple[str, str]] = set()
    shape_pass = 0
    strict_row_rejections = 0
    for row in rows:
        _require(isinstance(row, dict), "daily matrix rows must be objects")
        symbol = str(row.get("symbol") or "")
        trade_date = str(row.get("date") or "")
        _require(bool(symbol and trade_date), "daily matrix row lacks symbol or date")
        symbols.add(symbol)
        keys.add((symbol, trade_date))
        source_authorization[str(row.get("source_authorization") or "UNKNOWN")] += 1
        markets[str(row.get("market") or "UNKNOWN")] += 1
        sources[str(row.get("source") or "UNKNOWN")] += 1
        stored_units[str(row.get("stored_volume_unit") or "UNKNOWN")] += 1
        raw_units[str(row.get("provider_raw_volume_unit") or "UNKNOWN")] += 1
        volume_verification[
            str(row.get("volume_unit_verification") or "UNKNOWN")
        ] += 1
        if row.get("row_shape_pass") is True:
            shape_pass += 1
        checks = row.get("checks")
        if (
            isinstance(checks, dict)
            and checks.get("strict_bar_validation_accepts_row") is False
        ):
            strict_row_rejections += 1
    _require(len(keys) == len(rows), "daily matrix symbol/date keys are not unique")
    raw_strict_count = raw_summary.get("strict_validation_rejection_count")
    strict_count = (
        int(raw_strict_count)
        if isinstance(raw_strict_count, (int, float))
        and not isinstance(raw_strict_count, bool)
        and float(raw_strict_count).is_integer()
        and raw_strict_count >= strict_row_rejections
        else strict_row_rejections
    )
    raw_strict_codes = raw_summary.get("strict_validation_rejection_codes")
    strict_codes = (
        sorted(
            {
                str(code).strip()
                for code in raw_strict_codes
                if isinstance(code, str) and str(code).strip()
            }
        )
        if isinstance(raw_strict_codes, list)
        else []
    )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": "AGGREGATE_ONLY",
        "mode": "READ_ONLY_REAL_STORED_DATA_AUDIT",
        "selected_symbols": len(symbols),
        "target_days": len(rows),
        "minimum_required_target_days": 600,
        "minimum_requirement_pass": len(rows) >= 600,
        "ohlcv_shape_pass_rows": shape_pass,
        "ohlcv_shape_fail_rows": len(rows) - shape_pass,
        "strict_validation_rejection_count": strict_count,
        "strict_validation_rejection_codes": strict_codes,
        "ohlcv_matrix_pass": (
            shape_pass == len(rows)
            and strict_count == 0
            and not strict_codes
        ),
        "volume_unit_verified_rows": volume_verification.get(
            "VERIFIED_BY_RAW_PROVIDER_VOLUME", 0
        ),
        "volume_unit_unverified_rows": volume_verification.get(
            "NOT_INDEPENDENTLY_VERIFIED", 0
        ),
        "volume_unit_quarantined_rows": volume_verification.get("QUARANTINED", 0),
        "volume_unit_verification_counts": _ordered_counts(
            volume_verification,
            (
                "VERIFIED_BY_RAW_PROVIDER_VOLUME",
                "NOT_INDEPENDENTLY_VERIFIED",
                "QUARANTINED",
            ),
        ),
        "rows_by_source_authorization": _ordered_counts(
            source_authorization,
            ("AUTHORIZED", "PROHIBITED", "NOT_VERIFIED"),
        ),
        "rows_by_market": _ordered_counts(
            markets,
            ("a_share", "crypto", "hk_equity", "us_equity"),
        ),
        "rows_by_source": _ordered_counts(sources),
        "rows_by_stored_volume_unit": _ordered_counts(stored_units),
        "rows_by_provider_raw_volume_unit": _ordered_counts(raw_units),
        "symbol_count_by_market": {
            market: len(
                {
                    str(row.get("symbol"))
                    for row in rows
                    if str(row.get("market")) == market
                }
            )
            for market in sorted(markets)
        },
        "volume_unit_matrix_pass": (
            volume_verification.get("VERIFIED_BY_RAW_PROVIDER_VOLUME", 0)
            == len(rows)
            and volume_verification.get("NOT_INDEPENDENTLY_VERIFIED", 0) == 0
            and volume_verification.get("QUARANTINED", 0) == 0
        ),
        "formal_acceptance": (
            "PASS"
            if source_authorization.get("AUTHORIZED", 0) == len(rows)
            and volume_verification.get("VERIFIED_BY_RAW_PROVIDER_VOLUME", 0)
            == len(rows)
            else "BLOCKED_SOURCE_AUTHORIZATION"
        ),
        "redaction_note": (
            "Per-row OHLCV and volume values are not distributable. Only "
            "aggregate counts and classifications remain."
        ),
    }


def _daily_summary(
    root: Path,
    audit: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    summary_path = root / DAILY_SUMMARY_NAME
    raw_matrix_path = root / "daily-matrix.json"
    csv_validation: dict[str, Any] | None = None
    if raw_matrix_path.is_file():
        raw_matrix = load_json(raw_matrix_path)
        _require(isinstance(raw_matrix, dict), "daily-matrix.json root must be an object")
        if isinstance(raw_matrix.get("rows"), list):
            summary = summarize_daily_matrix(raw_matrix)
            csv_path = root / "daily-matrix.csv"
            if csv_path.is_file():
                csv_validation = _validate_daily_csv(
                    csv_path,
                    summary["target_days"],
                )
            existing = audit.get("results", {}).get("daily_matrix", {})
            if isinstance(existing, dict):
                for key in (
                    "selected_symbols",
                    "target_days",
                    "ohlcv_shape_pass_rows",
                    "ohlcv_shape_fail_rows",
                    "strict_validation_rejection_count",
                    "strict_validation_rejection_codes",
                    "ohlcv_matrix_pass",
                    "volume_unit_verified_rows",
                    "volume_unit_unverified_rows",
                    "volume_unit_quarantined_rows",
                    "volume_unit_verification_counts",
                    "rows_by_source_authorization",
                    "rows_by_market",
                    "rows_by_source",
                    "rows_by_stored_volume_unit",
                    "rows_by_provider_raw_volume_unit",
                    "symbol_count_by_market",
                ):
                    if key in existing:
                        if key in {
                            "volume_unit_verification_counts",
                            "rows_by_source_authorization",
                            "rows_by_market",
                            "rows_by_source",
                            "rows_by_stored_volume_unit",
                            "rows_by_provider_raw_volume_unit",
                            "symbol_count_by_market",
                        }:
                            _require(
                                _count_maps_match(existing[key], summary[key]),
                                "daily-matrix.json and audit-summary.json disagree "
                                f"on {key}",
                            )
                            continue
                        _require(
                            existing[key] == summary[key],
                            f"daily-matrix.json and audit-summary.json disagree on {key}",
                        )
            return summary, csv_validation
    if summary_path.is_file():
        sanitized = load_json(summary_path)
        _require(
            isinstance(sanitized, dict)
            and sanitized.get("schema_version") == SANITIZER_SCHEMA_VERSION,
            f"{DAILY_SUMMARY_NAME} has an unsupported schema",
        )
        return sanitized, None
    existing = audit.get("results", {}).get("daily_matrix")
    _require(isinstance(existing, dict), "daily matrix aggregate evidence is missing")
    sanitized = {
        key: value
        for key, value in existing.items()
        if key
        not in {
            "database",
            "symbols",
            "issues",
        }
    }
    sanitized.update(
        {
            "schema_version": SANITIZER_SCHEMA_VERSION,
            "task": TASK,
            "status": "AGGREGATE_ONLY",
            "redaction_note": (
                "Per-row OHLCV and volume values are not distributable. Only "
                "aggregate counts and classifications remain."
            ),
        }
    )
    return sanitized, None


def _volume_summary(
    path: Path,
    daily_summary: dict[str, Any],
) -> dict[str, Any]:
    payload = load_json(path)
    _require(isinstance(payload, dict), "volume-unit evidence must be an object")
    _require(
        isinstance(payload.get("errors"), list) and not payload["errors"],
        "volume-unit reconciliation contains source errors",
    )
    if (
        payload.get("schema_version") == SANITIZER_SCHEMA_VERSION
        and isinstance(payload.get("cases"), list)
    ):
        normalized = dict(payload)
        normalized["cases"] = [
            {
                **case,
                "checks": _boolean_checks(case.get("checks")),
            }
            for case in payload["cases"]
            if isinstance(case, dict)
        ]
        return normalized
    cases = payload.get("cases")
    _require(isinstance(cases, list), "volume-unit reconciliation cases are missing")
    statuses: Counter[str] = Counter()
    authorizations: Counter[str] = Counter()
    storage_consistency: Counter[str] = Counter()
    units: set[str] = set()
    sanitized_cases: list[dict[str, Any]] = []
    for case in cases:
        _require(isinstance(case, dict), "volume-unit case must be an object")
        status = str(case.get("status") or "UNKNOWN")
        authorization = str(case.get("source_authorization") or "UNKNOWN")
        raw_unit = str(case.get("raw_unit") or "UNKNOWN")
        normalized_unit = str(case.get("normalized_unit") or "UNKNOWN")
        storage = case.get("storage_consistency_pass")
        consistency = (
            "PASS" if storage is True else "FAIL" if storage is False else "UNVERIFIED"
        )
        statuses[status] += 1
        authorizations[authorization] += 1
        storage_consistency[consistency] += 1
        units.update({raw_unit, normalized_unit})
        sanitized_cases.append(
            {
                "symbol": case.get("symbol"),
                "provider": case.get("provider"),
                "trade_date": case.get("trade_date"),
                "asset_kind": case.get("asset_kind"),
                "raw_unit": raw_unit,
                "normalized_unit": normalized_unit,
                "source_authorization": authorization,
                "status": status,
                "storage_consistency": consistency,
                "checks": _boolean_checks({
                    "vwap_inside_daily_range": case.get("vwap_inside_daily_range"),
                    "unit_semantics_pass": case.get("unit_semantics_pass"),
                    "storage_consistency_pass": storage,
                    "alternate_multiplier_rejected": case.get(
                        "alternate_multiplier_rejected"
                    ),
                }),
            }
        )
    direct_count = storage_consistency.get("PASS", 0)
    _require(
        direct_count == daily_summary.get("volume_unit_verified_rows"),
        "volume case reports disagree on direct-verification count",
    )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": payload.get("status"),
        "acceptance_status": payload.get("acceptance_status"),
        "unit_classes_observed": sorted(units),
        "case_count": len(sanitized_cases),
        "status_counts": _ordered_counts(statuses, ("PASS", "FAIL")),
        "source_authorization_counts": _ordered_counts(authorizations),
        "storage_consistency_counts": _ordered_counts(
            storage_consistency,
            ("PASS", "FAIL", "UNVERIFIED"),
        ),
        "direct_verification_count": direct_count,
        "cases": sanitized_cases,
        "errors": [],
        "redaction_note": (
            "Quotes, volumes, turnover, implied prices, multipliers and candidate "
            "arrays were removed."
        ),
    }


def _adjustment_summary(path: Path) -> dict[str, Any]:
    payload = load_json(path)
    _require(isinstance(payload, dict), "adjustment evidence must be an object")
    _require(
        isinstance(payload.get("errors"), list) and not payload["errors"],
        "adjustment evidence contains source errors",
    )
    if payload.get("schema_version") == SANITIZER_SCHEMA_VERSION:
        return payload
    cases = payload.get("cases")
    _require(isinstance(cases, list), "adjustment cases are missing")
    statuses: Counter[str] = Counter()
    authorizations: Counter[str] = Counter()
    sanitized_cases: list[dict[str, Any]] = []
    for case in cases:
        _require(isinstance(case, dict), "adjustment case must be an object")
        status = str(case.get("status") or "UNKNOWN")
        authorization = str(case.get("source_authorization") or "UNKNOWN")
        statuses[status] += 1
        authorizations[authorization] += 1
        checks = case.get("checks")
        sanitized_cases.append(
            {
                "label": case.get("label"),
                "kind": case.get("kind"),
                "symbol": case.get("symbol"),
                "provider": case.get("provider"),
                "event_date": case.get("event_date"),
                "previous_trading_date": case.get("previous_trading_date"),
                "source_authorization": authorization,
                "status": status,
                "checks": _boolean_checks(checks),
            }
        )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": payload.get("status"),
        "acceptance_status": payload.get("acceptance_status"),
        "required_categories": payload.get("required_categories") or [],
        "category_results": payload.get("category_results") or {},
        "case_count": len(sanitized_cases),
        "status_counts": _ordered_counts(statuses, ("PASS", "FAIL")),
        "source_authorization_counts": _ordered_counts(authorizations),
        "cases": sanitized_cases,
        "errors": [],
        "redaction_note": (
            "Raw, adjusted and event-market prices plus derived price gaps and "
            "corporate-action values were removed."
        ),
    }


def _four_hour_summary(path: Path) -> dict[str, Any]:
    payload = load_json(path)
    _require(isinstance(payload, dict), "four-hour evidence must be an object")
    _require(
        isinstance(payload.get("errors"), list) and not payload["errors"],
        "four-hour evidence contains source errors",
    )
    if payload.get("schema_version") == SANITIZER_SCHEMA_VERSION:
        return payload
    samples = payload.get("samples")
    _require(isinstance(samples, list), "four-hour samples are missing")
    sanitized_samples: list[dict[str, Any]] = []
    for sample in samples:
        _require(isinstance(sample, dict), "four-hour sample must be an object")
        sanitized_samples.append(
            {
                "label": sample.get("label"),
                "symbol": sample.get("symbol"),
                "market": sample.get("market"),
                "exchange_timezone": sample.get("exchange_timezone"),
                "input_bars": sample.get("input_bars"),
                "status": sample.get("status"),
                "error_code": sample.get("error_code"),
                "aggregated_bars": sample.get("aggregated_bars"),
                "skipped_codes": sample.get("skipped_codes") or [],
                "source_authorization": sample.get("source_authorization"),
                "acceptance_status": sample.get("acceptance_status"),
            }
        )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": payload.get("status"),
        "four_market_rows_present": payload.get("four_market_rows_present"),
        "technical_results": payload.get("technical_results") or {},
        "formal_acceptance": payload.get("formal_acceptance"),
        "policy": payload.get("policy"),
        "market_results": payload.get("market_results") or {},
        "samples": sanitized_samples,
        "errors": [],
        "note": payload.get("note"),
        "redaction_note": (
            "First/last aggregate OHLCV bars, source filenames, timestamps and "
            "skip metadata were removed."
        ),
    }


def _offline_inputs_summary(
    path: Path,
    raw_manifest: dict[str, Any],
    four_hour: dict[str, Any],
) -> dict[str, Any]:
    payload = load_json(path)
    _require(isinstance(payload, dict), "offline input evidence must be an object")
    if payload.get("status") == "METADATA_AND_HASHES_ONLY":
        return payload
    intraday = payload.get("intraday")
    _require(isinstance(intraday, dict), "offline intraday metadata is missing")
    sample_auth = {
        str(sample.get("market")): {
            "symbol": sample.get("symbol"),
            "source_authorization": sample.get("source_authorization"),
            "input_bars": sample.get("input_bars"),
            "status": sample.get("status"),
        }
        for sample in four_hour.get("samples", [])
        if isinstance(sample, dict)
    }
    hashes = {
        str(entry.get("path")): entry.get("sha256")
        for entry in raw_manifest.get("entries", [])
        if isinstance(entry, dict)
    }
    markets: dict[str, Any] = {}
    for market, metadata in intraday.items():
        if metadata is None:
            markets[str(market)] = {
                "sample_present": False,
                "status": "UNSUPPORTED",
                "source_authorization": "PROHIBITED_OR_UNAVAILABLE",
            }
            continue
        _require(isinstance(metadata, dict), "offline market metadata must be an object")
        relative_path = str(metadata.get("file") or "")
        related = sample_auth.get(str(market), {})
        markets[str(market)] = {
            "sample_present": True,
            "symbol": metadata.get("symbol"),
            "timezone": metadata.get("timezone"),
            "source": metadata.get("source"),
            "source_authorization": related.get("source_authorization"),
            "status": related.get("status"),
            "bar_count": related.get("input_bars"),
            "source_file_sha256": hashes.get(relative_path),
        }
    quotes = payload.get("volume_quotes")
    adjustments = payload.get("adjustments")
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": "METADATA_AND_HASHES_ONLY",
        "captured_at_utc": payload.get("captured_at_utc"),
        "capture_note": payload.get("capture_note"),
        "offline_raw_samples_removed": True,
        "markets": markets,
        "adjustment_case_count": len(adjustments) if isinstance(adjustments, list) else 0,
        "volume_quote_count": len(quotes) if isinstance(quotes, list) else 0,
        "redaction_note": (
            "Offline provider payloads were deleted after hashing. Only capture "
            "metadata, source authorization, counts and hashes remain."
        ),
    }


def _audit_run_tombstone(path: Path) -> dict[str, Any]:
    payload = load_json(path)
    _require(isinstance(payload, dict), "audit stdout evidence must be an object")
    if payload.get("schema_version") == SANITIZER_SCHEMA_VERSION:
        return payload
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": "STALE_RAW_STDOUT_REMOVED",
        "authoritative_evidence": "audit-summary.json",
        "raw_payload_sha256": sha256_file(path),
        "reason": (
            "The captured stdout was stale and contained local filesystem paths "
            "plus a superseded direct-verification aggregate."
        ),
    }


def _backtest_summary(
    payload: dict[str, Any],
    fallback: dict[str, Any] | None,
) -> dict[str, Any]:
    source = payload if payload.get("cases") else (fallback or {})
    cases = source.get("cases")
    _require(isinstance(cases, list), "backtest rejection cases are missing")
    sanitized_cases = [
        {
            "case": case.get("case"),
            "passed": case.get("passed"),
            "rejection_codes": case.get("rejection_codes") or [],
        }
        for case in cases
        if isinstance(case, dict)
    ]
    rejected = sum(case.get("passed") is False for case in sanitized_cases)
    codes = {
        str(code)
        for case in sanitized_cases
        for code in case.get("rejection_codes", [])
    }
    _require(rejected == 5, "backtest rejection evidence must contain five rejections")
    _require(
        EXPECTED_REJECTION_CODES.issubset(codes),
        "backtest rejection evidence is missing an expected reason code",
    )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": source.get("status"),
        "case_count": len(sanitized_cases),
        "control_passed": any(case.get("passed") is True for case in sanitized_cases),
        "rejected_case_count": rejected,
        "cases": sanitized_cases,
    }


def _market_clock_summary(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("schema_version") == SANITIZER_SCHEMA_VERSION:
        return payload
    scenarios = payload.get("scenarios")
    _require(isinstance(scenarios, list), "market clock scenarios are missing")
    passed = sum(
        scenario.get("pass") is True
        for scenario in scenarios
        if isinstance(scenario, dict)
    )
    return {
        "schema_version": SANITIZER_SCHEMA_VERSION,
        "task": TASK,
        "status": payload.get("status"),
        "scenario_count": len(scenarios),
        "passed_count": passed,
        "failed_count": len(scenarios) - passed,
    }


def _binding(
    audit: dict[str, Any],
    repo_root: Path,
    *,
    release_commit: str | None,
    generated_at_utc: str | None,
) -> dict[str, Any]:
    existing = audit.get("binding")
    if (
        isinstance(existing, dict)
        and release_commit is None
        and generated_at_utc is None
    ):
        binding = dict(existing)
    else:
        existing_generated = (
            str(existing.get("generated_at_utc"))
            if isinstance(existing, dict) and existing.get("generated_at_utc")
            else None
        )
        generated_at = generated_at_utc or existing_generated or utc_now()
        binding = build_worktree_binding(
            repo_root,
            release_commit=release_commit,
            generated_at_utc=generated_at,
        )
    binding["preliminary"] = binding.get("source_files_clean") is not True
    binding["regeneration_required_after_commit"] = (
        binding.get("source_files_clean") is not True
    )
    _require(
        binding.get("schema_version") == BINDING_SCHEMA_VERSION,
        "QP-034 source binding schema is inconsistent",
    )
    return binding


def _sanitized_audit_summary(
    audit: dict[str, Any],
    daily: dict[str, Any],
    volumes: dict[str, Any],
    adjustments: dict[str, Any],
    four_hour: dict[str, Any],
    backtest: dict[str, Any],
    clocks: dict[str, Any],
    binding: dict[str, Any],
    csv_validation: dict[str, Any] | None,
) -> dict[str, Any]:
    source_environment = audit.get("source_environment")
    network_used = (
        source_environment.get("network_used")
        if isinstance(source_environment, dict)
        else None
    )
    acceptance_boundary = (
        dict(audit.get("acceptance_boundary"))
        if isinstance(audit.get("acceptance_boundary"), dict)
        else {}
    )
    generated_at = audit.get("generated_at_utc") or utc_now()
    database_sha256 = (
        audit.get("results", {}).get("daily_matrix", {}).get("database_sha256")
        if isinstance(audit.get("results"), dict)
        else None
    )
    if database_sha256:
        daily["raw_database_sha256"] = database_sha256
    if csv_validation:
        daily["raw_csv_validation"] = csv_validation
    sanitized_daily = dict(daily)
    sanitized_daily.pop("database", None)
    sanitized_daily.pop("symbols", None)
    sanitized_daily.pop("issues", None)
    return {
        "schema_version": QP034_EVIDENCE_SCHEMA_VERSION,
        "task": TASK,
        "generated_at_utc": generated_at,
        "binding": binding,
        "preliminary_binding": binding.get("preliminary") is True,
        "sanitization": {
            "schema_version": SANITIZER_SCHEMA_VERSION,
            "status": "RAW_MARKET_DATA_REDACTED",
            "raw_market_values_present": False,
            "raw_source_manifest": RAW_MANIFEST_NAME,
            "policy": (
                "Aggregate counts, symbols, dates, source authorization, unit "
                "classes, boolean checks, hashes and failure statuses only."
            ),
        },
        "source_environment": {
            "mode": "READ_ONLY",
            "network_used": network_used,
            "local_paths_removed": True,
        },
        "results": {
            "daily_matrix": sanitized_daily,
            "volume_units": {
                "status": volumes.get("status"),
                "acceptance_status": volumes.get("acceptance_status"),
                "unit_classes_observed": volumes.get("unit_classes_observed") or [],
                "case_count": volumes.get("case_count"),
                "direct_verification_count": volumes.get("direct_verification_count"),
                "status_counts": volumes.get("status_counts") or {},
                "source_authorization_counts": (
                    volumes.get("source_authorization_counts") or {}
                ),
                "errors": [],
            },
            "adjustments": {
                "status": adjustments.get("status"),
                "acceptance_status": adjustments.get("acceptance_status"),
                "case_count": adjustments.get("case_count"),
                "status_counts": adjustments.get("status_counts") or {},
                "source_authorization_counts": (
                    adjustments.get("source_authorization_counts") or {}
                ),
                "category_results": adjustments.get("category_results") or {},
                "errors": [],
            },
            "four_hour": four_hour,
            "backtest_rejections": backtest,
            "market_clocks": clocks,
        },
        "acceptance_boundary": acceptance_boundary,
    }


def _assert_tree_has_no_development_paths(root: Path) -> list[str]:
    errors: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"{path.relative_to(root).as_posix()}: not UTF-8 text")
            continue
        for marker in PATH_MARKERS:
            if marker in text:
                errors.append(
                    f"{path.relative_to(root).as_posix()}: contains {marker!r}"
                )
                break
        else:
            match = DEVELOPMENT_PATH_RE.search(text)
            if match:
                errors.append(
                    f"{path.relative_to(root).as_posix()}: contains development path"
                )
    return errors


def _walk_json_values(payload: Any, path: str = "$") -> Iterable[tuple[str, Any]]:
    if isinstance(payload, dict):
        for key, value in payload.items():
            child = f"{path}.{key}"
            yield child, key
            yield from _walk_json_values(value, child)
    elif isinstance(payload, list):
        for index, value in enumerate(payload):
            yield from _walk_json_values(value, f"{path}[{index}]")


def validate_sanitized_tree(root: Path) -> list[str]:
    root = root.resolve()
    errors = _assert_tree_has_no_development_paths(root)
    if (root / "daily-matrix.csv").exists():
        errors.append("daily-matrix.csv: raw row export must be removed")
    if (root / "daily-matrix.json").exists():
        errors.append("daily-matrix.json: raw row export must be removed")
    if (root / "offline-samples").exists():
        errors.append("offline-samples/: raw provider samples must be removed")
    for path in sorted(root.rglob("*.json")):
        try:
            payload = load_json(path)
        except EvidenceSanitizationError as exc:
            errors.append(str(exc))
            continue
        for location, key in _walk_json_values(payload):
            if str(key).lower() in FORBIDDEN_JSON_KEYS:
                errors.append(
                    f"{path.relative_to(root).as_posix()}: forbidden raw field "
                    f"{location}"
                )
    return errors


def validate_conclusions(audit: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if audit.get("task") != TASK:
        errors.append("audit-summary task must be QP-034")
    if audit.get("schema_version") != QP034_EVIDENCE_SCHEMA_VERSION:
        errors.append("audit-summary schema_version must match the QP-034 contract")
    binding = audit.get("binding")
    if not isinstance(binding, dict):
        errors.append("audit-summary binding is missing")
    daily = audit.get("results", {}).get("daily_matrix", {})
    checks = (
        ("selected_symbols", 40),
        ("target_days", 800),
        ("ohlcv_shape_pass_rows", 800),
        ("ohlcv_shape_fail_rows", 0),
        ("volume_unit_verified_rows", 3),
        ("volume_unit_unverified_rows", 777),
        ("volume_unit_quarantined_rows", 20),
    )
    for key, expected in checks:
        if daily.get(key) != expected:
            errors.append(f"daily_matrix.{key} must remain {expected}")
    if daily.get("rows_by_source_authorization") != {
        "AUTHORIZED": 0,
        "PROHIBITED": 460,
        "NOT_VERIFIED": 340,
    }:
        errors.append("daily_matrix source authorization counts changed")
    if daily.get("volume_unit_verification_counts") != {
        "VERIFIED_BY_RAW_PROVIDER_VOLUME": 3,
        "NOT_INDEPENDENTLY_VERIFIED": 777,
        "QUARANTINED": 20,
    }:
        errors.append("daily_matrix volume verification counts changed")
    if daily.get("ohlcv_matrix_pass") is not True:
        errors.append("daily_matrix ohlcv_matrix_pass must remain true")
    if daily.get("volume_unit_matrix_pass") is not False:
        errors.append("daily_matrix volume_unit_matrix_pass must remain false")
    if daily.get("formal_acceptance") != "BLOCKED_SOURCE_AUTHORIZATION":
        errors.append("daily_matrix formal acceptance must remain blocked")
    four_hour = audit.get("results", {}).get("four_hour", {})
    expected_markets = {
        "us_equity": ("PARTIAL", "PROHIBITED"),
        "a_share": ("OK", "NOT_VERIFIED"),
        "hk_equity": ("UNSUPPORTED", "PROHIBITED_OR_UNAVAILABLE"),
        "crypto": ("PARTIAL", "NOT_VERIFIED"),
    }
    technical = four_hour.get("technical_results", {})
    for market, (status, authorization) in expected_markets.items():
        result = technical.get(market, {})
        if result.get("status") != status:
            errors.append(f"four_hour.{market}.status must remain {status}")
        if result.get("source_authorization") != authorization:
            errors.append(
                f"four_hour.{market}.source_authorization must remain {authorization}"
            )
    if four_hour.get("formal_acceptance") != "BLOCKED_SOURCE_AUTHORIZATION":
        errors.append("four_hour formal acceptance must remain blocked")
    clocks = audit.get("results", {}).get("market_clocks", {})
    if clocks.get("scenario_count") != 10 or clocks.get("passed_count") != 10:
        errors.append("market clock result must remain 10/10 passed")
    backtest = audit.get("results", {}).get("backtest_rejections", {})
    if backtest.get("rejected_case_count") != 5:
        errors.append("backtest rejection count must remain five")
    if backtest.get("control_passed") is not True:
        errors.append("backtest valid control must remain passed")
    boundary = audit.get("acceptance_boundary", {})
    if boundary.get("formal_qp034_acceptance") != "BLOCKED_BY_AUTHORIZATION":
        errors.append("QP-034 acceptance boundary must remain blocked")
    return errors


def write_sha256sums(root: Path) -> None:
    files = sorted(
        (
            path
            for path in root.rglob("*")
            if path.is_file()
            and path.name != "SHA256SUMS"
            and not path.name.endswith(".tmp")
        ),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    lines = [
        f"{sha256_file(path)}  {path.relative_to(root).as_posix()}"
        for path in files
    ]
    temporary = root / "SHA256SUMS.tmp"
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    temporary.replace(root / "SHA256SUMS")


def verify_sha256sums(root: Path) -> list[str]:
    sum_path = root / "SHA256SUMS"
    if not sum_path.is_file():
        return ["SHA256SUMS is missing"]
    errors: list[str] = []
    expected: dict[str, str] = {}
    for line_number, line in enumerate(
        sum_path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line:
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2 or len(parts[0]) != 64:
            errors.append(f"SHA256SUMS:{line_number}: malformed entry")
            continue
        expected[parts[1]] = parts[0]
    actual_files = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "SHA256SUMS"
    }
    if set(expected) != actual_files:
        errors.append("SHA256SUMS does not cover exactly the distributable files")
    for relative_path, expected_digest in expected.items():
        path = root / relative_path
        if path.is_file() and sha256_file(path) != expected_digest:
            errors.append(f"SHA256SUMS mismatch: {relative_path}")
    return errors


def sanitize_evidence(
    root: Path,
    repo_root: Path,
    *,
    release_commit: str | None = None,
    generated_at_utc: str | None = None,
    check: bool = False,
) -> dict[str, Any]:
    root = root.resolve()
    repo_root = repo_root.resolve()
    _require(root.is_dir(), f"evidence root does not exist: {root}")
    audit_path = root / "audit-summary.json"
    audit = load_json(audit_path)
    _require(isinstance(audit, dict), "audit-summary.json root must be an object")
    raw_manifest = ensure_raw_manifest(root)
    daily, csv_validation = _daily_summary(root, audit)
    volumes = _volume_summary(
        root / "volume-unit-reconciliation.json",
        daily,
    )
    adjustments = _adjustment_summary(root / "adjustment-cases.json")
    four_hour = _four_hour_summary(root / "four-hour-results.json")
    offline = _offline_inputs_summary(
        root / "offline-audit-inputs.json",
        raw_manifest,
        four_hour,
    )
    audit_run = _audit_run_tombstone(root / "audit-run.stdout.json")
    market_clocks_raw = load_json(root / "market-clock-scenarios.json")
    _require(isinstance(market_clocks_raw, dict), "market clock evidence must be an object")
    clocks = _market_clock_summary(market_clocks_raw)
    backtest_raw = load_json(root / "backtest-rejection-cases.json")
    _require(isinstance(backtest_raw, dict), "backtest evidence must be an object")
    backtest = _backtest_summary(
        backtest_raw,
        audit.get("results", {}).get("backtest_rejections")
        if isinstance(audit.get("results"), dict)
        else None,
    )
    binding = _binding(
        audit,
        repo_root,
        release_commit=release_commit,
        generated_at_utc=generated_at_utc,
    )
    sanitized_audit = _sanitized_audit_summary(
        audit,
        daily,
        volumes,
        adjustments,
        four_hour,
        backtest,
        clocks,
        binding,
        csv_validation,
    )
    conclusion_errors = validate_conclusions(sanitized_audit)
    _require(not conclusion_errors, "; ".join(conclusion_errors))
    outputs = {
        DAILY_SUMMARY_NAME: daily,
        "volume-unit-reconciliation.json": volumes,
        "adjustment-cases.json": adjustments,
        "four-hour-results.json": four_hour,
        "offline-audit-inputs.json": offline,
        "audit-run.stdout.json": audit_run,
        "backtest-rejection-cases.json": backtest,
        "market-clock-scenarios.json": clocks,
        "audit-summary.json": sanitized_audit,
        RAW_MANIFEST_NAME: raw_manifest,
    }
    if not check:
        for name, payload in outputs.items():
            write_json(root / name, payload)
        (root / "daily-matrix.csv").unlink(missing_ok=True)
        (root / "daily-matrix.json").unlink(missing_ok=True)
        shutil.rmtree(root / "offline-samples", ignore_errors=True)
    errors = validate_sanitized_tree(root)
    if not check:
        write_sha256sums(root)
        errors.extend(verify_sha256sums(root))
    else:
        errors.extend(verify_sha256sums(root))
    errors.extend(validate_conclusions(load_json(audit_path)))
    _require(not errors, "\n".join(errors))
    return {
        "task": TASK,
        "status": "CHECKED" if check else "SANITIZED",
        "evidence_root": root.name,
        "binding_preliminary": binding.get("preliminary") is True,
        "source_files_clean": binding.get("source_files_clean") is True,
        "raw_manifest_entries": len(raw_manifest.get("entries", [])),
        "checksum_entries": len(
            (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        ),
        "conclusions": {
            "target_rows": daily.get("target_days"),
            "selected_symbols": daily.get("selected_symbols"),
            "source_authorization": daily.get("rows_by_source_authorization"),
            "volume_unit_matrix_pass": daily.get("volume_unit_matrix_pass"),
            "four_hour_formal_acceptance": four_hour.get("formal_acceptance"),
            "market_clock_passed": clocks.get("passed_count"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--repo-root", default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument("--release-commit")
    parser.add_argument("--generated-at-utc")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = sanitize_evidence(
            args.evidence_root,
            args.repo_root,
            release_commit=args.release_commit,
            generated_at_utc=args.generated_at_utc,
            check=args.check,
        )
    except (OSError, ValueError) as exc:
        print(f"QP-034 evidence sanitization failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
