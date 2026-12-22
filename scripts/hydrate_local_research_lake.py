#!/usr/bin/env python3
"""QuantPilot AI 2.0 — Local Parquet Market Lake & SEC EDGAR PIT Hydrator.

Idempotent, resumable CLI tool that populates the local research lake strictly via:
  1. Verified Tier 0 `yfinance` (`auto_adjust=False`, `prepost=False`) routed through
     `backend/data_gateway/providers.py`:
     - `1d`: 5-year raw closed history across US, HK, CN, and Crypto symbols.
     - `60m` -> `4h`: 1-year intraday closed bars resampled strictly into US RTH buckets
       (`RTH_AM_4H` 240m / `RTH_PM_2H30M` 150m) for US equities and native UTC `4h`
       (`CONTINUOUS_24X7`) for Crypto (`HK`/`CN` `4h` is honestly skipped as unsupported
       due to lunch breaks and covered via `1h`).
     - `1h`: hydrated for any symbol missing a committed `1h` snapshot (or all symbols
       when `--force` is passed).
     - ALL Parquet writes go strictly through `LocalMarketStore.commit_bars(...)`
       (ADR-06 single-writer invariant).
  2. Verified Tier 0 SEC EDGAR XBRL Company Facts (`data.sec.gov`) routed through
     `backend/data_gateway/openbb_providers.py` (compliant `User-Agent`, `<= 4 req/s`):
     - Preserves original `first_filed_date` (later 10-K/10-Q comparative columns never
       overwrite original disclosure dates).
     - Performs clean YTD quarterly differencing (`YTD_DIFF_Q2`, `YTD_DIFF_Q3`, `FY_MINUS_9M`)
       and GAAP `gross_profit = revenue - cost_of_revenue` identity derivation when needed.
     - Persists multi-year 4D PIT facts into SQLite `sec_xbrl_facts_pit` AND upserts the
       latest audited PIT summary into `fundamentals_snapshots` (`source="sec_edgar_pit"`)
       consumed directly by `GET /api/v2/research/{symbol}`.

Zero fabricated data: if any single upstream ticker fails, the failure is recorded
honestly and hydration continues cleanly for the remaining universe.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # pylint: disable=wrong-import-position
from data_gateway.openbb_providers import (  # pylint: disable=wrong-import-position
    DEFAULT_LOCAL_RESEARCH_SEC_UA,
    extract_sec_pit_facts,
    fetch_sec_companyfacts_raw,
    summarize_sec_pit_snapshot,
)
from data_gateway.providers import (  # pylint: disable=wrong-import-position
    BarFetchResult,
    fetch_yfinance_raw_batch,
    resample_60m_to_rth_4h,
)
from data_gateway.symbols import (  # pylint: disable=wrong-import-position
    resolve_bar_instrument_meta,
    resolve_symbol_identity,
)
from models.market import FundamentalSnapshotRecord  # pylint: disable=wrong-import-position
from services.v2_workbench_service import INSTRUMENT_METADATA  # pylint: disable=wrong-import-position
from storage.local_market_store import (  # pylint: disable=wrong-import-position
    local_market_store,
    normalize_snapshot_interval,
)

DEFAULT_US_SYMBOLS: Tuple[str, ...] = (
    "NVDA",
    "SPY",
    "QQQ",
    "SMH",
    "VOO",
    "AAPL",
    "MSFT",
    "AVGO",
    "TSM",
    "AMD",
    "ASML",
    "MU",
    "AMAT",
    "LRCX",
    "KLAC",
    "AMZN",
    "GOOGL",
    "META",
    "VRT",
    "CEG",
    "RKLB",
)
DEFAULT_NON_US_SYMBOLS: Tuple[str, ...] = (
    "0700.HK",
    "600519.SH",
    "BTC-USDT",
)
DEFAULT_UNIVERSE: Tuple[str, ...] = DEFAULT_US_SYMBOLS + DEFAULT_NON_US_SYMBOLS

DEFAULT_SEC_SYMBOLS: Tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "AVGO",
    "AMD",
    "AMZN",
    "GOOGL",
    "META",
)

SUPPORTED_INTERVALS: Tuple[str, ...] = ("1d", "4h", "1h")

_SEC_XBRL_FACTS_PIT_DDL = """
CREATE TABLE IF NOT EXISTS sec_xbrl_facts_pit (
    fact_id TEXT PRIMARY KEY,
    cik TEXT NOT NULL,
    instrument_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    metric_key TEXT NOT NULL,
    taxonomy TEXT NOT NULL,
    xbrl_tag TEXT NOT NULL,
    period_start TEXT,
    period_end TEXT NOT NULL,
    period_kind TEXT NOT NULL CHECK (period_kind IN ('ANNUAL_FY','Q_STANDALONE','YTD_6M','YTD_9M','INSTANT')),
    val REAL NOT NULL,
    unit TEXT NOT NULL,
    form TEXT NOT NULL,
    accn TEXT NOT NULL,
    filing_date TEXT NOT NULL,
    first_filed_date TEXT NOT NULL,
    available_at_utc TEXT NOT NULL,
    vintage_seq INTEGER NOT NULL DEFAULT 1 CHECK (vintage_seq >= 1),
    is_restatement INTEGER NOT NULL DEFAULT 0 CHECK (is_restatement IN (0,1)),
    supersedes_accn TEXT,
    derivation TEXT NOT NULL DEFAULT 'RAW' CHECK (derivation IN ('RAW','YTD_DIFF_Q2','YTD_DIFF_Q3','FY_MINUS_9M','IDENTITY_DERIVED')),
    pit_verified INTEGER NOT NULL DEFAULT 1 CHECK (pit_verified = 1)
)
"""

_SEC_XBRL_FACTS_PIT_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_sec_pit_query
ON sec_xbrl_facts_pit (instrument_id, metric_key, period_kind, available_at_utc)
"""

