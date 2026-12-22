#!/usr/bin/env python3
"""QuantPilot AI 2.1 — Local Parquet Market Lake & SEC EDGAR PIT Hydrator.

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
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import runpy
import sys
from tempfile import NamedTemporaryFile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# The package initializers open the default database and create user directories.
# Load only the two pure normalizers until a real run is requested.
_symbols = runpy.run_path(str(BACKEND_DIR / "data_gateway" / "symbols.py"))
resolve_symbol_identity = _symbols["resolve_symbol_identity"]
resolve_bar_instrument_meta = _symbols["resolve_bar_instrument_meta"]
normalize_snapshot_interval = runpy.run_path(str(BACKEND_DIR / "quant_core" / "markets.py"))["to_contract_interval"]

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

# US domestic 10-K / 10-Q filers only. Fund and ADR coverage is prices only.
EXPANDED_SEC_SYMBOLS = (
    "NVDA", "AAPL", "MSFT", "AVGO", "AMD", "AMZN", "GOOGL", "META", "TSLA", "NFLX",
    "MU", "AMAT", "LRCX", "KLAC", "QCOM", "INTC", "TXN", "ORCL", "CRM", "ADBE",
    "JPM", "BAC", "WFC", "GS", "MS", "V", "MA", "AXP", "BLK", "C",
    "LLY", "JNJ", "UNH", "MRK", "ABBV", "PFE", "TMO", "ABT", "ISRG", "AMGN",
    "CAT", "DE", "BA", "HON", "XOM", "CVX", "WMT", "COST", "HD", "PG",
)
EXPANDED_US_ETFS = (
    "SPY", "QQQ", "VOO", "IVV", "VTI", "IWM", "DIA", "SMH", "XLK", "XLF",
    "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLC", "XLRE", "XLB", "TLT",
)
EXPANDED_US_SYMBOLS = EXPANDED_SEC_SYMBOLS + EXPANDED_US_ETFS + (
    "TSM", "ASML", "VRT", "CEG", "RKLB", "CSCO", "IBM", "NOW", "PLTR", "PANW",
    "GE", "RTX", "LMT", "UNP", "UPS", "COP", "SLB", "NEE", "SO", "DUK",
    "KO", "PEP", "MCD", "SBUX", "NKE", "DIS", "CMCSA", "T", "VZ", "TMUS",
)
EXPANDED_HK_SYMBOLS = (
    "0700.HK", "9988.HK", "3690.HK", "0941.HK", "0005.HK", "1299.HK", "2318.HK", "1810.HK", "0388.HK", "0883.HK",
    "1398.HK", "0939.HK", "3988.HK", "9618.HK", "9888.HK", "9999.HK", "1211.HK", "2800.HK", "3033.HK", "0016.HK",
)
EXPANDED_CN_SYMBOLS = (
    "600519.SH", "300750.SZ", "601318.SH", "600036.SH", "000858.SZ", "002594.SZ", "601899.SH", "600900.SH",
    "000333.SZ", "601012.SH", "600276.SH", "601398.SH", "600030.SH", "601166.SH", "002415.SZ", "300059.SZ",
    "688981.SH", "603259.SH", "510300.SH", "510500.SH",
)
EXPANDED_CRYPTO_SYMBOLS = ("BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT")
EXPANDED_UNIVERSE = EXPANDED_US_SYMBOLS + EXPANDED_HK_SYMBOLS + EXPANDED_CN_SYMBOLS + EXPANDED_CRYPTO_SYMBOLS
BATCH_SIZE = 10
SEC_INTERVAL = "sec_pit"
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

_SEC_UPSERT_SQL = """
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
    import database
    from sqlalchemy import text

    with database.engine.begin() as conn:
        conn.execute(text(_SEC_XBRL_FACTS_PIT_DDL))
        conn.execute(text(_SEC_XBRL_FACTS_PIT_INDEX_DDL))
        conn.execute(text(_SEC_XBRL_FACTS_PIT_SYM_INDEX_DDL))


