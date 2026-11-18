from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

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
    assert "vibe_research" in data
    assert "vibe_trading" in data
    assert "uzi_skill" in data

def test_backtest_strategies_list():
    response = client.get("/api/backtest/strategies")
    assert response.status_code == 200
    strats = response.json()
    assert len(strats) >= 3
