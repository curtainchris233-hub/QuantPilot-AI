"""P0-01 regression tests for open-web public read routes & public compute rate limiting (RC-03 / RC-08)."""

from __future__ import annotations

import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from config import settings
from main import app
from security.public_rate_limit import reset_public_rate_limit_state
from security.service_auth import PUBLIC_COMPUTE_ROUTES, PUBLIC_READ_ROUTES

SECRET = "test-open-web-internal-secret-32chars"


def test_open_web_public_route_tables_include_strategy_lab_and_portfolio_backtest():
    for path in (
        "/api/workbench/bootstrap",
        "/api/strategy-lab/overview",
        "/api/strategy-lab/versions",
        "/api/strategy-lab/validations",
        "/api/strategy-lab/validations/{report_id}",
    ):
        assert path in PUBLIC_READ_ROUTES
    assert "/api/strategy-lab/experiments" not in PUBLIC_READ_ROUTES
    assert "/api/engine/portfolio/backtest" in PUBLIC_COMPUTE_ROUTES


def test_cloud_public_can_read_strategy_lab_overview_but_cannot_mutate_or_read_admin():
    reset_public_rate_limit_state()
    with (
        patch.dict(os.environ, {"RUNTIME_MODE": "cloud"}, clear=False),
        patch.object(settings, "RUNTIME_MODE", "cloud"),
        patch.object(settings, "ENVIRONMENT", "production"),
        patch.object(settings, "INTERNAL_SERVICE_SECRET", SECRET),
    ):
        client = TestClient(app)
        pub_headers = {
            "X-QuantPilot-Service-Secret": SECRET,
            "X-QuantPilot-User-Role": "public",
        }
        ov = client.get("/api/strategy-lab/overview", headers=pub_headers)
        assert ov.status_code == 200
        body = ov.json()
        assert "leaderboard" in body and "counts" in body

        # Admin-only endpoints remain strictly forbidden for public role
        assert client.get("/api/settings/connections", headers=pub_headers).status_code == 403
        assert client.get("/api/strategy-lab/experiments", headers=pub_headers).status_code == 403
        assert (
            client.post("/api/strategy-lab/versions/1/approve-live", json={}, headers=pub_headers).status_code
            == 403
        )
        assert client.get("/api/reports/daily/deliveries", headers=pub_headers).status_code == 403


def test_public_compute_rate_limit_blocks_excess_public_ip_but_exempts_admin():
    reset_public_rate_limit_state()
    with (
        patch.dict(
            os.environ,
            {
                "RUNTIME_MODE": "cloud",
                "PUBLIC_BACKEND_RATE_LIMIT_ENABLED": "true",
                "PUBLIC_BACKEND_COMPUTE_RPM": "2",
            },
            clear=False,
        ),
        patch.object(settings, "RUNTIME_MODE", "cloud"),
        patch.object(settings, "ENVIRONMENT", "production"),
        patch.object(settings, "INTERNAL_SERVICE_SECRET", SECRET),
    ):
        client = TestClient(app)
        payload = {"dsl": {"name": "rl-test", "rules": [{"indicator": "rsi_14", "op": "<", "value": 30}]}}
        ip1_headers = {
            "X-QuantPilot-Service-Secret": SECRET,
            "X-QuantPilot-User-Role": "public",
            "CF-Connecting-IP": "203.0.113.50",
        }
        ip2_headers = {
            "X-QuantPilot-Service-Secret": SECRET,
            "X-QuantPilot-User-Role": "public",
            "CF-Connecting-IP": "203.0.113.51",
        }
        admin_headers = {
            "X-QuantPilot-Service-Secret": SECRET,
            "X-QuantPilot-User-Role": "admin",
            "CF-Connecting-IP": "203.0.113.50",
        }

        r1 = client.post("/api/engine/compile", json=payload, headers=ip1_headers)
        r2 = client.post("/api/engine/compile", json=payload, headers=ip1_headers)
        assert r1.status_code != 429
        assert r2.status_code != 429

        r3 = client.post("/api/engine/compile", json=payload, headers=ip1_headers)
        assert r3.status_code == 429
        assert r3.json()["detail"]["code"] == "PUBLIC_RATE_LIMITED"
        assert int(r3.headers["Retry-After"]) >= 1

        # Distinct visitor IP and verified admin owner are never blocked by IP1's quota
        assert client.post("/api/engine/compile", json=payload, headers=ip2_headers).status_code != 429
        assert client.post("/api/engine/compile", json=payload, headers=admin_headers).status_code != 429
    reset_public_rate_limit_state()