def _commit_interval(store, symbol, interval, downloaded, now_utc):
    from data_gateway.providers import BarFetchResult, resample_60m_to_rth_4h

    if not isinstance(downloaded, BarFetchResult):
        raise RuntimeError(downloaded or "Missing batch result")
    meta = resolve_bar_instrument_meta(symbol)
    bars = downloaded.bars
    extra = {}
    if interval == "4h":
        bars, agg = resample_60m_to_rth_4h(bars, resolve_symbol_identity(symbol), now_utc=now_utc)
        extra["session_type_counts"] = agg.get("session_type_counts") or {}
    if not bars:
        raise ValueError("No closed bars")
    if interval == "1d":
        extra["resumed_existing"] = store.lookup_manifest(
            symbol, interval=interval, adjustment="raw", source_id="yfinance",
        ) is not None
    quality = "REALTIME" if meta["market_code"] == "CRYPTO" else "DELAYED"
    committed = store.commit_bars(
        symbol=symbol, raw_bars=bars, interval=interval, source_id="yfinance", adjustment="raw",
        fetched_at_utc=_iso(now_utc), quality="EOD" if interval == "1d" else quality, mode="merge",
    )
    if int(committed.get("row_count") or 0) <= 0:
        raise ValueError("No rows committed")
    return {
        "status": "OK", "row_count": committed["row_count"],
        "dataset_version": committed.get("dataset_version"),
        "bar_start_utc": committed.get("bar_start_utc"), "bar_end_utc": committed.get("bar_end_utc"),
        "allow_formal_signals": bool(committed.get("allow_formal_signals")),
        "admission_status": (committed.get("admission") or {}).get("status"),
        **extra,
    }


def _hydrate_sec_symbol(
    symbol: str,
    *,
    user_agent: str,
    min_year: int,
    rate_limit_sec: float,
    json_mode: bool,
) -> Dict[str, Any]:
    import database
    from sqlalchemy import text
    from data_gateway.openbb_providers import (
        extract_sec_pit_facts, fetch_sec_companyfacts_raw, summarize_sec_pit_snapshot,
    )
    from models.market import FundamentalSnapshotRecord
    from services.v2_workbench_service import INSTRUMENT_METADATA

    meta = resolve_bar_instrument_meta(symbol)
    canon = meta["canonical"]
    inst_id = meta["instrument_id"]

    try:
        cik, payload = fetch_sec_companyfacts_raw(
            canon,
            user_agent=user_agent,
            timeout=25.0,
            min_interval_sec=rate_limit_sec,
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
            db.execute(text(_SEC_UPSERT_SQL), facts)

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
        return {"symbol": canon, **_failure(exc)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="更新本地行情和 SEC 财报，按证券和周期记录进度。", allow_abbrev=False,
    )
    parser.add_argument("--profile", choices=("compact", "expanded"), default="compact")
    parser.add_argument("--dry-run", action="store_true", help="只读计划和断点，不联网、不写入。")
    parser.add_argument("--checkpoint-file", type=Path, help="记录每项进度，重用同一路径可续传。")
    parser.add_argument("--summary-file", type=Path, help="原子保存本次汇总，默认与断点文件同目录。")
    parser.add_argument("--rate-limit-sec", type=float, default=0.3, help="批次间隔秒数，SEC 至少间隔 0.25 秒。")
    parser.add_argument("--strict", action="store_true", help="有失败项时返回非零状态。")
    parser.add_argument(
        "--symbols",
        action="append",
        help="指定行情代码，用逗号分隔，覆盖所选清单。",
    )
    parser.add_argument(
        "--intervals",
        action="append",
        help="指定周期，用逗号分隔，默认 1d,4h,1h。",
    )
    parser.add_argument(
        "--skip-sec",
        action="store_true",
        help="跳过 SEC 财报。",
    )
    parser.add_argument(
        "--sec-symbols",
        action="append",
        help="指定 SEC 财报代码，用逗号分隔，覆盖所选清单。",
    )
    parser.add_argument(
        "--period-1d",
        default="5y",
        help="日线回看范围，默认 5y。",
    )
    parser.add_argument(
        "--period-60m",
        default="1y",
        help="小时线和四小时线回看范围，默认 1y。",
    )
    parser.add_argument(
        "--min-year",
        type=int,
        default=2019,
        help="财报起始年份，默认 2019。",
    )
    parser.add_argument(
        "--user-agent",
        default=os.environ.get("SEC_EDGAR_USER_AGENT", ""),
        help="SEC 请求标识，请填写名称和联系邮箱。",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略断点和已有小时线，重新获取所选数据。",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="在标准输出显示 JSON 汇总。",
    )
    return parser


def _iso(stamp: datetime) -> str:
    return stamp.isoformat().replace("+00:00", "Z")


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
                                suffix=".tmp", delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _failure(exc):
    from data_gateway.faults import sanitize_failure_detail

    return {"status": "FAILED", "error": sanitize_failure_detail(exc) or type(exc).__name__}


class Checkpoint:
    """One latest state per canonical pair. Failed refreshes invalidate older successes."""

    def __init__(self, args):
        self.path = args.checkpoint_file
        self.lookback = {"1d": args.period_1d, "1h": args.period_60m, "4h": args.period_60m,
                         SEC_INTERVAL: args.min_year}
        self.pairs = {}
        if self.path and self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("pairs"), dict)
                    or any(not isinstance(v, dict) or v.get("status") not in ("OK", "FAILED")
                           or type(v.get("failure_count")) is not int or v["failure_count"] < 0
                           for v in data["pairs"].values())):
                raise ValueError("断点结构无效，请核对文件或指定新路径。")
            self.pairs = data["pairs"]

    def summary(self):
        counts = Counter(item["status"] for item in self.pairs.values())
        return {"path": str(self.path) if self.path else None, "completed": counts["OK"], "failed": counts["FAILED"]}

    def completed(self, symbol, interval):
        prev = self.pairs.get(f"{symbol}|{interval}", {})
        return prev.get("status") == "OK" and prev.get("lookback") == self.lookback[interval]

    def record(self, symbol, interval, result):
        if result["status"] not in ("OK", "FAILED"):
            return
        key = f"{symbol}|{interval}"
        prev = self.pairs.get(key, {})
        stamp = _iso(datetime.now(timezone.utc))
        item = {
            "symbol": symbol, "interval": interval, "status": result["status"],
            "lookback": self.lookback[interval], "failure_count": prev.get("failure_count", 0),
            "last_failure_at_utc": prev.get("last_failure_at_utc"), "last_error": prev.get("last_error"),
        }
        if item["status"] == "OK":
            item["completed_at_utc"] = stamp
        else:
            item["failure_count"] += 1
            item.update(last_failure_at_utc=stamp, last_error=result["error"])
            result.update(failure_count=item["failure_count"], failed_at_utc=stamp)
        if self.path:
            pairs = {**self.pairs, key: item}
            _atomic_json(self.path, {"version": 1, "updated_at_utc": stamp, "pairs": pairs})
            self.pairs = pairs


