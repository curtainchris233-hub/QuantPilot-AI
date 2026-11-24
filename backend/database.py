import logging
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from config import settings

logger = logging.getLogger(__name__)

is_sqlite = settings.DATABASE_URL.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}

try:
    engine = create_engine(
        settings.DATABASE_URL,
        connect_args=connect_args,
        echo=False,
        future=True
    )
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


# Columns added after the initial release. SQLite cannot ALTER a table through
# SQLAlchemy metadata, so we add them explicitly when missing so existing local
# databases keep working without a manual reset.
_ADDED_COLUMNS = {
    "simulated_orders": {
        "notional": "FLOAT DEFAULT 0.0",
        "cash_after": "FLOAT",
        "idempotency_key": "VARCHAR(96)",
        "note": "VARCHAR(255)",
    },
    "portfolio_holdings": {
        "price_updated_at": "DATETIME",
    },
}


def _migrate_columns():
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name in present:
                    continue
                try:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    logger.info("Migrated column %s.%s", table, name)
                except Exception as e:  # pragma: no cover - dialect specific
                    logger.warning("Could not add column %s.%s: %s", table, name, e)


def init_db():
    from models import market, score, setting, signal, trade  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _migrate_columns()
    ensure_default_account()
    logger.info("Database tables initialized successfully.")


DEFAULT_STARTING_CASH = 100000.0


def ensure_default_account():
    """Create the single simulated account row if it does not exist yet."""
    from models.trade import SimulatedAccount

    db = SessionLocal()
    try:
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        if account is None:
            account = SimulatedAccount(
                base_currency="USD",
                starting_cash=DEFAULT_STARTING_CASH,
                cash=DEFAULT_STARTING_CASH,
            )
            db.add(account)
            db.commit()
            logger.info("Created simulated account with starting cash %.2f", DEFAULT_STARTING_CASH)
        return None
    except Exception as e:
        db.rollback()
        logger.error("Could not ensure simulated account: %s", e)
        return None
    finally:
        db.close()
