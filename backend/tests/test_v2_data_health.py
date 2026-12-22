"""Offline integration checks against real partitions, SQLite, and the mounted workbench routes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from importlib import import_module
import json
from threading import Event

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from data_gateway import DualModeCache, MarketDataGateway, health
from data_gateway.pit_fundamentals import latest_sec_report_period
from models.local_job import LocalResearchJob
from models.market import FundamentalSnapshotRecord
from models.market_manifest import ParquetSnapshotManifest
from services.v2_workbench_service import V2WorkbenchService, get_v2_workbench_service
from storage.local_market_store import LocalMarketStore


@pytest.fixture
def local(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'health.db'}", connect_args={"check_same_thread": False})
    for model in (LocalResearchJob, ParquetSnapshotManifest, FundamentalSnapshotRecord):
        model.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "bars")
    store._open_session = sessions
    svc = V2WorkbenchService(market_store=store, session_factory=sessions, engine=engine)
    yield store, sessions, svc
    engine.dispose()


def _at(local, iso):
    store, sessions, _ = local
    result = health._collect(store, sessions, datetime.fromisoformat(iso))
    return {item.dataset_id: item for item in result.datasets}


def _bar(day, **options):
    return dict(date=day, open=100, high=102, low=98, close=101, volume=500, closed=True) | options


def test_trade_date_close_weekend_holiday_and_real_parquet(local):
    store, _, _ = local
    # July 3 is a US half day in 2025. July 4 and the weekend must not count as lag.
    store.commit_snapshot(symbol="AAPL", raw_bars=[
        _bar("2025-07-02"), _bar("2025-07-03", closed=False),
        _bar("2025-07-07", available_at_utc="2025-07-08T01:00:00Z"),
    ])
    store.commit_snapshot(symbol="^VIX", raw_bars=[_bar("2025-07-03")])
    store.commit_snapshot(symbol="MSFT", interval="1h", raw_bars=[_bar("2025-07-03T14:00:00Z")])
    before = _at(local, "2025-07-03T16:59:59Z")
    assert before["us_daily_1d"].expected_as_of == date(2025, 7, 2)
    assert before["macro_series"].status == "missing"
    assert "已有记录" in before["macro_series"].reason_zh
    assert "未找到" in before["cn_daily_1d"].reason_zh
    rows = _at(local, "2025-07-06T20:00:00Z")
    us = rows["us_daily_1d"]
    assert us.semantics == "trade_date"
    assert (us.status, us.as_of, us.expected_as_of, us.lag_units) == (
        "stale", date(2025, 7, 2), date(2025, 7, 3), 1,
    )
    assert us.symbol_count == us.row_count == 1
    assert rows["us_intraday_1h"].status == rows["macro_series"].status == "ok"
    assert rows["crypto_daily_1d"].expected_as_of == date(2025, 7, 5)
    delayed = _at(local, "2025-07-07T21:00:00Z")["us_daily_1d"]
    assert delayed.lag_units == 2 and delayed.row_count == 1
    ready = _at(local, "2025-07-08T01:00:00Z")["us_daily_1d"]
    assert (ready.status, ready.lag_units, ready.row_count) == ("ok", 0, 2)


@pytest.mark.parametrize("prior, due, after, expected", [
    ("2024-12-31", "2025-05-16T03:59:59Z", "2025-05-16T04:00:00Z", "2025-03-31"),
    ("2025-06-30", "2025-11-15T04:59:59Z", "2025-11-15T05:00:00Z", "2025-09-30"),
    # Dec 31 + 60 days falls on Saturday, March 1. Monday March 3 is still in-window.
    ("2024-09-30", "2025-03-04T04:59:59Z", "2025-03-04T05:00:00Z", "2024-12-31"),
])
def test_report_window_is_inclusive_through_us_deadline(local, prior, due, after, expected):
    _, sessions, _ = local
    with sessions.begin() as db:
        for i, period in enumerate((prior, None, "nan", "None", expected)):
            db.add(FundamentalSnapshotRecord(
                symbol=str(i), canonical_symbol=str(i), source="sec_edgar", sec_report_period=period,
                disclosed_at_utc=datetime.fromisoformat(prior),
                available_at_utc=datetime(2030, 1, 1) if period == expected else datetime.fromisoformat(prior),
            ))
    before = _at(local, due)["sec_xbrl_pit"]
    assert before.semantics == "report_period"
    assert before.row_count == before.symbol_count == 1
    assert (before.status, before.lag_units) == ("ok", 0)
    assert before.as_of == before.expected_as_of == date.fromisoformat(prior)
    overdue = _at(local, after)["sec_xbrl_pit"]
    assert (overdue.status, overdue.lag_units, overdue.expected_as_of) == ("stale", 1, date.fromisoformat(expected))


def test_sec_period_preserved_without_guessing_on_legacy_snapshots(tmp_path):
    from database import ensure_market_tables

    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE fundamentals_snapshots (symbol TEXT PRIMARY KEY, disclosed_at_utc DATETIME)"))
        conn.execute(text("INSERT INTO fundamentals_snapshots VALUES ('AAPL', '2025-05-01')"))
    ensure_market_tables(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT sec_report_period FROM fundamentals_snapshots")).one() == (None,)
    engine.dispose()
    assert latest_sec_report_period({
        "sec_filing": {"report_period": "2024-12-31"},
        "periods": {"quarterly": [{"end": "2025-03-31"}, {"end": "NaN"}]},
    }) == "2025-03-31"
    assert latest_sec_report_period({"disclosed_at_utc": "2025-05-01"}) is None


def test_gateway_persists_actual_period_only_when_disclosed(local, monkeypatch):
    module = import_module("data_gateway.gateway")
    monkeypatch.setattr(module, "SessionLocal", local[1])
    monkeypatch.setattr(module, "ensure_market_tables", lambda: None)
    market = MarketDataGateway(cache=DualModeCache(use_redis=False))
    monkeypatch.setattr(market, "_record_health", lambda *args, **kwargs: None)
    monkeypatch.setattr(market, "_is_toolkits_v2_profile", lambda: False)
    monkeypatch.setattr(market, "_fetch_fmp_fundamentals", lambda ident: {})
    monkeypatch.setattr(market, "_fetch_yfinance_info", lambda ident: {
        "trailingPE": 20, "marketCap": 1000, "priceToBook": 2, "returnOnEquity": 0.1,
        "sector": "Technology", "industry": "Software",
    })
    monkeypatch.setattr(market, "_fetch_sec_edgar_fundamentals", lambda ident: {
        "total_revenue": 100, "disclosed_at_utc": "2025-05-08T18:00:00Z",
        "sec_filing": {"report_period": "2024-12-31"},
        "periods": {"quarterly": [{"end": "2025-03-31"}]},
    })
    market.get_fundamentals("AAPL", force_refresh=True)
    assert _at(local, "2025-05-08T17:59:59Z")["sec_xbrl_pit"].as_of is None
    report = _at(local, "2025-05-08T18:00:00Z")["sec_xbrl_pit"]
    assert report.as_of == date(2025, 3, 31) and report.lag_units == 0


def test_weekday_fallback_is_explicit(local, monkeypatch):
    monkeypatch.setattr(health.calendar, "_get_exchange_calendar", lambda code: None)
    row = _at(local, "2025-07-06T20:00:00Z")["us_daily_1d"]
    assert row.expected_as_of == date(2025, 7, 4)
    assert "周一至周五估算" in row.reason_zh


def test_macro_backfill_does_not_change_us_equities(local):
    svc = local[2]
    job = svc.enqueue_backfill_job(symbols=["^VIX"], market="US", timeframe="1d")
    rows = {r.dataset_id: r for r in svc.data_health.read(refresh=True).datasets}
    assert rows["macro_series"].status == "computing"
    assert rows["us_daily_1d"].status == "missing"
    svc.cancel_job(job["job_id"])
    assert svc.data_health.cache.snapshot().stale
    assert svc.data_health.read(refresh=True).overall_status == "missing"


def test_job_status_is_scoped_and_redacted(local):
    _, sessions, svc = local
    with sessions.begin() as db:
        for i, (status, market, mode) in enumerate([
            ("FAILED", "HK", "incremental"), ("RUNNING", "US", "gap_repair"),
            ("FAILED", "US", "scan_inventory"), ("QUEUED_OFFLINE_WAITING_NETWORK", "CN", "incremental"),
        ]):
            db.add(LocalResearchJob(
                job_id=str(i), job_type="data_backfill", status=status, frozen_input_sha256="a" * 64,
                payload_json=json.dumps(dict(market=market, timeframe="1d", mode=mode)),
                created_at_utc="2025-01-01T00:00:00Z", error_message="private details",
            ))
    full = svc.data_health.read(refresh=True)
    assert full.recent_job_summary.status == "QUEUED_OFFLINE_WAITING_NETWORK"
    assert "private details" not in full.model_dump_json()
    rows = {r.dataset_id: r for r in full.datasets}
    assert rows["us_daily_1d"].status == "computing"
    assert rows["us_intraday_4h"].status == "missing"
    assert rows["hk_daily_1d"].status == "error"
    assert "等待联网" in rows["cn_daily_1d"].reason_zh
    assert full.overall_status == "degraded"


def test_cold_read_never_waits_and_failure_retains_last_success(local, monkeypatch):
    store, _, svc = local
    entered, release = Event(), Event()
    original = store.list_storage_partitions

    def blocked():
        entered.set()
        assert release.wait(10)
        return original()

    monkeypatch.setattr(store, "list_storage_partitions", blocked)
    with ThreadPoolExecutor() as pool:
        try:
            request = pool.submit(svc.data_health.read)
            assert entered.wait(5)
            cold = request.result(timeout=1)
            assert cold.computing and cold.overall_status == "computing" and cold.last_success_at is None
            assert pool.submit(svc.data_health.summary).result(timeout=1).computing
        finally:
            release.set()
    first = svc.data_health.read(refresh=True)
    assert first.last_success_at and first.last_error is None

    def failed():
        raise OSError("private path")

    monkeypatch.setattr(store, "list_storage_partitions", failed)
    failed_result = svc.data_health.read(refresh=True)
    assert failed_result.stale and failed_result.overall_status == "degraded"
    assert failed_result.last_success_at == first.last_success_at and failed_result.datasets == first.datasets
    assert failed_result.last_error and "private path" not in failed_result.model_dump_json()
    assert svc.data_health.summary().last_error == failed_result.last_error


def test_empty_lake_and_authenticated_api_summary_share_one_snapshot(local, monkeypatch):
    from main import app
    from security import local_auth, service_auth

    svc = local[2]
    monkeypatch.setattr(service_auth, "get_effective_runtime_mode", lambda: "local_research")
    monkeypatch.setattr(local_auth, "resolve_expected_local_token", lambda: "t" * 40)
    monkeypatch.setitem(app.dependency_overrides, get_v2_workbench_service, lambda: svc)
    client = TestClient(app)
    path = "/api/v2/data-health"
    for route in (path, path + "/summary"):
        assert client.get(route).status_code == 401
    client.headers["X-QuantPilot-Local-Token"] = "t" * 40
    assert client.get(path, headers={"Origin": "https://example.org"}).status_code == 403
    response = client.get(path, params={"refresh": True})
    assert response.status_code == 200
    full = response.json()
    rows = full.pop("datasets")
    assert full["overall_status"] == "missing" and full["last_success_at"] and not full["computing"]
    assert {item["dataset_id"] for item in rows} == {
        "us_daily_1d", "us_intraday_4h", "hk_daily_1d", "cn_daily_1d",
        "crypto_daily_1d", "macro_series", "sec_xbrl_pit",
    }
    for item in rows:
        assert item["status"] == "missing" and item["as_of"] is item["lag_units"] is None
        assert item["expected_as_of"] and item["symbol_count"] == item["row_count"] == 0
    assert full["survivorship_coverage_ratio"] is None and full["survivorship_warning"]
    assert full["validity_tag"] == "EXPLORATORY_SURVIVORSHIP_BIASED"
    assert client.get(path + "/summary").json() == full
    assert client.get(path).json()["datasets"] == rows
    assert client.get(path, params={"refresh": "invalid"}).status_code == 422
