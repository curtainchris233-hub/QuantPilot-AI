"""QP-038 storage truth: no silent row loss and no partial historical snapshots."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import InvalidDatasetSchemaError, LocalMarketStore


def _bar(day: date, price: float = 100.0, volume: float = 1_000.0) -> dict[str, object]:
    return {
        "date": day.isoformat(),
        "open": price,
        "high": price + 1.0,
        "low": price - 1.0,
        "close": price + 0.5,
        "volume": volume,
    }


def _isolated_store(monkeypatch, tmp_path) -> LocalMarketStore:
    engine = create_engine("sqlite://")
    ParquetSnapshotManifest.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    store = LocalMarketStore(explicit_root=tmp_path)
    monkeypatch.setattr(store, "_open_session", session_factory)
    return store


def test_commit_reports_partial_and_persists_only_accepted_rows(monkeypatch, tmp_path):
    store = _isolated_store(monkeypatch, tmp_path)
    valid = _bar(date(2025, 1, 2))
    duplicate = dict(valid)
    invalid = _bar(date(2025, 1, 3))
    invalid["high"] = 1.0
    invalid["low"] = 200.0
    future = _bar(date(2099, 1, 2))

    result = store.commit_snapshot(
        symbol="AAPL",
        raw_bars=[valid, duplicate, invalid, future],
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    assert result["validation_status"] == "PARTIAL"
    assert result["source_row_count"] == 4
    assert result["accepted_row_count"] == 1
    assert result["rejected_row_count"] == 3
    assert {item["code"] for item in result["rejections"]} == {
        "DUPLICATE_TIMESTAMP",
        "INVALID_PRICE_RANGE",
        "FUTURE_BAR",
    }

    snapshot = store.query_snapshot(
        "AAPL",
        source_id="USER_IMPORTED",
        include_user_imported=True,
    )
    assert snapshot is not None
    assert snapshot["row_count"] == 1
    assert snapshot["bars"][0]["session_date"] == "2025-01-02"


def test_commit_rejects_batch_when_every_row_is_invalid(monkeypatch, tmp_path):
    store = _isolated_store(monkeypatch, tmp_path)
    invalid = _bar(date(2025, 1, 2))
    invalid["close"] = -1.0

    with pytest.raises(InvalidDatasetSchemaError) as exc_info:
        store.commit_snapshot(
            symbol="AAPL",
            raw_bars=[invalid],
            source_id="USER_IMPORTED",
            adjustment="raw",
        )

    assert any(
        "Row 1" in message and "INVALID_PRICE_RANGE" in message
        for message in exc_info.value.errors
    )


def test_historical_revision_keeps_all_prior_closed_bars(monkeypatch, tmp_path):
    store = _isolated_store(monkeypatch, tmp_path)
    first_day = date(2025, 1, 2)
    second_day = first_day + timedelta(days=1)
    store.commit_snapshot(
        symbol="AAPL",
        raw_bars=[_bar(first_day), _bar(second_day, price=101.0)],
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    revised = _bar(second_day, price=151.0)
    second = store.commit_snapshot(
        symbol="AAPL",
        raw_bars=[revised],
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    assert second["row_count"] == 2
    snapshot = store.query_snapshot(
        "AAPL",
        source_id="USER_IMPORTED",
        include_user_imported=True,
    )
    assert snapshot is not None
    assert snapshot["row_count"] == 2
    assert [bar["session_date"] for bar in snapshot["bars"]] == [
        "2025-01-02",
        "2025-01-03",
    ]
    assert snapshot["bars"][1]["close"] == 151.5


def test_csv_import_rejects_future_rows(monkeypatch, tmp_path):
    store = _isolated_store(monkeypatch, tmp_path)
    csv_payload = (
        "date,open,high,low,close,volume\n"
        "2099-01-02,100,101,99,100.5,1000\n"
    ).encode()

    with pytest.raises(InvalidDatasetSchemaError) as exc_info:
        store.import_dataset_bytes(
            symbol="AAPL",
            raw_bytes=csv_payload,
            fmt="csv",
        )

    assert any("future bar" in message.lower() for message in exc_info.value.errors)