def _plan(args, checkpoint):
    expanded = args.profile == "expanded"
    universe = EXPANDED_UNIVERSE if expanded else DEFAULT_UNIVERSE
    targets = EXPANDED_SEC_SYMBOLS if expanded else DEFAULT_SEC_SYMBOLS
    symbols = _normalize_symbol_list(_parse_csv_tokens(args.symbols) or universe)
    intervals = _normalize_interval_list(_parse_csv_tokens(args.intervals) or SUPPORTED_INTERVALS)
    sec_symbols = []
    if not args.skip_sec:
        sec_symbols = _normalize_symbol_list(_parse_csv_tokens(args.sec_symbols)) or [s for s in targets if s in symbols]

    def initial(symbol, interval):
        if not args.force and checkpoint.completed(symbol, interval):
            return {"status": "SKIPPED_CHECKPOINT"}
        return {"status": "PLANNED"}

    market_results = []
    for symbol in symbols:
        meta = resolve_bar_instrument_meta(symbol)
        market = meta["market_code"]
        pairs = {iv: initial(symbol, iv) for iv in intervals}
        if "4h" in pairs and market in ("HK", "CN"):
            pairs["4h"] = {"status": "SKIPPED_UNSUPPORTED_MARKET", "reason": "午休市场请使用小时线"}
        market_results.append({"symbol": symbol, "market": market, "instrument_id": meta["instrument_id"],
                               "intervals": pairs})
    sec_results = [{"symbol": sym, **initial(sym, SEC_INTERVAL)} for sym in sec_symbols]
    return {
        "profile": args.profile, "dry_run": args.dry_run, "force": args.force,
        "requested_symbols": symbols, "requested_intervals": intervals, "requested_sec_symbols": sec_symbols,
        "market_counts": dict(Counter(r["market"] for r in market_results)),
        "checkpoint": checkpoint.summary(),
        "market_results": market_results, "sec_results": sec_results,
    }


