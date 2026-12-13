from datetime import datetime, timezone
import hashlib
import importlib
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool

from config import (
    BASE_DIR,
    _is_default_repo_sqlite_url,
    configure_local_file_logging,
    get_backups_dir,
    get_sqlite_db_path,
    resolve_user_data_dir,
    settings,
    sqlite_url_for_path,
)

logger = logging.getLogger(__name__)


def _attach_sqlite_pragmas(target_engine: Any) -> None:
    @event.listens_for(target_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=30000")
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
        finally:
            cursor.close()


def _normalize_database_url(database_url: str) -> str:
    """Normalize PostgreSQL URLs across Neon/Railway/Render/HF Spaces.

    Rewrites legacy ``postgres://`` and bare ``postgresql://`` (which SQLAlchemy 2.1+
    maps to psycopg v3 by default) to ``postgresql+psycopg2://`` so our declared
    ``psycopg2-binary`` driver is always selected, and removes libpq
    ``channel_binding`` query parameters while preserving ``sslmode=require``.
    """
    cleaned = str(database_url or "").strip()
    if not cleaned:
        return cleaned
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql+psycopg2://" + cleaned[len("postgres://") :]
    elif cleaned.startswith("postgresql://"):
        cleaned = "postgresql+psycopg2://" + cleaned[len("postgresql://") :]
    if not cleaned.startswith("postgresql"):
        return cleaned
    parts = urlsplit(cleaned)
    if not parts.query:
        return cleaned
    filtered = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.strip().lower() != "channel_binding"
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), parts.fragment))


_WRITE_SQL_PREFIXES = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "CREATE",
    "ALTER",
    "DROP",
    "TRUNCATE",
    "MERGE",
    "REPLACE",
    "GRANT",
    "REVOKE",
    "VACUUM",
    "REINDEX",
)


def is_db_read_only_guard_enabled() -> bool:
    return os.environ.get("QP_DB_READ_ONLY_GUARD", "").strip().lower() in ("1", "true", "yes")


def _assert_read_only_sql(statement: str) -> None:
    import re as _re

    stmt = (statement or "").lstrip()
    while stmt.startswith("--") or stmt.startswith("/*"):
        if stmt.startswith("--"):
            nl = stmt.find("\n")
            stmt = "" if nl == -1 else stmt[nl + 1 :].lstrip()
        else:
            end = stmt.find("*/")
            stmt = "" if end == -1 else stmt[end + 2 :].lstrip()
    first_word = stmt.split(None, 1)[0].upper() if stmt else ""
    if first_word in _WRITE_SQL_PREFIXES:
        raise RuntimeError(f"QP_DB_READ_ONLY_GUARD blocked {first_word} statement")
    if first_word == "WITH":
        # Guard against writable CTEs such as `WITH ... DELETE/INSERT/UPDATE ...`
        no_strings = _re.sub(r"'(?:''|[^'])*'", "''", stmt)
        m = _re.search(
            r"\b(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE|MERGE|GRANT|REVOKE)\b",
            no_strings,
            flags=_re.IGNORECASE,
        )
        if m:
            raise RuntimeError(f"QP_DB_READ_ONLY_GUARD blocked writable CTE ({m.group(1).upper()})")


def _attach_pg_read_only_guard(target_engine: Any) -> None:
    is_sqlite_eng = getattr(target_engine.dialect, "name", "") == "sqlite"

    @event.listens_for(target_engine, "connect")
    def _enforce_pg_read_only(dbapi_connection, _connection_record):
        set_session = getattr(dbapi_connection, "set_session", None)
        if callable(set_session):
            set_session(readonly=True)
            return
        cursor = dbapi_connection.cursor()
        try:
            if is_sqlite_eng:
                cursor.execute("PRAGMA query_only = ON")
            else:
                cursor.execute("SET default_transaction_read_only = on")
                dbapi_connection.commit()
        finally:
            cursor.close()

    @event.listens_for(target_engine, "before_cursor_execute")
    def _block_write_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        _assert_read_only_sql(statement)


def execute_pg_readonly_fetchone(sql_text: str, params: Optional[dict[str, Any]] = None) -> Optional[Tuple[Any, ...]]:
    """Execute one strictly read-only PostgreSQL query without paying SQLAlchemy cold dialect-init RTTs.

    - Reuses an existing checked-in connection from `engine.pool` when warm (`0ms` connect).
    - On a cold process (`checkedin() == 0`), opens a direct `psycopg2` connection with
      `autocommit=True` and `readonly=True` (when `QP_DB_READ_ONLY_GUARD` is enabled),
      avoiding SQLAlchemy's 4-RTT `dialect.initialize()` probe (~1.8s over WAN) while
      still performing a genuine cold TCP+TLS+SCRAM handshake.
    """
    if getattr(engine.dialect, "name", "") != "postgresql":
        return None
    _assert_read_only_sql(sql_text)
    ro_guard = is_db_read_only_guard_enabled()

    # Fast path: reuse warm pooled connection when already initialized
    checkedin_fn = getattr(engine.pool, "checkedin", None)
    if callable(checkedin_fn) and checkedin_fn() > 0:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            row = conn.execute(text(sql_text), params or {}).fetchone()
            return tuple(row) if row is not None else None

    # Cold path: direct psycopg2 connect with %(name)s parameter binding (0 dialect-init RTTs).
    # Pass default_transaction_read_only=on in startup options when ro_guard is active so we save
    # the extra SET SESSION round-trip over WAN while keeping PostgreSQL server-enforced read-only.
    import re as _re
    import psycopg2 as _psycopg2

    p_dict = params or {}
    pg_sql = _re.sub(
        r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)",
        lambda m: f"%({m.group(1)})s" if m.group(1) in p_dict else m.group(0),
        sql_text.replace("%", "%%"),
    )
    _, ckwargs = engine.dialect.create_connect_args(engine.url)
    conn_kwargs = dict(ckwargs)
    conn_kwargs.setdefault("connect_timeout", 10)
    used_startup_ro = False
    if ro_guard:
        existing_opts = str(conn_kwargs.get("options") or "").strip()
        ro_opt = "-c default_transaction_read_only=on"
        conn_kwargs["options"] = f"{existing_opts} {ro_opt}".strip() if existing_opts else ro_opt
        used_startup_ro = True
    try:
        raw = _psycopg2.connect(**conn_kwargs)
    except Exception:
        if not used_startup_ro:
            raise
        # Fallback for strict poolers rejecting startup options: connect normally & set_session
        fallback_kwargs = dict(ckwargs)
        fallback_kwargs.setdefault("connect_timeout", 10)
        raw = _psycopg2.connect(**fallback_kwargs)
        used_startup_ro = False
    try:
        if ro_guard and not used_startup_ro:
            raw.set_session(readonly=True, autocommit=True)
        else:
            raw.autocommit = True
        cur = raw.cursor()
        try:
            cur.execute(pg_sql, params or {})
            row = cur.fetchone()
            return tuple(row) if row is not None else None
        finally:
            cur.close()
    finally:
        raw.close()


def _create_configured_engine(database_url: str):
    database_url = _normalize_database_url(database_url)
    sqlite_mode = database_url.startswith("sqlite")
    c_args: dict[str, Any] = (
        {"check_same_thread": False, "timeout": 30}
        if sqlite_mode
        else {"connect_timeout": 10}
    )
    runtime_mode_val = str(os.environ.get("RUNTIME_MODE", getattr(settings, "RUNTIME_MODE", ""))).strip().lower()
    use_null_pool = (
        not sqlite_mode
        and (
            runtime_mode_val == "cloud"
            or os.environ.get("DB_USE_NULL_POOL", "").strip().lower() in ("1", "true", "yes")
        )
    )
    if sqlite_mode:
        extra_kwargs: dict[str, Any] = {}
    elif use_null_pool:
        # Cloud Serverless PG + App Sleeping: NullPool releases connections immediately
        # so Neon scales to zero between requests/cron ticks and stays under Free Tier CU-hours.
        extra_kwargs = {"poolclass": NullPool}
    else:
        # Local workstation / development against remote PostgreSQL (e.g., Neon WAN):
        # keep a small bounded pool recycled well below Neon's 5-min idle timeout so active
        # sessions reuse TCP+TLS+SCRAM handshakes instead of paying ~2s per query.
        is_neon = "neon.tech" in database_url.lower()
        extra_kwargs = {
            "pool_size": 5,
            "max_overflow": 5,
            "pool_pre_ping": not is_neon,
            "pool_recycle": 120 if is_neon else 300,
            "pool_timeout": 15,
        }
    eng = create_engine(
        database_url,
        connect_args=c_args,
        echo=False,
        future=True,
        **extra_kwargs,
    )
    if sqlite_mode:
        _attach_sqlite_pragmas(eng)
    elif is_db_read_only_guard_enabled():
        _attach_pg_read_only_guard(eng)
    return eng, sqlite_mode


