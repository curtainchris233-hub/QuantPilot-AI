"""QuantPilot AI 2.0 Phase 1-2 verification suite:
- ADR-06: DuckDB retirement -> Pure Polars 2.2 in local_market_store.py, parquet_lake.py, quantpilot_local.spec
- ADR-06: LocalMarketStore.scan_symbols_chunked() & get_storage_inventory()
- ADR-05 & Directive 3: Tiered Market Data Quality Contracts, Zero-Silent-Downgrade CapabilityGateError, Protocols
- Gateway Hygiene: Stooq auto-chain removal, Tencent A-share x100 lot->share guard, FRED non-training tags
"""

from __future__ import annotations

import ast
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence
from unittest.mock import patch

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from data_gateway.contracts import (
    CapabilityGateError,
    DataCapabilityRequirement,
    DataQualityCapabilities,
    EquityTickEvent,
    HistoricalBarAdapter,
    OptionContractQuote,
    OptionsChainAndTickAdapter,
    OrderBookLevel,
    OrderBookSnapshot,
    OrderflowDepthAdapter,
    RealtimeEquityStreamAdapter,
    get_provider_capabilities,
    get_provider_capability_catalog,
    list_provider_capability_catalog,
    require_capabilities,
)
from data_gateway.gateway import (
    MarketDataGateway,
    RETIRED_AUTO_PROVIDERS,
    detect_tencent_volume_unit_anomaly,
    normalize_tencent_a_share_bars,
    tag_fred_macro_compliance,
)
from data_gateway.symbols import resolve_symbol_identity
from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import BAR_PARQUET_ARROW_SCHEMA, LocalMarketStore
from storage.parquet_lake import ParquetLake, normalize_bars_to_panel_df
from storage.r2_client import R2StorageClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_isolated_store(tmp_path: Path) -> LocalMarketStore:
    """Create a LocalMarketStore backed by an isolated tmp Parquet dir + isolated SQLite DB."""
    db_path = tmp_path / "manifest_test.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ParquetSnapshotManifest.__table__.create(bind=eng, checkfirst=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    store._open_session = staticmethod(lambda: session_factory())  # type: ignore[method-assign]
    return store


def _daily_bars_for_dates(dates: Sequence[date], start_price: float = 100.0) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    px = float(start_price)
    for idx, d in enumerate(dates):
        o = round(px + idx * 0.5, 4)
        c = round(o + 0.35, 4)
        h = round(max(o, c) + 0.6, 4)
        l = round(min(o, c) - 0.5, 4)
        rows.append(
            {
                "date": d.isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 1_000_000.0 + idx * 1000.0,
                "closed": True,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# 1. ADR-06 Static AST Guards: Zero DuckDB Imports + Spec Hygiene
# ---------------------------------------------------------------------------


def test_zero_duckdb_imports_in_storage_modules() -> None:
    for rel in ("storage/local_market_store.py", "storage/parquet_lake.py"):
        path = BACKEND_ROOT / rel
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))

        imported_roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])

        assert "duckdb" not in imported_roots, f"Forbidden duckdb import found in {rel}"
        assert "_duckdb_select" not in src, f"Stale _duckdb_select reference found in {rel}"
        assert "polars" in imported_roots, f"Expected polars import in {rel}"


