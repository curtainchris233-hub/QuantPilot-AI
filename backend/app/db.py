"""Dual-mode persistence layer supporting SQLite (zero-config default) and
PostgreSQL + TimescaleDB.

Provides clean relational + time-series tables for:
- ohlcv_bars (incremental K-line storage with data provenance)
- fundamentals_snapshots (cached real fundamental snapshots with provenance)
- score_history (historical 3D scores + factor breakdowns for backtest/audit)
- signals & signal_audit_log (L1/L2/L3 signals, trade plans, lifecycle audit)
- watchlist (candidate stock pool symbols — never stores fake prices)
- system_settings (custom 3D weights, decision matrix thresholds, LLM config)
- scheduler_logs (incremental sync telemetry & retry alerts)
- backtest_runs (persisted strategy lab runs)
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from app.config import settings

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DEFAULT_WATCHLIST: List[Tuple[str, str, str, str]] = [
    ("NVDA", "us_equity", "NVIDIA Corp.", "Technology"),
    ("MSFT", "us_equity", "Microsoft Corp.", "Technology"),
    ("AAPL", "us_equity", "Apple Inc.", "Technology"),
    ("GOOGL", "us_equity", "Alphabet Inc.", "Communication Services"),
    ("AMZN", "us_equity", "Amazon.com Inc.", "Consumer Cyclical"),
    ("0700.HK", "hk_equity", "Tencent Holdings", "Communication Services"),
    ("600519.SH", "a_share", "Kweichow Moutai", "Consumer Defensive"),
]


class DualModeDatabase:
    """Unified SQL interface over SQLite (WAL) and PostgreSQL / TimescaleDB."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.is_postgres = database_url.startswith(("postgresql://", "postgres://"))
        self._sqlite_lock = threading.RLock()
        self._sqlite_path: Optional[Path] = None

        if not self.is_postgres:
            raw_path = database_url.replace("sqlite:///", "", 1)
            self._sqlite_path = Path(raw_path).resolve()
            self._sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def engine_name(self) -> str:
        return "postgresql_timescaledb" if self.is_postgres else "sqlite_wal"

    def _adapt_sql(self, sql: str) -> str:
        if self.is_postgres:
            return sql.replace("?", "%s")
        return sql

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.is_postgres:
            import psycopg
            from psycopg.rows import dict_row

            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            assert self._sqlite_path is not None
            with self._sqlite_lock:
                conn = sqlite3.connect(str(self._sqlite_path), timeout=30.0, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA foreign_keys=ON;")
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        adapted = self._adapt_sql(sql)
        with self.connect() as conn:
            cur = conn.cursor()
            cur.execute(adapted, tuple(params))
            return cur.rowcount

    def executemany(self, sql: str, seq_of_params: Sequence[Sequence[Any]]) -> int:
        if not seq_of_params:
            return 0
        adapted = self._adapt_sql(sql)
        with self.connect() as conn:
            cur = conn.cursor()
            cur.executemany(adapted, [tuple(p) for p in seq_of_params])
            return cur.rowcount

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        adapted = self._adapt_sql(sql)
        with self.connect() as conn:
            cur = conn.cursor()
            cur.execute(adapted, tuple(params))
            rows = cur.fetchall()
            return [dict(r) for r in rows]

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        adapted = self._adapt_sql(sql)
        with self.connect() as conn:
            cur = conn.cursor()
            cur.execute(adapted, tuple(params))
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def init_schema(self) -> None:
        id_pk = "BIGSERIAL PRIMARY KEY" if self.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        statements = [
            """
            CREATE TABLE IF NOT EXISTS ohlcv_bars (
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL,
                bar_date TEXT NOT NULL,
                open DOUBLE PRECISION NOT NULL,
                high DOUBLE PRECISION NOT NULL,
                low DOUBLE PRECISION NOT NULL,
                close DOUBLE PRECISION NOT NULL,
                volume DOUBLE PRECISION NOT NULL,
                source TEXT NOT NULL,
                market_tz TEXT NOT NULL,
                currency TEXT NOT NULL,
                quality_status TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (symbol, interval, bar_date)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol_interval ON ohlcv_bars(symbol, interval, bar_date)",
            """
            CREATE TABLE IF NOT EXISTS fundamentals_snapshots (
                symbol TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL,
                market_tz TEXT NOT NULL,
                quality_status TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS score_history (
                id {id_pk},
                symbol TEXT NOT NULL,
                market TEXT NOT NULL,
                investment_score DOUBLE PRECISION NOT NULL,
                timing_score DOUBLE PRECISION NOT NULL,
                risk_score DOUBLE PRECISION NOT NULL,
                signal_level TEXT NOT NULL,
                decision_label TEXT NOT NULL,
                breakdown_json TEXT NOT NULL,
                weights_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_score_history_symbol ON score_history(symbol, recorded_at)",
            f"""
            CREATE TABLE IF NOT EXISTS signals (
                id {id_pk},
                symbol TEXT NOT NULL,
                market TEXT NOT NULL,
                signal_level TEXT NOT NULL,
                title TEXT NOT NULL,
                decision_label TEXT NOT NULL,
                status TEXT NOT NULL,
                investment_score DOUBLE PRECISION NOT NULL,
                timing_score DOUBLE PRECISION NOT NULL,
                risk_score DOUBLE PRECISION NOT NULL,
                trade_plan_json TEXT,
                trigger_reason TEXT NOT NULL,
                dedup_key TEXT NOT NULL,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                confirmed_at TEXT,
                executed_at TEXT,
                reviewed_at TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_signals_level_status ON signals(signal_level, status, created_at)",
            f"""
            CREATE TABLE IF NOT EXISTS signal_audit_log (
                id {id_pk},
                signal_id INTEGER NOT NULL,
                prev_status TEXT NOT NULL,
                new_status TEXT NOT NULL,
                actor TEXT NOT NULL,
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                symbol TEXT PRIMARY KEY,
                market TEXT NOT NULL,
                name TEXT NOT NULL,
                sector TEXT NOT NULL,
                notes TEXT DEFAULT '',
                added_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS system_settings (
                setting_key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS scheduler_logs (
                id {id_pk},
                job_name TEXT NOT NULL,
                status TEXT NOT NULL,
                symbols_updated INTEGER NOT NULL,
                bars_inserted INTEGER NOT NULL,
                duration_ms INTEGER NOT NULL,
                error_message TEXT DEFAULT '',
                executed_at TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS backtest_runs (
                id {id_pk},
                strategy_id TEXT NOT NULL,
                symbols_json TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                status TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ]

        with self.connect() as conn:
            cur = conn.cursor()
            for stmt in statements:
                cur.execute(stmt)
            if self.is_postgres:
                try:
                    cur.execute("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;")
                except Exception as exc:
                    logger.info("TimescaleDB extension optional skip (%s)", exc)

        self._seed_watchlist_if_empty()

    def _seed_watchlist_if_empty(self) -> None:
        existing = self.fetchone("SELECT COUNT(*) AS cnt FROM watchlist")
        if existing and int(existing["cnt"]) > 0:
            return
        now = utc_now_iso()
        if self.is_postgres:
            sql = """
                INSERT INTO watchlist (symbol, market, name, sector, notes, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (symbol) DO NOTHING
            """
        else:
            sql = """
                INSERT OR IGNORE INTO watchlist (symbol, market, name, sector, notes, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """
        self.executemany(
            sql,
            [(sym, mkt, name, sec, "Default Core Pool", now) for sym, mkt, name, sec in DEFAULT_WATCHLIST],
        )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.fetchone("SELECT value_json FROM system_settings WHERE setting_key = ?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except Exception:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        now = utc_now_iso()
        payload = json.dumps(value, ensure_ascii=False)
        if self.is_postgres:
            sql = """
                INSERT INTO system_settings (setting_key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (setting_key) DO UPDATE
                SET value_json = EXCLUDED.value_json, updated_at = EXCLUDED.updated_at
            """
        else:
            sql = """
                INSERT INTO system_settings (setting_key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE
                SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """
        self.execute(sql, (key, payload, now))

    def diagnostics(self) -> Dict[str, Any]:
        counts = {}
        for tbl in ("ohlcv_bars", "score_history", "signals", "watchlist", "scheduler_logs", "backtest_runs"):
            row = self.fetchone(f"SELECT COUNT(*) AS cnt FROM {tbl}")
            counts[tbl] = int(row["cnt"]) if row else 0
        size_bytes = None
        if self._sqlite_path and self._sqlite_path.exists():
            size_bytes = self._sqlite_path.stat().st_size
        return {
            "engine": self.engine_name,
            "is_postgres": self.is_postgres,
            "sqlite_file_bytes": size_bytes,
            "table_counts": counts,
        }


db = DualModeDatabase(settings.database_url)
