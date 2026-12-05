"""Local analytical market history store: partitioned float64 Parquet + SQLite WAL manifest + DuckDB pushdown.

Implements Manual v1.1 §5.1–5.2 (D03, E03, F04, F08, F10, F11, A07, A12, A41, EC08, EC13, HZ-04, HZ-05):
  - Keeps ``backend/storage/parquet_lake.py`` (float32 R2 ML panel) 100% untouched (HZ-04).
  - Enforces ``pyarrow.float64()`` on all OHLCV columns (HZ-05) and full 18-field ``BarIdentity`` columns.
  - Preserves provider raw-volume and unit provenance alongside normalized volume.
  - Dynamically resolves ``<user_data_dir>/market_parquet`` and ``database.SessionLocal()`` per call so
    in-process & subprocess ``QUANTPILOT_USER_DATA_DIR`` (CJK, spaces, >200-char paths) work seamlessly.
  - Single-writer lock + atomic ``.tmp`` write + ``os.fsync`` + ``os.replace`` + SQLite manifest commit,
    with startup/lazy orphan ``.tmp`` cleanup (A41) and immutable ``dataset_version`` snapshots on revisions (EC13).
  - Direct parameterized DuckDB ``read_parquet(?)`` column & date/timestamp pushdown (0 ``io.BytesIO`` loads).
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from data_gateway.symbols import resolve_bar_instrument_meta
from models.market_manifest import ParquetSnapshotManifest

logger = logging.getLogger(__name__)


class BarIdentityMismatchError(ValueError):
    """Raised when merging, importing, or querying across incompatible (source_id, adjustment, quote_currency)."""


class InvalidDatasetSchemaError(ValueError):
    """Raised when an imported CSV/Parquet dataset fails schema, timezone, timestamp, or OHLCV validation."""

    def __init__(self, message: str, errors: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.errors: List[str] = list(errors or [message])


class InvalidSnapshotQueryError(ValueError):
    """Raised when snapshot/export query parameters (interval, adjustment, start, end) are malformed."""


def _append_row_rejection(
    rejections: List[Dict[str, Any]],
    *,
    row_number: int,
    code: str,
    detail: str,
) -> None:
    rejections.append(
        {
            "row_number": row_number,
            "code": code,
            "detail": detail,
        }
    )


def public_snapshot_source_allowed(
    source_id: Optional[str],
    *,
    market: Optional[str],
    capability_kind: str = "bars",
    environment: str = "production",
) -> bool:
    """Return True only when a stored provider label is cleared for public production use."""
    raw_source = str(source_id or "").strip()
    if not raw_source or raw_source.upper() == "USER_IMPORTED":
        return False

    from data_gateway.access_policy import AccessOperation
    from data_gateway.source_guard import stored_source_allowed

    return bool(
        stored_source_allowed(
            raw_source,
            market=market,
            capability_kind=capability_kind,
            operation=AccessOperation.PUBLIC_DISPLAY.value,
            environment=environment,
        )
        and stored_source_allowed(
            raw_source,
            market=market,
            capability_kind=capability_kind,
            operation=AccessOperation.PRODUCTION_NETWORK.value,
            environment=environment,
        )
    )


CANONICAL_18_BAR_IDENTITY_COLUMNS: Tuple[str, ...] = (
    "instrument_id",
    "market",
    "symbol",
    "venue",
    "quote_currency",
    "asset_type",
    "interval",
    "source_id",
    "adjustment",
    "exchange_timezone",
    "session_date",
    "bar_start_utc",
    "bar_end_utc",
    "available_at_utc",
    "fetched_at_utc",
    "closed",
    "quality",
    "dataset_version",
)

BAR_PARQUET_ARROW_SCHEMA = pa.schema(
    [
        pa.field("date", pa.string(), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),
        pa.field("raw_volume", pa.float64(), nullable=True),
        pa.field("volume_unit", pa.string(), nullable=True),
        pa.field("volume_unit_raw", pa.string(), nullable=True),
        pa.field("volume_multiplier", pa.float64(), nullable=True),
        pa.field("volume_semantics", pa.string(), nullable=True),
        pa.field("adj_close", pa.float64(), nullable=True),
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("market", pa.string(), nullable=False),
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("venue", pa.string(), nullable=False),
        pa.field("quote_currency", pa.string(), nullable=False),
        pa.field("asset_type", pa.string(), nullable=False),
        pa.field("interval", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("adjustment", pa.string(), nullable=False),
        pa.field("exchange_timezone", pa.string(), nullable=False),
        pa.field("session_date", pa.string(), nullable=False),
        pa.field("bar_start_utc", pa.string(), nullable=False),
        pa.field("bar_end_utc", pa.string(), nullable=False),
        pa.field("available_at_utc", pa.string(), nullable=False),
        pa.field("fetched_at_utc", pa.string(), nullable=False),
        pa.field("closed", pa.bool_(), nullable=False),
        pa.field("quality", pa.string(), nullable=False),
        pa.field("dataset_version", pa.string(), nullable=False),
    ]
)

ALL_PARQUET_COLUMN_NAMES: Tuple[str, ...] = tuple(BAR_PARQUET_ARROW_SCHEMA.names)
_ALLOWED_COLUMN_SET = frozenset(ALL_PARQUET_COLUMN_NAMES)
_VOLUME_PROVENANCE_COLUMN_NAMES: Tuple[str, ...] = (
    "raw_volume",
    "volume_unit",
    "volume_unit_raw",
    "volume_multiplier",
    "volume_semantics",
)
_BAR_TIME_CONTRACT_KEYS: Tuple[str, ...] = (
    "bar_start_utc",
    "bar_end_utc",
    "available_at_utc",
)

_SNAPSHOT_INTERVAL_MAP: Dict[str, str] = {
    "1d": "1d",
    "1D": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1W": "1wk",
    "1WK": "1wk",
    "1mo": "1mo",
    "1m": "1mo",
    "1M": "1mo",
    "1MO": "1mo",
    "1h": "1h",
    "1H": "1h",
    "60m": "1h",
    "60M": "1h",
    "4h": "4h",
    "4H": "4h",
    "240m": "4h",
    "240M": "4h",
}

_ALLOWED_ADJUSTMENTS: Dict[str, str] = {
    "raw": "raw",
    "unadjusted": "unadjusted",
    "qfq": "qfq",
    "hfq": "hfq",
    "adjusted": "adjusted",
}

_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_STRICT_ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})?\Z"
)
_YEAR_PART_RE = re.compile(r"year=(\d{4})\.parquet\Z")


def _safe_partition_token(value: str, max_len: int = 80) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", str(value or "").strip())
    cleaned = cleaned.strip("._") or "default"
    return cleaned[:max_len]


def normalize_snapshot_interval(interval: Optional[str]) -> str:
    if interval is None:
        return "1d"
    if not isinstance(interval, str):
        raise InvalidSnapshotQueryError(f"Unsupported interval {interval!r}")
    raw = interval.strip()
    if not raw:
        raise InvalidSnapshotQueryError("Interval cannot be empty")
    mapped = _SNAPSHOT_INTERVAL_MAP.get(raw) or _SNAPSHOT_INTERVAL_MAP.get(raw.lower())
    if not mapped:
        raise InvalidSnapshotQueryError(
            f"Unsupported interval {interval!r}; supported: 1d, 1h, 60m, 4h, 240m, 1wk, 1mo"
        )
    return mapped


def normalize_adjustment_mode(adjustment: Optional[str]) -> str:
    if adjustment is None or (isinstance(adjustment, str) and not adjustment.strip()):
        return "raw"
    if not isinstance(adjustment, str):
        raise InvalidSnapshotQueryError(f"Unsupported adjustment {adjustment!r}")
    key = adjustment.strip().lower()
    mapped = _ALLOWED_ADJUSTMENTS.get(key)
    if not mapped:
        raise InvalidSnapshotQueryError(
            f"Unsupported adjustment {adjustment!r}; supported: {sorted(_ALLOWED_ADJUSTMENTS.keys())}"
        )
    return mapped


def validate_iso_date_or_timestamp(raw: Optional[str], *, param_name: str = "date") -> Optional[str]:
    """Strictly validate date/timestamp filter input and block SQL injection payloads."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InvalidSnapshotQueryError(f"Invalid {param_name}: must be ISO string")
    s = raw.strip()
    if not s:
        return None
    if any(bad in s for bad in ("'", '"', ";", "--", "/*", "*/", "\x00", "\n", "\r")):
        raise InvalidSnapshotQueryError(f"Invalid characters in {param_name}: {raw!r}")
    if _STRICT_ISO_DATE_RE.match(s):
        try:
            date.fromisoformat(s)
        except ValueError as exc:
            raise InvalidSnapshotQueryError(f"Invalid calendar date in {param_name}: {raw!r}") from exc
        return s
    if _STRICT_ISO_TS_RE.match(s):
        norm_ts = s.replace(" ", "T")
        if norm_ts.endswith("Z"):
            norm_ts = norm_ts[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(norm_ts)
        except ValueError as exc:
            raise InvalidSnapshotQueryError(f"Invalid ISO timestamp in {param_name}: {raw!r}") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    raise InvalidSnapshotQueryError(f"Malformed ISO date/timestamp for {param_name}: {raw!r}")


def _to_rfc3339_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_any_bar_timestamp(
    raw_val: Any,
    *,
    tz_obj: ZoneInfo,
    is_intraday: bool,
) -> Tuple[str, datetime, str]:
    """Return (session_date, start_dt_utc, display_date_label) or raise ValueError."""
    if raw_val is None or isinstance(raw_val, bool):
        raise ValueError("Missing timestamp")
    if isinstance(raw_val, (int, float)):
        if not math.isfinite(float(raw_val)) or float(raw_val) <= 0:
            raise ValueError(f"Invalid numeric timestamp: {raw_val!r}")
        val_f = float(raw_val)
        ts_sec = int(val_f // 1000) if val_f > 1e11 else int(val_f)
        start_utc = datetime.fromtimestamp(ts_sec, tz=timezone.utc)
        loc_dt = start_utc.astimezone(tz_obj)
        session_d = loc_dt.strftime("%Y-%m-%d")
        disp = loc_dt.strftime("%Y-%m-%d %H:%M") if is_intraday else session_d
        return session_d, start_utc, disp

    s = str(raw_val).strip()
    if not s:
        raise ValueError("Blank timestamp")

    if _STRICT_ISO_DATE_RE.match(s):
        d_obj = date.fromisoformat(s)
        if tz_obj.key == "UTC":
            loc_open = datetime(d_obj.year, d_obj.month, d_obj.day, 0, 0, 0, tzinfo=timezone.utc)
        else:
            loc_open = datetime(d_obj.year, d_obj.month, d_obj.day, 9, 30, 0, tzinfo=tz_obj)
        start_utc = loc_open.astimezone(timezone.utc)
        disp = loc_open.strftime("%Y-%m-%d %H:%M") if is_intraday else s
        return s, start_utc, disp

    norm = s.replace(" ", "T")
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    dt_parsed = datetime.fromisoformat(norm)
    if dt_parsed.tzinfo is None:
        dt_loc = dt_parsed.replace(tzinfo=tz_obj)
    else:
        dt_loc = dt_parsed.astimezone(tz_obj)
    start_utc = dt_loc.astimezone(timezone.utc)
    session_d = dt_loc.strftime("%Y-%m-%d")
    disp = dt_loc.strftime("%Y-%m-%d %H:%M") if is_intraday else session_d
    return session_d, start_utc, disp


def _parse_explicit_utc_timestamp(raw_val: Any) -> Optional[datetime]:
    """Parse a timezone-aware explicit timestamp; never infer a missing timezone."""
    if isinstance(raw_val, datetime):
        parsed = raw_val
    elif isinstance(raw_val, str) and raw_val.strip():
        text = raw_val.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _explicit_time_contract(
    bar: Mapping[str, Any],
) -> Tuple[Optional[Tuple[datetime, datetime, datetime]], bool]:
    """Return (complete strict contract, any field present)."""
    presence = [
        key in bar and bar.get(key) not in (None, "")
        for key in _BAR_TIME_CONTRACT_KEYS
    ]
    if not any(presence):
        return None, False
    if not all(presence):
        return None, True
    start = _parse_explicit_utc_timestamp(bar.get("bar_start_utc"))
    end = _parse_explicit_utc_timestamp(bar.get("bar_end_utc"))
    available = _parse_explicit_utc_timestamp(bar.get("available_at_utc"))
    if start is None or end is None or available is None:
        return None, True
    if end <= start or available < end:
        return None, True
    return (start, end, available), True


def _max_iso_utc(*values: Any) -> Optional[str]:
    parsed = [
        value
        for value in (
            _parse_explicit_utc_timestamp(raw)
            for raw in values
        )
        if value is not None
    ]
    return _to_rfc3339_utc(max(parsed)) if parsed else None


def _compute_daily_end_utc(session_date_str: str, market_code: str, tz_obj: ZoneInfo) -> datetime:
    d_obj = date.fromisoformat(session_date_str)
    if market_code == "CRYPTO" or tz_obj.key == "UTC":
        return datetime(d_obj.year, d_obj.month, d_obj.day, 0, 0, 0, tzinfo=timezone.utc) + timedelta(days=1)
    try:
        from services.market_calendar import session_close_utc

        close_dt = session_close_utc(market_code, d_obj)
        if close_dt is not None:
            return close_dt.astimezone(timezone.utc)
    except Exception:
        pass
    close_hour = 15 if market_code == "CN" else 16
    loc_close = datetime(d_obj.year, d_obj.month, d_obj.day, close_hour, 0, 0, tzinfo=tz_obj)
    return loc_close.astimezone(timezone.utc)


def validate_bar_identity_consistency(
    bars: Sequence[Mapping[str, Any]],
    *,
    expected_source_id: Optional[str] = None,
    expected_adjustment: Optional[str] = None,
    expected_quote_currency: Optional[str] = None,
    allow_source_override_to_user_imported: bool = False,
) -> None:
    """Enforce anti-concatenation rule across (source_id, adjustment, quote_currency) (A12)."""
    seen_sources = set()
    seen_adjustments = set()
    seen_currencies = set()

    for b in bars:
        src = b.get("source_id")
        if src is not None and str(src).strip():
            seen_sources.add(str(src).strip())
        adj = b.get("adjustment")
        if adj is not None and str(adj).strip():
            seen_adjustments.add(str(adj).strip().lower())
        ccy = b.get("quote_currency")
        if ccy is not None and str(ccy).strip():
            seen_currencies.add(str(ccy).strip().upper())

    if len(seen_sources) > 1:
        raise BarIdentityMismatchError(
            f"BAR_IDENTITY_MISMATCH: cannot mix multiple source_id values {sorted(seen_sources)}"
        )
    if len(seen_adjustments) > 1:
        raise BarIdentityMismatchError(
            f"BAR_IDENTITY_MISMATCH: cannot mix multiple adjustment values {sorted(seen_adjustments)}"
        )
    if len(seen_currencies) > 1:
        raise BarIdentityMismatchError(
            f"BAR_IDENTITY_MISMATCH: cannot mix multiple quote_currency values {sorted(seen_currencies)}"
        )

    if expected_source_id and seen_sources:
        only_src = next(iter(seen_sources))
        if only_src != expected_source_id and not (
            allow_source_override_to_user_imported and expected_source_id == "USER_IMPORTED"
        ):
            raise BarIdentityMismatchError(
                f"BAR_IDENTITY_MISMATCH: row source_id={only_src!r} != expected {expected_source_id!r}"
            )

    if expected_adjustment and seen_adjustments:
        only_adj = next(iter(seen_adjustments))
        exp_adj = expected_adjustment.strip().lower()
        if only_adj != exp_adj:
            raise BarIdentityMismatchError(
                f"BAR_IDENTITY_MISMATCH: row adjustment={only_adj!r} != expected {exp_adj!r}"
            )

    if expected_quote_currency and seen_currencies:
        only_ccy = next(iter(seen_currencies))
        exp_ccy = expected_quote_currency.strip().upper()
        if only_ccy != exp_ccy:
            raise BarIdentityMismatchError(
                f"BAR_IDENTITY_MISMATCH: row quote_currency={only_ccy!r} != expected {exp_ccy!r}"
            )


def concat_validated_bars(
    series_a: Sequence[Mapping[str, Any]],
    series_b: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Safely concatenate two canonical BarIdentity series, rejecting mismatched identities (A12)."""
    combined = [dict(x) for x in series_a] + [dict(x) for x in series_b]
    if not combined:
        return []
    validate_bar_identity_consistency(combined)
    insts = {str(b.get("instrument_id") or "") for b in combined if b.get("instrument_id")}
    ivs = {str(b.get("interval") or "") for b in combined if b.get("interval")}
    if len(insts) > 1 or len(ivs) > 1:
        raise BarIdentityMismatchError("BAR_IDENTITY_MISMATCH: incompatible instrument_id or interval")
    by_key: Dict[str, Dict[str, Any]] = {}
    for b in combined:
        k = str(b.get("bar_start_utc") or b.get("date") or b.get("session_date"))
        by_key[k] = b
    return [by_key[k] for k in sorted(by_key.keys())]


def compute_bars_snapshot_sha256(bars: Sequence[Mapping[str, Any]]) -> str:
    """Compute deterministic content-addressed SHA-256 over canonical OHLCV + BarIdentity rows."""
    hasher = hashlib.sha256()
    for b in bars:
        raw_volume = "" if b.get("raw_volume") is None else str(b.get("raw_volume"))
        volume_multiplier = "" if b.get("volume_multiplier") is None else str(b.get("volume_multiplier"))
        rec = (
            f"{b.get('instrument_id', '')}|{b.get('interval', '')}|"
            f"{b.get('source_id', '')}|{b.get('adjustment', '')}|{b.get('quote_currency', '')}|"
            f"{b.get('session_date', '')}|{b.get('bar_start_utc', '')}|{b.get('bar_end_utc', '')}|"
            f"{b.get('available_at_utc', '')}|"
            f"{float(b['open']):.10f}|{float(b['high']):.10f}|"
            f"{float(b['low']):.10f}|{float(b['close']):.10f}|"
            f"{float(b['volume']):.10f}|{raw_volume}|{b.get('volume_unit') or ''}|"
            f"{b.get('volume_unit_raw') or ''}|{volume_multiplier}|{b.get('volume_semantics') or ''}|"
            f"{1 if b.get('closed', True) else 0}\n"
        )
        hasher.update(rec.encode("utf-8"))
    return hasher.hexdigest()


def cleanup_orphan_parquet_temps(parquet_root: Optional[Path] = None) -> int:
    """Delete uncommitted *.tmp / *.parquet.tmp artifacts left by interrupted writes (A41 / F04)."""
    roots: List[Path] = []
    if parquet_root is not None:
        roots.append(Path(parquet_root))
    else:
        try:
            import config
            from storage import r2_client as r2_mod

            if config.resolve_user_data_dir() is not None:
                roots.append(config.get_local_parquet_dir(ensure_dirs=False))
            else:
                r2_inst = getattr(r2_mod, "r2_client", r2_mod)
                roots.append(Path(r2_inst.local_root) / "market_parquet")
        except Exception:
            return 0

    removed = 0
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for candidate in list(root.rglob("*")):
                name = candidate.name
                if name == ".writer.lock" or not candidate.is_file():
                    continue
                if (
                    name.endswith(".tmp")
                    or ".parquet.tmp" in name
                    or (name.startswith(".") and ".parquet" in name)
                ):
                    try:
                        candidate.unlink()
                        removed += 1
                    except OSError:
                        pass
        except OSError:
            continue
    return removed


class LocalMarketStore:
    """Partitioned float64 Parquet + SQLite WAL manifest + parameterized DuckDB pushdown store."""

    def __init__(self, explicit_root: Optional[Path] = None) -> None:
        self._explicit_root: Optional[Path] = Path(explicit_root) if explicit_root is not None else None
        self._thread_lock = threading.RLock()
        self._cleaned_roots: set[str] = set()

    def resolve_parquet_root(self) -> Path:
        if self._explicit_root is not None:
            root = self._explicit_root
            root.mkdir(parents=True, exist_ok=True)
        else:
            import config
            from storage import r2_client as r2_mod

            if config.resolve_user_data_dir() is not None:
                root = config.get_local_parquet_dir(ensure_dirs=True)
            else:
                r2_inst = getattr(r2_mod, "r2_client", r2_mod)
                root = Path(r2_inst.local_root) / "market_parquet"
                root.mkdir(parents=True, exist_ok=True)

        root_key = str(root.resolve())
        if root_key not in self._cleaned_roots:
            cleanup_orphan_parquet_temps(root)
            self._cleaned_roots.add(root_key)
        return root

    @staticmethod
    def _open_session():
        import database

        database.ensure_market_tables()
        ParquetSnapshotManifest.__table__.create(bind=database.engine, checkfirst=True)
        return database.SessionLocal()

    def _acquire_writer_lock(self, root: Path):
        lock_file = root / ".writer.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_file, "a+", encoding="utf-8")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return fh

    @staticmethod
    def _release_writer_lock(fh: Any) -> None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            fh.close()
        except Exception:
            pass

    @staticmethod
    def _atomic_write_parquet(target_path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        tid = threading.get_ident()
        tmp_path = target_path.parent / f".{target_path.name}.tmp.{pid}.{tid}"

        cols: Dict[str, List[Any]] = {name: [] for name in ALL_PARQUET_COLUMN_NAMES}
        for r in rows:
            cols["date"].append(str(r["date"]))
            cols["open"].append(float(r["open"]))
            cols["high"].append(float(r["high"]))
            cols["low"].append(float(r["low"]))
            cols["close"].append(float(r["close"]))
            cols["volume"].append(float(r["volume"]))
            raw_volume = r.get("raw_volume")
            cols["raw_volume"].append(float(raw_volume) if raw_volume is not None else None)
            cols["volume_unit"].append(str(r["volume_unit"]) if r.get("volume_unit") is not None else None)
            cols["volume_unit_raw"].append(
                str(r["volume_unit_raw"]) if r.get("volume_unit_raw") is not None else None
            )
            volume_multiplier = r.get("volume_multiplier")
            cols["volume_multiplier"].append(
                float(volume_multiplier) if volume_multiplier is not None else None
            )
            cols["volume_semantics"].append(
                str(r["volume_semantics"]) if r.get("volume_semantics") is not None else None
            )
            adj_v = r.get("adj_close")
            cols["adj_close"].append(float(adj_v) if adj_v is not None and math.isfinite(float(adj_v)) else None)
            for id_col in CANONICAL_18_BAR_IDENTITY_COLUMNS:
                if id_col == "closed":
                    cols["closed"].append(bool(r["closed"]))
                else:
                    cols[id_col].append(str(r[id_col]))

        arrays = [
            pa.array(cols[field.name], type=field.type)
            for field in BAR_PARQUET_ARROW_SCHEMA
        ]
        table = pa.Table.from_arrays(arrays, schema=BAR_PARQUET_ARROW_SCHEMA)

        try:
            with open(tmp_path, "wb") as f_out:
                pq.write_table(table, f_out, compression="zstd")
                f_out.flush()
                os.fsync(f_out.fileno())
            meta = pq.read_metadata(tmp_path)
            if meta.num_rows != len(rows):
                raise RuntimeError(f"Parquet verification row mismatch: {meta.num_rows} != {len(rows)}")
            os.replace(tmp_path, target_path)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    def enrich_bars(
        self,
        raw_bars: Sequence[Mapping[str, Any]],
        *,
        symbol: str,
        interval: str = "1d",
        source_id: str = "yahoo_v8",
        adjustment: str = "raw",
        fetched_at_utc: Optional[str] = None,
        quality: str = "EOD",
        dataset_version: str = "pending",
        market_override: Optional[str] = None,
        exchange_timezone_override: Optional[str] = None,
        quote_currency_override: Optional[str] = None,
    ) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
        """Normalize raw OHLCV dicts into sorted, deduplicated 18-field BarIdentity rows (float64)."""
        meta = resolve_bar_instrument_meta(symbol, market_override=market_override)
        norm_iv = normalize_snapshot_interval(interval)
        norm_adj = normalize_adjustment_mode(adjustment)
        is_intraday = norm_iv in ("1h", "4h")
        span_sec = 3600 if norm_iv == "1h" else (14400 if norm_iv == "4h" else 86400)

        tz_name = (exchange_timezone_override or meta["exchange_timezone"]).strip()
        try:
            tz_obj = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise InvalidDatasetSchemaError(f"Invalid IANA exchange_timezone: {tz_name!r}") from exc

        canonical_ccy = meta["quote_currency"].upper()
        req_ccy = (quote_currency_override or canonical_ccy).strip().upper()
        if req_ccy != canonical_ccy:
            raise BarIdentityMismatchError(
                f"BAR_IDENTITY_MISMATCH: quote_currency {req_ccy!r} conflicts with {meta['canonical']} ({canonical_ccy!r})"
            )

        validate_bar_identity_consistency(
            raw_bars,
            expected_source_id=source_id,
            expected_adjustment=norm_adj,
            expected_quote_currency=req_ccy,
            allow_source_override_to_user_imported=(source_id == "USER_IMPORTED"),
        )

        now_utc = datetime.now(timezone.utc)
        eff_fetched = fetched_at_utc or _to_rfc3339_utc(now_utc)
        mkt_code = meta["market_code"]
        inst_id = meta["instrument_id"]
        canon_sym = meta["canonical"]
        venue = meta["venue"]
        asset_type = meta["asset_type"]

        by_key: Dict[str, Dict[str, Any]] = {}
        rejections: List[Dict[str, Any]] = []
        source_row_count = len(raw_bars)
        future_tolerance = timedelta(minutes=5)
        for row_number, b in enumerate(raw_bars, start=1):
            if not isinstance(b, Mapping):
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="ROW_NOT_OBJECT",
                    detail=f"expected mapping, received {type(b).__name__}",
                )
                continue
            explicit_contract, has_any_contract = _explicit_time_contract(b)
            if has_any_contract and explicit_contract is None:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INCOMPLETE_TIME_CONTRACT",
                    detail="bar_start_utc, bar_end_utc and available_at_utc must be supplied together",
                )
                continue
            if is_intraday and norm_iv == "4h" and explicit_contract is None:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="MISSING_4H_TIME_CONTRACT",
                    detail="4h bars require explicit start, end and availability timestamps",
                )
                continue
            raw_ts = (
                b.get("bar_start_utc")
                if (is_intraday and explicit_contract is not None)
                else (
                    b.get("time")
                    if (is_intraday and b.get("time") is not None)
                    else (
                        b.get("bar_start_utc")
                        or b.get("timestamp")
                        or b.get("datetime")
                        or b.get("date")
                        or b.get("session_date")
                    )
                )
            )
            try:
                session_d, start_utc, disp_date = _parse_any_bar_timestamp(
                    raw_ts, tz_obj=tz_obj, is_intraday=is_intraday
                )
            except Exception as exc:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INVALID_TIMESTAMP",
                    detail=f"{raw_ts!r}: {exc}",
                )
                continue

            try:
                o = float(b["open"])
                h = float(b["high"])
                l = float(b["low"])
                c = float(b["close"])
                v_raw = b.get("volume", 0.0)
                v = 0.0 if v_raw is None else float(v_raw)
            except (KeyError, TypeError, ValueError) as exc:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INVALID_OHLCV_NUMBER",
                    detail=str(exc),
                )
                continue

            if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="NON_FINITE_OHLC",
                    detail=f"open={o}, high={h}, low={l}, close={c}",
                )
                continue
            if o <= 0.0 or h <= 0.0 or l <= 0.0 or c <= 0.0 or h < l:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INVALID_PRICE_RANGE",
                    detail=f"open={o}, high={h}, low={l}, close={c}",
                )
                continue
            if not math.isfinite(v) or v < 0.0:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INVALID_VOLUME",
                    detail=f"volume={v}",
                )
                continue
            if h < max(o, c) or l > min(o, c):
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="INVALID_CANDLE_BOUNDS",
                    detail=f"open={o}, high={h}, low={l}, close={c}",
                )
                continue
            raw_volume_val: Optional[float] = None
            if b.get("raw_volume") is not None:
                try:
                    raw_volume_val = float(b["raw_volume"])
                except (TypeError, ValueError, OverflowError) as exc:
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_RAW_VOLUME",
                        detail=str(exc),
                    )
                    continue
                if not math.isfinite(raw_volume_val) or raw_volume_val < 0.0:
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_RAW_VOLUME",
                        detail=f"raw_volume={raw_volume_val}",
                    )
                    continue
            volume_multiplier_val: Optional[float] = None
            if b.get("volume_multiplier") is not None:
                try:
                    volume_multiplier_val = float(b["volume_multiplier"])
                except (TypeError, ValueError, OverflowError) as exc:
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_VOLUME_MULTIPLIER",
                        detail=str(exc),
                    )
                    continue
                if not math.isfinite(volume_multiplier_val) or volume_multiplier_val <= 0.0:
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_VOLUME_MULTIPLIER",
                        detail=f"volume_multiplier={volume_multiplier_val}",
                    )
                    continue
            adj_raw = b.get("adj_close")
            adj_val: Optional[float] = None
            if adj_raw is not None:
                try:
                    af = float(adj_raw)
                    if math.isfinite(af) and af > 0.0:
                        adj_val = af
                    else:
                        _append_row_rejection(
                            rejections,
                            row_number=row_number,
                            code="INVALID_ADJ_CLOSE",
                            detail=f"adj_close={adj_raw!r}",
                        )
                        continue
                except (TypeError, ValueError):
                    adj_val = None
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_ADJ_CLOSE",
                        detail=f"adj_close={adj_raw!r}",
                    )
                    continue

            if explicit_contract is not None:
                contract_start, contract_end, contract_available = explicit_contract
                try:
                    time_dt = b.get("time")
                    if time_dt is not None and not isinstance(time_dt, bool):
                        time_value = float(time_dt)
                        time_seconds = int(time_value // 1000) if time_value > 1e11 else int(time_value)
                        if datetime.fromtimestamp(time_seconds, tz=timezone.utc) != contract_start:
                            continue
                except (TypeError, ValueError, OverflowError, OSError) as exc:
                    _append_row_rejection(
                        rejections,
                        row_number=row_number,
                        code="INVALID_TIME_CONTRACT",
                        detail=str(exc),
                    )
                    continue
                start_utc = contract_start
            else:
                contract_end = None
                contract_available = None

            if start_utc > now_utc + future_tolerance:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="FUTURE_BAR",
                    detail=f"bar starts at {start_utc.isoformat()} after current time {now_utc.isoformat()}",
                )
                continue

            if is_intraday and explicit_contract is not None:
                end_utc = contract_end
            elif is_intraday:
                end_utc = start_utc + timedelta(seconds=span_sec)
                if mkt_code != "CRYPTO":
                    sess_close = _compute_daily_end_utc(session_d, mkt_code, tz_obj)
                    if start_utc < sess_close < end_utc:
                        end_utc = sess_close
            else:
                end_utc = _compute_daily_end_utc(session_d, mkt_code, tz_obj)

            bar_start_s = _to_rfc3339_utc(start_utc)
            bar_end_s = _to_rfc3339_utc(end_utc)
            avail_s = (
                _to_rfc3339_utc(contract_available)
                if contract_available is not None
                else bar_end_s
            )
            row_fetched_s = str(b.get("fetched_at_utc") or eff_fetched)

            if "closed" in b and b["closed"] is not None:
                closed_flag = bool(b["closed"])
            elif "is_closed" in b and b["is_closed"] is not None:
                closed_flag = bool(b["is_closed"])
            else:
                closed_flag = bool(now_utc >= end_utc)

            dedupe_key = bar_start_s if is_intraday else session_d
            if dedupe_key in by_key:
                _append_row_rejection(
                    rejections,
                    row_number=row_number,
                    code="DUPLICATE_TIMESTAMP",
                    detail=f"duplicate timestamp {bar_start_s if is_intraday else session_d}",
                )
                continue
            by_key[dedupe_key] = {
                "date": disp_date,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
                "raw_volume": raw_volume_val,
                "volume_unit": str(b.get("volume_unit")) if b.get("volume_unit") not in (None, "") else None,
                "volume_unit_raw": (
                    str(b.get("volume_unit_raw")) if b.get("volume_unit_raw") not in (None, "") else None
                ),
                "volume_multiplier": volume_multiplier_val,
                "volume_semantics": (
                    str(b.get("volume_semantics")) if b.get("volume_semantics") not in (None, "") else None
                ),
                "adj_close": adj_val,
                "instrument_id": inst_id,
                "market": mkt_code,
                "symbol": canon_sym,
                "venue": venue,
                "quote_currency": req_ccy,
                "asset_type": asset_type,
                "interval": norm_iv,
                "source_id": source_id,
                "adjustment": norm_adj,
                "exchange_timezone": tz_name,
                "session_date": session_d,
                "bar_start_utc": bar_start_s,
                "bar_end_utc": bar_end_s,
                "available_at_utc": avail_s,
                "fetched_at_utc": row_fetched_s,
                "closed": closed_flag,
                "quality": str(b.get("quality") or quality),
                "dataset_version": dataset_version,
            }

        enriched = [by_key[k] for k in sorted(by_key.keys())]
        meta_out = {
            **meta,
            "exchange_timezone": tz_name,
            "quote_currency": req_ccy,
            "interval": norm_iv,
            "adjustment": norm_adj,
            "source_id": source_id,
            "validation_status": (
                "REJECTED"
                if not enriched and rejections
                else ("PARTIAL" if rejections else "OK")
            ),
            "source_row_count": source_row_count,
            "accepted_row_count": len(enriched),
            "rejected_row_count": len(rejections),
            "rejections": rejections[:50],
        }
        return meta_out, enriched

    def _load_manifest_all_rows(
        self,
        root: Path,
        manifest: ParquetSnapshotManifest,
    ) -> List[Dict[str, Any]]:
        target_files: List[Path] = []
        if manifest.immutable_snapshot_relpath:
            imm = root / manifest.immutable_snapshot_relpath
            if imm.is_file():
                target_files = [imm]
        if not target_files:
            rel_list = json.loads(manifest.partition_files_json or "[]")
            target_files = [root / rel for rel in rel_list if (root / rel).is_file()]
        if not target_files:
            return []
        return self._duckdb_select(target_files)

    @staticmethod
    def _duckdb_select(
        files: Sequence[Path],
        *,
        columns: Optional[Sequence[str]] = None,
        start_filter: Optional[str] = None,
        end_filter: Optional[str] = None,
        cutoff_ts: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clean_files = [
            str(Path(p))
            for p in files
            if Path(p).is_file() and not str(Path(p).name).endswith(".tmp") and ".parquet.tmp" not in str(Path(p).name)
        ]
        if not clean_files:
            return []

        if columns:
            bad_cols = [c for c in columns if c not in _ALLOWED_COLUMN_SET]
            if bad_cols:
                raise InvalidSnapshotQueryError(f"Unsupported projection columns: {bad_cols}")
            proj_cols = list(columns)
        else:
            proj_cols = list(ALL_PARQUET_COLUMN_NAMES)

        available_columns: set[str] = set()
        for parquet_file in clean_files:
            available_columns.update(pq.ParquetFile(parquet_file).schema_arrow.names)
        proj_cols = [column for column in proj_cols if column in available_columns]
        if not proj_cols:
            return []

        col_sql = ", ".join(proj_cols)
        clauses: List[str] = ["1=1"]
        params: List[Any] = [clean_files]

        if start_filter:
            if len(start_filter) == 10:
                clauses.append("session_date >= ?")
                params.append(start_filter)
            else:
                clauses.append("bar_start_utc >= ?")
                params.append(start_filter)

        if end_filter:
            if len(end_filter) == 10:
                clauses.append("session_date <= ?")
                params.append(end_filter)
            else:
                clauses.append("bar_end_utc <= ?")
                params.append(end_filter)

        if cutoff_ts:
            clauses.append("available_at_utc <= ?")
            params.append(cutoff_ts)

        sql = (
            f"SELECT {col_sql} FROM read_parquet(?, union_by_name = true) "
            f"WHERE {' AND '.join(clauses)} "
            f"ORDER BY bar_start_utc ASC, session_date ASC"
        )
        con = duckdb.connect(":memory:")
        try:
            cur = con.execute(sql, params)
            col_names = [desc[0] for desc in cur.description]
            raw_rows = cur.fetchall()
            out: List[Dict[str, Any]] = []
            for tup in raw_rows:
                rec = dict(zip(col_names, tup))
                for optional_col in ("adj_close", *_VOLUME_PROVENANCE_COLUMN_NAMES):
                    if rec.get(optional_col) is None:
                        rec.pop(optional_col, None)
                out.append(rec)
            return out
        finally:
            con.close()

    def commit_snapshot(
        self,
        *,
        symbol: str,
        raw_bars: Sequence[Mapping[str, Any]],
        interval: str = "1d",
        source_id: str = "yahoo_v8",
        adjustment: str = "raw",
        fetched_at_utc: Optional[str] = None,
        quality: str = "EOD",
        allow_formal_signals: Optional[bool] = None,
        mode: str = "merge",
        market_override: Optional[str] = None,
        exchange_timezone_override: Optional[str] = None,
        quote_currency_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically persist float64 partitioned Parquet + immutable revision + SQLite WAL manifest."""
        eff_fetched = fetched_at_utc or _to_rfc3339_utc(datetime.now(timezone.utc))
        meta, incoming_rows = self.enrich_bars(
            raw_bars,
            symbol=symbol,
            interval=interval,
            source_id=source_id,
            adjustment=adjustment,
            fetched_at_utc=eff_fetched,
            quality=quality,
            dataset_version="pending",
            market_override=market_override,
            exchange_timezone_override=exchange_timezone_override,
            quote_currency_override=quote_currency_override,
        )
        validation_meta = {
            "validation_status": meta.get("validation_status"),
            "source_row_count": meta.get("source_row_count"),
            "accepted_row_count": meta.get("accepted_row_count"),
            "rejected_row_count": meta.get("rejected_row_count"),
            "rejections": meta.get("rejections") or [],
        }
        if not incoming_rows:
            raise InvalidDatasetSchemaError(
                f"Zero valid OHLCV bars to commit for {symbol}",
                errors=[
                    f"Row {item['row_number']}: {item['code']}: {item['detail']}"
                    for item in validation_meta["rejections"]
                ],
            )

        inst_id = meta["instrument_id"]
        norm_iv = meta["interval"]
        norm_adj = meta["adjustment"]
        mkt_code = meta["market_code"]
        is_intraday = norm_iv in ("1h", "4h")
        formal_ok = (
            False
            if source_id == "USER_IMPORTED"
            else (True if allow_formal_signals is None else bool(allow_formal_signals))
        )

        root = self.resolve_parquet_root()
        with self._thread_lock:
            lock_fh = self._acquire_writer_lock(root)
            db = self._open_session()
            try:
                existing_manifests = (
                    db.query(ParquetSnapshotManifest)
                    .filter(
                        ParquetSnapshotManifest.instrument_id == inst_id,
                        ParquetSnapshotManifest.interval == norm_iv,
                        ParquetSnapshotManifest.source_id == source_id,
                        ParquetSnapshotManifest.adjustment == norm_adj,
                    )
                    .order_by(ParquetSnapshotManifest.id.asc())
                    .all()
                )
                latest_manifest = next((m for m in reversed(existing_manifests) if m.is_latest), None)
                next_ver_num = len(existing_manifests) + 1

                final_rows = list(incoming_rows)
                historical_revision_detected = False

                if latest_manifest is not None and mode == "merge":
                    prev_rows = self._load_manifest_all_rows(root, latest_manifest)
                    if prev_rows:
                        validate_bar_identity_consistency(
                            prev_rows + incoming_rows,
                            expected_source_id=source_id,
                            expected_adjustment=norm_adj,
                            expected_quote_currency=meta["quote_currency"],
                        )
                        key_field = "bar_start_utc" if is_intraday else "session_date"
                        prev_map = {str(r[key_field]): r for r in prev_rows}
                        for inc in incoming_rows:
                            k = str(inc[key_field])
                            old = prev_map.get(k)
                            if old is not None and bool(old.get("closed", True)):
                                max_diff = max(
                                    abs(float(inc["open"]) - float(old["open"])),
                                    abs(float(inc["high"]) - float(old["high"])),
                                    abs(float(inc["low"]) - float(old["low"])),
                                    abs(float(inc["close"]) - float(old["close"])),
                                )
                                if max_diff > 1e-6:
                                    historical_revision_detected = True
                                    break

                        merged_map = dict(prev_map)
                        for inc in incoming_rows:
                            k = str(inc[key_field])
                            old = merged_map.get(k)
                            if old is not None and bool(old.get("closed", True)) and not historical_revision_detected:
                                # Preserve original fetched_at_utc on unchanged closed historical bars
                                inc_copy = dict(inc)
                                inc_copy["fetched_at_utc"] = str(old.get("fetched_at_utc") or eff_fetched)
                                merged_map[k] = inc_copy
                            else:
                                merged_map[k] = dict(inc)
                        final_rows = [merged_map[k] for k in sorted(merged_map.keys())]

                snap_sha = compute_bars_snapshot_sha256(final_rows)

                # Idempotent no-op if latest manifest already matches exact content digest & files exist
                if latest_manifest is not None and latest_manifest.snapshot_sha256 == snap_sha:
                    rel_files = json.loads(latest_manifest.partition_files_json or "[]")
                    if rel_files and all((root / rf).is_file() for rf in rel_files):
                        return {
                            **self._manifest_to_meta_dict(latest_manifest),
                            **validation_meta,
                        }

                dataset_version = f"v{next_ver_num}-{snap_sha[:12]}"
                for r in final_rows:
                    r["dataset_version"] = dataset_version

                safe_inst = _safe_partition_token(inst_id)
                safe_src = _safe_partition_token(source_id)
                safe_adj = _safe_partition_token(norm_adj)
                part_dir_rel = (
                    Path(f"market={_safe_partition_token(mkt_code)}")
                    / f"instrument={safe_inst}"
                    / f"interval={_safe_partition_token(norm_iv)}"
                    / f"source={safe_src}"
                    / f"adjustment={safe_adj}"
                )

                rows_by_year: Dict[str, List[Dict[str, Any]]] = {}
                for r in final_rows:
                    yr = str(r["session_date"])[:4]
                    rows_by_year.setdefault(yr, []).append(r)

                # Determine which year=<yyyy>.parquet files actually changed vs previous latest
                prev_year_hashes: Dict[str, str] = {}
                if latest_manifest is not None and not historical_revision_detected and mode == "merge":
                    for rel_f in json.loads(latest_manifest.partition_files_json or "[]"):
                        m_yr = _YEAR_PART_RE.search(rel_f)
                        full_f = root / rel_f
                        if m_yr and full_f.is_file():
                            yr_key = m_yr.group(1)
                            yr_existing = self._duckdb_select([full_f])
                            if yr_existing:
                                prev_year_hashes[yr_key] = compute_bars_snapshot_sha256(yr_existing)

                partition_relpaths: List[str] = []
                for yr in sorted(rows_by_year.keys()):
                    yr_rows = rows_by_year[yr]
                    rel_path = (part_dir_rel / f"year={yr}.parquet").as_posix()
                    full_path = root / rel_path
                    yr_sha = compute_bars_snapshot_sha256(yr_rows)
                    if prev_year_hashes.get(yr) != yr_sha or not full_path.is_file():
                        self._atomic_write_parquet(full_path, yr_rows)
                    partition_relpaths.append(rel_path)

                if mode == "replace" and latest_manifest is not None:
                    # Remove stale year files outside replaced range from active partition directory
                    new_set = set(partition_relpaths)
                    for old_rel in json.loads(latest_manifest.partition_files_json or "[]"):
                        if old_rel not in new_set:
                            old_p = root / old_rel
                            if old_p.is_file():
                                try:
                                    old_p.unlink()
                                except OSError:
                                    pass

                snapshot_id = f"{safe_inst}__{norm_iv}__{safe_src}__{safe_adj}__{dataset_version}"
                imm_relpath = f"_snapshots/{snapshot_id}.parquet"
                self._atomic_write_parquet(root / imm_relpath, final_rows)

                for m_prev in existing_manifests:
                    if m_prev.is_latest:
                        m_prev.is_latest = False

                manifest_rec = ParquetSnapshotManifest(
                    snapshot_id=snapshot_id,
                    dataset_version=dataset_version,
                    instrument_id=inst_id,
                    market=mkt_code,
                    symbol=meta["canonical"],
                    venue=meta["venue"],
                    asset_type=meta["asset_type"],
                    interval=norm_iv,
                    source_id=source_id,
                    adjustment=norm_adj,
                    quote_currency=meta["quote_currency"],
                    exchange_timezone=meta["exchange_timezone"],
                    snapshot_sha256=snap_sha,
                    row_count=len(final_rows),
                    bar_start_utc=final_rows[0]["bar_start_utc"],
                    bar_end_utc=_max_iso_utc(
                        *(row.get("bar_end_utc") for row in final_rows)
                    ),
                    available_at_utc=_max_iso_utc(
                        *(row.get("available_at_utc") for row in final_rows)
                    ),
                    fetched_at_utc=eff_fetched,
                    quality=quality,
                    allow_formal_signals=formal_ok,
                    is_latest=True,
                    partition_files_json=json.dumps(partition_relpaths),
                    immutable_snapshot_relpath=imm_relpath,
                )
                db.add(manifest_rec)
                db.commit()
                db.refresh(manifest_rec)
                return {
                    **self._manifest_to_meta_dict(manifest_rec),
                    **validation_meta,
                }
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()
                self._release_writer_lock(lock_fh)

    @staticmethod
    def _manifest_to_meta_dict(m: ParquetSnapshotManifest) -> Dict[str, Any]:
        return {
            "snapshot_id": m.snapshot_id,
            "dataset_version": m.dataset_version,
            "instrument_id": m.instrument_id,
            "market": m.market,
            "symbol": m.symbol,
            "venue": m.venue,
            "asset_type": m.asset_type,
            "interval": m.interval,
            "source_id": m.source_id,
            "adjustment": m.adjustment,
            "quote_currency": m.quote_currency,
            "exchange_timezone": m.exchange_timezone,
            "snapshot_sha256": m.snapshot_sha256,
            "row_count": int(m.row_count),
            "bar_start_utc": m.bar_start_utc,
            "bar_end_utc": m.bar_end_utc,
            "available_at_utc": m.available_at_utc,
            "fetched_at_utc": m.fetched_at_utc,
            "quality": m.quality,
            "allow_formal_signals": bool(m.allow_formal_signals),
            "is_latest": bool(m.is_latest),
            "partition_files": json.loads(m.partition_files_json or "[]"),
            "immutable_snapshot_relpath": m.immutable_snapshot_relpath,
        }

    def lookup_manifest(
        self,
        symbol: str,
        *,
        interval: str = "1d",
        adjustment: Optional[str] = "raw",
        source_id: Optional[str] = None,
        dataset_version: Optional[str] = None,
        snapshot_id: Optional[str] = None,
        quote_currency: Optional[str] = None,
        include_user_imported: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Find a committed ParquetSnapshotManifest matching identity & version rules."""
        meta = resolve_bar_instrument_meta(symbol)
        norm_iv = normalize_snapshot_interval(interval)
        norm_adj = normalize_adjustment_mode(adjustment) if adjustment is not None else None

        if quote_currency and quote_currency.strip():
            req_ccy = quote_currency.strip().upper()
            if req_ccy != meta["quote_currency"].upper():
                raise BarIdentityMismatchError(
                    f"BAR_IDENTITY_MISMATCH: requested quote_currency={req_ccy!r} != {meta['quote_currency']!r}"
                )

        if not include_user_imported and source_id and source_id.strip() == "USER_IMPORTED":
            return None
        root = self.resolve_parquet_root()
        db = self._open_session()
        try:
            q = db.query(ParquetSnapshotManifest).filter(
                ParquetSnapshotManifest.instrument_id == meta["instrument_id"],
                ParquetSnapshotManifest.interval == norm_iv,
            )
            if norm_adj is not None:
                q = q.filter(ParquetSnapshotManifest.adjustment == norm_adj)
            if source_id and source_id.strip():
                q = q.filter(ParquetSnapshotManifest.source_id == source_id.strip())
            elif not include_user_imported:
                q = q.filter(ParquetSnapshotManifest.source_id != "USER_IMPORTED")

            if snapshot_id and snapshot_id.strip():
                rec = q.filter(ParquetSnapshotManifest.snapshot_id == snapshot_id.strip()).first()
            elif dataset_version and dataset_version.strip():
                rec = (
                    q.filter(ParquetSnapshotManifest.dataset_version == dataset_version.strip())
                    .order_by(ParquetSnapshotManifest.id.desc())
                    .first()
                )
            else:
                rec = (
                    q.filter(ParquetSnapshotManifest.is_latest.is_(True))
                    .order_by(ParquetSnapshotManifest.id.desc())
                    .first()
                )

            if rec is None:
                return None

            m_dict = self._manifest_to_meta_dict(rec)
            # Verify backing Parquet file(s) actually exist on disk
            has_imm = bool(rec.immutable_snapshot_relpath and (root / rec.immutable_snapshot_relpath).is_file())
            has_parts = bool(m_dict["partition_files"] and all((root / p).is_file() for p in m_dict["partition_files"]))
            if not (has_imm or has_parts):
                return None
            return m_dict
        finally:
            db.close()

    def query_snapshot(
        self,
        symbol: str,
        *,
        interval: str = "1d",
        adjustment: Optional[str] = "raw",
        source_id: Optional[str] = None,
        dataset_version: Optional[str] = None,
        snapshot_id: Optional[str] = None,
        quote_currency: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        cutoff_ts: Optional[str] = None,
        columns: Optional[Sequence[str]] = None,
        include_user_imported: bool = False,
        public_only: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Query committed snapshot via direct parameterized DuckDB column + range pushdown."""
        start_clean = validate_iso_date_or_timestamp(start, param_name="start")
        end_clean = validate_iso_date_or_timestamp(end, param_name="end")
        cutoff_clean = validate_iso_date_or_timestamp(cutoff_ts, param_name="cutoff_ts")

        m_dict = self.lookup_manifest(
            symbol,
            interval=interval,
            adjustment=adjustment,
            source_id=source_id,
            dataset_version=dataset_version,
            snapshot_id=snapshot_id,
            quote_currency=quote_currency,
            include_user_imported=include_user_imported,
        )
        if m_dict is None:
            return None
        if public_only and not public_snapshot_source_allowed(
            m_dict.get("source_id"),
            market=m_dict.get("market"),
            capability_kind="bars",
        ):
            return None

        if start_clean and end_clean and start_clean[:10] > end_clean[:10]:
            bars: List[Dict[str, Any]] = []
        else:
            root = self.resolve_parquet_root()
            use_immutable = bool(
                (not m_dict["is_latest"] or dataset_version or snapshot_id)
                and m_dict.get("immutable_snapshot_relpath")
                and (root / m_dict["immutable_snapshot_relpath"]).is_file()
            )
            if use_immutable:
                target_files = [root / m_dict["immutable_snapshot_relpath"]]
            else:
                start_yr = int(start_clean[:4]) if start_clean else 0
                end_yr = int(end_clean[:4]) if end_clean else 9999
                target_files = []
                for rel_p in m_dict["partition_files"]:
                    m_yr = _YEAR_PART_RE.search(rel_p)
                    if m_yr:
                        yr_int = int(m_yr.group(1))
                        if yr_int < start_yr or yr_int > end_yr:
                            continue
                    p_obj = root / rel_p
                    if p_obj.is_file():
                        target_files.append(p_obj)
                if not target_files and m_dict.get("immutable_snapshot_relpath") and start_yr <= 9999:
                    # Only fall back to immutable if year pruning didn't intentionally exclude all years
                    all_part_years = [
                        int(_YEAR_PART_RE.search(rp).group(1))
                        for rp in m_dict["partition_files"]
                        if _YEAR_PART_RE.search(rp)
                    ]
                    if not all_part_years:
                        imm_p = root / m_dict["immutable_snapshot_relpath"]
                        if imm_p.is_file():
                            target_files = [imm_p]

            bars = self._duckdb_select(
                target_files,
                columns=columns,
                start_filter=start_clean,
                end_filter=end_clean,
                cutoff_ts=cutoff_clean,
            )
            # Ensure frozen dataset_version tag matches queried manifest
            for b in bars:
                if "dataset_version" in b:
                    b["dataset_version"] = m_dict["dataset_version"]

        return {
            "instrument_id": m_dict["instrument_id"],
            "market": m_dict["market"],
            "symbol": m_dict["symbol"],
            "venue": m_dict["venue"],
            "quote_currency": m_dict["quote_currency"],
            "asset_type": m_dict["asset_type"],
            "interval": m_dict["interval"],
            "source_id": m_dict["source_id"],
            "adjustment": m_dict["adjustment"],
            "exchange_timezone": m_dict["exchange_timezone"],
            "dataset_version": m_dict["dataset_version"],
            "snapshot_sha256": m_dict["snapshot_sha256"],
            "row_count": len(bars),
            "bar_start_utc": bars[0]["bar_start_utc"] if bars else None,
            "bar_end_utc": (
                _max_iso_utc(*(bar.get("bar_end_utc") for bar in bars))
                if bars
                else None
            ),
            "available_at_utc": (
                _max_iso_utc(*(bar.get("available_at_utc") for bar in bars))
                if bars
                else m_dict["available_at_utc"]
            ),
            "fetched_at_utc": m_dict["fetched_at_utc"],
            "quality": m_dict["quality"],
            "allow_formal_signals": m_dict["allow_formal_signals"],
            "cache_hit": True,
            "bars": bars,
        }

    def import_dataset_bytes(
        self,
        *,
        symbol: str,
        raw_bytes: bytes,
        fmt: str = "csv",
        market: Optional[str] = None,
        interval: str = "1d",
        adjustment: str = "raw",
        quote_currency: Optional[str] = None,
        exchange_timezone: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Strictly validate and import local CSV/Parquet research data as USER_IMPORTED (F11)."""
        meta = resolve_bar_instrument_meta(symbol, market_override=market)
        try:
            norm_iv = normalize_snapshot_interval(interval)
            norm_adj = normalize_adjustment_mode(adjustment)
        except InvalidSnapshotQueryError as exc:
            raise InvalidDatasetSchemaError(str(exc)) from exc

        tz_name = (exchange_timezone or meta["exchange_timezone"]).strip()
        try:
            tz_obj = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise InvalidDatasetSchemaError(
                f"Invalid exchange_timezone {tz_name!r}",
                errors=[f"Unsupported IANA timezone: {tz_name!r}"],
            ) from exc

        canonical_ccy = meta["quote_currency"].upper()
        eff_ccy = (quote_currency or canonical_ccy).strip().upper()
        if eff_ccy != canonical_ccy:
            raise BarIdentityMismatchError(
                f"BAR_IDENTITY_MISMATCH: quote_currency {eff_ccy!r} != canonical {canonical_ccy!r} for {meta['canonical']}"
            )

        if not raw_bytes:
            raise InvalidDatasetSchemaError("Uploaded dataset is empty", errors=["Empty dataset payload"])

        fmt_norm = (fmt or "csv").strip().lower()
        if fmt_norm not in ("csv", "parquet"):
            raise InvalidDatasetSchemaError(f"Unsupported dataset format: {fmt!r}")

        raw_rows: List[Dict[str, Any]] = []
        col_names_lower: set[str] = set()

        if fmt_norm == "csv":
            try:
                text = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise InvalidDatasetSchemaError("CSV must be valid UTF-8", errors=[str(exc)]) from exc
            reader = csv.DictReader(io.StringIO(text))
            if not reader.fieldnames:
                raise InvalidDatasetSchemaError("CSV header row is missing", errors=["Missing CSV header"])
            field_map = {str(fn).strip().lower(): fn for fn in reader.fieldnames if fn}
            col_names_lower = set(field_map.keys())
            for r in reader:
                norm_r = {str(k).strip().lower(): v for k, v in r.items() if k is not None}
                raw_rows.append(norm_r)
        else:
            try:
                tbl = pq.read_table(io.BytesIO(raw_bytes))
            except Exception as exc:
                raise InvalidDatasetSchemaError(
                    "Invalid or corrupted Parquet file", errors=[str(exc)]
                ) from exc
            col_names_lower = {str(n).strip().lower() for n in tbl.schema.names}
            py_list = tbl.to_pylist()
            for r in py_list:
                raw_rows.append({str(k).strip().lower(): v for k, v in r.items()})

        ts_candidates = ("date", "timestamp", "session_date", "bar_start_utc", "datetime", "time")
        ts_col = next((c for c in ts_candidates if c in col_names_lower), None)
        required_ohlcv = ("open", "high", "low", "close", "volume")
        missing_cols = [c for c in required_ohlcv if c not in col_names_lower]
        if ts_col is None:
            missing_cols.insert(0, "date")
        if missing_cols:
            raise InvalidDatasetSchemaError(
                f"Missing required dataset columns: {missing_cols}",
                errors=[f"Missing required column: {c}" for c in missing_cols],
            )
        if not raw_rows:
            raise InvalidDatasetSchemaError("Dataset contains 0 data rows", errors=["Dataset has 0 rows"])

        # Step 1: Anti-concatenation identity check BEFORE numeric schema rejection
        validate_bar_identity_consistency(
            raw_rows,
            expected_source_id="USER_IMPORTED",
            expected_adjustment=norm_adj,
            expected_quote_currency=eff_ccy,
            allow_source_override_to_user_imported=True,
        )

        # Step 2: Strict per-row timestamp + finite positive OHLCV + candle bound validation
        is_intraday = norm_iv in ("1h", "4h")
        errors: List[str] = []
        seen_ts_keys: set[str] = set()
        validated_rows: List[Dict[str, Any]] = []
        now_utc = datetime.now(timezone.utc)
        future_tolerance = timedelta(minutes=5)

        for idx, row in enumerate(raw_rows):
            row_no = idx + 1
            raw_ts = row.get(ts_col)
            try:
                session_d, start_utc, disp_date = _parse_any_bar_timestamp(
                    raw_ts, tz_obj=tz_obj, is_intraday=is_intraday
                )
            except Exception:
                errors.append(f"Row {row_no}: invalid timestamp {raw_ts!r}")
                if len(errors) >= 20:
                    break
                continue

            if start_utc > now_utc + future_tolerance:
                errors.append(
                    f"Row {row_no}: future bar starts at {start_utc.isoformat()} "
                    f"after current time {now_utc.isoformat()}"
                )
                if len(errors) >= 20:
                    break
                continue

            ts_key = _to_rfc3339_utc(start_utc) if is_intraday else session_d
            if ts_key in seen_ts_keys:
                errors.append(f"Row {row_no}: duplicate timestamp {raw_ts!r}")
                if len(errors) >= 20:
                    break
                continue
            seen_ts_keys.add(ts_key)

            parsed_nums: Dict[str, float] = {}
            num_bad = False
            for nc in required_ohlcv:
                val_raw = row.get(nc)
                if val_raw is None or isinstance(val_raw, bool) or str(val_raw).strip() == "":
                    errors.append(f"Row {row_no}: missing {nc}")
                    num_bad = True
                    break
                try:
                    fv = float(val_raw)
                except (TypeError, ValueError):
                    errors.append(f"Row {row_no}: non-numeric {nc}={val_raw!r}")
                    num_bad = True
                    break
                if not math.isfinite(fv):
                    errors.append(f"Row {row_no}: non-finite {nc}={val_raw!r}")
                    num_bad = True
                    break
                parsed_nums[nc] = fv

            if num_bad:
                if len(errors) >= 20:
                    break
                continue

            o, h, l, c, v = (
                parsed_nums["open"],
                parsed_nums["high"],
                parsed_nums["low"],
                parsed_nums["close"],
                parsed_nums["volume"],
            )
            if o <= 0.0 or h <= 0.0 or l <= 0.0 or c <= 0.0:
                errors.append(f"Row {row_no}: OHLC prices must be strictly positive (got O={o}, H={h}, L={l}, C={c})")
            elif v < 0.0:
                errors.append(f"Row {row_no}: volume must be >= 0 (got {v})")
            elif h + 1e-12 < max(o, c) or l - 1e-12 > min(o, c) or h < l:
                errors.append(
                    f"Row {row_no}: invalid candle range (low={l}, open={o}, close={c}, high={h})"
                )

            if errors:
                if len(errors) >= 20:
                    break
                continue

            closed_val: Optional[bool] = None
            if "closed" in row and row["closed"] is not None and str(row["closed"]).strip() != "":
                raw_cl = str(row["closed"]).strip().lower()
                closed_val = raw_cl in ("1", "true", "yes", "t")

            clean_item: Dict[str, Any] = {
                "date": disp_date,
                "session_date": session_d,
                "bar_start_utc": _to_rfc3339_utc(start_utc),
                "open": o,
                "high": max(h, o, c),
                "low": min(l, o, c),
                "close": c,
                "volume": v,
                "source_id": "USER_IMPORTED",
                "adjustment": norm_adj,
                "quote_currency": eff_ccy,
            }
            if is_intraday:
                span_seconds = 3600 if norm_iv == "1h" else 14400
                end_utc = start_utc + timedelta(seconds=span_seconds)
                if meta["market_code"] != "CRYPTO":
                    session_close = _compute_daily_end_utc(
                        session_d,
                        meta["market_code"],
                        tz_obj,
                    )
                    if start_utc < session_close < end_utc:
                        end_utc = session_close
            else:
                end_utc = _compute_daily_end_utc(
                    session_d,
                    meta["market_code"],
                    tz_obj,
                )
            clean_item["bar_end_utc"] = _to_rfc3339_utc(end_utc)
            clean_item["available_at_utc"] = _to_rfc3339_utc(end_utc)
            for provenance_col in _VOLUME_PROVENANCE_COLUMN_NAMES:
                raw_value = row.get(provenance_col)
                if raw_value is not None and str(raw_value).strip() != "":
                    clean_item[provenance_col] = raw_value
            if closed_val is not None:
                clean_item["closed"] = closed_val
            validated_rows.append(clean_item)

        if errors:
            raise InvalidDatasetSchemaError(
                f"Dataset schema/row validation failed ({len(errors)} error(s))",
                errors=errors,
            )

        manifest_meta = self.commit_snapshot(
            symbol=meta["canonical"],
            raw_bars=validated_rows,
            interval=norm_iv,
            source_id="USER_IMPORTED",
            adjustment=norm_adj,
            quality="USER_IMPORTED",
            allow_formal_signals=False,
            mode="replace",
            market_override=meta["market_code"],
            exchange_timezone_override=tz_name,
            quote_currency_override=eff_ccy,
        )
        return {
            "instrument_id": manifest_meta["instrument_id"],
            "symbol": manifest_meta["symbol"],
            "market": manifest_meta["market"],
            "venue": manifest_meta["venue"],
            "asset_type": manifest_meta["asset_type"],
            "interval": manifest_meta["interval"],
            "source_id": "USER_IMPORTED",
            "adjustment": manifest_meta["adjustment"],
            "quote_currency": manifest_meta["quote_currency"],
            "exchange_timezone": manifest_meta["exchange_timezone"],
            "allow_formal_signals": False,
            "row_count": manifest_meta["row_count"],
            "dataset_version": manifest_meta["dataset_version"],
            "snapshot_sha256": manifest_meta["snapshot_sha256"],
            "bar_start_utc": manifest_meta["bar_start_utc"],
            "bar_end_utc": manifest_meta["bar_end_utc"],
            "fetched_at_utc": manifest_meta["fetched_at_utc"],
        }

    def export_dataset_bytes(
        self,
        *,
        symbol: str,
        interval: str = "1d",
        source_id: str = "USER_IMPORTED",
        adjustment: str = "raw",
        fmt: str = "csv",
        start: Optional[str] = None,
        end: Optional[str] = None,
        dataset_version: Optional[str] = None,
    ) -> Optional[Tuple[bytes, str, str]]:
        """Export local snapshot as UTF-8 CSV or float64 Parquet bytes (None if dataset missing)."""
        fmt_norm = (fmt or "csv").strip().lower()
        if fmt_norm not in ("csv", "parquet"):
            raise InvalidSnapshotQueryError(f"Unsupported export format {fmt!r}; expected 'csv' or 'parquet'")

        snap = self.query_snapshot(
            symbol,
            interval=interval,
            adjustment=adjustment,
            source_id=source_id,
            dataset_version=dataset_version,
            start=start,
            end=end,
            include_user_imported=True,
        )
        if snap is None or not snap["bars"]:
            return None

        bars = snap["bars"]
        safe_sym = _safe_partition_token(snap["symbol"], max_len=32)
        filename_base = f"{safe_sym}_{snap['interval']}_{snap['source_id']}_{snap['adjustment']}"

        if fmt_norm == "csv":
            buf = io.StringIO()
            csv_cols = [
                "date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                *_VOLUME_PROVENANCE_COLUMN_NAMES,
                *CANONICAL_18_BAR_IDENTITY_COLUMNS,
            ]
            writer = csv.writer(buf, lineterminator="\n")
            writer.writerow(csv_cols)
            for r in bars:
                writer.writerow(
                    [
                        r["date"],
                        repr(float(r["open"])),
                        repr(float(r["high"])),
                        repr(float(r["low"])),
                        repr(float(r["close"])),
                        repr(float(r["volume"])),
                        *[
                            "" if r.get(column) is None else r.get(column)
                            for column in _VOLUME_PROVENANCE_COLUMN_NAMES
                        ],
                        *[r.get(c, "") for c in CANONICAL_18_BAR_IDENTITY_COLUMNS],
                    ]
                )
            return buf.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"{filename_base}.csv"

        cols: Dict[str, List[Any]] = {name: [] for name in ALL_PARQUET_COLUMN_NAMES}
        for r in bars:
            cols["date"].append(str(r["date"]))
            cols["open"].append(float(r["open"]))
            cols["high"].append(float(r["high"]))
            cols["low"].append(float(r["low"]))
            cols["close"].append(float(r["close"]))
            cols["volume"].append(float(r["volume"]))
            raw_volume = r.get("raw_volume")
            cols["raw_volume"].append(float(raw_volume) if raw_volume is not None else None)
            cols["volume_unit"].append(str(r["volume_unit"]) if r.get("volume_unit") is not None else None)
            cols["volume_unit_raw"].append(
                str(r["volume_unit_raw"]) if r.get("volume_unit_raw") is not None else None
            )
            volume_multiplier = r.get("volume_multiplier")
            cols["volume_multiplier"].append(
                float(volume_multiplier) if volume_multiplier is not None else None
            )
            cols["volume_semantics"].append(
                str(r["volume_semantics"]) if r.get("volume_semantics") is not None else None
            )
            adj_v = r.get("adj_close")
            cols["adj_close"].append(float(adj_v) if adj_v is not None and math.isfinite(float(adj_v)) else None)
            for id_col in CANONICAL_18_BAR_IDENTITY_COLUMNS:
                if id_col == "closed":
                    cols["closed"].append(bool(r["closed"]))
                else:
                    cols[id_col].append(str(r[id_col]))

        arrays = [pa.array(cols[f.name], type=f.type) for f in BAR_PARQUET_ARROW_SCHEMA]
        table = pa.Table.from_arrays(arrays, schema=BAR_PARQUET_ARROW_SCHEMA)
        sink = io.BytesIO()
        pq.write_table(table, sink, compression="zstd")
        return sink.getvalue(), "application/octet-stream", f"{filename_base}.parquet"


local_market_store = LocalMarketStore()
