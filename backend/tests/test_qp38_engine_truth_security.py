"""QP-038 engine truth and security regressions for public data injection and system seeds."""

from __future__ import annotations

import json
import secrets
from copy import deepcopy
from datetime import date, timedelta
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from config import settings
from engine.autopilot import DEFAULT_SHADOW_FLEET, _spec_source_and_params, ensure_default_shadow_fleet
from engine.factors.analyzer import compute_dataset_fingerprint
from engine.portfolio_runner import execute_evolution_request, execute_portfolio_backtest_request
from main import app
from models.engine_models import EngineDeployment, EngineStrategyVersion


SAMPLE_DSL = json.dumps(
    {
        "name_zh": "QP38模拟隔离策略",
        "rebalance": "weekly",
        "top_n": 2,
        "weight_scheme": "equal",
        "filter": "close > sma_20",
        "order_by": "rank(ret_20d)",
    },
    ensure_ascii=False,
)


def _bars(*, close: float = 100.0, volume: float = 1_000_000.0, source: str = "vendor-a") -> List[Dict[str, Any]]:
    return [
        {
            "date": "2026-01-05",
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": volume,
            "source": source,
        },
        {
            "date": "2026-01-06",
            "open": close + 0.5,
            "high": close + 1.5,
            "low": close - 0.5,
            "close": close + 0.8,
            "volume": volume + 10_000.0,
            "source": source,
        },
        {
            "date": "2026-01-07",
            "open": close + 0.7,
            "high": close + 1.8,
            "low": close - 0.2,
            "close": close + 1.1,
            "volume": volume + 20_000.0,
            "source": source,
        },
    ]


def _indicator_bars(count: int = 60) -> List[Dict[str, Any]]:
    start = date(2026, 1, 5)
    bars: List[Dict[str, Any]] = []
    for idx in range(count):
        close = 100.0 + idx * 0.25
        bars.append(
            {
                "date": (start + timedelta(days=idx)).isoformat(),
                "open": close - 0.1,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "volume": 1_000_000.0 + idx * 1_000.0,
            }
        )
    return bars


def _fingerprint(
    bars_map: Dict[str, Any],
    *,
    metadata: Dict[str, Dict[str, str]] | None = None,
    benchmark_bars: Any = None,
    timeframe: str = "1d",
) -> str:
    dates = sorted(
        {
            str(bar.get("date"))
            for series in bars_map.values()
            for bar in series
            if isinstance(bar, dict) and bar.get("date")
        }
    )
    return compute_dataset_fingerprint(
        "custom:qp38",
        sorted(bars_map),
        dates,
        bars_by_symbol=bars_map,
        benchmark_symbol="QQQ" if benchmark_bars is not None else None,
        benchmark_bars=benchmark_bars,
        market_metadata=metadata,
        benchmark_metadata={"source": "benchmark-vendor", "adjustment": "adjusted"},
        timeframe=timeframe,
    )


