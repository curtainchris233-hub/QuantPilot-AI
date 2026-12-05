import json

from fastapi.testclient import TestClient

from api import backtest, intelligence
from config import settings
from main import app
from strategy_lab import registry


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

    for path in (
        "overview", "versions", "validations", "validations/1", "experiments", "rd/overview"
    ):
        assert client.get(f"/api/strategy-lab/{path}", headers=trusted).status_code == 403
    assert client.get("/api/strategy-lab/families", headers=trusted).status_code == 200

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


def test_hosted_guest_backtest_keeps_owner_trial_ledger_private(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-gateway-secret")
    monkeypatch.setattr(backtest.gateway, "get_historical_bars", lambda *args, **kwargs: [{}])
    trial_reads, trial_writes = [], []

    def get_trials(strategy_id):
        trial_reads.append(strategy_id)
        return 11

    monkeypatch.setattr(registry, "get_cumulative_trials", get_trials)
    monkeypatch.setattr(
        registry,
        "record_experiment_trial",
        lambda **kwargs: trial_writes.append(kwargs) or {"id": 12},
    )
    monkeypatch.setattr(
        backtest.BacktestEngine,
        "run_backtest",
        lambda **kwargs: {"success": True, "metrics": {"trial_count": kwargs["n_trials"]}},
    )
    client = TestClient(app)
    gateway = {"X-QuantPilot-Service-Secret": "test-gateway-secret"}
    payload = {"symbol": "SPY", "strategy_id": "ma_trend_cross", "benchmark_symbol": "SPY"}

    guest = client.post("/api/backtest/run", headers=gateway, json=payload)
    assert guest.status_code == 200
    assert guest.json()["metrics"]["trial_count"] == 1
    assert guest.json()["experiment_trial"] is None
    assert trial_reads == trial_writes == []

    owner = {**gateway, "X-QuantPilot-User-Role": "admin"}
    private = client.post("/api/backtest/run", headers=owner, json=payload)
    assert private.status_code == 200
    assert private.json()["metrics"]["trial_count"] == 12
    assert private.json()["experiment_trial"]["id"] == 12
    assert len(trial_reads) == len(trial_writes) == 1


def test_market_intelligence_is_public_without_exposing_the_owner_watchlist(monkeypatch):
    from intelligence.sector_rotation import compute_theme_rotation_from_series

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-gateway-secret")
    monkeypatch.setattr(intelligence, "get_watchlist", lambda: {"items": [{"symbol": "NVDA"}]})
    watched = []

    def rotate(**kwargs):
        watched.append(kwargs.pop("watchlist_symbols"))
        kwargs.pop("refresh")
        return compute_theme_rotation_from_series({}, **kwargs)

    monkeypatch.setattr(intelligence, "get_theme_rotation", rotate)
    monkeypatch.setattr(
        intelligence.gateway,
        "get_provider_catalog_with_health",
        lambda: {"providers": [{
            "id": "yahoo_v8", "runtime_status": "HEALTHY", "cooldown_reason": "private diagnostic",
        }]},
    )
    client = TestClient(app)
    guest = {"X-QuantPilot-Service-Secret": "test-gateway-secret"}
    owner = {**guest, "X-QuantPilot-User-Role": "admin"}

    assert client.get("/api/intelligence/themes", headers=guest).status_code == 200
    assert client.get("/api/intelligence/rotation", headers=guest).status_code == 200
    assert client.get("/api/intelligence/rotation", headers=owner).status_code == 200
    assert watched == [[], ["NVDA"]]
    catalog = client.get("/api/intelligence/data-catalog", headers=guest)
    assert catalog.status_code == 200
    guest_health = catalog.json()["live_provider_health"]
    assert guest_health["scope"] == "anonymous_summary"
    assert guest_health["provider_count"] == 1
    assert guest_health["connectivity_status_counts"] == {"HEALTHY": 1}
    assert "providers" not in guest_health
    assert "yahoo_v8" not in json.dumps(guest_health)
    assert "private diagnostic" not in json.dumps(catalog.json())
    assert "USER_IMPORTED" not in {item["source_id"] for item in catalog.json()["sources"]}

    owner_catalog = client.get("/api/intelligence/data-catalog", headers=owner)
    assert owner_catalog.status_code == 200
    owner_health = owner_catalog.json()["live_provider_health"]
    assert owner_health["scope"] == "owner"
    assert owner_health["providers"][0]["id"] == "yahoo_v8"
    assert owner_health["providers"][0]["last_attempt_at"] is None
    assert "private diagnostic" not in json.dumps(owner_catalog.json())
    assert "USER_IMPORTED" in {item["source_id"] for item in owner_catalog.json()["sources"]}
    assert client.get("/api/workbench/watchlist", headers=guest).status_code == 403
