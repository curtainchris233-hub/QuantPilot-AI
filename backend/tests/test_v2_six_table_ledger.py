"""PR-06 integration tests against migrated files and the in-memory ORM path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError

import database
from models.v2_ledger import Account, EquitySnapshot, LEDGER_TABLES
from models.v2_signals import SignalPosteriorOutcome, UnifiedSignalEvent
from quant_engine.a09_signal_hub import A09SignalHub
from security.ledger_audit_standalone import (
    audit_sqlite_ledger, audit_v2_six_table_ledger, run_sandbox_restore_dry_run,
)
from strategy_lab.verifier import evaluate_stage11_shadow_orders
from trading.ledger_v2 import (
    CrossBookAggregationError, aggregate_cash_balance, record_fill, select_forward_shadow_fills,
)

BACKEND = Path(__file__).resolve().parents[1]
BASELINE = "0001_qp20_baseline"
HEAD = "0002_qp21_six_table_ledger_a09"
LEDGER = {"accounts", "ledger_orders", "ledger_fills", "ledger_cash_events", "position_lots", "equity_snapshots"}
SIGNALS = {"v2_unified_signal_events", "v2_signal_deliveries", "v2_signal_posterior_outcomes"}
NOW = "2026-01-02T14:30:00Z"
SIGNAL = dict(consumer_id="a09", strategy_id="s", snapshot_id="s1", symbol="NVDA", timeframe="1d",
              bar_close_utc="2025-12-31T21:00:00Z", transition_type="ENTRY")


def _config(path):
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.attributes.update(database_url=f"sqlite:///{path.as_posix()}", skip_logging_config=True)
    return cfg


def _account(engine, aid="a", book="SHADOW_VIRTUAL", currency="USD"):
    with engine.begin() as conn:
        conn.execute(Account.__table__.insert().values(
            account_id=aid, book_type=book, base_currency=currency, initial_cash=1000, cash_balance=1000,
            created_at_utc=NOW, updated_at_utc=NOW,
        ))


def _post(engine, **values):
    defaults = dict(account_id="a", symbol="NVDA", side="BUY", quantity=2, fill_price=100,
                    fee=1, execution_origin="FORWARD", filled_at_utc=NOW)
    return record_fill(engine, **(defaults | values))


@pytest.fixture
def ledger(tmp_path):
    path = tmp_path / "ledger.db"
    command.upgrade(_config(path), "head")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    database._attach_sqlite_pragmas(engine)
    try:
        _account(engine)
        yield engine
    finally:
        engine.dispose()


def test_alembic_roundtrip_and_real_baseline(tmp_path):
    path = tmp_path / "roundtrip.db"
    cfg = _config(path)

    def schema(version, revision):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (version,)
            assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [(revision,)]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert {"broker_accounts", "execution_orders", "execution_fills", "v2_global_search_fts"} <= tables
            assert tables & (LEDGER | SIGNALS) == (LEDGER | SIGNALS if version == 210 else set())
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            if version == 210:
                assert {r[1] for r in db.execute("PRAGMA table_list") if r[5]} >= LEDGER
            # SQLite retains its internal AUTOINCREMENT catalog after the last table is dropped.
            if version == 200 and "sqlite_sequence" in tables:
                assert db.execute("SELECT * FROM sqlite_sequence").fetchall() == []
            return db.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name != 'sqlite_sequence' ORDER BY name"
            ).fetchall()

    command.upgrade(cfg, BASELINE)
    old = schema(200, BASELINE)
    command.upgrade(cfg, "head")
    new = schema(210, HEAD)
    command.downgrade(cfg, "-1")
    assert schema(200, BASELINE) == old
    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    assert schema(210, HEAD) == new


def test_upgrade_restores_missing_guards_on_orm_created_tables(tmp_path):
    path = tmp_path / "existing.db"
    cfg = _config(path)
    command.upgrade(cfg, BASELINE)
    engine = create_engine(cfg.attributes["database_url"])
    try:
        database.Base.metadata.create_all(bind=engine, tables=LEDGER_TABLES)
        _account(engine)
        _post(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER trg_ledger_fills_update")
            conn.exec_driver_sql("DROP INDEX idx_ledger_fills_ext_dedupe")
        command.upgrade(cfg, "head")
        assert any(i["name"] == "idx_ledger_fills_ext_dedupe" and i["unique"]
                   for i in inspect(engine).get_indexes("ledger_fills"))
        with engine.begin() as conn, pytest.raises(IntegrityError, match="LEDGER_FILL_IMMUTABLE"):
            conn.exec_driver_sql("UPDATE ledger_fills SET fee=0")
        assert audit_v2_six_table_ledger(path)["ok"]
    finally:
        engine.dispose()


def test_live_execution_lock_insert_update_and_trigger(ledger):
    with ledger.begin() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        for sql in (
            "UPDATE accounts SET live_execution_locked_off=0",
            "INSERT INTO accounts VALUES ('b','LOCAL_PAPER','USD',0,0,1,0,'t','t')",
        ):
            with pytest.raises(IntegrityError, match="CHECK constraint failed: live_execution_locked_off = 1"):
                conn.exec_driver_sql(sql)
        conn.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        try:
            with pytest.raises(IntegrityError, match="LIVE_EXECUTION_LOCKED_OFF"):
                conn.exec_driver_sql("UPDATE accounts SET live_execution_locked_off=0")
        finally:
            conn.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
        assert conn.exec_driver_sql("SELECT live_execution_locked_off FROM accounts").all() == [(1,)]


@pytest.mark.parametrize("status", ["UNATTRIBUTED", "ATTRIBUTED_DEVIATED"])
def test_fill_and_cash_immutable_attribution_cannot_be_promoted(ledger, status):
    _post(ledger, attribution_status=status, strategy_snapshot_id="s" if status.endswith("DEVIATED") else None)
    with ledger.begin() as conn:
        for sql in (
            "UPDATE ledger_fills SET fee=0", "DELETE FROM ledger_fills",
            "UPDATE ledger_fills SET attribution_status='ATTRIBUTED_STRICT'",
            "INSERT OR REPLACE INTO ledger_fills SELECT * FROM ledger_fills",
        ):
            with pytest.raises(IntegrityError, match="LEDGER_FILL_IMMUTABLE"):
                conn.exec_driver_sql(sql)
        with pytest.raises(IntegrityError, match="LEDGER_ORDER_PROVENANCE_IMMUTABLE"):
            conn.exec_driver_sql("UPDATE ledger_orders SET attribution_status='ATTRIBUTED_STRICT', strategy_snapshot_id='s'")
        for sql in ("UPDATE ledger_cash_events SET amount=1", "DELETE FROM ledger_cash_events"):
            with pytest.raises(IntegrityError, match="LEDGER_CASH_IMMUTABLE"):
                conn.exec_driver_sql(sql)
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.exec_driver_sql("DELETE FROM ledger_orders")
        with pytest.raises(IntegrityError, match="FOREIGN KEY"):
            conn.exec_driver_sql("UPDATE ledger_orders SET book_type='LOCAL_PAPER'")


def test_book_isolation_forward_strict_only_and_external_dedupe(ledger):
    _account(ledger, "paper", "LOCAL_PAPER")
    _account(ledger, "other")
    assert aggregate_cash_balance(ledger, ["a", "other"]) == 2000
    with pytest.raises(CrossBookAggregationError) as error:
        aggregate_cash_balance(ledger, ["a", "paper"])
    assert error.value.status_code == 400
    strict = dict(attribution_status="ATTRIBUTED_STRICT", strategy_snapshot_id="s1")
    fid = _post(ledger, **strict, external_fill_id="external")
    assert _post(ledger, **strict, external_fill_id="external") == fid
    with pytest.raises(ValueError, match="内容不一致"):
        _post(ledger, **strict, quantity=1, external_fill_id="external")
    _post(ledger, **strict, account_id="paper", external_fill_id="external")
    _post(ledger, execution_origin="BACKFILL", **strict)
    _post(ledger, execution_origin="REPLAY", **strict)
    _post(ledger, attribution_status="ATTRIBUTED_DEVIATED", strategy_snapshot_id="s1")
    _post(ledger, quantity=1)
    assert [f["fill_id"] for f in select_forward_shadow_fills(ledger)] == [fid]
    assert select_forward_shadow_fills(ledger, strategy_snapshot_id="s2") == []
    assert audit_v2_six_table_ledger(ledger.url.database)["ok"]


def test_stage11_raw_open_fills_and_deviations_cannot_graduate(ledger):
    _post(ledger, attribution_status="ATTRIBUTED_STRICT", strategy_snapshot_id="s1")
    raw = select_forward_shadow_fills(ledger)
    assert evaluate_stage11_shadow_orders(raw, elapsed_days=20)["closed_forward_trades"] == 0
    closed = dict(raw[0], action="SELL_EXIT", pnl=1)
    invalid = [dict(closed, attribution_status=state) for state in ("UNATTRIBUTED", "ATTRIBUTED_DEVIATED")]
    invalid += [dict(closed, execution_origin=origin) for origin in ("BACKFILL", "REPLAY")]
    invalid.append(dict(closed, book_type="LOCAL_PAPER"))
    result = evaluate_stage11_shadow_orders([closed, *invalid], elapsed_days=20)
    assert result["closed_forward_trades"] == 1 and result["excluded_orders_count"] == len(invalid)
    assert not result["passed"]


def test_atomic_fifo_fee_and_rollback(ledger):
    _post(ledger)
    _post(ledger, quantity=1, fill_price=90, filled_at_utc="2026-01-02T15:00:00Z")
    with pytest.raises(ValueError, match="现金不足"):
        _post(ledger, quantity=10, filled_at_utc="2026-01-02T16:00:00Z")
    with pytest.raises(ValueError, match="可卖持仓不足"):
        _post(ledger, side="SELL", quantity=4, filled_at_utc="2026-01-02T16:00:00Z")
    assert aggregate_cash_balance(ledger, ["a"]) == 708
    _post(ledger, side="SELL", quantity=2.5, filled_at_utc="2026-01-02T17:00:00Z")
    assert aggregate_cash_balance(ledger, ["a"]) == 957
    with ledger.connect() as conn:
        assert conn.exec_driver_sql("SELECT quantity_open FROM position_lots ORDER BY acquired_at_utc").all() == [(0,), (0.5,)]
        for table, expected in (("ledger_orders", 3), ("ledger_fills", 3), ("ledger_cash_events", 6)):
            assert conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == expected
    assert audit_v2_six_table_ledger(ledger.url.database)["ok"]


def test_concurrent_replay_posts_only_once(ledger):
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: _post(ledger, external_fill_id="same"), range(8)))
    assert len(set(ids)) == 1
    assert aggregate_cash_balance(ledger, ["a"]) == 799
    assert audit_v2_six_table_ledger(ledger.url.database)["ok"]


def test_a_share_unlock_across_weekend(ledger):
    _account(ledger, "cn", "LOCAL_PAPER", "CNY")
    trade = dict(account_id="cn", symbol="600519.SH", quantity=100, fill_price=5)
    _post(ledger, **trade, filled_at_utc="2026-01-09T02:00:00Z")
    with pytest.raises(ValueError, match="解锁日"):
        _post(ledger, **trade, side="SELL", filled_at_utc="2026-01-09T05:00:00Z")
    with ledger.connect() as conn:
        assert conn.exec_driver_sql("SELECT t_plus_one_unlock_date FROM position_lots").scalar_one() == "2026-01-12"
    _post(ledger, **trade, side="SELL", filled_at_utc="2026-01-12T02:00:00Z")
    assert aggregate_cash_balance(ledger, ["cn"]) == 998


@pytest.fixture
def clean(ledger):
    _post(ledger)
    with ledger.begin() as conn:
        conn.execute(EquitySnapshot.__table__.insert().values(
            snapshot_id="q", account_id="a", as_of_utc=NOW, cash_balance=799, market_value=200,
            total_equity=999, equity_complete=1,
        ))
    return Path(ledger.url.database)


@pytest.mark.parametrize(("sql", "code"), [
    ("UPDATE accounts SET cash_balance=cash_balance+0.05", "V2_CASH_RECONCILIATION_FAILED"),
    ("DELETE FROM ledger_orders", "V2_ORPHAN_FILL_ORDER"),
    ("UPDATE position_lots SET quantity_open=3", "V2_POSITION_QTY_MISMATCH"),
    ("DELETE FROM position_lots", "V2_POSITION_QTY_MISMATCH"),
    ("UPDATE equity_snapshots SET unvalued_positions_json='[\"NVDA\"]'", "V2_UNVALUED_EQUITY_COMPLETE_INCONSISTENCY"),
    ("UPDATE ledger_orders SET book_type='LOCAL_PAPER'", "CROSS_BOOK_CONTAMINATION"),
    ("DROP TRIGGER trg_ledger_orders_update; UPDATE ledger_orders SET execution_origin='BACKFILL'", "BACKFILL_CONTAMINATION"),
    ("DROP TRIGGER trg_ledger_fills_update; UPDATE ledger_fills SET side='SELL'", "V2_OVERSELL"),
    ("PRAGMA ignore_check_constraints=ON; UPDATE position_lots SET quantity_open=-1", "V2_NEGATIVE_POSITION"),
    ("DROP TRIGGER trg_accounts_update; PRAGMA ignore_check_constraints=ON; "
     "UPDATE accounts SET live_execution_locked_off=0", "LIVE_EXECUTION_LOCK_VIOLATION"),
])
def test_independent_audit_detects_corrupt_files(clean, sql, code):
    # Simulate an externally damaged backup, outside the application connection.
    with closing(sqlite3.connect(clean)) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.executescript(sql)
    for audit in (audit_v2_six_table_ledger, audit_sqlite_ledger):
        result = audit(clean)
        assert not result["ok"]
        assert code in {f["code"] for f in result["failures"]}


def test_disclosed_incomplete_snapshot_and_one_cent_boundary(clean, ledger):
    with ledger.begin() as conn:
        conn.exec_driver_sql("UPDATE accounts SET cash_balance=799.01, equity_complete=0")
        conn.exec_driver_sql(
            "UPDATE equity_snapshots SET market_value=0, total_equity=799, "
            "equity_complete=0, unvalued_positions_json='[\"NVDA\"]'"
        )
    assert audit_v2_six_table_ledger(clean)["ok"]
    with ledger.begin() as conn:
        conn.exec_driver_sql("UPDATE accounts SET equity_complete=1")
    assert "V2_UNVALUED_EQUITY_COMPLETE_INCONSISTENCY" in {
        item["code"] for item in audit_v2_six_table_ledger(clean)["failures"]
    }


def test_five_invariants_cli_and_restore_without_app_imports(clean, ledger):
    report = audit_v2_six_table_ledger(clean)
    assert report["ok"] and report["fail_count"] == 0 and report["v2_accounts"] == 1
    assert len(report["invariants"]) == 5 and all(v["ok"] for v in report["invariants"].values())
    cmd = [sys.executable, "-S", str(BACKEND.parent / "scripts/verify_ledger_independent.py"),
           "--db-path", str(clean), "--json"]
    for expected in (0, 1):
        if expected:
            with ledger.begin() as conn:
                conn.exec_driver_sql("UPDATE accounts SET cash_balance=cash_balance+0.05")
        proc = subprocess.run(cmd, capture_output=True)
        assert proc.returncode == expected, proc.stderr
        assert json.loads(proc.stdout)["fail_count"] == expected
        with ledger.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        assert run_sandbox_restore_dry_run(clean)["can_hot_swap"] is (expected == 0)


def test_a09_migrated_events_one_delivery_and_distinct_outcomes(ledger):
    assert SIGNALS <= set(inspect(ledger).get_table_names())
    emitted = A09SignalHub(ledger).emit_signal(**SIGNAL)
    repeated = A09SignalHub(ledger).emit_signal(**SIGNAL)
    assert emitted["delivered"] and repeated["deduplicated"] and not repeated["delivered"]
    assert emitted["event_id"] == repeated["event_id"]
    with ledger.begin() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM v2_unified_signal_events").scalar_one() == 1
        assert conn.exec_driver_sql("SELECT event_id, status FROM v2_signal_deliveries").all() == [
            (emitted["event_id"], "DELIVERED")
        ]
        for track in ("v1_legacy_12bar", "direction_multi_h_v2", "plan_outcome_1_5d_v2", "invalid"):
            stmt = SignalPosteriorOutcome.__table__.insert().values(
                outcome_id=track, event_id=emitted["event_id"], track=track, horizon="1d",
                realized_return_pct=None, evaluated_at_utc=NOW,
            )
            if track == "invalid":
                with pytest.raises(IntegrityError, match="CHECK"):
                    conn.execute(stmt)
            else:
                conn.execute(stmt)
        assert conn.execute(select(SignalPosteriorOutcome.realized_return_pct)).scalars().all() == [None] * 3


def test_adopt_preexisting_a09_table_and_in_memory_fallback(tmp_path):
    path = tmp_path / "old.db"
    cfg = _config(path)
    command.upgrade(cfg, BASELINE)
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    memory = create_engine("sqlite://")
    try:
        event = A09SignalHub(memory).emit_signal(**SIGNAL)
        assert SIGNALS <= set(inspect(memory).get_table_names())
        with memory.connect() as conn:
            existing = conn.execute(select(UnifiedSignalEvent.__table__)).mappings().one()
        UnifiedSignalEvent.__table__.create(engine)
        with engine.begin() as conn:
            conn.execute(UnifiedSignalEvent.__table__.insert(), dict(existing))
        command.upgrade(cfg, "head")
        replay = A09SignalHub(engine).emit_signal(**SIGNAL)
        assert replay["deduplicated"] and replay["event_id"] == event["event_id"]
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT count(*) FROM v2_signal_deliveries").scalar_one() == 0
    finally:
        memory.dispose()
        engine.dispose()
