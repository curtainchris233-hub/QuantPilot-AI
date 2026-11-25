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
