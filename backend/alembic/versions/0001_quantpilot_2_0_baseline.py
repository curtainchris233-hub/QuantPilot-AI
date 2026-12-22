"""QuantPilot AI 2.0 baseline SQLite WAL schema, FTS5 search index & PRAGMA user_version=200.

Revision ID: 0001_qp20_baseline
Revises:
Create Date: 2026-12-13 00:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import database

# revision identifiers, used by Alembic.
revision: str = "0001_qp20_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TARGET_SQLITE_USER_VERSION = 200

V2_GLOBAL_SEARCH_FTS_DDL = (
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


def upgrade() -> None:
    """Idempotently create/verify QuantPilot 2.0 core tables, FTS5 index & user_version=200."""
    bind = op.get_bind()
    database.register_all_orm_models()
    # Later models can already be imported by env.py or the running application.
    baseline = [t for t in database.Base.metadata.sorted_tables if not t.info.get("qp21")]
    database.Base.metadata.create_all(bind=bind, tables=baseline, checkfirst=True)

    if getattr(bind.dialect, "name", "") == "sqlite":
        fts5_row = bind.execute(
            sa.text("SELECT sqlite_compileoption_used('ENABLE_FTS5')")
        ).fetchone()
        if fts5_row and int(fts5_row[0]) == 1:
            bind.execute(sa.text(V2_GLOBAL_SEARCH_FTS_DDL))
        bind.execute(sa.text(f"PRAGMA user_version = {TARGET_SQLITE_USER_VERSION}"))


def downgrade() -> None:
    """Safely remove the v2 FTS5 index and reset SQLite PRAGMA user_version to 0."""
    bind = op.get_bind()
    if getattr(bind.dialect, "name", "") == "sqlite":
        op.execute(sa.text("DROP TABLE IF EXISTS v2_global_search_fts"))
        op.execute(sa.text("PRAGMA user_version = 0"))