def test_adr06_duckdb_erased_from_manifests_and_all_backend_production_code() -> None:
    """ADR-06 hard lock: zero DuckDB dependency declarations and zero production Python imports."""
    for manifest_name in ("pyproject.toml", "requirements.txt", "requirements.lock"):
        manifest_path = BACKEND_ROOT / manifest_name
        assert manifest_path.is_file(), f"Missing backend manifest: {manifest_path}"
        content_lower = manifest_path.read_text(encoding="utf-8").lower()
        assert "duckdb" not in content_lower, f"Retired dependency 'duckdb' still appears in backend/{manifest_name}"

    skip_dirs = {"tests", ".venv", "__pycache__", "build", "dist"}
    offenders: List[str] = []
    for py_file in sorted(BACKEND_ROOT.rglob("*.py")):
        rel_parts = py_file.relative_to(BACKEND_ROOT).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "duckdb" or alias.name.startswith("duckdb."):
                        offenders.append(f"{py_file.relative_to(BACKEND_ROOT).as_posix()}:{node.lineno}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "duckdb" or node.module.startswith("duckdb."):
                    offenders.append(f"{py_file.relative_to(BACKEND_ROOT).as_posix()}:{node.lineno}")
    assert offenders == [], f"Forbidden duckdb import(s) found in backend production modules: {offenders}"


def test_quantpilot_local_spec_excludes_retired_and_keeps_core_packages() -> None:
    spec_path = BACKEND_ROOT / "quantpilot_local.spec"
    src = spec_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(spec_path))

    excludes_list: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Analysis":
            for kw in node.keywords:
                if kw.arg == "excludes" and isinstance(kw.value, ast.List):
                    excludes_list = [
                        elt.value
                        for elt in kw.value.elts
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                    ]

    for retired in ("duckdb", "plotly", "PIL", "Pillow", "botocore", "boto3", "psycopg2", "redis", "quantstats", "ta", "opentelemetry.sdk"):
        assert retired in excludes_list, f"{retired} must be in quantpilot_local.spec excludes"

    assert "opentelemetry" not in excludes_list and "opentelemetry.api" not in excludes_list
    for must_keep in ("lxml", "polars", "pyarrow", "skfolio", "cvxpy", "clarabel", "lightgbm"):
        assert must_keep not in excludes_list, f"{must_keep} must NOT be excluded in quantpilot_local.spec"
        assert f'"{must_keep}"' in src, f"{must_keep} must be explicitly kept in quantpilot_local.spec"


# ---------------------------------------------------------------------------
# 2. ADR-06 Pure Polars Parity, Edge Cases, Chunked Scan & Storage Inventory
# ---------------------------------------------------------------------------


def test_polars_local_market_store_read_write_filtering_and_edge_cases(tmp_path: Path) -> None:
    store = _make_isolated_store(tmp_path)
    dates = [
        date(2025, 12, 29),
        date(2025, 12, 30),
        date(2025, 12, 31),
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 6),
    ]
    bars = _daily_bars_for_dates(dates, start_price=120.0)
    meta = store.commit_snapshot(
        symbol="NVDA",
        raw_bars=bars,
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        fetched_at_utc="2026-01-07T00:00:00Z",
    )
    assert meta["row_count"] == len(dates)
    assert len(meta["partition_files"]) == 2  # year=2025 and year=2026

    # Date filtering + projection + exact column ordering
    sliced = store.query_snapshot(
        "NVDA",
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        start="2025-12-30",
        end="2026-01-05",
        columns=["session_date", "close", "volume"],
    )
    assert sliced is not None
    assert sliced["row_count"] == 4
    assert [b["session_date"] for b in sliced["bars"]] == [
        "2025-12-30",
        "2025-12-31",
        "2026-01-02",
        "2026-01-05",
    ]
    assert list(sliced["bars"][0].keys()) == ["session_date", "close", "volume"]

    # Limit / offset support on _polars_select & query_snapshot
    paged = store.query_snapshot(
        "NVDA",
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        limit=2,
        offset=2,
        columns=["session_date", "close"],
    )
    assert paged is not None
    assert [b["session_date"] for b in paged["bars"]] == ["2025-12-31", "2026-01-02"]

    # Empty date window returns 0 rows cleanly
    empty_win = store.query_snapshot(
        "NVDA",
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        start="2024-01-01",
        end="2024-01-31",
    )
    assert empty_win is not None
    assert empty_win["bars"] == []

    # Edge case: genuinely empty 0-row Parquet file + missing column resilience
    empty_pq = tmp_path / "empty_bars.parquet"
    empty_tbl = pa.Table.from_arrays(
        [pa.array([], type=f.type) for f in BAR_PARQUET_ARROW_SCHEMA],
        schema=BAR_PARQUET_ARROW_SCHEMA,
    )
    pq.write_table(empty_tbl, empty_pq)
    assert store._polars_select([empty_pq]) == []

    partial_pq = tmp_path / "partial_cols.parquet"
    partial_tbl = pa.table(
        {
            "session_date": ["2026-01-02"],
            "bar_start_utc": ["2026-01-02T14:30:00Z"],
            "date": ["2026-01-02"],
            "close": [150.25],
        }
    )
    pq.write_table(partial_tbl, partial_pq)
    partial_rows = store._polars_select([partial_pq], columns=["session_date", "close", "venue"])
    assert partial_rows == [{"session_date": "2026-01-02", "close": 150.25, "venue": None}]


