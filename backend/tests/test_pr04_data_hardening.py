"""Offline regression cases for PIT, factor backfills and Yahoo batch admission."""

from datetime import datetime, timezone
from importlib import import_module
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import polars as pl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from data_gateway import providers
from data_gateway.gateway import MarketDataGateway
from data_gateway.faults import FAULT_RATE_LIMITED, classify_provider_fault
from data_gateway.pit_fundamentals import (
    apply_fundamentals_pit_guard, attach_pit_metadata, normalize_utc_iso, to_naive_utc, validate_as_of_utc,
)
from data_gateway.resilience import ProviderResilienceController
from factor_lab import merge_factor_panel_conserving
from models.market import FundamentalSnapshotRecord
from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import LocalMarketStore


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NaT, pd.NA, " NAN ", "None", "NaT", "null", ""])
def test_pit_missing_dates_are_json_null_and_never_a_cutoff(missing):
    assert normalize_utc_iso(missing) is None and to_naive_utc(missing) is None
    if missing is not None:
        with pytest.raises(ValueError, match="Invalid as_of_utc"):
            validate_as_of_utc(missing)
    snapshot = {
        "market": "us_equity", "sector": missing, "pe_ttm": missing, "net_income": 0,
        "available_at_utc": missing, "disclosed_at_utc": missing,
        "provenance": {"fetched_at": missing, "filing_date": missing},
        "annual_periods": [{"end": missing, "facts": {"revenue": {"filed": missing, "value": missing}}}],
    }
    out = json.loads(json.dumps(attach_pit_metadata(snapshot), allow_nan=False))
    assert out["disclosed_at_utc"] is out["available_at_utc"] is None
    assert out["sector"] is out["pe_ttm"] is None and out["net_income"] == 0
    assert out["provenance"]["filing_date"] is out["provenance"]["fetched_at"] is None
    assert out["annual_periods"] == [{"end": None, "facts": {"revenue": {"filed": None, "value": None}}}]
    assert snapshot["annual_periods"][0]["end"] is missing
    assert apply_fundamentals_pit_guard(snapshot, "2025-01-01")["net_income"] is None
    with_fetch = attach_pit_metadata(snapshot | {"provenance": {"fetched_at": "2025-01-02T10:00:00Z"}})
    assert with_fetch["available_at_utc"] is None
    assert apply_fundamentals_pit_guard(with_fetch, "2025-01-01")["net_income"] is None


def test_pit_sql_boundary_preserves_nulls_and_real_zero(monkeypatch):
    gateway = import_module("data_gateway.gateway")
    engine = create_engine("sqlite://")
    FundamentalSnapshotRecord.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(gateway, "SessionLocal", sessions)
    monkeypatch.setattr(gateway, "ensure_market_tables", lambda: None)
    payload = {
        "canonical_symbol": "AAPL", "sector": "nan", "market_cap": 0, "industry": pd.NA,
        "available_at_utc": "null", "disclosed_at_utc": pd.NaT, "provenance": {"fetched_at": float("nan")},
    }
    MarketDataGateway()._upsert_fundamentals_to_db(payload)
    with sessions() as db:
        record = db.get(FundamentalSnapshotRecord, "AAPL")
        assert record.disclosed_at_utc is record.available_at_utc is None
        assert record.sector is record.industry is None and record.market_cap == 0
        assert record.fetched_at is not None
    engine.dispose()


def test_partial_backfill_conserves_union_and_skipped_warmup_rows():
    keys = ["date", "symbol"]
    old = pl.DataFrame({"date": [1, 1, 2, 2], "symbol": ["A", "B", "A", "B"], "factor": [1., 2., 3., 4.]})
    incoming = pl.DataFrame({"symbol": ["A", "C"], "date": [1, 2], "factor": [10., 5.]})
    merged = merge_factor_panel_conserving(old, incoming, keys)
    assert merged.sort(keys).rows() == [(1, "A", 10.), (1, "B", 2.), (2, "A", 3.), (2, "B", 4.), (2, "C", 5.)]
    assert old["factor"].to_list() == [1., 2., 3., 4.]
    assert merge_factor_panel_conserving(old, pl.DataFrame(), keys).equals(old)
    assert merge_factor_panel_conserving(old, incoming.head(0), keys).equals(old)
    assert merge_factor_panel_conserving(pl.DataFrame(), incoming, keys).equals(incoming)
    assert merge_factor_panel_conserving(merged, incoming, keys).equals(merged)


def test_factor_ambiguous_keys_are_rejected_instead_of_losing_rows():
    panel = pl.DataFrame({"date": [1, 1], "symbol": ["A", "B"], "factor": [1., 2.]})
    for keys in ([], ["date"], ["symbol", "symbol"], ["missing"]):
        with pytest.raises(ValueError):
            merge_factor_panel_conserving(panel, panel, keys)
    for invalid in (panel[[0, 0]], panel.with_columns(symbol=pl.lit(None)), panel.drop("factor")):
        with pytest.raises(ValueError):
            merge_factor_panel_conserving(panel, invalid, ["date", "symbol"])
    with pytest.raises(ValueError, match="column type"):
        merge_factor_panel_conserving(panel, panel.head(1).cast({"factor": pl.String}), ["date", "symbol"])


