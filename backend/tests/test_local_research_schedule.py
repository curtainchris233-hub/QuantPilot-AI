from datetime import datetime, timezone
import json

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

import database
from config import Settings, is_scheduler_enabled, settings, validate_local_research_scheduler
from data_gateway import scheduler as data_scheduler
from data_gateway.local_schedule import local_daily_report_job, local_monitor_job, local_weekly_digest_job
from decision.daily_brief import DailyBriefGenerator
from decision.weekly_digest import WeeklyDigestGenerator, compute_iso_period
from models.monitor import BackgroundJobRun
from models.signal import DailyBrief, DailyReportDelivery, WeeklyDigest


@pytest.fixture
def local_database(tmp_path, monkeypatch):
    original_url = str(database.engine.url)
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "LOCAL_RESEARCH_SCHEDULER_ENABLED", True)
    monkeypatch.setattr(settings, "HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "DAILY_REPORT_ENABLED", True)
    monkeypatch.setattr(settings, "DAILY_REPORT_TIME", "08:00")
    monkeypatch.setattr(settings, "DAILY_REPORT_TIMEZONE", "Asia/Shanghai")
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'schedule.sqlite3'}")
    database.init_db()
    try:
        yield
    finally:
        database.rebind_database_engine(original_url)


def test_scheduler_opt_in_never_registers_cloud_jobs(local_database, monkeypatch):
    scheduler = BackgroundScheduler()
    monkeypatch.setattr(data_scheduler, "scheduler", scheduler)
    monkeypatch.setattr(settings, "MONITOR_ENABLED", True)
    monkeypatch.setattr(settings, "UNIVERSE_SCAN_ENABLED", True)
    monkeypatch.setattr(settings, "LOCAL_RESEARCH_SCHEDULER_ENABLED", False)
    data_scheduler.start_scheduler()
    assert not scheduler.running
    assert scheduler.get_jobs() == []

    monkeypatch.setattr(settings, "LOCAL_RESEARCH_SCHEDULER_ENABLED", True)
    assert not is_scheduler_enabled()
    data_scheduler.start_scheduler()
    try:
        assert scheduler.running
        assert {job.id for job in scheduler.get_jobs()} == {
            "local_daily_report", "local_weekly_digest", "local_monitor", "local_universe_scan",
        }
    finally:
        data_scheduler.stop_scheduler()


@pytest.mark.parametrize(
    ("host", "url", "message"),
    [
        ("0.0.0.0", "sqlite:////tmp/local.db", "loopback"),
        ("127.0.0.1", "sqlite:///:memory:", "persistent SQLite"),
        ("127.0.0.1", "postgresql://database.invalid/qp", "persistent SQLite"),
    ],
)
def test_local_scheduler_rejects_nonlocal_or_ephemeral_runtime(tmp_path, host, url, message):
    config = Settings(
        RUNTIME_MODE="local_research", LOCAL_RESEARCH_SCHEDULER_ENABLED=True,
        HOST=host, DATABASE_URL=url, QUANTPILOT_USER_DATA_DIR=str(tmp_path),
    )
    with pytest.raises(RuntimeError, match=message):
        validate_local_research_scheduler(config)


def test_reports_verify_persisted_content_and_dedupe_two_periods(local_database, monkeypatch):
    def generate_daily(*, markets, now_utc):
        with database.SessionLocal() as db:
            row = DailyBrief(
                date_str=now_utc.date().isoformat(), full_markdown="Test report",
                report_json=json.dumps({"counts": {"evaluated": 0, "failed": 0}}),
            )
            db.add(row)
            db.commit()
            return {"id": row.id}

    def generate_weekly(*, ref_dt, force_regenerate):
        period, week_start, week_end = compute_iso_period(ref_dt)
        with database.SessionLocal() as db:
            db.add(
                WeeklyDigest(
                    period_key=period,
                    week_start=week_start,
                    week_end=week_end,
                    summary_json=json.dumps({"items": 0}),
                    full_markdown="Test digest",
                )
            )
            db.commit()

    monkeypatch.setattr(DailyBriefGenerator, "generate", generate_daily)
    monkeypatch.setattr(WeeklyDigestGenerator, "generate", generate_weekly)
    friday_morning = datetime(2026, 12, 4, 0, 1, tzinfo=timezone.utc)
    saturday_morning = datetime(2026, 12, 5, 1, 1, tzinfo=timezone.utc)
    next_saturday = datetime(2026, 12, 12, 1, 2, tzinfo=timezone.utc)

    assert not local_weekly_digest_job(now=friday_morning)["ran"]
    for planned in (friday_morning, saturday_morning):
        assert local_daily_report_job(now=planned)["status"] == "DEGRADED"
        assert local_daily_report_job(now=planned)["reason"] == "ALREADY_GENERATED"
    for planned in (saturday_morning, next_saturday):
        assert local_weekly_digest_job(now=planned)["status"] == "OK"
        assert local_weekly_digest_job(now=planned)["reason"] == "ALREADY_GENERATED"

    with database.SessionLocal() as db:
        assert db.query(DailyBrief).count() == db.query(WeeklyDigest).count() == 2
        assert db.query(DailyReportDelivery).count() == 0
        jobs = db.query(BackgroundJobRun).all()
        assert len(jobs) == 4
        assert all(json.loads(job.summary_json)["delivery"] == "LOCAL_ARCHIVE_ONLY" for job in jobs)


