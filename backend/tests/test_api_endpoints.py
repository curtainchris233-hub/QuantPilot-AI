from contextlib import contextmanager
from datetime import datetime, timezone
import json

from fastapi import Request
from fastapi.testclient import TestClient
from main import app
import pytest

client = TestClient(app)

EXPECTED_SUBSYSTEM_KEYS = {
    "auth",
    "local_engine",
    "data_feeds",
    "cloud_api",
    "background_scan",
    "daily_report_scheduler",
    "notification_channels",
    "broker_execution",
    "database",
}


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "QuantPilot AI"

def test_settings_health():
    response = client.get("/api/settings/health")
    assert response.status_code == 200
    data = response.json()
    assert data["database_connected"] is True

def test_adapters_status():
    response = client.get("/api/settings/adapters")
    assert response.status_code == 200
    data = response.json()
    # The endpoint reports a snapshot: {"checked_at": ..., "adapters": {...}}
    assert "checked_at" in data
    adapters = data["adapters"]
    assert "vibe_research" in adapters
    for name, info in adapters.items():
        assert info["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}

def test_backtest_strategies_list():
    response = client.get("/api/backtest/strategies")
    assert response.status_code == 200
    strats = response.json()
    assert len(strats) >= 3


def test_settings_health_honest_cache_fields():
    response = client.get("/api/settings/health")
    assert response.status_code == 200
    data = response.json()
    assert "redis_configured" in data
    assert "redis_connected" in data
    assert "进程内缓存" in data["cache_type"]


def test_settings_config_persistence_and_validation():
    from runtime_config import reset_runtime_config

    reset_runtime_config()
    try:
        get_res = client.get("/api/settings/config")
        assert get_res.status_code == 200
        body = get_res.json()
        assert body["persisted"] is True
        assert body["config"]["scoring_weights"]["investment_weight"] == 0.50

        upd = client.post(
            "/api/settings/config",
            json={
                "scoring_weights": {"investment_weight": 0.65, "timing_weight": 0.35, "risk_penalty": 0.30},
                "decision_thresholds": {"l2_min_investment": 78.0},
            },
        )
        assert upd.status_code == 200
        upd_body = upd.json()
        assert upd_body["status"] == "UPDATED"
        assert upd_body["persisted"] is True
        assert upd_body["config"]["scoring_weights"]["investment_weight"] == 0.65
        assert upd_body["config"]["decision_thresholds"]["l2_min_investment"] == 78.0

        # Read back from database to verify persistence
        get_after = client.get("/api/settings/config")
        assert get_after.status_code == 200
        assert get_after.json()["config"]["scoring_weights"]["investment_weight"] == 0.65
        assert get_after.json()["config"]["decision_thresholds"]["l2_min_investment"] == 78.0

        # Unknown keys only -> NO_CHANGE with rejected_keys
        no_chg = client.post("/api/settings/config", json={"scoring_weights": {"unknown_key": 1}})
        assert no_chg.status_code == 200
        assert no_chg.json()["status"] == "NO_CHANGE"
        assert no_chg.json()["rejected_keys"]["scoring_weights"] == ["unknown_key"]

        # Out-of-range value -> 400
        bad = client.post("/api/settings/config", json={"scoring_weights": {"risk_penalty": 1.5}})
        assert bad.status_code == 400
        assert bad.json()["detail"]["code"] == "OUT_OF_RANGE"
    finally:
        reset_runtime_config()


# ======================================================================
# Milestone M2 API & Account Init Tests (F3, F5, F6, F7, F8, H3/H8/H10)
# ======================================================================


class _StubRedis:
    def __init__(self, fail_ping: bool = False) -> None:
        self.fail_ping = fail_ping
        self.store: dict[str, str] = {}

    def ping(self) -> bool:
        if self.fail_ping:
            raise ConnectionError("redis down")
        return True

    def get(self, key: str):
        return self.store.get(key)

    def setex(self, key: str, ttl: int, val: str) -> bool:
        self.store[key] = val
        return True

    def scan_iter(self, match: str = "*"):
        return iter(())

    def delete(self, *keys: str) -> int:
        return 0


def _expected_overall_health(data):
    """QP-010: the top-level status must not hide stale/degraded subsystems."""
    subsystems = data.get("subsystems_v2") or {}
    assert set(subsystems) == EXPECTED_SUBSYSTEM_KEYS
    degraded_states = {
        "degraded",
        "stale",
        "offline",
        "unhealthy",
        "failed",
        "error",
        "unavailable",
    }
    return (
        "DEGRADED"
        if any(
            not isinstance(row, dict)
            or row.get("blocks_operations") is True
            or str(row.get("status") or "").lower() in degraded_states
            for row in subsystems.values()
        )
        else "HEALTHY"
    )


@contextmanager
def _health_access_override(*, is_private: bool):
    from main import app as fastapi_app
    from security.service_auth import require_gateway_access

    def _override_health_access(request: Request):
        request.state.viewer_role = "admin" if is_private else "public"
        request.state.access_tier = "ADMIN" if is_private else "PUBLIC_READ_ONLY"
        request.state.runtime_mode = "cloud" if not is_private else "development"
        request.state.can_access_private_data = is_private
        request.state.is_cron = False

    missing = object()
    previous = fastapi_app.dependency_overrides.get(require_gateway_access, missing)
    fastapi_app.dependency_overrides[require_gateway_access] = _override_health_access
    try:
        yield
    finally:
        if previous is missing:
            fastapi_app.dependency_overrides.pop(require_gateway_access, None)
        else:
            fastapi_app.dependency_overrides[require_gateway_access] = previous


def test_anonymous_health_without_snapshot_never_runs_live_probes(monkeypatch):
    import api.settings as settings_api
    import database
    from data_gateway.gateway import gateway

    settings_api._reset_health_snapshot_cache()

    def _forbidden_probe(*_args, **_kwargs):
        raise AssertionError("anonymous health must not perform a live probe")

    monkeypatch.setattr(settings_api, "_probe_redis", _forbidden_probe)
    monkeypatch.setattr(database.engine, "connect", _forbidden_probe)
    monkeypatch.setattr(database, "SessionLocal", _forbidden_probe)
    monkeypatch.setattr(gateway.resilience, "snapshot", _forbidden_probe)

    with _health_access_override(is_private=False):
        resp = client.get("/api/settings/health")

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "HEALTHY" not in resp.text
    assert data["status"] == "UNKNOWN"
    assert data["probe_mode"] == "unavailable"
    assert data["verification_state"] == "UNVERIFIED"
    assert data["health_source"] == "none"
    assert data["database_connected"] is None
    assert data["database_error"] is None
    assert data["redis_error"] == "UNVERIFIED"
    assert data["probe_latency_ms"] == 0.0
    assert data["auth_context"]["viewer_role"] == "public"
    subsystems = data["subsystems_v2"]
    assert set(subsystems) == EXPECTED_SUBSYSTEM_KEYS
    assert subsystems["auth"]["status"] == "restricted"
    assert all(
        item["status"] == "unknown" and item["error"] == "UNVERIFIED"
        for key, item in subsystems.items()
        if key != "auth"
    )


def test_admin_health_runs_live_probes_and_public_reads_only_redacted_cache(monkeypatch):
    import api.settings as settings_api
    import database

    settings_api._reset_health_snapshot_cache()
    calls = {"redis": 0, "database": 0}
    original_redis_probe = settings_api._probe_redis
    original_connect = database.engine.connect

    def _counted_redis_probe():
        calls["redis"] += 1
        return original_redis_probe()

    def _counted_engine_connect(*args, **kwargs):
        calls["database"] += 1
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(settings_api, "_probe_redis", _counted_redis_probe)
    monkeypatch.setattr(database.engine, "connect", _counted_engine_connect)

    try:
        with _health_access_override(is_private=True):
            admin_resp = client.get("/api/settings/health")

        assert admin_resp.status_code == 200, admin_resp.text
        admin_health = admin_resp.json()
        assert calls["redis"] >= 1
        assert calls["database"] >= 1
        assert admin_health["probe_mode"] == "live"
        assert admin_health["verification_state"] == "VERIFIED"
        assert admin_health["health_source"] == "live_probe"

        def _forbidden_probe(*_args, **_kwargs):
            raise AssertionError("public health must read the cached observation only")

        monkeypatch.setattr(settings_api, "_probe_redis", _forbidden_probe)
        monkeypatch.setattr(database.engine, "connect", _forbidden_probe)
        monkeypatch.setattr(database, "SessionLocal", _forbidden_probe)

        with _health_access_override(is_private=False):
            public_resp = client.get("/api/settings/health")

        assert public_resp.status_code == 200, public_resp.text
        public_health = public_resp.json()
        assert public_health["probe_mode"] == "cached"
        assert public_health["verification_state"] == "CACHED"
        assert public_health["health_source"] == "last_authenticated_probe"
        assert public_health["snapshot_age_seconds"] >= 0.0
        assert public_health["auth_context"]["viewer_role"] == "public"
        assert public_health["subsystems_v2"]["auth"]["status"] == "restricted"
        assert public_health["database_url_masked"] == admin_health["persistence_backend"]
        assert "providers" not in public_health["resilience"]
    finally:
        settings_api._reset_health_snapshot_cache()


def test_cached_public_health_redacts_private_fields_and_marks_expired_snapshots_stale():
    import api.settings as settings_api

    public_projection = settings_api._build_public_health_projection(
        {
            "runtime_mode": "cloud",
            "checked_at": "2026-12-05T00:00:00+00:00",
            "persistence_backend": "postgresql",
            "database_url_masked": (
                "postgresql://admin:unit-test@private-db.internal:5432/quantpilot"
            ),
            "resilience": {
                "providers": {
                    "private-provider": {"in_cooldown": True},
                }
            },
            "subsystems": {
                "auth_role": {
                    "status": "ADMIN",
                    "viewer_role": "admin",
                }
            },
            "subsystems_v2": {
                "auth": {
                    "status": "healthy",
                    "details": {"viewer_role": "admin"},
                },
                "broker_execution": {
                    "details": {"capabilities": {"can_execute_live": True}},
                },
                "background_scan": {
                    "details": {"lease_owner": "private-worker-id"},
                },
            },
        }
    )

    assert public_projection["database_url_masked"] == "postgresql"
    assert public_projection["resilience"] == {
        "provider_count": 1,
        "cooldown_count": 1,
    }
    assert public_projection["auth_context"]["viewer_role"] == "public"
    assert public_projection["subsystems"]["auth_role"]["viewer_role"] == "public"
    assert public_projection["subsystems_v2"]["auth"]["status"] == "restricted"
    assert public_projection["subsystems_v2"]["broker_execution"]["details"]["capabilities"][
        "can_execute_live"
    ] is False
    assert "lease_owner" not in public_projection["subsystems_v2"]["background_scan"]["details"]

    stale = settings_api._apply_cached_health_freshness({"status": "HEALTHY"}, 180.01)
    assert stale["status"] == "STALE"
    assert stale["verification_state"] == "STALE"
    degraded = settings_api._apply_cached_health_freshness({"status": "DEGRADED"}, 180.01)
    assert degraded["status"] == "DEGRADED"


def test_public_health_projection_recursively_redacts_raw_diagnostics():
    import api.settings as settings_api

    dsn = "postgresql://qpuser:pass@db.internal:5432/quantpilot"
    redis_dsn = "redis://default:better-auth.session_token=test-session@cache.internal:6379/0"
    sql = "SELECT * FROM private_ledger WHERE owner='private-owner'"
    file_path = "/opt/private/quantpilot.db"
    raw_error = (
        "psycopg.OperationalError: password authentication failed at "
        f"{dsn}"
    )
    snapshot = {
        "runtime_mode": "cloud",
        "checked_at": "2026-12-05T00:00:00+00:00",
        "persistence_backend": "postgresql",
        "database_error": raw_error,
        "redis_error": f"TimeoutError: {redis_dsn}",
        "cache_type": f"Redis unavailable at {redis_dsn}",
        "resilience": {
            "providers": {
                "private-provider": {
                    "last_error": raw_error,
                    "dsn": dsn,
                }
            }
        },
        "subsystems_v2": {
            "database": {
                "status": "offline",
                "error": raw_error,
                "details": {
                    "dsn": dsn,
                    "sql": sql,
                    "db_path": file_path,
                    "token": "sk_live_contract_test",
                    "accessToken": "sk_live_contract_test",
                    "api_key": "sk_live_private_token",
                    "apiKey": "sk_live_private_token",
                    "access-key": "sk_live_private_token",
                    "password": "sk_live_private_token",
                    "databaseUrl": dsn,
                    "lastError": raw_error,
                    "note": "access_token=sk_live_contract_test",
                },
            },
            "background_scan": {
                "status": "degraded",
                "error": f"worker failed at {file_path}",
            },
            "daily_report_scheduler": {
                "status": "degraded",
                "error": f"report SQL failed: {sql}",
            },
            "notification_channels": {
                "status": "degraded",
                "error": "SMTP Authorization: Bearer private-token",
            },
            "data_feeds": {
                "status": "degraded",
                "error": f"upstream failed at {dsn}",
            },
        },
        "subsystems": {
            "market_data": {"status": "DEGRADED", "error": raw_error},
            "scheduler_worker": {"status": "DEGRADED", "error": raw_error},
            "email_push": {"status": "DEGRADED", "error": raw_error},
            "cache": {"status": "DEGRADED", "error": raw_error},
        },
        "legacy": {
            "database": {"error": raw_error, "sql": sql},
            "cache": {"error": redis_dsn, "path": file_path},
        },
        "cache": {
            "redis_error": f"failed at {redis_dsn}",
            "sql": sql,
            "path": file_path,
        },
        "cache_stats": {
            "error": f"cache file {file_path}",
            "token": "sk_live_private_token",
        },
    }

    public_projection = settings_api._build_public_health_projection(snapshot)
    serialized = json.dumps(public_projection, ensure_ascii=False)

    for canary in (
        dsn,
        redis_dsn,
        sql,
        file_path,
        raw_error,
        "private-token",
        "sk_live_private_token",
    ):
        assert canary not in serialized
    assert "access_token=" not in serialized
    assert public_projection["database_error"] == "DATABASE_UNAVAILABLE"
    assert public_projection["redis_error"] == "CACHE_UNAVAILABLE"
    assert public_projection["resilience"] == {
        "provider_count": 1,
        "cooldown_count": 0,
    }
    assert (
        public_projection["subsystems_v2"]["database"]["error"]
        == "DATABASE_UNAVAILABLE"
    )
    assert (
        public_projection["subsystems_v2"]["background_scan"]["error"]
        == "BACKGROUND_JOB_UNAVAILABLE"
    )
    assert (
        public_projection["subsystems_v2"]["daily_report_scheduler"]["error"]
        == "DAILY_REPORT_UNAVAILABLE"
    )
    assert (
        public_projection["subsystems_v2"]["notification_channels"]["error"]
        == "NOTIFICATION_DELIVERY_UNAVAILABLE"
    )
    assert (
        public_projection["subsystems_v2"]["data_feeds"]["error"]
        == "UPSTREAM_UNAVAILABLE"
    )
    assert public_projection["subsystems"]["market_data"]["error"] == "UPSTREAM_UNAVAILABLE"
    assert (
        public_projection["subsystems"]["scheduler_worker"]["error"]
        == "BACKGROUND_JOB_UNAVAILABLE"
    )
    assert (
        public_projection["subsystems"]["email_push"]["error"]
        == "NOTIFICATION_DELIVERY_UNAVAILABLE"
    )
    assert public_projection["subsystems"]["cache"]["error"] == "CACHE_UNAVAILABLE"
    assert public_projection["legacy"]["database"]["error"] == "DATABASE_UNAVAILABLE"
    assert public_projection["legacy"]["cache"]["error"] == "CACHE_UNAVAILABLE"
    assert public_projection["cache"]["redis_error"] == "CACHE_UNAVAILABLE"
    assert public_projection["cache_stats"]["error"] == "CACHE_UNAVAILABLE"
    database_details = public_projection["subsystems_v2"]["database"]["details"]
    for key in (
        "api_key",
        "apiKey",
        "access-key",
        "password",
    ):
        assert key not in database_details

    sensitive_key_tokens = {
        "authorization",
        "cookie",
        "credential",
        "dsn",
        "file",
        "filename",
        "path",
        "pwd",
        "secret",
        "sql",
        "token",
        "url",
    }

    def _all_keys(value):
        if isinstance(value, dict):
            for key, child in value.items():
                yield str(key)
                yield from _all_keys(child)
        elif isinstance(value, list):
            for child in value:
                yield from _all_keys(child)

    def _key_tokens(key):
        return {
            token
            for token in key.lower().replace("-", "_").split("_")
            if token
        }

    for section in (
        "subsystems_v2",
        "subsystems",
        "legacy",
        "resilience",
        "cache",
        "cache_stats",
    ):
        assert not any(
            set(_key_tokens(key)) & sensitive_key_tokens
            for key in _all_keys(public_projection[section])
        )


def _build_health_subsystems_with_delivery_rows(
    monkeypatch,
    *,
    job_status="OK",
    delivery_status=None,
    delivery_error=None,
    notification_status=None,
    notification_error=None,
):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import api.settings as settings_api
    import database
    import services.realtime_monitor as realtime_monitor
    import services.report_delivery as report_delivery
    from models.monitor import BackgroundJobRun, NotificationDelivery
    from models.signal import DailyReportDelivery

    engine = create_engine("sqlite://")
    for table in (
        BackgroundJobRun.__table__,
        DailyReportDelivery.__table__,
        NotificationDelivery.__table__,
    ):
        table.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(
        realtime_monitor,
        "ensure_durable_job_run_schema",
        lambda: None,
    )
    monkeypatch.setattr(
        report_delivery,
        "get_report_settings",
        lambda: {
            "enabled": True,
            "send_time": "08:00",
            "timezone": "Asia/Shanghai",
        },
    )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db = session_factory()
    try:
        db.add(
            BackgroundJobRun(
                job_name="daily_report",
                business_key="health-contract-test",
                status=job_status,
                stage="COMPLETED",
                heartbeat_at=now,
                started_at=now,
                finished_at=now,
                duration_ms=10.0,
                error_detail=(
                    "DAILY_REPORT_DELIVERY_FAILED"
                    if job_status == "DEGRADED"
                    else None
                ),
            )
        )
        if delivery_status is not None:
            db.add(
                DailyReportDelivery(
                    report_date="2026-12-05",
                    channel="email",
                    provider="resend",
                    status=delivery_status,
                    error_detail=delivery_error,
                    sent_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        if notification_status is not None:
            db.add(
                NotificationDelivery(
                    event_category="SYSTEM",
                    level="SYSTEM",
                    symbol="HEALTH",
                    title="health contract test",
                    dedupe_key="health-contract-notification",
                    channel="discord",
                    provider="discord",
                    status=notification_status,
                    error_detail=notification_error,
                    sent_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()
    finally:
        db.close()

    return settings_api._build_subsystems_v2(
        db_ok=True,
        db_error=None,
        persistence_backend="sqlite_local",
        redis_info={
            "cache_type": "进程内缓存（LRU）",
            "redis_configured": False,
            "redis_connected": None,
            "redis_error": None,
            "cache_stats": {"backend_mode": "memory_lru"},
        },
        is_private=True,
        auth_summary={
            "runtime_mode": "cloud",
            "gateway_auth_enabled": True,
            "local_auth_enabled": False,
            "viewer_role": "admin",
            "access_tier": "ADMIN",
            "capabilities": {},
        },
        legacy_subsystems={
            "email_push": {"configured_channels_count": 1},
        },
    )


@pytest.mark.parametrize(
    ("delivery_status", "delivery_error", "expected_code"),
    [
        ("FAILED", "provider rejected the message", "NOTIFICATION_DELIVERY_FAILED"),
        ("FAILED", "ReadTimeout while contacting provider", "NOTIFICATION_DELIVERY_TIMEOUT"),
    ],
)
def test_configured_notification_channel_degrades_after_failed_delivery(
    monkeypatch,
    delivery_status,
    delivery_error,
    expected_code,
):
    subsystems = _build_health_subsystems_with_delivery_rows(
        monkeypatch,
        job_status="OK",
        delivery_status=delivery_status,
        delivery_error=delivery_error,
    )

    notification = subsystems["notification_channels"]
    scheduler = subsystems["daily_report_scheduler"]
    assert notification["status"] == "degraded"
    assert notification["error"] == expected_code
    assert scheduler["status"] == "degraded"
    assert scheduler["error"] == expected_code
    assert scheduler["details"]["latest_job_status"] == "OK"


def test_configured_notification_channel_without_receipt_is_not_healthy(
    monkeypatch,
):
    subsystems = _build_health_subsystems_with_delivery_rows(
        monkeypatch,
        job_status="OK",
    )

    notification = subsystems["notification_channels"]
    assert notification["status"] == "ready"
    assert notification["status"] != "healthy"
    assert notification["data_freshness"] == "no_sample"


def test_provider_accepted_is_not_delivered_or_last_success(monkeypatch):
    subsystems = _build_health_subsystems_with_delivery_rows(
        monkeypatch,
        job_status="OK",
        delivery_status="PROVIDER_ACCEPTED",
    )

    notification = subsystems["notification_channels"]
    assert notification["status"] == "ready"
    assert notification["status"] != "healthy"
    assert notification["last_success_at"] is None
    assert notification["data_freshness"] == "no_sample"
    assert "尚未确认送达" in notification["label_zh"]


@pytest.mark.parametrize(
    ("notification_status", "notification_error", "expected_code"),
    [
        ("FAILED", "provider rejected the webhook", "NOTIFICATION_DELIVERY_FAILED"),
        ("FAILED", "ConnectTimeout contacting webhook", "NOTIFICATION_DELIVERY_TIMEOUT"),
    ],
)
def test_latest_notification_failure_degrades_notification_channel(
    monkeypatch,
    notification_status,
    notification_error,
    expected_code,
):
    subsystems = _build_health_subsystems_with_delivery_rows(
        monkeypatch,
        job_status="OK",
        notification_status=notification_status,
        notification_error=notification_error,
    )

    notification = subsystems["notification_channels"]
    assert notification["status"] == "degraded"
    assert notification["error"] == expected_code
    assert notification["details"]["latest_delivery_source"] == "notification"


def test_settings_health_redis_disabled_default(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", False)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is False
    assert data["redis_connected"] is None
    assert data["redis_error"] is None
    assert "进程内缓存" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"
    assert data["status"] == _expected_overall_health(data)


def test_settings_health_redis_enabled_unreachable_degrades(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(
        gateway,
        "cache",
        DualModeCache(use_redis=True, redis_client=_StubRedis(fail_ping=True)),
    )

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is False
    assert data["redis_error"] == "ConnectionError"
    assert "进程内缓存" in data["cache_type"]
    assert "降级" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"
    assert data["status"] == _expected_overall_health(data)


def test_settings_health_redis_enabled_connected_live(monkeypatch):
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(
        gateway,
        "cache",
        DualModeCache(use_redis=True, redis_client=_StubRedis(fail_ping=False)),
    )

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is True
    assert data["redis_error"] is None
    assert "Redis" in data["cache_type"]
    assert "LRU" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "redis"


def test_settings_health_redis_ping_ok_but_gateway_lru_honest(monkeypatch):
    import redis as redis_lib
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))
    monkeypatch.setattr(redis_lib, "from_url", lambda *a, **kw: _StubRedis(fail_ping=False))

    resp = client.get("/api/settings/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["redis_configured"] is True
    assert data["redis_connected"] is True
    assert "进程内缓存" in data["cache_type"]
    assert data["cache_stats"]["backend_mode"] == "memory_lru"


def test_market_invalid_symbol_returns_structured_400():
    for path in (
        "/api/market/quote/BAD$$SYM",
        "/api/market/quotes?symbols=NVDA,BAD$$SYM",
        "/api/market/quotes?symbols=",
        "/api/market/quotes?symbols=%20,%20",
        "/api/market/bars/BAD$$SYM",
        "/api/market/fundamentals/BAD$$SYM",
    ):
        resp = client.get(path)
        assert resp.status_code == 400, f"Expected 400 for {path}, got {resp.status_code}"
        detail = resp.json()["detail"]
        assert detail["code"] == "INVALID_SYMBOL"
        assert detail["message"]


def test_market_bars_bare_array_and_invalid_param_400_h3(monkeypatch):
    from data_gateway.gateway import gateway

    sample_bars = [
        {"date": "2026-11-20", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0, "volume": 1000.0},
        {"date": "2026-11-23", "open": 104.0, "high": 108.0, "low": 103.0, "close": 107.0, "volume": 1200.0},
    ]
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, period="1y", interval="1d", force_refresh=False: sample_bars,
    )
    resp = client.get("/api/market/bars/NVDA?period=3mo&interval=1d")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert body == sample_bars

    # Restore real validation on period/interval (5m is now supported in V2.0 Phase 1; use 7m for invalid check)
    monkeypatch.undo()
    bad_interval = client.get("/api/market/bars/NVDA?period=3mo&interval=7m")
    assert bad_interval.status_code == 400
    assert bad_interval.json()["detail"]["code"] == "INVALID_PARAMETER"

    bad_period = client.get("/api/market/bars/NVDA?period=99y&interval=1d")
    assert bad_period.status_code == 400
    assert bad_period.json()["detail"]["code"] == "INVALID_PARAMETER"


def test_market_quote_and_quotes_batch_unavailable_handling(monkeypatch):
    from data_gateway.gateway import gateway
    from data_gateway.quality import QualityStatus

    def _fake_quote(sym, force_refresh=False):
        if sym == "ZZNA":
            return {
                "symbol": "ZZNA",
                "canonical_symbol": "ZZNA",
                "name": "ZZNA",
                "price": 0.0,
                "change": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "error": "unavailable",
            }
        return {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": sym,
            "price": 150.0,
            "change": 1.5,
            "change_percent": 1.0,
            "quality_status": QualityStatus.REALTIME,
            "source": "yahoo_v8",
        }

    monkeypatch.setattr(gateway, "get_quote", _fake_quote)

    single_unavail = client.get("/api/market/quote/ZZNA")
    assert single_unavail.status_code == 404
    assert single_unavail.json()["detail"]["code"] == "QUOTE_UNAVAILABLE"

    batch = client.get("/api/market/quotes?symbols=NVDA,ZZNA")
    assert batch.status_code == 200
    items = batch.json()
    assert len(items) == 2
    assert items[0]["symbol"] == "NVDA"
    assert items[1]["quality_status"] == QualityStatus.UNAVAILABLE


def test_market_fundamentals_endpoint_200_and_404(monkeypatch):
    from data_gateway.gateway import FUNDAMENTAL_22_FIELDS, gateway
    from data_gateway.quality import QualityStatus

    valid_snap = {
        "symbol": "NVDA",
        "canonical_symbol": "NVDA",
        "name": "NVIDIA Corporation",
        "market": "us_equity",
        "currency": "USD",
        **{k: None for k in FUNDAMENTAL_22_FIELDS},
        "pe_ttm": 42.5,
        "roe": 0.85,
        "provenance": {
            "source": "yfinance",
            "quality_status": QualityStatus.DELAYED,
            "fetched_at": "2026-11-24T00:00:00+00:00",
            "fallback_chain_tried": ["yfinance"],
            "cache_hit": False,
        },
    }
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym, force_refresh=False: valid_snap)
    res_ok = client.get("/api/market/fundamentals/NVDA")
    assert res_ok.status_code == 200
    body = res_ok.json()
    assert body["pe_ttm"] == 42.5
    assert body["provenance"]["quality_status"] == QualityStatus.DELAYED

    unavail_snap = {
        "symbol": "ZZNA",
        "canonical_symbol": "ZZNA",
        **{k: None for k in FUNDAMENTAL_22_FIELDS},
        "provenance": {
            "source": "none",
            "quality_status": QualityStatus.UNAVAILABLE,
            "fetched_at": "2026-11-24T00:00:00+00:00",
            "fallback_chain_tried": ["yfinance", "tencent_rt"],
            "cache_hit": False,
        },
    }
    monkeypatch.setattr(gateway, "get_fundamentals", lambda sym, force_refresh=False: unavail_snap)
    res_404 = client.get("/api/market/fundamentals/ZZNA")
    assert res_404.status_code == 404
    assert res_404.json()["detail"]["code"] == "FUNDAMENTALS_UNAVAILABLE"


def test_market_status_returns_uppercase_health_records_h10():
    from data_gateway.gateway import gateway
    from database import SessionLocal
    from models.market import DataSourceHealth

    src_ok = "z_test_api_ok"
    src_bad = "z_test_api_bad"
    try:
        gateway._record_health(src_ok, 12.5, True)
        gateway._record_health(src_bad, 88.0, False, "timeout")

        resp = client.get("/api/market/status")
        assert resp.status_code == 200
        rows = {r["source"]: r for r in resp.json()}
        assert rows[src_ok]["status"] == "HEALTHY"
        assert rows[src_bad]["status"] == "DEGRADED"
        assert rows[src_bad]["error_count"] >= 1
    finally:
        db = SessionLocal()
        try:
            db.query(DataSourceHealth).filter(
                DataSourceHealth.source_name.in_([src_ok, src_bad])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_ensure_default_account_returns_account_and_signals_recovers_f8():
    from api.signals import _get_account
    from database import (
        Base,
        DEFAULT_STARTING_CASH,
        SessionLocal,
        engine,
        ensure_default_account,
    )
    from models.trade import SimulatedAccount

    Base.metadata.create_all(bind=engine, tables=[SimulatedAccount.__table__])
    db = SessionLocal()
    saved_rows = []
    try:
        existing = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).all()
        for row in existing:
            saved_rows.append(
                {
                    "base_currency": row.base_currency,
                    "starting_cash": row.starting_cash,
                    "cash": row.cash,
                }
            )
        db.query(SimulatedAccount).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()

    try:
        # 1) Direct 0-arg call on empty table creates & returns readable detached SimulatedAccount
        acc = ensure_default_account()
        assert acc is not None
        assert acc.id is not None
        assert acc.cash == DEFAULT_STARTING_CASH
        assert acc.starting_cash == DEFAULT_STARTING_CASH

        # 2) Clear again and verify api/signals.py:_get_account recovers on FIRST call (no HTTP 503!)
        db_clear = SessionLocal()
        try:
            db_clear.query(SimulatedAccount).delete(synchronize_session=False)
            db_clear.commit()
        finally:
            db_clear.close()

        db_sig = SessionLocal()
        try:
            bound_acc = _get_account(db_sig)
            assert bound_acc is not None
            assert bound_acc.cash == DEFAULT_STARTING_CASH
            # Verify mutations on bound_acc commit cleanly inside caller's transaction
            bound_acc.cash = 95000.0
            db_sig.commit()
        finally:
            db_sig.close()

        db_check = SessionLocal()
        try:
            reloaded = db_check.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
            assert reloaded is not None
            assert reloaded.cash == 95000.0
        finally:
            db_check.close()
    finally:
        db_restore = SessionLocal()
        try:
            db_restore.query(SimulatedAccount).delete(synchronize_session=False)
            for item in saved_rows:
                db_restore.add(SimulatedAccount(**item))
            db_restore.commit()
        finally:
            db_restore.close()


# ======================================================================
# Milestone M2 Iteration 2 Regression Tests (C1-BUG-1, C1-BUG-5, C2-BUG-1, State 4)
# ======================================================================


def test_market_quotes_rejects_control_chars_and_unicode_whitespace_c1_bug1(monkeypatch):
    from data_gateway.gateway import gateway
    from data_gateway.quality import QualityStatus

    for bad_path in (
        "/api/market/quotes?symbols=NVDA%0D%0A",
        "/api/market/quotes?symbols=NVDA,NVDA%0D%0A",
        "/api/market/quotes?symbols=%09NVDA",
        "/api/market/quotes?symbols=NVDA,%0D%0A",
        "/api/market/quotes?symbols=NVDA%E2%80%A8",
        "/api/market/quotes?symbols=NVDA%C2%A0",
        "/api/market/quotes?symbols=AAPL.US.US",
        "/api/market/quote/AAPL.US.US",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 400, f"Expected 400 for {bad_path}, got {resp.status_code}"
        detail = resp.json()["detail"]
        assert detail["code"] == "INVALID_SYMBOL"

    # Valid ASCII-space-padded batch still works cleanly.
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 120.0,
            "quality_status": QualityStatus.REALTIME,
            "source": "yahoo_v8",
        },
    )
    ok_resp = client.get("/api/market/quotes?symbols=%20NVDA%20,%20AAPL%20")
    assert ok_resp.status_code == 200
    assert [row["symbol"] for row in ok_resp.json()] == ["NVDA", "AAPL"]


def test_market_bars_rejects_empty_period_or_interval_c1_bug5():
    for bad_path in (
        "/api/market/bars/NVDA?period=&interval=1d",
        "/api/market/bars/NVDA?period=1y&interval=",
        "/api/market/bars/NVDA?period=%20&interval=1d",
        "/api/market/bars/NVDA?period=1y&interval=%20",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 400, f"Expected 400 for {bad_path}, got {resp.status_code}"
        assert resp.json()["detail"]["code"] == "INVALID_PARAMETER"


def test_settings_health_state4_closes_ephemeral_redis_client(monkeypatch):
    import redis as redis_lib
    from config import settings
    from data_gateway.cache import DualModeCache
    from data_gateway.gateway import gateway

    class _ClosableStubRedis(_StubRedis):
        def __init__(self, fail_ping: bool = False) -> None:
            super().__init__(fail_ping=fail_ping)
            self.closed = False

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(settings, "USE_REDIS", True)
    monkeypatch.setattr(gateway, "cache", DualModeCache(use_redis=False))

    for fail_ping, expected_connected in ((False, True), (True, False)):
        stub = _ClosableStubRedis(fail_ping=fail_ping)
        monkeypatch.setattr(redis_lib, "from_url", lambda *a, _s=stub, **kw: _s)
        resp = client.get("/api/settings/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["redis_configured"] is True
        assert data["redis_connected"] is expected_connected
        assert stub.closed is True


def test_ensure_default_account_cold_db_ddl_race_and_wal_snapshot_c2_bug1(tmp_path, monkeypatch):
    import threading
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    import database
    from models.trade import SimulatedAccount

    # Part A: 8-thread cold-DB DDL race (brand-new DB without simulated_account table yet)
    for trial in range(5):
        cold_db = tmp_path / f"cold_{trial}.db"
        eng = create_engine(
            f"sqlite:///{cold_db}",
            connect_args={"check_same_thread": False, "timeout": 10},
            future=True,
        )
        local_sm = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        monkeypatch.setattr(database, "engine", eng)
        monkeypatch.setattr(database, "SessionLocal", local_sm)

        barrier = threading.Barrier(8)
        results = []
        errors = []

        def _cold_worker():
            try:
                barrier.wait(timeout=5)
                acc = database.ensure_default_account()
                results.append(acc)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=_cold_worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        try:
            assert errors == [], f"Trial {trial} raised errors: {errors}"
            assert len(results) == 8
            assert all(a is not None for a in results), f"Trial {trial} returned None: {results}"
            assert all(a.cash == database.DEFAULT_STARTING_CASH for a in results)
            check_db = local_sm()
            try:
                assert check_db.query(SimulatedAccount).count() == 1
            finally:
                check_db.close()
        finally:
            eng.dispose()

    # Part B: 2-session WAL open-BEGIN snapshot contention (sequential + concurrent)
    for mode in ("sequential", "concurrent"):
        wal_db = tmp_path / f"wal_{mode}.db"
        eng = create_engine(
            f"sqlite:///{wal_db}",
            connect_args={"check_same_thread": False, "timeout": 10},
            future=True,
        )
        with eng.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
        database.Base.metadata.create_all(bind=eng, tables=[SimulatedAccount.__table__])
        local_sm = sessionmaker(autocommit=False, autoflush=False, bind=eng)
        monkeypatch.setattr(database, "engine", eng)
        monkeypatch.setattr(database, "SessionLocal", local_sm)

        s1 = local_sm()
        s2 = local_sm()
        try:
            # Open read snapshots in BOTH sessions while table is empty
            assert s1.query(SimulatedAccount).first() is None
            assert s2.query(SimulatedAccount).first() is None

            if mode == "sequential":
                a1 = database.ensure_default_account(s1)
                a2 = database.ensure_default_account(s2)
            else:
                bar2 = threading.Barrier(2)
                out = [None, None]

                def _wal_worker(idx, sess):
                    bar2.wait(timeout=5)
                    out[idx] = database.ensure_default_account(sess)

                t1 = threading.Thread(target=_wal_worker, args=(0, s1))
                t2 = threading.Thread(target=_wal_worker, args=(1, s2))
                t1.start()
                t2.start()
                t1.join(timeout=10)
                t2.join(timeout=10)
                a1, a2 = out

            assert a1 is not None and a2 is not None
            assert a1.id == a2.id
            assert a1.cash == database.DEFAULT_STARTING_CASH
            assert a2.cash == database.DEFAULT_STARTING_CASH
            check_db = local_sm()
            try:
                assert check_db.query(SimulatedAccount).count() == 1
            finally:
                check_db.close()
        finally:
            s1.close()
            s2.close()
            eng.dispose()


def test_market_sectors_heatmap_honest_contract(monkeypatch):
    from api import market as market_api

    def fake_quote(symbol: str, force_refresh: bool = False):
        if symbol == "XLE":
            return {"symbol": symbol, "price": None, "change_percent": None, "quality_status": "UNAVAILABLE"}
        return {
            "symbol": symbol,
            "price": 100.0,
            "change_percent": 1.42 if symbol == "XLK" else -0.35,
            "quality_status": "DELAYED",
            "source": "mock",
            "updated_at": "2026-11-25T00:00:00Z",
        }

    def fake_bars(symbol: str, period: str = "3mo", interval: str = "1d"):
        if symbol == "XLE":
            return []
        return [{"date": f"2026-11-{i+1:02d}", "close": 100.0 + i * 0.5} for i in range(25)]

    monkeypatch.setattr(market_api.gateway, "get_quote", fake_quote)
    monkeypatch.setattr(market_api.gateway, "get_historical_bars", fake_bars)

    res_1d = client.get("/api/market/sectors?period=1d")
    assert res_1d.status_code == 200
    body = res_1d.json()
    assert body["period"] == "1d"
    assert len(body["items"]) == 8
    names = [it["name"] for it in body["items"]]
    assert len(set(names)) == 8  # zero duplicate sector labels
    xlk = next(it for it in body["items"] if it["symbol"] == "XLK")
    xle = next(it for it in body["items"] if it["symbol"] == "XLE")
    assert xlk["available"] is True and xlk["change_percent"] == 1.42
    assert xle["available"] is False and xle["change_percent"] is None

    res_5d = client.get("/api/market/sectors?period=5d")
    assert res_5d.status_code == 200
    xlk_5d = next(it for it in res_5d.json()["items"] if it["symbol"] == "XLK")
    assert xlk_5d["available"] is True and xlk_5d["change_percent"] > 0

    bad = client.get("/api/market/sectors?period=10y")
    assert bad.status_code == 400