def test_polars_parquet_lake_parity(tmp_path: Path) -> None:
    r2 = R2StorageClient(local_root=tmp_path / "r2_polars")
    lake = ParquetLake(storage=r2)
    dates = [date(2026, 1, 2) + timedelta(days=i) for i in range(10)]
    panel = normalize_bars_to_panel_df(
        {
            "AAPL": _daily_bars_for_dates(dates, 190.0),
            "MSFT": _daily_bars_for_dates(dates, 420.0),
        }
    )
    write_meta = lake.write_panel(panel, merge_existing=False)
    assert write_meta["rows"] == 20
    assert write_meta["symbols_count"] == 2

    df = lake.query_panel(
        symbols=["AAPL"],
        start_date="2026-01-05",
        end_date="2026-01-09",
        columns=["date", "symbol", "close"],
        limit=3,
        offset=1,
    )
    assert list(df.columns) == ["date", "symbol", "close"]
    assert list(df["date"]) == ["2026-01-06", "2026-01-07", "2026-01-08"]
    assert set(df["symbol"]) == {"AAPL"}

    summary = lake.panel_summary()
    assert summary["available"] is True
    assert summary["rows"] == 20
    assert summary["symbols_count"] == 2
    assert summary["date_min"] == "2026-01-02"
    assert summary["date_max"] == "2026-01-11"