@pytest.mark.parametrize("signal", ["HTTP 429", "YFRateLimitError", "Too Many Requests", "rate limit"])
def test_limit_signal_reaches_health_and_cooldown(signal):
    assert classify_provider_fault(signal) == FAULT_RATE_LIMITED
    controller = ProviderResilienceController()
    controller.record_failure("yfinance", signal)
    assert controller.is_in_cooldown("yfinance")
    assert not MarketDataGateway._is_authoritative_not_found_error(f"404 {signal}")


def test_rate_limit_exception_metadata_without_message():
    class YFRateLimitError(Exception):
        pass

    assert classify_provider_fault(YFRateLimitError()) == FAULT_RATE_LIMITED
    exc = RuntimeError("upstream refused")
    exc.response = SimpleNamespace(status_code=429)
    assert classify_provider_fault(exc) == FAULT_RATE_LIMITED


def test_yahoo_retries_only_missing_symbols_with_one_jittered_delay_per_round(monkeypatch):
    calls, delays = [], []
    good = pd.DataFrame(
        {"Open": [10], "High": [11], "Low": [9], "Close": [10], "Volume": [100]},
        index=pd.DatetimeIndex(["2025-01-02 09:30"], tz="America/New_York"),
    )
    empty = good.head(0)
    nulls = good.astype(float) * float("nan")
    nulls["Dividends"] = 0
    replies = {
        "AAPL": [good],
        "MSFT": [empty, good],
        "NVDA": [RuntimeError("YFRateLimitError"), RuntimeError("429 Too Many Requests"), good],
        "TSLA": [nulls, nulls, nulls],
    }

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, **kwargs):
            calls.append(self.symbol)
            assert kwargs["raise_errors"] and not kwargs["auto_adjust"] and not kwargs["prepost"]
            result = replies[self.symbol].pop(0)
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(providers, "_get_yf", lambda: SimpleNamespace(Ticker=Ticker))
    monkeypatch.setattr(providers, "time", SimpleNamespace(sleep=delays.append))
    monkeypatch.setattr(providers.random, "uniform", lambda low, high: (low + high) / 2)
    result = providers.fetch_yfinance_raw_batch(
        [*replies, "AAPL"], period="5d", interval="1d", now_utc=datetime(2025, 1, 4, tzinfo=timezone.utc),
    )
    assert calls == ["AAPL", "MSFT", "NVDA", "TSLA", "MSFT", "NVDA", "TSLA", "NVDA", "TSLA"]
    assert delays == [2.5, 5.0]
    assert all(result[symbol].bars for symbol in ("AAPL", "MSFT", "NVDA"))
    assert result["TSLA"].startswith("EMPTY_RESPONSE")
    assert all(not queue for queue in replies.values())


def test_yahoo_zero_bars_never_count_as_success(monkeypatch):
    delays = []
    monkeypatch.setattr(providers, "time", SimpleNamespace(sleep=delays.append))
    monkeypatch.setattr(providers.random, "uniform", lambda low, high: low)
    monkeypatch.setattr(providers, "fetch_yfinance_raw_bars", lambda *a, **kw: providers.BarFetchResult([], "yfinance", "raw"))
    result = providers.fetch_yfinance_raw_batch(["SPY"], period="5d", interval="60m")
    assert result["SPY"].startswith("EMPTY_RESPONSE")
    assert delays == [0.5, 1.0]


def test_hydrator_commits_only_successful_timeframes_and_reports_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    hydrator = import_module("hydrate_local_research_lake")
    engine = create_engine("sqlite://")
    FundamentalSnapshotRecord.__table__.create(engine)
    ParquetSnapshotManifest.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=tmp_path / "lake")
    store._open_session = sessions
    monkeypatch.setattr("storage.local_market_store.local_market_store", store)
    monkeypatch.setattr("database.SessionLocal", sessions)
    monkeypatch.setattr("database.ensure_market_tables", lambda: None)
    calls = []
    row = {"date": "2025-01-02", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 100}
    store.commit_bars(symbol="MSFT", raw_bars=[row], interval="1h", source_id="yfinance")

    def fetch(ident, *, period, interval, now_utc):
        calls.append((ident["canonical"], interval))
        if ident["canonical"] == "MSFT":
            return providers.BarFetchResult([], "yfinance", "raw")
        return providers.BarFetchResult([row], "yfinance", "raw")

    monkeypatch.setattr(providers, "fetch_yfinance_raw_bars", fetch)
    monkeypatch.setattr(providers, "time", SimpleNamespace(sleep=lambda _: None))
    code = hydrator.main(["--symbols", "AAPL,MSFT", "--intervals", "1d,1h", "--skip-sec", "--json", "--strict"])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    aapl, msft = report["market_results"]
    assert aapl["intervals"]["1d"]["status"] == aapl["intervals"]["1h"]["status"] == "OK"
    assert msft["intervals"]["1d"]["status"] == "FAILED"
    assert msft["intervals"]["1h"]["status"] == "SKIPPED_EXISTING"
    assert calls == [("AAPL", "1d"), *[("MSFT", "1d")] * 3, ("AAPL", "60m")]
    assert store.lookup_manifest("MSFT", interval="1d") is None
    assert store.lookup_manifest("MSFT", interval="1h")["row_count"] == 1
    assert report["storage_inventory"]["total_file_count"] == 3
    engine.dispose()
