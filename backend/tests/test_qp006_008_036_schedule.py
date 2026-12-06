"""QP-006/008/036: offline scheduled scans, batch idempotency and isolation."""

from __future__ import annotations

import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List

import pytest
from sqlalchemy.exc import SQLAlchemyError

import database
from data_gateway import scheduler as data_scheduler
from data_gateway.gateway import gateway
from data_gateway.resilience import ProviderResilienceController
from intelligence import securities_directory
from intelligence.securities_directory import get_coverage
from models.monitor import BackgroundJobRun
from models.universe_scan import UniverseScanItem, UniverseScanRun
from schemas.jobs import UniverseScanRunResponse
from schemas.securities import SecurityCoverageResponse
from services import universe_scan
from services.market_calendar import assess_quote_freshness


def _watchlist_items() -> List[Dict[str, Any]]:
    return [
        {
            "symbol": "AAPL",
            "canonical_symbol": "AAPL",
            "source_code": "AAPL",
            "source_market": "US",
            "name": "US fixture",
            "group": "fixture",
        },
        {
            "symbol": "0700.HK",
            "canonical_symbol": "0700.HK",
            "source_code": "0700.HK",
            "source_market": "HK",
            "name": "HK fixture",
            "group": "fixture",
        },
        {
            "symbol": "600519.SH",
            "canonical_symbol": "600519.SH",
            "source_code": "600519.SH",
            "source_market": "SH",
            "name": "CN fixture",
            "group": "fixture",
        },
        {
            "symbol": "BTC-USDT",
            "canonical_symbol": "BTC-USDT",
            "source_code": "BTC-USDT",
            "source_market": "",
            "name": "Crypto fixture",
            "group": "fixture",
        },
    ]


def _bars(count: int) -> List[Dict[str, Any]]:
    return [
        {
            "date": f"2025-01-{(index % 28) + 1:02d}",
            "open": 100.0 + index,
            "high": 101.0 + index,
            "low": 99.0 + index,
            "close": 100.5 + index,
            "volume": 1000.0,
            "closed": True,
        }
        for index in range(count)
    ]


@pytest.fixture(autouse=True)
def _forbid_real_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("offline QP-006/008/036 tests must not open network connections")

    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)


@pytest.fixture()
def isolated_database(tmp_path):
    original_url = str(database.engine.url)
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'qp006_008_036.sqlite3'}")
    database.init_db()
    with universe_scan._ACTIVE_LOCK:
        universe_scan._ACTIVE_RUNS.clear()
        universe_scan._ACTIVE_EVENTS.clear()
        universe_scan._ACTIVE_THREADS.clear()
    try:
        yield
    finally:
        with universe_scan._ACTIVE_LOCK:
            universe_scan._ACTIVE_RUNS.clear()
            universe_scan._ACTIVE_EVENTS.clear()
            universe_scan._ACTIVE_THREADS.clear()
        database.rebind_database_engine(original_url)


@pytest.fixture()
def owner_watchlist(monkeypatch):
    items = _watchlist_items()
    payload = {
        "items": items,
        "count": len(items),
        "persisted": True,
        "updated_at": "2026-12-05T00:00:00+00:00",
    }
    groups = {
        "groups": [{"id": "fixture", "name": "fixture", "symbols": ["AAPL", "0700.HK"]}],
        "count": 1,
        "persisted": True,
        "updated_at": "2026-12-05T00:00:00+00:00",
    }
    monkeypatch.setattr("intelligence.workbench_service.get_watchlist", lambda: payload)
    monkeypatch.setattr("intelligence.workbench_service.list_watchlist_groups", lambda: groups)
    monkeypatch.setattr(securities_directory, "get_watchlist", lambda: payload)
    monkeypatch.setattr(securities_directory, "list_watchlist_groups", lambda: groups)
    return items