def _run_market(args, payload, checkpoint, now_utc):
    from data_gateway.providers import fetch_yfinance_raw_batch
    from storage.local_market_store import local_market_store

    tasks = {r["symbol"]: r["intervals"] for r in payload["market_results"]}
    first_batch = True
    for source_interval, period, outputs in (("1d", args.period_1d, ("1d",)),
                                              ("60m", args.period_60m, ("4h", "1h"))):
        pending = {}
        for sym, pairs in tasks.items():
            needed = [iv for iv in outputs if pairs.get(iv, {}).get("status") == "PLANNED"]
            # A previous failed refresh or changed lookback must not be hidden by an older manifest.
            if "1h" in needed and not args.force and f"{sym}|1h" not in checkpoint.pairs:
                try:
                    existing = local_market_store.lookup_manifest(sym, interval="1h", adjustment="raw")
                except Exception as exc:
                    pairs["1h"] = _failure(exc)
                    checkpoint.record(sym, "1h", pairs["1h"])
                    needed.remove("1h")
                else:
                    if existing is not None:
                        pairs["1h"] = {"status": "SKIPPED_EXISTING", "row_count": existing.get("row_count"),
                                       "source_id": existing.get("source_id"),
                                       "dataset_version": existing.get("dataset_version")}
                        needed.remove("1h")
            if needed:
                pending[sym] = needed

        symbols = list(pending)
        for offset in range(0, len(symbols), BATCH_SIZE):
            batch = symbols[offset:offset + BATCH_SIZE]
            if not first_batch:
                time.sleep(args.rate_limit_sec)
            first_batch = False
            try:
                fetched = fetch_yfinance_raw_batch(batch, period=period, interval=source_interval, now_utc=now_utc)
            except Exception as exc:
                fetched = dict.fromkeys(batch, f"{type(exc).__name__}: {exc}")
            for sym in batch:
                for iv in pending[sym]:
                    try:
                        result = _commit_interval(local_market_store, sym, iv, fetched.get(sym), now_utc)
                    except Exception as exc:
                        result = _failure(exc)
                    tasks[sym][iv] = result
                    checkpoint.record(sym, iv, result)
                    _log(f"  [{iv}] {sym} {result['status']} {result.get('error', result.get('row_count'))}",
                         json_mode=args.json_output)


def _run_sec(args, payload, checkpoint):
    pending = [r for r in payload["sec_results"] if r["status"] == "PLANNED"]
    if not pending:
        return
    try:
        _ensure_sec_pit_tables()
    except Exception as exc:
        for result in pending:
            result.update(_failure(exc))
            checkpoint.record(result["symbol"], SEC_INTERVAL, result)
        return
    for result in pending:
        sym = result["symbol"]
        try:
            result.update(_hydrate_sec_symbol(
                sym, user_agent=args.user_agent, min_year=args.min_year,
                rate_limit_sec=max(0.25, args.rate_limit_sec), json_mode=args.json_output,
            ))
        except Exception as exc:
            result.update(_failure(exc))
        checkpoint.record(sym, SEC_INTERVAL, result)


def _inventory(payload):
    import database
    from sqlalchemy import inspect, text
    from models.market import FundamentalSnapshotRecord
    from storage.local_market_store import local_market_store

    inventory = local_market_store.get_storage_inventory()
    payload["storage_inventory"] = {k: inventory.get(k) for k in (
        "root", "total_file_count", "total_bytes", "total_rows", "total_symbols", "missing_day_gap_count",
    )}
    payload["storage_inventory"]["groups"] = [
        {k: group.get(k) for k in ("market", "timeframe", "symbol_count", "row_count", "file_count",
                                   "date_min", "date_max", "missing_day_gap_count", "missing_days_total")}
        for group in inventory.get("groups", [])
    ]
    with database.SessionLocal() as db:
        snapshots = db.query(FundamentalSnapshotRecord).filter(
            FundamentalSnapshotRecord.source.like("sec_edgar%")
        ).count()
        rows = (db.scalar(text("SELECT COUNT(*) FROM sec_xbrl_facts_pit"))
                if inspect(db.connection()).has_table("sec_xbrl_facts_pit") else 0)
        payload["sec_pit_summary"] = {
            "fundamentals_snapshots_sec_pit_count": snapshots,
            "sec_xbrl_facts_pit_row_count": rows,
        }


