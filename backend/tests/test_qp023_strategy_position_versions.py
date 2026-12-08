"""QP-023: version-aware StrategyPosition attribution and legacy schema migration."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

import database
from database import SessionLocal
from main import app
from models.trading import StrategyPosition
from trading.execution_service import list_strategy_positions


def _order_payload(**overrides):
    payload = {
        "symbol": "AAPL",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 1,
        "limit_price": 100.0,
        "reference_price": 100.0,
        "stop_loss_price": 90.0,
        "take_profit_price": 120.0,
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def qp023_version_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "qp023_versions_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'qp023_versions.sqlite3'}")
    database.init_db()
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 100.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        database.rebind_database_engine(old_url)


def test_legacy_strategy_positions_migrate_without_data_loss_and_enforce_versions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    db_path = tmp_path / "legacy_strategy_positions.sqlite3"
    eng = create_engine(f"sqlite:///{db_path}", future=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE strategy_positions (
                    id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    strategy_id VARCHAR(64) NOT NULL,
                    strategy_version_id INTEGER,
                    symbol VARCHAR(32) NOT NULL,
                    currency VARCHAR(16) NOT NULL,
                    quantity FLOAT NOT NULL,
                    avg_entry_price FLOAT NOT NULL,
                    realized_pnl FLOAT NOT NULL,
                    updated_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT uq_strategy_position_acct_strat_sym
                        UNIQUE (account_id, strategy_id, symbol)
                )
                """
            )
        )
        conn.execute(
            text(
                "CREATE INDEX ix_strategy_positions_account_id ON strategy_positions (account_id)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX ix_strategy_positions_strategy_id ON strategy_positions (strategy_id)"
            )
        )
        conn.execute(
            text("CREATE INDEX ix_strategy_positions_symbol ON strategy_positions (symbol)")
        )
        conn.execute(
            text(
                """
                INSERT INTO strategy_positions
                    (id, account_id, strategy_id, strategy_version_id, symbol, currency,
                     quantity, avg_entry_price, realized_pnl, updated_at)
                VALUES
                    (1, 10, 'manual', NULL, 'AAPL', 'USD', 3.0, 90.0, 1.5, '2026-01-01 00:00:00'),
                    (2, 10, 'ma_trend_cross', 501, 'MSFT', 'USD', 4.0, 200.0, 2.0, '2026-01-02 00:00:00')
                """
            )
        )

    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    database.ensure_strategy_position_version_identity(eng)

    inspector = inspect(eng)
    unique_columns = {
        tuple(item.get("column_names") or ())
        for item in inspector.get_unique_constraints("strategy_positions")
    }
    assert ("account_id", "strategy_id", "strategy_version_id", "symbol") in unique_columns
    version_column = next(
        item for item in inspector.get_columns("strategy_positions")
        if item["name"] == "strategy_version_id"
    )
    assert version_column["nullable"] is False

    with eng.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT id, strategy_version_id, quantity "
                "FROM strategy_positions ORDER BY id"
            )
        ).fetchall()
    assert [(int(r[0]), int(r[1]), float(r[2])) for r in rows] == [
        (1, 0, 3.0),
        (2, 501, 4.0),
    ]

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO strategy_positions
                    (id, account_id, strategy_id, strategy_version_id, symbol, currency,
                     quantity, avg_entry_price, realized_pnl, updated_at)
                VALUES
                    (3, 10, 'ma_trend_cross', 502, 'MSFT', 'USD', 5.0, 205.0, 0.0, '2026-01-03 00:00:00')
                """
            )
        )
    with pytest.raises(IntegrityError):
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO strategy_positions
                        (id, account_id, strategy_id, strategy_version_id, symbol, currency,
                         quantity, avg_entry_price, realized_pnl, updated_at)
                    VALUES
                        (4, 10, 'ma_trend_cross', 502, 'MSFT', 'USD', 1.0, 206.0, 0.0, '2026-01-04 00:00:00')
                    """
                )
            )
    eng.dispose()


