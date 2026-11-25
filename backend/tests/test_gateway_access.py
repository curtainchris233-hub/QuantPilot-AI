from fastapi.testclient import TestClient

from api import intelligence
from config import settings
from main import app


def test_hosted_gateway_keeps_owner_data_and_writes_private(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-gateway-secret")
    monkeypatch.setattr(
        intelligence,
        "get_workbench_pulse",
        lambda refresh, public_only: {"public_only": public_only},
    )
    client = TestClient(app)
    trusted = {"X-QuantPilot-Service-Secret": "test-gateway-secret"}
    owner = {**trusted, "X-QuantPilot-User-Role": "admin"}

    assert client.get("/api/backtest/strategies").status_code == 401
    assert client.get("/api/backtest/strategies", headers=trusted).status_code == 200
    assert client.post("/api/backtest/run", headers=trusted, json={}).status_code == 400
    assert client.get("/api/trading/accounts", headers=trusted).status_code == 403
    assert client.post("/api/trading/kill-switch", headers=trusted, json={}).status_code == 403
    assert client.get("/api/signals/daily-brief", headers=trusted).status_code == 403
    assert client.get("/api/workbench/pulse", headers=trusted).json() == {"public_only": True}
    assert client.get("/api/workbench/pulse", headers=owner).json() == {"public_only": False}
    assert client.get("/api/workbench/pulse?scope=PRIVATE_OWNER", headers=trusted).status_code == 403

    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    assert client.get("/api/backtest/strategies").status_code == 401


def test_local_gateway_keeps_zero_configuration_workbench(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    monkeypatch.setattr(
        intelligence,
        "get_workbench_pulse",
        lambda refresh, public_only: {"public_only": public_only},
    )
    assert TestClient(app).get("/api/workbench/pulse").json() == {"public_only": False}
