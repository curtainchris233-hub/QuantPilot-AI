"""QP-038: anonymous routes must never read private USER_IMPORTED market data."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import backtest as backtest_api
from api import market as market_api
from config import settings
from data_gateway.gateway import MarketDataGateway
from data_gateway.symbols import resolve_bar_instrument_meta
from main import app
from models.market_manifest import ParquetSnapshotManifest
from security.local_auth import QuantPilotHttpError
from storage.local_market_store import LocalMarketStore


def _request(*, private: bool):
    return SimpleNamespace(state=SimpleNamespace(can_access_private_data=private))


def test_anonymous_snapshot_rejects_explicit_user_imported_source():
    with pytest.raises(QuantPilotHttpError) as exc:
        market_api.get_market_snapshot(
            _request(private=False),
            symbol="NVDA",
            source_id="USER_IMPORTED",
        )

    assert exc.value.status_code == 403


def test_anonymous_snapshot_forwards_private_data_denial_to_gateway(monkeypatch):
    calls = []

    def _capture(*_args, **kwargs):
        calls.append(kwargs)
        return {"symbol": "NVDA", "bars": []}

    monkeypatch.setattr(
        market_api.gateway,
        "get_or_fetch_market_snapshot",
        _capture,
    )

    market_api.get_market_snapshot(
        _request(private=False),
        symbol="NVDA",
        dataset_version="private-dataset-v1",
    )

    assert calls
    assert calls[0]["allow_user_imported"] is False


def test_owner_snapshot_forwards_private_data_permission(monkeypatch):
    calls = []

    def _capture(*_args, **kwargs):
        calls.append(kwargs)
        return {"symbol": "NVDA", "bars": []}

    monkeypatch.setattr(
        market_api.gateway,
        "get_or_fetch_market_snapshot",
        _capture,
    )

    market_api.get_market_snapshot(
        _request(private=True),
        symbol="NVDA",
        source_id="USER_IMPORTED",
    )

    assert calls
    assert calls[0]["allow_user_imported"] is True


def test_gateway_rejects_private_source_without_permission(monkeypatch):
    def _must_not_query(*_args, **_kwargs):
        raise AssertionError("gateway queried private source without permission")

    from storage import local_market_store as store_module

    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        _must_not_query,
    )

    result = MarketDataGateway().get_or_fetch_market_snapshot(
        "NVDA",
        source_id="USER_IMPORTED",
        allow_user_imported=False,
    )

    assert result is None


def test_gateway_frozen_query_excludes_private_source_by_default(monkeypatch):
    calls = []

    def _capture(*_args, **kwargs):
        calls.append(kwargs)
        return None

    from storage import local_market_store as store_module

    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        _capture,
    )

    result = MarketDataGateway().get_or_fetch_market_snapshot(
        "NVDA",
        snapshot_id="private-snapshot-v1",
    )

    assert result is None
    assert calls
    assert calls[0]["include_user_imported"] is False


def test_gateway_frozen_query_allows_owner_private_source(monkeypatch):
    calls = []

    def _capture(*_args, **kwargs):
        calls.append(kwargs)
        return None

    from storage import local_market_store as store_module

    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        _capture,
    )

    result = MarketDataGateway().get_or_fetch_market_snapshot(
        "NVDA",
        snapshot_id="private-snapshot-v1",
        allow_user_imported=True,
    )

    assert result is None
    assert calls
    assert calls[0]["include_user_imported"] is True


def test_storage_layer_does_not_promote_explicit_private_source(monkeypatch):
    store = LocalMarketStore()

    def _must_not_open_session():
        raise AssertionError("private manifest lookup opened a database session")

    monkeypatch.setattr(store, "_open_session", _must_not_open_session)

    assert (
        store.lookup_manifest(
            "NVDA",
            source_id="USER_IMPORTED",
            include_user_imported=False,
        )
        is None
    )


@pytest.mark.parametrize("frozen_selector", ["dataset_version", "snapshot_id"])
def test_private_frozen_snapshot_is_hidden_without_permission(
    monkeypatch,
    tmp_path,
    frozen_selector,
):
    engine = create_engine("sqlite://")
    ParquetSnapshotManifest.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    (tmp_path / "private.parquet").write_bytes(b"private-market-sentinel")

    meta = resolve_bar_instrument_meta("NVDA")
    db = session_factory()
    try:
        db.add(
            ParquetSnapshotManifest(
                snapshot_id="private-snapshot-v1",
                dataset_version="private-dataset-v1",
                instrument_id=meta["instrument_id"],
                market=meta["market"],
                symbol=meta["canonical"],
                venue=meta["venue"],
                asset_type=meta["asset_type"],
                interval="1d",
                source_id="USER_IMPORTED",
                adjustment="raw",
                quote_currency=meta["quote_currency"],
                exchange_timezone=meta["exchange_timezone"],
                snapshot_sha256="0" * 64,
                row_count=1,
                bar_start_utc="2026-12-01T00:00:00Z",
                bar_end_utc="2026-12-01T23:59:59Z",
                available_at_utc="2026-12-02T00:00:00Z",
                fetched_at_utc="2026-12-02T00:00:00Z",
                quality="USER_IMPORTED",
                allow_formal_signals=False,
                is_latest=True,
                partition_files_json="[]",
                immutable_snapshot_relpath="private.parquet",
            )
        )
        db.commit()
    finally:
        db.close()

    store = LocalMarketStore()
    monkeypatch.setattr(store, "_open_session", session_factory)
    monkeypatch.setattr(store, "resolve_parquet_root", lambda: tmp_path)
    selector = {
        frozen_selector: (
            "private-dataset-v1"
            if frozen_selector == "dataset_version"
            else "private-snapshot-v1"
        )
    }

    assert (
        store.lookup_manifest(
            "NVDA",
            include_user_imported=False,
            **selector,
        )
        is None
    )
    owner_manifest = store.lookup_manifest(
        "NVDA",
        include_user_imported=True,
        **selector,
    )
    assert owner_manifest is not None
    assert owner_manifest["source_id"] == "USER_IMPORTED"


def test_query_snapshot_propagates_private_access_denial(monkeypatch):
    store = LocalMarketStore()
    calls = []

    def _capture_lookup(*_args, **kwargs):
        calls.append(kwargs)
        return None

    monkeypatch.setattr(store, "lookup_manifest", _capture_lookup)

    assert (
        store.query_snapshot(
            "NVDA",
            source_id="USER_IMPORTED",
            include_user_imported=False,
        )
        is None
    )
    assert calls
    assert calls[0]["include_user_imported"] is False


def test_anonymous_legacy_backtest_rejects_private_source():
    with pytest.raises(HTTPException) as exc:
        backtest_api.run_backtest(
            _request(private=False),
            {"symbol": "NVDA", "source_id": "USER_IMPORTED"},
        )

    assert exc.value.status_code == 403


def test_hosted_anonymous_routes_enforce_private_market_boundary(monkeypatch):
    secret = "{{SECRET_qp38pmkt}}"
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", secret)
    client = TestClient(app)
    public_headers = {"X-QuantPilot-Service-Secret": secret}

    snapshot = client.get(
        "/api/market/snapshots/NVDA?source_id=USER_IMPORTED",
        headers=public_headers,
    )
    backtest = client.post(
        "/api/backtest/run",
        headers=public_headers,
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "source_id": "USER_IMPORTED",
        },
    )

    assert snapshot.status_code == 403
    assert backtest.status_code == 403
