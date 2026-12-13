"""Alembic migration environment for QuantPilot AI 2.0 (ADR-04).

Dynamically resolves the target database URL from ``backend/database.py`` while
honoring ``QUANTPILOT_USER_DATA_DIR`` and ``DATABASE_URL`` environment variables,
configures SQLite WAL pragmas, and enables ``render_as_batch=True`` on SQLite.
"""

from __future__ import annotations

from logging.config import fileConfig
import os
from pathlib import Path
import sys
from typing import Any, Dict

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import (
    _is_default_repo_sqlite_url,
    get_sqlite_db_path,
    resolve_user_data_dir,
    settings,
    sqlite_url_for_path,
)
import database

config = context.config

if config.config_file_name is not None and not config.attributes.get("skip_logging_config"):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

database.register_all_orm_models()
target_metadata = database.Base.metadata


def _resolve_target_database_url() -> str:
    """Resolve runtime DATABASE_URL with explicit attribute > env > userData > engine precedence."""
    explicit_attr = str(config.attributes.get("database_url") or "").strip()
    if explicit_attr:
        return database._normalize_database_url(explicit_attr)

    env_db = os.environ.get("DATABASE_URL", "").strip()
    if env_db and not _is_default_repo_sqlite_url(env_db):
        return database._normalize_database_url(env_db)

    if resolve_user_data_dir() is not None:
        return database._normalize_database_url(
            sqlite_url_for_path(get_sqlite_db_path(ensure_dirs=True))
        )

    if env_db:
        return database._normalize_database_url(env_db)

    cfg_url = str(config.get_main_option("sqlalchemy.url") or "").strip()
    if cfg_url and not _is_default_repo_sqlite_url(cfg_url):
        return database._normalize_database_url(cfg_url)

    engine_url = str(getattr(database.engine, "url", "") or "").strip()
    if engine_url:
        return database._normalize_database_url(engine_url)

    return database._normalize_database_url(settings.DATABASE_URL)


def _ensure_sqlite_parent_dir(url: str) -> None:
    if not url.startswith("sqlite:///"):
        return
    raw_path = url[len("sqlite:///") :].split("?", 1)[0].strip()
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file::memory:"):
        return
    db_file = Path(raw_path).expanduser()
    if not db_file.is_absolute():
        db_file = (BACKEND_DIR / db_file).resolve()
    db_file.parent.mkdir(parents=True, exist_ok=True)


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _resolve_target_database_url()
    is_sqlite = url.startswith("sqlite")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=is_sqlite,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode with SQLite WAL & batch-mode safety."""
    url = _resolve_target_database_url()
    is_sqlite = url.startswith("sqlite")
    _ensure_sqlite_parent_dir(url)

    connect_args: Dict[str, Any] = (
        {"check_same_thread": False, "timeout": 30} if is_sqlite else {"connect_timeout": 10}
    )
    connectable = create_engine(
        url,
        poolclass=NullPool,
        connect_args=connect_args,
        future=True,
    )
    if is_sqlite:
        database._attach_sqlite_pragmas(connectable)

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=is_sqlite,
                compare_type=True,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
