"""Offline contract, authorization, aggregation and egress-boundary tests.

No test in this file may perform a real third-party request.  Provider-shaped
payloads are injected through explicit executors and all clocks are fixed.
"""

from __future__ import annotations

import importlib.util
import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List
from zoneinfo import ZoneInfo

import pytest

from data_gateway.access_policy import (
    A_STOCK_DATA_POLICY,
    GLOBAL_STOCK_DATA_POLICY,
    AccessOperation,
    AuthorizationStatus,
    evaluate_source_access,
    get_upstream_source_inventory,
)
from data_gateway.bar_validation import (
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.cache import DualModeCache
from data_gateway.contracts import (
    DataContractError,
    REQUIRED_CONTRACT_FIELDS,
    STATUS_DENIED,
    STATUS_EMPTY,
    STATUS_FORBIDDEN,
    STATUS_INVALID_PAYLOAD,
    STATUS_OK,
    STATUS_PARTIAL,
    STATUS_RATE_LIMITED,
    STATUS_TIMEOUT,
    STATUS_UPSTREAM_ERROR,
    STATUS_UNSUPPORTED,
    validate_data_contract,
)
from data_gateway.gateway import (
    MarketDataGateway,
    _attach_provenance_contract,
    _attach_quote_contract,
)
from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard
from data_gateway.symbols import resolve_symbol_identity
from data_gateway.upstream_adapters import (
    AStockDataAdapter,
    GlobalStockDataAdapter,
    RateLimitLedger,
    get_process_rate_limit_ledger,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
GLOBAL_COMMIT = "b7f22029660769baa29a4403cc61c285f35f8905"
A_STOCK_COMMIT = "0121f1ed0fa44025c13f96cb8b03062b31fc3938"


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        *,
        body: Any = "",
        headers: Dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = dict(headers or {})
        self._body = body
        if isinstance(body, (dict, list)):
            self.text = json.dumps(body)
            self.content = self.text.encode("utf-8")
        elif isinstance(body, bytes):
            self.text = body.decode("utf-8", errors="replace")
            self.content = body
        else:
            self.text = str(body)
            self.content = self.text.encode("utf-8")

    def json(self) -> Any:
        if isinstance(self._body, (dict, list)):
            return self._body
        return json.loads(self.text)


def _assert_contract(result: Dict[str, Any]) -> None:
    validate_data_contract(result)
    for field in REQUIRED_CONTRACT_FIELDS:
        assert field in result


def test_contract_rejects_missing_mandatory_fields() -> None:
    with pytest.raises(DataContractError):
        validate_data_contract({})


def _quote_payload(*, name: str, currency: str) -> str:
    fields = ["0"] * 80
    fields[0] = "test"
    fields[1] = name
    fields[3] = "100.0"
    fields[4] = "98.0"
    fields[5] = "99.0"
    fields[6] = "12345"
    fields[30] = "20261204155959"
    fields[32] = "2.04"
    fields[33] = "101.0"
    fields[34] = "98.0"
    fields[35] = currency
    fields[39] = "20.0"
    fields[45] = "1000000000"
    fields[46] = "Test Corp"
    fields[48] = "120.0"
    fields[49] = "80.0"
    fields[51] = "3.5"
    fields[58] = "3.5"
    fields[75] = currency
    return f'v_test="{"~".join(fields)}";'


def _a_60m_payload() -> Dict[str, Any]:
    sessions = {
        "202612030930": (100.0, 101.0, 102.0, 99.0, 1000.0),
        "202612031030": (101.0, 102.0, 103.0, 100.0, 1100.0),
        "202612031300": (102.0, 103.0, 104.0, 101.0, 1200.0),
        "202612031400": (103.0, 104.0, 105.0, 102.0, 1300.0),
        "202612040930": (104.0, 105.0, 106.0, 103.0, 1400.0),
        "202612041030": (105.0, 106.0, 107.0, 104.0, 1500.0),
        "202612041300": (106.0, 107.0, 108.0, 105.0, 1600.0),
        "202612041400": (107.0, 108.0, 109.0, 106.0, 1700.0),
    }
    rows = [
        [stamp, open_v, close_v, high_v, low_v, volume]
        for stamp, (open_v, close_v, high_v, low_v, volume) in sessions.items()
    ]
    return {"code": 0, "data": {"sh600519": {"m60": rows}}}


def _hourly_bar(start: datetime, index: int = 0) -> Dict[str, Any]:
    start = start + timedelta(hours=index)
    open_v = 100.0 + index
    close_v = open_v + 0.5
    raw_volume = 10.0 + index
    return {
        "time": int(start.timestamp()),
        "label": start.strftime("%Y-%m-%d %H:%M"),
        "date": start.strftime("%Y-%m-%d %H:%M"),
        "open": open_v,
        "high": close_v + 1.0,
        "low": open_v - 1.0,
        "close": close_v,
        "volume": raw_volume * 100.0,
        "raw_volume": raw_volume,
        "volume_unit": "share",
        "volume_unit_raw": "lot",
        "volume_multiplier": 100.0,
        "volume_semantics": "traded_shares",
        "closed": True,
        "is_closed": True,
    }


def test_upstream_inventory_is_pinned_and_deny_by_default() -> None:
    inventory = get_upstream_source_inventory()
    assert inventory["default_decision"] == "DENY"
    for source in inventory["sources"]:
        for capability in source["capabilities"]:
            assert capability["production_network_allowed"] is False
            assert capability["public_display_allowed"] is False
            assert capability["fallback_allowed"] is False

    assert GLOBAL_STOCK_DATA_POLICY.commit == GLOBAL_COMMIT
    assert GLOBAL_STOCK_DATA_POLICY.version == "v2.3.0"
    assert GLOBAL_STOCK_DATA_POLICY.code_license == "Apache-2.0"
    assert GLOBAL_STOCK_DATA_POLICY.code_license_scope == "source_code_only"
    assert GLOBAL_COMMIT in GLOBAL_STOCK_DATA_POLICY.license_url

    assert A_STOCK_DATA_POLICY.commit == A_STOCK_COMMIT
    assert A_STOCK_DATA_POLICY.version == "v3.10.5"
    assert A_STOCK_DATA_POLICY.code_license == "Apache-2.0"
    assert A_STOCK_DATA_POLICY.code_license_scope == "source_code_only"
    assert A_STOCK_COMMIT in A_STOCK_DATA_POLICY.license_url

    yahoo = GLOBAL_STOCK_DATA_POLICY.capability("us_hk_bars")
    assert yahoo is not None
    assert yahoo.data_authorization is AuthorizationStatus.PROHIBITED
    assert yahoo.production_network_allowed is False
    assert yahoo.research_network_allowed is False
    assert yahoo.fallback_allowed is False

    bls = GLOBAL_STOCK_DATA_POLICY.capability("us_macro")
    assert bls is not None
    assert any(limit.requests == 25 and limit.window_seconds == 86400 for limit in bls.rate_limits)

    sec = GLOBAL_STOCK_DATA_POLICY.capability("sec_edgar")
    assert sec is not None
    assert any(limit.requests == 10 and limit.window_seconds == 1.0 for limit in sec.rate_limits)

    eastmoney = A_STOCK_DATA_POLICY.capability("a_research")
    assert eastmoney is not None
    assert any(limit.window_seconds == 1.0 for limit in eastmoney.rate_limits)


def test_authorization_gate_rejects_unknown_production_fallback_and_display() -> None:
    assert not evaluate_source_access(
        "unknown_source",
        "anything",
        environment="production",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "unknown_capability",
        environment="production",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_hk_bars",
        operation=AccessOperation.RESEARCH_NETWORK.value,
        environment="research",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.PRODUCTION_NETWORK.value,
        environment="production",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.PRODUCTION_NETWORK.value,
        environment="test",
        fallback=True,
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="test",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.FALLBACK.value,
        environment="test",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation="process_local_file",
        environment="research",
    ).allowed
    assert not evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.RESEARCH_NETWORK.value,
        environment="mystery-runtime",
    ).allowed

    injected = evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.PRODUCTION_NETWORK.value,
        environment="test",
    )
    assert injected.allowed
    assert injected.code == "ALLOWED_TEST_INJECTED"
    research = evaluate_source_access(
        "global_stock_data",
        "us_quote",
        operation=AccessOperation.RESEARCH_NETWORK,
        environment="research",
    )
    assert research.allowed
    assert research.code == "ALLOWED_RESEARCH_NETWORK"


