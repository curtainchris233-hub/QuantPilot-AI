"""QP-038: source display authorization must never be inferred from connectivity."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from api import intelligence
from config import settings
from data_gateway.source_guard import provider_authorization_summary
from data_gateway.source_registry import build_data_source_catalog_report
from main import app


_SERVICE_SECRET = "test-source-display-secret"


def test_source_registry_is_authorization_first_and_hides_private_entries_anonymously():
    health = {
        "providers": [
            {
                "id": "yahoo_v8",
                "runtime_status": "HEALTHY",
                "last_sync": "2026-12-05T00:00:00Z",
                "authorization_status": "PROHIBITED",
                "public_display_allowed": False,
            }
        ]
    }
    public = build_data_source_catalog_report(gateway_health=health)
    by_id = {item["source_id"]: item for item in public["sources"]}

    assert public["counts"]["display_authorized"] == 0
    assert public["counts"]["prohibited"] >= 1
    assert public["counts"]["local_private"] == 0
    assert public["view_scope"] == "public"
    assert "USER_IMPORTED" not in by_id
    assert by_id["yahoo_finance"]["authorization_status"] == "PROHIBITED"
    assert by_id["yahoo_finance"]["public_display_allowed"] is False
    assert by_id["sec_edgar"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["sec_edgar"]["public_display_allowed"] is False
    assert by_id["tencent_cn_hk"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["tencent_cn_hk"]["public_display_allowed"] is False
    assert all(item["public_display_allowed"] is False for item in public["sources"])
    assert "免费可直接" not in public["summary_zh"]

    public_health = public["live_provider_health"]
    assert public_health["scope"] == "anonymous_summary"
    assert "providers" not in public_health
    assert "yahoo_v8" not in json.dumps(public_health)
    assert "2026-12-05T00:00:00Z" not in json.dumps(public_health)

    owner = build_data_source_catalog_report(gateway_health=health, include_private=True)
    owner_by_id = {item["source_id"]: item for item in owner["sources"]}
    assert "USER_IMPORTED" in owner_by_id
    assert owner_by_id["USER_IMPORTED"]["access_scope"] == "LOCAL_PRIVATE"
    assert owner_by_id["USER_IMPORTED"]["public_display_allowed"] is False
    assert owner["private_sources_included"] is True
    assert "private-dataset-sentinel" not in json.dumps(owner)


def test_anonymous_data_catalog_has_no_private_source_or_per_provider_health(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", _SERVICE_SECRET)
    monkeypatch.setattr(
        intelligence.gateway,
        "get_provider_catalog_with_health",
        lambda: {
            "providers": [
                {
                    "id": "yahoo_v8",
                    "runtime_status": "HEALTHY",
                    "last_sync": "2026-12-05T00:00:00Z",
                    "cooldown_reason": "private diagnostic sentinel",
                }
            ]
        },
    )
    client = TestClient(app)
    gateway_headers = {"X-QuantPilot-Service-Secret": _SERVICE_SECRET}
    owner_headers = {**gateway_headers, "X-QuantPilot-User-Role": "admin"}

    public_response = client.get("/api/intelligence/data-catalog", headers=gateway_headers)
    assert public_response.status_code == 200
    public_payload = public_response.json()
    assert public_payload["view_scope"] == "public"
    assert "USER_IMPORTED" not in {item["source_id"] for item in public_payload["sources"]}
    public_health = public_payload["live_provider_health"]
    assert public_health["scope"] == "anonymous_summary"
    assert "providers" not in public_health
    assert "yahoo_v8" not in json.dumps(public_health)
    assert "private diagnostic sentinel" not in json.dumps(public_payload)

    owner_response = client.get("/api/intelligence/data-catalog", headers=owner_headers)
    assert owner_response.status_code == 200
    owner_payload = owner_response.json()
    assert owner_payload["view_scope"] == "owner"
    assert "USER_IMPORTED" in {item["source_id"] for item in owner_payload["sources"]}
    owner_health = owner_payload["live_provider_health"]
    assert owner_health["providers"] == [
        {
            "id": "yahoo_v8",
            "connectivity_status": "HEALTHY",
            "last_attempt_at": "2026-12-05T00:00:00Z",
            "authorization_status": "PROHIBITED",
            "public_display_allowed": False,
        }
    ]
    assert "private diagnostic sentinel" not in json.dumps(owner_payload)


def test_provider_authorization_summary_fails_closed():
    yahoo = provider_authorization_summary("yahoo_v8")
    sec = provider_authorization_summary("sec_edgar")
    tencent = provider_authorization_summary("tencent_rt")
    unknown = provider_authorization_summary("yahoo_options_regime")

    assert yahoo["authorization_status"] == "PROHIBITED"
    assert yahoo["public_display_allowed"] is False
    assert yahoo["research_network_allowed"] is False
    assert sec["authorization_status"] == "NOT_VERIFIED"
    assert sec["public_display_allowed"] is False
    assert tencent["authorization_status"] == "NOT_VERIFIED"
    assert tencent["public_display_allowed"] is False
    assert unknown["authorization_status"] == "UNREGISTERED"
    assert unknown["public_display_allowed"] is False