def query_database_table_count(connection: Any, db_dialect: str) -> Optional[int]:
    """Return real base table count for SQLite or PostgreSQL; return None on query error (never spoof 0)."""
    try:
        dialect = str(db_dialect or "").strip().lower()
        if dialect == "sqlite":
            row = connection.exec_driver_sql(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()
            return int(row[0]) if row and row[0] is not None else None
        if dialect == "postgresql":
            row = connection.exec_driver_sql(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = COALESCE(current_schema(), 'public') "
                "AND table_type = 'BASE TABLE'"
            ).fetchone()
            return int(row[0]) if row and row[0] is not None else None
        return None
    except Exception as exc:
        logger.warning("Failed to query database table count (%s): %s", db_dialect, exc)
        return None


try:
    engine, is_sqlite = _create_configured_engine(settings.DATABASE_URL)
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base = declarative_base()
except Exception as e:
    logger.error(f"Database initialization error: {e}")
    raise


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _sqlite_path_from_engine(target_engine: Any) -> Optional[Path]:
    if target_engine is None or getattr(target_engine.dialect, "name", "") != "sqlite":
        return None
    db_name = getattr(target_engine.url, "database", None)
    if not db_name or db_name == ":memory:" or str(db_name).startswith("file::memory:"):
        return None
    return Path(str(db_name)).expanduser().resolve()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_sqlite_integrity(path: Path) -> None:
    try:
        conn = sqlite3.connect(str(path), timeout=30.0)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            if not row or str(row[0]).strip().lower() != "ok":
                raise ValueError(f"SQLite integrity_check failed for {path}: {row}")
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite integrity verification failed for {path}: {exc}") from exc


def backup_sqlite_before_migration(
    db_path: str | Path,
    backup_dir: Optional[str | Path] = None,
) -> Path:
    """Create a WAL-safe online SQLite backup + .sha256 sidecar before schema migration (A34)."""
    src = Path(db_path).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError(f"SQLite database file not found or empty: {src}")

    if backup_dir is not None:
        bdir = Path(backup_dir).expanduser().resolve()
    elif resolve_user_data_dir() is not None:
        bdir = get_backups_dir(ensure_dirs=True)
    else:
        bdir = (src.parent / "backups").resolve()
    bdir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    final_bak = bdir / f"{src.stem}.pre_migrate_{ts}.bak.db"
    tmp_bak = bdir / f".{src.stem}.pre_migrate_{ts}.bak.db.tmp"

    src_conn = sqlite3.connect(str(src), timeout=30.0)
    try:
        dst_conn = sqlite3.connect(str(tmp_bak), timeout=30.0)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    _verify_sqlite_integrity(tmp_bak)
    digest = _sha256_file(tmp_bak)
    os.replace(tmp_bak, final_bak)
    sidecar = Path(f"{final_bak}.sha256")
    sidecar.write_text(f"{digest}  {final_bak.name}\n", encoding="utf-8")
    return final_bak


def restore_sqlite_backup(
    backup_path: str | Path,
    db_path: str | Path,
    *,
    engine_to_dispose: Optional[Any] = None,
    require_checksum: bool = True,
) -> Path:
    """Verify SHA-256 + SQLite integrity, unlink stale WAL/SHM sidecars, and atomically restore DB (A34)."""
    bak = Path(backup_path).expanduser().resolve()
    dst = Path(db_path).expanduser().resolve()
    if not bak.is_file() or bak.stat().st_size == 0:
        raise FileNotFoundError(f"SQLite backup file not found or empty: {bak}")

    sidecar = Path(f"{bak}.sha256")
    if require_checksum and not sidecar.is_file():
        raise ValueError(f"Missing SQLite backup SHA-256 sidecar: {sidecar}")
    if sidecar.is_file():
        raw_sidecar = sidecar.read_text(encoding="utf-8").strip()
        if not raw_sidecar:
            raise ValueError(f"Empty SQLite backup SHA-256 sidecar: {sidecar}")
        recorded = raw_sidecar.split()
        expected_hash = recorded[0].lower() if recorded else ""
        actual_hash = _sha256_file(bak).lower()
        if len(expected_hash) != 64 or actual_hash != expected_hash:
            raise ValueError("SQLite backup SHA-256 verification failed")

    _verify_sqlite_integrity(bak)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_restore = dst.parent / f".{dst.name}.restore.tmp"
    shutil.copy2(bak, tmp_restore)
    with tmp_restore.open("rb") as f:
        os.fsync(f.fileno())

    if engine_to_dispose is not None:
        try:
            engine_to_dispose.dispose()
        except Exception:
            pass
    if _sqlite_path_from_engine(engine) == dst:
        try:
            engine.dispose()
        except Exception:
            pass

    for suffix in ("-wal", "-shm"):
        side_file = Path(f"{dst}{suffix}")
        try:
            side_file.unlink(missing_ok=True)
        except OSError:
            pass

    os.replace(tmp_restore, dst)
    _verify_sqlite_integrity(dst)
    return dst


def run_sqlite_migration_with_backup(
    target_engine: Optional[Any] = None,
    migration_fn: Optional[Callable[[Any], None]] = None,
    *,
    backup_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Run a migration callable against target_engine with automatic SQLite backup & rollback on failure."""
    eng = target_engine or engine
    sqlite_path = _sqlite_path_from_engine(eng)
    backup_path: Optional[Path] = None
    if sqlite_path is not None and sqlite_path.is_file() and sqlite_path.stat().st_size > 0:
        backup_path = backup_sqlite_before_migration(sqlite_path, backup_dir=backup_dir)

    fn = migration_fn or (lambda e: _migrate_columns(e))
    try:
        fn(eng)
        return backup_path
    except Exception:
        try:
            eng.dispose()
        except Exception:
            pass
        if backup_path is not None and sqlite_path is not None:
            restore_sqlite_backup(backup_path, sqlite_path, engine_to_dispose=eng)
        raise


ALEMBIC_HEAD_REVISION = "0001_qp20_baseline"
ALEMBIC_SQLITE_USER_VERSION = 200

_ORM_MODEL_MODULES: Tuple[str, ...] = (
    "models.market",
    "models.market_manifest",
    "models.local_job",
    "models.sync",
    "models.direction_scorecard",
    "models.score",
    "models.setting",
    "models.signal",
    "models.signal_ledger",
    "models.trade",
    "models.intelligence",
    "models.trend",
    "models.trading",
    "models.shadow",
    "models.bot",
    "models.alerts",
    "models.alert",
    "models.monitor",
    "models.strategy_registry",
    "models.onchain",
    "models.engine_models",
    "models.service_connection",
    "sentinel.lease_lock",
    "services.tv_webhook",
)


def register_all_orm_models() -> None:
    """Import all ORM model modules so Base.metadata contains every QuantPilot table."""
    for mod_name in _ORM_MODEL_MODULES:
        importlib.import_module(mod_name)


def _resolve_alembic_database_url(db_url: Optional[str] = None) -> str:
    """Resolve target DB URL for Alembic respecting explicit arg > env > userData > active engine."""
    cleaned = str(db_url or "").strip()
    if cleaned:
        return _normalize_database_url(cleaned)

    env_db = os.environ.get("DATABASE_URL", "").strip()
    if env_db and not _is_default_repo_sqlite_url(env_db):
        return _normalize_database_url(env_db)

    if resolve_user_data_dir() is not None:
        return _normalize_database_url(sqlite_url_for_path(get_sqlite_db_path(ensure_dirs=True)))

    if env_db:
        return _normalize_database_url(env_db)

    active_url = str(getattr(engine, "url", "") or "").strip()
    if active_url:
        return _normalize_database_url(active_url)

    return _normalize_database_url(settings.DATABASE_URL)


def _resolve_sqlite_path_from_url(db_url: str) -> Optional[Path]:
    cleaned = str(db_url or "").strip()
    if not cleaned.lower().startswith("sqlite:///"):
        return None
    raw_path = cleaned[len("sqlite:///") :].split("?", 1)[0].strip()
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file::memory:"):
        return None
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = (BASE_DIR / candidate).resolve()
    else:
        candidate = candidate.resolve()
    return candidate


def _inspect_sqlite_alembic_state(sqlite_path: Path) -> Tuple[int, Optional[str]]:
    """Read (PRAGMA user_version, alembic_version.version_num) via lightweight sqlite3 connect."""
    conn = sqlite3.connect(str(sqlite_path), timeout=5.0)
    try:
        uv_row = conn.execute("PRAGMA user_version").fetchone()
        user_ver = int(uv_row[0]) if uv_row and uv_row[0] is not None else 0
        tbl_row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version' LIMIT 1"
        ).fetchone()
        head_rev: Optional[str] = None
        if tbl_row is not None:
            av_row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
            if av_row and av_row[0]:
                head_rev = str(av_row[0]).strip()
        return user_ver, head_rev
    finally:
        conn.close()


def run_alembic_upgrade_safe(
    db_url: Optional[str] = None,
    *,
    backup_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run Alembic linear upgrade to head with PRAGMA user_version fast-path & WAL-safe backup (ADR-04).

    - Fast-path (< 2 ms): when an existing SQLite file already has
      ``PRAGMA user_version >= 200`` and ``alembic_version == head``, skips
      Alembic invocation completely.
    - Pre-migration backup: before migrating an existing non-empty SQLite file,
      takes a WAL-safe ``sqlite3.backup()`` snapshot + SHA-256 digest and rolls
      back atomically if Alembic raises.
    """
    target_url = _resolve_alembic_database_url(db_url)
    sqlite_path = _resolve_sqlite_path_from_url(target_url)

    # Fast-path: check PRAGMA user_version + alembic_version before importing Alembic
    if sqlite_path is not None and sqlite_path.is_file() and sqlite_path.stat().st_size > 0:
        try:
            current_uv, current_rev = _inspect_sqlite_alembic_state(sqlite_path)
            if current_uv >= ALEMBIC_SQLITE_USER_VERSION and current_rev == ALEMBIC_HEAD_REVISION:
                return {
                    "upgraded": False,
                    "fast_path": True,
                    "user_version": current_uv,
                    "head_revision": current_rev,
                    "backup_path": None,
                    "backup_sha256": None,
                }
        except sqlite3.Error as exc:
            logger.debug("SQLite Alembic fast-path probe skipped: %s", exc)

    backup_path: Optional[Path] = None
    backup_sha256: Optional[str] = None
    if sqlite_path is not None:
        sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        if sqlite_path.is_file() and sqlite_path.stat().st_size > 0:
            backup_path = backup_sqlite_before_migration(sqlite_path, backup_dir=backup_dir)
            backup_sha256 = _sha256_file(backup_path)

    from alembic import command as alembic_command
    from alembic.config import Config as AlembicConfig

    alembic_ini = BASE_DIR / "alembic.ini"
    alembic_dir = BASE_DIR / "alembic"
    cfg = AlembicConfig(str(alembic_ini))
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", target_url.replace("%", "%%"))
    cfg.attributes["database_url"] = target_url
    cfg.attributes["skip_logging_config"] = True

    try:
        alembic_command.upgrade(cfg, "head")
    except Exception:
        if backup_path is not None and sqlite_path is not None:
            restore_sqlite_backup(backup_path, sqlite_path)
        raise

    final_uv = ALEMBIC_SQLITE_USER_VERSION
    final_rev: Optional[str] = ALEMBIC_HEAD_REVISION
    if sqlite_path is not None and sqlite_path.is_file():
        final_uv, final_rev = _inspect_sqlite_alembic_state(sqlite_path)

    return {
        "upgraded": True,
        "fast_path": False,
        "user_version": final_uv,
        "head_revision": final_rev,
        "backup_path": str(backup_path) if backup_path is not None else None,
        "backup_sha256": backup_sha256,
    }


# Columns added after the initial release. SQLite/PostgreSQL tables created
# before these columns existed are migrated in place via dialect-safe DDL.
# Format: table -> column -> (sqlite_ddl, postgres_ddl)
_ADDED_COLUMNS = {
    "app_settings": {
        "scope": (
            "VARCHAR(32) DEFAULT 'LOCAL_AUTHORITATIVE'",
            "VARCHAR(32) DEFAULT 'LOCAL_AUTHORITATIVE'",
        ),
    },
    "fundamentals_snapshots": {
        "disclosed_at_utc": ("DATETIME", "TIMESTAMP"),
        "available_at_utc": ("DATETIME", "TIMESTAMP"),
        "net_income": ("FLOAT", "DOUBLE PRECISION"),
        "operating_cash_flow": ("FLOAT", "DOUBLE PRECISION"),
        "total_assets": ("FLOAT", "DOUBLE PRECISION"),
        "total_liabilities": ("FLOAT", "DOUBLE PRECISION"),
        "shareholders_equity": ("FLOAT", "DOUBLE PRECISION"),
        "roic": ("FLOAT", "DOUBLE PRECISION"),
    },
    "simulated_orders": {
        "notional": ("FLOAT DEFAULT 0.0", "DOUBLE PRECISION DEFAULT 0.0"),
        "cash_after": ("FLOAT", "DOUBLE PRECISION"),
        "currency": ("VARCHAR(16)", "VARCHAR(16)"),
        "entry_fx_json": ("VARCHAR(255)", "VARCHAR(255)"),
        "idempotency_key": ("VARCHAR(96)", "VARCHAR(96)"),
        "note": ("VARCHAR(255)", "VARCHAR(255)"),
    },
    "portfolio_holdings": {
        "currency": ("VARCHAR(16)", "VARCHAR(16)"),
        "entry_fx_json": ("VARCHAR(255)", "VARCHAR(255)"),
        "price_updated_at": ("DATETIME", "TIMESTAMP"),
    },
    "stock_quotes": {
        "amount": ("FLOAT", "DOUBLE PRECISION"),
        "turnover_rate": ("FLOAT", "DOUBLE PRECISION"),
    },
    "historical_bars": {
        "interval": ("VARCHAR(16) NOT NULL DEFAULT '1d'", "VARCHAR(16) NOT NULL DEFAULT '1d'"),
        "bar_end": ("VARCHAR(32)", "VARCHAR(32)"),
        "is_closed": ("BOOLEAN NOT NULL DEFAULT 1", "BOOLEAN NOT NULL DEFAULT TRUE"),
        "adjustment_mode": ("VARCHAR(32) DEFAULT 'adjusted'", "VARCHAR(32) DEFAULT 'adjusted'"),
        "market_tz": ("VARCHAR(64)", "VARCHAR(64)"),
        "currency": ("VARCHAR(16)", "VARCHAR(16)"),
        "amount": ("FLOAT", "DOUBLE PRECISION"),
        "turnover_rate": ("FLOAT", "DOUBLE PRECISION"),
        "updated_at": ("DATETIME", "TIMESTAMP"),
    },
    "execution_orders": {
        "bot_id": ("INTEGER", "INTEGER"),
        "strategy_version_id": ("INTEGER", "INTEGER"),
        "approval_id": ("INTEGER", "INTEGER"),
        "accounted_filled_qty": ("FLOAT DEFAULT 0.0", "DOUBLE PRECISION DEFAULT 0.0"),
        "close_reason": ("VARCHAR(48)", "VARCHAR(48)"),
        "laws_json": ("TEXT", "TEXT"),
        "fx_rates_json": ("VARCHAR(255)", "VARCHAR(255)"),
    },
    "engine_strategy_versions": {
        "interval": ("VARCHAR(16) DEFAULT '1d'", "VARCHAR(16) DEFAULT '1d'"),
        "evidence_run_id": ("VARCHAR(64)", "VARCHAR(64)"),
        "evidence_dataset_fingerprint": ("VARCHAR(64)", "VARCHAR(64)"),
        "evidence_config_fingerprint": ("VARCHAR(64)", "VARCHAR(64)"),
        "evidence_config_json": ("TEXT", "TEXT"),
        "evidence_execution_config_fingerprint": ("VARCHAR(64)", "VARCHAR(64)"),
        "evidence_execution_config_json": ("TEXT", "TEXT"),
        "evidence_universe_symbols_json": ("TEXT", "TEXT"),
        "evidence_data_source": ("VARCHAR(32)", "VARCHAR(32)"),
        "evidence_data_as_of": ("VARCHAR(32)", "VARCHAR(32)"),
    },
    "risk_policies": {
        "max_gross_exposure_pct": ("FLOAT DEFAULT 95.0", "DOUBLE PRECISION DEFAULT 95.0"),
        "halve_drawdown_pct": ("FLOAT DEFAULT 5.0", "DOUBLE PRECISION DEFAULT 5.0"),
        "max_adv_pct": ("FLOAT DEFAULT 2.0", "DOUBLE PRECISION DEFAULT 2.0"),
        "pending_order_ttl_minutes": ("INTEGER DEFAULT 60", "INTEGER DEFAULT 60"),
    },
    "signal_ledger_entries": {
        "p_pred": ("FLOAT", "DOUBLE PRECISION"),
        "stop_loss_price": ("FLOAT", "DOUBLE PRECISION"),
        "target_1_price": ("FLOAT", "DOUBLE PRECISION"),
        "t1_stop_outcome": ("VARCHAR(16)", "VARCHAR(16)"),
        "t1_stop_resolved_date": ("VARCHAR(16)", "VARCHAR(16)"),
        "signal_tier": ("VARCHAR(24) DEFAULT 'RESEARCH_CANDIDATE'", "VARCHAR(24) DEFAULT 'RESEARCH_CANDIDATE'"),
        "strategy_id": ("VARCHAR(64)", "VARCHAR(64)"),
        "strategy_version_tag": ("VARCHAR(128)", "VARCHAR(128)"),
        "expected_return_pct": ("FLOAT", "DOUBLE PRECISION"),
        "is_simulation": ("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE"),
    },
    "shadow_sessions": {
        "strategy_version_id": ("INTEGER", "INTEGER"),
        "expected_return_pct": ("FLOAT", "DOUBLE PRECISION"),
        "expected_sharpe": ("FLOAT", "DOUBLE PRECISION"),
        "expected_win_rate_pct": ("FLOAT", "DOUBLE PRECISION"),
        "is_archived": ("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE"),
        "archived_at": ("DATETIME", "TIMESTAMP"),
    },
    "trading_bots": {
        "strategy_version_id": ("INTEGER", "INTEGER"),
        "approval_id": ("INTEGER", "INTEGER"),
        "enforce_trade_laws": ("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE"),
        "strategy_params_json": ("TEXT DEFAULT '{}'", "TEXT DEFAULT '{}'"),
        "is_archived": ("BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE"),
        "archived_at": ("DATETIME", "TIMESTAMP"),
    },
    "signal_events": {
        "signal_tier": ("VARCHAR(24) DEFAULT 'RESEARCH_CANDIDATE'", "VARCHAR(24) DEFAULT 'RESEARCH_CANDIDATE'"),
        "strategy_id": ("VARCHAR(64)", "VARCHAR(64)"),
        "strategy_version_tag": ("VARCHAR(128)", "VARCHAR(128)"),
    },
    "daily_briefs": {
        "report_json": ("TEXT", "TEXT"),
        "html_body": ("TEXT", "TEXT"),
        "text_body": ("TEXT", "TEXT"),
        "generated_at": ("DATETIME", "TIMESTAMP"),
        "calendar_mode": ("VARCHAR(32)", "VARCHAR(32)"),
    },
    "alert_ledger": {
        "updated_at": ("DATETIME", "TIMESTAMP"),
    },
    "background_job_runs": {
        "business_key": ("VARCHAR(128)", "VARCHAR(128)"),
        "stage": ("VARCHAR(40)", "VARCHAR(40)"),
        "input_version": ("VARCHAR(64)", "VARCHAR(64)"),
        "attempts": ("INTEGER DEFAULT 1", "INTEGER DEFAULT 1"),
        "lease_owner": ("VARCHAR(128)", "VARCHAR(128)"),
        "heartbeat_at": ("DATETIME", "TIMESTAMP"),
        "lease_expires_at": ("DATETIME", "TIMESTAMP"),
        "next_run_at": ("DATETIME", "TIMESTAMP"),
        "trace_id": ("VARCHAR(64)", "VARCHAR(64)"),
    },
    "engine_deployments": {
        "consecutive_elim_days": ("INTEGER DEFAULT 0", "INTEGER DEFAULT 0"),
        "last_elim_check_date": ("VARCHAR(16)", "VARCHAR(16)"),
    },
    "engine_signal_subscriptions": {
        "last_attempt_at": ("DATETIME", "TIMESTAMP"),
        "last_success_at": ("DATETIME", "TIMESTAMP"),
        "last_failure_at": ("DATETIME", "TIMESTAMP"),
        "last_run_status": ("VARCHAR(24) DEFAULT 'NEVER_RUN'", "VARCHAR(24) DEFAULT 'NEVER_RUN'"),
        "last_error_zh": ("TEXT", "TEXT"),
        "consecutive_failures": ("INTEGER DEFAULT 0", "INTEGER DEFAULT 0"),
        # 条件规则提醒的策略版本冻结快照：全部可空，只新增列，不回填、不改写历史订阅。
        "source_code_snapshot": ("TEXT", "TEXT"),
        "source_code_hash": ("VARCHAR(64)", "VARCHAR(64)"),
        "snapshot_source_updated_at": ("DATETIME", "TIMESTAMP"),
        "snapshot_status": ("VARCHAR(32)", "VARCHAR(32)"),
        # 订阅固化的股票池范围（full / limited + 上限），只新增列，不回填历史订阅。
        "scope_mode": ("VARCHAR(16)", "VARCHAR(16)"),
        "scope_limit": ("INTEGER", "INTEGER"),
    },
    "engine_signal_trigger_logs": {
        "dedupe_key": ("VARCHAR(64)", "VARCHAR(64)"),
    },
}


def _has_unique_symbol_interval_date(inspector) -> bool:
    """Return True if historical_bars enforces uniqueness on (symbol, interval, date)."""
    target = ("symbol", "interval", "date")
    for uc in inspector.get_unique_constraints("historical_bars"):
        if tuple(uc.get("column_names") or ()) == target:
            return True
    for idx in inspector.get_indexes("historical_bars"):
        if idx.get("unique") and tuple(idx.get("column_names") or ()) == target:
            return True
    return False


def _has_unique_symbol_date(inspector) -> bool:
    """Return True if historical_bars already enforces uniqueness on (symbol, date) or (symbol, interval, date)."""
    if _has_unique_symbol_interval_date(inspector):
        return True
    target = ("symbol", "date")
    for uc in inspector.get_unique_constraints("historical_bars"):
        if tuple(uc.get("column_names") or ()) == target:
            return True
    for idx in inspector.get_indexes("historical_bars"):
        if idx.get("unique") and tuple(idx.get("column_names") or ()) == target:
            return True
    return False


def _is_benign_idempotent_ddl_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "duplicate column name" in msg or "already exists" in msg


def _migrate_columns(
    target_engine=None,
    *,
    extra_ddl_steps: Optional[Sequence[str]] = None,
    existing_tables: Optional[set[str]] = None,
):
    eng = target_engine or engine
    is_pg = eng.dialect.name == "postgresql"
    inspector = inspect(eng)
    if existing_tables is None:
        existing_tables = set(inspector.get_table_names())

    target_tables = [t for t in _ADDED_COLUMNS.keys() if t in existing_tables]
    columns_by_table: dict[str, set[str]] = {}
    if is_pg and target_tables:
        try:
            with eng.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT table_name, column_name "
                        "FROM information_schema.columns "
                        "WHERE table_schema = current_schema() "
                        "  AND table_name = ANY(:tables)"
                    ),
                    {"tables": target_tables},
                ).fetchall()
            for tbl_name, col_name in rows:
                columns_by_table.setdefault(str(tbl_name), set()).add(str(col_name))
        except Exception:  # pragma: no cover - fallback to inspector
            columns_by_table = {}

    pending_columns: List[Tuple[str, str, str]] = []
    for table in target_tables:
        columns = _ADDED_COLUMNS[table]
        present = columns_by_table.get(table)
        if present is None:
            present = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl_pair in columns.items():
            if name in present:
                continue
            ddl = ddl_pair[1] if is_pg else ddl_pair[0]
            pending_columns.append((table, name, ddl))

    needs_hist_unique_idx = False
    if "historical_bars" in existing_tables:
        if is_pg:
            try:
                with eng.connect() as conn:
                    idx_row = conn.execute(
                        text(
                            "SELECT 1 FROM pg_indexes "
                            "WHERE schemaname = current_schema() "
                            "  AND tablename = 'historical_bars' "
                            "  AND indexname = 'uq_historical_bars_symbol_interval_date' "
                            "LIMIT 1"
                        )
                    ).fetchone()
                needs_hist_unique_idx = idx_row is None and not _has_unique_symbol_interval_date(inspector)
            except Exception:  # pragma: no cover
                needs_hist_unique_idx = not _has_unique_symbol_interval_date(inspector)
        else:
            needs_hist_unique_idx = not _has_unique_symbol_interval_date(inspector)
    extra_steps = [str(stmt) for stmt in (extra_ddl_steps or ()) if str(stmt).strip()]

    if not pending_columns and not needs_hist_unique_idx and not extra_steps:
        return

    sqlite_path = _sqlite_path_from_engine(eng)
    backup_path: Optional[Path] = None
    if sqlite_path is not None and sqlite_path.is_file() and sqlite_path.stat().st_size > 0:
        backup_path = backup_sqlite_before_migration(sqlite_path)

    try:
        with eng.begin() as conn:
            for table, name, ddl in pending_columns:
                try:
                    # Savepoint isolates any single DDL failure so a PostgreSQL transaction is never poisoned.
                    with conn.begin_nested():
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    logger.info("Migrated column %s.%s", table, name)
                except Exception as e:  # pragma: no cover - dialect specific
                    if _is_benign_idempotent_ddl_error(e):
                        continue
                    if sqlite_path is not None or extra_steps:
                        raise
                    logger.warning("Could not add column %s.%s: %s", table, name, e)

            if needs_hist_unique_idx:
                try:
                    with conn.begin_nested():
                        # Normalize NULL intervals on legacy rows and remove exact (symbol, interval, date) duplicates (highest id wins)
                        # before adding the additive multi-timeframe unique index.
                        conn.execute(
                            text(
                                "UPDATE historical_bars SET interval = '1d' "
                                "WHERE interval IS NULL OR TRIM(interval) = ''"
                            )
                        )
                        conn.execute(
                            text(
                                "DELETE FROM historical_bars "
                                "WHERE id NOT IN ("
                                "  SELECT MAX(id) FROM historical_bars GROUP BY symbol, interval, date"
                                ")"
                            )
                        )
                        # Additive multi-timeframe unique index (preserves 100% of unique existing daily rows).
                        conn.execute(
                            text(
                                "CREATE UNIQUE INDEX IF NOT EXISTS uq_historical_bars_symbol_interval_date "
                                "ON historical_bars (symbol, interval, date)"
                            )
                        )
                        if is_pg:
                            conn.execute(
                                text(
                                    "ALTER TABLE historical_bars "
                                    "DROP CONSTRAINT IF EXISTS uq_historical_bars_symbol_date"
                                )
                            )
                        conn.execute(
                            text("DROP INDEX IF EXISTS uq_historical_bars_symbol_date")
                        )
                    logger.info("Upgraded historical_bars unique index to (symbol, interval, date)")
                except Exception as e:  # pragma: no cover - dialect specific
                    if not _is_benign_idempotent_ddl_error(e):
                        if sqlite_path is not None or extra_steps:
                            raise
                        logger.warning(
                            "Could not create unique index on historical_bars(symbol, interval, date): %s", e
                        )

            for raw_stmt in extra_steps:
                with conn.begin_nested():
                    conn.execute(text(raw_stmt))
    except Exception:
        if sqlite_path is not None:
            try:
                eng.dispose()
            except Exception:
                pass
            if backup_path is not None:
                restore_sqlite_backup(backup_path, sqlite_path, engine_to_dispose=eng)
        raise