def test_global_quote_adapters_are_offline_testable_and_region_safe() -> None:
    calls: List[str] = []
    clock = [100.0]

    def executor(request: Any) -> FakeResponse:
        calls.append(request.url)
        currency = "USD" if "qt.gtimg.cn/q=us" in request.url else "HKD"
        return FakeResponse(body=_quote_payload(name="Fixture Corp", currency=currency))

    global_adapter = GlobalStockDataAdapter(
        executor=executor,
        rate_limiter=RateLimitLedger(clock=lambda: clock[0]),
    )
    us = global_adapter.fetch_us_quote("AAPL", environment="test")
    _assert_contract(us)
    assert us["status"] == STATUS_OK
    assert us["market"] == "us_equity"
    assert us["currency"] == "USD"
    assert us["source"] == "tencent"
    assert us["source_version"] == GLOBAL_COMMIT
    assert us["data_time"].startswith("2026-12-04T20:59:59")

    clock[0] += 1.01
    hk = global_adapter.fetch_hk_quote("0700.HK", environment="test")
    _assert_contract(hk)
    assert hk["status"] == STATUS_OK
    assert hk["market"] == "hk_equity"
    assert hk["currency"] == "HKD"
    assert len(calls) == 2

    before = len(calls)
    wrong_market = global_adapter.fetch_us_quote("600519.SH", environment="test")
    _assert_contract(wrong_market)
    assert wrong_market["status"] == STATUS_UNSUPPORTED
    assert wrong_market["market"] == "a_share"
    assert len(calls) == before


