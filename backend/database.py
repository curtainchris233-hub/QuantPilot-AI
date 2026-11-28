import logging
import threading
from typing import Optional
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from config import settings

logger = logging.getLogger(__name__)

is_sqlite = settings.DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}

try:
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args=connect_args,
        echo=False,
        future=True,
    )
    if is_sqlite:
        @event.listens_for(engine, "connect")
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


# Columns added after the initial release. SQLite/PostgreSQL tables created
# before these columns existed are migrated in place via dialect-safe DDL.
# Format: table -> column -> (sqlite_ddl, postgres_ddl)
_ADDED_COLUMNS = {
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
    "historical_bars": {
        "adjustment_mode": ("VARCHAR(32) DEFAULT 'adjusted'", "VARCHAR(32) DEFAULT 'adjusted'"),
        "market_tz": ("VARCHAR(64)", "VARCHAR(64)"),
        "currency": ("VARCHAR(16)", "VARCHAR(16)"),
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
}


def _has_unique_symbol_date(inspector) -> bool:
    """Return True if historical_bars already enforces uniqueness on (symbol, date)."""
    target = ("symbol", "date")
    for uc in inspector.get_unique_constraints("historical_bars"):
        if tuple(uc.get("column_names") or ()) == target:
            return True
    for idx in inspector.get_indexes("historical_bars"):
        if idx.get("unique") and tuple(idx.get("column_names") or ()) == target:
            return True
    return False


def _migrate_columns(target_engine=None):
    eng = target_engine or engine
    is_pg = eng.dialect.name == "postgresql"
    inspector = inspect(eng)
    existing_tables = set(inspector.get_table_names())

    with eng.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl_pair in columns.items():
                if name in present:
                    continue
                ddl = ddl_pair[1] if is_pg else ddl_pair[0]
                try:
                    # Savepoint isolates any single DDL failure so a PostgreSQL transaction is never poisoned.
                    with conn.begin_nested():
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    logger.info("Migrated column %s.%s", table, name)
                except Exception as e:  # pragma: no cover - dialect specific
                    logger.warning("Could not add column %s.%s: %s", table, name, e)

        if "historical_bars" in existing_tables and not _has_unique_symbol_date(inspector):
            try:
                with conn.begin_nested():
                    # Collapse legacy duplicates keeping the newest (highest id) row per (symbol, date).
                    conn.execute(
                        text(
                            "DELETE FROM historical_bars "
                            "WHERE id NOT IN ("
                            "  SELECT MAX(id) FROM historical_bars GROUP BY symbol, date"
                            ")"
                        )
                    )
                    conn.execute(
                        text(
                            "CREATE UNIQUE INDEX IF NOT EXISTS uq_historical_bars_symbol_date "
                            "ON historical_bars (symbol, date)"
                        )
                    )
                logger.info("Deduplicated historical_bars and created uq_historical_bars_symbol_date")
            except Exception as e:  # pragma: no cover - dialect specific
                logger.warning(
                    "Could not create unique index on historical_bars(symbol, date): %s", e
                )


_schema_lock = threading.Lock()
_market_tables_ready_engine_id: Optional[int] = None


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

        Base.metadata.create_all(
            bind=eng,
            tables=[
                StockQuote.__table__,
                HistoricalBar.__table__,
                DataSourceHealth.__table__,
                FundamentalSnapshotRecord.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _market_tables_ready_engine_id = id(eng)


_intelligence_tables_ready_engine_id: Optional[int] = None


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
        if target_engine is None:
            _intelligence_tables_ready_engine_id = id(eng)


_trend_tables_ready_engine_id: Optional[int] = None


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
        if target_engine is None:
            _trend_tables_ready_engine_id = id(eng)


_trading_tables_ready_engine_id: Optional[int] = None


def ensure_trading_tables(target_engine=None) -> None:
    """Idempotently create broker/risk/execution tables when FastAPI lifespan has not run."""
    global _trading_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _trading_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _trading_tables_ready_engine_id == id(eng):
            return
        from models.trading import BrokerAccount, AccountSnapshot, RiskPolicy, ExecutionOrder, StrategyPosition
        from models.trade import SimulatedAccount, SimulatedOrder, PortfolioHolding

        Base.metadata.create_all(
            bind=eng,
            tables=[
                BrokerAccount.__table__,
                AccountSnapshot.__table__,
                RiskPolicy.__table__,
                ExecutionOrder.__table__,
                StrategyPosition.__table__,
                SimulatedAccount.__table__,
                SimulatedOrder.__table__,
                PortfolioHolding.__table__,
            ],
        )
        _migrate_columns(eng)
        if target_engine is None:
            _trading_tables_ready_engine_id = id(eng)


_shadow_tables_ready_engine_id: Optional[int] = None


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


_bot_tables_ready_engine_id: Optional[int] = None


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


_alert_tables_ready_engine_id: Optional[int] = None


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


_monitor_tables_ready_engine_id: Optional[int] = None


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


_strategy_tables_ready_engine_id: Optional[int] = None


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


_onchain_tables_ready_engine_id: Optional[int] = None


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


def init_db():
    global _market_tables_ready_engine_id, _intelligence_tables_ready_engine_id, _trend_tables_ready_engine_id, _trading_tables_ready_engine_id, _shadow_tables_ready_engine_id, _bot_tables_ready_engine_id, _alert_tables_ready_engine_id, _monitor_tables_ready_engine_id, _strategy_tables_ready_engine_id, _onchain_tables_ready_engine_id
    from models import market, score, setting, signal, signal_ledger, trade, intelligence, trend, trading, shadow, bot, alerts, alert, monitor, strategy_registry, onchain  # noqa: F401
    from sentinel import lease_lock  # noqa: F401
    from services import tv_webhook  # noqa: F401

    with _schema_lock:
        Base.metadata.create_all(bind=engine)
        _migrate_columns(engine)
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