_STRATEGY_POSITION_VERSION_UNIQUE = "uq_strategy_position_acct_strat_version_sym"
_STRATEGY_POSITION_LEGACY_UNIQUE = "uq_strategy_position_acct_strat_sym"


def _has_strategy_position_version_uniqueness(target_engine: Any) -> bool:
    inspector = inspect(target_engine)
    if "strategy_positions" not in set(inspector.get_table_names()):
        return True
    expected = ("account_id", "strategy_id", "strategy_version_id", "symbol")
    for constraint in inspector.get_unique_constraints("strategy_positions"):
        if tuple(constraint.get("column_names") or ()) == expected:
            return True
    for index in inspector.get_indexes("strategy_positions"):
        if index.get("unique") and tuple(index.get("column_names") or ()) == expected:
            return True
    return False


def _migrate_strategy_position_version_identity(target_engine: Any) -> None:
    """Make strategy attribution unique by immutable strategy version.

    Legacy rows used NULL for unversioned/manual attribution. SQL unique constraints treat
    NULLs as distinct on both SQLite and PostgreSQL, so the migration normalizes those values
    to the explicit sentinel 0 before replacing the old three-column uniqueness contract.
    """
    eng = target_engine
    if _has_strategy_position_version_uniqueness(eng):
        return

    duplicate_sql = (
        "SELECT account_id, strategy_id, COALESCE(strategy_version_id, 0) AS version_key, symbol, COUNT(*) "
        "FROM strategy_positions "
        "GROUP BY account_id, strategy_id, COALESCE(strategy_version_id, 0), symbol "
        "HAVING COUNT(*) > 1"
    )
    dialect = str(getattr(eng.dialect, "name", "") or "").lower()
    with eng.connect() as conn:
        duplicates = conn.execute(text(duplicate_sql)).fetchall()
    if duplicates:
        raise RuntimeError(
            "Cannot migrate strategy_positions: duplicate rows exist for the new "
            "(account, strategy, version, symbol) identity; operator review is required"
        )

    if dialect == "postgresql":
        with eng.begin() as conn:
            conn.execute(text("LOCK TABLE strategy_positions IN ACCESS EXCLUSIVE MODE"))
            conn.execute(
                text(
                    "UPDATE strategy_positions SET strategy_version_id = 0 "
                    "WHERE strategy_version_id IS NULL"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE strategy_positions "
                    "ALTER COLUMN strategy_version_id SET DEFAULT 0"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE strategy_positions "
                    "ALTER COLUMN strategy_version_id SET NOT NULL"
                )
            )
            conn.execute(
                text(
                    f"ALTER TABLE strategy_positions "
                    f"DROP CONSTRAINT IF EXISTS {_STRATEGY_POSITION_LEGACY_UNIQUE}"
                )
            )
            conn.execute(
                text(
                    f"ALTER TABLE strategy_positions "
                    f"DROP CONSTRAINT IF EXISTS {_STRATEGY_POSITION_VERSION_UNIQUE}"
                )
            )
            conn.execute(text(f"DROP INDEX IF EXISTS {_STRATEGY_POSITION_LEGACY_UNIQUE}"))
            conn.execute(text(f"DROP INDEX IF EXISTS {_STRATEGY_POSITION_VERSION_UNIQUE}"))
            conn.execute(
                text(
                    f"ALTER TABLE strategy_positions ADD CONSTRAINT {_STRATEGY_POSITION_VERSION_UNIQUE} "
                    "UNIQUE (account_id, strategy_id, strategy_version_id, symbol)"
                )
            )
        logger.info("Migrated strategy_positions to version-aware uniqueness (PostgreSQL)")
        return

    if dialect != "sqlite":
        raise RuntimeError(f"Unsupported strategy_positions migration dialect: {dialect}")

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE strategy_positions_qp023_v2 (
                    id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    strategy_id VARCHAR(64) NOT NULL,
                    strategy_version_id INTEGER DEFAULT 0 NOT NULL,
                    symbol VARCHAR(32) NOT NULL,
                    currency VARCHAR(16) NOT NULL,
                    quantity FLOAT NOT NULL,
                    avg_entry_price FLOAT NOT NULL,
                    realized_pnl FLOAT NOT NULL,
                    updated_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT uq_strategy_position_acct_strat_version_sym
                        UNIQUE (account_id, strategy_id, strategy_version_id, symbol)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO strategy_positions_qp023_v2 (
                    id, account_id, strategy_id, strategy_version_id, symbol,
                    currency, quantity, avg_entry_price, realized_pnl, updated_at
                )
                SELECT
                    id, account_id, strategy_id, COALESCE(strategy_version_id, 0), symbol,
                    currency, quantity, avg_entry_price, realized_pnl, updated_at
                FROM strategy_positions
                """
            )
        )
        conn.execute(text("DROP TABLE strategy_positions"))
        conn.execute(text("ALTER TABLE strategy_positions_qp023_v2 RENAME TO strategy_positions"))
        conn.execute(
            text(
                "CREATE INDEX ix_strategy_positions_account_id "
                "ON strategy_positions (account_id)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX ix_strategy_positions_strategy_id "
                "ON strategy_positions (strategy_id)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX ix_strategy_positions_symbol "
                "ON strategy_positions (symbol)"
            )
        )
    logger.info("Migrated strategy_positions to version-aware uniqueness (SQLite)")


def ensure_strategy_position_version_identity(target_engine: Any = None) -> None:
    """Idempotently enforce version-aware StrategyPosition attribution with SQLite backup."""
    eng = target_engine or engine
    if _has_strategy_position_version_uniqueness(eng):
        return
    run_sqlite_migration_with_backup(eng, _migrate_strategy_position_version_identity)


_schema_lock = threading.Lock()
_settings_tables_ready_engine_id: Optional[int] = None
_market_tables_ready_engine_id: Optional[int] = None
_intelligence_tables_ready_engine_id: Optional[int] = None
_trend_tables_ready_engine_id: Optional[int] = None
_trading_tables_ready_engine_id: Optional[int] = None
_shadow_tables_ready_engine_id: Optional[int] = None
_bot_tables_ready_engine_id: Optional[int] = None
_alert_tables_ready_engine_id: Optional[int] = None
_monitor_tables_ready_engine_id: Optional[int] = None
_strategy_tables_ready_engine_id: Optional[int] = None
_onchain_tables_ready_engine_id: Optional[int] = None
_local_job_tables_ready_engine_id: Optional[int] = None
_engine_tables_ready_engine_id: Optional[int] = None


def _reset_ready_engine_flags() -> None:
    global _settings_tables_ready_engine_id, _market_tables_ready_engine_id, _intelligence_tables_ready_engine_id
    global _trend_tables_ready_engine_id, _trading_tables_ready_engine_id, _shadow_tables_ready_engine_id
    global _bot_tables_ready_engine_id, _alert_tables_ready_engine_id, _monitor_tables_ready_engine_id
    global _strategy_tables_ready_engine_id, _onchain_tables_ready_engine_id, _local_job_tables_ready_engine_id, _engine_tables_ready_engine_id
    _settings_tables_ready_engine_id = None
    _market_tables_ready_engine_id = None
    _intelligence_tables_ready_engine_id = None
    _trend_tables_ready_engine_id = None
    _trading_tables_ready_engine_id = None
    _shadow_tables_ready_engine_id = None
    _bot_tables_ready_engine_id = None
    _alert_tables_ready_engine_id = None
    _monitor_tables_ready_engine_id = None
    _strategy_tables_ready_engine_id = None
    _onchain_tables_ready_engine_id = None
    _local_job_tables_ready_engine_id = None
    _engine_tables_ready_engine_id = None
    try:
        import sys

        tv_mod = sys.modules.get("services.tv_webhook")
        if tv_mod is not None and hasattr(tv_mod, "_tv_tables_ready_engine_id"):
            setattr(tv_mod, "_tv_tables_ready_engine_id", None)
    except Exception:
        pass


def rebind_database_engine(database_url: Optional[str] = None):
    """Dispose current SQLAlchemy engine and rebind SessionLocal + all imported module engine refs in-place."""
    import sys

    global engine, is_sqlite, connect_args
    target_url = (database_url or "").strip()
    if not target_url:
        env_db = os.environ.get("DATABASE_URL", "").strip()
        if resolve_user_data_dir() is not None and (not env_db or _is_default_repo_sqlite_url(env_db)):
            target_url = sqlite_url_for_path(get_sqlite_db_path(ensure_dirs=True))
        elif env_db:
            target_url = env_db
        else:
            target_url = settings.DATABASE_URL

    with _schema_lock:
        old_engine = engine
        new_eng, sqlite_mode = _create_configured_engine(target_url)
        new_c_args = {"check_same_thread": False, "timeout": 30} if sqlite_mode else {}

        for mod in list(sys.modules.values()):
            if mod is None:
                continue
            try:
                if getattr(mod, "engine", None) is old_engine:
                    setattr(mod, "engine", new_eng)
                mod_dict = getattr(mod, "__dict__", None)
                if isinstance(mod_dict, dict):
                    for attr_name, attr_val in list(mod_dict.items()):
                        if attr_name.endswith("_ready_engine_id"):
                            setattr(mod, attr_name, None)
                        elif attr_name in ("_table_ready", "_tables_ready") and isinstance(attr_val, bool):
                            setattr(mod, attr_name, False)
            except Exception:
                continue

        engine = new_eng
        is_sqlite = sqlite_mode
        connect_args = new_c_args
        SessionLocal.configure(bind=new_eng)
        settings.DATABASE_URL = target_url
        _reset_ready_engine_flags()
        try:
            from runtime_config import invalidate_runtime_config_cache

            invalidate_runtime_config_cache()
        except Exception:
            pass
        if old_engine is not new_eng:
            try:
                old_engine.dispose()
            except Exception:
                pass
    try:
        from storage.local_market_store import cleanup_orphan_parquet_temps

        cleanup_orphan_parquet_temps()
    except Exception:
        pass
    try:
        from jobs.runner import recover_interrupted_local_jobs

        recover_interrupted_local_jobs(engine)
    except Exception:
        pass
    return engine


def ensure_settings_tables(target_engine=None) -> None:
    """Idempotently create and migrate app_settings table."""
    global _settings_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _settings_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _settings_tables_ready_engine_id == id(eng):
            return
        from models.setting import AppSetting

        Base.metadata.create_all(bind=eng, tables=[AppSetting.__table__])
        _migrate_columns(eng)
        if target_engine is None:
            _settings_tables_ready_engine_id = id(eng)


def ensure_market_tables(target_engine=None) -> None:
    """Idempotently create and migrate market tables when FastAPI lifespan has not run."""
    global _market_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _market_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _market_tables_ready_engine_id == id(eng):
            return
        from models.market import (
            StockQuote,
            HistoricalBar,
            DataSourceHealth,
            FundamentalSnapshotRecord,
        )
        from models.market_manifest import ParquetSnapshotManifest

        Base.metadata.create_all(
            bind=eng,
            tables=[
                StockQuote.__table__,
                HistoricalBar.__table__,
                DataSourceHealth.__table__,
                FundamentalSnapshotRecord.__table__,
                ParquetSnapshotManifest.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _market_tables_ready_engine_id = id(eng)


def ensure_intelligence_tables(target_engine=None) -> None:
    """Idempotently create intelligence tables when FastAPI lifespan has not run."""
    global _intelligence_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _intelligence_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _intelligence_tables_ready_engine_id == id(eng):
            return
        from models.intelligence import MarketNewsItem, EventAnalysisCache
        from models.setting import AppSetting

        Base.metadata.create_all(
            bind=eng,
            tables=[
                MarketNewsItem.__table__,
                EventAnalysisCache.__table__,
                AppSetting.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _intelligence_tables_ready_engine_id = id(eng)


def ensure_trend_tables(target_engine=None) -> None:
    """Idempotently create trend monitoring tables when FastAPI lifespan has not run."""
    global _trend_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _trend_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _trend_tables_ready_engine_id == id(eng):
            return
        from models.trend import TrendMonitorState, TrendAlertEvent
        from models.setting import AppSetting

        Base.metadata.create_all(
            bind=eng,
            tables=[
                TrendMonitorState.__table__,
                TrendAlertEvent.__table__,
                AppSetting.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _trend_tables_ready_engine_id = id(eng)


def ensure_trading_tables(target_engine=None) -> None:
    """Idempotently create broker/risk/execution tables when FastAPI lifespan has not run."""
    global _trading_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _trading_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _trading_tables_ready_engine_id == id(eng):
            return
        from models.trading import (
            BrokerAccount,
            AccountSnapshot,
            RiskPolicy,
            ExecutionOrder,
            ExecutionFill,
            ExecutorLease,
            StrategyPosition,
        )
        from models.trade import SimulatedAccount, SimulatedOrder, PortfolioHolding

        Base.metadata.create_all(
            bind=eng,
            tables=[
                BrokerAccount.__table__,
                AccountSnapshot.__table__,
                RiskPolicy.__table__,
                ExecutionOrder.__table__,
                ExecutionFill.__table__,
                ExecutorLease.__table__,
                StrategyPosition.__table__,
                SimulatedAccount.__table__,
                SimulatedOrder.__table__,
                PortfolioHolding.__table__,
            ],
        )
        _migrate_columns(eng)
        ensure_strategy_position_version_identity(eng)
        if target_engine is None:
            _trading_tables_ready_engine_id = id(eng)


def ensure_shadow_tables(target_engine=None) -> None:
    """Idempotently create shadow trading tables when FastAPI lifespan has not run."""
    global _shadow_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _shadow_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _shadow_tables_ready_engine_id == id(eng):
            return
        from models.shadow import ShadowSession, ShadowTrade

        Base.metadata.create_all(
            bind=eng,
            tables=[
                ShadowSession.__table__,
                ShadowTrade.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _shadow_tables_ready_engine_id = id(eng)


def ensure_bot_tables(target_engine=None) -> None:
    """Idempotently create autonomous trading bot tables when FastAPI lifespan has not run."""
    global _bot_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _bot_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _bot_tables_ready_engine_id == id(eng):
            return
        from models.bot import TradingBot, BotRunLog

        Base.metadata.create_all(
            bind=eng,
            tables=[
                TradingBot.__table__,
                BotRunLog.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _bot_tables_ready_engine_id = id(eng)


def ensure_alert_tables(target_engine=None) -> None:
    """Idempotently create price alert tables when FastAPI lifespan has not run."""
    global _alert_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _alert_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _alert_tables_ready_engine_id == id(eng):
            return
        from models.alerts import PriceAlert

        Base.metadata.create_all(
            bind=eng,
            tables=[PriceAlert.__table__],
        )
        if target_engine is None:
            _alert_tables_ready_engine_id = id(eng)


def ensure_monitor_tables(target_engine=None) -> None:
    """Idempotently create unified monitoring, notification outbox & job-run tables."""
    global _monitor_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _monitor_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _monitor_tables_ready_engine_id == id(eng):
            return
        from models.monitor import BackgroundJobRun, NotificationDelivery, SignalEvent

        Base.metadata.create_all(
            bind=eng,
            tables=[
                SignalEvent.__table__,
                NotificationDelivery.__table__,
                BackgroundJobRun.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _monitor_tables_ready_engine_id = id(eng)


def ensure_strategy_tables(target_engine=None) -> None:
    """Idempotently create immutable strategy version, experiment ledger, validation, drift & approval tables."""
    global _strategy_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _strategy_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _strategy_tables_ready_engine_id == id(eng):
            return
        from models.strategy_registry import (
            RDHypothesis,
            RDResearchSession,
            StrategyApproval,
            StrategyDriftEvent,
            StrategyExperiment,
            StrategyValidationReport,
            StrategyVersion,
        )

        Base.metadata.create_all(
            bind=eng,
            tables=[
                StrategyVersion.__table__,
                StrategyExperiment.__table__,
                StrategyValidationReport.__table__,
                StrategyDriftEvent.__table__,
                StrategyApproval.__table__,
                RDResearchSession.__table__,
                RDHypothesis.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _strategy_tables_ready_engine_id = id(eng)


def ensure_onchain_tables(target_engine=None) -> None:
    """Idempotently create `(chain, contract_address)` OnchainAsset table."""
    global _onchain_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _onchain_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _onchain_tables_ready_engine_id == id(eng):
            return
        from models.onchain import OnchainAsset

        Base.metadata.create_all(
            bind=eng,
            tables=[OnchainAsset.__table__],
        )
        if target_engine is None:
            _onchain_tables_ready_engine_id = id(eng)


def ensure_local_job_tables(target_engine=None) -> None:
    """Idempotently create LocalResearchJob table for /api/jobs state machine."""
    global _local_job_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _local_job_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _local_job_tables_ready_engine_id == id(eng):
            return
        from models.local_job import LocalResearchJob

        Base.metadata.create_all(
            bind=eng,
            tables=[LocalResearchJob.__table__],
        )
        if target_engine is None:
            _local_job_tables_ready_engine_id = id(eng)


def ensure_engine_tables(target_engine=None) -> None:
    """Idempotently create QuantPilot v5.0 Unified Strategy & Signal Engine tables."""
    global _engine_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _engine_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _engine_tables_ready_engine_id == id(eng):
            return
        from models.engine_models import (
            EngineArenaAuditEvent,
            EngineDeployment,
            EngineFactorExperiment,
            EngineFormalSignal,
            EngineResearchTrial,
            EngineSignalConfig,
            EngineSignalSubscription,
            EngineSignalTriggerLog,
            EngineStrategySource,
            EngineStrategyVersion,
            EngineVirtualOrder,
            EngineVirtualPosition,
            EngineVirtualValuation,
        )

        Base.metadata.create_all(
            bind=eng,
            tables=[
                EngineStrategySource.__table__,
                EngineStrategyVersion.__table__,
                EngineSignalConfig.__table__,
                EngineSignalSubscription.__table__,
                EngineSignalTriggerLog.__table__,
                EngineDeployment.__table__,
                EngineFormalSignal.__table__,
                EngineVirtualPosition.__table__,
                EngineVirtualOrder.__table__,
                EngineVirtualValuation.__table__,
                EngineResearchTrial.__table__,
                EngineFactorExperiment.__table__,
                EngineArenaAuditEvent.__table__,
            ],
        )
        _migrate_columns(eng)
        _ensure_engine_trigger_dedupe_index(eng)
        _ensure_engine_partial_unique_indexes(eng)
        if target_engine is None:
            _engine_tables_ready_engine_id = id(eng)


def _ensure_engine_trigger_dedupe_index(eng: Any) -> None:
    """Enforce one persisted event per subscription/source/symbol/closed bar.

    Historical trigger rows remain nullable and untouched. New rows always receive a
    deterministic key, so a strict unique index can protect concurrent workers without
    deleting or rewriting production history during migration.
    """
    dialect_name = str(getattr(eng.dialect, "name", "") or "").lower()
    with eng.connect() as conn:
        if dialect_name == "postgresql":
            row = conn.execute(
                text(
                    "SELECT 1 FROM pg_indexes "
                    "WHERE schemaname = current_schema() "
                    "  AND indexname = 'uq_engine_signal_trigger_dedupe_key' "
                    "LIMIT 1"
                )
            ).fetchone()
        elif dialect_name == "sqlite":
            row = conn.execute(
                text(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'index' "
                    "  AND name = 'uq_engine_signal_trigger_dedupe_key' "
                    "LIMIT 1"
                )
            ).fetchone()
        else:
            inspector = inspect(eng)
            names = {
                str(idx.get("name") or "")
                for idx in inspector.get_indexes("engine_signal_trigger_logs")
            }
            row = (1,) if "uq_engine_signal_trigger_dedupe_key" in names else None
    if row is not None:
        return

    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_engine_signal_trigger_dedupe_key "
                "ON engine_signal_trigger_logs (dedupe_key)"
            )
        )


def _ensure_engine_partial_unique_indexes(eng: Any) -> None:
    """Create partial unique indexes preventing duplicate unarchived autopilot versions & deployments (DATA-01)."""
    dialect_name = str(getattr(eng.dialect, "name", "") or "").lower()
    false_lit = "FALSE" if dialect_name == "postgresql" else "0"
    true_lit = "TRUE" if dialect_name == "postgresql" else "1"
    target_indexes = {
        "uq_engine_strategy_versions_active_autopilot_tpl",
        "uq_engine_deployments_active_ver_mode_name",
    }
    try:
        # Fast-path: 1 lightweight read; skip all DDL/UPDATE writes when indexes already exist.
        with eng.connect() as conn:
            if dialect_name == "postgresql":
                rows = conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = current_schema() "
                        "  AND indexname IN ("
                        "    'uq_engine_strategy_versions_active_autopilot_tpl',"
                        "    'uq_engine_deployments_active_ver_mode_name'"
                        "  )"
                    )
                ).fetchall()
            else:
                rows = conn.execute(
                    text(
                        "SELECT name FROM sqlite_master WHERE type = 'index' "
                        "  AND name IN ("
                        "    'uq_engine_strategy_versions_active_autopilot_tpl',"
                        "    'uq_engine_deployments_active_ver_mode_name'"
                        "  )"
                    )
                ).fetchall()
            existing = {str(r[0]) for r in rows}
            if target_indexes.issubset(existing):
                return

        with eng.begin() as conn:
            # Drop legacy overly-broad index names if present from earlier dev snapshots.
            conn.execute(text("DROP INDEX IF EXISTS uq_engine_strategy_versions_active_tpl"))
            conn.execute(text("DROP INDEX IF EXISTS uq_engine_deployments_active_ver_mode"))

            # First archive any pre-existing duplicate active autopilot template versions/deployments
            # so CREATE UNIQUE INDEX succeeds on legacy dirty databases.
            conn.execute(
                text(
                    f"""
                    UPDATE engine_strategy_versions
                    SET is_archived = {true_lit}
                    WHERE is_archived = {false_lit}
                      AND template_id LIKE 'autopilot_%'
                      AND id NOT IN (
                        SELECT MIN(id)
                        FROM engine_strategy_versions
                        WHERE is_archived = {false_lit} AND template_id LIKE 'autopilot_%'
                        GROUP BY template_id
                      )
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    UPDATE engine_deployments
                    SET is_archived = {true_lit},
                        status = 'STOPPED'
                    WHERE is_archived = {false_lit}
                      AND id NOT IN (
                        SELECT MIN(id)
                        FROM engine_deployments
                        WHERE is_archived = {false_lit}
                        GROUP BY version_id, mode, name_zh
                      )
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_engine_strategy_versions_active_autopilot_tpl
                    ON engine_strategy_versions (template_id)
                    WHERE is_archived = {false_lit} AND template_id LIKE 'autopilot_%'
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_engine_deployments_active_ver_mode_name
                    ON engine_deployments (version_id, mode, name_zh)
                    WHERE is_archived = {false_lit}
                    """
                )
            )
    except Exception as exc:
        logger.warning("Partial unique index check for engine tables skipped: %s", exc)


def mark_all_tables_ready_read_only() -> None:
    """Register all ORM models and mark per-engine schema guards ready without issuing any DDL or writes."""
    global _settings_tables_ready_engine_id, _market_tables_ready_engine_id, _intelligence_tables_ready_engine_id, _trend_tables_ready_engine_id, _trading_tables_ready_engine_id, _shadow_tables_ready_engine_id, _bot_tables_ready_engine_id, _alert_tables_ready_engine_id, _monitor_tables_ready_engine_id, _strategy_tables_ready_engine_id, _onchain_tables_ready_engine_id, _local_job_tables_ready_engine_id, _engine_tables_ready_engine_id
    from models import market, market_manifest, local_job, sync, direction_scorecard, score, setting, signal, signal_ledger, trade, intelligence, trend, trading, shadow, bot, alerts, alert, monitor, strategy_registry, onchain, engine_models, service_connection  # noqa: F401
    from sentinel import lease_lock  # noqa: F401
    from services import tv_webhook  # noqa: F401

    eng_id = id(engine)
    with _schema_lock:
        _settings_tables_ready_engine_id = eng_id
        _market_tables_ready_engine_id = eng_id
        _intelligence_tables_ready_engine_id = eng_id
        _trend_tables_ready_engine_id = eng_id
        _trading_tables_ready_engine_id = eng_id
        _shadow_tables_ready_engine_id = eng_id
        _bot_tables_ready_engine_id = eng_id
        _alert_tables_ready_engine_id = eng_id
        _monitor_tables_ready_engine_id = eng_id
        _strategy_tables_ready_engine_id = eng_id
        _onchain_tables_ready_engine_id = eng_id
        _local_job_tables_ready_engine_id = eng_id
        _engine_tables_ready_engine_id = eng_id
    try:
        import runtime_config as _rc_mod

        _rc_mod._table_ready_engine_id = eng_id
    except Exception:
        pass


def init_db():
    if is_db_read_only_guard_enabled():
        mark_all_tables_ready_read_only()
        logger.info("QP_DB_READ_ONLY_GUARD enabled: init_db() marked models ready without DDL or writes.")
        return
    global _settings_tables_ready_engine_id, _market_tables_ready_engine_id, _intelligence_tables_ready_engine_id, _trend_tables_ready_engine_id, _trading_tables_ready_engine_id, _shadow_tables_ready_engine_id, _bot_tables_ready_engine_id, _alert_tables_ready_engine_id, _monitor_tables_ready_engine_id, _strategy_tables_ready_engine_id, _onchain_tables_ready_engine_id, _local_job_tables_ready_engine_id, _engine_tables_ready_engine_id
    from models import market, market_manifest, local_job, sync, direction_scorecard, score, setting, signal, signal_ledger, trade, intelligence, trend, trading, shadow, bot, alerts, alert, monitor, strategy_registry, onchain, engine_models, service_connection  # noqa: F401
    from sentinel import lease_lock  # noqa: F401
    from services import tv_webhook  # noqa: F401

    if resolve_user_data_dir() is not None:
        configure_local_file_logging()
        env_db = os.environ.get("DATABASE_URL", "").strip()
        has_custom_env_db = bool(env_db) and not _is_default_repo_sqlite_url(env_db)
        default_legacy_dbs = {
            (BASE_DIR / "data" / "quantpilot.db").resolve(),
            (BASE_DIR.parent / "data" / "quantpilot.db").resolve(),
            (Path.cwd() / "data" / "quantpilot.db").resolve(),
            (Path.cwd() / "backend" / "data" / "quantpilot.db").resolve(),
        }
        current_sqlite = _sqlite_path_from_engine(engine)
        target_sqlite = get_sqlite_db_path(ensure_dirs=True)
        if (
            not has_custom_env_db
            and current_sqlite is not None
            and current_sqlite != target_sqlite
            and (
                current_sqlite in default_legacy_dbs
                or _is_default_repo_sqlite_url(str(engine.url))
            )
        ):
            rebind_database_engine(sqlite_url_for_path(target_sqlite))

    with _schema_lock:
        existing_tables = set(inspect(engine).get_table_names())
        missing_tables = [t for t in Base.metadata.sorted_tables if t.name not in existing_tables]
        if missing_tables:
            Base.metadata.create_all(bind=engine, tables=missing_tables)
            existing_tables.update(t.name for t in missing_tables)
        _migrate_columns(engine, existing_tables=existing_tables)
        ensure_strategy_position_version_identity(engine)
        _ensure_engine_partial_unique_indexes(engine)
        _settings_tables_ready_engine_id = id(engine)
        _market_tables_ready_engine_id = id(engine)
        _intelligence_tables_ready_engine_id = id(engine)
        _trend_tables_ready_engine_id = id(engine)
        _trading_tables_ready_engine_id = id(engine)
        _shadow_tables_ready_engine_id = id(engine)
        _bot_tables_ready_engine_id = id(engine)
        _alert_tables_ready_engine_id = id(engine)
        _monitor_tables_ready_engine_id = id(engine)
        _strategy_tables_ready_engine_id = id(engine)
        _onchain_tables_ready_engine_id = id(engine)
        _local_job_tables_ready_engine_id = id(engine)
        _engine_tables_ready_engine_id = id(engine)
    try:
        import runtime_config as _rc_mod

        _rc_mod._table_ready_engine_id = id(engine)
    except Exception:
        pass
    try:
        from storage.local_market_store import cleanup_orphan_parquet_temps

        cleanup_orphan_parquet_temps()
    except Exception:
        pass
    try:
        from jobs.runner import recover_interrupted_local_jobs

        recover_interrupted_local_jobs(engine)
    except Exception:
        pass
    ensure_default_account()
    logger.info("Database tables initialized successfully.")


DEFAULT_STARTING_CASH = 100000.0
_account_init_lock = threading.Lock()


def ensure_default_account(db=None):
    """Return the single simulated account row, creating it safely if missing.

    - Zero-arg call (`ensure_default_account()`, used by `init_db()` and `api/signals.py:_get_account`):
      creates the row if absent, materializes scalar columns, expunges the instance before closing
      its own session, and returns the readable detached `SimulatedAccount`.
    - Session-bound call (`ensure_default_account(db)`): reuses `db` without closing it and returns
      the session-bound `SimulatedAccount`.
    """
    from sqlalchemy.exc import IntegrityError, OperationalError
    from models.trade import SimulatedAccount

    owns_session = db is None
    target_eng = engine if owns_session else (db.bind if db.bind is not None else engine)

    # Guard table creation with _schema_lock (matching ensure_market_tables) so
    # concurrent cold-DB calls never race on non-atomic CREATE TABLE.
    if _trading_tables_ready_engine_id != id(target_eng):
        try:
            with _schema_lock:
                Base.metadata.create_all(bind=target_eng, tables=[SimulatedAccount.__table__])
        except Exception as e:
            logger.error("Could not ensure simulated_account table: %s", e)
            return None

    session = SessionLocal() if owns_session else db
    try:
        account = session.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        if account is None:
            can_reset_snapshot = owns_session or (
                not session.new and not session.dirty and not session.deleted
            )
            # Release any pre-lock read transaction snapshot (critical under SQLite WAL
            # or rollback-journal mode) BEFORE waiting on _account_init_lock.
            if can_reset_snapshot:
                session.rollback()
            with _account_init_lock:
                if can_reset_snapshot:
                    session.rollback()
                account = session.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
                if account is None:
                    account = SimulatedAccount(
                        base_currency="USD",
                        starting_cash=DEFAULT_STARTING_CASH,
                        cash=DEFAULT_STARTING_CASH,
                    )
                    session.add(account)
                    try:
                        session.commit()
                        session.refresh(account)
                        logger.info(
                            "Created simulated account with starting cash %.2f",
                            DEFAULT_STARTING_CASH,
                        )
                    except (OperationalError, IntegrityError):
                        if can_reset_snapshot:
                            session.rollback()
                            account = (
                                session.query(SimulatedAccount)
                                .order_by(SimulatedAccount.id.asc())
                                .first()
                            )
                            if account is None:
                                raise
                        else:
                            raise
        if owns_session and account is not None:
            # Materialize scalar attributes before expunge so detached callers never hit DetachedInstanceError.
            _ = (
                account.id,
                account.base_currency,
                account.starting_cash,
                account.cash,
                account.created_at,
                account.updated_at,
            )
            session.expunge(account)
        return account
    except Exception as e:
        session.rollback()
        logger.error("Could not ensure simulated account: %s", e)
        return None
    finally:
        if owns_session:
            session.close()


# Ensure any pre-existing local SQLite file (e.g. backend/data/quantpilot.db in test fixtures
# that query AppSetting before init_db()) immediately has post-release columns migrated cleanly.
_initial_sqlite_file = _sqlite_path_from_engine(engine)
if (
    is_sqlite
    and resolve_user_data_dir() is None
    and _initial_sqlite_file is not None
    and _initial_sqlite_file.is_file()
    and _initial_sqlite_file.stat().st_size > 0
):
    try:
        _migrate_columns(engine)
    except Exception as _mig_exc:  # pragma: no cover
        logger.warning("Deferred initial SQLite column migration: %s", _mig_exc)