def test_adapter_production_request_denied_and_executor_required() -> None:
    calls: List[str] = []

    def executor(request: Any) -> FakeResponse:
        calls.append(request.url)
        return FakeResponse(body=_quote_payload(name="Denied Corp", currency="USD"))

    adapter = GlobalStockDataAdapter(
        executor=executor,
        rate_limiter=RateLimitLedger(clock=lambda: 0.0),
    )
    denied = adapter.fetch_us_quote("AAPL", environment="production")
    _assert_contract(denied)
    assert denied["status"] == STATUS_DENIED
    assert denied["error"]["code"] == "PRODUCTION_NETWORK_NOT_AUTHORIZED"
    assert calls == []

    no_executor = GlobalStockDataAdapter()
    missing = no_executor.fetch_us_quote("AAPL", environment="test")
    _assert_contract(missing)
    assert missing["status"] == STATUS_DENIED
    assert missing["error"]["code"] == "OFFLINE_EXECUTOR_REQUIRED"


def test_adapter_enforces_local_rate_limit_before_executor() -> None:
    clock = [100.0]
    calls = 0

    def executor(_request: Any) -> FakeResponse:
        nonlocal calls
        calls += 1
        return FakeResponse(body=_quote_payload(name="Rate Corp", currency="USD"))

    adapter = GlobalStockDataAdapter(
        executor=executor,
        rate_limiter=RateLimitLedger(clock=lambda: clock[0]),
    )
    assert adapter.fetch_us_quote("AAPL", environment="test")["status"] == STATUS_OK
    limited = adapter.fetch_us_quote("AAPL", environment="test")
    _assert_contract(limited)
    assert limited["status"] == STATUS_RATE_LIMITED
    assert limited["error"]["code"] == "LOCAL_RATE_LIMIT"
    assert limited["error"]["retry_after"] == pytest.approx(1.0)
    assert calls == 1

    clock[0] += 1.01
    assert adapter.fetch_us_quote("AAPL", environment="test")["status"] == STATUS_OK
    assert calls == 2