def test_local_market_store_scan_symbols_chunked_and_inventory(tmp_path: Path) -> None:
    store = _make_isolated_store(tmp_path)

    # US equity AAPL with an intentional 2-trading-day gap (missing Wed 2026-01-07 & Thu 2026-01-08)
    us_gap_dates = [
        date(2026, 1, 2),  # Fri
        date(2026, 1, 5),  # Mon
        date(2026, 1, 6),  # Tue
        # Missing Wed Jan 7, Thu Jan 8 (2 US trading days!)
        date(2026, 1, 9),  # Fri
        date(2026, 1, 12),  # Mon (Sat/Sun weekend is NOT a gap!)
    ]
    us_clean_dates = [
        date(2026, 1, 2),
        date(2026, 1, 5),
        date(2026, 1, 6),
        date(2026, 1, 7),
        date(2026, 1, 8),
        date(2026, 1, 9),
    ]
    crypto_gap_dates = [
        date(2026, 1, 1),
        date(2026, 1, 2),
        # Missing Jan 3 (24x7 market)
        date(2026, 1, 4),
        date(2026, 1, 5),
    ]

    store.commit_snapshot(
        symbol="AAPL",
        raw_bars=_daily_bars_for_dates(us_gap_dates, 220.0),
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        fetched_at_utc="2026-01-13T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="MSFT",
        raw_bars=_daily_bars_for_dates(us_clean_dates, 430.0),
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        fetched_at_utc="2026-01-13T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="NVDA",
        raw_bars=_daily_bars_for_dates(us_clean_dates, 135.0),
        interval="1d",
        source_id="yfinance",
        adjustment="raw",
        fetched_at_utc="2026-01-13T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="BTC-USDT",
        raw_bars=_daily_bars_for_dates(crypto_gap_dates, 92000.0),
        interval="1d",
        source_id="binance_vision",
        adjustment="raw",
        fetched_at_utc="2026-01-13T00:00:00Z",
    )

    # Chunked scan: 5 symbols (4 present + 1 missing) with chunk_size=2 -> 3 chunks
    chunks = list(
        store.scan_symbols_chunked(
            ["AAPL", "MSFT", "NVDA", "BTC-USDT", "NOSUCHSYM"],
            timeframe="1d",
            chunk_size=2,
            columns=["symbol", "session_date", "close"],
        )
    )
    assert len(chunks) == 3
    assert [len(c["symbols_requested"]) for c in chunks] == [2, 2, 1]
    assert chunks[0]["symbols_found"] == ["AAPL", "MSFT"]
    assert len(chunks[0]["bars_by_symbol"]["AAPL"]) == 5
    assert len(chunks[0]["bars_by_symbol"]["MSFT"]) == 6
    assert chunks[1]["symbols_found"] == ["NVDA", "BTC-USDT"]
    assert chunks[2]["symbols_found"] == []
    assert chunks[2]["missing_symbols"] == ["NOSUCHSYM"]

    # Polars DataFrame mode + chunk_size clamping to <=100
    pl_chunks = list(
        store.scan_symbols_chunked(
            ["AAPL", "MSFT"],
            timeframe="1d",
            chunk_size=500,
            as_polars=True,
        )
    )
    assert len(pl_chunks) == 1
    assert pl_chunks[0]["chunk_size"] == LocalMarketStore.MAX_SCAN_CHUNK_SIZE
    assert isinstance(pl_chunks[0]["frame"], pl.DataFrame)
    assert pl_chunks[0]["frame"].height == 11

    with pytest.raises(ValueError, match="chunk_size"):
        list(store.scan_symbols_chunked(["AAPL"], timeframe="1d", chunk_size=0))

    # Real disk storage inventory grouped by (market, timeframe) with missing-day gap detection
    inv = store.get_storage_inventory()
    assert inv["engine"] == "polars"
    assert inv["total_file_count"] == 4
    assert inv["total_bytes"] > 0
    assert inv["total_symbols"] == 4
    assert inv["archive_file_count"] == 4
    assert inv["archive_total_bytes"] > 0

    by_bucket = {(g["market"], g["timeframe"]): g for g in inv["groups"]}
    assert ("US", "1d") in by_bucket
    assert ("CRYPTO", "1d") in by_bucket

    us_grp = by_bucket[("US", "1d")]
    assert us_grp["file_count"] == 3
    assert us_grp["symbol_count"] == 3
    assert us_grp["date_range"] == {"start": "2026-01-02", "end": "2026-01-12"}
    assert us_grp["missing_day_gap_count"] == 1
    assert us_grp["missing_day_gaps"][0]["symbol"] == "AAPL"
    assert us_grp["missing_day_gaps"][0]["start_date"] == "2026-01-07"
    assert us_grp["missing_day_gaps"][0]["end_date"] == "2026-01-08"
    assert us_grp["missing_day_gaps"][0]["missing_days"] == 2

    crypto_grp = by_bucket[("CRYPTO", "1d")]
    assert crypto_grp["file_count"] == 1
    assert crypto_grp["symbol_count"] == 1
    assert crypto_grp["missing_day_gap_count"] == 1
    assert crypto_grp["missing_day_gaps"][0]["start_date"] == "2026-01-03"
    assert crypto_grp["missing_day_gaps"][0]["missing_days"] == 1


# ---------------------------------------------------------------------------
# 3. ADR-05 Tiered Data Quality Contracts & Zero-Silent-Downgrade Gate
# ---------------------------------------------------------------------------