def _report(args, payload):
    market = [item for report in payload["market_results"] for item in report["intervals"].values()]
    sec = payload["sec_results"]
    counts = Counter(r["status"] for r in market + sec)
    payload["status_counts"] = dict(counts)
    payload["failure_count"] = counts["FAILED"] + len(payload.get("errors", []))
    failed = bool(payload["failure_count"])
    payload["status"] = "DRY_RUN" if args.dry_run else ("FAILED" if failed else "OK")
    if not args.dry_run and args.summary_file:
        try:
            _atomic_json(args.summary_file, payload)
        except (OSError, ValueError, TypeError) as exc:
            payload.setdefault("errors", []).append(f"无法保存汇总文件，{exc}")
            payload["failure_count"] += 1
            payload["status"] = "FAILED"
            failed = True
    if args.json_output:
        print(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False))
    else:
        print(f"{payload['status']} profile={args.profile} symbols={len(payload['requested_symbols'])} "
              f"intervals={','.join(payload['requested_intervals'])} sec_symbols={len(sec)}")
        if args.dry_run:
            print(" ".join(f"{k}={v}" for k, v in payload["market_counts"].items()))
            print("行情", ", ".join(payload["requested_symbols"]))
            print("SEC", ", ".join(payload["requested_sec_symbols"]))
            cp = payload["checkpoint"]
            print(f"断点 {cp['path'] or '未启用'} 已完成={cp['completed']} 失败={cp['failed']} 强制刷新={args.force}")
        else:
            inventory = payload.get("storage_inventory", {})
            print(f"耗时 {payload['elapsed_seconds']}s 行情总行数={inventory.get('total_rows')} "
                  f"财报事实总行数={payload.get('sec_pit_summary', {}).get('sec_xbrl_facts_pit_row_count')}")
        print(" ".join(f"{k}={v}" for k, v in counts.items()))
        for result in sec:
            if result["status"] == "FAILED":
                print(f"SEC {result['symbol']} {result['error']}", file=sys.stderr)
        for error in payload.get("errors", []):
            print(error, file=sys.stderr)
    return int(args.strict and failed)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not math.isfinite(args.rate_limit_sec) or args.rate_limit_sec < 0:
        parser.error("--rate-limit-sec 必须是非负有限数")
    for path in (args.checkpoint_file, args.summary_file):
        if path and (path.is_dir() or path.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".parquet", ".env"}
                     or path.name.lower().startswith(".env")):
            parser.error("请为断点和汇总指定独立的 JSON 文件")
    if args.checkpoint_file and not args.summary_file:
        args.summary_file = args.checkpoint_file.with_suffix(".summary.json")
    if args.summary_file and args.checkpoint_file and args.summary_file.resolve() == args.checkpoint_file.resolve():
        parser.error("断点与汇总文件必须使用不同路径")
    try:
        checkpoint = Checkpoint(args)
        payload = _plan(args, checkpoint)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if "@" not in args.user_agent and any(r["status"] == "PLANNED" for r in payload["sec_results"]):
        print("提示：SEC User-Agent 缺少联系邮箱。正式请求前请用 --user-agent 提供名称和联系邮箱。", file=sys.stderr)
    if args.dry_run:
        return _report(args, payload)

    started = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    payload["hydrated_at_utc"] = _iso(now_utc)
    try:
        import database
        database.ensure_market_tables()
        _run_market(args, payload, checkpoint, now_utc)
        _run_sec(args, payload, checkpoint)
        _inventory(payload)
    except Exception as exc:
        payload["errors"] = [f"{type(exc).__name__}: {exc}"]
    payload["checkpoint"] = checkpoint.summary()
    payload["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return _report(args, payload)


if __name__ == "__main__":
    raise SystemExit(main())