_SEC_XBRL_FACTS_PIT_SYM_INDEX_DDL = """
CREATE INDEX IF NOT EXISTS idx_sec_pit_symbol_end
ON sec_xbrl_facts_pit (symbol, metric_key, period_end, first_filed_date)
"""

_SEC_UPSERT_SQL = text(
    """
    INSERT INTO sec_xbrl_facts_pit (
        fact_id, cik, instrument_id, symbol, metric_key, taxonomy, xbrl_tag,
        period_start, period_end, period_kind, val, unit, form, accn,
        filing_date, first_filed_date, available_at_utc, vintage_seq,
        is_restatement, supersedes_accn, derivation, pit_verified
    ) VALUES (
        :fact_id, :cik, :instrument_id, :symbol, :metric_key, :taxonomy, :xbrl_tag,
        :period_start, :period_end, :period_kind, :val, :unit, :form, :accn,
        :filing_date, :first_filed_date, :available_at_utc, :vintage_seq,
        :is_restatement, :supersedes_accn, :derivation, :pit_verified
    )
    ON CONFLICT(fact_id) DO UPDATE SET
        val = excluded.val,
        form = excluded.form,
        accn = excluded.accn,
        filing_date = excluded.filing_date,
        first_filed_date = MIN(sec_xbrl_facts_pit.first_filed_date, excluded.first_filed_date),
        available_at_utc = excluded.available_at_utc,
        is_restatement = excluded.is_restatement,
        supersedes_accn = excluded.supersedes_accn,
        derivation = excluded.derivation,
        pit_verified = excluded.pit_verified
    """
)


def _log(msg: str, *, json_mode: bool) -> None:
    stream = sys.stderr if json_mode else sys.stdout
    print(msg, file=stream, flush=True)


def _parse_csv_tokens(raw_values: Optional[Sequence[str]]) -> List[str]:
    tokens: List[str] = []
    for item in raw_values or ():
        for part in str(item).split(","):
            cleaned = part.strip()
            if cleaned:
                tokens.append(cleaned)
    return tokens


