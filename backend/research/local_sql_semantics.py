"""Bounded SQLite research reads, authorized against the same snapshot as the catalog."""

from contextlib import closing, contextmanager
import math
from pathlib import Path
import re
import sqlite3
import time

from research.ollama_guard import _FRED_SOURCE_TOKENS

FRED_BLOCKED = "FRED_BLOCKED_COMPLIANCE"
MAX_ROWS = 500
_REFERENCE = {"execution_mode": "reference_only", "reference_only": True, "live_execution_impact": False}
_SENSITIVE = re.compile(
    r"vault|secret|token|credential|api[_ -]?key|alembic_version|password|passwd|ciphertext|"
    r"encrypted|private[_ -]?key|app_settings|service_connections|webhook|authorization|^sqlite_", re.I
)
_METADATA = re.compile(r"source|provider|series|origin|dataset|provenance|license|copyright|scope|tag|metadata|json|vendor|compliance", re.I)
_FORBIDDEN = re.compile(
    r"\b(?:insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|replace|load_extension|"
    r"reindex|analyze|returning|explain|transaction|commit|rollback)\b", re.I
)
_FUNCTIONS = frozenset(
    "abs avg cast coalesce count date datetime dense_rank first_value ifnull iif instr julianday lag last_value "
    "lead length like lower ltrim max min nullif rank round row_number rtrim strftime substr substring sum "
    "time total trim typeof unixepoch upper".split()
)