def test_legacy_strategy_positions_conflict_aborts_before_any_data_change(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    db_path = tmp_path / "conflicting_strategy_positions.sqlite3"
    eng = create_engine(f"sqlite:///{db_path}", future=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE strategy_positions (
                    id INTEGER NOT NULL,
                    account_id INTEGER NOT NULL,
                    strategy_id VARCHAR(64) NOT NULL,
                    strategy_version_id INTEGER,
                    symbol VARCHAR(32) NOT NULL,
                    currency VARCHAR(16) NOT NULL,
                    quantity FLOAT NOT NULL,
                    avg_entry_price FLOAT NOT NULL,
                    realized_pnl FLOAT NOT NULL,
                    updated_at DATETIME NOT NULL,
                    PRIMARY KEY (id)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO strategy_positions
                    (id, account_id, strategy_id, strategy_version_id, symbol, currency,
                     quantity, avg_entry_price, realized_pnl, updated_at)
                VALUES
                    (1, 10, 'manual', NULL, 'AAPL', 'USD', 3.0, 90.0, 1.5, '2026-01-01 00:00:00'),
                    (2, 10, 'manual', 0, 'AAPL', 'USD', 4.0, 91.0, 0.5, '2026-01-02 00:00:00')
                """
            )
        )

    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    with pytest.raises(RuntimeError, match="duplicate rows"):
        database.ensure_strategy_position_version_identity(eng)
    eng.dispose()

    verify_eng = create_engine(f"sqlite:///{db_path}", future=True)
    try:
        inspector = inspect(verify_eng)
        assert "strategy_positions_qp023_v2" not in inspector.get_table_names()
        version_column = next(
            item for item in inspector.get_columns("strategy_positions")
            if item["name"] == "strategy_version_id"
        )
        assert version_column["nullable"] is True
        unique_columns = {
            tuple(item.get("column_names") or ())
            for item in inspector.get_unique_constraints("strategy_positions")
        }
        assert ("account_id", "strategy_id", "strategy_version_id", "symbol") not in unique_columns
        with verify_eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, strategy_version_id, quantity "
                    "FROM strategy_positions ORDER BY id"
                )
            ).fetchall()
        assert [(int(r[0]), r[1], float(r[2])) for r in rows] == [
            (1, None, 3.0),
            (2, 0, 4.0),
        ]
    finally:
        verify_eng.dispose()


def test_same_strategy_id_different_versions_keep_isolated_positions_and_sell_guard(
    qp023_version_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    accounts = qp023_version_client.get("/api/trading/accounts")
    assert accounts.status_code == 200, accounts.text
    account_id = int(accounts.json()["accounts"][0]["id"])

    for version_id, quantity in ((501, 3), (502, 4)):
        response = qp023_version_client.post(
            "/api/trading/orders/intent",
            json=_order_payload(
                client_order_id=f"QP023-VERSION-BUY-{version_id}",
                quantity=quantity,
                strategy_id="ma_trend_cross",
                strategy_version_id=version_id,
            ),
        )
        assert response.status_code == 200, response.text
        assert response.json()["order"]["status"] == "FILLED"

    db = SessionLocal()
    try:
        rows = (
            db.query(StrategyPosition)
            .filter_by(account_id=account_id, strategy_id="ma_trend_cross", symbol="AAPL")
            .order_by(StrategyPosition.strategy_version_id.asc())
            .all()
        )
    finally:
        db.close()
    assert [(int(row.strategy_version_id), float(row.quantity)) for row in rows] == [
        (501, 3.0),
        (502, 4.0),
    ]

    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 110.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    oversized_sell = qp023_version_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(
            client_order_id="QP023-VERSION-SELL-BLOCKED",
            side="SELL",
            quantity=5,
            limit_price=110.0,
            reference_price=110.0,
            stop_loss_price=None,
            take_profit_price=None,
            strategy_id="ma_trend_cross",
            strategy_version_id=502,
        ),
    )
    assert oversized_sell.status_code == 200, oversized_sell.text
    blocked = oversized_sell.json()
    assert blocked["order"]["status"] == "RISK_REJECTED"
    assert blocked["risk_evaluation"]["code"] == "STRATEGY_POSITION_OWNERSHIP_EXCEEDED"
    assert blocked["risk_evaluation"]["strategy_version_id"] == 502
    assert blocked["risk_evaluation"]["strategy_owned_qty"] == pytest.approx(4.0)
    assert blocked["risk_evaluation"]["other_strategies_qty"] == pytest.approx(3.0)

    allowed_sell = qp023_version_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(
            client_order_id="QP023-VERSION-SELL-OK",
            side="SELL",
            quantity=4,
            limit_price=110.0,
            reference_price=110.0,
            stop_loss_price=None,
            take_profit_price=None,
            strategy_id="ma_trend_cross",
            strategy_version_id=502,
        ),
    )
    assert allowed_sell.status_code == 200, allowed_sell.text
    assert allowed_sell.json()["order"]["status"] == "FILLED"

    items = list_strategy_positions(account_id=account_id)["items"]
    by_version = {
        item["strategy_version_id"]: item["quantity"]
        for item in items
        if item["strategy_id"] == "ma_trend_cross" and item["symbol"] == "AAPL"
    }
    assert by_version == {501: pytest.approx(3.0), 502: pytest.approx(0.0)}
