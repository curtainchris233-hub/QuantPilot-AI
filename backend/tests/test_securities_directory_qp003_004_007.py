"""QP-003 / QP-004 / QP-007 securities directory search and coverage regressions.

Public fixtures cover code aliases, duplicate names, unsupported instruments,
exchange/group search and A/B/C/D coverage. A separate opt-in test reads the
private 724-row source list from an external path only and skips when absent.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from config import settings
from data_gateway.symbols import (
    SUPPORT_INVALID,
    SUPPORT_NEEDS_MARKET,
    SUPPORT_NEEDS_OPTION,
    SUPPORT_SUPPORTED,
    SUPPORT_UNRESOLVED,
    classify_instrument,
)
from intelligence import securities_directory
from intelligence.securities_directory import (
    InvalidDirectoryQuery,
    build_catalog_entries,
    get_coverage,
    search_catalog_entries,
    search_directory,
)
from main import app


def _fixture_items() -> List[Dict[str, Any]]:
    return [
        {
            "symbol": "AAPL",
            "canonical_symbol": "AAPL",
            "source_code": "AAPL",
            "source_market": "US",
            "name": "Apple",
            "group": "科技",
            "source_groups": ["核心"],
            "persisted": True,
        },
        {
            "symbol": "0700.HK",
            "canonical_symbol": "0700.HK",
            "source_code": "0700.HK",
            "source_market": "HK",
            "name": "腾讯控股",
            "group": "港股",
        },
        {
            "symbol": "600519.SH",
            "canonical_symbol": "600519.SH",
            "source_code": "600519.SH",
            "source_market": "SH",
            "name": "贵州茅台",
            "group": "A股",
        },
        {
            "symbol": "000001.SZ",
            "canonical_symbol": "000001.SZ",
            "source_code": "000001.SZ",
            "source_market": "SZ",
            "name": "平安银行",
            "group": "A股",
        },
        {
            "symbol": "^IXIC",
            "canonical_symbol": "^IXIC",
            "source_code": "^IXIC",
            "source_market": "US",
            "name": "纳斯达克综合指数",
            "group": "指数",
        },
        {
            "symbol": "AAPL260116C00200000",
            "canonical_symbol": "AAPL260116C00200000",
            "source_code": "AAPL260116C00200000",
            "source_market": "US",
            "name": "AAPL 看涨期权",
            "group": "期权",
        },
        {
            "symbol": "VOD.L",
            "canonical_symbol": "VOD.L",
            "source_code": "VOD.L",
            "source_market": "UK",
            "name": "Vodafone",
            "group": "英国",
        },
        {
            "symbol": "ABC",
            "canonical_symbol": "ABC",
            "source_code": "ABC",
            "source_market": "US",
            "name": "同名公司",
            "group": "重名组",
        },
        {
            "symbol": "ABC.AX",
            "canonical_symbol": "ABC.AX",
            "source_code": "ABC.AX",
            "source_market": "AU",
            "name": "同名公司",
            "group": "澳洲",
        },
        {
            "symbol": ".VIX.US",
            "canonical_symbol": ".VIX.US",
            "source_code": ".VIX.US",
            "source_market": "US",
            "name": "VIX 指数引用",
            "group": "指数",
        },
    ]


def _fixture_groups() -> List[Dict[str, Any]]:
    return [
        {"id": "tech", "name": "科技组", "symbols": ["AAPL", "0700.HK"]},
        {"id": "dup", "name": "重名分组", "symbols": ["ABC", "ABC.AX"]},
    ]


@pytest.fixture()
def owner_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        securities_directory,
        "get_watchlist",
        lambda: {
            "items": _fixture_items(),
            "count": len(_fixture_items()),
            "persisted": True,
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "list_watchlist_groups",
        lambda: {
            "groups": _fixture_groups(),
            "count": len(_fixture_groups()),
            "persisted": True,
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    )


@pytest.mark.parametrize(
    ("query", "expected_symbol", "expected_market"),
    [
        ("0700.HK", "0700.HK", "HK"),
        ("700", "0700.HK", "HK"),
        ("00700", "0700.HK", "HK"),
        ("00700.HK", "0700.HK", "HK"),
        ("600519", "600519.SH", "CN"),
        ("sh600519", "600519.SH", "CN"),
        ("600519SS", "600519.SH", "CN"),
        ("000001.SZ", "000001.SZ", "CN"),
        ("^IXIC", "^IXIC", "US"),
        ("AAPL260116C00200000", "AAPL260116C00200000", "US"),
        ("VOD.L", "VOD.L", "UK"),
        (".HK", "0700.HK", "HK"),
    ],
)
def test_search_accepts_raw_canonical_leading_zero_suffix_index_option_and_other_markets(
    owner_catalog: None,
    query: str,
    expected_symbol: str,
    expected_market: str,
):
    result = search_directory(query, public_only=False, limit=10)
    assert any(
        item["canonical_symbol"] == expected_symbol and item["market_code"] == expected_market
        for item in result["items"]
    ), result
    assert result["quote_requests_issued"] == 0
    assert result["bar_requests_issued"] == 0


def test_search_matches_names_exchange_groups_and_preserves_duplicate_names(owner_catalog: None):
    by_name = search_directory("同名公司", public_only=False, limit=10)
    identities = {item["identity_key"] for item in by_name["items"]}
    assert len(identities) == 2
    assert {item["market_code"] for item in by_name["items"]} == {"US", "AU"}

    by_exchange = search_directory("HKEX", public_only=False, limit=10)
    assert any(item["canonical_symbol"] == "0700.HK" for item in by_exchange["items"])
    by_sse = search_directory("SSE", public_only=False, limit=10)
    assert {item["canonical_symbol"] for item in by_sse["items"]} == {"600519.SH"}
    by_szse = search_directory("SZSE", public_only=False, limit=10)
    assert {item["canonical_symbol"] for item in by_szse["items"]} == {"000001.SZ"}

    by_group = search_directory("科技组", public_only=False, limit=10)
    assert {item["canonical_symbol"] for item in by_group["items"]} >= {"AAPL", "0700.HK"}
    assert all("科技组" in item["directory_groups"] for item in by_group["items"])

    by_name_text = search_directory("腾讯", public_only=False, limit=10)
    assert by_name_text["items"][0]["canonical_symbol"] == "0700.HK"


def test_catalog_accepts_source_name_custom_groups_and_canonical_candidate():
    entries = build_catalog_entries(
        [
            {
                "source_code": "BRK/B",
                "canonical_candidate": "BRK.B",
                "source_market": "US",
                "source_name": "伯克希尔",
                "custom_groups": "价值组",
                "exchange": "NYSE",
            }
        ],
        [],
        catalog_source="public_fixture",
    )
    assert len(entries) == 1
    entry = entries[0]
    assert entry["canonical_symbol"] == "BRK.B"
    assert entry["name"] == "伯克希尔"
    assert entry["groups"] == ["价值组"]
    assert {"BRK/B", "BRK.B"}.issubset(set(entry["source_codes"]))

    by_name = search_catalog_entries(entries, "伯克希尔", limit=10)
    assert by_name["items"][0]["canonical_symbol"] == "BRK.B"
    by_group = search_catalog_entries(entries, "价值组", limit=10)
    assert by_group["items"][0]["canonical_symbol"] == "BRK.B"
    by_raw = search_catalog_entries(entries, "BRK/B", limit=10)
    assert by_raw["items"][0]["canonical_symbol"] == "BRK.B"
    by_exchange = search_catalog_entries(entries, "NYSE", limit=10)
    assert by_exchange["items"][0]["canonical_symbol"] == "BRK.B"


def test_catalog_classifies_hk_bare_codes_and_ashare_prefix_variants():
    entries = build_catalog_entries(
        [
            {
                "source_code": "700",
                "source_market": "HK",
                "name": "腾讯控股",
            },
            {
                "source_code": "SH600519",
                "source_market": "SH",
                "name": "贵州茅台",
            },
            {
                "source_code": "000001SZ",
                "source_market": "SZ",
                "name": "平安银行",
            },
        ],
        [],
        catalog_source="public_fixture",
    )
    by_canonical = {entry["canonical_symbol"]: entry for entry in entries}
    assert by_canonical["0700.HK"]["support_status"] == SUPPORT_SUPPORTED
    assert by_canonical["0700.HK"]["market_code"] == "HK"
    assert by_canonical["600519.SH"]["support_status"] == SUPPORT_SUPPORTED
    assert by_canonical["600519.SH"]["market_code"] == "CN"
    assert by_canonical["000001.SZ"]["support_status"] == SUPPORT_SUPPORTED
    assert by_canonical["000001.SZ"]["market_code"] == "CN"
    assert search_catalog_entries(entries, "700", limit=10)["items"][0][
        "canonical_symbol"
    ] == "0700.HK"
    assert search_catalog_entries(entries, "SH600519", limit=10)["items"][0][
        "canonical_symbol"
    ] == "600519.SH"


def test_search_returns_unsupported_with_reasons_but_never_turns_them_into_quotes(
    owner_catalog: None, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("search must not read quotes")),
    )
    result = search_directory("AAPL260116C00200000", public_only=False)
    assert result["items"][0]["support_status"] == SUPPORT_NEEDS_OPTION
    assert result["items"][0]["quote_route_eligible"] is False
    assert "期权" in result["items"][0]["support_reason_zh"]
    assert result["coverage_evaluated"] is False


def test_search_query_validation_rejects_empty_and_control_characters(owner_catalog: None):
    with pytest.raises(InvalidDirectoryQuery):
        search_directory("   ", public_only=False)
    with pytest.raises(InvalidDirectoryQuery):
        search_directory("AA\u0001PL", public_only=False)
    with pytest.raises(InvalidDirectoryQuery):
        search_directory("AAPL", public_only=False, market="US\u0001")


def test_coverage_four_levels_use_real_local_evidence_and_explain_each_exclusion(
    owner_catalog: None, monkeypatch: pytest.MonkeyPatch
):
    fresh_now = datetime(2026, 12, 4, 20, 0, 30, tzinfo=timezone.utc)
    quotes = {
        "AAPL": {
            "available": True,
            "canonical_symbol": "AAPL",
            "price": 200.0,
            "quality_status": "REALTIME",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "0700.HK": {
            "available": True,
            "canonical_symbol": "0700.HK",
            "price": 400.0,
            "quality_status": "DELAYED",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "600519.SH": {
            "available": True,
            "canonical_symbol": "600519.SH",
            "price": 1500.0,
            "quality_status": "EOD",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "000001.SZ": {
            "available": True,
            "canonical_symbol": "000001.SZ",
            "price": 12.0,
            "quality_status": "EOD",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "^IXIC": {
            "available": True,
            "canonical_symbol": "^IXIC",
            "price": 21000.0,
            "quality_status": "DELAYED",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "ABC": {
            "available": True,
            "canonical_symbol": "ABC",
            "price": 10.0,
            "quality_status": "EOD",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        "AAPL260116C00200000": {
            "available": True,
            "canonical_symbol": "AAPL260116C00200000",
            "price": 9.0,
            "quality_status": "DELAYED",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
        ".VIX.US": {
            "available": True,
            "canonical_symbol": ".VIX.US",
            "price": 18.0,
            "quality_status": "DELAYED",
            "source": "fixture_quote",
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    }
    for item in quotes.values():
        item["updated_at"] = fresh_now.isoformat()
    monkeypatch.setattr(securities_directory, "_utc_now", lambda: fresh_now)
    histories = {
        "AAPL": {
            "available": True,
            "bar_count": 260,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
        "0700.HK": {
            "available": True,
            "bar_count": 260,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
        "600519.SH": {
            "available": True,
            "bar_count": 249,
            "first_date": "2025-01-06",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
        "^IXIC": {
            "available": True,
            "bar_count": 500,
            "first_date": "2024-01-01",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
        "AAPL260116C00200000": {
            "available": True,
            "bar_count": 300,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
        "VOD.L": {
            "available": True,
            "bar_count": 300,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "fixture_history",
            "source_id": "fixture_history",
            "storage_source": "historical_bars",
            "observed_at": "2026-12-05T00:00:00+00:00",
        },
    }
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": quotes,
            "source": {
                "source_id": "stock_quotes",
                "label_zh": "本地最新报价快照",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": histories,
            "sources": [
                {
                    "source_id": "historical_bars",
                    "label_zh": "本地历史日线表",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                },
                {
                    "source_id": "local_market_store",
                    "label_zh": "本地 Parquet 日线快照",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                },
            ],
        },
    )

    result = get_coverage(public_only=False, include_items=True, limit=100)
    assert result["catalog_count"] == 10
    assert result["source_identity_count"] == 10
    assert result["additional_catalog_count"] == 0
    assert result["quote_requests_issued"] == 0
    assert result["bar_requests_issued"] == 0
    assert {
        level: (
            result["levels"][level]["numerator"],
            result["levels"][level]["denominator"],
        )
        for level in ("A", "B", "C", "D")
    } == {"A": (10, 10), "B": (6, 10), "C": (3, 10), "D": (2, 10)}
    assert result["levels"]["B"]["eligible_coverage_pct"] == 100.0
    assert result["levels"]["C"]["eligible_numerator"] == 3
    assert result["levels"]["D"]["eligible_numerator"] == 2
    assert result["levels"]["B"]["source_numerator"] == 6
    assert result["levels"]["B"]["source_denominator"] == 10
    assert result["levels"]["C"]["source_numerator"] == 3
    assert result["levels"]["C"]["source_denominator"] == 10
    assert result["levels"]["A"]["source_coverage_pct"] == 100.0
    assert result["by_market"]["US"]["source_identity_count"] == 5
    assert result["by_market"]["US"]["additional_catalog_count"] == 0

    by_symbol = {item["canonical_symbol"]: item for item in result["items"]}
    assert by_symbol["AAPL"]["highest_level"] == "D"
    assert by_symbol["0700.HK"]["highest_level"] == "D"
    assert by_symbol["600519.SH"]["highest_level"] == "B"
    assert by_symbol["600519.SH"]["exclusions"]["C"]["code"] == "HISTORY_BELOW_MIN_BARS"
    assert by_symbol["000001.SZ"]["exclusions"]["D"]["code"] == "PREREQUISITE_HISTORY_MISSING"
    assert by_symbol["AAPL260116C00200000"]["highest_level"] == "A"
    assert by_symbol["AAPL260116C00200000"]["exclusions"]["B"]["code"] == "SUPPORT_GATE"
    assert by_symbol[".VIX.US"]["exclusions"]["B"]["code"] == "QUOTE_ROUTE_UNAVAILABLE"
    assert by_symbol["^IXIC"]["highest_level"] == "C"
    assert by_symbol["^IXIC"]["exclusions"]["D"]["code"] == "SIMULATION_ROUTE_UNAVAILABLE"
    assert by_symbol["VOD.L"]["support_status"] == SUPPORT_NEEDS_MARKET
    assert by_symbol["ABC.AX"]["support_status"] == SUPPORT_NEEDS_MARKET

    assert result["by_market"]["HK"]["levels"]["D"]["numerator"] == 1
    assert result["by_market"]["CN"]["levels"]["A"]["denominator"] == 2
    assert result["by_market"]["CN"]["levels"]["C"]["numerator"] == 0
    assert result["by_market"]["US"]["levels"]["A"]["denominator"] == 5
    assert result["source_errors"] == []


def test_coverage_separates_source_identity_cohort_from_local_additions(
    owner_catalog: None, monkeypatch: pytest.MonkeyPatch
):
    items = [dict(item) for item in _fixture_items()]
    items.append(
        {
            "symbol": "MSFT",
            "canonical_symbol": "MSFT",
            "name": "Microsoft",
            "group": "本地新增",
        }
    )
    monkeypatch.setattr(
        securities_directory,
        "get_watchlist",
        lambda: {
            "items": items,
            "count": len(items),
            "persisted": True,
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": {},
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": {},
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                }
            ],
        },
    )

    result = get_coverage(public_only=False, include_items=True, limit=100)

    assert result["catalog_count"] == 11
    assert result["source_identity_count"] == 10
    assert result["additional_catalog_count"] == 1
    assert result["levels"]["A"]["numerator"] == 11
    assert result["levels"]["A"]["source_numerator"] == 10
    assert result["levels"]["A"]["source_denominator"] == 10
    assert result["by_market"]["US"]["catalog_count"] == 6
    assert result["by_market"]["US"]["source_identity_count"] == 5
    assert result["by_market"]["US"]["additional_catalog_count"] == 1
    by_symbol = {item["canonical_symbol"]: item for item in result["items"]}
    assert by_symbol["MSFT"]["source_identity"] is False
    assert by_symbol["AAPL"]["source_identity"] is True


def test_coverage_keeps_raw_source_row_denominator_after_identity_merge(
    monkeypatch: pytest.MonkeyPatch,
):
    entries = build_catalog_entries(
        [
            {"source_code": "AAPL", "source_market": "US", "name": "Apple"},
            {"source_code": "AAPL.US", "source_market": "US", "name": "Apple Inc."},
        ],
        [],
        catalog_source="offline_fixture",
        catalog_updated_at="2026-12-05T00:00:00+00:00",
    )
    assert len(entries) == 1
    assert entries[0]["canonical_symbol"] == "AAPL"
    assert entries[0]["source_row_count"] == 2
    monkeypatch.setattr(
        securities_directory,
        "load_catalog",
        lambda public_only: {
            "entries": entries,
            "scope": "owner",
            "catalog_source": "offline_fixture",
            "catalog_persisted": True,
            "catalog_updated_at": "2026-12-05T00:00:00+00:00",
            "catalog_count": len(entries),
            "catalog_available": True,
            "catalog_error": None,
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": {},
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": {},
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                }
            ],
        },
    )

    coverage = get_coverage(public_only=False, include_items=True, limit=100)

    assert coverage["catalog_count"] == 1
    assert coverage["source_identity_count"] == 2
    assert coverage["levels"]["A"]["denominator"] == 1
    assert coverage["levels"]["A"]["source_denominator"] == 2
    assert coverage["levels"]["A"]["source_numerator"] == 2
    assert coverage["by_market"]["US"]["source_identity_count"] == 2
    assert coverage["items"][0]["source_row_count"] == 2


def test_coverage_source_failures_are_reported_instead_of_all_clear(
    owner_catalog: None, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": {},
            "source": {
                "source_id": "stock_quotes",
                "available": False,
                "checked_at": now.isoformat(),
                "error": "OperationalError: quote table unavailable",
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": {},
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": False,
                    "checked_at": now.isoformat(),
                    "error": "OperationalError: history table unavailable",
                },
                {
                    "source_id": "local_market_store",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                },
            ],
        },
    )
    result = get_coverage(public_only=False, include_items=False)
    assert result["levels"]["A"]["numerator"] == result["levels"]["A"]["denominator"]
    assert result["levels"]["B"]["numerator"] == 0
    assert result["levels"]["C"]["numerator"] == 0
    assert {item["source_id"] for item in result["source_errors"]} == {
        "stock_quotes",
        "historical_bars",
    }
    assert all(
        item["error"].startswith("OperationalError:")
        for item in result["source_errors"]
    )


def test_owner_catalog_storage_failure_is_reported_without_fake_directory(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        securities_directory,
        "ensure_intelligence_tables",
        lambda: (_ for _ in ()).throw(RuntimeError("owner catalog db unavailable")),
    )
    monkeypatch.setattr(
        securities_directory,
        "get_watchlist",
        lambda: (_ for _ in ()).throw(AssertionError("must not use silent fallback catalog")),
    )

    search = search_directory("AAPL", public_only=False)
    assert search["catalog_count"] == 0
    assert search["catalog_available"] is False
    assert search["catalog_error"].startswith("RuntimeError:")
    assert search["warnings"] == [
        "个人自选目录暂时无法读取；未使用内置目录冒充个人目录。"
    ]
    assert search["items"] == []

    coverage = get_coverage(public_only=False, include_items=False)
    assert coverage["levels"]["A"]["denominator"] == 0
    assert coverage["by_market"] == {}
    assert coverage["source_errors"] == [
        {
            "source_id": "personal_watchlist",
            "error": "RuntimeError: owner catalog db unavailable",
        }
    ]


def test_public_search_api_hides_owner_catalog_and_owner_search_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
):
    private_symbol = "ZZQP7PRIV"
    monkeypatch.setattr(
        securities_directory,
        "get_watchlist",
        lambda: {
            "items": [
                {
                    "symbol": private_symbol,
                    "canonical_symbol": private_symbol,
                    "source_code": private_symbol,
                    "source_market": "US",
                    "name": "Owner Only",
                    "group": "Privately Named Group",
                }
            ],
            "count": 1,
            "persisted": True,
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "list_watchlist_groups",
        lambda: {
            "groups": [
                {
                    "id": "private",
                    "name": "Privately Named Group",
                    "symbols": [private_symbol],
                }
            ],
            "count": 1,
            "persisted": True,
            "updated_at": "2026-12-05T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-directory-secret")
    client = TestClient(app)
    gateway_headers = {"X-QuantPilot-Service-Secret": "test-directory-secret"}
    owner_headers = {**gateway_headers, "X-QuantPilot-User-Role": "admin"}

    public_result = client.get(
        f"/api/securities/search?q={private_symbol}", headers=gateway_headers
    )
    assert public_result.status_code == 200
    assert public_result.json()["scope"] == "public"
    assert public_result.json()["total_matches"] == 0
    assert public_result.json()["items"] == []
    assert "Privately Named Group" not in public_result.text

    owner_result = client.get(
        f"/api/securities/search?q={private_symbol}", headers=owner_headers
    )
    assert owner_result.status_code == 200
    assert owner_result.json()["scope"] == "owner"
    assert owner_result.json()["items"][0]["canonical_symbol"] == private_symbol

    missing_secret = client.get(f"/api/securities/search?q={private_symbol}")
    assert missing_secret.status_code == 401


def test_public_search_alias_returns_frontend_contract_fields(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-directory-secret")
    client = TestClient(app)
    response = client.get(
        "/api/search?q=AAPL&limit=10",
        headers={"X-QuantPilot-Service-Secret": "test-directory-secret"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["scope"] == "public"
    assert payload["quote_requests_issued"] == 0
    assert payload["bar_requests_issued"] == 0
    assert isinstance(payload["total"], int)
    assert payload["total"] >= 1
    assert payload["count"] >= 1
    item = next(
        candidate
        for candidate in payload["items"]
        if candidate["canonical_symbol"] == "AAPL"
    )
    assert item["symbol"] == "AAPL"
    assert item["market"] == "US"
    assert item["support_status"] == SUPPORT_SUPPORTED
    assert item["supported"] is True
    assert "reason_zh" in item


def test_public_coverage_api_uses_builtin_catalog_and_returns_four_levels(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        securities_directory,
        "get_watchlist",
        lambda: (_ for _ in ()).throw(AssertionError("public coverage must not read owner watchlist")),
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now, **kwargs: {
            "items": {},
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now, **kwargs: {
            "items": {},
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                },
                {
                    "source_id": "local_market_store",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                },
            ],
        },
    )
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-directory-secret")
    client = TestClient(app)
    response = client.get(
        "/api/securities/coverage?include_items=false",
        headers={"X-QuantPilot-Service-Secret": "test-directory-secret"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["scope"] == "public"
    assert payload["catalog_source"] == "builtin_watchlist_catalog"
    assert payload["catalog_count"] > 0
    assert set(payload["levels"]) == {"A", "B", "C", "D"}
    assert payload["levels"]["A"]["numerator"] == payload["levels"]["A"]["denominator"]
    assert payload["quote_requests_issued"] == 0
    assert payload["bar_requests_issued"] == 0


def test_private_724_source_is_external_only_and_skips_when_unavailable():
    raw_path = os.environ.get("QUANTPILOT_QP003_PRIVATE_WATCHLIST", "").strip()
    if not raw_path:
        pytest.skip("QUANTPILOT_QP003_PRIVATE_WATCHLIST is not configured")
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        pytest.skip("external private 724 source file is missing")

    repo_root = Path(__file__).resolve().parents[2]
    if path.is_relative_to(repo_root):
        pytest.fail("private 724 source must live outside the repository")

    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get("items")
    groups = payload.get("groups")
    assert isinstance(items, list) and isinstance(groups, list)
    assert len(items) == 724

    status_counts: Counter[str] = Counter()
    market_counts: Counter[str] = Counter()
    for item in items:
        classification = classify_instrument(item.get("source_code", ""), item.get("source_market"))
        status_counts[classification["support_status"]] += 1
        market_counts[classification["market_code"]] += 1
    assert status_counts == Counter(
        {
            SUPPORT_SUPPORTED: 713,
            SUPPORT_NEEDS_OPTION: 5,
            SUPPORT_NEEDS_MARKET: 5,
            SUPPORT_UNRESOLVED: 1,
            SUPPORT_INVALID: 0,
        }
    )
    assert market_counts == Counter(
        {
            "US": 692,
            "HK": 10,
            "CN": 15,
            "CRYPTO": 1,
            "UK": 2,
            "DE": 1,
            "AU": 1,
            "JP": 1,
            "UNKNOWN": 1,
        }
    )

    entries = build_catalog_entries(
        items,
        groups,
        catalog_source="external_private_724",
    )
    assert len(entries) == 724
    assert sum(len(entry["groups"]) for entry in entries) == 2216
    misses = 0
    for item in items:
        result = search_catalog_entries(entries, item["source_code"], limit=5)
        if not any(hit["source_code"] == item["source_code"] for hit in result["items"]):
            misses += 1
    assert misses == 0
    name_misses = 0
    for item in items:
        source_name = item.get("source_name")
        if not source_name:
            continue
        result = search_catalog_entries(entries, source_name, limit=100)
        if not any(hit["source_code"] == item["source_code"] for hit in result["items"]):
            name_misses += 1
    assert name_misses == 0
    for group in groups:
        group_name = group.get("name")
        if group_name and group.get("members"):
            assert search_catalog_entries(entries, group_name, limit=5)["total_matches"] > 0