def test_rate_limiter_is_thread_safe_and_shared_across_adapter_instances() -> None:
    ledger = RateLimitLedger(clock=lambda: 100.0)
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(
            pool.map(
                lambda _index: ledger.acquire(
                    "global:provider",
                    requests=2,
                    window_seconds=1.0,
                ),
                range(8),
            )
        )
    assert sum(decision is None for decision in decisions) == 2
    assert [decision for decision in decisions if decision is not None] == [1.0] * 6
    assert get_process_rate_limit_ledger() is get_process_rate_limit_ledger()
    first = GlobalStockDataAdapter(rate_limiter=ledger)
    second = GlobalStockDataAdapter(rate_limiter=ledger)
    assert first.rate_limiter is second.rate_limiter is ledger
    assert GlobalStockDataAdapter().rate_limiter is get_process_rate_limit_ledger()


@pytest.mark.parametrize(
    ("executor", "expected_status"),
    [
        (
            lambda _request: FakeResponse(
                429,
                body="rate limited",
                headers={"Retry-After": "2.5"},
            ),
            STATUS_RATE_LIMITED,
        ),
        (lambda _request: FakeResponse(403, body="forbidden"), STATUS_FORBIDDEN),
        (lambda _request: FakeResponse(503, body="down"), STATUS_UPSTREAM_ERROR),
        (
            lambda _request: (_ for _ in ()).throw(TimeoutError("upstream timed out")),
            STATUS_TIMEOUT,
        ),
        (lambda _request: "", STATUS_EMPTY),
        (lambda _request: {"unexpected": "shape"}, STATUS_INVALID_PAYLOAD),
    ],
)
def test_adapter_fault_injection_has_unified_contract(
    executor: Any,
    expected_status: str,
) -> None:
    adapter = GlobalStockDataAdapter(
        executor=executor,
        rate_limiter=RateLimitLedger(clock=lambda: 0.0),
    )
    result = adapter.fetch_us_quote("AAPL", environment="test")
    _assert_contract(result)
    assert result["status"] == expected_status
    assert result["market"] == "us_equity"
    assert result["currency"] == "USD"
    assert result["source"] == "global_stock_data"
    assert result["error"] is not None
    if expected_status == STATUS_RATE_LIMITED:
        assert result["error"]["http_status"] == 429
        assert result["error"]["retry_after"] == pytest.approx(2.5)


def test_a_stock_quote_and_4h_bars_use_real_60m_aggregation() -> None:
    calls: List[Any] = []

    def executor(request: Any) -> Any:
        calls.append(request)
        if request.capability == "a_quote":
            return _quote_payload(name="贵州茅台", currency="CNY")
        return json.dumps(_a_60m_payload(), ensure_ascii=False)

    adapter = AStockDataAdapter(
        executor=executor,
        rate_limiter=RateLimitLedger(clock=lambda: 0.0),
    )
    quote = adapter.fetch_quote("600519.SH", environment="test")
    _assert_contract(quote)
    assert quote["status"] == STATUS_OK
    assert quote["market"] == "a_share"
    assert quote["currency"] == "CNY"

    fixed_now = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    bars = adapter.fetch_bars(
        "600519.SH",
        interval="4h",
        count=2,
        environment="test",
        now_utc=fixed_now,
    )
    _assert_contract(bars)
    assert bars["status"] in (STATUS_OK, "PARTIAL")
    assert bars["source_version"] == A_STOCK_COMMIT
    assert bars["data"]["interval"] == "4h"
    assert len(bars["data"]["bars"]) == 2
    for bar in bars["data"]["bars"]:
        assert bar["aggregation"] == "60m_to_4h"
        assert bar["bars_count"] == 4
        assert isinstance(bar["open"], float)
        assert isinstance(bar["volume"], float)
        assert bar["volume_unit"] == "share"
        assert bar["volume_unit_raw"] == "lot"
        assert bar["volume_multiplier"] == 100.0
    assert bars["data"]["bars"][0]["volume"] == pytest.approx(460_000.0)
    assert bars["metadata"]["aggregation"]["aggregated_count"] == 2
    assert bars["metadata"]["aggregation"]["input_count"] == 8
    assert bars["metadata"]["volume_unit"]["multiplier"] == 100.0
    assert bars["metadata"]["volume_unit"]["normalized_volume"] == pytest.approx(
        bars["metadata"]["volume_unit"]["raw_volume"] * 100.0
    )

    request = calls[-1]
    assert request.params["param"].startswith("sh600519,m60")
    assert not any(bar.get("aggregation") == "native_4h" for bar in bars["data"]["bars"])