def test_provider_capability_catalog_tier0_and_prewired_tier1() -> None:
    catalog = get_provider_capability_catalog()
    expected_tier0 = {
        "yfinance",
        "alpaca_free_iex",
        "sec_edgar_pit",
        "us_treasury_cboe",
        "binance_vision_16us",
        "coinbase_public",
        "fred_research_only",
    }
    expected_tier1 = {
        "us_sip_realtime",
        "opra_options_ticks",
        "nasdaq_itch_l2_orderflow",
    }
    assert expected_tier0.issubset(catalog.keys())
    assert expected_tier1.issubset(catalog.keys())

    for pid in expected_tier0:
        cap = catalog[pid]
        assert cap.active_in_tier0 is True
        assert cap.status == "ACTIVE_TIER0"

    assert catalog["fred_research_only"].ai_training_allowed is False
    assert catalog["fred_research_only"].copyright_class == "THIRD_PARTY_RESTRICTED"

    for pid in expected_tier1:
        cap = catalog[pid]
        assert cap.active_in_tier0 is False
        assert cap.status == "PREWIRED_NOT_PURCHASED"
        assert "$0/月" in cap.cost_note
        assert cap.exchange_entitlement_required is True
        assert len(cap.exchange_entitlements) >= 1
        assert len(cap.licensing_notes) > 20

    serialized = list_provider_capability_catalog()
    assert len(serialized) == len(catalog)
    assert get_provider_capabilities("us_sip_realtime") == catalog["us_sip_realtime"]


def test_capability_gate_blocks_tier0_and_passes_tier1() -> None:
    catalog = get_provider_capability_catalog()
    yf_caps = catalog["yfinance"]
    alpaca_caps = catalog["alpaca_free_iex"]
    fred_caps = catalog["fred_research_only"]

    sip_req = DataCapabilityRequirement(
        min_tape_scope="SIP",
        min_latency_class="REALTIME_EXCHANGE",
        feature_name="us_sip_breakout_monitor",
    )
    opra_req = DataCapabilityRequirement(
        min_options_coverage="OPRA_LIVE_TICKS",
        feature_name="opra_sweep_detector",
    )
    l2_req = DataCapabilityRequirement(
        min_orderflow_fidelity="L2_MBP10",
        feature_name="orderbook_imbalance",
    )
    ai_req = DataCapabilityRequirement(
        require_ai_training_allowed=True,
        feature_name="ml_macro_feature_training",
    )

    # Tier 0 MUST be blocked with CapabilityGateError (Zero Silent Downgrade)
    for tier0_cap in (yf_caps, alpaca_caps):
        for req in (sip_req, opra_req, l2_req):
            with pytest.raises(CapabilityGateError) as exc_info:
                require_capabilities(tier0_cap, req)
            err = exc_info.value
            assert err.code == "DATA_CAPABILITY_UNSATISFIED"
            assert err.http_status == 422
            assert "预留接口未接入授权源" in str(err)
            assert err.to_dict()["code"] == "DATA_CAPABILITY_UNSATISFIED"

    # FRED MUST be blocked from AI / ML training pipelines
    with pytest.raises(CapabilityGateError) as fred_exc:
        require_capabilities(fred_caps, ai_req)
    assert fred_exc.value.code == "DATA_CAPABILITY_UNSATISFIED"
    assert "ai_training_allowed=False" in "; ".join(fred_exc.value.gaps)

    # Tier 1 licensed adapters MUST pass cleanly
    require_capabilities(catalog["us_sip_realtime"], sip_req)
    require_capabilities(catalog["opra_options_ticks"], opra_req)
    require_capabilities(catalog["nasdaq_itch_l2_orderflow"], l2_req)
    # Also verify §8.3 3-argument calling form & alias compatibility
    require_capabilities(
        catalog["us_sip_realtime"],
        "us_sip_stream",
        DataCapabilityRequirement(min_tape_scope="FULL_US_SIP", min_latency_class="REALTIME_SIP_OR_EXCHANGE"),
    )


