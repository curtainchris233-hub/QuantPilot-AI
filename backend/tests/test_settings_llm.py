"""Tests for server-side LLM configuration persistence, secret masking (INV-07), and connectivity probing."""

from __future__ import annotations

import json
import httpx
import pytest
from fastapi.testclient import TestClient

from config import LLM_SETTING_ROW_KEY, resolve_llm_config, settings
from database import SessionLocal, ensure_intelligence_tables
from main import app
from models.setting import AppSetting

client = TestClient(app)


@pytest.fixture(autouse=True)
def _deterministic_public_dns(monkeypatch):
    """Avoid treating workstation DNS proxy AAAA records as application SSRF failures."""
    monkeypatch.setattr(
        "security.url_guard._resolve_host_ips",
        lambda host, port: iter(["1.1.1.1"]),
    )


@pytest.fixture(autouse=True)
def _isolate_llm_settings(monkeypatch):
    ensure_intelligence_tables()
    for env_k in ("LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(env_k, raising=False)
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    db = SessionLocal()
    try:
        db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).delete()
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        db.query(AppSetting).filter_by(key=LLM_SETTING_ROW_KEY).delete()
        db.commit()
    finally:
        db.close()


def test_llm_settings_save_mask_and_clear():
    # Initially unconfigured
    r0 = client.get("/api/settings/llm")
    assert r0.status_code == 200
    assert r0.json()["configured"] is False
    assert r0.json()["api_key_masked"] == ""

    raw_secret = "sk-deepseek-live-secret-1234567890"
    r1 = client.post(
        "/api/settings/llm",
        json={
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": raw_secret,
            "timeout_seconds": 20,
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["llm"]["configured"] is True
    assert body1["llm"]["key_source"] == "saved"
    assert body1["llm"]["api_key_masked"] == "sk***90"
    assert raw_secret not in json.dumps(body1)

    # GET never leaks raw secret
    r2 = client.get("/api/settings/llm")
    assert r2.status_code == 200
    assert r2.json()["api_key_masked"] == "sk***90"
    assert raw_secret not in json.dumps(r2.json())

    # Server-side resolver sees real key
    resolved = resolve_llm_config()
    assert resolved["configured"] is True
    assert resolved["api_key"] == raw_secret

    # Updating model without re-sending api_key preserves saved key
    r3 = client.post("/api/settings/llm", json={"provider": "deepseek", "model": "deepseek-reasoner"})
    assert r3.status_code == 200
    assert r3.json()["llm"]["configured"] is True
    assert r3.json()["llm"]["model"] == "deepseek-reasoner"
    assert resolve_llm_config()["api_key"] == raw_secret

    # Explicit clear_api_key removes persisted key
    r4 = client.post("/api/settings/llm", json={"clear_api_key": True})
    assert r4.status_code == 200
    assert r4.json()["llm"]["configured"] is False
    assert resolve_llm_config()["api_key"] == ""


def test_llm_settings_validation_and_connectivity_test(monkeypatch):
    # Invalid URL rejected
    bad = client.post("/api/settings/llm", json={"provider": "openai", "base_url": "ftp://evil.local"})
    assert bad.status_code == 400

    # Test without key returns clean ok=False
    r_no_key = client.post("/api/settings/llm/test", json={})
    assert r_no_key.status_code == 200
    assert r_no_key.json()["ok"] is False

    # Test with mocked 200 response succeeds
    class _FakeResp:
        status_code = 200

    monkeypatch.setattr(httpx, "post", lambda *a, **kw: _FakeResp())
    r_ok = client.post(
        "/api/settings/llm/test",
        json={
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-test-connectivity-999999",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["ok"] is True
    assert "sk-test-connectivity-999999" not in json.dumps(r_ok.json())

    # Test with exception containing secret is strictly sanitized
    leak_secret = "sk-leak-check-abcdef123456"
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError(f"Connection error Bearer {leak_secret}")),
    )
    r_fail = client.post("/api/settings/llm/test", json={"api_key": leak_secret})
    assert r_fail.status_code == 200
    assert r_fail.json()["ok"] is False
    assert leak_secret not in json.dumps(r_fail.json())