def test_strict_bar_validation_rejects_future_duplicate_and_bad_ohlcv() -> None:
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    bars = [
        {
            "date": "2026-12-01",
            "open": "100",
            "high": "105",
            "low": "99",
            "close": "104",
            "volume": "1000",
        },
        {
            "date": "2026-12-01",
            "open": 101.0,
            "high": 106.0,
            "low": 100.0,
            "close": 105.0,
            "volume": 1100.0,
        },
        {
            "date": "2026-12-31",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 100.0,
        },
        {
            "date": "2026-12-02",
            "open": 100.0,
            "high": 99.0,
            "low": 98.0,
            "close": 101.0,
            "volume": 100.0,
        },
        {
            "date": "2026-12-03",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": -1.0,
        },
        {
            "date": "2026-12-04",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": math.nan,
        },
    ]
    result = validate_bar_series(
        bars,
        interval="1d",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
    )
    assert result.status == "PARTIAL"
    assert len(result.valid_bars) == 1
    assert result.valid_bars[0]["date"] == "2026-12-01"
    assert result.valid_bars[0]["open"] == 100.0
    codes = set(result.rejection_codes)
    assert {
        "DUPLICATE_TIMESTAMP",
        "FUTURE_BAR",
        "OHLC_HIGH_INVALID",
        "NEGATIVE_VOLUME",
        "INVALID_OHLCV_NUMBER",
    } <= codes


def test_60m_to_4h_is_market_aware_and_explicitly_unsupported() -> None:
    us_tz = ZoneInfo("America/New_York")
    us_start = datetime(2026, 12, 3, 9, 30, tzinfo=us_tz)
    us_bars = [_hourly_bar(us_start, i) for i in range(4)]
    us_now = datetime(2026, 12, 3, 17, 0, tzinfo=us_tz)
    us_result = aggregate_60m_bars_to_4h_result(
        us_bars,
        "America/New_York",
        market="us_equity",
        now_utc=us_now,
    )
    assert us_result.status == STATUS_OK
    assert len(us_result.bars) == 1
    assert us_result.bars[0]["time"] == int(us_start.timestamp())
    assert us_result.bars[0]["high"] == 104.5
    assert us_result.bars[0]["low"] == 99.0

    crypto_start = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    crypto_bars = [_hourly_bar(crypto_start, i) for i in range(4)]
    crypto_now = datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
    crypto_result = aggregate_60m_bars_to_4h_result(
        crypto_bars,
        "UTC",
        market="crypto",
        now_utc=crypto_now,
    )
    assert crypto_result.status == STATUS_OK
    assert len(crypto_result.bars) == 1

    incomplete = aggregate_60m_bars_to_4h_result(
        crypto_bars[:3],
        "UTC",
        market="crypto",
        now_utc=crypto_now,
    )
    assert incomplete.status == STATUS_UNSUPPORTED
    assert incomplete.error_code == "UNSUPPORTED_4H_AGGREGATION"

    daily_bars = [
        {
            "date": "2026-12-01",
            "open": 100.0,
            "high": 105.0,
            "low": 99.0,
            "close": 104.0,
            "volume": 1000.0,
        }
    ]
    daily_result = aggregate_60m_bars_to_4h_result(
        daily_bars,
        "UTC",
        market="crypto",
        now_utc=crypto_now,
    )
    assert daily_result.status == STATUS_UNSUPPORTED
    assert "daily" in (daily_result.error_message or "").lower()

    unknown_market = aggregate_60m_bars_to_4h_result(
        crypto_bars,
        "UTC",
        market="unreviewed_market",
        now_utc=crypto_now,
    )
    assert unknown_market.status == STATUS_UNSUPPORTED
    assert unknown_market.error_code == "UNSUPPORTED_MARKET_4H_POLICY"

    hk_tz = ZoneInfo("Asia/Hong_Kong")
    hk_bars = [
        _hourly_bar(datetime(2026, 12, 3, 9, 30, tzinfo=hk_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=hk_tz), 1),
        _hourly_bar(datetime(2026, 12, 3, 11, 30, tzinfo=hk_tz), 2),
        _hourly_bar(datetime(2026, 12, 3, 13, 30, tzinfo=hk_tz), 3),
    ]
    hk_result = aggregate_60m_bars_to_4h_result(
        hk_bars,
        "Asia/Hong_Kong",
        market="hk_equity",
        now_utc=datetime(2026, 12, 3, 17, 0, tzinfo=hk_tz),
    )
    assert hk_result.status == STATUS_UNSUPPORTED
    assert hk_result.error_code == "UNSUPPORTED_4H_AGGREGATION"