def _normalize_symbol_list(raw_symbols: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    ordered: List[str] = []
    for raw in raw_symbols:
        canon = resolve_symbol_identity(raw)["canonical"]
        if canon not in seen:
            seen.add(canon)
            ordered.append(canon)
    return ordered


def _normalize_interval_list(raw_intervals: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    ordered: List[str] = []
    for raw in raw_intervals:
        norm = normalize_snapshot_interval(raw)
        if norm not in SUPPORTED_INTERVALS:
            raise ValueError(
                f"Unsupported hydration interval {raw!r}; choose from {', '.join(SUPPORTED_INTERVALS)}"
            )
        if norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return ordered


def _ensure_sec_pit_tables() -> None:
    database.ensure_market_tables()
    with database.engine.begin() as conn:
        conn.execute(text(_SEC_XBRL_FACTS_PIT_DDL))
        conn.execute(text(_SEC_XBRL_FACTS_PIT_INDEX_DDL))
        conn.execute(text(_SEC_XBRL_FACTS_PIT_SYM_INDEX_DDL))


def _hydrate_market_symbol(
    symbol: str,
    intervals: Sequence[str],
    *,
    daily: BarFetchResult | str | None,
    hourly: BarFetchResult | str | None,
    skipped_1h: Optional[Dict[str, Any]],
    now_utc: datetime,
    json_mode: bool,
) -> Dict[str, Any]:
    ident = resolve_symbol_identity(symbol)
    meta = resolve_bar_instrument_meta(symbol)
    canon = meta["canonical"]
    mkt_code = meta["market_code"]
    fetched_iso = now_utc.isoformat().replace("+00:00", "Z")

    sym_report: Dict[str, Any] = {
        "symbol": canon,
        "market": mkt_code,
        "instrument_id": meta["instrument_id"],
        "intervals": {},
    }

    # 1. Daily (1d)
    if "1d" in intervals:
        try:
            existing_1d = local_market_store.lookup_manifest(
                canon, interval="1d", adjustment="raw", source_id="yfinance"
            )
            if not isinstance(daily, BarFetchResult):
                raise RuntimeError(daily or "Missing daily download")
            commit_1d = local_market_store.commit_bars(
                symbol=canon,
                raw_bars=daily.bars,
                interval="1d",
                source_id="yfinance",
                adjustment="raw",
                fetched_at_utc=fetched_iso,
                quality="EOD",
                mode="merge",
            )
            adm = commit_1d.get("admission") or {}
            sym_report["intervals"]["1d"] = {
                "status": "OK",
                "resumed_existing": existing_1d is not None,
                "row_count": int(commit_1d.get("row_count") or 0),
                "dataset_version": commit_1d.get("dataset_version"),
                "bar_start_utc": commit_1d.get("bar_start_utc"),
                "bar_end_utc": commit_1d.get("bar_end_utc"),
                "allow_formal_signals": bool(commit_1d.get("allow_formal_signals")),
                "admission_status": adm.get("status"),
            }
            _log(
                f"  [1d] {canon:10s} ({mkt_code:6s}) rows={commit_1d['row_count']:4d} "
                f"formal={commit_1d['allow_formal_signals']} adm={adm.get('status')}",
                json_mode=json_mode,
            )
        except Exception as exc:
            sym_report["intervals"]["1d"] = {"status": "FAILED", "error": str(exc)}
            _log(f"  [1d] {canon:10s} FAILED: {exc}", json_mode=json_mode)

    # 2. Share one successful 60m download between 4h and 1h.
    want_4h = "4h" in intervals
    want_1h = "1h" in intervals
    supports_4h = mkt_code in ("US", "CRYPTO")

    need_1h_commit = want_1h and skipped_1h is None
    need_4h_commit = want_4h and supports_4h

    if want_4h and not supports_4h:
        sym_report["intervals"]["4h"] = {
            "status": "SKIPPED_UNSUPPORTED_MARKET",
            "reason": f"{mkt_code} lunch-break market does not form aligned 4h buckets; use 1h",
        }
        _log(
            f"  [4h] {canon:10s} ({mkt_code:6s}) SKIPPED_UNSUPPORTED_MARKET (use 1h)",
            json_mode=json_mode,
        )

    if skipped_1h is not None:
        sym_report["intervals"]["1h"] = {
            "status": "SKIPPED_EXISTING",
            "row_count": int(skipped_1h.get("row_count") or 0),
            "source_id": skipped_1h.get("source_id"),
            "dataset_version": skipped_1h.get("dataset_version"),
        }
        _log(
            f"  [1h] {canon:10s} ({mkt_code:6s}) SKIPPED_EXISTING "
            f"(rows={skipped_1h['row_count']}, src={skipped_1h['source_id']})",
            json_mode=json_mode,
        )

    if need_4h_commit or need_1h_commit:
        if not isinstance(hourly, BarFetchResult):
            fetch_60m_err = hourly or "Missing hourly download"
            if need_4h_commit:
                sym_report["intervals"]["4h"] = {"status": "FAILED", "error": fetch_60m_err}
                _log(f"  [4h] {canon:10s} FAILED (60m fetch): {fetch_60m_err}", json_mode=json_mode)
            if need_1h_commit:
                sym_report["intervals"]["1h"] = {"status": "FAILED", "error": fetch_60m_err}
                _log(f"  [1h] {canon:10s} FAILED (60m fetch): {fetch_60m_err}", json_mode=json_mode)
        else:
            bars_60m = hourly.bars
            if need_4h_commit:
                try:
                    bars_4h, agg_meta = resample_60m_to_rth_4h(bars_60m, ident, now_utc=now_utc)
                    quality_4h = "REALTIME" if mkt_code == "CRYPTO" else "DELAYED"
                    commit_4h = local_market_store.commit_bars(
                        symbol=canon,
                        raw_bars=bars_4h,
                        interval="4h",
                        source_id="yfinance",
                        adjustment="raw",
                        fetched_at_utc=fetched_iso,
                        quality=quality_4h,
                        mode="merge",
                    )
                    adm_4h = commit_4h.get("admission") or {}
                    sym_report["intervals"]["4h"] = {
                        "status": "OK",
                        "row_count": int(commit_4h.get("row_count") or 0),
                        "dataset_version": commit_4h.get("dataset_version"),
                        "bar_start_utc": commit_4h.get("bar_start_utc"),
                        "bar_end_utc": commit_4h.get("bar_end_utc"),
                        "allow_formal_signals": bool(commit_4h.get("allow_formal_signals")),
                        "admission_status": adm_4h.get("status"),
                        "session_type_counts": agg_meta.get("session_type_counts") or {},
                    }
                    _log(
                        f"  [4h] {canon:10s} ({mkt_code:6s}) rows={commit_4h['row_count']:4d} "
                        f"formal={commit_4h['allow_formal_signals']} adm={adm_4h.get('status')} "
                        f"buckets={agg_meta.get('session_type_counts')}",
                        json_mode=json_mode,
                    )
                except Exception as exc:
                    sym_report["intervals"]["4h"] = {"status": "FAILED", "error": str(exc)}
                    _log(f"  [4h] {canon:10s} FAILED: {exc}", json_mode=json_mode)

            if need_1h_commit:
                try:
                    quality_1h = "REALTIME" if mkt_code == "CRYPTO" else "DELAYED"
                    commit_1h = local_market_store.commit_bars(
                        symbol=canon,
                        raw_bars=bars_60m,
                        interval="1h",
                        source_id="yfinance",
                        adjustment="raw",
                        fetched_at_utc=fetched_iso,
                        quality=quality_1h,
                        mode="merge",
                    )
                    adm_1h = commit_1h.get("admission") or {}
                    sym_report["intervals"]["1h"] = {
                        "status": "OK",
                        "row_count": int(commit_1h.get("row_count") or 0),
                        "dataset_version": commit_1h.get("dataset_version"),
                        "bar_start_utc": commit_1h.get("bar_start_utc"),
                        "bar_end_utc": commit_1h.get("bar_end_utc"),
                        "allow_formal_signals": bool(commit_1h.get("allow_formal_signals")),
                        "admission_status": adm_1h.get("status"),
                    }
                    _log(
                        f"  [1h] {canon:10s} ({mkt_code:6s}) rows={commit_1h['row_count']:4d} "
                        f"formal={commit_1h['allow_formal_signals']} adm={adm_1h.get('status')}",
                        json_mode=json_mode,
                    )
                except Exception as exc:
                    sym_report["intervals"]["1h"] = {"status": "FAILED", "error": str(exc)}
                    _log(f"  [1h] {canon:10s} FAILED: {exc}", json_mode=json_mode)

    return sym_report


def _hydrate_sec_symbol(
    symbol: str,
    *,
    user_agent: str,
    min_year: int,
    json_mode: bool,
) -> Dict[str, Any]:
    meta = resolve_bar_instrument_meta(symbol)
    canon = meta["canonical"]
    inst_id = meta["instrument_id"]

    try:
        cik, payload = fetch_sec_companyfacts_raw(
            canon,
            user_agent=user_agent,
            timeout=25.0,
            min_interval_sec=0.28,
        )
        facts = extract_sec_pit_facts(
            payload,
            symbol=canon,
            instrument_id=inst_id,
            cik=cik,
            min_year=min_year,
        )
        if not facts:
            raise RuntimeError(f"SEC EDGAR returned zero valid PIT facts for {canon}")

        db = database.SessionLocal()
        try:
            existing_row = (
                db.query(FundamentalSnapshotRecord)
                .filter(FundamentalSnapshotRecord.symbol == canon)
                .first()
            )
            curated = INSTRUMENT_METADATA.get(canon) or {}
            existing_sector = (existing_row.sector if existing_row else None) or curated.get("sector")
            existing_industry = existing_row.industry if existing_row else None

            summary = summarize_sec_pit_snapshot(
                facts,
                symbol=canon,
                entity_name=str(payload.get("entityName") or "").strip() or curated.get("name") or canon,
                existing_sector=existing_sector,
                existing_industry=existing_industry,
            )

            # 1. Upsert all multi-year 4D PIT facts into `sec_xbrl_facts_pit`
            for fact in facts:
                db.execute(_SEC_UPSERT_SQL, fact)

            # 2. Upsert latest audited PIT snapshot into `fundamentals_snapshots` (read by v2_research.py)
            now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            model_columns = {col.name for col in FundamentalSnapshotRecord.__table__.columns}
            row_payload = {
                k: v for k, v in summary.items() if k in model_columns
            }
            row_payload["fetched_at"] = now_naive
            row_payload["updated_at"] = now_naive

            if existing_row is None:
                db.add(FundamentalSnapshotRecord(**row_payload))
            else:
                for col_name, col_val in row_payload.items():
                    if col_name != "symbol":
                        setattr(existing_row, col_name, col_val)

            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        ytd_diff_count = sum(
            1 for f in facts if f["derivation"] in ("YTD_DIFF_Q2", "YTD_DIFF_Q3", "FY_MINUS_9M")
        )
        restatement_count = sum(1 for f in facts if int(f["is_restatement"]) == 1)
        annual_count = sum(1 for f in facts if f["period_kind"] == "ANNUAL_FY")
        quarter_count = sum(1 for f in facts if f["period_kind"] == "Q_STANDALONE")

        rec = {
            "symbol": canon,
            "cik": cik,
            "status": "OK",
            "facts_count": len(facts),
            "annual_facts": annual_count,
            "quarterly_facts": quarter_count,
            "ytd_differenced_facts": ytd_diff_count,
            "restatement_vintages": restatement_count,
            "latest_fy_end": summary.get("latest_fy_end"),
            "latest_first_filed_date": summary.get("latest_first_filed_date"),
            "total_revenue": summary.get("total_revenue"),
            "gross_margin": summary.get("gross_margin"),
            "operating_margin": summary.get("operating_margin"),
            "free_cash_flow": summary.get("free_cash_flow"),
            "source": "sec_edgar_pit",
        }
        _log(
            f"  [SEC] {canon:6s} (CIK{cik}) facts={len(facts):4d} "
            f"(FY={annual_count}, Q={quarter_count}, ytd_diff={ytd_diff_count}, restate={restatement_count}) "
            f"latest_fy={summary.get('latest_fy_end')} first_filed={summary.get('latest_first_filed_date')}",
            json_mode=json_mode,
        )
        return rec
    except Exception as exc:
        _log(f"  [SEC] {canon:6s} FAILED: {exc}", json_mode=json_mode)
        return {"symbol": canon, "status": "FAILED", "error": str(exc)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Hydrate QuantPilot AI 2.0 local Parquet lake and SEC EDGAR PIT SQLite cache.",
    )
    parser.add_argument(
        "--symbols",
        action="append",
        help="Comma-separated symbol list (defaults to core 24-symbol multi-market universe).",
    )
    parser.add_argument(
        "--intervals",
        action="append",
        help="Comma-separated intervals from {1d,4h,1h} (default: 1d,4h,1h).",
    )
    parser.add_argument(
        "--skip-sec",
        action="store_true",
        help="Skip SEC EDGAR XBRL PIT fundamentals hydration.",
    )
    parser.add_argument(
        "--sec-symbols",
        action="append",
        help="Comma-separated US tickers for SEC EDGAR PIT hydration (default: 8 core US tech/semi names).",
    )
    parser.add_argument(
        "--period-1d",
        default="5y",
        help="yfinance lookback period for 1d bars (default: 5y).",
    )
    parser.add_argument(
        "--period-60m",
        default="1y",
        help="yfinance lookback period for 60m/4h bars (default: 1y).",
    )
    parser.add_argument(
        "--min-year",
        type=int,
        default=2019,
        help="Minimum fiscal period_end year to retain in sec_xbrl_facts_pit (default: 2019).",
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_LOCAL_RESEARCH_SEC_UA,
        help="Compliant SEC EDGAR User-Agent header.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-hydrating existing 1h snapshots instead of skipping them.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit structured JSON summary to stdout.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(args.json_output)

    raw_syms = _parse_csv_tokens(args.symbols)
    symbols = _normalize_symbol_list(raw_syms if raw_syms else DEFAULT_UNIVERSE)

    raw_ivs = _parse_csv_tokens(args.intervals)
    intervals = _normalize_interval_list(raw_ivs if raw_ivs else SUPPORTED_INTERVALS)

    raw_sec_syms = _parse_csv_tokens(args.sec_symbols)
    if args.skip_sec:
        sec_symbols: List[str] = []
    elif raw_sec_syms:
        sec_symbols = _normalize_symbol_list(raw_sec_syms)
    elif raw_syms:
        sym_set = set(symbols)
        sec_symbols = [s for s in DEFAULT_SEC_SYMBOLS if s in sym_set]
    else:
        sec_symbols = list(DEFAULT_SEC_SYMBOLS)

    started_at = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    _log(
        f"QuantPilot AI 2.0 Lake Hydrator starting: symbols={len(symbols)}, "
        f"intervals={intervals}, sec_symbols={len(sec_symbols)}",
        json_mode=json_mode,
    )

    database.ensure_market_tables()
    if sec_symbols:
        _ensure_sec_pit_tables()

    skipped_1h = {}
    hourly_symbols = []
    for sym in symbols:
        if "1h" in intervals and not args.force:
            existing = local_market_store.lookup_manifest(sym, interval="1h", adjustment="raw")
            if existing is not None:
                skipped_1h[sym] = existing
        need_4h = "4h" in intervals and resolve_bar_instrument_meta(sym)["market_code"] in ("US", "CRYPTO")
        if need_4h or ("1h" in intervals and sym not in skipped_1h):
            hourly_symbols.append(sym)
    daily = fetch_yfinance_raw_batch(
        symbols if "1d" in intervals else [], period=args.period_1d, interval="1d", now_utc=now_utc,
    )
    hourly = fetch_yfinance_raw_batch(
        hourly_symbols, period=args.period_60m, interval="60m", now_utc=now_utc,
    )
    market_results: List[Dict[str, Any]] = []
    for sym in symbols:
        market_results.append(
            _hydrate_market_symbol(
                sym,
                intervals,
                daily=daily.pop(sym, None),
                hourly=hourly.pop(sym, None),
                skipped_1h=skipped_1h.get(sym),
                now_utc=now_utc,
                json_mode=json_mode,
            )
        )

    sec_results: List[Dict[str, Any]] = []
    if sec_symbols:
        _log("Hydrating SEC EDGAR PIT fundamentals (<= 4 req/s)...", json_mode=json_mode)
        for sec_sym in sec_symbols:
            sec_results.append(
                _hydrate_sec_symbol(
                    sec_sym,
                    user_agent=args.user_agent,
                    min_year=int(args.min_year),
                    json_mode=json_mode,
                )
            )

    inventory = local_market_store.get_storage_inventory()

    sec_pit_table_rows = 0
    sec_snapshot_rows = 0
    db = database.SessionLocal()
    try:
        sec_snapshot_rows = (
            db.query(FundamentalSnapshotRecord)
            .filter(FundamentalSnapshotRecord.source.like("sec_edgar%"))
            .count()
        )
        try:
            row = db.execute(text("SELECT COUNT(*) FROM sec_xbrl_facts_pit")).fetchone()
            sec_pit_table_rows = int(row[0]) if row and row[0] is not None else 0
        except Exception:
            sec_pit_table_rows = 0
    finally:
        db.close()

    elapsed_sec = round(time.monotonic() - started_at, 2)
    payload: Dict[str, Any] = {
        "hydrated_at_utc": now_utc.isoformat().replace("+00:00", "Z"),
        "elapsed_seconds": elapsed_sec,
        "requested_symbols": symbols,
        "requested_intervals": intervals,
        "requested_sec_symbols": sec_symbols,
        "market_results": market_results,
        "sec_results": sec_results,
        "sec_pit_summary": {
            "fundamentals_snapshots_sec_pit_count": sec_snapshot_rows,
            "sec_xbrl_facts_pit_row_count": sec_pit_table_rows,
        },
        "storage_inventory": {
            "root": inventory.get("root"),
            "total_file_count": inventory.get("total_file_count"),
            "total_bytes": inventory.get("total_bytes"),
            "total_rows": inventory.get("total_rows"),
            "total_symbols": inventory.get("total_symbols"),
            "missing_day_gap_count": inventory.get("missing_day_gap_count"),
            "groups": [
                {
                    "market": g["market"],
                    "timeframe": g["timeframe"],
                    "symbol_count": g["symbol_count"],
                    "row_count": g["row_count"],
                    "file_count": g["file_count"],
                    "date_min": g["date_min"],
                    "date_max": g["date_max"],
                    "missing_day_gap_count": g["missing_day_gap_count"],
                    "missing_days_total": g["missing_days_total"],
                }
                for g in inventory.get("groups", [])
            ],
        },
    }

    if json_mode:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        _log(
            f"\nHydration finished in {elapsed_sec}s | "
            f"Parquet total_symbols={inventory['total_symbols']}, total_rows={inventory['total_rows']}, "
            f"SEC fundamentals_snapshots={sec_snapshot_rows}, sec_xbrl_facts_pit={sec_pit_table_rows}",
            json_mode=False,
        )
        for g in inventory.get("groups", []):
            _log(
                f"  INV {g['market']:6s} {g['timeframe']:3s} | syms={g['symbol_count']:2d} "
                f"rows={g['row_count']:6d} gaps={g['missing_day_gap_count']:2d} "
                f"range={g['date_min']}..{g['date_max']}",
                json_mode=False,
            )

    failed = any(
        item["status"] == "FAILED"
        for report in market_results for item in report["intervals"].values()
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
