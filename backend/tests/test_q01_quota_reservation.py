"""Q01 regression: provider quota must be reserved atomically BEFORE billable calls.

Root cause fixed here: `record_provider_usage` used to swallow database errors and report
zero usage, while `check_provider_quota` returned "allowed" when accounting was unreadable.
Both turned an unknown into a silent permission to spend money. These tests fail closed:
no external call may happen when the quota ledger cannot prove the request is affordable.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from services import service_connections
from services.service_connections import (
    QuotaExhausted,
    QuotaUnavailable,
    check_provider_quota,
    record_provider_usage,
    release_provider_usage,
    reserve_provider_usage,
    settle_provider_usage,
)
from sentinel.email_providers import OutgoingEmail, ResendProvider


@pytest.fixture(autouse=True)
def _clean_quota_rows():
    from database import SessionLocal
    from models.service_connection import ProviderUsageCounter

    service_connections.ensure_service_connection_tables()
    db = SessionLocal()
    try:
        db.query(ProviderUsageCounter).delete()
        db.commit()
    finally:
        db.close()
    yield


class _BrokenDB:
    """Minimal session stub whose every data operation raises (simulates DB outage)."""

    def execute(self, *args, **kwargs):
        raise RuntimeError("database is down")

    def query(self, *args, **kwargs):
        raise RuntimeError("database is down")

    def rollback(self):
        return None

    def commit(self):
        return None

    def close(self):
        return None


def _break_database(monkeypatch):
    monkeypatch.setattr(service_connections.database, "SessionLocal", lambda: _BrokenDB())


def test_reservation_increments_and_exhausts_at_the_limit():
    spec_limit = int(service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"])
    full = reserve_provider_usage("resend", spec_limit, priority="core")
    assert full.used_count == spec_limit
    assert full.quota_limit == spec_limit
    assert full.warn_level == "STOP_100"
    settle_provider_usage(full)

    # The last usable unit is spent; the next request is refused, never silently free.
    with pytest.raises(QuotaExhausted):
        reserve_provider_usage("resend", 1)


def test_breaker_blocks_normal_priority_at_95_percent_but_allows_core():
    limit = int(service_connections.PROVIDER_SPECS["twelvedata"]["daily_quota_limit"])
    reserve_provider_usage("twelvedata", int(limit * 0.96), priority="core")
    with pytest.raises(QuotaExhausted):
        reserve_provider_usage("twelvedata", 1, priority="normal")
    ok = reserve_provider_usage("twelvedata", 1, priority="core")
    settle_provider_usage(ok)


def test_release_refunds_only_the_reserved_amount():
    reservation = reserve_provider_usage("twelvedata", 5)
    assert reservation.used_count == 5
    assert release_provider_usage(reservation) is True
    again = reserve_provider_usage("twelvedata", 1)
    assert again.used_count == 1
    # A released reservation is idempotent: never refund twice.
    assert release_provider_usage(reservation) is False


def test_accounting_outage_blocks_reservation(monkeypatch):
    _break_database(monkeypatch)
    with pytest.raises(QuotaUnavailable):
        reserve_provider_usage("twelvedata", 1)


def test_accounting_outage_is_reported_as_unknown_never_normal(monkeypatch):
    _break_database(monkeypatch)
    allowed, level = check_provider_quota("twelvedata")
    assert allowed is False
    assert level == "UNKNOWN"


def test_accounting_outage_raises_instead_of_reporting_zero_usage(monkeypatch):
    _break_database(monkeypatch)
    with pytest.raises(QuotaUnavailable):
        record_provider_usage("twelvedata", 1)


def test_resend_does_not_send_when_quota_ledger_is_unavailable(monkeypatch):
    _break_database(monkeypatch)

    def _must_not_send(*args, **kwargs):
        raise AssertionError("Resend must not be called while quota accounting is unavailable")

    monkeypatch.setattr("sentinel.email_providers.httpx.post", _must_not_send)

    result = ResendProvider().send(
        OutgoingEmail(subject="t", html="<p>t</p>", text="t", to=["owner@example.com"])
    )
    assert result.ok is False
    assert result.delivery_stage == "QUOTA_UNAVAILABLE"
    assert result.retryable is True


def test_resend_does_not_send_when_quota_is_exhausted(monkeypatch):
    limit = int(service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"])
    reserve_provider_usage("resend", limit)

    def _must_not_send(*args, **kwargs):
        raise AssertionError("Resend must not be called after the daily quota is exhausted")

    monkeypatch.setattr("sentinel.email_providers.httpx.post", _must_not_send)

    result = ResendProvider().send(
        OutgoingEmail(subject="t", html="<p>t</p>", text="t", to=["owner@example.com"])
    )
    assert result.ok is False
    assert result.delivery_stage == "QUOTA_GUARD"


def test_twelvedata_blocks_before_http_when_quota_ledger_is_unavailable(monkeypatch):
    from data_gateway import commercial_providers

    monkeypatch.setattr(commercial_providers, "twelvedata_api_key", lambda: "dummy-key")
    monkeypatch.setattr(commercial_providers, "_to_twelvedata_symbol", lambda ident: "NVDA")

    def _must_not_send(*args, **kwargs):
        raise AssertionError("Twelve Data HTTP must not be called without a quota reservation")

    monkeypatch.setattr(commercial_providers.requests, "get", _must_not_send)
    monkeypatch.setattr(
        commercial_providers,
        "reserve_provider_usage",
        lambda *a, **k: (_ for _ in ()).throw(QuotaUnavailable("twelvedata", "账本不可用")),
        raising=False,
    )
    # The call site imports inside the function, so patch the source module instead.
    monkeypatch.setattr(
        service_connections,
        "reserve_provider_usage",
        lambda *a, **k: (_ for _ in ()).throw(QuotaUnavailable("twelvedata", "账本不可用")),
    )

    with pytest.raises(RuntimeError):
        commercial_providers.fetch_twelvedata_bars(
            {"canonical": "NVDA", "market": "us_equity", "currency": "USD"}, period="1y", interval="1d"
        )


@pytest.mark.skipif(
    not os.environ.get("QUANTPILOT_TEST_PG_DSN"),
    reason="PostgreSQL 17 concurrency test runs only when QUANTPILOT_TEST_PG_DSN is provided",
)
def test_concurrent_reservations_never_exceed_the_daily_limit():
    """Real transaction test (PostgreSQL 17): 40 threads race for exactly 30 units."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    dsn = os.environ["QUANTPILOT_TEST_PG_DSN"]
    engine = create_engine(dsn, future=True, pool_size=40, max_overflow=10)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    original = service_connections.database.SessionLocal
    original_limit = service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"]
    service_connections.database.SessionLocal = factory
    try:
        service_connections.database.Base.metadata.create_all(
            bind=engine,
            tables=[
                service_connections.ServiceConnection.__table__,
                service_connections.ProviderUsageCounter.__table__,
            ],
            checkfirst=True,
        )
        with engine.begin() as conn:
            conn.execute(service_connections.text("DELETE FROM provider_usage_counters"))
        service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"] = 30

        successes: list[int] = []
        rejections: list[str] = []
        lock = threading.Lock()

        def worker() -> None:
            try:
                # priority="core" isolates the atomicity check from the 95% breaker policy.
                reservation = service_connections.reserve_provider_usage("resend", 1, priority="core")
                with lock:
                    successes.append(reservation.used_count)
            except QuotaExhausted as exc:
                with lock:
                    rejections.append(exc.level)
            except Exception as exc:  # pragma: no cover - surfaced as a failure below
                with lock:
                    rejections.append(f"UNEXPECTED:{type(exc).__name__}:{exc}")

        threads = [threading.Thread(target=worker) for _ in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert len(successes) == 30, f"expected exactly 30 reservations, got {sorted(successes)}"
        assert sorted(successes) == list(range(1, 31)), "each reservation must consume one distinct unit"
        assert len(rejections) == 10, rejections
        assert set(rejections) == {"STOP_100"}, rejections

        with engine.connect() as conn:
            used = conn.execute(
                service_connections.text("SELECT used_count FROM provider_usage_counters")
            ).scalar()
        assert int(used) == 30, f"ledger must stop at the limit, got {used}"
    finally:
        service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"] = original_limit
        service_connections.database.SessionLocal = original
        engine.dispose()


def test_single_oversized_reservation_is_rejected():
    limit = int(service_connections.PROVIDER_SPECS["resend"]["daily_quota_limit"])
    with pytest.raises(QuotaExhausted):
        reserve_provider_usage("resend", limit + 5)
    # Nothing may have been written for the rejected request.
    after = reserve_provider_usage("resend", 1)
    assert after.used_count == 1