def test_runtime_checkable_adapter_protocols() -> None:
    catalog = get_provider_capability_catalog()

    class _MockHistAdapter:
        def capabilities(self) -> DataQualityCapabilities:
            return catalog["alpaca_free_iex"]

        async def fetch_bars(self, instrument_id: str, interval: Any, start_utc: datetime, end_utc: datetime) -> List[Dict[str, Any]]:
            return []

    class _MockSipAdapter:
        def capabilities(self) -> DataQualityCapabilities:
            return catalog["us_sip_realtime"]

        async def subscribe_ticks(self, symbols: Sequence[str]) -> AsyncIterator[EquityTickEvent]:
            if False:  # pragma: no cover
                yield EquityTickEvent("US:NVDA", "NVDA", datetime.now(timezone.utc), datetime.now(timezone.utc), 127.5, 100.0, 127.49, 127.51, "SIP", "XNAS")

        async def unsubscribe(self, symbols: Sequence[str]) -> None:
            return None

    class _MockOpraAdapter:
        def capabilities(self) -> DataQualityCapabilities:
            return catalog["opra_options_ticks"]

        async def fetch_option_chain(self, underlying_symbol: str, as_of_utc: Optional[datetime] = None) -> List[OptionContractQuote]:
            return []

        async def stream_option_trades(self, underlying_symbols: Sequence[str]) -> AsyncIterator[OptionContractQuote]:
            if False:  # pragma: no cover
                yield OptionContractQuote("NVDA", "NVDA261218C00130000", "2026-12-18", 130.0, "C", datetime.now(timezone.utc), 4.1, 4.2, 4.15, 100, 500, 0.45, 0.5, 0.02, -0.05, 0.12, "OPRA_LIVE_TICKS")

    class _MockDepthAdapter:
        def capabilities(self) -> DataQualityCapabilities:
            return catalog["nasdaq_itch_l2_orderflow"]

        async def fetch_book_snapshot(self, instrument_id: str, depth_levels: int = 10) -> OrderBookSnapshot:
            now = datetime.now(timezone.utc)
            return OrderBookSnapshot(
                instrument_id=instrument_id,
                symbol="NVDA",
                event_ts_utc=now,
                received_ts_utc=now,
                bids=(OrderBookLevel(127.50, 500.0, 4),),
                asks=(OrderBookLevel(127.51, 400.0, 3),),
                fidelity="L2_MBP10",
                venue_scope="SINGLE_EXCHANGE:XNAS",
            )

        async def stream_depth_updates(self, instrument_ids: Sequence[str]) -> AsyncIterator[OrderBookSnapshot]:
            if False:  # pragma: no cover
                yield await self.fetch_book_snapshot("US:NVDA")

    assert isinstance(_MockHistAdapter(), HistoricalBarAdapter)
    assert isinstance(_MockSipAdapter(), RealtimeEquityStreamAdapter)
    assert isinstance(_MockOpraAdapter(), OptionsChainAndTickAdapter)
    assert isinstance(_MockDepthAdapter(), OrderflowDepthAdapter)


# ---------------------------------------------------------------------------
# 4. Gateway Hygiene: Stooq Removal, Tencent A-Share x100 Guard, FRED Tags
# ---------------------------------------------------------------------------


def test_gateway_stooq_removed_from_automatic_fallback_chains(monkeypatch: pytest.MonkeyPatch) -> None:
    gw = MarketDataGateway()
    assert "stooq" in RETIRED_AUTO_PROVIDERS
    assert "stooq" not in gw.sources
    for market, chain in gw.fallback_chains.items():
        assert "stooq" not in chain, f"stooq must be removed from fallback_chains[{market}]"

    # Default profile
    monkeypatch.delenv("QUANTPILOT_DATA_PROFILE", raising=False)
    for market in ("us_equity", "hk_equity", "a_share", "crypto"):
        eff = gw._effective_bar_providers(market) or []
        assert "stooq" not in eff

    # toolkits_v2 profile
    monkeypatch.setenv("QUANTPILOT_DATA_PROFILE", "toolkits_v2")
    assert "stooq" not in (gw._effective_bar_providers("us_equity") or [])

    nvda_ident = resolve_symbol_identity("NVDA")
    assert gw._provider_supports_symbol("stooq", nvda_ident) is False
    with pytest.raises(RuntimeError, match="anti-bot"):
        gw._fetch_stooq_bars(nvda_ident)


