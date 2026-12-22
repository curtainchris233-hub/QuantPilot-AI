"""SQLite FTS5 indexing, matching and status for offline search."""

from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# SQLite FTS5 Offline Global Search Index Helpers (ADR-04)
# ---------------------------------------------------------------------------

FTS5_TABLE_NAME = "v2_global_search_fts"
FTS5_CREATE_TABLE_SQL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS v2_global_search_fts "
    "USING fts5("
    "entity_type UNINDEXED, "
    "entity_id UNINDEXED, "
    "title, "
    "subtitle, "
    "keywords, "
    "tokenize='unicode61'"
    ")"
)

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_FTS5_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_FTS5_STATE_LOCK = threading.RLock()
_FTS5_SYNC_STATE: Dict[str, Tuple[str, int]] = {}


def _contains_cjk(text_val: str) -> bool:
    return bool(_CJK_CHAR_RE.search(text_val or ""))


def _build_fts5_match_expr(raw_query: str) -> Optional[str]:
    """Build a safe SQLite FTS5 prefix MATCH expression (`\"term\"* ...`) from user input."""
    tokens = _FTS5_TOKEN_RE.findall(str(raw_query or "").lower())
    if not tokens:
        return None
    deduped: List[str] = []
    seen: set[str] = set()
    for tok in tokens:
        clean = tok.replace('"', "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        deduped.append(clean)
        if len(deduped) >= 12:
            break
    if not deduped:
        return None
    return " ".join(f'"{tok}"*' for tok in deduped)


def _exec_sqlite(conn: Any, sql: str, params: Any = None) -> Any:
    """Execute SQL on either a SQLAlchemy Connection or raw sqlite3.Connection."""
    if hasattr(conn, "exec_driver_sql"):
        return conn.exec_driver_sql(sql, params) if params is not None else conn.exec_driver_sql(sql)
    return conn.execute(sql, params) if params is not None else conn.execute(sql)


def _exec_sqlite_many(conn: Any, sql: str, rows: Sequence[Tuple[str, str, str, str, str]]) -> None:
    if not rows:
        return
    if hasattr(conn, "exec_driver_sql"):
        conn.exec_driver_sql(sql, list(rows))
    else:
        conn.executemany(sql, list(rows))


def _sqlite_fts5_supported(conn: Any) -> bool:
    try:
        row = _exec_sqlite(conn, "SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()
        return bool(row and int(row[0]) == 1)
    except Exception:
        return False


def _sqlite_table_exists(conn: Any, table_name: str) -> bool:
    try:
        row = _exec_sqlite(
            conn,
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
            (table_name,),
        ).fetchone()
        return row is not None
    except Exception:
        return False


def _fts5_conn_cache_key(conn: Any) -> str:
    try:
        rows = _exec_sqlite(conn, "PRAGMA database_list").fetchall()
        for row in rows:
            if str(row[1]).lower() == "main":
                file_path = str(row[2] or "").strip()
                if file_path:
                    return f"file:{Path(file_path).resolve()}"
    except Exception:
        pass
    return f"mem:{id(conn)}"


def _extract_fts5_rows(
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> List[Tuple[str, str, str, str, str]]:
    rows: List[Tuple[str, str, str, str, str]] = []
    groups = (
        ("symbol", symbols_docs),
        ("theme", theme_docs),
        ("strategy", strategy_docs),
        ("hypothesis", hypothesis_docs),
        ("command", command_docs),
    )
    for entity_type, docs in groups:
        for doc in docs:
            rows.append(
                (
                    entity_type,
                    str(doc.get("entity_id") or ""),
                    str(doc.get("title") or ""),
                    str(doc.get("subtitle") or ""),
                    str(doc.get("keywords") or ""),
                )
            )
    return rows


def _compute_fts5_docs_fingerprint(
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> str:
    h = hashlib.sha256()
    for etype, eid, title, subtitle, keywords in _extract_fts5_rows(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    ):
        h.update(f"{etype}|{eid}|{title}|{subtitle}|{keywords}\n".encode("utf-8"))
    return h.hexdigest()


def _ensure_and_sync_fts5_index(
    conn: Any,
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Create `v2_global_search_fts` if supported and refresh only when entity fingerprint changes."""
    if not _sqlite_fts5_supported(conn):
        return {
            "ready": False,
            "rebuilt": False,
            "fingerprint": None,
            "indexed_rows": 0,
        }

    fingerprint = _compute_fts5_docs_fingerprint(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    )
    cache_key = _fts5_conn_cache_key(conn)
    table_exists = _sqlite_table_exists(conn, FTS5_TABLE_NAME)

    with _FTS5_STATE_LOCK:
        cached = _FTS5_SYNC_STATE.get(cache_key)
        if table_exists and cached is not None and cached[0] == fingerprint:
            return {
                "ready": True,
                "rebuilt": False,
                "fingerprint": fingerprint,
                "indexed_rows": cached[1],
            }

    if not table_exists:
        _exec_sqlite(conn, FTS5_CREATE_TABLE_SQL)

    rows = _extract_fts5_rows(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    )
    _exec_sqlite(conn, f"DELETE FROM {FTS5_TABLE_NAME}")
    _exec_sqlite_many(
        conn,
        f"INSERT INTO {FTS5_TABLE_NAME} (entity_type, entity_id, title, subtitle, keywords) "
        "VALUES (?, ?, ?, ?, ?)",
        rows,
    )

    with _FTS5_STATE_LOCK:
        if len(_FTS5_SYNC_STATE) > 256:
            _FTS5_SYNC_STATE.clear()
        _FTS5_SYNC_STATE[cache_key] = (fingerprint, len(rows))

    return {
        "ready": True,
        "rebuilt": True,
        "fingerprint": fingerprint,
        "indexed_rows": len(rows),
    }


def _query_fts5_matches(
    conn: Any,
    match_expr: str,
    *,
    limit: int = 200,
) -> Dict[Tuple[str, str], float]:
    rows = _exec_sqlite(
        conn,
        f"SELECT entity_type, entity_id, bm25({FTS5_TABLE_NAME}) AS score "
        f"FROM {FTS5_TABLE_NAME} "
        f"WHERE {FTS5_TABLE_NAME} MATCH ? "
        "ORDER BY score ASC LIMIT ?",
        (match_expr, int(limit)),
    ).fetchall()
    hits: Dict[Tuple[str, str], float] = {}
    for etype, eid, score in rows:
        key = (str(etype), str(eid))
        val = float(score) if score is not None else 0.0
        if key not in hits or val < hits[key]:
            hits[key] = val
    return hits


def get_fts5_status(target_engine: Optional[Any] = None) -> Dict[str, Any]:
    """Inspect SQLite FTS5 virtual table existence, row count, and sync fingerprint."""
    eng = target_engine
    if eng is None:
        import database

        eng = database.engine

    dialect_name = str(getattr(eng.dialect, "name", "unknown") or "unknown").lower()
    if dialect_name != "sqlite":
        return {
            "dialect": dialect_name,
            "fts5_supported": False,
            "table_name": FTS5_TABLE_NAME,
            "table_exists": False,
            "indexed_rows": 0,
            "fingerprint": None,
            "tokenizer": "unicode61",
        }

    with eng.connect() as conn:
        supported = _sqlite_fts5_supported(conn)
        exists = _sqlite_table_exists(conn, FTS5_TABLE_NAME) if supported else False
        indexed_rows = 0
        if exists:
            row = _exec_sqlite(conn, f"SELECT COUNT(*) FROM {FTS5_TABLE_NAME}").fetchone()
            indexed_rows = int(row[0]) if row and row[0] is not None else 0
        cache_key = _fts5_conn_cache_key(conn)
        with _FTS5_STATE_LOCK:
            cached = _FTS5_SYNC_STATE.get(cache_key)
        return {
            "dialect": dialect_name,
            "fts5_supported": supported,
            "table_name": FTS5_TABLE_NAME,
            "table_exists": exists,
            "indexed_rows": indexed_rows,
            "fingerprint": cached[0] if cached is not None else None,
            "tokenizer": "unicode61",
        }