def test_60m_to_4h_accepts_session_close_labels_without_bridging_lunch() -> None:
    sh_tz = ZoneInfo("Asia/Shanghai")
    close_labeled = [
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 11, 30, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 14, 0, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 15, 0, tzinfo=sh_tz), 0),
    ]
    result = aggregate_60m_bars_to_4h_result(
        close_labeled,
        "Asia/Shanghai",
        market="a_share",
        now_utc=datetime(2026, 12, 3, 16, 15, tzinfo=sh_tz),
    )
    assert result.status == STATUS_OK
    assert len(result.bars) == 1
    assert result.bars[0]["time"] == int(datetime(2026, 12, 3, 9, 30, tzinfo=sh_tz).timestamp())
    assert result.bars[0]["bars_count"] == 4

    # End-labeled US feeds put the final 30-minute bar at 16:00. Normalization
    # must use the preceding 15:30 label as its start rather than shifting the
    # close label back a full hour and overlapping the prior bar.
    ny_tz = ZoneInfo("America/New_York")
    us_close_labeled = [
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 11, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 12, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 13, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 14, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 15, 30, tzinfo=ny_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 16, 0, tzinfo=ny_tz), 0),
    ]
    us_result = aggregate_60m_bars_to_4h_result(
        us_close_labeled,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 12, 3, 17, 0, tzinfo=ny_tz),
    )
    assert us_result.status == STATUS_OK
    assert len(us_result.bars) == 2
    assert us_result.bars[0]["bars_count"] == 4
    assert us_result.bars[1]["bars_count"] == 3
    assert us_result.bars[1]["source_span_minutes"] == 150
    assert us_result.bars[1]["partial_source_bars"] == 1


def test_gateway_does_not_fall_back_unknown_market_to_us() -> None:
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    ident = resolve_symbol_identity("AAPL").copy()
    ident["market"] = "uk_equity"
    ident["currency"] = "GBP"
    ident["timezone"] = "Europe/London"
    ident["canonical"] = "VOD.L"
    result, tried = gateway._fetch_live_bars_chain(
        ident,
        yahoo_range="1y",
        tencent_count=520,
        force_refresh=True,
    )
    assert result is None
    assert tried == ["unsupported_market:uk_equity"]


def test_gateway_quote_and_provenance_contracts_have_six_fields() -> None:
    quote = _attach_quote_contract(
        {
            "price": 100.0,
            "source": "fixture",
            "quality_status": "DELAYED",
            "updated_at": "2026-12-04T12:00:00Z",
        },
        market="us_equity",
        currency="USD",
        data_time=1764849600,
    )
    _assert_contract(quote)
    assert quote["market"] == "us_equity"
    assert quote["currency"] == "USD"
    assert quote["status"] == "DELAYED"
    assert quote["data_time"].endswith("Z")

    provenance = _attach_provenance_contract(
        {
            "source": "fixture",
            "quality_status": "EOD",
            "fetched_at": "2026-12-04T12:00:00Z",
        },
        bars=[
            {
                "date": "2026-12-04",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 1000.0,
            }
        ],
        market="us_equity",
        currency="USD",
    )
    _assert_contract(provenance)
    assert provenance["status"] == "OK"
    assert provenance["data_time"] == "2026-12-04T00:00:00Z"