def test_gateway_tencent_a_share_volume_lots_to_shares_unit_guard() -> None:
    # Regular A-share 600519.SH: Tencent reports lots (手); must convert x100 -> shares (股)
    cn_ident = resolve_symbol_identity("600519.SH")
    raw_lots = [{"date": "2026-12-11", "open": 1530.0, "high": 1550.0, "low": 1525.0, "close": 1542.0, "volume": 49_685.0}]
    converted = normalize_tencent_a_share_bars(raw_lots, cn_ident, raw_unit="lots")
    assert converted[0]["volume"] == pytest.approx(4_968_500.0)
    assert converted[0]["volume_unit"] == "shares"

    # Idempotency guard: re-running normalization on share-tagged bars must NOT double-multiply
    re_converted = normalize_tencent_a_share_bars(converted, cn_ident, raw_unit="lots")
    assert re_converted[0]["volume"] == pytest.approx(4_968_500.0)

    # Cross-source 100x anomaly detector (Yahoo 4,968,462 shares vs unscaled 49,685 lots vs scaled 4,968,500)
    assert detect_tencent_volume_unit_anomaly(49_685.0, 4_968_462.0) is True
    assert detect_tencent_volume_unit_anomaly(4_968_500.0, 4_968_462.0) is False

    # STAR Market 688981.SH: Tencent already reports shares (multiplier 1.0)
    star_ident = resolve_symbol_identity("688981.SH")
    star_bars = normalize_tencent_a_share_bars(
        [{"date": "2026-12-11", "open": 90.0, "high": 92.0, "low": 89.0, "close": 91.0, "volume": 12_345_678.0}],
        star_ident,
        raw_unit="lots",
    )
    assert star_bars[0]["volume"] == pytest.approx(12_345_678.0)

    # HK equity 0700.HK: 1:1 shares (multiplier 1.0)
    hk_ident = resolve_symbol_identity("0700.HK")
    hk_bars = normalize_tencent_a_share_bars(
        [{"date": "2026-12-11", "open": 345.0, "high": 350.0, "low": 344.0, "close": 347.2, "volume": 18_779_440.0}],
        hk_ident,
        raw_unit="lots",
    )
    assert hk_bars[0]["volume"] == pytest.approx(18_779_440.0)


def test_gateway_fred_macro_outputs_tagged_restricted_and_non_training() -> None:
    tagged = tag_fred_macro_compliance({"available": True, "cpi_yoy_pct": 2.7, "source": "fred_public_csv"})
    assert tagged is not None
    assert tagged["copyright_class"] == "THIRD_PARTY_RESTRICTED"
    assert tagged["ai_training_allowed"] is False

    gw = MarketDataGateway()
    with (
        patch.object(gw, "_fetch_fed_treasury_yields", return_value={"yields": {"10Y": 4.2, "2Y": 4.0}, "prev_yields": {}, "spread_10y_2y": 0.2, "as_of_date": "2026-12-11"}),
        patch.object(gw, "_fetch_nyfed_sofr", return_value={"rate_pct": 4.3, "effective_date": "2026-12-11"}),
        patch.object(gw, "_fetch_fred_macro_indicators", return_value={"available": True, "cpi_yoy_pct": 2.7, "cpi_as_of": "2026-11-01", "source": "fred_public_csv"}),
    ):
        macro = gw.get_macro_rates(force_refresh=True)

    assert macro["available"] is True
    assert macro["copyright_class"] == "THIRD_PARTY_RESTRICTED"
    assert macro["ai_training_allowed"] is False
    assert macro["macro_indicators"]["copyright_class"] == "THIRD_PARTY_RESTRICTED"
    assert macro["macro_indicators"]["ai_training_allowed"] is False
