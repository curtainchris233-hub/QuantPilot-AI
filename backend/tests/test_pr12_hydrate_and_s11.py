"""PR-12. Offline only, with isolated lake storage and real SQLite migrations."""

from collections import Counter
from contextlib import closing
from datetime import datetime
from importlib import import_module
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from data_gateway import openbb_providers, providers
from data_gateway.symbols import resolve_symbol_identity
from models.market import FundamentalSnapshotRecord
from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import LocalMarketStore
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
from trading.ledger_v2 import record_fill, select_forward_shadow_fills

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*args, **kwargs):
        pytest.fail("本组测试禁止外部网络访问")

    monkeypatch.setattr(socket, "getaddrinfo", block)
    monkeypatch.setattr(socket.socket, "connect", block)
    monkeypatch.syspath_prepend(str(SCRIPTS))


@pytest.fixture
def lake():
    return import_module("hydrate_local_research_lake")


@pytest.fixture
def shadow():
    return import_module("start_s11_shadow_forward")


def test_expanded_universe_is_canonical_and_sec_only_includes_domestic_filers(lake):
    assert list(map(len, (lake.EXPANDED_US_SYMBOLS, lake.EXPANDED_HK_SYMBOLS, lake.EXPANDED_CN_SYMBOLS,
                          lake.EXPANDED_CRYPTO_SYMBOLS))) == [100, 20, 20, 5]
    identities = [resolve_symbol_identity(s) for s in lake.EXPANDED_UNIVERSE]
    assert len({i["canonical"] for i in identities}) == len(identities) == 145
    assert len({i["yahoo"] for i in identities}) == 145
    assert Counter(i["market"] for i in identities) == {"us_equity": 100, "hk_equity": 20, "a_share": 20, "crypto": 5}
    assert tuple(i["canonical"] for i in identities) == lake.EXPANDED_UNIVERSE
    sec = set(lake.EXPANDED_SEC_SYMBOLS)
    assert len(sec) == len(lake.EXPANDED_SEC_SYMBOLS) == 50
    assert sec < set(lake.EXPANDED_US_SYMBOLS)
    assert sec.isdisjoint(set(lake.EXPANDED_US_ETFS) | {"TSM", "ASML"})
    assert set(lake.DEFAULT_UNIVERSE) <= set(lake.EXPANDED_UNIVERSE)
    assert len(lake.DEFAULT_UNIVERSE) == 24 and len(lake.DEFAULT_SEC_SYMBOLS) == 8