@pytest.fixture()
def offline_gateway(monkeypatch):
    calls = {"quotes": 0, "bars": 0}
    lock = threading.Lock()
    histories = {
        "AAPL": 300,
        "0700.HK": 320,
        "600519.SH": 100,
        "BTC-USDT": 360,
    }

    def fake_quote(symbol: str, force_refresh: bool = False):
        with lock:
            calls["quotes"] += 1
        return {
            "symbol": symbol,
            "price": 100.0,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "as_of": "2026-12-04T14:00:30+00:00",
        }

    def fake_bars(symbol: str, period: str = "2y", interval: str = "1d", **kwargs):
        with lock:
            calls["bars"] += 1
        return _bars(histories.get(symbol, 300)), {
            "quality_status": "OK",
            "source": "offline_fixture",
            "symbol": symbol,
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    monkeypatch.setattr(gateway, "get_bars_with_provenance", fake_bars)
    return calls


def _create_run(idempotency_key: str, *, max_workers: int = 4) -> Dict[str, Any]:
    return universe_scan.create_scan_run(
        idempotency_key=idempotency_key,
        max_workers=max_workers,
    )


def test_two_scheduler_periods_are_idempotent_and_report_market_coverage(
    isolated_database,
    owner_watchlist,
    offline_gateway,
    monkeypatch,
):
    scan_now = datetime(2026, 12, 4, 14, 1, tzinfo=timezone.utc)

    def fixed_freshness(market, updated_at, **kwargs):
        return assess_quote_freshness(
            market,
            updated_at,
            now_utc=scan_now,
            **kwargs,
        )

    monkeypatch.setattr(universe_scan, "assess_quote_freshness", fixed_freshness)
    first = data_scheduler.universe_scan_job(
        now=scan_now
    )
    second = data_scheduler.universe_scan_job(
        now=datetime(2026, 12, 4, 15, 1, tzinfo=timezone.utc)
    )
    replay = data_scheduler.universe_scan_job(
        now=datetime(2026, 12, 4, 14, 20, tzinfo=timezone.utc)
    )

    assert first["idempotency_key"] == "universe-scan:20261204T14"
    assert second["idempotency_key"] == "universe-scan:20261204T15"
    assert first["run_id"] != second["run_id"]
    assert replay["run_id"] == first["run_id"]
    assert replay["skipped"] is True
    assert replay["reason"] == "IDEMPOTENT_REPLAY"
    assert offline_gateway == {"quotes": 8, "bars": 8}

    with database.SessionLocal() as db:
        runs = db.query(UniverseScanRun).order_by(UniverseScanRun.id.asc()).all()
        job_runs = db.query(BackgroundJobRun).filter_by(job_name="universe_scan").all()
        assert len(runs) == 2
        assert len(job_runs) == 2
        assert all(row.status == "PARTIAL" for row in runs)
        job_summaries = [json.loads(row.summary_json) for row in job_runs]
        assert all(summary["market_stats"] for summary in job_summaries)
        assert all(
            summary["coverage"]["quote_available"] == 4 for summary in job_summaries
        ), [summary["coverage"] for summary in job_summaries]
        attempts = [
            int(row.attempts or 0)
            for row in db.query(UniverseScanItem).order_by(UniverseScanItem.position.asc()).all()
        ]
        assert attempts == [1] * 8

    UniverseScanRunResponse.model_validate(first)
    UniverseScanRunResponse.model_validate(second)
    summary = second["summary"]
    assert summary["accounting_balanced"] is True
    assert summary["counts"] == {
        "SUCCESS": 3,
        "PARTIAL": 1,
        "FAILED": 0,
        "UNSUPPORTED": 0,
        "PERMISSION_MISSING": 0,
        "UNRESOLVED": 0,
        "PENDING": 0,
        "CANCELLED": 0,
    }
    assert summary["coverage"] == {
        "quote_available": 4,
        "history_available": 4,
        "history_sufficient": 3,
        "simulation_eligible": 3,
    }
    assert summary["queue_backlog_at_completion"] == 0
    assert summary["duration_ms"] >= 0
    market_stats = summary["market_stats"]
    assert set(market_stats) == {"CN", "CRYPTO", "HK", "US"}
    assert market_stats["CN"]["status_counts"]["PARTIAL"] == 1
    assert market_stats["CN"]["history_sufficient"] == 0
    assert market_stats["CN"]["error_code_counts"] == {"HISTORY_INSUFFICIENT": 1}
    assert market_stats["US"]["quote_available_pct"] == 100.0
    assert market_stats["HK"]["history_available_pct"] == 100.0
    assert market_stats["CRYPTO"]["simulation_eligible"] == 1
    assert market_stats["US"]["quote_source_counts"] == {"offline_fixture": 1}
    assert market_stats["US"]["history_source_counts"] == {"offline_fixture": 1}
    assert market_stats["US"]["latency_ms_avg"] is not None


def test_coverage_api_contract_keeps_ab_cd_levels_and_market_sections(
    isolated_database,
    owner_watchlist,
    monkeypatch,
):
    fixed_now = datetime(2026, 12, 4, 20, 0, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(securities_directory, "_utc_now", lambda: fixed_now)
    quotes = {}
    histories = {}
    for index, item in enumerate(_watchlist_items()):
        symbol = item["canonical_symbol"]
        quotes[symbol] = {
            "available": True,
            "canonical_symbol": symbol,
            "price": 100.0 + index,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "updated_at": "2026-12-04T20:00:00+00:00",
        }
        histories[symbol] = {
            "available": True,
            "bar_count": 100 if symbol == "600519.SH" else 300,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "offline_fixture",
            "source_id": "offline_fixture",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-04T20:00:00+00:00",
        }

    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": quotes,
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": histories,
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                }
            ],
        },
    )

    coverage = get_coverage(public_only=False, include_items=False)
    validated = SecurityCoverageResponse.model_validate(coverage).model_dump()
    assert set(validated["by_market"]) == {"CN", "CRYPTO", "HK", "US"}
    assert validated["levels"]["A"]["numerator"] == validated["levels"]["A"]["denominator"] == 4
    assert validated["levels"]["C"]["numerator"] == 3
    assert validated["levels"]["D"]["numerator"] == 3
    assert validated["by_market"]["CN"]["levels"]["C"]["numerator"] == 0
    assert validated["by_market"]["CN"]["levels"]["C"]["exclusion_counts"][
        "HISTORY_BELOW_MIN_BARS"
    ] == 1
    assert coverage["quote_requests_issued"] == 0
    assert coverage["bar_requests_issued"] == 0


