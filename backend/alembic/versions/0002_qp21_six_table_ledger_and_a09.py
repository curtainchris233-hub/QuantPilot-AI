"""SQLite 2.1 immutable ledger and A09 signal center."""

from alembic import op
from sqlalchemy import CheckConstraint, inspect

from database import Base
from models.v2_ledger import LEDGER_TABLES, LEDGER_TRIGGERS
from models.v2_signals import A09_TABLES

revision = "0002_qp21_six_table_ledger_a09"
down_revision = "0001_qp20_baseline"
branch_labels = None
depends_on = None

TARGET_SQLITE_USER_VERSION = 210
_TABLES = LEDGER_TABLES + A09_TABLES


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return

    # A09 events may predate Alembic. Keep their IDs, payloads and replay keys.
    inspector = inspect(bind)
    names = set(inspector.get_table_names())
    existing = [t for t in _TABLES if t.name in names]
    for table in existing:
        columns = {c["name"] for c in inspector.get_columns(table.name)}
        if missing := set(table.c.keys()) - columns:
            raise RuntimeError(f"{table.name} 缺少 2.1 字段 {sorted(missing)}，已停止升级以保留原库")
        if table in LEDGER_TABLES:
            # Never stamp a same-named, unprotected table as a 2.1 ledger.
            checks = {c["sqltext"] for c in inspector.get_check_constraints(table.name)}
            required = {str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)}
            foreign_keys = {
                (tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"]))
                for fk in inspector.get_foreign_keys(table.name)
            }
            required_keys = {
                (tuple(fk.column_keys), fk.referred_table.name, tuple(e.column.name for e in fk.elements))
                for fk in table.foreign_key_constraints
            }
            strict = bind.exec_driver_sql(
                "SELECT strict FROM pragma_table_list WHERE schema='main' AND name=?", (table.name,)
            ).scalar_one()
            if not strict or not required <= checks or not required_keys <= foreign_keys:
                raise RuntimeError(f"{table.name} 缺少 2.1 账本约束，已停止升级以保留原库")
    Base.metadata.create_all(bind=bind, tables=_TABLES, checkfirst=True)
    for table in existing:
        for index in table.indexes:
            index.create(bind, checkfirst=True)
        for ddl in LEDGER_TRIGGERS.get(table.name, ()):
            bind.exec_driver_sql(ddl)
    bind.exec_driver_sql(f"PRAGMA user_version = {TARGET_SQLITE_USER_VERSION}")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLAlchemy drops dependent tables first. SQLite removes their triggers.
        Base.metadata.drop_all(bind=bind, tables=_TABLES, checkfirst=True)
        bind.exec_driver_sql("PRAGMA user_version = 200")