class QueryRejected(ValueError):
    """Safe error codes only. Never echo SQL, local paths or data."""


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def validate_read_only_sql(sql: str) -> str:
    """Lexical preflight. The SQLite authorizer below controls actual object access."""
    sql = sql.strip()
    if any(token in sql.casefold() for token in _FRED_SOURCE_TOKENS):
        raise QueryRejected(FRED_BLOCKED)
    if len(sql) > 8192 or any(mark in sql for mark in (";", "\0", "--", "/*")):
        raise QueryRejected("SINGLE_SELECT_REQUIRED")
    plain = re.sub(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|\[[^\]]*\]|\x60[^\x60]*\x60""", " ", sql)
    if not re.match(r"^(select|with)\b", sql, re.I) or _FORBIDDEN.search(plain):
        raise QueryRejected("SINGLE_SELECT_REQUIRED")
    if _SENSITIVE.search(sql):
        raise QueryRejected("SQL_ACCESS_DENIED")
    depth = 0
    for token in re.findall(r"\b(?:select|values)\b|[()]", plain.lower()):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif depth == 0 and token == "select":
            return sql
        elif depth == 0:
            break
    raise QueryRejected("SINGLE_SELECT_REQUIRED")


@contextmanager
def _snapshot(db_path, timeout):
    deadline = time.monotonic() + timeout
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=timeout, cached_statements=0)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
            db.set_progress_handler(lambda: time.monotonic() >= deadline, 500)
            db.execute("BEGIN")
            yield db
    except sqlite3.Error as exc:
        if time.monotonic() >= deadline or getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
            raise QueryRejected("QUERY_TIMEOUT") from exc
        raise QueryRejected("LOCAL_SQL_UNAVAILABLE") from exc


def _restricted(db, table, columns):
    """Deny a mixed table as a whole, before projection, joins or aggregation."""
    if any(tok in name.casefold() for name in [table, *columns] for tok in _FRED_SOURCE_TOKENS):
        return True
    predicates = []
    for name in columns:
        col = _quote(name)
        if name.lower() in {"ai_training_allowed", "ml_allowed", "ai_allowed"}:
            predicates.append(f"coalesce(lower({col}), '') NOT IN ('1','true')")
        elif _METADATA.search(name):
            text = f"lower(cast({col} AS text))"
            predicates.extend(f"instr({text}, '{tok}')" for tok in _FRED_SOURCE_TOKENS)
            if re.search("json|metadata|tag|compliance|copyright|scope|license", name, re.I):
                predicates.extend((
                    f"instr({text}, 'third_party_restricted')",
                    f"instr({text}, 'local_non_training_only')",
                    f"replace({text}, ' ', '') LIKE '%ai_training_allowed%:false%'",
                    f"replace({text}, ' ', '') LIKE '%ai_training_allowed%:0%'",
                ))
    if not predicates:
        return False
    query = f"SELECT 1 FROM main.{_quote(table)} WHERE " + " OR ".join(predicates) + " LIMIT 1"
    return db.execute(query).fetchone() is not None


def _schema(db):
    # Skip views, virtual and shadow tables. Generated/hidden columns absent
    # from table_info never enter the authorizer's allowlist.
    tables, blocked = {}, set()
    ordinary = {r[1] for r in db.execute("PRAGMA main.table_list") if r[2] == "table"}
    for (table,) in db.execute("SELECT name FROM main.sqlite_master WHERE type='table' ORDER BY name"):
        if table not in ordinary or _SENSITIVE.search(table):
            continue
        columns = [r[1] for r in db.execute(f"PRAGMA main.table_info({_quote(table)})")]
        if any(_SENSITIVE.search(c) for c in columns):
            continue
        if _restricted(db, table, columns):
            blocked.add(table)
        tables[table] = columns

    # Normalized stores may keep provenance only on the series/dataset
    # registry. Propagate the restriction even for a query with no JOIN.
    links = {}
    for child in tables:
        links[child] = {r[2].casefold() for r in db.execute(f"PRAGMA main.foreign_key_list({_quote(child)})")}
    pending = list(blocked)
    while pending:
        parent = pending.pop()
        parent_keys = {c.casefold() for c in tables[parent]} & {"series_id", "dataset_id"}
        for child, columns in tables.items():
            if child in blocked:
                continue
            shared = parent_keys.intersection(c.casefold() for c in columns)
            if parent.casefold() in links[child] or any(
                db.execute(
                    f"SELECT 1 FROM main.{_quote(child)} WHERE {_quote(key)} IN "
                    f"(SELECT {_quote(key)} FROM main.{_quote(parent)}) LIMIT 1"
                ).fetchone()
                for key in shared
            ):
                blocked.add(child)
                pending.append(child)
    return {k: v for k, v in tables.items() if k not in blocked}, blocked


def build_semantic_catalog(db_path, *, timeout: float = 2.0) -> dict:
    with _snapshot(db_path, timeout) as db:
        tables, blocked = _schema(db)
        return {
            **_REFERENCE, "tables": tables, "fred_blocked": True,
            "compliance_code": FRED_BLOCKED, "restricted_table_count": len(blocked), "row_cap": MAX_ROWS,
        }


def execute_read_only_query(db_path, sql: str, *, limit: int = MAX_ROWS, timeout: float = 2.0) -> dict:
    statement = validate_read_only_sql(sql)
    cap = min(MAX_ROWS, max(1, int(limit)))
    with _snapshot(db_path, timeout) as db:
        tables, blocked = _schema(db)
        reason = "SQL_ACCESS_DENIED"

        def authorize(action, obj, field, schema, origin):
            nonlocal reason
            if action == sqlite3.SQLITE_SELECT:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and (field or "").lower() in _FUNCTIONS:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ:
                if obj in blocked:
                    reason = FRED_BLOCKED
                elif schema in ("main", None) and obj in tables and (field == "" or field in tables[obj]):
                    return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 128)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
        try:
            cursor = db.execute(f"SELECT * FROM (\n{statement}\n) LIMIT ?", (cap,))
            columns = [item[0] for item in cursor.description]
            rows = []
            size = 0
            for record in cursor:
                if len(rows) >= cap:
                    break
                for cell in record:
                    if isinstance(cell, bytes) or (isinstance(cell, float) and not math.isfinite(cell)):
                        raise QueryRejected("UNSUPPORTED_SQL_VALUE")
                    size += len(cell.encode()) if isinstance(cell, str) else 8
                if size > 4_000_000:
                    raise QueryRejected("QUERY_RESULT_TOO_LARGE")
                rows.append(dict(zip(columns, record, strict=True)))
        except sqlite3.Error as exc:
            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
                raise
            raise QueryRejected(reason) from exc
        return {**_REFERENCE, "columns": columns, "rows": rows, "row_count": len(rows), "row_cap": cap}
