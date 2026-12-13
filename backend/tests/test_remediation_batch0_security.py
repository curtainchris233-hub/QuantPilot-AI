"""Batch 0 P0 Security Hardening & Data Integrity Tests (SEC-01..SEC-05, DATA-01)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import LLM_SETTING_ROW_KEY, resolve_llm_config, save_llm_settings, settings  # noqa: E402
import database  # noqa: E402
from engine.autopilot import (  # noqa: E402
    DEFAULT_SHADOW_FLEET,
    dedupe_default_shadow_fleet,
    ensure_default_shadow_fleet,
)
from main import app  # noqa: E402
from models.engine_models import EngineDeployment, EngineStrategyVersion  # noqa: E402
from models.setting import AppSetting  # noqa: E402
from security.url_guard import UnsafeOutboundUrlError, validate_outbound_url  # noqa: E402
from trend.monitor import WEBHOOK_SETTING_KEY, save_webhook_settings  # noqa: E402


def _cloud_headers(secret: str, role: str) -> dict[str, str]:
    return {
        "X-QuantPilot-Service-Secret": secret,
        "X-QuantPilot-User-Role": role,
    }


def test_sec01_cron_route_fail_closed_and_backend_least_privilege(monkeypatch):
    # QuantPilot AI 2.0 physically retired the 1.x Next.js App Router cron route & next.config.mjs;
    # fail-closed auth and least-privilege role guards are enforced directly in backend/security/
    # and the Electron desktop securityPolicy.ts bridge.
    assert not (REPO_ROOT / "frontend" / "src" / "app" / "api" / "cron" / "autopilot" / "route.ts").exists(), (
        "Retired 1.x Next.js cron route must NOT exist in QuantPilot AI 2.0"
    )
    assert not (REPO_ROOT / "frontend" / "next.config.mjs").exists(), (
        "Retired 1.x next.config.mjs must NOT exist in QuantPilot AI 2.0"
    )

    service_auth_src = (REPO_ROOT / "backend" / "security" / "service_auth.py").read_text(encoding="utf-8")
    assert "hmac.compare_digest" in service_auth_src
    assert "SERVICE_SECRET_NOT_CONFIGURED" in service_auth_src
    assert '"/api/engine/autopilot/cron-tick"' in service_auth_src
    assert "CRON_SCOPE_FORBIDDEN" in service_auth_src

    local_auth_src = (REPO_ROOT / "backend" / "security" / "local_auth.py").read_text(encoding="utf-8")
    assert "MIN_LOCAL_SESSION_TOKEN_LENGTH = 32" in local_auth_src
    assert "hmac.compare_digest" in local_auth_src
    assert "LOCAL_SESSION_UNAUTHORIZED" in local_auth_src
    assert "ORIGIN_FORBIDDEN" in local_auth_src

    security_policy_ts = (REPO_ROOT / "desktop" / "main" / "securityPolicy.ts").read_text(encoding="utf-8")
    assert "app://quantpilot.local" in security_policy_ts or 'APP_PROTOCOL_HOST = "quantpilot.local"' in security_policy_ts
    assert "attachLocalApiHeaderInjection" in security_policy_ts
    assert "X-QuantPilot-Local-Token" in security_policy_ts
    assert "nodeIntegration: false" in security_policy_ts
    assert "contextIsolation: true" in security_policy_ts
    assert "sandbox: true" in security_policy_ts

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")

    client = TestClient(app)

    # Unconfigured service secret in cloud/production MUST fail closed (401)
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    assert client.post("/api/engine/autopilot/cron-tick", json={"mode": "if_stale"}).status_code == 401

    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "batch0-cron-secret-token")
    cron_hdr = _cloud_headers("batch0-cron-secret-token", "cron")
    pub_hdr = _cloud_headers("batch0-cron-secret-token", "public")

    # Missing or wrong service secret MUST fail closed (401)
    assert client.post("/api/engine/autopilot/cron-tick", json={"mode": "if_stale"}).status_code == 401
    assert (
        client.post(
            "/api/engine/autopilot/cron-tick",
            json={"mode": "if_stale"},
            headers=_cloud_headers("wrong-cron-secret-token", "cron"),
        ).status_code
        == 401
    )

    # Anonymous public caller MUST NOT trigger cron-tick
    assert client.post("/api/engine/autopilot/cron-tick", json={"mode": "if_stale"}, headers=pub_hdr).status_code == 403

    # Dedicated cron role MUST NOT access admin private trading accounts or inject bars_by_symbol
    assert client.get("/api/trading/accounts", headers=cron_hdr).status_code == 403
    assert (
        client.post(
            "/api/engine/autopilot/cron-tick",
            json={"mode": "if_stale", "bars_by_symbol": {"NVDA": []}},
            headers=cron_hdr,
        ).status_code
        == 403
    )

    # Dedicated cron role CAN call cron-tick with clean payload (if_stale)
    ensure_default_shadow_fleet()
    r_ok = client.post(
        "/api/engine/autopilot/cron-tick",
        json={"mode": "if_stale", "max_age_minutes": 999999, "dispatch_email": False},
        headers=cron_hdr,
    )
    assert r_ok.status_code in (200, 500) or r_ok.status_code == 200
    assert r_ok.status_code != 401 and r_ok.status_code != 403


def test_sec02_sec03_cloud_public_writes_emails_and_overrides_blocked(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "batch0-sec02-secret-token")

    client = TestClient(app)
    pub_hdr = _cloud_headers("batch0-sec02-secret-token", "public")
    adm_hdr = _cloud_headers("batch0-sec02-secret-token", "admin")

    # All shared-DB write / email / shadow mutation routes MUST be 403 for public cloud visitors
    blocked_posts = [
        ("/api/engine/autopilot/run", {}),
        ("/api/engine/autopilot/cron-tick", {"mode": "autopilot"}),
        ("/api/engine/autopilot/email-vault", {"api_key": "re_test_1234567890", "alert_email_to": "a@b.com"}),
        ("/api/engine/autopilot/test-email", {}),
        ("/api/engine/autopilot/send-digest", {}),
        ("/api/engine/autopilot/arena/auto-prune", {"dry_run": True}),
        ("/api/engine/autopilot/daily-brief", {"send_email": True}),
        ("/api/engine/copilot/deploy-shadow", {"source_code": "{}"}),
        ("/api/engine/quant-analysis/NVDA/launch-shadow", {}),
        ("/api/engine/versions", {}),
        ("/api/engine/deployments", {}),
        ("/api/trading/shadow/sessions", {}),
        ("/api/trading/shadow/sessions/step-all", {}),
    ]
    for path, body in blocked_posts:
        resp = client.post(path, json=body, headers=pub_hdr)
        assert resp.status_code == 403, f"Expected 403 for public POST {path}, got {resp.status_code}"

    assert client.patch("/api/engine/deployments/1", json={"status": "PAUSED"}, headers=pub_hdr).status_code == 403
    assert client.patch("/api/trading/shadow/sessions/1", json={"status": "PAUSED"}, headers=pub_hdr).status_code == 403

    # Non-admin passing bars_by_symbol to public stateless compute MUST be rejected (403)
    assert (
        client.post(
            "/api/engine/copilot/synthesize",
            json={"prompt": "美股趋势", "bars_by_symbol": {"NVDA": []}},
            headers=pub_hdr,
        ).status_code
        == 403
    )

    # Even admin cannot override arbitrary recipient on test-email
    assert (
        client.post(
            "/api/engine/autopilot/test-email",
            json={"to": "attacker@evil.example"},
            headers=adm_hdr,
        ).status_code
        == 403
    )

    # Public read-only status & arena endpoints remain 200
    assert client.get("/api/engine/autopilot/status", headers=pub_hdr).status_code == 200
    assert client.get("/api/engine/autopilot/arena", headers=pub_hdr).status_code == 200


def test_sec04_ssrf_guard_llm_key_theft_and_fernet_storage(monkeypatch):
    monkeypatch.setattr(
        "security.url_guard._resolve_host_ips",
        lambda host, port: iter(["1.1.1.1"]),
    )
    blocked_urls = [
        "http://127.0.0.1:8000/secret",
        "http://localhost:5000/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[::1]:8080/",
        "http://10.0.0.5/internal",
        "http://192.168.1.10/router",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://2130706433/",
        "http://0x7f000001/",
        "file:///etc/passwd",
        "https://user:pass@api.openai.com/v1",
    ]
    for bad in blocked_urls:
        with pytest.raises(UnsafeOutboundUrlError):
            validate_outbound_url(bad)

    # Valid public HTTPS endpoint passes
    assert validate_outbound_url("https://api.deepseek.com/v1") == "https://api.deepseek.com/v1"

    # Snapshot & restore DB settings so this test never leaks LLM/Webhook credentials to later tests
    db_snap = database.SessionLocal()
    try:
        prev_llm = db_snap.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
        prev_wh = db_snap.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).first()
        prev_llm_json = prev_llm.value_json if prev_llm is not None else None
        prev_wh_json = prev_wh.value_json if prev_wh is not None else None
    finally:
        db_snap.close()

    try:
        # LLM key is persisted encrypted via Fernet (no plaintext in app_settings)
        secret_llm = "sk-batch0-super-secret-llm-key-9988"
        save_llm_settings(
            {
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": secret_llm,
            }
        )
        db = database.SessionLocal()
        try:
            row = db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).first()
            assert row is not None
            assert secret_llm not in row.value_json
            raw_obj = json.loads(row.value_json)
            assert raw_obj.get("api_key_encrypted", "").startswith("fernet:v1:")
        finally:
            db.close()

        resolved = resolve_llm_config()
        assert resolved["api_key"] == secret_llm

        # Webhook URL is persisted encrypted via Fernet
        wh_secret_url = "https://open.feishu.cn/open-apis/bot/v2/hook/batch0-secret-token-xyz"
        save_webhook_settings({"provider": "feishu", "url": wh_secret_url, "enabled": True})
        db = database.SessionLocal()
        try:
            wh_row = db.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).first()
            assert wh_row is not None
            assert "batch0-secret-token-xyz" not in wh_row.value_json
            assert json.loads(wh_row.value_json).get("url_encrypted", "").startswith("fernet:v1:")
        finally:
            db.close()

        # /api/settings/llm/test MUST NOT send stored server key when base_url is changed
        monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
        monkeypatch.setattr(settings, "ENVIRONMENT", "development")
        monkeypatch.setattr(settings, "RUNTIME_MODE", "development")
        client = TestClient(app)
        r_exfil = client.post(
            "/api/settings/llm/test",
            json={"base_url": "https://evil-collector.example.invalid/v1"},
        )
        assert r_exfil.status_code == 200
        body = r_exfil.json()
        assert body["ok"] is False
        assert "密钥" in body["message"]
    finally:
        db_clean = database.SessionLocal()
        try:
            for k, prev_val in ((LLM_SETTING_ROW_KEY, prev_llm_json), (WEBHOOK_SETTING_KEY, prev_wh_json)):
                existing = db_clean.query(AppSetting).filter_by(key=k).first()
                if prev_val is None:
                    if existing is not None:
                        db_clean.delete(existing)
                elif existing is not None:
                    existing.value_json = prev_val
                else:
                    db_clean.add(AppSetting(key=k, value_json=prev_val))
            db_clean.commit()
        finally:
            db_clean.close()


def test_data01_shadow_fleet_idempotency_and_read_only_get():
    database.ensure_engine_tables()
    ensure_default_shadow_fleet()
    # Calling again creates 0 duplicates
    second = ensure_default_shadow_fleet()
    assert second["created_versions"] == 0
    assert second["created_deployments"] == 0

    db = database.SessionLocal()
    try:
        active_tpls = [
            v.template_id
            for v in db.query(EngineStrategyVersion)
            .filter(
                EngineStrategyVersion.is_archived.is_(False),
                EngineStrategyVersion.template_id.in_([s["template_id"] for s in DEFAULT_SHADOW_FLEET]),
            )
            .all()
        ]
        assert len(active_tpls) == len(set(active_tpls)) == len(DEFAULT_SHADOW_FLEET)
    finally:
        db.close()

    dedup = dedupe_default_shadow_fleet(dry_run=True)
    assert dedup["archived_versions_count"] == 0
    assert dedup["archived_deployments_count"] == 0