def test_pit_fundamentals_cutoff_preserves_missing_and_real_zero() -> None:
    snapshot = {
        "market": "us_equity",
        "pe_ttm": 18.5,
        "market_cap": 0.0,
        "sector": "",
        "disclosed_at_utc": "2026-11-01T00:00:00Z",
        "available_at_utc": "2026-11-02T12:00:00Z",
        "provenance": {
            "source": "sec_edgar",
            "fetched_at": "2026-11-02T12:00:00Z",
            "quality_status": "EOD",
        },
    }
    early = apply_fundamentals_pit_guard(snapshot, as_of_utc="2026-11-02T11:59:59Z")
    assert early is not None
    assert early["pe_ttm"] is None
    assert early["market_cap"] is None
    assert early["sector"] is None
    assert early["pit_status"] == "PIT_EXCLUDED_FUTURE"

    late = apply_fundamentals_pit_guard(snapshot, as_of_utc="2026-11-03T00:00:00Z")
    assert late is not None
    assert late["pe_ttm"] == 18.5
    assert late["market_cap"] == 0.0
    assert late["sector"] is None
    assert late["pit_status"] == "PIT_PASS"


def _load_egress_module() -> Any:
    path = REPO_ROOT / "scripts" / "check_data_egress.py"
    spec = importlib.util.spec_from_file_location("check_data_egress_test_module", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_data_egress_checker_blocks_new_calls_and_honours_fixture_whitelist(
    tmp_path: Path,
) -> None:
    module = _load_egress_module()
    runtime_dir = tmp_path / "backend" / "runtime"
    runtime_dir.mkdir(parents=True)
    (runtime_dir / "direct.py").write_text(
        "import requests\n"
        "from urllib.request import urlopen\n"
        "requests.get('https://new-provider.example/data')\n"
        "urlopen('https://second-provider.example/data')\n",
        encoding="utf-8",
    )
    test_dir = tmp_path / "backend" / "tests" / "fixtures"
    test_dir.mkdir(parents=True)
    (test_dir / "offline_provider.py").write_text(
        "import requests\nrequests.get('https://fixture.example/data')\n",
        encoding="utf-8",
    )
    venv_dir = tmp_path / "backend" / ".venv" / "lib" / "site-packages" / "fake"
    venv_dir.mkdir(parents=True)
    (venv_dir / "third_party.py").write_text(
        "import requests\nrequests.get('https://dependency.example')\n",
        encoding="utf-8",
    )

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(module, "LEGACY_EGRESS_BASELINE", {})
        result = module.scan_tree(
            tmp_path,
            approved_modules=(),
            approved_hosts=(),
        )
    finally:
        monkeypatch.undo()

    findings = result["findings"]
    assert result["scanned_files"] == 1
    assert len(findings) == 2
    assert {item["path"] for item in findings} == {"backend/runtime/direct.py"}
    assert {item["call"] for item in findings} == {"requests.get", "urllib.request.urlopen"}


def test_data_egress_checker_allows_only_reviewed_provider_module_hosts(
    tmp_path: Path,
) -> None:
    module = _load_egress_module()
    provider_dir = tmp_path / "backend" / "data_gateway"
    provider_dir.mkdir(parents=True)
    provider = provider_dir / "providers.py"
    provider.write_text(
        "import requests\nrequests.get('https://approved.example/data')\n",
        encoding="utf-8",
    )
    approved_modules = ("backend/data_gateway/providers.py",)
    approved_hosts = ("approved.example",)

    clean = module.scan_tree(
        tmp_path,
        approved_modules=approved_modules,
        approved_hosts=approved_hosts,
    )
    assert clean["findings"] == []

    provider.write_text(
        "import requests\nrequests.get('https://unreviewed.example/data')\n",
        encoding="utf-8",
    )
    bad = module.scan_tree(
        tmp_path,
        approved_modules=approved_modules,
        approved_hosts=approved_hosts,
    )
    assert len(bad["findings"]) == 1
    assert bad["findings"][0]["kind"] == "new_host"
    assert "unreviewed.example" in bad["findings"][0]["detail"]