@pytest.mark.parametrize("script", ["hydrate_local_research_lake", "start_s11_shadow_forward"])
def test_dry_run_starts_without_network_database_or_writes(tmp_path, script):
    # Cover import-time side effects in a fresh interpreter with no existing user data.
    guard = """
import os, runpy, sys
def audit(event, args):
    if event == "open":
        if not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            return
    elif not (event.startswith("socket.") or event in ("sqlite3.connect", "os.mkdir", "os.rename", "os.remove")):
        return
    raise AssertionError((event, args))
sys.addaudithook(audit)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    flags = (["--profile", "expanded", "--json", "--checkpoint-file", "cp.json", "--summary-file", "summary.json"]
             if script.startswith("hydrate") else ["--db-path", "test.db"])
    p = subprocess.run(
        [sys.executable, "-c", guard, str(SCRIPTS / f"{script}.py"), "--dry-run", *flags],
        env={**os.environ, "QUANTPILOT_USER_DATA_DIR": str(tmp_path / "user"), "PYTHONUTF8": "1",
             "SEC_EDGAR_USER_AGENT": ""}, cwd=tmp_path, capture_output=True, encoding="utf-8",
    )
    assert p.returncode == 0, p.stderr
    report = json.loads(p.stdout)
    assert report["dry_run"] and not list(tmp_path.iterdir())
    if script.startswith("hydrate"):
        assert report["status_counts"] == {"PLANNED": 445, "SKIPPED_UNSUPPORTED_MARKET": 40}
        assert "User-Agent" in p.stderr and len(report["requested_sec_symbols"]) == 50


def test_compact_and_overrides(lake, capsys):
    assert lake.main(["--dry-run", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["requested_symbols"] == list(lake.DEFAULT_UNIVERSE)
    assert report["requested_sec_symbols"] == list(lake.DEFAULT_SEC_SYMBOLS)
    assert lake.main(["--dry-run", "--json", "--profile", "expanded", "--symbols", "700.HK,0700.hk,aapl,SPY",
                      "--intervals", "1H,60m,240m"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["requested_symbols"] == ["0700.HK", "AAPL", "SPY"]
    assert report["requested_sec_symbols"] == ["AAPL"]
    assert report["requested_intervals"] == ["1h", "4h"]


@pytest.fixture
def isolated_lake(tmp_path, monkeypatch):
    engine = create_engine("sqlite://")
    for model in (FundamentalSnapshotRecord, ParquetSnapshotManifest):
        model.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "market")
    store._open_session = sessions
    monkeypatch.setattr("storage.local_market_store.local_market_store", store)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessions)
    monkeypatch.setattr(database, "ensure_market_tables", lambda: None)
    try:
        yield store
    finally:
        engine.dispose()


def _bars():
    row = dict(date="2025-01-02", open=10, high=12, low=9, close=11, volume=100)
    return providers.BarFetchResult([row], "yfinance", "raw")


def test_resume_after_rate_limit_is_per_pair_and_writes_atomic_json(lake, isolated_lake, tmp_path, capsys, monkeypatch):
    checkpoint = tmp_path / "cp.json"
    summary = tmp_path / "report.json"
    flags = ["--symbols", "NVDA,AAPL,MSFT", "--intervals", "1d,1h", "--skip-sec", "--rate-limit-sec", "0",
             "--checkpoint-file", str(checkpoint), "--summary-file", str(summary), "--json"]
    calls, replaced = [], []
    original = os.replace

    def watch(src, dst):
        if Path(dst) in (checkpoint, summary):
            assert Path(src).parent == Path(dst).parent and Path(src) != Path(dst)
            json.loads(Path(src).read_text("utf-8"))
            replaced.append(Path(dst))
        original(src, dst)

    def fetch(symbols, *, interval, **kw):
        calls.append((symbols, interval))
        rows = {s: _bars() for s in symbols}
        if interval == "1d" and len(calls) <= 3:
            rows["AAPL"] = "HTTP 429"
        return rows

    monkeypatch.setattr(lake.os, "replace", watch)
    monkeypatch.setattr(providers, "fetch_yfinance_raw_batch", fetch)
    assert lake.main(flags) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == json.loads(summary.read_text("utf-8"))
    assert report["status"] == "FAILED" and report["failure_count"] == 1
    assert report["status_counts"] == {"OK": 5, "FAILED": 1}
    assert report["checkpoint"] == {"path": str(checkpoint), "completed": 5, "failed": 1}
    assert replaced == [checkpoint] * 6 + [summary]
    failed = json.loads(checkpoint.read_text("utf-8"))["pairs"]["AAPL|1d"]
    assert failed["last_error"] == "HTTP 429" and failed["failure_count"] == 1
    assert datetime.fromisoformat(failed["last_failure_at_utc"]).tzinfo
    assert isolated_lake.lookup_manifest("MSFT", interval="1d")["row_count"] == 1
    assert lake.main([*flags, "--dry-run"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["status_counts"] == {"SKIPPED_CHECKPOINT": 5, "PLANNED": 1}
    assert len(replaced) == 7 and len(calls) == 2
    assert lake.main([*flags, "--strict"]) == 1
    assert calls[-1] == (["AAPL"], "1d")
    assert json.loads(capsys.readouterr().out)["market_results"][1]["intervals"]["1d"]["failure_count"] == 2
    assert lake.main(flags) == 0
    assert json.loads(capsys.readouterr().out)["status_counts"] == {"OK": 1, "SKIPPED_CHECKPOINT": 5}
    assert lake.main(flags) == 0
    assert len(calls) == 4
    assert lake.main([*flags, "--force"]) == 0
    assert len(calls) == 6 and calls[-1] == (["NVDA", "AAPL", "MSFT"], "60m")
    assert not list(tmp_path.glob("*.tmp"))


def test_failed_hourly_refresh_retries_despite_existing_manifest(lake, isolated_lake, tmp_path, monkeypatch, capsys):
    flags = ["--symbols", "MSFT", "--skip-sec", "--intervals", "1h", "--json",
             "--checkpoint-file", str(tmp_path / "state.json")]
    calls = []

    def fetch(symbols, *, period, **kw):
        calls.append(period)
        return {"MSFT": "rate limited" if len(calls) == 2 else _bars()}

    monkeypatch.setattr(providers, "fetch_yfinance_raw_batch", fetch)
    for extra, expected in [([], "OK"), (["--force"], "FAILED"), ([], "OK"), (["--period-60m", "2y"], "OK")]:
        assert lake.main([*flags, *extra]) == 0
        assert json.loads(capsys.readouterr().out)["status_counts"] == {expected: 1}
    assert calls == ["1y", "1y", "1y", "2y"]


def test_intraday_single_download_and_separate_commit_failures(lake, isolated_lake, tmp_path, monkeypatch, capsys):
    flags = ["--symbols", "AAPL", "--skip-sec", "--intervals", "4h,1h", "--json",
             "--checkpoint-file", str(tmp_path / "state.json")]
    downloads, writes = [], []

    def fetch(symbols, *, interval, **kw):
        downloads.append((symbols, interval))
        return {"AAPL": _bars()}

    def commit(**kw):
        writes.append(kw["interval"])
        if len(writes) == 1:
            raise ValueError("incomplete bucket")
        return {"row_count": 1}

    monkeypatch.setattr(providers, "fetch_yfinance_raw_batch", fetch)
    monkeypatch.setattr(providers, "resample_60m_to_rth_4h", lambda bars, *args, **kw: (bars, {}))
    monkeypatch.setattr(isolated_lake, "commit_bars", commit)
    assert lake.main(flags) == 0
    assert json.loads(capsys.readouterr().out)["status_counts"] == {"FAILED": 1, "OK": 1}
    assert lake.main(flags) == 0
    assert json.loads(capsys.readouterr().out)["status_counts"] == {"OK": 1, "SKIPPED_CHECKPOINT": 1}
    assert downloads == [(["AAPL"], "60m")] * 2 and writes == ["4h", "1h", "4h"]


def test_batch_error_and_interrupt_restart(lake, isolated_lake, tmp_path, monkeypatch, capsys):
    path = tmp_path / "resume.json"
    flags = ["--checkpoint-file", str(path), "--symbols", "AAPL,NVDA,MSFT", "--intervals", "1d",
             "--skip-sec", "--rate-limit-sec", "0", "--json"]
    monkeypatch.setattr(lake, "BATCH_SIZE", 1)
    calls = []

    def fetch(symbols, **kw):
        calls.extend(symbols)
        if len(calls) == 2:
            raise KeyboardInterrupt
        if len(calls) == 3:
            raise RuntimeError("HTTP 429")
        return {symbols[0]: _bars()}

    monkeypatch.setattr(providers, "fetch_yfinance_raw_batch", fetch)
    with pytest.raises(KeyboardInterrupt):
        lake.main(flags)
    assert list(json.loads(path.read_text("utf-8"))["pairs"]) == ["AAPL|1d"]
    assert lake.main(flags) == 0
    assert calls == ["AAPL", "NVDA", "NVDA", "MSFT"]
    report = json.loads(capsys.readouterr().out)
    assert report["status_counts"] == {"SKIPPED_CHECKPOINT": 1, "FAILED": 1, "OK": 1}
    assert "429" in json.loads(path.read_text("utf-8"))["pairs"]["NVDA|1d"]["last_error"]


def test_atomic_failure_preserves_last_json(lake, tmp_path, monkeypatch):
    dest = tmp_path / "report.json"
    lake._atomic_json(dest, {"version": 1})

    def fail(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(lake.os, "replace", fail)
    with pytest.raises(OSError):
        lake._atomic_json(dest, {"version": 2})
    assert json.loads(dest.read_text("utf-8")) == {"version": 1}
    assert list(tmp_path.iterdir()) == [dest]


def test_sec_failure_separate_from_market_and_rate_floor(lake, isolated_lake, tmp_path, monkeypatch, capsys):
    flags = ["--checkpoint-file", str(tmp_path / "cp.json"), "--symbols", "0700.HK", "--sec-symbols", "NVDA,AAPL",
             "--intervals", "4h", "--rate-limit-sec", "0", "--json", "--strict"]
    calls = []

    def sec(sym, *, min_interval_sec, **kwargs):
        calls.append((sym, min_interval_sec))
        if sym == "NVDA":
            raise RuntimeError("HTTP 429")
        item = dict(start="2023-01-01", end="2023-12-31", val=100, form="10-K", filed="2024-02-01", accn="1")
        return "0000320193", {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [item]}}}}}

    monkeypatch.setattr(openbb_providers, "fetch_sec_companyfacts_raw", sec)
    assert lake.main(flags) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["sec_results"][0]["error"] == "HTTP 429"
    assert report["sec_results"][1]["status"] == "OK"
    assert report["sec_pit_summary"]["sec_xbrl_facts_pit_row_count"] == 1
    assert lake.main(flags) == 1
    assert calls == [("NVDA", 0.25), ("AAPL", 0.25), ("NVDA", 0.25)]
    assert json.loads(capsys.readouterr().out)["sec_results"][1]["status"] == "SKIPPED_CHECKPOINT"


@pytest.mark.parametrize("flags", [["--rate-limit-sec", "nan"], ["--rate-limit-sec", "-1"], ["--intervals", "5m"],
                                   ["--checkpoint-file", "cp.json", "--summary-file", "cp.json"]])
def test_bad_lake_args_fail_before_start(lake, flags):
    with pytest.raises(SystemExit) as error:
        lake.main(flags)
    assert error.value.code == 2


@pytest.fixture
def account(tmp_path, shadow, capsys, monkeypatch):
    path = tmp_path / "shadow.db"
    now = [datetime.fromisoformat("2026-01-02T15:30:00Z")]
    monkeypatch.setattr(shadow, "_now_utc", lambda: now[0])
    args = ["--db-path", str(path), "--account-id", "test", "--currency", "USD"]
    assert shadow.main([*args, "--initial-cash", "1000"]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["calendar_progress"] == "0/14" and body["account_status"] == "CREATED"
    return path, args, now


ORDER = ["--record-shadow-order", "--symbol", "NVDA", "--side", "BUY", "--quantity", "2",
         "--fill-price", "100", "--fee", "1", "--external-fill-id", "exec-01"]


def test_init_resume_migrated_lock_and_read_only_status(account, shadow, capsys, monkeypatch):
    path, args, _ = account
    assert shadow.main(args) == 0
    assert json.loads(capsys.readouterr().out)["account_status"] == "EXISTING"
    assert shadow.main([*args, "--initial-cash", "9999"]) == 1
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (database.ALEMBIC_HEAD_REVISION,)
        assert db.execute("SELECT book_type, cash_balance, live_execution_locked_off FROM accounts").fetchall() == [
            ("SHADOW_VIRTUAL", 1000, 1)
        ]
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed: live_execution_locked_off = 1"):
            db.execute("UPDATE accounts SET live_execution_locked_off=0")
    monkeypatch.setattr(database, "run_alembic_upgrade_safe", lambda **kw: pytest.fail("只读查询不应迁移"))
    assert shadow.main([*args, "--status"]) == 0
    assert json.loads(capsys.readouterr().out)["forward_trading_days_completed"] == 0
    missing = path.with_name("missing.db")
    assert shadow.main(["--db-path", str(missing), "--status"]) == 0
    assert not missing.exists()
    missing.touch()
    capsys.readouterr()
    assert shadow.main(["--db-path", str(missing), "--status"]) == 0
    assert json.loads(capsys.readouterr().out)["account_status"] == "NOT_STARTED"
    assert missing.stat().st_size == 0


@pytest.mark.parametrize("forbidden", [
    ["--execution-origin", "BACKFILL"], ["--execution-origin", "REPLAY"],
    ["--filled-at-utc", "2020-01-01T00:00:00Z"], ["--bar-close-utc", "2020-01-01T00:00:00Z"],
    ["--attribution-status", "ATTRIBUTED_STRICT"], ["--strategy-snapshot-id", "claimed"],
])
def test_no_history_or_self_attribution(tmp_path, shadow, forbidden):
    path = tmp_path / "never.db"
    with pytest.raises(SystemExit) as error:
        shadow.main(["--db-path", str(path), *ORDER, *forbidden])
    assert error.value.code == 2 and not path.exists()


def test_forward_retry_and_independent_audit(account, shadow, capsys):
    path, args, now = account
    assert shadow.main([*args, *ORDER, "--execution-origin", "FORWARD"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["calendar_progress"] == "0/14" and first["attribution_status"] == "UNATTRIBUTED"
    now[0] = datetime.fromisoformat("2026-01-03T17:00:00Z")
    assert shadow.main([*args, *ORDER]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["fill_id"] == first["fill_id"] and second["calendar_progress"] == "0/14"
    assert shadow.main([*args, *ORDER, "--quantity", "3"]) == 1
    assert shadow.main([*args, *ORDER, "--external-fill-id", "closed-market"]) == 1
    with closing(sqlite3.connect(path)) as db:
        for table in ("ledger_orders", "ledger_fills"):
            assert db.execute(f"SELECT book_type, execution_origin, attribution_status FROM {table}").fetchall() == [
                ("SHADOW_VIRTUAL", "FORWARD", "UNATTRIBUTED")
            ]
        assert db.execute("SELECT strategy_snapshot_id, bar_close_utc FROM ledger_orders").fetchall() == [(None, None)]
        assert db.execute("SELECT cash_balance FROM accounts").fetchone() == (799,)
        assert db.execute("SELECT COUNT(*) FROM ledger_cash_events").fetchone() == (2,)
    p = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify_ledger_independent.py"), "--db-path", str(path), "--json"],
        capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}, check=True,
    )
    audit = json.loads(p.stdout)
    assert audit["ok"] and audit["v2_accounts"] == 1 and audit["fail_count"] == audit["warn_count"] == 0
    assert len(audit["invariants"]) == 5


def test_calendar_only_closed_strict_sessions_never_pools_strategies(account, shadow, capsys):
    path, args, now = account
    original = DEFAULT_FROZEN_THRESHOLDS.copy()
    engine, _ = database._create_configured_engine(database.sqlite_url_for_path(path))
    try:
        # Only the fixture simulates upstream strategy evidence. The CLI cannot assign attribution.
        def upstream(timestamp, *, origin="FORWARD", attribution="ATTRIBUTED_STRICT", snapshot="s1"):
            record_fill(engine, account_id="test", symbol="NVDA", side="BUY", quantity=1, fill_price=10,
                        fee=0, filled_at_utc=timestamp, execution_origin=origin, attribution_status=attribution,
                        strategy_snapshot_id=snapshot)

        upstream("2026-01-02T16:00:00Z")
        upstream("2026-01-02T18:00:00Z")
        upstream("2026-01-03T16:00:00Z")  # Saturday
        upstream("2026-01-05T16:00:00Z", origin="BACKFILL")
        upstream("2026-01-06T16:00:00Z", origin="REPLAY")
        upstream("2026-01-07T16:00:00Z", attribution="ATTRIBUTED_DEVIATED")
        upstream("2026-01-08T16:00:00Z", snapshot="s2")
        upstream("2026-01-19T16:00:00Z")  # US holiday
        upstream("2026-02-02T16:00:00Z")  # future as of the observation
        assert select_forward_shadow_fills(engine, account_id="different") == []
    finally:
        engine.dispose()
    now[0] = datetime.fromisoformat("2026-01-02T20:59:59Z")
    assert shadow.main([*args, "--status"]) == 0
    assert json.loads(capsys.readouterr().out)["calendar_progress"] == "0/14"
    now[0] = datetime.fromisoformat("2026-01-20T21:00:00Z")
    assert shadow.main([*args, "--status"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["calendar_progress"] == "1/14" and report["forward_trading_days_completed"] == 1
    assert report["completed_days_by_snapshot"] == {"s1": 1, "s2": 1}
    assert report["min_closed_trades"] == 10 and report["validation"] == "NOT_EVALUATED"
    assert DEFAULT_FROZEN_THRESHOLDS == original


def test_other_book_refused_by_starter_and_fill_transaction(account, shadow):
    path, args, now = account
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE accounts SET book_type='LOCAL_PAPER'")
        db.commit()
    assert shadow.main([*args, *ORDER]) == 1
    engine, _ = database._create_configured_engine(database.sqlite_url_for_path(path))
    try:
        with pytest.raises(ValueError, match="账户类型"):
            record_fill(engine, account_id="test", required_book_type="SHADOW_VIRTUAL", symbol="NVDA", side="BUY",
                        quantity=1, fill_price=10, fee=0, filled_at_utc=now[0].isoformat(), execution_origin="FORWARD")
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT COUNT(*) FROM ledger_fills").scalar_one() == 0
    finally:
        engine.dispose()


def test_calendar_threshold_does_not_validate_open_fills(account, shadow, capsys):
    path, args, now = account
    engine, _ = database._create_configured_engine(database.sqlite_url_for_path(path))
    try:
        for day in (2, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 20, 21, 22):
            record_fill(engine, account_id="test", symbol="NVDA", side="BUY", quantity=1, fill_price=10,
                        fee=0, filled_at_utc=f"2026-01-{day:02d}T16:00:00Z", execution_origin="FORWARD",
                        attribution_status="ATTRIBUTED_STRICT", strategy_snapshot_id="s1")
    finally:
        engine.dispose()
    now[0] = datetime.fromisoformat("2026-01-22T21:00:00Z")
    assert shadow.main([*args, "--status"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["calendar_progress"] == "14/14"
    assert report["validation"] == "NOT_EVALUATED"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM strategy_versions").fetchone() == (0,)