def test_concurrent_same_idempotency_key_creates_exactly_one_run(
    isolated_database,
    owner_watchlist,
    monkeypatch,
):
    barrier = threading.Barrier(2)
    original_resolve = universe_scan.resolve_watchlist_targets

    def synchronized_resolve(**kwargs):
        targets, source_total = original_resolve(**kwargs)
        barrier.wait(timeout=3)
        return targets, source_total

    monkeypatch.setattr(universe_scan, "resolve_watchlist_targets", synchronized_resolve)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(_create_run, "pytest:concurrent-idempotency")
            for _ in range(2)
        ]
        results = [future.result(timeout=10) for future in futures]

    assert len({result["run_id"] for result in results}) == 1
    assert sum(1 for result in results if result["reused"] is False) == 1
    assert sum(1 for result in results if result["reused"] is True) == 1
    with database.SessionLocal() as db:
        assert db.query(UniverseScanRun).count() == 1
        assert db.query(UniverseScanItem).count() == 4


def test_same_idempotency_key_with_changed_scope_is_rejected(
    isolated_database,
    monkeypatch,
):
    first_items = [_watchlist_items()[0]]
    second_items = [_watchlist_items()[1]]
    monkeypatch.setattr(
        "intelligence.workbench_service.get_watchlist",
        lambda: {"items": first_items, "count": 1, "persisted": True},
    )
    first = _create_run("pytest:scope-conflict")
    assert first["reused"] is False

    monkeypatch.setattr(
        "intelligence.workbench_service.get_watchlist",
        lambda: {"items": second_items, "count": 1, "persisted": True},
    )
    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        _create_run("pytest:scope-conflict")


def test_single_item_timeout_does_not_hold_completed_items(
    isolated_database,
    owner_watchlist,
):
    run = _create_run("pytest:item-timeout")

    def fetcher(item):
        if item["source_symbol"] == "AAPL":
            time.sleep(0.25)
        return {
            "status": "SUCCESS",
            "quote_status": "OK",
            "history_status": "OK",
            "history_bar_count": 300,
            "history_sufficient": True,
            "simulation_eligible": True,
        }

    started = time.monotonic()
    result = universe_scan.run_scan(
        run["run_id"],
        fetcher=fetcher,
        item_timeout_seconds=0.05,
    )
    elapsed = time.monotonic() - started

    by_symbol = {item["source_symbol"]: item for item in result["items"]}
    assert by_symbol["AAPL"]["status"] == "FAILED"
    assert by_symbol["AAPL"]["error_code"] == "ITEM_TIMEOUT"
    assert all(
        by_symbol[symbol]["status"] == "SUCCESS"
        for symbol in ("0700.HK", "600519.SH", "BTC-USDT")
    )
    assert result["status"] == "PARTIAL"
    assert result["success_count"] == 3
    assert result["failed_count"] == 1
    assert result["summary"]["accounting_balanced"] is True
    assert elapsed < 1.0


