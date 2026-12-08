"""交易页快照必须跟得上本地模拟账本，不能成交后还显示旧权益。"""

from __future__ import annotations

from datetime import datetime, timedelta

import database
from models.trading import AccountSnapshot, BrokerAccount
from trading.execution_service import _local_paper_snapshot_is_stale


def _local_paper_account(db) -> BrokerAccount:
    acct = db.query(BrokerAccount).filter_by(broker="local_paper").first()
    if acct is None:
        acct = BrokerAccount(
            name="QuantPilot 本地模拟盘",
            broker="local_paper",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            status="ACTIVE",
            is_default=True,
        )
        db.add(acct)
        db.commit()
        db.refresh(acct)
    return acct


def test_snapshot_older_than_ledger_is_stale():
    database.init_db()
    db = database.SessionLocal()
    try:
        acct = _local_paper_account(db)
        fresh = AccountSnapshot(
            account_id=acct.id,
            base_currency="USD",
            total_equity=100000.0,
            available_cash=100000.0,
            holdings_value=0.0,
            unrealized_pnl=0.0,
            synced_at=datetime.utcnow() + timedelta(hours=1),
        )
        stale = AccountSnapshot(
            account_id=acct.id,
            base_currency="USD",
            total_equity=100000.0,
            available_cash=100000.0,
            holdings_value=0.0,
            unrealized_pnl=0.0,
            synced_at=datetime(2000, 1, 1, 0, 0, 0),
        )
        db.add_all([fresh, stale])
        db.commit()
        db.refresh(fresh)
        db.refresh(stale)

        assert _local_paper_snapshot_is_stale(db, acct, fresh) is False
        assert _local_paper_snapshot_is_stale(db, acct, stale) is True
        assert _local_paper_snapshot_is_stale(db, acct, None) is True
    finally:
        db.rollback()
        db.close()