def test_dataset_fingerprint_hashes_ohlcv_volume_and_provenance():
    bars_map = {"AAA": _bars()}
    metadata = {
        "AAA": {
            "source": "vendor-a",
            "adjustment": "adjusted",
            "interval": "1d",
            "volume_unit": "shares",
        }
    }
    benchmark = _bars(close=500.0, volume=2_000_000.0, source="benchmark-vendor")

    baseline = _fingerprint(bars_map, metadata=metadata, benchmark_bars=benchmark)
    assert baseline == _fingerprint(deepcopy(bars_map), metadata=deepcopy(metadata), benchmark_bars=deepcopy(benchmark))

    variants: List[Dict[str, Any]] = []

    price_variant = deepcopy(bars_map)
    price_variant["AAA"][1]["close"] = float(price_variant["AAA"][1]["close"]) + 0.01
    variants.append({"bars_map": price_variant, "metadata": metadata, "benchmark_bars": benchmark, "timeframe": "1d"})

    volume_variant = deepcopy(bars_map)
    volume_variant["AAA"][1]["volume"] = float(volume_variant["AAA"][1]["volume"]) + 1.0
    variants.append({"bars_map": volume_variant, "metadata": metadata, "benchmark_bars": benchmark, "timeframe": "1d"})

    source_variant = deepcopy(metadata)
    source_variant["AAA"]["source"] = "vendor-b"
    variants.append({"bars_map": bars_map, "metadata": source_variant, "benchmark_bars": benchmark, "timeframe": "1d"})

    adjustment_variant = deepcopy(metadata)
    adjustment_variant["AAA"]["adjustment"] = "raw"
    variants.append({"bars_map": bars_map, "metadata": adjustment_variant, "benchmark_bars": benchmark, "timeframe": "1d"})

    variants.append({"bars_map": bars_map, "metadata": metadata, "benchmark_bars": benchmark, "timeframe": "1h"})

    benchmark_variant = deepcopy(benchmark)
    benchmark_variant[1]["volume"] = float(benchmark_variant[1]["volume"]) + 1.0
    variants.append({"bars_map": bars_map, "metadata": metadata, "benchmark_bars": benchmark_variant, "timeframe": "1d"})

    for variant in variants:
        assert _fingerprint(**variant) != baseline

    with pytest.raises(ValueError, match="不能只哈希日期范围"):
        compute_dataset_fingerprint("custom:qp38", ["AAA"], ["2026-01-05"])
    with pytest.raises(ValueError, match="缺少标的 AAA"):
        compute_dataset_fingerprint(
            "custom:qp38",
            ["AAA"],
            ["2026-01-05"],
            bars_by_symbol={"BBB": _bars()},
        )


def _public_headers() -> Dict[str, str]:
    return {
        "X-QuantPilot-Service-Secret": settings.INTERNAL_SERVICE_SECRET,
        "X-QuantPilot-User-Role": "public",
    }


def _admin_headers() -> Dict[str, str]:
    return {
        "X-QuantPilot-Service-Secret": settings.INTERNAL_SERVICE_SECRET,
        "X-QuantPilot-User-Role": "admin",
    }


