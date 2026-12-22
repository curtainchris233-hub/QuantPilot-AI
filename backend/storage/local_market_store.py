"""Local analytical market history store: partitioned float64 Parquet + SQLite WAL manifest + Polars 2.2 pushdown.

Implements Manual v1.1 §5.1–5.2 & QuantPilot 2.0 ADR-06:
  - Enforces ``pyarrow.float64()`` on all OHLCV columns (HZ-05) and full 18-field ``BarIdentity`` columns.
  - Dynamically resolves ``<user_data_dir>/market_parquet`` and ``database.SessionLocal()`` per call so
    in-process & subprocess ``QUANTPILOT_USER_DATA_DIR`` (CJK, spaces, >200-char paths) work seamlessly.
  - Single-writer lock + atomic ``.tmp`` write + ``os.fsync`` + ``os.replace`` + SQLite manifest commit,
    with startup/lazy orphan ``.tmp`` cleanup (A41) and immutable ``dataset_version`` snapshots on revisions (EC13).
  - Pure Polars 2.2 ``scan_parquet().filter().select().collect()`` predicate & projection pushdown
    (zero ``io.BytesIO`` loads, zero dual-pool OOM), bounded ``<=100``-symbol chunked batch scanner,
    and real disk partition inventory inspection for the 2.0 Local Data Manager.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import threading
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

if TYPE_CHECKING:
    import polars as pl
    import pyarrow as pa

from data_gateway.pit_fundamentals import nullable_date_text
from data_gateway.series_admission import evaluate_series_admission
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

ALL_PARQUET_COLUMN_NAMES: Tuple[str, ...] = (
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adj_close",
    *CANONICAL_18_BAR_IDENTITY_COLUMNS,
)
_ALLOWED_COLUMN_SET = frozenset(ALL_PARQUET_COLUMN_NAMES)

_BAR_PARQUET_ARROW_SCHEMA_CACHE: Optional[Any] = None


def _get_bar_parquet_arrow_schema() -> pa.Schema:
    global _BAR_PARQUET_ARROW_SCHEMA_CACHE
    if _BAR_PARQUET_ARROW_SCHEMA_CACHE is None:
        import pyarrow as pa

        _BAR_PARQUET_ARROW_SCHEMA_CACHE = pa.schema(
            [
                pa.field("date", pa.string(), nullable=False),
                pa.field("open", pa.float64(), nullable=False),
                pa.field("high", pa.float64(), nullable=False),
                pa.field("low", pa.float64(), nullable=False),
                pa.field("close", pa.float64(), nullable=False),
                pa.field("volume", pa.float64(), nullable=False),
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
    return _BAR_PARQUET_ARROW_SCHEMA_CACHE


def __getattr__(name: str) -> Any:
    if name == "BAR_PARQUET_ARROW_SCHEMA":
        schema = _get_bar_parquet_arrow_schema()
        globals()["BAR_PARQUET_ARROW_SCHEMA"] = schema
        return schema
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_SNAPSHOT_INTERVAL_MAP: Dict[str, str] = {
    "1d": "1d",
    "1D": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1W": "1wk",
    "1WK": "1wk",
    "1mo": "1mo",
    "1M": "1mo",
    "1Mo": "1mo",
    "1MO": "1mo",
    "1h": "1h",
    "1H": "1h",
    "60m": "1h",
    "60M": "1h",
    "4h": "4h",
    "4H": "4h",
    "240m": "4h",
    "240M": "4h",
    "30m": "30m",
    "30M": "30m",
    "15m": "15m",
    "15M": "15m",
    "5m": "5m",
    "5M": "5m",
    "1m": "1m",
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
    mapped = _SNAPSHOT_INTERVAL_MAP.get(raw)
    if mapped is None and raw != "1M":
        mapped = _SNAPSHOT_INTERVAL_MAP.get(raw.lower())
    if not mapped:
        raise InvalidSnapshotQueryError(
            f"Unsupported interval {interval!r}; supported: 1d, 1h, 60m, 4h, 240m, 30m, 15m, 5m, 1m, 1wk, 1mo"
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


def _required_bar_date(value: Any, field: str) -> str:
    # BarIdentity and the manifest have no nullable timestamps. Never stringify a missing one.
    text = nullable_date_text(value)
    if text is None:
        raise InvalidDatasetSchemaError(f"Missing timestamp: {field}")
    try:
        normalized = validate_iso_date_or_timestamp(text, param_name=field)
    except (InvalidSnapshotQueryError, OverflowError) as exc:
        raise InvalidDatasetSchemaError(f"Invalid timestamp: {field}={text!r}") from exc
    if not normalized or (field.endswith("_utc") and "T" not in normalized):
        raise InvalidDatasetSchemaError(f"Invalid timestamp: {field}={text!r}")
    return text


def _validated_ohlcv(row: Mapping[str, Any]) -> Tuple[float, float, float, float, float]:
    values = []
    for name in ("open", "high", "low", "close", "volume"):
        raw = row.get(name)
        if raw is None or isinstance(raw, bool) or (isinstance(raw, str) and not raw.strip()):
            raise ValueError(f"missing {name}")
        try:
            value = float(raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"non-numeric {name}={raw!r}") from exc
        if not math.isfinite(value):
            raise ValueError(f"non-finite {name}={raw!r}")
        values.append(value)
    o, h, l, c, v = values
    if min(o, h, l, c) <= 0:
        raise ValueError("OHLC prices must be strictly positive")
    if v < 0:
        raise ValueError(f"volume must be >= 0 (got {v})")
    if h < max(o, c) or l > min(o, c) or h < l:
        raise ValueError(f"invalid candle range (low={l}, open={o}, close={c}, high={h})")
    return o, h, l, c, v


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

    s = nullable_date_text(raw_val)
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

    if not _STRICT_ISO_TS_RE.fullmatch(s):
        raise ValueError(f"Invalid timestamp: {s!r}")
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

    for index, b in enumerate(bars, 1):
        if not isinstance(b, Mapping):
            raise InvalidDatasetSchemaError(f"Row {index}: expected an OHLCV record")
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
        rec = (
            f"{b.get('instrument_id', '')}|{b.get('interval', '')}|"
            f"{b.get('source_id', '')}|{b.get('adjustment', '')}|{b.get('quote_currency', '')}|"
            f"{b.get('session_date', '')}|{b.get('bar_start_utc', '')}|{b.get('bar_end_utc', '')}|"
            f"{float(b['open']):.10f}|{float(b['high']):.10f}|"
            f"{float(b['low']):.10f}|{float(b['close']):.10f}|"
            f"{float(b['volume']):.10f}|{1 if b.get('closed', True) else 0}\n"
        )
        hasher.update(rec.encode("utf-8"))
    return hasher.hexdigest()


_REPO_SHARED_LAKE_ROOT = (Path(__file__).resolve().parents[1] / "data" / "r2_local").resolve()


def is_shared_parquet_root(root: Path) -> bool:
    """True when `root` is the repository's shared local lake (backend/data/r2_local)."""
    try:
        resolved = Path(root).resolve()
    except OSError:
        return False
    return resolved == _REPO_SHARED_LAKE_ROOT or _REPO_SHARED_LAKE_ROOT in resolved.parents


