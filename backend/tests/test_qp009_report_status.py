"""QP-009: report and delivery outcomes must be reflected honestly in job status."""

from __future__ import annotations

import pytest

import worker
from services.report_delivery import deliver_daily_report


def test_daily_report_job_status_requires_a_persisted_report():
    status, error, errors = worker._evaluate_daily_report_job(
        {"id": None, "markdown": ""},
        {"sent_count": 0, "failed_count": 0, "unconfigured_count": 0},
        include_alerts=True,
    )
    assert (status, error, errors) == ("FAILED", "DAILY_REPORT_NOT_GENERATED", 1)


def test_daily_report_job_distinguishes_sent_failed_and_unconfigured():
    base_brief = {"id": 1, "markdown": "# report"}
    assert worker._evaluate_daily_report_job(
        base_brief,
        {"sent_count": 1, "failed_count": 0, "unconfigured_count": 0, "deduped_count": 0},
        include_alerts=True,
    )[0] == "OK"
    assert worker._evaluate_daily_report_job(
        base_brief,
        {"sent_count": 0, "failed_count": 1, "unconfigured_count": 0, "deduped_count": 0},
        include_alerts=True,
    )[0] == "FAILED"
    assert worker._evaluate_daily_report_job(
        base_brief,
        {"sent_count": 0, "failed_count": 0, "unconfigured_count": 1, "deduped_count": 0},
        include_alerts=True,
    )[0] == "DEGRADED"


def test_weekly_digest_job_status_uses_dispatch_evidence():
    digest = {"period_key": "2026-W49", "markdown": "# weekly"}
    assert worker._evaluate_weekly_digest_job(
        digest,
        {"dispatch": {"sent_count": 1, "failed_count": 0, "deduped_count": 0, "skipped_count": 0}},
        include_alerts=True,
    )[0] == "OK"
    assert worker._evaluate_weekly_digest_job(
        digest,
        {"dispatch": {"sent_count": 0, "failed_count": 1, "deduped_count": 0, "skipped_count": 0}},
        include_alerts=True,
    )[0] == "FAILED"
    assert worker._evaluate_weekly_digest_job(
        digest,
        {"dispatch": {"sent_count": 0, "failed_count": 0, "deduped_count": 0, "skipped_count": 6}},
        include_alerts=True,
    )[0] == "DEGRADED"


def test_blank_report_is_never_sent():
    with pytest.raises(ValueError, match="DAILY_REPORT_NOT_AVAILABLE"):
        deliver_daily_report(
            report_date="2026-12-04",
            kind="SCHEDULED",
            brief_payload={"id": None, "date": "2026-12-04", "markdown": ""},
    )
