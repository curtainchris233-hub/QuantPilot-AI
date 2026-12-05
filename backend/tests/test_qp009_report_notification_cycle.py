"""QP-009: two-day report idempotency and a 20-event notification latency cycle."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from config import settings
from database import SessionLocal, init_db
from decision.daily_report import generate_daily_report
from models.monitor import NotificationDelivery
from models.signal import DailyBrief, DailyReportDelivery
from sentinel.delivery_status import DELIVERED, PROVIDER_ACCEPTED
from sentinel.notify import dispatch_unified_notification, list_notification_deliveries
from services.report_delivery import deliver_daily_report


REPORT_DATES = ("2026-11-30", "2026-12-01")


def _mock_quote(symbol: str, price: float, currency: str = "USD"):
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": 0.8,
        "currency": currency,
        "quality_status": "REALTIME",
        "source": "qp009_fixture",
        "updated_at": "2026-12-01T07:00:00+00:00",
    }


def _mock_score(symbol: str, price: float, currency: str):
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": 1.25,
        "currency": currency,
        "price_as_of": "2026-12-01T07:00:00+00:00",
        "investment_score": 70.0,
        "timing_score": 60.0,
        "risk_score": 35.0,
        "composite_score": 52.0,
        "data_quality": {
            "score_status": "REALTIME",
            "quote_source": "qp009_fixture",
            "quote_quality": "REALTIME",
        },
        "provenance": {"investment": {"method": "fixture", "unavailable_inputs": []}},
    }


def _patches(scores):
    def fake_quote(symbol: str, force_refresh: bool = False):
        if symbol.endswith((".SH", ".SZ")):
            return _mock_quote(symbol, 3600.0, "CNY")
        if symbol.endswith(".HK"):
            return _mock_quote(symbol, 22500.0, "HKD")
        if symbol.endswith("-USDT"):
            return _mock_quote(symbol, 62000.0, "USDT")
        return _mock_quote(symbol, 550.0, "USD")

    return (
        patch("decision.daily_report.ScoreFusionEngine.evaluate_symbol", side_effect=lambda s, save_to_db=False: scores[s]),
        patch("decision.daily_report.gateway.get_quote", side_effect=fake_quote),
        patch(
            "decision.daily_report.gateway.get_market_overview",
            return_value={
                "indices": {"SPY": _mock_quote("SPY", 580.0)},
                "market_regime": "NORMAL",
                "vix_level": 16.5,
                "vix_available": True,
            },
        ),
        patch(
            "decision.daily_report.gateway.get_macro_rates",
            return_value={
                "available": True,
                "yields": {"10Y": 4.25, "2Y": 4.10},
                "spread_10y_2y": 0.15,
                "inverted": False,
                "curve_label_zh": "正常正斜率",
                "sources_used": ["qp009_fixture"],
                "sofr": {"rate_pct": 4.55},
            },
        ),
        patch(
            "services.market_regime.get_vix_regime_snapshot",
            return_value={"vix_spot": 16.5, "vix_term_ratio": 0.91, "hard_brake": False},
        ),
        patch(
            "services.market_regime.get_cross_market_liquidity",
            return_value={"available": True, "stress_count": 0, "summary_zh": "跨市场流动性平稳"},
        ),
        patch(
            "services.fx_rates.get_units_per_usd_snapshot",
            return_value={"rates_per_usd": {"USD": 1.0, "CNY": 7.25, "HKD": 7.78}, "fx_quality": "LIVE"},
        ),
        patch("intelligence.news_service.get_market_news", return_value={"items": []}),
        patch(
            "services.macro_calendar.get_macro_calendar_snapshot",
            return_value={"available": True, "source": "qp009_fixture", "banner_zh": "", "events": []},
        ),
    )


def _cleanup() -> None:
    db = SessionLocal()
    try:
        db.query(DailyReportDelivery).filter(DailyReportDelivery.report_date.in_(REPORT_DATES)).delete(
            synchronize_session=False
        )
        db.query(DailyBrief).filter(DailyBrief.date_str.in_(REPORT_DATES)).delete(synchronize_session=False)
        db.query(NotificationDelivery).filter(NotificationDelivery.symbol.like("QP09%")).delete(
            synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def _p95(values):
    ordered = sorted(float(v) for v in values if v is not None)
    return ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)]


def test_qp009_two_scheduled_days_same_day_rerun_and_twenty_notifications(monkeypatch):
    init_db()
    _cleanup()
    settings_row = {
        "enabled": True,
        "send_time": "08:00",
        "timezone": "Asia/Shanghai",
        "markets": ["US", "CRYPTO"],
        "channels": ["email"],
        "recipients": ["owner@example.com"],
    }
    scores = {
        "NVDA": _mock_score("NVDA", 140.0, "USD"),
        "BTC-USDT": _mock_score("BTC-USDT", 62000.0, "USDT"),
    }
    patches = _patches(scores)
    briefs = []
    try:
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8]:
            for day in ("2026-11-30", "2026-12-01"):
                now = datetime.fromisoformat(day + "T00:00:00+00:00")
                briefs.append(
                    generate_daily_report(
                        universe=["NVDA", "BTC-USDT"],
                        markets=["US", "CRYPTO"],
                        now_utc=now,
                        persist=True,
                    )
                )

        monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
        monkeypatch.setattr(settings, "RESEND_API_KEY", "re_qp009_fixture")
        monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <onboarding@resend.dev>")
        monkeypatch.setattr("services.report_delivery.get_report_settings", lambda: settings_row)

        response_ok = MagicMock(status_code=200)
        response_ok.json.return_value = {"id": "qp009-provider-message"}
        with patch("sentinel.email_providers.httpx.post", return_value=response_ok) as post:
            first = deliver_daily_report(
                report_date=briefs[0]["date"],
                kind="SCHEDULED",
                channels=["email"],
                brief_payload=briefs[0],
            )
            rerun_day1 = deliver_daily_report(
                report_date=briefs[0]["date"],
                kind="SCHEDULED",
                channels=["email"],
                brief_payload=briefs[0],
            )
            second = deliver_daily_report(
                report_date=briefs[1]["date"],
                kind="SCHEDULED",
                channels=["email"],
                brief_payload=briefs[1],
            )
        assert first["sent_count"] == 1 and first["failed_count"] == 0
        assert rerun_day1["deduped_count"] == 1 and rerun_day1["sent_count"] == 0
        assert second["sent_count"] == 1 and second["failed_count"] == 0
        assert post.call_count == 2

        db = SessionLocal()
        try:
            reports = (
                db.query(DailyBrief)
                .filter(DailyBrief.date_str.in_(REPORT_DATES))
                .order_by(DailyBrief.date_str.asc())
                .all()
            )
            deliveries = (
                db.query(DailyReportDelivery)
                .filter(DailyReportDelivery.report_date.in_(REPORT_DATES))
                .order_by(DailyReportDelivery.report_date.asc())
                .all()
            )
            assert [r.date_str for r in reports] == list(REPORT_DATES)
            assert len(deliveries) == 2
            assert all(d.status == PROVIDER_ACCEPTED for d in deliveries)
            assert all(d.status != DELIVERED for d in deliveries)
            assert all(d.provider_message_id == "qp009-provider-message" for d in deliveries)
            assert [d.report_date for d in deliveries] == list(REPORT_DATES)
        finally:
            db.close()

        # Twenty independently confirmed events enter the committed outbox and genuinely reach
        # the configured provider. HTTP 204 proves acceptance, not inbox delivery.
        monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example.invalid/webhook/qp009")
        webhook_ok = MagicMock(status_code=204)
        confirmed = datetime.now(timezone.utc) - timedelta(seconds=1)
        with patch("sentinel.notify.httpx.post", return_value=webhook_ok) as webhook_post:
            for i in range(20):
                out = dispatch_unified_notification(
                    event_category="SIGNAL_L2",
                    level="L2",
                    symbol=f"QP09{i:03d}",
                    title=f"QP-009 synthetic event {i}",
                    text_body="deterministic local delivery fixture",
                    channels=["discord"],
                    dedupe_base=f"qp009:{i}",
                    confirmed_ts=confirmed,
                )
                assert out["sent_count"] == 1
                assert out["failed_count"] == 0
        assert webhook_post.call_count == 20

        delivered = list_notification_deliveries(limit=50)
        rows = [r for r in delivered["items"] if str(r["symbol"]).startswith("QP09")]
        assert len(rows) == 20
        assert all(r["status"] == PROVIDER_ACCEPTED for r in rows)
        assert all(r["delivery_stage"] == PROVIDER_ACCEPTED for r in rows)
        assert all(r["provider_message_id"] is None for r in rows)
        handoff_p95 = _p95([r["confirm_to_handoff_ms"] for r in rows])
        sent_p95 = _p95([r["confirm_to_sent_ms"] for r in rows])
        print(
            "QP009_METRICS",
            {
                "reports": 2,
                "confirm_to_handoff_p95_ms": handoff_p95,
                "confirm_to_sent_p95_ms": sent_p95,
                "notification_sent": len(rows),
                "provider_acceptances": webhook_post.call_count,
            },
        )
        assert handoff_p95 <= 60_000
        assert sent_p95 <= 60_000

        # Reusing the same business keys is a dedupe, not 20 more provider sends.
        with patch("sentinel.notify.httpx.post", return_value=webhook_ok) as replay_post:
            for i in range(20):
                replay = dispatch_unified_notification(
                    event_category="SIGNAL_L2",
                    level="L2",
                    symbol=f"QP09{i:03d}",
                    title=f"QP-009 synthetic event {i}",
                    text_body="deterministic local delivery fixture",
                    channels=["discord"],
                    dedupe_base=f"qp009:{i}",
                    confirmed_ts=confirmed,
                )
                assert replay["deduped_count"] == 1
        assert replay_post.call_count == 0
    finally:
        _cleanup()