def test_public_engine_routes_reject_caller_market_bar_overrides(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", secrets.token_urlsafe(32))
    client = TestClient(app)
    bars_map = {"AAA": _bars()}
    cases = {
        "/api/engine/compile": {"bars_by_symbol": bars_map},
        "/api/engine/dsl/evaluate": {"bars_by_symbol": bars_map, "universe": "pool:US"},
        "/api/engine/indicators/preview": {"bars": _indicator_bars()},
        "/api/engine/patterns/scan": {"bars_by_symbol": bars_map},
        "/api/engine/signals/scan": {"bars_by_symbol": bars_map},
        "/api/engine/signals/backtest": {"bars_by_symbol": bars_map},
        "/api/engine/backtest/portfolio": {"bars_by_symbol": bars_map, "kind": "dsl_cross_section"},
        "/api/engine/evolution/run": {"bars_by_symbol": bars_map, "kind": "dsl_cross_section"},
        "/api/engine/factors/evaluate": {"bars_by_symbol": bars_map, "factor_ids": ["ret_20d"]},
        "/api/engine/portfolio/validate-matrix": {"bars_by_symbol": bars_map},
        "/api/engine/copilot/synthesize": {"bars_by_symbol": bars_map, "prompt": "测试"},
    }
    for path, payload in cases.items():
        response = client.post(path, headers=_public_headers(), json=payload)
        assert response.status_code == 403, f"{path}: {response.text}"
        assert response.json()["detail"]["code"] == "PRIVILEGED_OVERRIDE_FORBIDDEN"

    pit_response = client.post(
        "/api/engine/factors/evaluate",
        headers=_public_headers(),
        json={
            "factor_ids": ["pe_ratio"],
            "pit_fundamentals_by_symbol": {
                "AAA": [{"filing_date": "2026-01-05", "pe_ratio": 10.0}]
            },
        },
    )
    assert pit_response.status_code == 403
    assert pit_response.json()["detail"]["code"] == "PRIVILEGED_OVERRIDE_FORBIDDEN"


def test_admin_indicator_bar_override_is_labeled_simulation(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", secrets.token_urlsafe(32))
    client = TestClient(app)

    response = client.post(
        "/api/engine/indicators/preview",
        headers=_admin_headers(),
        json={
            "symbol": "AAA",
            "interval": "1d",
            "template_id": "01_signal_forge_multi_confluence",
            "bars": _indicator_bars(),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["execution_stage"] == "SIMULATED_INDICATOR_PREVIEW"
    assert body["data_contract"] == {
        "data_origin": "CALLER_SUPPLIED",
        "historical_only": False,
        "synthetic_results": True,
        "simulation_only": True,
        "bar_count": 60,
    }
    assert body["disclosures_zh"]


def test_public_service_entrypoints_fail_closed_for_caller_market_bars():
    bars_map = {"AAA": _bars()}
    payload = {
        "kind": "dsl_cross_section",
        "source_code": SAMPLE_DSL,
        "bars_by_symbol": bars_map,
        "benchmark_symbol": "AAA",
        "benchmark_bars": bars_map["AAA"],
    }
    with pytest.raises(ValueError, match="公开引擎调用禁止"):
        execute_portfolio_backtest_request(payload, public_only=True)
    with pytest.raises(ValueError, match="公开引擎调用禁止"):
        execute_evolution_request(payload, public_only=True)

    from engine.factors import execute_factor_study_request

    with pytest.raises(ValueError, match="公开引擎调用禁止"):
        execute_factor_study_request(
            {
                "factor_ids": ["ret_20d"],
                "bars_by_symbol": bars_map,
            },
            public_only=True,
        )
    with pytest.raises(ValueError, match="公开引擎调用禁止"):
        execute_factor_study_request(
            {
                "factor_ids": ["pe_ratio"],
                "pit_fundamentals_by_symbol": {
                    "AAA": [{"filing_date": "2026-01-05", "pe_ratio": 10.0}]
                },
            },
            public_only=True,
        )


def test_default_shadow_fleet_never_adopts_user_version(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'qp38_seed.sqlite3'}", future=True)
    database.ensure_engine_tables(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(database, "ensure_engine_tables", lambda: None)

    spec = dict(DEFAULT_SHADOW_FLEET[0])
    kind, src_json, code_hash, params_dict = _spec_source_and_params(spec)
    monkeypatch.setattr("engine.autopilot.DEFAULT_SHADOW_FLEET", [spec])

    setup_db = session_factory()
    try:
        user_version = EngineStrategyVersion(
            owner_id="user-owner",
            visibility="PRIVATE",
            template_id=str(spec["template_id"]),
            version_tag="user-private-v1",
            name_zh="用户私有版本",
            kind=kind,
            universe_ref="watchlist:private",
            benchmark_symbol="QQQ",
            code_hash="user-private-code-hash",
            source_code_snapshot='{"PRIVATE_SOURCE_SENTINEL": true}',
            params_json=json.dumps({"private_param": "PRIVATE_PARAM_SENTINEL"}, sort_keys=True),
            verdict="WARN",
            lifecycle_status="VALIDATED",
            is_archived=False,
        )
        duplicate_user_version = EngineStrategyVersion(
            owner_id="user-owner",
            visibility="PRIVATE",
            template_id=str(spec["template_id"]),
            version_tag="user-private-v2",
            name_zh="用户私有版本二",
            kind=kind,
            universe_ref="watchlist:private",
            benchmark_symbol="QQQ",
            code_hash="user-private-code-hash-2",
            source_code_snapshot='{"PRIVATE_SOURCE_SENTINEL_2": true}',
            params_json=json.dumps({"private_param": "PRIVATE_PARAM_SENTINEL_2"}, sort_keys=True),
            verdict="WARN",
            lifecycle_status="VALIDATED",
            is_archived=False,
        )
        setup_db.add_all([user_version, duplicate_user_version])
        setup_db.commit()
        user_version_id = int(user_version.id)
        duplicate_user_version_id = int(duplicate_user_version.id)
    finally:
        setup_db.close()

    first = ensure_default_shadow_fleet()
    assert first["ensured"] is True
    assert first["created_versions"] == 1
    assert first["created_deployments"] == 1

    db = session_factory()
    try:
        user_version = db.query(EngineStrategyVersion).filter_by(id=user_version_id).one()
        assert user_version.owner_id == "user-owner"
        assert user_version.visibility == "PRIVATE"
        assert user_version.template_id == str(spec["template_id"])
        assert user_version.code_hash == "user-private-code-hash"
        assert "PRIVATE_SOURCE_SENTINEL" in str(user_version.source_code_snapshot)
        assert user_version.is_archived is False
        duplicate_user_version = db.query(EngineStrategyVersion).filter_by(
            id=duplicate_user_version_id
        ).one()
        assert duplicate_user_version.owner_id == "user-owner"
        assert duplicate_user_version.visibility == "PRIVATE"
        assert duplicate_user_version.template_id == str(spec["template_id"])
        assert duplicate_user_version.code_hash == "user-private-code-hash-2"
        assert "PRIVATE_SOURCE_SENTINEL_2" in str(duplicate_user_version.source_code_snapshot)
        assert duplicate_user_version.is_archived is False

        seed_versions = (
            db.query(EngineStrategyVersion)
            .filter(EngineStrategyVersion.owner_id == "system")
            .all()
        )
        assert len(seed_versions) == 1
        seed = seed_versions[0]
        assert seed.template_id.startswith("system_seed_")
        assert seed.template_id != user_version.template_id
        assert seed.visibility == "PUBLIC"
        assert seed.kind == kind
        assert seed.code_hash == code_hash
        assert seed.source_code_snapshot == src_json
        assert seed.params_json == json.dumps(dict(params_dict), ensure_ascii=False, sort_keys=True)
        assert "PRIVATE_SOURCE_SENTINEL" not in str(seed.source_code_snapshot)
        assert "PRIVATE_PARAM_SENTINEL" not in str(seed.params_json)

        deployments = db.query(EngineDeployment).filter_by(version_id=seed.id).all()
        assert len(deployments) == 1
        assert deployments[0].owner_id == "system"
        assert deployments[0].visibility == "PUBLIC"
        assert deployments[0].version_id == seed.id
        deployment_id = int(deployments[0].id)
    finally:
        db.close()

    second = ensure_default_shadow_fleet()
    assert second["created_versions"] == 0
    assert second["created_deployments"] == 0
    assert second["default_deployment_ids"] == [deployment_id]

    db = session_factory()
    try:
        assert db.query(EngineStrategyVersion).filter(EngineStrategyVersion.owner_id == "system").count() == 1
        assert db.query(EngineDeployment).filter(EngineDeployment.owner_id == "system").count() == 1
    finally:
        db.close()
        engine.dispose()


def test_reserved_system_seed_namespace_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    client = TestClient(app)
    payload = {
        "template_id": "system_seed_attempt",
        "kind": "dsl_cross_section",
        "source_code": SAMPLE_DSL,
        "universe_ref": "pool:US",
        "visibility": "PRIVATE",
    }

    source_response = client.post("/api/engine/sources", json=payload)
    assert source_response.status_code == 403
    assert source_response.json()["detail"]["code"] == "RESERVED_TEMPLATE_NAMESPACE"

    version_response = client.post("/api/engine/versions", json=payload)
    assert version_response.status_code == 403
    assert version_response.json()["detail"]["code"] == "RESERVED_TEMPLATE_NAMESPACE"
