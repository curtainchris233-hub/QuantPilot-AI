"""Local workbench dependencies, snapshot access and service provider."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session

from data_gateway.health import DataHealth
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from jobs.runner import local_job_manager
from models.local_job import LocalResearchJob
from models.market_manifest import ParquetSnapshotManifest
from services.status_cache import TtlStatusCache
from storage.local_market_store import LocalMarketStore, local_market_store

from .brief import BriefMixin
from .catalog import _SCAN_COLUMNS
from .data_manager import DataManagerMixin
from .discovery import DiscoveryMixin
from .market_analysis import _finite_float
from .search_index import get_fts5_status

logger = logging.getLogger("services.v2_workbench_service")

# ---------------------------------------------------------------------------
# V2 Workbench Service
# ---------------------------------------------------------------------------


class V2WorkbenchService(BriefMixin, DiscoveryMixin, DataManagerMixin):
    """Offline-first service powering QuantPilot AI 2.0 Workbench & Data Manager APIs."""

    def __init__(
        self,
        *,
        market_store: Optional[LocalMarketStore] = None,
        session_factory: Optional[Callable[[], Session]] = None,
        engine: Optional[Any] = None,
        job_manager: Optional[Any] = None,
    ) -> None:
        self._market_store = market_store
        self._session_factory = session_factory
        self._engine = engine
        self._job_manager = job_manager
        self.storage_cache = TtlStatusCache(self._collect_storage, ttl_seconds=15)
        self.data_health = DataHealth(self._get_store, self._open_session)
        self._search_cache_lock = threading.RLock()
        self._search_quote_cache: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._fts5_ready_engine_id: Optional[int] = None
        self._fts5_ready_fingerprint: Optional[str] = None

    def get_fts5_status(self) -> Dict[str, Any]:
        """Return SQLite FTS5 index status for this workbench service's bound engine."""
        return get_fts5_status(self._get_engine())

    def _get_store(self) -> LocalMarketStore:
        return self._market_store if self._market_store is not None else local_market_store

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        import database

        return database.engine

    def _open_session(self) -> Session:
        if self._session_factory is not None:
            return self._session_factory()
        import database

        return database.SessionLocal()

    def _get_job_manager(self) -> Any:
        return self._job_manager if self._job_manager is not None else local_job_manager

    def _existing_tables(self) -> set[str]:
        eng = self._get_engine()
        try:
            if getattr(eng.dialect, "name", "") == "sqlite":
                with eng.connect() as conn:
                    rows = conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    ).fetchall()
                return {str(r[0]) for r in rows}
            return set(sa_inspect(eng).get_table_names())
        except Exception as exc:
            logger.debug("Table inspection skipped: %s", exc)
            return set()

    def _ensure_jobs_table(self) -> None:
        eng = self._get_engine()
        LocalResearchJob.__table__.create(bind=eng, checkfirst=True)

    def _discover_local_manifest_entries(
        self,
        interval: str = "1d",
        *,
        tables: Optional[set[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Read latest local ParquetSnapshotManifest metadata keyed by canonical symbol."""
        existing = tables if tables is not None else self._existing_tables()
        if "parquet_snapshot_manifests" not in existing:
            return {}
        db = self._open_session()
        try:
            rows = (
                db.query(ParquetSnapshotManifest)
                .filter(
                    ParquetSnapshotManifest.interval == interval,
                    ParquetSnapshotManifest.is_latest.is_(True),
                )
                .order_by(ParquetSnapshotManifest.id.desc())
                .all()
            )
            out: Dict[str, Dict[str, Any]] = {}
            for row in rows:
                sym = str(row.symbol or "").strip().upper()
                if not sym or sym in out:
                    continue
                part_files: List[str] = []
                try:
                    part_files = list(json.loads(row.partition_files_json or "[]"))
                except Exception:
                    part_files = []
                out[sym] = {
                    "symbol": sym,
                    "market": str(row.market or "US").upper(),
                    "source_id": str(row.source_id or "local_parquet"),
                    "snapshot_sha256": str(row.snapshot_sha256 or ""),
                    "row_count": int(row.row_count or 0),
                    "bar_end_utc": row.bar_end_utc,
                    "partition_files": part_files,
                    "immutable_snapshot_relpath": row.immutable_snapshot_relpath,
                }
            return out
        finally:
            db.close()

    def _load_closed_bars_map(
        self,
        symbols: Sequence[str],
        *,
        timeframe: str = "1d",
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Batch-load closed bars for `symbols` from LocalMarketStore using Polars pushdown."""
        cleaned: List[str] = []
        seen: set[str] = set()
        for s in symbols:
            tok = str(s or "").strip().upper()
            if not tok or tok in seen:
                continue
            try:
                canon = resolve_symbol_identity(tok)["canonical"]
            except InvalidSymbolError:
                continue
            if canon not in seen:
                seen.add(canon)
                cleaned.append(canon)
        if not cleaned:
            return {}

        store = self._get_store()
        bars_map: Dict[str, List[Dict[str, Any]]] = {}
        try:
            for chunk in store.scan_symbols_chunked(
                cleaned,
                timeframe=timeframe,
                chunk_size=100,
                adjustment=None,
                source_id=None,
                columns=_SCAN_COLUMNS,
                closed_only=True,
                include_user_imported=True,
                as_polars=False,
            ):
                for sym, rows in (chunk.get("bars_by_symbol") or {}).items():
                    if rows:
                        bars_map[str(sym).upper()] = list(rows)
        except Exception as exc:
            logger.warning("LocalMarketStore chunked scan failed: %s", exc)
        return bars_map

    def _quick_last_price_for_symbol(
        self,
        symbol: str,
        manifest_entry: Mapping[str, Any],
    ) -> Dict[str, Optional[float | str]]:
        """Fast cached lookup of latest closed price & 1-bar change_pct for <=15ms search."""
        store = self._get_store()
        root = store.resolve_parquet_root()
        sha = str(manifest_entry.get("snapshot_sha256") or "")
        cache_key = (str(root), symbol, sha)
        with self._search_cache_lock:
            cached = self._search_quote_cache.get(cache_key)
            if cached is not None:
                return dict(cached)

        part_files = list(manifest_entry.get("partition_files") or [])
        target_files: List[Path] = []
        for rel in sorted(part_files):
            p = root / rel
            if p.is_file():
                target_files.append(p)
        if not target_files and manifest_entry.get("immutable_snapshot_relpath"):
            imm = root / str(manifest_entry["immutable_snapshot_relpath"])
            if imm.is_file():
                target_files.append(imm)

        # Read at most the last 2 year partitions (always covers the last 2 closed bars)
        if len(target_files) > 2:
            target_files = target_files[-2:]

        result: Dict[str, Optional[float | str]] = {
            "price": None,
            "change_pct": None,
            "as_of_date": None,
        }
        if target_files:
            try:
                rows = store._polars_select(
                    target_files,
                    columns=["session_date", "close", "closed"],
                )
                closed = [
                    r
                    for r in rows
                    if r.get("closed") is not False and _finite_float(r.get("close")) is not None
                ]
                if closed:
                    last_c = _finite_float(closed[-1]["close"], 4)
                    prev_c = _finite_float(closed[-2]["close"], 4) if len(closed) >= 2 else None
                    chg = (
                        round(((last_c - prev_c) / prev_c) * 100.0, 2)
                        if (last_c is not None and prev_c is not None and prev_c > 0.0)
                        else None
                    )
                    result = {
                        "price": last_c,
                        "change_pct": chg,
                        "as_of_date": str(closed[-1].get("session_date") or "")[:10] or None,
                    }
            except Exception as exc:
                logger.debug("Quick price lookup failed for %s: %s", symbol, exc)

        with self._search_cache_lock:
            if len(self._search_quote_cache) > 2048:
                self._search_quote_cache.clear()
            self._search_quote_cache[cache_key] = dict(result)
        return result


_default_service = V2WorkbenchService()


def get_v2_workbench_service() -> V2WorkbenchService:
    """FastAPI dependency provider for V2WorkbenchService (overridable in isolated tests)."""
    return _default_service