def test_per_item_timeout_keeps_later_items_executable(
    isolated_database,
    monkeypatch,
):
    targets = [
        universe_scan.ScanTarget(index, f"TEST{index}", f"Test {index}", "US", "fixture", False)
        for index in range(1, 66)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = universe_scan.create_scan_run(
        idempotency_key="pytest:per-item-timeout",
        batch_size=100,
        max_workers=4,
    )
    release_slow = threading.Event()
    seen: List[str] = []
    seen_lock = threading.Lock()
    active_fetchers = 0
    peak_active_fetchers = 0
    slow_symbols = {"TEST2", "TEST3", "TEST4", "TEST5"}

    def fetcher(item):
        nonlocal active_fetchers, peak_active_fetchers
        symbol = item["source_symbol"]
        with seen_lock:
            seen.append(symbol)
            active_fetchers += 1
            peak_active_fetchers = max(peak_active_fetchers, active_fetchers)
        try:
            if symbol in slow_symbols:
                release_slow.wait(timeout=2)
            return {
                "status": "SUCCESS",
                "history_sufficient": True,
                "simulation_eligible": True,
            }
        finally:
            with seen_lock:
                active_fetchers -= 1

    started = time.monotonic()
    release_timer = threading.Timer(0.3, release_slow.set)
    release_timer.start()
    try:
        result = universe_scan.run_scan(
            run["run_id"],
            fetcher=fetcher,
            item_timeout_seconds=0.2,
        )
        elapsed = time.monotonic() - started
    finally:
        release_slow.set()
        release_timer.cancel()

    by_position = {item["position"]: item for item in result["items"]}
    assert {"TEST1", "TEST41", "TEST61", "TEST65"}.issubset(seen)
    assert by_position[1]["status"] == "SUCCESS"
    for position in (2, 3, 4, 5):
        assert by_position[position]["status"] == "FAILED"
        assert by_position[position]["error_code"] == "ITEM_TIMEOUT"
    for position in (41, 61, 65):
        assert by_position[position]["status"] == "SUCCESS"
    assert peak_active_fetchers <= 4
    assert result["success_count"] == 61
    assert result["failed_count"] == 4
    assert result["processed_count"] == result["total_count"] == 65
    assert result["summary"]["accounting_balanced"] is True
    assert elapsed < 1.0


def test_permanently_hung_workers_finish_batch_without_physical_deadlock(
    isolated_database,
    monkeypatch,
):
    targets = [
        universe_scan.ScanTarget(index, f"HANG{index}", f"Hung {index}", "US", "fixture", False)
        for index in range(1, 6)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = universe_scan.create_scan_run(
        idempotency_key="pytest:permanent-timeout-deadlock",
        batch_size=10,
        max_workers=2,
    )
    release = threading.Event()
    started = set()
    started_lock = threading.Lock()

    def fetcher(item):
        with started_lock:
            started.add(item["source_symbol"])
        release.wait()
        return {"status": "SUCCESS"}

    began = time.monotonic()
    try:
        result = universe_scan.run_scan(
            run["run_id"],
            fetcher=fetcher,
            item_timeout_seconds=0.05,
        )
        elapsed = time.monotonic() - began
    finally:
        release.set()

    assert elapsed < 1.0
    assert len(started) == 2
    assert result["status"] == "FAILED"
    assert result["total_count"] == 5
    assert result["processed_count"] == 5
    assert result["failed_count"] == 5
    assert result["summary"]["accounting_balanced"] is True
    assert {
        item["error_code"] for item in result["items"] if item["status"] == "FAILED"
    } == {"ITEM_TIMEOUT"}


def test_commit_failure_marks_scan_failed_and_keeps_ledger_balanced(
    isolated_database,
    monkeypatch,
):
    targets = [
        universe_scan.ScanTarget(index, f"TEST{index}", f"Test {index}", "US", "fixture", False)
        for index in range(1, 6)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = universe_scan.create_scan_run(
        idempotency_key="pytest:persistence-failure",
        batch_size=2,
        max_workers=2,
    )
    with database.engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TRIGGER fail_scan_result_persist
            BEFORE UPDATE OF status ON universe_scan_items
            WHEN NEW.position = 3 AND NEW.status = 'SUCCESS'
            BEGIN
                SELECT RAISE(ABORT, 'simulated SQLite persistence failure');
            END
            """
        )

    def fetcher(_item):
        return {
            "status": "SUCCESS",
            "history_sufficient": True,
            "simulation_eligible": True,
        }

    with pytest.raises(SQLAlchemyError, match="simulated SQLite persistence failure"):
        universe_scan.run_scan(run["run_id"], fetcher=fetcher)

    with database.SessionLocal() as db:
        stored_run = db.query(UniverseScanRun).filter_by(run_id=run["run_id"]).one()
        stored_items = (
            db.query(UniverseScanItem)
            .filter_by(run_id=run["run_id"])
            .order_by(UniverseScanItem.position.asc())
            .all()
        )
        summary = json.loads(stored_run.summary_json)
        assert stored_run.status == "FAILED"
        assert stored_run.stage == "FAILED"
        assert stored_run.finished_at is not None
        assert "RESULT_PERSIST_FAILED" in (stored_run.last_error or "")
        assert "simulated SQLite persistence failure" in (stored_run.last_error or "")
        assert stored_run.success_count == 2
        assert stored_run.failed_count == 3
        assert stored_run.pending_count == 0
        assert stored_run.processed_count == 5
        assert [item.status for item in stored_items] == [
            "SUCCESS",
            "SUCCESS",
            "FAILED",
            "FAILED",
            "FAILED",
        ]
        assert [item.error_code for item in stored_items[2:]] == [
            "RESULT_PERSIST_FAILED",
            "RESULT_PERSIST_FAILED",
            "RESULT_PERSIST_FAILED",
        ]
        assert summary["failure_code"] == "RESULT_PERSIST_FAILED"
        assert summary["accounting_balanced"] is True
        assert summary["queue_backlog_at_completion"] == 0


def test_same_run_cannot_execute_twice_concurrently(
    isolated_database,
    owner_watchlist,
):
    run = _create_run("pytest:active-run", max_workers=2)
    entered = threading.Event()
    release = threading.Event()
    first_result: Dict[str, Any] = {}
    first_error: List[BaseException] = []

    def fetcher(item):
        if item["source_symbol"] == "AAPL":
            entered.set()
            release.wait(timeout=3)
        return {
            "status": "SUCCESS",
            "history_sufficient": True,
            "simulation_eligible": True,
        }

    def execute_first():
        try:
            first_result.update(universe_scan.run_scan(run["run_id"], fetcher=fetcher))
        except BaseException as exc:
            first_error.append(exc)

    thread = threading.Thread(target=execute_first)
    thread.start()
    assert entered.wait(timeout=2)
    duplicate = universe_scan.run_scan(run["run_id"], fetcher=fetcher)
    assert duplicate["already_running"] is True
    release.set()
    thread.join(timeout=5)

    assert not first_error
    assert first_result["status"] == "SUCCEEDED"
    assert first_result["success_count"] == 4


def test_fault_injection_has_stable_codes_and_balanced_accounting(
    isolated_database,
    monkeypatch,
):
    targets = [
        universe_scan.ScanTarget(index, f"TEST{index}", f"Test {index}", "US", "fixture", False)
        for index in range(1, 8)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = _create_run("pytest:fault-injection")

    def fetcher(item):
        symbol = item["source_symbol"]
        if symbol == "TEST1":
            raise RuntimeError("HTTP 429 Too Many Requests")
        if symbol == "TEST2":
            raise RuntimeError("HTTP 403 Forbidden")
        if symbol == "TEST3":
            raise RuntimeError("HTTP 503 upstream unavailable")
        if symbol == "TEST4":
            raise TimeoutError("provider timeout")
        if symbol == "TEST5":
            return {
                "status": "PARTIAL",
                "quote_status": "UNAVAILABLE",
                "history_status": "EMPTY",
                "history_bar_count": 0,
                "history_sufficient": False,
                "simulation_eligible": False,
                "error_code": "HISTORY_EMPTY",
            }
        if symbol == "TEST6":
            return None
        return {"status": "NOT_A_TERMINAL_STATUS"}

    result = universe_scan.run_scan(run["run_id"], fetcher=fetcher)
    by_symbol = {item["source_symbol"]: item for item in result["items"]}
    assert by_symbol["TEST1"]["error_code"] == "RATE_LIMITED"
    assert by_symbol["TEST2"]["status"] == "PERMISSION_MISSING"
    assert by_symbol["TEST3"]["error_code"] == "PROVIDER_FAILURE"
    assert by_symbol["TEST4"]["error_code"] == "PROVIDER_TIMEOUT"
    assert by_symbol["TEST5"]["status"] == "PARTIAL"
    assert by_symbol["TEST6"]["error_code"] == "INVALID_FETCH_RESULT"
    assert by_symbol["TEST7"]["error_code"] == "INVALID_ITEM_STATUS"
    assert result["summary"]["accounting_balanced"] is True
    assert result["processed_count"] == result["total_count"] == 7


def test_quote_failure_does_not_skip_history_fetch(monkeypatch):
    def quote_forbidden(*args, **kwargs):
        raise RuntimeError("HTTP 403 Forbidden")

    def history_ok(*args, **kwargs):
        return _bars(300), {"quality_status": "OK", "source": "offline_fixture"}

    monkeypatch.setattr(gateway, "get_quote", quote_forbidden)
    monkeypatch.setattr(gateway, "get_bars_with_provenance", history_ok)
    result = universe_scan.fetch_market_snapshot(
        {"source_symbol": "AAPL", "source_market": "US"}
    )
    assert result["status"] == "PARTIAL"
    assert result["quote_status"] == "UNAVAILABLE"
    assert result["error_code"] == "PERMISSION_MISSING"
    assert result["history_bar_count"] == 300
    assert result["history_sufficient"] is True

    def quote_ok(*args, **kwargs):
        return {
            "price": 100.0,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "as_of": "2026-12-04T20:59:00+00:00",
        }

    def history_empty(*args, **kwargs):
        return [], {"quality_status": "EMPTY", "source": "offline_fixture"}

    fixed_now = datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc)
    production_freshness = universe_scan.assess_quote_freshness

    def fixed_freshness(market, updated_at, **kwargs):
        return production_freshness(
            market,
            updated_at,
            now_utc=fixed_now,
            **kwargs,
        )

    monkeypatch.setattr(universe_scan, "assess_quote_freshness", fixed_freshness)
    monkeypatch.setattr(gateway, "get_quote", quote_ok)
    monkeypatch.setattr(gateway, "get_bars_with_provenance", history_empty)
    result = universe_scan.fetch_market_snapshot(
        {"source_symbol": "AAPL", "source_market": "US"}
    )
    assert result["status"] == "PARTIAL"
    assert result["quote_status"] == "EOD"
    assert result["history_bar_count"] == 0
    assert result["error_code"] == "HISTORY_EMPTY"


def test_two_background_and_two_interactive_requests_share_global_limit():
    ctrl = ProviderResilienceController(global_max_concurrency=4)
    release = threading.Event()
    ready = threading.Event()
    active = 0
    peak = 0
    state_lock = threading.Lock()

    def hold(provider: str):
        nonlocal active, peak
        with ctrl.acquire_slot(provider, timeout=1.0):
            with state_lock:
                active += 1
                peak = max(peak, active)
                if active == 4:
                    ready.set()
            release.wait(timeout=3)
            with state_lock:
                active -= 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        holders = [
            pool.submit(hold, provider)
            for provider in (
                "background_quote",
                "background_history",
                "interactive_quote",
                "interactive_history",
            )
        ]
        assert ready.wait(timeout=2)
        assert ctrl.snapshot()["global_in_use"] == 4

        with pytest.raises(TimeoutError, match="Global upstream request queue saturated"):
            with ctrl.acquire_slot("fifth_request", timeout=0.05):
                pass
        assert ctrl.snapshot()["global_in_use"] == 4
        release.set()
        for future in holders:
            future.result(timeout=3)

    with ctrl.acquire_slot("request_after_slot_release", timeout=0.5):
        assert ctrl.snapshot()["global_in_use"] == 1

    assert peak == 4
    assert ctrl.snapshot()["global_in_use"] == 0
    assert ctrl.snapshot()["global_max_concurrency"] == 4