def assert_isolated_parquet_root(root: Path) -> None:
    """Fail closed when a test/tool is about to use the shared local lake (S2-E F1-2)."""
    if is_shared_parquet_root(root):
        raise RuntimeError(
            f"SHARED_PARQUET_ROOT_FORBIDDEN: {root} is the shared local lake; "
            "use a tmp_path/explicit_root parquet root for tests and verification tools."
        )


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
    """Partitioned float64 Parquet + SQLite WAL manifest + Polars 2.2 lazy pushdown store."""

    MAX_SCAN_CHUNK_SIZE: int = 100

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
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return fh

    @staticmethod
    def _release_writer_lock(fh: Any) -> None:
        if fcntl is not None:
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
        # S2-E F1-2: pytest runs must never write the shared local lake by accident.
        # Verification scripts/tools must pass an explicit isolated root (tmp dir).
        if (
            os.environ.get("PYTEST_CURRENT_TEST")
            and os.environ.get("QUANTPILOT_ALLOW_SHARED_LAKE_WRITES") != "1"
            and is_shared_parquet_root(target_path)
        ):
            raise RuntimeError(f"TEST_WRITE_TO_SHARED_LAKE_BLOCKED: {target_path}")
        target_path.parent.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        tid = threading.get_ident()
        tmp_path = target_path.parent / f".{target_path.name}.tmp.{pid}.{tid}"

        cols: Dict[str, List[Any]] = {name: [] for name in ALL_PARQUET_COLUMN_NAMES}
        for r in rows:
            cols["date"].append(_required_bar_date(r.get("date"), "date"))
            cols["open"].append(float(r["open"]))
            cols["high"].append(float(r["high"]))
            cols["low"].append(float(r["low"]))
            cols["close"].append(float(r["close"]))
            cols["volume"].append(float(r["volume"]))
            adj_v = r.get("adj_close")
            cols["adj_close"].append(float(adj_v) if adj_v is not None and math.isfinite(float(adj_v)) else None)
            for id_col in CANONICAL_18_BAR_IDENTITY_COLUMNS:
                if id_col == "closed":
                    cols["closed"].append(bool(r["closed"]))
                elif id_col == "session_date" or id_col.endswith("_utc"):
                    cols[id_col].append(_required_bar_date(r.get(id_col), id_col))
                else:
                    cols[id_col].append(str(r[id_col]))

        import pyarrow as pa
        import pyarrow.parquet as pq

        bar_schema = _get_bar_parquet_arrow_schema()
        arrays = [
            pa.array(cols[field.name], type=field.type)
            for field in bar_schema
        ]
        table = pa.Table.from_arrays(arrays, schema=bar_schema)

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

    def write_immutable_snapshot_copy(self, relpath: str, rows: Sequence[Mapping[str, Any]]) -> Path:
        """Write a consolidated immutable snapshot copy (maintenance/registration helper).

        Kept on the store so `local_market_store` remains the only production module that
        writes Parquet (S2-E writer scan invariant).
        """
        target = self.resolve_parquet_root() / relpath
        self._atomic_write_parquet(target, rows)
        return target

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
        """Validate the entire batch before writing any partition. Only cross-batch merges may replace keys."""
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
        eff_fetched = (
            _required_bar_date(fetched_at_utc, "fetched_at_utc")
            if fetched_at_utc is not None else _to_rfc3339_utc(now_utc)
        )
        mkt_code = meta["market_code"]
        inst_id = meta["instrument_id"]
        canon_sym = meta["canonical"]
        venue = meta["venue"]
        asset_type = meta["asset_type"]

        by_key: Dict[str, Dict[str, Any]] = {}
        ts_fields = ("bar_start_utc", "time", "timestamp", "datetime", "date", "session_date")
        for index, b in enumerate(raw_bars, 1):
            try:
                timestamps = [
                    _parse_any_bar_timestamp(b[k], tz_obj=tz_obj, is_intraday=is_intraday)
                    for k in ts_fields if k in b and (is_intraday or k != "time")
                ]
                if not timestamps:
                    raise ValueError("Missing timestamp")
                session_d, start_utc, disp_date = timestamps[0]
            except (TypeError, ValueError, OverflowError, OSError) as exc:
                raise InvalidDatasetSchemaError(f"Row {index}: invalid timestamp ({exc})") from exc

            try:
                o, h, l, c, v = _validated_ohlcv(b)
            except ValueError as exc:
                raise InvalidDatasetSchemaError(f"Row {index}: {exc}") from exc

            adj_raw = b.get("adj_close")
            adj_val: Optional[float] = None
            if adj_raw is not None:
                try:
                    af = float(adj_raw)
                    if math.isfinite(af) and af > 0.0:
                        adj_val = af
                except (TypeError, ValueError):
                    adj_val = None

            if is_intraday:
                end_utc = start_utc + timedelta(seconds=span_sec)
                if mkt_code != "CRYPTO":
                    sess_close = _compute_daily_end_utc(session_d, mkt_code, tz_obj)
                    if start_utc < sess_close < end_utc:
                        end_utc = sess_close
            else:
                end_utc = _compute_daily_end_utc(session_d, mkt_code, tz_obj)

            bar_start_s = _to_rfc3339_utc(start_utc)
            bar_end_s = (
                _required_bar_date(b["bar_end_utc"], "bar_end_utc")
                if "bar_end_utc" in b else _to_rfc3339_utc(end_utc)
            )
            avail_s = (
                _required_bar_date(b["available_at_utc"], "available_at_utc")
                if "available_at_utc" in b else bar_end_s
            )
            row_fetched_s = (
                _required_bar_date(b["fetched_at_utc"], "fetched_at_utc")
                if "fetched_at_utc" in b else eff_fetched
            )

            if "closed" in b and b["closed"] is not None:
                closed_flag = bool(b["closed"])
            elif "is_closed" in b and b["is_closed"] is not None:
                closed_flag = bool(b["is_closed"])
            else:
                closed_flag = bool(now_utc >= end_utc)

            dedupe_key = bar_start_s if is_intraday else session_d
            if dedupe_key in by_key:
                raise InvalidDatasetSchemaError(f"Row {index}: duplicate timestamp {dedupe_key}")
            by_key[dedupe_key] = {
                "date": disp_date,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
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
        return self._polars_select(target_files)

    @staticmethod
    def _polars_select(
        files: Sequence[Path],
        *,
        columns: Optional[Sequence[str]] = None,
        start_filter: Optional[str] = None,
        end_filter: Optional[str] = None,
        cutoff_ts: Optional[str] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        clean_files = [
            str(Path(p))
            for p in files
            if Path(p).is_file()
            and not str(Path(p).name).endswith(".tmp")
            and ".parquet.tmp" not in str(Path(p).name)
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

        eff_offset = max(0, int(offset or 0))
        eff_limit: Optional[int] = None
        if limit is not None:
            eff_limit = max(0, int(limit))
            if eff_limit == 0:
                return []

        import polars as pl

        lf = pl.scan_parquet(
            clean_files,
            hive_partitioning=False,
            missing_columns="insert",
            extra_columns="ignore",
        )
        avail_cols = set(lf.collect_schema().names())

        predicates: List[pl.Expr] = []
        if start_filter:
            if len(start_filter) == 10:
                if "session_date" in avail_cols:
                    predicates.append(pl.col("session_date") >= start_filter)
                elif "date" in avail_cols:
                    predicates.append(pl.col("date").cast(pl.String).str.slice(0, 10) >= start_filter)
            elif "bar_start_utc" in avail_cols:
                predicates.append(pl.col("bar_start_utc") >= start_filter)

        if end_filter:
            if len(end_filter) == 10:
                if "session_date" in avail_cols:
                    predicates.append(pl.col("session_date") <= end_filter)
                elif "date" in avail_cols:
                    predicates.append(pl.col("date").cast(pl.String).str.slice(0, 10) <= end_filter)
            elif "bar_end_utc" in avail_cols:
                predicates.append(pl.col("bar_end_utc") <= end_filter)

        if cutoff_ts and "bar_end_utc" in avail_cols:
            predicates.append(pl.col("bar_end_utc") <= cutoff_ts)

        if predicates:
            combined = predicates[0]
            for expr in predicates[1:]:
                combined = combined & expr
            lf = lf.filter(combined)

        sort_cols = [c for c in ("bar_start_utc", "session_date") if c in avail_cols]
        if sort_cols:
            lf = lf.sort(sort_cols)

        select_exprs = [
            pl.col(c) if c in avail_cols else pl.lit(None).alias(c)
            for c in proj_cols
        ]
        lf = lf.select(select_exprs)

        if eff_limit is not None:
            lf = lf.slice(eff_offset, eff_limit)
        elif eff_offset > 0:
            lf = lf.slice(eff_offset, None)

        df = lf.collect()
        if df.is_empty():
            return []

        out: List[Dict[str, Any]] = []
        for rec in df.to_dicts():
            if rec.get("adj_close") is None:
                rec.pop("adj_close", None)
            out.append(rec)
        return out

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
        eff_fetched = (
            _required_bar_date(fetched_at_utc, "fetched_at_utc")
            if fetched_at_utc is not None else _to_rfc3339_utc(datetime.now(timezone.utc))
        )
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
        if not incoming_rows:
            raise InvalidDatasetSchemaError(f"Zero valid OHLCV bars to commit for {symbol}")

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
                _ver_nums = [
                    int(m.dataset_version[1:].split("-", 1)[0])
                    for m in existing_manifests
                    if re.match(r"^v\d+-", str(m.dataset_version or ""))
                ]
                next_ver_num = (max(_ver_nums) + 1) if _ver_nums else 1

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

                        if not historical_revision_detected:
                            merged_map = dict(prev_map)
                            for inc in incoming_rows:
                                k = str(inc[key_field])
                                old = merged_map.get(k)
                                if old is not None and bool(old.get("closed", True)):
                                    # Preserve original fetched_at_utc on unchanged closed historical bars
                                    inc_copy = dict(inc)
                                    inc_copy["fetched_at_utc"] = str(old.get("fetched_at_utc") or eff_fetched)
                                    merged_map[k] = inc_copy
                                else:
                                    merged_map[k] = dict(inc)
                            final_rows = [merged_map[k] for k in sorted(merged_map.keys())]

                snap_sha = compute_bars_snapshot_sha256(final_rows)

                # S2-C admission: invalid series are still persisted (history is never deleted)
                # but lose formal-signal eligibility and are reported with explicit reasons.
                admission = evaluate_series_admission(
                    final_rows,
                    symbol=meta["canonical"],
                    interval=norm_iv,
                    source_id=source_id,
                    adjustment=norm_adj,
                    fetched_at=eff_fetched,
                )
                if admission.status == "QUARANTINED":
                    formal_ok = False
                    quality = "UNAVAILABLE"
                elif not admission.allow_formal_signals:
                    formal_ok = False
                if admission.status != "OK":
                    logger.warning(
                        "Series admission %s for %s %s (%s): %s",
                        admission.status,
                        meta["canonical"],
                        norm_iv,
                        source_id,
                        ", ".join(admission.reason_codes),
                    )

                # Idempotent no-op if latest manifest already matches exact content digest & files exist
                if latest_manifest is not None and latest_manifest.snapshot_sha256 == snap_sha:
                    rel_files = json.loads(latest_manifest.partition_files_json or "[]")
                    if rel_files and all((root / rf).is_file() for rf in rel_files):
                        meta_out = self._manifest_to_meta_dict(latest_manifest)
                        meta_out["admission"] = admission.to_dict()
                        return meta_out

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
                            yr_existing = self._polars_select([full_f])
                            if yr_existing:
                                prev_year_hashes[yr_key] = compute_bars_snapshot_sha256(yr_existing)

                partition_relpaths: List[str] = []
                written_paths: List[Path] = []
                # S2-E F1-3: overwriting an existing year partition must be reversible. Keep a
                # backup next to it; on failure restore the old bytes instead of unlinking history.
                backup_map: Dict[Path, Path] = {}
                for yr in sorted(rows_by_year.keys()):
                    yr_rows = rows_by_year[yr]
                    rel_path = (part_dir_rel / f"year={yr}.parquet").as_posix()
                    full_path = root / rel_path
                    yr_sha = compute_bars_snapshot_sha256(yr_rows)
                    if prev_year_hashes.get(yr) != yr_sha or not full_path.is_file():
                        if full_path.is_file():
                            backup_path = full_path.parent / (
                                f".{full_path.name}.bak.{os.getpid()}.{threading.get_ident()}"
                            )
                            shutil.copy2(full_path, backup_path)
                            backup_map[full_path] = backup_path
                        self._atomic_write_parquet(full_path, yr_rows)
                        written_paths.append(full_path)
                    partition_relpaths.append(rel_path)

                stale_paths = []
                if mode == "replace" and latest_manifest is not None:
                    old_files = json.loads(latest_manifest.partition_files_json or "[]")
                    stale_paths = [root / rel for rel in old_files if rel not in partition_relpaths]

                # S2-E: after writing, prove the live partition carries the version we are about
                # to register. A divergent live file (external writer / partial write) must fail
                # here instead of silently poisoning every later read.
                written_partitions = [pth for pth in written_paths if pth in {root / rel for rel in partition_relpaths}]
                if written_partitions:
                    verify_rows = self._polars_select(written_partitions, columns=["dataset_version"])
                    live_versions = {str(r.get("dataset_version") or "") for r in verify_rows}
                    if live_versions != {dataset_version}:
                        raise RuntimeError(
                            f"LIVE_VERSION_MISMATCH after write: {sorted(live_versions)} != {dataset_version}"
                        )

                snapshot_id = f"{safe_inst}__{norm_iv}__{safe_src}__{safe_adj}__{dataset_version}"
                imm_relpath = f"_snapshots/{snapshot_id}.parquet"
                self._atomic_write_parquet(root / imm_relpath, final_rows)
                written_paths.append(root / imm_relpath)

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
                    bar_end_utc=final_rows[-1]["bar_end_utc"],
                    available_at_utc=final_rows[-1]["available_at_utc"],
                    fetched_at_utc=eff_fetched,
                    quality=quality,
                    allow_formal_signals=formal_ok,
                    is_latest=True,
                    partition_files_json=json.dumps(partition_relpaths),
                    immutable_snapshot_relpath=imm_relpath,
                )
                db.add(manifest_rec)
                db.flush()
                meta_out = self._manifest_to_meta_dict(manifest_rec)
                meta_out["admission"] = admission.to_dict()
                db.commit()
                # A failed archive or manifest write must also leave omitted years intact.
                for obsolete in [*backup_map.values(), *stale_paths]:
                    try:
                        obsolete.unlink(missing_ok=True)
                    except OSError:  # pragma: no cover - best effort cleanup
                        logger.warning("Failed to remove superseded partition file %s", obsolete)
                return meta_out
            except Exception:
                db.rollback()
                # S2-E F1-3: restore overwritten partitions, then remove only files that did not
                # exist before this attempt. Never delete prior history.
                restored: set = set()
                for target, backup_path in locals().get("backup_map", {}).items():
                    try:
                        if backup_path.is_file():
                            os.replace(backup_path, target)
                            restored.add(target)
                    except OSError:  # pragma: no cover - best effort restore
                        logger.error("Failed to restore pre-commit partition backup %s", backup_path)
                for pth in locals().get("written_paths", []):
                    if pth in restored:
                        continue
                    try:
                        if pth.is_file():
                            pth.unlink()
                    except OSError:  # pragma: no cover - best effort cleanup
                        pass
                for backup_path in locals().get("backup_map", {}).values():
                    try:
                        if backup_path.is_file():
                            backup_path.unlink()
                    except OSError:  # pragma: no cover - best effort cleanup
                        pass
                raise
            finally:
                db.close()
                self._release_writer_lock(lock_fh)

    commit_bars = commit_snapshot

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

    @staticmethod
    def _dataset_version_num(version: Any) -> Optional[int]:
        match = re.match(r"^v(\d+)-", str(version or ""))
        return int(match.group(1)) if match else None

    def _manifest_live_consistency(self, root: Path, m_dict: Dict[str, Any]) -> Dict[str, Any]:
        """Compare the live partition's dataset_version with the manifest row (S2-C/S2-E).

        Version identity has two parts: ``v<counter>-<content_hash>``. The counter orders
        revisions; the content hash is the actual identity. Historical/external writers used
        a content-addressed ``v1-<content_hash>`` label, so a live partition whose hash matches
        the manifest is the *same dataset* with a different counter (``ALIASED_CONTENT_HASH``)
        and must stay readable (S2-D F1). A different hash or a newer unregistered counter is
        still untrusted: reads fall back to the manifest's immutable archive (or report
        unavailable) instead of serving diverged content.
        """
        rel_list = list(m_dict.get("partition_files") or [])
        files = [root / rel for rel in rel_list if (root / rel).is_file()]
        manifest_version = str(m_dict.get("dataset_version") or "")
        manifest_hash = str(m_dict.get("snapshot_sha256") or "")
        immutable_rel = m_dict.get("immutable_snapshot_relpath")
        archive_available = bool(immutable_rel and (root / immutable_rel).is_file())
        base = {
            "manifest_version": manifest_version,
            "manifest_content_hash": manifest_hash or None,
            "archive_available": archive_available,
        }
        if not files:
            return {**base, "status": "PARTITION_MISSING", "code": "PARTITION_FILES_MISSING", "live_version": None}
        try:
            version_rows = self._polars_select(files, columns=["dataset_version"])
        except Exception:  # pragma: no cover - unreadable partition is treated as missing
            version_rows = []
        live_versions = sorted({str(r.get("dataset_version") or "") for r in version_rows if r.get("dataset_version")})
        live_nums = [n for n in (self._dataset_version_num(v) for v in live_versions) if n is not None]
        max_live_num = max(live_nums) if live_nums else None
        manifest_num = self._dataset_version_num(manifest_version)

        # S2-E2 (t18 blocker): the full live content hash is checked BEFORE any early OK.
        # Keeping one year file at the manifest counter is not enough: every year is part of the
        # dataset, so a mixed-version live partition with a tampered year must be rejected.
        live_content_hash: Optional[str] = None
        if files:
            try:
                full_rows = self._polars_select(files)
                if full_rows:
                    key_field = "bar_start_utc" if str(m_dict.get("interval") or "") in (
                        "1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m",
                    ) else "session_date"
                    ordered_rows = sorted(full_rows, key=lambda r: str(r.get(key_field) or ""))
                    live_content_hash = compute_bars_snapshot_sha256(ordered_rows)
            except Exception:  # pragma: no cover - hash check must never break reads
                live_content_hash = None
        content_matches = bool(live_content_hash and manifest_hash and live_content_hash == manifest_hash)

        if manifest_version in live_versions:
            if content_matches:
                # Unchanged older year files legitimately keep their previous counter.
                return {
                    **base,
                    "status": "OK",
                    "code": None,
                    "live_version": manifest_version,
                    "live_versions": live_versions,
                    "live_content_hash": live_content_hash,
                }
            return {
                **base,
                "status": "MISMATCH",
                "code": "MIXED_VERSION_CONTENT_MISMATCH",
                "live_version": manifest_version,
                "live_versions": live_versions,
                "live_content_hash": live_content_hash,
            }
        if content_matches:
            return {
                **base,
                "status": "ALIASED_CONTENT_HASH",
                "code": "CONTENT_HASH_ALIAS",
                "live_version": live_versions[0] if live_versions else None,
                "live_versions": live_versions,
                "live_content_hash": live_content_hash,
            }
        if not live_versions:
            code = "MANIFEST_RECORD_MISSING"
        elif manifest_num is not None and max_live_num is not None and max_live_num < manifest_num:
            code = "VERSION_REGRESSION"
        elif manifest_num is not None and max_live_num is not None and max_live_num > manifest_num:
            code = "LIVE_AHEAD_OF_MANIFEST"
        elif live_content_hash and manifest_hash:
            code = "CONTENT_HASH_MISMATCH"
        else:
            code = "MANIFEST_RECORD_MISSING"
        return {
            **base,
            "status": "MISMATCH",
            "code": code,
            "live_version": live_versions[0] if live_versions else None,
            "live_versions": live_versions,
            "live_content_hash": live_content_hash,
        }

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
        limit: Optional[int] = None,
        offset: int = 0,
        include_user_imported: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Query committed snapshot via direct Polars 2.2 column + range pushdown."""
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
            include_user_imported=include_user_imported or (source_id == "USER_IMPORTED"),
        )
        if m_dict is None:
            return None

        root = self.resolve_parquet_root()
        consistency: Dict[str, Any] = {
            "status": "OK",
            "code": None,
            "live_version": m_dict.get("dataset_version"),
            "manifest_version": m_dict.get("dataset_version"),
            "archive_available": bool(
                m_dict.get("immutable_snapshot_relpath")
                and (root / m_dict["immutable_snapshot_relpath"]).is_file()
            ),
        }
        frozen_read = bool(dataset_version or snapshot_id or not m_dict.get("is_latest"))
        if not frozen_read:
            consistency = self._manifest_live_consistency(root, m_dict)
            consistent_live = consistency["status"] in ("OK", "ALIASED_CONTENT_HASH")
            if not consistent_live and not consistency.get("archive_available"):
                return {
                    **{k: m_dict.get(k) for k in (
                        "instrument_id", "market", "symbol", "venue", "quote_currency", "asset_type",
                        "interval", "source_id", "adjustment", "exchange_timezone", "dataset_version",
                        "snapshot_sha256", "fetched_at_utc",
                    )},
                    "row_count": 0,
                    "bar_start_utc": None,
                    "bar_end_utc": None,
                    "available_at_utc": m_dict.get("available_at_utc"),
                    "quality": "UNAVAILABLE",
                    "allow_formal_signals": False,
                    "cache_hit": True,
                    "bars": [],
                    "available": False,
                    "unavailable_reason": consistency.get("code") or "MANIFEST_INCONSISTENT",
                    "manifest_consistency": consistency,
                }

        if start_clean and end_clean and start_clean[:10] > end_clean[:10]:
            bars: List[Dict[str, Any]] = []
        else:
            use_immutable = bool(
                (
                    not m_dict["is_latest"]
                    or dataset_version
                    or snapshot_id
                    or (
                        consistency["status"] not in ("OK", "ALIASED_CONTENT_HASH")
                        and consistency.get("archive_available")
                    )
                )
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

            bars = self._polars_select(
                target_files,
                columns=columns,
                start_filter=start_clean,
                end_filter=end_clean,
                cutoff_ts=cutoff_clean,
                limit=limit,
                offset=offset,
            )
            # Ensure frozen dataset_version tag matches queried manifest
            for b in bars:
                if "dataset_version" in b:
                    b["dataset_version"] = m_dict["dataset_version"]

        sliced_range = bool(start_clean or end_clean or cutoff_clean)
        if sliced_range:
            # A date-range slice is a query window, not a dataset: admission is judged on the
            # full snapshot at write/read time, so an empty/partial slice must stay readable.
            admission = {
                "status": "SKIPPED",
                "reason_codes": ["RANGE_SLICE"],
                "details_zh": ["按日期区间切片返回，准入在完整快照上判定。"],
                "allow_formal_signals": bool(m_dict.get("allow_formal_signals")),
                "bar_count": len(bars),
                "first_bar": str(bars[0].get("date"))[:19] if bars else None,
                "last_bar": str(bars[-1].get("date"))[:19] if bars else None,
                "excluded_bars": [],
                "excluded_bar_count": 0,
            }
            quality = str(m_dict.get("quality") or "")
            allow_formal = bool(m_dict.get("allow_formal_signals"))
        else:
            verdict = evaluate_series_admission(
                bars,
                symbol=m_dict.get("symbol") or symbol,
                interval=m_dict.get("interval") or interval,
                source_id=m_dict.get("source_id"),
                adjustment=m_dict.get("adjustment"),
                fetched_at=m_dict.get("fetched_at_utc"),
            )
            admission = verdict.to_dict()
            quality = str(m_dict.get("quality") or "")
            if verdict.status == "QUARANTINED":
                quality = "UNAVAILABLE"
            allow_formal = bool(m_dict.get("allow_formal_signals")) and verdict.allow_formal_signals
        if consistency["status"] == "MISMATCH":
            # Untrusted live content (mixed-version tamper, regression, orphan) must never keep
            # formal-signal eligibility, even when the returned bytes come from the archive.
            allow_formal = False
        served_from_archive = (
            consistency["status"] not in ("OK", "ALIASED_CONTENT_HASH")
            and consistency.get("archive_available")
        )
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
            "bar_start_utc": bars[0].get("bar_start_utc") if bars else None,
            "bar_end_utc": bars[-1].get("bar_end_utc") if bars else None,
            "available_at_utc": (bars[-1].get("available_at_utc") if bars else None) or m_dict["available_at_utc"],
            "fetched_at_utc": m_dict["fetched_at_utc"],
            "quality": quality,
            "allow_formal_signals": allow_formal,
            "cache_hit": True,
            "bars": bars,
            "available": True,
            "admission": admission,
            "manifest_consistency": consistency,
            "served_from_archive": bool(served_from_archive),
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
            import pyarrow.parquet as pq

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

            ts_key = _to_rfc3339_utc(start_utc) if is_intraday else session_d
            if ts_key in seen_ts_keys:
                errors.append(f"Row {row_no}: duplicate timestamp {raw_ts!r}")
                if len(errors) >= 20:
                    break
                continue
            seen_ts_keys.add(ts_key)

            try:
                o, h, l, c, v = _validated_ohlcv(row)
            except ValueError as exc:
                errors.append(f"Row {row_no}: {exc}")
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
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
                "source_id": "USER_IMPORTED",
                "adjustment": norm_adj,
                "quote_currency": eff_ccy,
            }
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
            adj_v = r.get("adj_close")
            cols["adj_close"].append(float(adj_v) if adj_v is not None and math.isfinite(float(adj_v)) else None)
            for id_col in CANONICAL_18_BAR_IDENTITY_COLUMNS:
                if id_col == "closed":
                    cols["closed"].append(bool(r["closed"]))
                else:
                    cols[id_col].append(str(r[id_col]))

        import pyarrow as pa
        import pyarrow.parquet as pq

        bar_schema = _get_bar_parquet_arrow_schema()
        arrays = [pa.array(cols[f.name], type=f.type) for f in bar_schema]
        table = pa.Table.from_arrays(arrays, schema=bar_schema)
        sink = io.BytesIO()
        pq.write_table(table, sink, compression="zstd")
        return sink.getvalue(), "application/octet-stream", f"{filename_base}.parquet"

    def scan_symbols_chunked(
        self,
        symbols: Sequence[str],
        timeframe: str = "1d",
        *,
        chunk_size: int = 100,
        adjustment: Optional[str] = "raw",
        source_id: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        cutoff_ts: Optional[str] = None,
        columns: Optional[Sequence[str]] = None,
        closed_only: bool = True,
        include_user_imported: bool = False,
        as_polars: bool = False,
    ) -> Iterator[Dict[str, Any]]:
        """Scan multi-symbol Parquet snapshots in bounded <=100-symbol Polars chunks (ADR-06 <=320 MB RSS)."""
        if int(chunk_size) < 1:
            raise ValueError(f"chunk_size must be >= 1, got {chunk_size!r}")
        import polars as pl

        eff_chunk_size = min(int(chunk_size), self.MAX_SCAN_CHUNK_SIZE)

        norm_iv = normalize_snapshot_interval(timeframe)
        norm_adj = normalize_adjustment_mode(adjustment) if adjustment is not None else None
        start_clean = validate_iso_date_or_timestamp(start, param_name="start")
        end_clean = validate_iso_date_or_timestamp(end, param_name="end")
        cutoff_clean = validate_iso_date_or_timestamp(cutoff_ts, param_name="cutoff_ts")

        if columns:
            bad_cols = [c for c in columns if c not in _ALLOWED_COLUMN_SET]
            if bad_cols:
                raise InvalidSnapshotQueryError(f"Unsupported projection columns: {bad_cols}")
            requested_cols = list(columns)
        else:
            requested_cols = list(ALL_PARQUET_COLUMN_NAMES)

        # Preserve deterministic input order while deduplicating on canonical instrument_id
        ordered_items: List[Tuple[str, str, str]] = []  # (requested, canonical, instrument_id)
        seen_insts: set[str] = set()
        for raw_sym in symbols:
            s = str(raw_sym or "").strip()
            if not s:
                continue
            meta = resolve_bar_instrument_meta(s)
            inst_id = meta["instrument_id"]
            if inst_id in seen_insts:
                continue
            seen_insts.add(inst_id)
            ordered_items.append((s, meta["canonical"], inst_id))

        if not ordered_items:
            return

        root = self.resolve_parquet_root()
        start_yr = int(start_clean[:4]) if start_clean else 0
        end_yr = int(end_clean[:4]) if end_clean else 9999
        total_chunks = (len(ordered_items) + eff_chunk_size - 1) // eff_chunk_size

        for chunk_idx in range(total_chunks):
            batch = ordered_items[chunk_idx * eff_chunk_size : (chunk_idx + 1) * eff_chunk_size]
            batch_inst_ids = [item[2] for item in batch]

            db = self._open_session()
            try:
                q = db.query(ParquetSnapshotManifest).filter(
                    ParquetSnapshotManifest.instrument_id.in_(batch_inst_ids),
                    ParquetSnapshotManifest.interval == norm_iv,
                    ParquetSnapshotManifest.is_latest.is_(True),
                )
                if norm_adj is not None:
                    q = q.filter(ParquetSnapshotManifest.adjustment == norm_adj)
                if source_id and source_id.strip():
                    q = q.filter(ParquetSnapshotManifest.source_id == source_id.strip())
                elif not include_user_imported:
                    q = q.filter(ParquetSnapshotManifest.source_id != "USER_IMPORTED")
                manifests = q.order_by(ParquetSnapshotManifest.id.desc()).all()
            finally:
                db.close()

            latest_by_inst: Dict[str, ParquetSnapshotManifest] = {}
            for m in manifests:
                if m.instrument_id not in latest_by_inst:
                    latest_by_inst[m.instrument_id] = m

            chunk_files: List[str] = []
            symbols_found: List[str] = []
            missing_symbols: List[str] = []

            for _req_sym, canon_sym, inst_id in batch:
                m = latest_by_inst.get(inst_id)
                if m is None:
                    missing_symbols.append(canon_sym)
                    continue

                part_rels = json.loads(m.partition_files_json or "[]")
                sym_files: List[Path] = []
                for rel_p in part_rels:
                    m_yr = _YEAR_PART_RE.search(rel_p)
                    if m_yr:
                        yr_int = int(m_yr.group(1))
                        if yr_int < start_yr or yr_int > end_yr:
                            continue
                    p_obj = root / rel_p
                    if p_obj.is_file():
                        sym_files.append(p_obj)

                if not sym_files and m.immutable_snapshot_relpath:
                    all_part_years = [
                        int(_YEAR_PART_RE.search(rp).group(1))
                        for rp in part_rels
                        if _YEAR_PART_RE.search(rp)
                    ]
                    if not all_part_years:
                        imm_p = root / m.immutable_snapshot_relpath
                        if imm_p.is_file():
                            sym_files.append(imm_p)

                has_any_backing = bool(
                    (m.immutable_snapshot_relpath and (root / m.immutable_snapshot_relpath).is_file())
                    or any((root / rp).is_file() for rp in part_rels)
                )
                if not has_any_backing:
                    missing_symbols.append(canon_sym)
                    continue

                symbols_found.append(canon_sym)
                for p_obj in sym_files:
                    if not p_obj.name.endswith(".tmp") and ".parquet.tmp" not in p_obj.name:
                        chunk_files.append(str(p_obj))

            if not chunk_files or (start_clean and end_clean and start_clean[:10] > end_clean[:10]):
                yield {
                    "chunk_index": chunk_idx,
                    "total_chunks": total_chunks,
                    "chunk_size": eff_chunk_size,
                    "timeframe": norm_iv,
                    "symbols_requested": [item[1] for item in batch],
                    "symbols_found": symbols_found,
                    "missing_symbols": missing_symbols,
                    "row_count": 0,
                    "bars_by_symbol": {s: [] for s in symbols_found} if not as_polars else {},
                    "frame": pl.DataFrame(schema={c: pl.String for c in requested_cols}) if as_polars else None,
                }
                continue

            lf = pl.scan_parquet(
                chunk_files,
                hive_partitioning=False,
                missing_columns="insert",
                extra_columns="ignore",
            )
            avail_cols = set(lf.collect_schema().names())

            predicates: List[pl.Expr] = []
            if "symbol" in avail_cols and symbols_found:
                predicates.append(pl.col("symbol").is_in(symbols_found))
            if closed_only and "closed" in avail_cols:
                predicates.append(pl.col("closed").eq(True))
            if start_clean:
                if len(start_clean) == 10 and "session_date" in avail_cols:
                    predicates.append(pl.col("session_date") >= start_clean)
                elif "bar_start_utc" in avail_cols:
                    predicates.append(pl.col("bar_start_utc") >= start_clean)
            if end_clean:
                if len(end_clean) == 10 and "session_date" in avail_cols:
                    predicates.append(pl.col("session_date") <= end_clean)
                elif "bar_end_utc" in avail_cols:
                    predicates.append(pl.col("bar_end_utc") <= end_clean)
            if cutoff_clean and "bar_end_utc" in avail_cols:
                predicates.append(pl.col("bar_end_utc") <= cutoff_clean)

            if predicates:
                combined = predicates[0]
                for expr in predicates[1:]:
                    combined = combined & expr
                lf = lf.filter(combined)

            sort_cols = [c for c in ("symbol", "bar_start_utc", "session_date") if c in avail_cols]
            if sort_cols:
                lf = lf.sort(sort_cols)

            need_symbol_for_grouping = (not as_polars) and ("symbol" not in requested_cols)
            proj_cols = list(requested_cols) + (["symbol"] if need_symbol_for_grouping else [])
            select_exprs = [
                pl.col(c) if c in avail_cols else pl.lit(None).alias(c)
                for c in proj_cols
            ]
            df = lf.select(select_exprs).collect()

            if as_polars:
                yield {
                    "chunk_index": chunk_idx,
                    "total_chunks": total_chunks,
                    "chunk_size": eff_chunk_size,
                    "timeframe": norm_iv,
                    "symbols_requested": [item[1] for item in batch],
                    "symbols_found": symbols_found,
                    "missing_symbols": missing_symbols,
                    "row_count": int(df.height),
                    "bars_by_symbol": {},
                    "frame": df,
                }
            else:
                bars_by_symbol: Dict[str, List[Dict[str, Any]]] = {s: [] for s in symbols_found}
                for rec in df.to_dicts():
                    if rec.get("adj_close") is None:
                        rec.pop("adj_close", None)
                    sym_key = str(rec.get("symbol") or "")
                    if need_symbol_for_grouping:
                        rec.pop("symbol", None)
                    bars_by_symbol.setdefault(sym_key, []).append(rec)
                yield {
                    "chunk_index": chunk_idx,
                    "total_chunks": total_chunks,
                    "chunk_size": eff_chunk_size,
                    "timeframe": norm_iv,
                    "symbols_requested": [item[1] for item in batch],
                    "symbols_found": symbols_found,
                    "missing_symbols": missing_symbols,
                    "row_count": int(df.height),
                    "bars_by_symbol": bars_by_symbol,
                    "frame": None,
                }

    @staticmethod
    def _detect_missing_day_gaps(
        market: str,
        symbol: str,
        session_dates: Sequence[str],
    ) -> List[Dict[str, Any]]:
        """Detect missing trading-day (or calendar-day for crypto) gaps for a single symbol."""
        parsed: List[date] = []
        for raw_d in session_dates:
            s = str(raw_d or "")[:10]
            if len(s) == 10:
                try:
                    parsed.append(date.fromisoformat(s))
                except ValueError:
                    continue
        unique_dates = sorted(set(parsed))
        if len(unique_dates) < 2:
            return []

        first_d, last_d = unique_dates[0], unique_dates[-1]
        present = set(unique_dates)
        mkt = str(market or "US").strip().upper()

        expected_dates: Optional[List[date]] = None
        expected_source = "weekday_fallback"

        if mkt == "CRYPTO":
            expected_source = "calendar_24x7"
            span = (last_d - first_d).days
            expected_dates = [first_d + timedelta(days=i) for i in range(span + 1)]
        else:
            cal_code = {"US": "XNYS", "CN": "XSHG", "HK": "XHKG"}.get(mkt)
            if cal_code:
                try:
                    import exchange_calendars as xcals

                    cal = xcals.get_calendar(cal_code)
                    cal_first = cal.first_session.date()
                    cal_last = cal.last_session.date()
                    if first_d >= cal_first and last_d <= cal_last:
                        sessions = cal.sessions_in_range(first_d.isoformat(), last_d.isoformat())
                        expected_dates = [ts.date() for ts in sessions]
                        expected_source = f"exchange_calendar:{cal_code}"
                except Exception:
                    expected_dates = None

            if expected_dates is None:
                span = (last_d - first_d).days
                expected_dates = [
                    d
                    for d in (first_d + timedelta(days=i) for i in range(span + 1))
                    if d.weekday() < 5
                ]

        missing = [d for d in expected_dates if d not in present]
        if not missing:
            return []

        # Group consecutive missing expected sessions into contiguous gap spans
        idx_map = {d: idx for idx, d in enumerate(expected_dates)}
        gaps: List[Dict[str, Any]] = []
        run_start = missing[0]
        run_end = missing[0]
        run_count = 1
        prev_idx = idx_map[missing[0]]

        for d in missing[1:]:
            cur_idx = idx_map[d]
            if cur_idx == prev_idx + 1:
                run_end = d
                run_count += 1
            else:
                gaps.append(
                    {
                        "symbol": symbol,
                        "start_date": run_start.isoformat(),
                        "end_date": run_end.isoformat(),
                        "missing_days": run_count,
                        "expected_source": expected_source,
                    }
                )
                run_start = d
                run_end = d
                run_count = 1
            prev_idx = cur_idx

        gaps.append(
            {
                "symbol": symbol,
                "start_date": run_start.isoformat(),
                "end_date": run_end.isoformat(),
                "missing_days": run_count,
                "expected_source": expected_source,
            }
        )
        return gaps

    def list_storage_partitions(
        self,
    ) -> Tuple[Dict[Tuple[str, str], List[Tuple[Path, int]]], int, int, int]:
        """Live partitions by market/interval, archive count, archive bytes and scan errors."""
        import polars as pl

        root = self.resolve_parquet_root()
        archive_file_count = 0
        archive_total_bytes = 0
        scan_errors = 0

        grouped_files: Dict[Tuple[str, str], List[Tuple[Path, int]]] = {}

        if root.is_dir():
            for path in sorted(root.rglob("*.parquet")):
                if not path.is_file():
                    continue
                name = path.name
                if name.endswith(".tmp") or ".parquet.tmp" in name or ".bak." in name or name.startswith("."):
                    continue
                try:
                    size_bytes = int(path.stat().st_size)
                except OSError:
                    scan_errors += 1
                    continue

                rel_parts = path.relative_to(root).parts
                if rel_parts and rel_parts[0] == "_snapshots":
                    archive_file_count += 1
                    archive_total_bytes += size_bytes
                    continue

                market_tag: Optional[str] = None
                tf_tag: Optional[str] = None
                for seg in rel_parts[:-1]:
                    if seg.startswith("market="):
                        market_tag = seg.split("=", 1)[1].strip().upper()
                    elif seg.startswith("interval="):
                        tf_tag = seg.split("=", 1)[1].strip()
                    elif seg == "tier=derived_4h" and tf_tag is None:
                        tf_tag = "4h"

                if not market_tag or not tf_tag:
                    try:
                        lf_meta = pl.scan_parquet(str(path), hive_partitioning=False)
                        avail = set(lf_meta.collect_schema().names())
                        probe_cols = [c for c in ("market", "interval") if c in avail]
                        if probe_cols:
                            first_row = lf_meta.select(probe_cols).limit(1).collect()
                            if first_row.height > 0:
                                rec = first_row.row(0, named=True)
                                if not market_tag and rec.get("market"):
                                    market_tag = str(rec["market"]).strip().upper()
                                if not tf_tag and rec.get("interval"):
                                    tf_tag = str(rec["interval"]).strip()
                    except Exception:
                        pass

                bucket_key = (market_tag or "UNKNOWN", tf_tag or "unknown")
                grouped_files.setdefault(bucket_key, []).append((path, size_bytes))

        return grouped_files, archive_file_count, archive_total_bytes, scan_errors

    def get_storage_inventory(self) -> Dict[str, Any]:
        """Inspect actual Parquet partitions on disk grouped by (market, timeframe) for the 2.0 Local Data Manager."""
        import polars as pl

        root = self.resolve_parquet_root()
        grouped_files, archive_file_count, archive_total_bytes, scan_errors = self.list_storage_partitions()
        groups: List[Dict[str, Any]] = []
        total_file_count = 0
        total_bytes = 0
        total_rows = 0
        all_symbols: set[str] = set()
        total_gap_count = 0

        for (mkt, tf), file_entries in sorted(grouped_files.items()):
            file_paths = [str(p) for p, _ in file_entries]
            group_bytes = sum(sz for _, sz in file_entries)
            group_files = len(file_entries)

            group_rows = 0
            sym_dates: Dict[str, set[str]] = {}
            min_date: Optional[str] = None
            max_date: Optional[str] = None

            try:
                lf = pl.scan_parquet(
                    file_paths,
                    hive_partitioning=False,
                    missing_columns="insert",
                    extra_columns="ignore",
                )
                avail = set(lf.collect_schema().names())
                date_col = "session_date" if "session_date" in avail else ("date" if "date" in avail else None)
                sym_col = "symbol" if "symbol" in avail else None

                # Total row count
                cnt_df = lf.select(pl.len().alias("n")).collect()
                group_rows = int(cnt_df.item(0, 0)) if cnt_df.height > 0 else 0

                if sym_col and date_col and group_rows > 0:
                    pairs_df = (
                        lf.select(
                            pl.col(sym_col).cast(pl.String).alias("symbol"),
                            pl.col(date_col).cast(pl.String).str.slice(0, 10).alias("session_date"),
                        )
                        .unique()
                        .collect()
                    )
                    for s_val, d_val in pairs_df.iter_rows():
                        if not s_val or not d_val:
                            continue
                        sym_dates.setdefault(str(s_val), set()).add(str(d_val))
                        if min_date is None or str(d_val) < min_date:
                            min_date = str(d_val)
                        if max_date is None or str(d_val) > max_date:
                            max_date = str(d_val)
                elif date_col and group_rows > 0:
                    rng_df = lf.select(
                        pl.col(date_col).cast(pl.String).str.slice(0, 10).min().alias("d_min"),
                        pl.col(date_col).cast(pl.String).str.slice(0, 10).max().alias("d_max"),
                    ).collect()
                    if rng_df.height > 0:
                        min_date = rng_df.item(0, 0)
                        max_date = rng_df.item(0, 1)
            except Exception as exc:
                scan_errors += 1
                logger.warning("Storage inventory scan failed for (%s, %s): %s", mkt, tf, exc)

            group_symbols = sorted(sym_dates.keys())
            all_symbols.update(group_symbols)

            gaps: List[Dict[str, Any]] = []
            for sym in group_symbols:
                gaps.extend(self._detect_missing_day_gaps(mkt, sym, sorted(sym_dates[sym])))

            missing_days_total = sum(int(g["missing_days"]) for g in gaps)
            total_file_count += group_files
            total_bytes += group_bytes
            total_rows += group_rows
            total_gap_count += len(gaps)

            groups.append(
                {
                    "market": mkt,
                    "timeframe": tf,
                    "interval": tf,
                    "file_count": group_files,
                    "total_bytes": group_bytes,
                    "row_count": group_rows,
                    "symbol_count": len(group_symbols),
                    "symbols": group_symbols,
                    "date_min": min_date,
                    "date_max": max_date,
                    "date_range": {"start": min_date, "end": max_date},
                    "missing_day_gap_count": len(gaps),
                    "missing_days_total": missing_days_total,
                    "missing_day_gaps": gaps,
                }
            )

        return {
            "root": str(root),
            "scan_errors": scan_errors,
            "scanned_at_utc": _to_rfc3339_utc(datetime.now(timezone.utc)),
            "engine": "polars",
            "total_file_count": total_file_count,
            "total_bytes": total_bytes,
            "total_rows": total_rows,
            "total_symbols": len(all_symbols),
            "archive_file_count": archive_file_count,
            "archive_total_bytes": archive_total_bytes,
            "missing_day_gap_count": total_gap_count,
            "groups": groups,
        }


local_market_store = LocalMarketStore()
