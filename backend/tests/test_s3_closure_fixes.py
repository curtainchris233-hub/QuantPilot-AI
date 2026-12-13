"""S3-C2 闭环修复回归：部署 RiskGuard、信号过期任务、TV 原始事件、Resend 回执。

所有测试使用临时 SQLite（重绑 database 引擎），不触碰本机真实数据湖/账本。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import database
from config import sqlite_url_for_path


@pytest.fixture()
def closure_env(tmp_path, monkeypatch):
    orig_url = str(database.engine.url)
    database.rebind_database_engine(sqlite_url_for_path(tmp_path / "s3_closure.db"))
    database.init_db()
    try:
        yield
    finally:
        database.rebind_database_engine(orig_url)


def _seed_policy_and_deployment(*, peak_equity: float = 100000.0, current_equity: float = 100000.0):
    from database import SessionLocal
    from engine.deployments.deployment_runner import _deployment_risk_gate
    from models.engine_models import EngineDeployment
    from trading.execution_service import _ensure_defaults

    db = SessionLocal()
    try:
        _ensure_defaults(db)
        dep = EngineDeployment(
            id=1,
            name_zh="S3-C2 风控测试部署",
            version_id=1,
            mode="VIRTUAL_PAPER",
            universe_ref="pool:US",
            benchmark_symbol="SPY",
            initial_capital=100000.0,
            cash=current_equity,
            current_equity=current_equity,
            peak_equity=peak_equity,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.commit()
        return db, dep, _deployment_risk_gate
    except Exception:
        db.close()
        raise


def _gate(db, dep, gate, **overrides):
    kwargs = dict(
        symbol="NVDA",
        side="BUY",
        quantity=100.0,
        price=100.0,
        current_equity=100000.0,
        existing_qty=0.0,
        existing_value=0.0,
        holdings_value=0.0,
        held_symbols=[],
        prices_unreliable=False,
    )
    kwargs.update(overrides)
    return gate(db, dep, **kwargs)


def test_deployment_risk_gate_rejects_equity_untrusted(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        result = _gate(db, dep, gate, current_equity=0.0)
        assert result["allowed"] is False
        assert "净值" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_rejects_unreliable_prices(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        result = _gate(db, dep, gate, prices_unreliable=True)
        assert result["allowed"] is False
        assert "净值不可信" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_rejects_concentration(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        # 65% single-name exposure > global RiskPolicy ceiling 20% (no silent override) -> hard reject.
        result = _gate(db, dep, gate, quantity=650.0)
        assert result["allowed"] is False
        assert "超过上限 20.00%" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_rejects_drawdown_breach(closure_env):
    db, dep, gate = _seed_policy_and_deployment(peak_equity=200000.0, current_equity=100000.0)
    try:
        result = _gate(db, dep, gate, quantity=100.0)
        assert result["allowed"] is False
        assert "回撤" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_allows_reducing_sell_and_keeps_history(closure_env):
    from database import SessionLocal
    from models.engine_models import EngineVirtualOrder

    db, dep, gate = _seed_policy_and_deployment()
    try:
        order = EngineVirtualOrder(
            order_uid="vord_hist_1",
            deployment_id=1,
            symbol="NVDA",
            market="US",
            side="BUY",
            signal_bar_date="2026-12-01",
            filled_bar_date="2026-12-02",
            fill_price=100.0,
            filled_qty=10.0,
            notional=1000.0,
            status="FILLED",
        )
        db.add(order)
        db.commit()
        before = (order.status, order.fill_price, order.filled_qty, order.notional)

        sell = _gate(db, dep, gate, side="SELL", quantity=10.0)
        assert sell["allowed"] is True

        db.refresh(order)
        assert (order.status, order.fill_price, order.filled_qty, order.notional) == before
        assert db.query(EngineVirtualOrder).count() == 1
    finally:
        db.close()


def test_daily_signal_expiry_persists_expired_and_coverage(closure_env):
    from database import SessionLocal
    from jobs.signal_expiry import run_daily_signal_expiry
    from models.engine_models import EngineFormalSignal

    db = SessionLocal()
    try:
        db.add_all(
            [
                EngineFormalSignal(
                    signal_uid="sig_s3c2_stale",
                    dedupe_key="s3c2-stale",
                    deployment_id=1,
                    version_id=1,
                    version_tag="v1-test",
                    strategy_name_zh="S3-C2 测试策略",
                    symbol_name="Palantir",
                    classification="RESEARCH_OBSERVE",
                    symbol="PLTR",
                    market="US",
                    timeframe="1d",
                    bar_date="2020-01-02",
                    valid_until_date="2020-01-03",
                    action="ENTRY",
                    reference_price=100.0,
                    reason_zh="S3-C2 过期测试",
                    opportunity_status="ACTIVE",
                ),
                EngineFormalSignal(
                    signal_uid="sig_s3c2_future",
                    dedupe_key="s3c2-future",
                    deployment_id=1,
                    version_id=1,
                    version_tag="v1-test",
                    strategy_name_zh="S3-C2 测试策略",
                    symbol_name="长江电力",
                    classification="RESEARCH_OBSERVE",
                    symbol="600900.SH",
                    market="CN",
                    timeframe="1d",
                    bar_date="2099-01-02",
                    valid_until_date="2099-01-03",
                    action="ENTRY",
                    reference_price=100.0,
                    reason_zh="S3-C2 过期测试",
                    opportunity_status="ACTIVE",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    result = run_daily_signal_expiry(record_run=True)
    assert result["scanned"] == 2
    assert result["expired"] == 1
    assert result["remaining_active"] == 1
    assert result["by_market"] == {"US": 1}
    assert result["coverage_pct"] == 50.0

    db = SessionLocal()
    try:
        stale = db.query(EngineFormalSignal).filter_by(signal_uid="sig_s3c2_stale").one()
        future = db.query(EngineFormalSignal).filter_by(signal_uid="sig_s3c2_future").one()
        assert stale.opportunity_status == "EXPIRED"
        assert "expiry_sweep" in (stale.detail_json or "")
        assert future.opportunity_status == "ACTIVE"
        from models.monitor import BackgroundJobRun

        job = db.query(BackgroundJobRun).filter_by(job_name="signal_expiry").order_by(BackgroundJobRun.id.desc()).first()
        assert job is not None and int(job.events_created or 0) == 1
    finally:
        db.close()


def test_tradingview_raw_payload_bar_time_and_order_ref(closure_env):
    from services import tv_webhook as tv

    tv.ensure_tv_webhook_tables()
    bounded, digest = tv._bounded_raw_payload(
        {"symbol": "NASDAQ:NVDA", "webhook_secret": "super-secret", "note": "x" * 9000}
    )
    assert "super-secret" not in bounded
    assert len(bounded) <= 8000
    assert len(digest) == 64

    now = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
    with pytest.raises(tv.WebhookPayloadError, match="BAR_TIME_SKEW"):
        tv._validate_bar_time(int((now.timestamp() + 600) * 1000), interval="1d", now_utc=now, is_admin_simulation=False)
    with pytest.raises(tv.WebhookPayloadError, match="BAR_TIME_SKEW"):
        tv._validate_bar_time(int((now.timestamp() - 2 * 86400) * 1000), interval="1d", now_utc=now, is_admin_simulation=False)
    iso, skew = tv._validate_bar_time(
        int((now.timestamp() - 3600) * 1000), interval="1d", now_utc=now, is_admin_simulation=False
    )
    assert iso is not None and abs(float(skew) - 3600.0) < 1.0
    # Admin simulation keeps the old fixed-bar replay usable.
    iso_old, skew_old = tv._validate_bar_time(
        int((now.timestamp() - 30 * 86400) * 1000), interval="1d", now_utc=now, is_admin_simulation=True
    )
    assert iso_old is not None and float(skew_old) > 0

    from database import SessionLocal
    from models.trading import ExecutionOrder

    db = SessionLocal()
    try:
        order = ExecutionOrder(
            id=1,
            client_order_id="QP-S3C2-TV-1",
            account_id=1,
            broker="okx",
            environment="PAPER",
            symbol="NVDA",
            market="us_equity",
            side="BUY",
            quantity=1.0,
            reference_price=100.0,
            status="PENDING_CONFIRM",
        )
        db.add(order)
        db.commit()
    finally:
        db.close()
    assert tv._validate_execution_order_ref(1) == (1, "LINKED")
    assert tv._validate_execution_order_ref(999) == (None, "ORDER_NOT_FOUND")


def test_tradingview_reconcile_clears_dangling_order_ref(closure_env):
    from database import SessionLocal
    from services import tv_webhook as tv
    from services.tv_webhook import TradingViewWebhookEvent

    tv.ensure_tv_webhook_tables()
    db = SessionLocal()
    try:
        db.add(
            TradingViewWebhookEvent(
                dedupe_key="tv:s3c2:dangling",
                raw_symbol="NASDAQ:NVDA",
                canonical_symbol="NVDA",
                market="US",
                interval="1d",
                signal_type="PINE_ENTRY_BREAKOUT",
                direction="LONG",
                trigger_price=100.0,
                verdict="GO_SMALLER",
                status="PENDING_CONFIRM",
                execution_order_id=999,
                execution_order_ref_status="LINKED",
            )
        )
        db.commit()
    finally:
        db.close()

    result = tv.reconcile_webhook_order_refs(apply=True)
    assert result["scanned"] == 1
    assert result["cleared_dangling"] == 1

    db = SessionLocal()
    try:
        row = db.query(TradingViewWebhookEvent).filter_by(dedupe_key="tv:s3c2:dangling").one()
        assert row.execution_order_id is None
        assert row.execution_order_ref_status == "ORDER_NOT_FOUND"
    finally:
        db.close()


def test_resend_receipt_advances_daily_report_deliveries(closure_env):
    from database import SessionLocal
    from models.signal import DailyReportDelivery
    from sentinel.receipts import apply_resend_receipt

    db = SessionLocal()
    try:
        db.add(
            DailyReportDelivery(
                report_date="2026-12-11",
                kind="SCHEDULED",
                channel="email",
                provider="resend",
                provider_message_id="msg_s3c2_1",
                status="SENT",
                attempts=1,
            )
        )
        db.commit()
    finally:
        db.close()

    db = SessionLocal()
    try:
        accepted = apply_resend_receipt(db, provider_message_id="msg_s3c2_1", mapped_status="PROVIDER_ACCEPTED", event_type="email.sent")
        assert accepted["updated_rows"] == 0 and accepted["skipped_regression"] == 1
        delivered = apply_resend_receipt(db, provider_message_id="msg_s3c2_1", mapped_status="DELIVERED", event_type="email.delivered")
        assert delivered["updated_rows"] == 1
        db.commit()
        row = db.query(DailyReportDelivery).filter_by(provider_message_id="msg_s3c2_1").one()
        assert row.status == "DELIVERED"
        # Out-of-order delayed/sent must not regress a delivered row.
        delayed = apply_resend_receipt(db, provider_message_id="msg_s3c2_1", mapped_status="PROVIDER_ACCEPTED", event_type="email.sent")
        assert delayed["skipped_regression"] == 1
        bounced = apply_resend_receipt(db, provider_message_id="msg_s3c2_1", mapped_status="BOUNCED", event_type="email.bounced")
        assert bounced["updated_rows"] == 1
        db.commit()
        db.refresh(row)
        assert row.status == "FAILED"
        assert "RESEND_BOUNCED" in (row.error_detail or "")
    finally:
        db.close()


def test_resend_webhook_route_advances_daily_report_delivery(closure_env, monkeypatch):
    import base64
    import hashlib
    import hmac
    import json
    import time

    from fastapi.testclient import TestClient

    from config import settings
    from main import app
    from models.signal import DailyReportDelivery

    signing_secret = "whsec_" + base64.b64encode(b"s3c2-daily-report-key").decode()
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", signing_secret)
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_TOLERANCE_SECONDS", 300)

    db = database.SessionLocal()
    try:
        db.add(
            DailyReportDelivery(
                report_date="2026-12-11",
                kind="SCHEDULED",
                channel="email",
                provider="resend",
                provider_message_id="re_s3c2_route",
                status="SENT",
                attempts=1,
            )
        )
        db.commit()
    finally:
        db.close()

    payload = {"type": "email.delivered", "data": {"email_id": "re_s3c2_route"}}
    body = json.dumps(payload).encode()
    msg_id = "msg_s3c2_route_1"
    ts = str(int(time.time()))
    key = base64.b64decode(signing_secret.split("_", 1)[1])
    signed = b".".join([msg_id.encode(), ts.encode(), body])
    sig = "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()

    client = TestClient(app)
    resp = client.post(
        "/api/webhooks/resend",
        content=body,
        headers={
            "svix-id": msg_id,
            "svix-timestamp": ts,
            "svix-signature": sig,
            "content-type": "application/json",
        },
    )
    assert resp.status_code == 200, resp.text

    db = database.SessionLocal()
    try:
        row = db.query(DailyReportDelivery).filter_by(provider_message_id="re_s3c2_route").one()
        assert row.status == "DELIVERED"
    finally:
        db.close()


def test_cron_tick_signal_expiry_mode_runs_and_records(closure_env, monkeypatch):
    from fastapi.testclient import TestClient

    from config import settings
    from main import app
    from models.monitor import BackgroundJobRun

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")

    client = TestClient(app)
    resp = client.post(
        "/api/internal/cron/tick",
        json={"mode": "signal_expiry", "scheduled_time": "2026-12-11T23:00"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True and body["status"] == "SUCCESS"
    assert body["mode"] == "signal_expiry"
    assert body["summary"]["stages"][0]["stage"] == "signal_expiry"

    db = database.SessionLocal()
    try:
        row = (
            db.query(BackgroundJobRun)
            .filter_by(job_name="cloud_cron_signal_expiry")
            .order_by(BackgroundJobRun.id.desc())
            .first()
        )
        assert row is not None and row.status == "SUCCESS"
        assert "signal_expiry" in (row.summary_json or "")
    finally:
        db.close()


def test_cron_tick_signal_expiry_is_idempotent_per_slot(closure_env, monkeypatch):
    """同一 slot 重复触发必须去重：不重跑、不新增行；换 slot 才允许再跑。"""
    import hashlib

    from fastapi.testclient import TestClient

    from config import settings
    from main import app
    from models.monitor import BackgroundJobRun

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")

    def _key(slot: str) -> str:
        return hashlib.sha256(f"cloud_cron:signal_expiry:{slot}".encode("utf-8")).hexdigest()[:48]

    client = TestClient(app)
    slot_a = "2026-12-11T23:30"
    slot_b = "2026-12-11T23:45"

    first = client.post("/api/internal/cron/tick", json={"mode": "signal_expiry", "scheduled_time": slot_a})
    assert first.status_code == 200, first.text
    b1 = first.json()
    assert b1["ok"] is True and b1["status"] == "SUCCESS"
    assert b1["deduplicated"] is False
    assert b1["business_key"] == _key(slot_a)

    second = client.post("/api/internal/cron/tick", json={"mode": "signal_expiry", "scheduled_time": slot_a})
    assert second.status_code == 200, second.text
    b2 = second.json()
    assert b2["deduplicated"] is True, b2
    assert b2["job_run_id"] == b1["job_run_id"]
    assert b2["business_key"] == b1["business_key"]

    db = database.SessionLocal()
    try:
        rows = db.query(BackgroundJobRun).filter_by(business_key=_key(slot_a)).all()
        assert len(rows) == 1, [r.id for r in rows]
        assert rows[0].status == "SUCCESS"
    finally:
        db.close()

    # 换 slot 是新的一次调度，不能被上一条 business_key 挡掉。
    third = client.post("/api/internal/cron/tick", json={"mode": "signal_expiry", "scheduled_time": slot_b})
    assert third.status_code == 200, third.text
    b3 = third.json()
    assert b3["deduplicated"] is False
    assert b3["business_key"] == _key(slot_b) and b3["business_key"] != b1["business_key"]


def test_signal_expiry_workflow_authenticates_in_cloud_and_accepts_replay(closure_env, monkeypatch):
    """退役 1.x 云端 GHA 定时工作流，同时验证后端 `/api/internal/cron/tick` 云端鉴权与同槽位幂等重放。"""
    from pathlib import Path

    from fastapi.testclient import TestClient

    from config import settings
    from main import app

    retired_workflow = Path(__file__).resolve().parents[2] / ".github/workflows/cron-daily-pipeline.yml"
    assert not retired_workflow.exists(), "Retired 1.x cloud cron workflow must remain physically absent in 2.0"

    monkeypatch.setenv("RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-expiry-service")
    client = TestClient(app)

    payload = {"mode": "signal_expiry", "scheduled_time": "2026-12-11T23:30"}
    # Missing secret -> 401 fail-closed
    assert client.post("/api/internal/cron/tick", json=payload).status_code == 401
    # Service secret without admin role -> 403 least-privilege rejection
    assert (
        client.post(
            "/api/internal/cron/tick",
            json=payload,
            headers={"X-QuantPilot-Service-Secret": "test-expiry-service"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/internal/cron/tick",
            json=payload,
            headers={
                "X-QuantPilot-Service-Secret": "test-expiry-service",
                "X-QuantPilot-User-Role": "public",
            },
        ).status_code
        == 403
    )

    admin_headers = {
        "X-QuantPilot-Service-Secret": "test-expiry-service",
        "X-QuantPilot-User-Role": "admin",
    }
    first = client.post("/api/internal/cron/tick", json=payload, headers=admin_headers)
    assert first.status_code == 200, f"检查过期任务的服务凭据和管理员身份：{first.text}"
    replay = client.post("/api/internal/cron/tick", json=payload, headers=admin_headers)
    assert replay.status_code == 200, replay.text

    r1, r2 = first.json(), replay.json()
    assert r1["ok"] is True and r1["mode"] == "signal_expiry"
    assert r1["summary"]["stages"][0]["stage"] == "signal_expiry"
    assert [r1["deduplicated"], r2["deduplicated"]] == [False, True]
    assert r1["job_run_id"] == r2["job_run_id"]


def test_signal_expiry_registered_in_worker_and_github_actions():
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    wf_dir = repo / ".github" / "workflows"
    assert not (wf_dir / "cron-daily-pipeline.yml").exists(), (
        "Retired 1.x `.github/workflows/cron-daily-pipeline.yml` must remain absent in 2.0"
    )
    assert not (wf_dir / "quant_worker.yml").exists(), (
        "Retired 1.x `.github/workflows/quant_worker.yml` must remain absent in 2.0"
    )
    assert sorted(p.name for p in wf_dir.glob("*.yml")) == ["ci.yml", "desktop_packaging.yml"]

    worker_src = (repo / "backend" / "worker.py").read_text(encoding="utf-8")
    assert "run_daily_signal_expiry" in worker_src
    assert "start_scheduler()" in worker_src

    expiry_job_src = (repo / "backend" / "jobs" / "signal_expiry.py").read_text(encoding="utf-8")
    assert "def run_daily_signal_expiry(" in expiry_job_src
    assert '"signal_expiry"' in expiry_job_src

    scheduler_src = (repo / "backend" / "data_gateway" / "scheduler.py").read_text(encoding="utf-8")
    assert "def start_scheduler(" in scheduler_src
    assert "reconcile_open_orders(expire_pending=True)" in scheduler_src
    assert "backfill_open_signals()" in scheduler_src

    cron_api_src = (repo / "backend" / "api" / "settings_connections.py").read_text(encoding="utf-8")
    assert 'if mode == "signal_expiry":' in cron_api_src
    assert "business_key" in cron_api_src
    assert '"stage": "signal_expiry"' in cron_api_src


def test_tv_legacy_events_are_marked_not_collected(closure_env):
    from database import SessionLocal
    from services import tv_webhook as tv
    from services.tv_webhook import TradingViewWebhookEvent

    tv.ensure_tv_webhook_tables()
    db = SessionLocal()
    try:
        db.add_all(
            [
                TradingViewWebhookEvent(
                    dedupe_key="tv:legacy:no-raw",
                    raw_symbol="NASDAQ:NVDA",
                    canonical_symbol="NVDA",
                    market="US",
                    interval="1d",
                    signal_type="PINE_ENTRY_BREAKOUT",
                    direction="LONG",
                    trigger_price=100.0,
                    verdict="NO_GO",
                    status="RESEARCH_ONLY",
                ),
                TradingViewWebhookEvent(
                    dedupe_key="tv:new:raw-collected",
                    raw_symbol="NASDAQ:MSFT",
                    canonical_symbol="MSFT",
                    market="US",
                    interval="1d",
                    signal_type="PINE_ENTRY_BREAKOUT",
                    direction="LONG",
                    trigger_price=200.0,
                    verdict="GO_SMALLER",
                    status="PENDING_CONFIRM",
                    raw_payload_json='{"symbol":"MSFT"}',
                    raw_payload_sha256="a" * 64,
                    bar_time_utc="2026-12-11T14:30:00+00:00",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    out = tv.list_webhook_events(limit=10)
    by_key = {item["dedupe_key"]: item for item in out["items"]}
    assert by_key["tv:legacy:no-raw"]["raw_capture_status"] == "NOT_COLLECTED_LEGACY"
    assert "未采集" in by_key["tv:legacy:no-raw"]["raw_capture_note_zh"]
    assert by_key["tv:new:raw-collected"]["raw_capture_status"] == "COLLECTED"
    assert out["summary"]["raw_capture_status_counts"] == {
        "COLLECTED": 1,
        "NOT_COLLECTED_LEGACY": 1,
    }


def test_deployment_risk_gate_a_share_board_lot_rejected(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        result = _gate(db, dep, gate, symbol="600900.SH", quantity=10.0, price=30.0)
        assert result["allowed"] is False
        assert "100 股整数手" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_a_share_t_plus_one_sell_rejected(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        result = _gate(
            db,
            dep,
            gate,
            symbol="600900.SH",
            side="SELL",
            quantity=100.0,
            price=30.0,
            existing_qty=100.0,
            existing_value=3000.0,
            same_day_bought_qty=100.0,
        )
        assert result["allowed"] is False
        assert "T+1" in result["reason"]
    finally:
        db.close()


def test_deployment_risk_gate_crypto_min_notional_rejected(closure_env):
    db, dep, gate = _seed_policy_and_deployment()
    try:
        result = _gate(db, dep, gate, symbol="BTC-USDT", quantity=0.001, price=1000.0)
        assert result["allowed"] is False
        assert "MIN_NOTIONAL" in result["reason"]
    finally:
        db.close()


def test_snapshot_enrichment_drops_single_unfinished_tail_bar():
    from datetime import datetime, timedelta, timezone

    from data_gateway.gateway import MarketDataGateway

    now = datetime(2026, 6, 1, 19, 45, tzinfo=timezone.utc)
    bars = []
    for i in range(30):
        day = (datetime(2026, 4, 1) + timedelta(days=i)).strftime("%Y-%m-%d")
        closed = day != "2026-04-30"
        end = now + timedelta(hours=1) if not closed else now - timedelta(days=1)
        bars.append(
            {
                "date": day,
                "open": 100.0,
                "high": 102.0,
                "low": 99.0,
                "close": 101.0,
                "volume": 1_000_000,
                "closed": True,
                "bar_end_utc": end.isoformat(),
                "fetched_at_utc": now.isoformat(),
            }
        )
    snap = {"bars": bars, "interval": "1d", "fetched_at_utc": now.isoformat(), "available": True}
    out = MarketDataGateway._enrich_snapshot_contract(snap, "NVDA", "1d")
    assert out["partial_last_bar_dropped"] is True
    assert out["partial_last_bar_trimmed"] is True
    assert len(out["bars"]) == len(bars) - 1
    assert str(out["admission"].get("status")) != "QUARANTINED"
    assert out["row_count"] == len(out["bars"])
    assert out["bar_count"] == len(out["bars"])
    assert out["bar_end_utc"] == out["bars"][-1]["bar_end_utc"]
    assert out["data_as_of"] == (out["bars"][-1].get("available_at_utc") or out["bars"][-1]["bar_end_utc"])
    trimmed_len = len(out["bars"])
    again = MarketDataGateway._enrich_snapshot_contract(out, "NVDA", "1d")
    assert len(again["bars"]) == trimmed_len
    assert again["row_count"] == trimmed_len


def test_deployment_same_day_buy_only_locks_today_portion(closure_env):
    from database import SessionLocal
    from engine.deployments.deployment_runner import _same_day_bought_qty
    from models.engine_models import EngineVirtualOrder

    db, dep, gate = _seed_policy_and_deployment()
    try:
        db.add_all(
            [
                EngineVirtualOrder(
                    order_uid="t1_old_buy", deployment_id=1, symbol="600900.SH", market="CN", side="BUY",
                    signal_bar_date="2026-12-09", filled_bar_date="2026-12-09", filled_qty=100.0,
                    fill_price=30.0, notional=3000.0, fee=0.0, status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="t1_today_buy", deployment_id=1, symbol="600900.SH", market="CN", side="BUY",
                    signal_bar_date="2026-12-11", filled_bar_date="2026-12-11", filled_qty=100.0,
                    fill_price=30.0, notional=3000.0, fee=0.0, status="FILLED",
                ),
            ]
        )
        db.commit()
        same_day = _same_day_bought_qty(db, 1, "600900.SH", "2026-12-11")
        assert same_day == 100.0

        # old 100 + today 100 -> selling 100 old shares is allowed (sellable = 200-100)
        allowed = _gate(
            db, dep, gate, symbol="600900.SH", side="SELL", quantity=100.0, price=30.0,
            existing_qty=200.0, existing_value=6000.0, same_day_bought_qty=same_day,
        )
        assert allowed["allowed"] is True

        # only today's 100 held -> selling any of it is blocked by T+1
        blocked = _gate(
            db, dep, gate, symbol="600900.SH", side="SELL", quantity=100.0, price=30.0,
            existing_qty=100.0, existing_value=3000.0, same_day_bought_qty=100.0,
        )
        assert blocked["allowed"] is False and "T+1" in blocked["reason"]
    finally:
        db.close()
