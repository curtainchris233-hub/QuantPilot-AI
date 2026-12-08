"""Comprehensive tests for v3.9 P1: Automated Multi-Market Daily Research Email Delivery."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from config import settings
from database import SessionLocal, init_db
from decision.daily_report import generate_daily_report
from decision.report_email import build_email_subject, render_daily_report_html
from main import app
from models.alert import AlertLedger
from models.signal import DailyBrief, DailyReportDelivery
from sentinel.email_providers import OutgoingEmail, ResendProvider, SmtpProvider, send_email
from sentinel.ledger import AlertLedgerService
from services.market_calendar import (
    CALENDAR_MODE_24X7,
    CALENDAR_MODE_EXCHANGE,
    CALENDAR_MODE_FALLBACK,
    bjt_today,
    market_session_context,
)
from services.report_delivery import (
    daily_report_due_job,
    deliver_daily_report,
    get_daily_report_detail,
    get_report_settings_public,
    list_daily_reports,
    save_report_settings,
    send_test_report,
)


PROVENANCE_KEYS = ("source", "as_of", "basis", "risks", "invalidation")


def _assert_provenance(prov: dict) -> None:
    assert isinstance(prov, dict)
    for k in PROVENANCE_KEYS:
        assert prov.get(k), f"Missing required provenance field {k!r}: {prov}"


def _mock_quote(symbol: str, price: float = 120.0, chg: float = 1.5, ccy: str = "USD"):
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": chg,
        "currency": ccy,
        "quality_status": "REALTIME",
        "source": "mock_feed",
        "updated_at": datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc).isoformat(),
    }


def _mock_score(symbol: str, inv: float, tim: float, risk: float, price: float = 100.0, ccy: str = "USD"):
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": 1.25,
        "currency": ccy,
        "price_as_of": "2026-11-27T07:00:00+00:00",
        "investment_score": inv,
        "timing_score": tim,
        "risk_score": risk,
        "composite_score": round(0.5 * inv + 0.5 * tim - 0.4 * risk, 1),
        "data_quality": {
            "score_status": "REALTIME",
            "quote_source": "mock_feed",
            "quote_quality": "REALTIME",
        },
        "provenance": {"investment": {"method": "measured_v2", "unavailable_inputs": []}},
    }


# ---------------------------------------------------------------------------
# 1. Market Calendar & Timezone Semantics
# ---------------------------------------------------------------------------


def test_market_calendar_holidays_weekends_and_24x7_crypto():
    # Friday 2026-11-27 08:00 BJT (= 00:00 UTC): US was closed Thu Nov 26 (Thanksgiving)
    nov27_bjt8 = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
    us_ctx = market_session_context("US", nov27_bjt8)
    cn_ctx = market_session_context("CN", nov27_bjt8)
    hk_ctx = market_session_context("HK", nov27_bjt8)
    cr_ctx = market_session_context("CRYPTO", nov27_bjt8)

    assert us_ctx["fresh"] is False
    assert us_ctx["last_session"] == "2026-11-25"
    assert us_ctx["calendar_mode"] == CALENDAR_MODE_EXCHANGE
    assert cn_ctx["fresh"] is True and cn_ctx["last_session"] == "2026-11-26"
    assert hk_ctx["fresh"] is True and hk_ctx["last_session"] == "2026-11-26"
    assert cr_ctx["fresh"] is True and cr_ctx["calendar_mode"] == CALENDAR_MODE_24X7

    # Monday 2026-11-30 08:00 BJT (= 00:00 UTC): CN/HK/US had weekend -> all fresh=False, Crypto stays fresh
    mon_bjt8 = datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc)
    for m in ("CN", "HK", "US"):
        assert market_session_context(m, mon_bjt8)["fresh"] is False
    assert market_session_context("CRYPTO", mon_bjt8)["fresh"] is True

    # China National Day: Fri 2026-10-02 08:00 BJT -> CN closed Oct 1, US open Oct 1
    oct2_bjt8 = datetime(2026, 10, 2, 0, 0, tzinfo=timezone.utc)
    assert market_session_context("CN", oct2_bjt8)["fresh"] is False
    assert market_session_context("US", oct2_bjt8)["fresh"] is True

    # Beyond XSHG bundled holiday horizon (2027) -> honest weekday fallback disclosure
    far_future = datetime(2027, 1, 5, 0, 0, tzinfo=timezone.utc)
    cn_far = market_session_context("CN", far_future)
    assert cn_far["calendar_mode"] == CALENDAR_MODE_FALLBACK


def test_bjt_date_boundary_never_overwrites_previous_day():
    # 2026-11-27 17:30 UTC == 2026-11-28 01:30 Asia/Shanghai
    early_bjt = datetime(2026, 11, 27, 17, 30, tzinfo=timezone.utc)
    assert bjt_today(early_bjt).isoformat() == "2026-11-28"


# ---------------------------------------------------------------------------
# 2. Structured Multi-Market Report, Non-Repackaging, Provenance & Focus Picks
# ---------------------------------------------------------------------------


def _patch_report_deps(scores_by_sym):
    def fake_eval(sym, save_to_db=False):
        return scores_by_sym[sym]

    def fake_quote(sym, force_refresh=False):
        if sym.endswith((".SH", ".SZ")):
            return _mock_quote(sym, 3600.0, 0.8, "CNY")
        if sym.endswith(".HK") or sym == "^HSI":
            return _mock_quote(sym, 22500.0, -0.4, "HKD")
        if sym.endswith("-USDT"):
            return _mock_quote(sym, 62000.0, 2.1, "USDT")
        return _mock_quote(sym, 550.0, 0.5, "USD")

    return (
        patch("decision.daily_report.ScoreFusionEngine.evaluate_symbol", side_effect=fake_eval),
        patch("decision.daily_report.gateway.get_quote", side_effect=fake_quote),
        patch(
            "decision.daily_report.gateway.get_market_overview",
            return_value={"indices": {"SPY": _mock_quote("SPY", 580.0, 0.4)}, "market_regime": "NORMAL", "vix_level": 16.5, "vix_available": True},
        ),
        patch("decision.daily_report.gateway.get_macro_rates", return_value={"available": True, "yields": {"10Y": 4.25, "2Y": 4.10}, "spread_10y_2y": 0.15, "inverted": False, "curve_label_zh": "正常正斜率", "sources_used": ["federal_reserve_h15"], "sofr": {"rate_pct": 4.55}}),
        patch("services.market_regime.get_vix_regime_snapshot", return_value={"vix_spot": 16.5, "vix_term_ratio": 0.91, "hard_brake": False}),
        patch("services.market_regime.get_cross_market_liquidity", return_value={"available": True, "stress_count": 0, "summary_zh": "跨市场流动性平稳"}),
        patch("services.fx_rates.get_units_per_usd_snapshot", return_value={"rates_per_usd": {"USD": 1.0, "CNY": 7.25, "HKD": 7.78}, "fx_quality": "LIVE"}),
        patch("intelligence.news_service.get_market_news", return_value={"items": []}),
        patch("services.macro_calendar.get_macro_calendar_snapshot", return_value={"available": True, "source": "forexfactory", "banner_zh": "", "events": []}),
    )


def test_daily_report_skips_closed_us_holiday_quotes_and_enforces_no_padding():
    init_db()
    # Thanksgiving morning BJT: US is CLOSED (fresh=False), CN/HK/CRYPTO are fresh.
    # All symbols are L3 (none meets L2 threshold) -> focus_picks MUST be empty (never padded!)
    nov27_bjt8 = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc)
    scores = {
        "600519.SH": _mock_score("600519.SH", 65, 55, 35, price=1520.0, ccy="CNY"),
        "NVDA": _mock_score("NVDA", 70, 50, 40, price=140.0, ccy="USD"),
        "BTC-USDT": _mock_score("BTC-USDT", 68, 52, 42, price=62000.0, ccy="USDT"),
    }
    patches = _patch_report_deps(scores)
    with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8]:
        res = generate_daily_report(
            universe=["600519.SH", "NVDA", "BTC-USDT"],
            markets=["CN", "HK", "US", "CRYPTO"],
            now_utc=nov27_bjt8,
            persist=True,
        )

    rep = res["report"]
    assert res["date"] == "2026-11-27"
    assert res["focus_picks"] == []
    assert "宁缺毋滥" in rep["focus_picks_empty_reason_zh"]
    assert "¥1,520.00" in res["markdown"]

    # Closed US market MUST NOT repackage stale index quotes
    us_sec = next(m for m in rep["markets"] if m["market"] == "US")
    assert us_sec["fresh"] is False
    assert us_sec["skipped_stale"] is True
    assert us_sec["quotes"] == []
    assert "不重复" in us_sec["status_zh"]

    # Crypto stays fresh 24x7
    cr_sec = next(m for m in rep["markets"] if m["market"] == "CRYPTO")
    assert cr_sec["fresh"] is True
    assert len(cr_sec["quotes"]) == 3

    # Every judgment block has all 5 required provenance fields
    _assert_provenance(rep["three_minute_conclusion"]["provenance"])
    for m in rep["markets"]:
        _assert_provenance(m["provenance"])
    _assert_provenance(rep["macro"]["provenance"])
    _assert_provenance(rep["sectors"]["provenance"])
    _assert_provenance(rep["watchlist_changes"]["provenance"])
    _assert_provenance(rep["event_calendar"]["provenance"])
    _assert_provenance(rep["strategy_status"]["provenance"])

    # Mobile HTML check
    html_out = res["html"]
    assert "max-width:640px" in html_out
    assert "三分钟核心投资结论" in html_out
    assert "失效条件" in html_out
    assert "宁缺毋滥" in html_out


def test_daily_report_focus_picks_and_watchlist_diff_vs_previous_day():
    init_db()
    day1 = datetime(2026, 11, 24, 0, 0, tzinfo=timezone.utc)
    day2 = datetime(2026, 11, 25, 0, 0, tzinfo=timezone.utc)

    scores_d1 = {
        "NVDA": _mock_score("NVDA", 65, 55, 35, price=135.0, ccy="USD"),  # L3
        "AAPL": _mock_score("AAPL", 60, 50, 30, price=220.0, ccy="USD"),  # L3
    }
    scores_d2 = {
        "NVDA": _mock_score("NVDA", 86, 80, 28, price=142.0, ccy="USD"),  # L2 -> Focus Pick!
        "AAPL": _mock_score("AAPL", 45, 40, 82, price=205.0, ccy="USD"),  # L1 Risk Exit!
    }

    p1 = _patch_report_deps(scores_d1)
    with p1[0], p1[1], p1[2], p1[3], p1[4], p1[5], p1[6], p1[7], p1[8]:
        generate_daily_report(universe=["NVDA", "AAPL"], markets=["US", "CRYPTO"], now_utc=day1, persist=True)

    p2 = _patch_report_deps(scores_d2)
    with p2[0], p2[1], p2[2], p2[3], p2[4], p2[5], p2[6], p2[7], p2[8]:
        res2 = generate_daily_report(universe=["NVDA", "AAPL"], markets=["US", "CRYPTO"], now_utc=day2, persist=True)

    rep2 = res2["report"]
    assert len(res2["focus_picks"]) == 1
    assert res2["focus_picks"][0]["symbol"] == "NVDA"
    assert res2["focus_picks"][0]["trade_plan"]["risk_reward_ratio"] >= 2.0
    # 日报与研究页共用同一套六维角色，直接写进正文
    pick_roles = res2["focus_picks"][0]["research_roles"]
    assert pick_roles["summary_zh"].startswith("六维角色：")
    assert len(pick_roles["stances"]) == 6
    assert "六维角色" in res2["markdown"]
    _assert_provenance(res2["focus_picks"][0]["provenance"])

    assert res2["l1_count"] == 1
    _assert_provenance(rep2["opportunities_and_risks"]["l1_exits"][0]["provenance"])

    wl = rep2["watchlist_changes"]
    assert wl["has_baseline"] is True
    assert wl["baseline_date"] == "2026-11-24"
    assert "NVDA" in wl["newly_l2"]
    assert "AAPL" in wl["newly_l1"]


# ---------------------------------------------------------------------------
# 3. Email Providers (Resend & SMTP) — Honest NOT_CONFIGURED, Success, 4xx, 5xx
# ---------------------------------------------------------------------------


def test_email_unconfigured_never_reports_sent():
    msg = OutgoingEmail(subject="test", html="<p>hi</p>", text="hi", to=["user@example.com"])
    res = send_email(msg)
    assert res.ok is False
    assert res.status == "NOT_CONFIGURED"
    assert res.provider is None


def test_resend_provider_success_4xx_and_secret_redaction(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_secret_unit_test_key_99999")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <onboarding@resend.dev>")

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["headers"] = headers
        captured["json"] = json
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"id": "msg_abc123"}
        return resp

    msg = OutgoingEmail(
        subject="日报标题",
        html="<h1>HTML Body</h1>",
        text="Plain Body",
        to=["owner@example.com"],
        idempotency_key="qp-daily-2026-11-27-email-a1",
    )
    with patch("sentinel.email_providers.httpx.post", side_effect=fake_post):
        res = ResendProvider().send(msg)

    assert res.ok is True
    assert res.status == "SENT"
    assert res.message_id == "msg_abc123"
    assert captured["headers"]["Idempotency-Key"] == "qp-daily-2026-11-27-email-a1"
    assert captured["json"]["html"] == "<h1>HTML Body</h1>"
    assert captured["json"]["text"] == "Plain Body"

    # 403 error: non-retryable, captures message, redacts API key
    err_resp = MagicMock()
    err_resp.status_code = 403
    err_resp.json.return_value = {"name": "validation_error", "message": "Invalid key re_secret_unit_test_key_99999"}
    with patch("sentinel.email_providers.httpx.post", return_value=err_resp):
        r_err = ResendProvider().send(msg)
    assert r_err.ok is False
    assert r_err.status == "FAILED"
    assert r_err.retryable is False
    assert "re_secret_unit_test_key_99999" not in (r_err.error or "")
    assert "403" in (r_err.error or "")


def test_smtp_provider_ssl_and_auth_failure(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.qq.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 465)
    monkeypatch.setattr(settings, "SMTP_USER", "sender@qq.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "super_secret_auth_code")
    monkeypatch.setattr(settings, "SMTP_USE_SSL", "auto")

    fake_srv = MagicMock()
    fake_srv.send_message.return_value = {}
    msg = OutgoingEmail(subject="SMTP 测试", html="<p>HTML</p>", text="TEXT", to=["recv@qq.com"])

    with patch("sentinel.email_providers.smtplib.SMTP_SSL", return_value=fake_srv) as mock_ssl:
        res = SmtpProvider().send(msg)

    assert res.ok is True
    assert res.status == "SENT"
    assert res.provider == "smtp"
    assert res.message_id
    mock_ssl.assert_called_once()
    fake_srv.login.assert_called_once_with("sender@qq.com", "super_secret_auth_code")
    fake_srv.send_message.assert_called_once()

    # Verify multipart HTML + text attachment
    sent_em = fake_srv.send_message.call_args[0][0]
    assert sent_em.is_multipart()
    body_types = [part.get_content_type() for part in sent_em.walk()]
    assert "text/plain" in body_types and "text/html" in body_types


# ---------------------------------------------------------------------------
# 4. Delivery Idempotency, Transient Retry, Failed Resend, Stale-PENDING Reclaim
# ---------------------------------------------------------------------------


def test_delivery_idempotency_retry_failed_resend_and_stale_reclaim(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_mock_key_123456")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <onboarding@resend.dev>")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.com")

    # Seed one persisted brief for 2026-11-26
    db = SessionLocal()
    try:
        db.query(DailyReportDelivery).filter_by(report_date="2026-11-26").delete()
        db.query(DailyBrief).filter_by(date_str="2026-11-26").delete()
        db.add(DailyBrief(date_str="2026-11-26", full_markdown="# Report", html_body="<p>Report</p>", text_body="Report"))
        db.commit()
    finally:
        db.close()

    # 1) First scheduled send fails with 500 -> retries 3 times -> status FAILED
    resp_500 = MagicMock(status_code=500)
    resp_500.json.return_value = {"message": "upstream outage"}
    with patch("sentinel.email_providers.httpx.post", return_value=resp_500) as m_post:
        r1 = deliver_daily_report(report_date="2026-11-26", kind="SCHEDULED", retry_backoff=(0.0, 0.0))
    assert r1["failed_count"] == 1
    assert r1["sent_count"] == 0
    assert m_post.call_count == 3

    # 2) Manual resend recovers the FAILED slot -> SENT
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {"id": "msg_recovered_1"}
    with patch("sentinel.email_providers.httpx.post", return_value=resp_200) as m_post2:
        r2 = deliver_daily_report(report_date="2026-11-26", kind="MANUAL", retry_backoff=(0.0,))
    assert r2["sent_count"] == 1
    assert r2["results"][0]["delivery"]["provider_message_id"] == "msg_recovered_1"
    assert m_post2.call_count == 1

    # 3) Subsequent scheduled run for same date is DEDUPED (zero outbound calls)
    with patch("sentinel.email_providers.httpx.post", return_value=resp_200) as m_post3:
        r3 = deliver_daily_report(report_date="2026-11-26", kind="SCHEDULED")
    assert r3["deduped_count"] == 1
    assert m_post3.call_count == 0

    # 4) Test send adds 【测试】 prefix and works even after scheduled send is SENT
    with patch("sentinel.email_providers.httpx.post", return_value=resp_200) as m_test:
        rt = send_test_report(report_date="2026-11-26", to=["test@example.com"])
    assert rt["sent_count"] == 1
    assert rt["subject"].startswith("【测试】")
    assert m_test.call_count == 1

    # 5) Stale PENDING (>10 min old) in AlertLedger AND DailyReportDelivery gets reclaimed
    db = SessionLocal()
    try:
        stale_ts = datetime.now(timezone.utc) - timedelta(minutes=15)
        db.query(AlertLedger).filter_by(dedupe_key="2026-11-26:NVDA:L1_TEST:resend").delete()
        db.add(
            AlertLedger(
                dedupe_key="2026-11-26:NVDA:L1_TEST:resend",
                market_date="2026-11-26",
                symbol="NVDA",
                alert_type="L1_TEST",
                channel="resend",
                status="PENDING",
                created_at=stale_ts,
                updated_at=stale_ts,
            )
        )
        db.commit()
        claimed, rec = AlertLedgerService.claim_slot(db, "2026-11-26", "NVDA", "L1_TEST", "resend", "T", "B")
        assert claimed is True and rec is not None

        db.query(DailyReportDelivery).filter_by(dedupe_key="DAILY_REPORT:2026-11-25:email").delete()
        db.query(DailyBrief).filter_by(date_str="2026-11-25").delete()
        db.add(DailyBrief(date_str="2026-11-25", full_markdown="# R", html_body="<p>R</p>", text_body="R"))
        db.add(
            DailyReportDelivery(
                report_date="2026-11-25",
                kind="SCHEDULED",
                channel="email",
                dedupe_key="DAILY_REPORT:2026-11-25:email",
                status="PENDING",
                claimed_at=(datetime.now(timezone.utc) - timedelta(minutes=15)).replace(tzinfo=None),
            )
        )
        db.commit()
    finally:
        db.close()

    with patch("sentinel.email_providers.httpx.post", return_value=resp_200):
        r_stale = deliver_daily_report(report_date="2026-11-25", kind="SCHEDULED")
    assert r_stale["sent_count"] == 1


def test_daily_report_due_job_respects_bjt_schedule(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_sched_test_12345")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <onboarding@resend.dev>")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.com")

    save_report_settings({"enabled": True, "send_time": "08:00", "timezone": "Asia/Shanghai", "markets": ["US", "CRYPTO"], "recipients": ["owner@example.com"]})

    # Seed brief for 2026-11-22 so due job doesn't hit live network
    db = SessionLocal()
    try:
        db.query(DailyReportDelivery).filter_by(report_date="2026-11-22").delete()
        db.query(DailyBrief).filter_by(date_str="2026-11-22").delete()
        db.add(DailyBrief(date_str="2026-11-22", full_markdown="# Sunday Crypto", html_body="<p>Crypto</p>", text_body="Crypto"))
        db.commit()
    finally:
        db.close()

    # 07:55 BJT (= 23:55 UTC prev day) -> BEFORE_SCHEDULE
    before_8 = datetime(2026, 11, 21, 23, 55, tzinfo=timezone.utc)
    res_early = daily_report_due_job(now_utc=before_8)
    assert res_early["ran"] is False and res_early["reason"] == "BEFORE_SCHEDULE"

    # 08:02 BJT (= 00:02 UTC) -> triggers real send
    after_8 = datetime(2026, 11, 22, 0, 2, tzinfo=timezone.utc)
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {"id": "msg_sched_0800"}
    with patch("sentinel.email_providers.httpx.post", return_value=resp_200):
        res_due = daily_report_due_job(now_utc=after_8)
    assert res_due["ran"] is True
    assert res_due["result"]["sent_count"] == 1

    # 08:03 BJT -> ALREADY_SENT (no second send)
    res_again = daily_report_due_job(now_utc=datetime(2026, 11, 22, 0, 3, tzinfo=timezone.utc))
    assert res_again["ran"] is False and res_again["reason"] == "ALREADY_SENT"




def test_due_job_stops_retrying_unconfigured_delivery(monkeypatch):
    """邮件通道没配置时，重试再多次也不会成功：达到上限就当天终止，不刷日志。"""
    init_db()
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    save_report_settings(
        {
            "enabled": True,
            "send_time": "00:00",
            "timezone": "Asia/Shanghai",
            "markets": ["US"],
            "recipients": ["owner@example.com"],
        }
    )
    date_str = "2026-12-08"
    now = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)
    old_ts = (now - timedelta(hours=1)).replace(tzinfo=None)
    db = SessionLocal()
    try:
        db.query(DailyReportDelivery).filter_by(dedupe_key=f"DAILY_REPORT:{date_str}:email").delete()
        db.add(
            DailyReportDelivery(
                report_date=date_str,
                kind="SCHEDULED",
                channel="email",
                dedupe_key=f"DAILY_REPORT:{date_str}:email",
                status="NOT_CONFIGURED",
                attempts=5,
                created_at=old_ts,
                updated_at=old_ts,
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        res = daily_report_due_job(now_utc=now)
        assert res["ran"] is False
        assert res["reason"] == "NOT_CONFIGURED_TERMINAL"
        db = SessionLocal()
        try:
            row = db.query(DailyReportDelivery).filter_by(dedupe_key=f"DAILY_REPORT:{date_str}:email").one()
            assert int(row.attempts or 0) == 5  # 没再尝试
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.query(DailyReportDelivery).filter_by(dedupe_key=f"DAILY_REPORT:{date_str}:email").delete()
            db.commit()
        finally:
            db.close()

# ---------------------------------------------------------------------------
# 5. FastAPI Endpoints, RBAC, Settings Security & Worker CLI
# ---------------------------------------------------------------------------


def test_reports_api_rbac_and_settings_never_leak_secrets(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-secret-xyz")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_never_leak_this_key")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "smtp_never_leak_pw")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <onboarding@resend.dev>")

    client = TestClient(app)
    user_hdr = {"X-QuantPilot-Service-Secret": "test-secret-xyz", "X-QuantPilot-User-Role": "user"}
    admin_hdr = {"X-QuantPilot-Service-Secret": "test-secret-xyz", "X-QuantPilot-User-Role": "admin"}

    # Non-admin blocked from reports & report settings
    assert client.get("/api/reports/daily", headers=user_hdr).status_code == 403
    assert client.post("/api/reports/daily/test-send", headers=user_hdr, json={}).status_code == 403
    assert client.get("/api/settings/report", headers=user_hdr).status_code == 403
    assert client.put("/api/settings/report", headers=user_hdr, json={"send_time": "08:30"}).status_code == 403

    # Admin reads & updates report settings; response must NEVER contain raw secrets
    r_get = client.get("/api/settings/report", headers=admin_hdr)
    assert r_get.status_code == 200
    body_text = r_get.text
    assert "re_never_leak_this_key" not in body_text
    assert "smtp_never_leak_pw" not in body_text
    assert r_get.json()["email_provider"]["configured"] is True

    r_put = client.put(
        "/api/settings/report",
        headers=admin_hdr,
        json={"send_time": "07:45", "markets": ["CN", "US", "CRYPTO"], "recipients": ["owner@example.com"]},
    )
    assert r_put.status_code == 200
    assert r_put.json()["report"]["send_time"] == "07:45"

    # Invalid time rejected with 400
    assert client.put("/api/settings/report", headers=admin_hdr, json={"send_time": "25:99"}).status_code == 400

    # History & 404 detail
    r_hist = client.get("/api/reports/daily", headers=admin_hdr)
    assert r_hist.status_code == 200
    assert "items" in r_hist.json()
    assert client.get("/api/reports/daily/1999-01-01", headers=admin_hdr).status_code == 404


def test_worker_cli_daily_report_mode(monkeypatch):
    import worker

    with patch(
        "worker.DailyBriefGenerator.generate",
        return_value={"date": "2026-11-27", "l1_count": 0, "l2_count": 1, "l3_count": 2, "focus_picks": [{}], "markdown": "# Daily"},
    ), patch("worker.r2_client.put_bytes", return_value={"storage": "local"}), patch(
        "services.report_delivery.deliver_daily_report",
        return_value={"sent_count": 1, "failed_count": 0, "unconfigured_count": 0},
    ):
        assert worker.main(["--mode", "daily-report", "--force-lease"]) == 0