def test_report_with_unpersisted_id_is_a_failed_run(local_database, monkeypatch):
    monkeypatch.setattr(DailyBriefGenerator, "generate", lambda **kwargs: {"id": 404})
    with pytest.raises(ValueError, match="DAILY_REPORT_NOT_PERSISTED"):
        local_daily_report_job(now=datetime(2026, 12, 5, 1, tzinfo=timezone.utc))
    with database.SessionLocal() as db:
        assert db.query(DailyBrief).count() == 0
        job = db.query(BackgroundJobRun).filter_by(job_name="daily_report").one()
        assert job.status == "FAILED"
        assert not job.notifications_sent


def test_configured_daily_report_uses_real_delivery_and_records_acceptance(local_database, monkeypatch):
    from data_gateway import local_schedule

    delivered = {}

    def deliver(**kwargs):
        delivered.update(kwargs)
        return {
            "brief_id": 101,
            "sent_count": 1,
            "failed_count": 0,
            "unconfigured_count": 0,
            "deduped_count": 0,
        }

    monkeypatch.setattr(local_schedule, "_configured_report_channels", lambda _schedule: ["email"])
    monkeypatch.setattr("services.report_delivery.deliver_daily_report", deliver)

    result = local_daily_report_job(now=datetime(2026, 12, 5, 1, tzinfo=timezone.utc))

    assert result["status"] == "OK"
    assert result["delivery"] == "EXTERNAL_CHANNELS"
    assert delivered["channels"] == ["email"]
    assert delivered["trigger"] == "scheduler"
    with database.SessionLocal() as db:
        job = db.query(BackgroundJobRun).filter_by(job_name="daily_report").one()
        assert job.status == "OK"
        assert job.notifications_sent == 1
        assert json.loads(job.summary_json)["trigger"] == "scheduler"


def test_configured_daily_report_delivery_failure_is_not_reported_as_success(local_database, monkeypatch):
    from data_gateway import local_schedule

    monkeypatch.setattr(local_schedule, "_configured_report_channels", lambda _schedule: ["email"])
    monkeypatch.setattr(
        "services.report_delivery.deliver_daily_report",
        lambda **kwargs: {
            "brief_id": 102,
            "sent_count": 0,
            "failed_count": 1,
            "unconfigured_count": 0,
            "deduped_count": 0,
        },
    )

    result = local_daily_report_job(now=datetime(2026, 12, 5, 1, tzinfo=timezone.utc))

    assert result["status"] == "FAILED"
    with database.SessionLocal() as db:
        job = db.query(BackgroundJobRun).filter_by(job_name="daily_report").one()
        assert job.status == "FAILED"
        assert job.errors_count == 1
        assert job.notifications_sent == 0


def test_local_monitor_keeps_durable_records_and_disables_external_actions(local_database, monkeypatch):
    from services import price_alerts, realtime_monitor
    from strategy_lab import registry

    def forbidden(*args, **kwargs):
        pytest.fail("local monitor invoked cloud side effects")

    def record_alert_check(*, force_refresh, dispatch_notifications):
        assert not force_refresh
        assert not dispatch_notifications
        return {"triggered_count": 0}

    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda universe: [])
    monkeypatch.setattr(realtime_monitor, "dispatch_unified_notification", forbidden)
    monkeypatch.setattr(registry, "evaluate_strategy_drift_and_health", forbidden)
    monkeypatch.setattr(price_alerts, "check_all_price_alerts", record_alert_check)

    result = local_monitor_job()
    assert result["scanned_count"] == result["notifications_sent"] == 0
    assert result["price_alerts"] == {"triggered_count": 0}
    with database.SessionLocal() as db:
        job = db.get(BackgroundJobRun, result["job_run_id"])
        assert job is not None
        assert job.job_name == "monitor_cycle"
        assert job.finished_at is not None


def test_local_monitor_uses_configured_channels_without_enabling_strategy_drift(local_database, monkeypatch):
    from data_gateway import local_schedule
    from services import realtime_monitor

    captured = {}

    def monitor(**kwargs):
        captured.update(kwargs)
        return {
            "job_run_id": None,
            "scanned_count": 0,
            "notifications_sent": 0,
        }

    monkeypatch.setattr(local_schedule, "_configured_notification_channels", lambda: ["email", "telegram"])
    monkeypatch.setattr(realtime_monitor, "run_monitor_cycle", monitor)

    result = local_monitor_job()

    assert result["scanned_count"] == 0
    assert captured["dispatch_notifications"] is True
    assert captured["evaluate_strategy_drift"] is False
    assert captured["channels"] == ["email", "telegram"]
