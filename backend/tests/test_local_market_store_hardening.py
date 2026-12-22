"""Real isolated SQLite and Parquet files, including cross-year replacement failures."""

from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import InvalidDatasetSchemaError, LocalMarketStore


def bar(day="2025-01-02", **changes):
    return dict(date=day, open=10, high=12, low=9, close=11, volume=100) | changes


@pytest.fixture
def store(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'manifest.db'}")
    ParquetSnapshotManifest.__table__.create(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "lake")
    store._open_session = sessionmaker(bind=engine)
    store.commit_bars(symbol="AAPL", raw_bars=[bar("2024-12-31"), bar()])
    try:
        yield store
    finally:
        engine.dispose()


def _files(root: Path):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob("*") if f.is_file()}


@pytest.mark.parametrize("rows,reason", [
    ([], "Zero valid"),
    ([bar(open=float("nan"), high=float("nan"), low=float("nan"), close=float("nan"))], "non-finite"),
    ([bar("2024-12-31", close=10), bar(high=float("inf"))], "non-finite high"),
    ([bar(volume=-1)], "volume"),
    ([bar(volume=float("nan"))], "non-finite volume"),
    ([bar(volume=None)], "missing volume"),
    ([bar(open="oops")], "non-numeric open"),
    ([bar(low=0)], "strictly positive"),
    ([bar(high=8)], "candle range"),
    ([bar(high=10)], "candle range"),
    ([bar(low=11)], "candle range"),
    ([bar(), bar(close=10)], "duplicate timestamp"),
    ([bar(), bar("2025-01-02T17:00:00Z")], "duplicate timestamp"),
    ([bar(), bar("2025-02-30")], "invalid timestamp"),
    ([bar(bar_end_utc="2025-02-30T12:00:00Z")], "Invalid timestamp"),
    ([bar(available_at_utc="2025-01-02")], "Invalid timestamp"),
    ([bar(), bar(0)], "invalid timestamp"),
    ([bar(), bar("bad", bar_start_utc="2025-01-03T15:00:00Z")], "invalid timestamp"),
    ([bar(), None], "OHLCV record"),
])
@pytest.mark.parametrize("mode", ["merge", "replace"])
def test_reject_batch_before_any_disk_or_manifest_change(store, tmp_path, rows, reason, mode, monkeypatch):
    before = _files(tmp_path)
    assert (tmp_path / "manifest.db").stat().st_size and len(list(tmp_path.rglob("year=*.parquet"))) == 2
    monkeypatch.setattr(store, "_open_session", lambda: pytest.fail("invalid batch reached manifest"))
    with pytest.raises(InvalidDatasetSchemaError, match=reason):
        store.commit_bars(symbol="AAPL", raw_bars=rows, mode=mode)
    assert _files(tmp_path) == before


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NaT, pd.NA, "nan", "None", "NaT", " null ", ""])
def test_no_fake_dates_in_parquet_or_manifest(store, tmp_path, missing):
    before = _files(tmp_path)
    _, rows = store.enrich_bars([bar()], symbol="AAPL")
    for field in ("date", "session_date", "bar_start_utc", "bar_end_utc", "available_at_utc", "fetched_at_utc"):
        with pytest.raises(InvalidDatasetSchemaError, match="timestamp"):
            store.commit_bars(symbol="AAPL", raw_bars=[bar() | {field: missing}], mode="replace")
        with pytest.raises(InvalidDatasetSchemaError, match="timestamp"):
            store.write_immutable_snapshot_copy("invalid.parquet", [rows[0] | {field: missing}])
    if missing is not None:
        with pytest.raises(InvalidDatasetSchemaError, match="timestamp"):
            store.commit_bars(symbol="AAPL", raw_bars=[bar()], fetched_at_utc=missing)
    assert _files(tmp_path) == before


def test_intraday_duplicate_after_timezone_normalization(store, tmp_path):
    before = _files(tmp_path)
    with pytest.raises(InvalidDatasetSchemaError, match="duplicate timestamp"):
        store.commit_bars(symbol="AAPL", interval="1h", raw_bars=[
            bar("2025-01-02T09:30:00-05:00"), bar("2025-01-02T14:30:00Z"),
        ])
    assert _files(tmp_path) == before


def test_failed_replace_preserves_omitted_year_and_cleans_temps(store, tmp_path, monkeypatch):
    before = _files(tmp_path)
    write = store._atomic_write_parquet

    def fail_archive(path, rows):
        if "_snapshots" in path.parts:
            raise OSError("archive unavailable")
        write(path, rows)

    monkeypatch.setattr(store, "_atomic_write_parquet", fail_archive)
    with pytest.raises(OSError, match="archive unavailable"):
        store.commit_bars(symbol="AAPL", raw_bars=[bar(close=10)], mode="replace")
    assert _files(tmp_path) == before


def test_partial_parquet_write_never_leaves_temp_or_backup(store, tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    before = _files(tmp_path)

    def fail_mid_write(table, output, **kwargs):
        output.write(b"partial")
        raise OSError("short write")

    monkeypatch.setattr(pq, "write_table", fail_mid_write)
    with pytest.raises(OSError, match="short write"):
        store.commit_bars(symbol="AAPL", raw_bars=[bar(close=10)], mode="replace")
    assert _files(tmp_path) == before
