"""Guard deterministic visual fixtures against personal watchlist leakage."""

from __future__ import annotations

import json
import re
from pathlib import Path

SAFE_GROUP_NAMES = {f"示例主题 {index:02d}" for index in range(1, 7)}
SAFE_SYMBOLS = {
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "SPY",
    "QQQ",
    "DIA",
    "GLD",
    "TLT",
    "IWM",
    "COST",
    "WMT",
    "JPM",
    "V",
    "MA",
    "PLTR",
    "SMH",
    "SOXX",
    "XLK",
    "BTC-USDT",
    "ETH-USDT",
    "SOL-USDT",
}
SAMPLE_TIME = "2026-01-05T00:00:00+00:00"
SAMPLE_BAR_DATES = [
    "2026-01-02",
    "2026-01-03",
    "2026-01-04",
    "2026-01-05",
    "2026-01-06",
    "2026-01-07",
]
RECORDED_SOURCE_TOKENS = (
    "yahoo",
    "yfinance",
    "tencent",
    "okx",
    "binance",
    "bybit",
    "coinbase",
    "coingecko",
    "kraken",
    "forexfactory",
    "faireconomy",
    "cboe",
    "nasdaq",
    "sec_edgar",
    "federal_reserve",
    "finra",
    "nyfed",
    "stooq",
    "stocktwits",
    "polygon",
    "finnhub",
    "tiingo",
    "quandl",
    "tushare",
    "akshare",
    "eastmoney",
    "longbridge",
    "openbb",
    "腾讯",
    "芝加哥期权",
    "纳斯达克",
    "美国证监会",
    "美联储",
    "纽约联储",
    "长桥",
    "东方财富",
)


def _fixture() -> dict:
    path = Path(__file__).resolve().parents[2] / "frontend/e2e/fixtures/design-api.fixtures.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _public_catalog() -> dict:
    path = (
        Path(__file__).resolve().parents[1]
        / "intelligence"
        / "default_watchlist_catalog.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def test_public_catalog_is_small_and_has_no_private_group_taxonomy():
    catalog = _public_catalog()
    assert 20 <= len(catalog["items"]) <= 64
    assert 6 <= len(catalog["groups"]) <= 8
    assert "public sample" in str(catalog.get("source_note") or "").lower()
    for group in catalog["groups"]:
        assert not re.match(r"^\d{2}[A-Z]?｜", str(group.get("name") or ""))


def test_private_evidence_manifest_entries_are_not_published():
    manifest_path = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "qp38"
        / "证据"
        / "PRIVATE_EVIDENCE_MANIFEST.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest["entries"]
    assert manifest["entry_count"] == len(entries)
    assert entries

    repository_root = Path(__file__).resolve().parents[2]
    published = [
        str(entry["repository_path"])
        for entry in entries
        if (repository_root / str(entry["repository_path"])).exists()
    ]
    assert published == [], (
        "Private evidence must remain outside the public repository: "
        + ", ".join(published)
    )


def test_fixture_never_keeps_private_group_taxonomy_or_catalog_total():
    path = Path(__file__).resolve().parents[2] / "frontend/e2e/fixtures/design-api.fixtures.json"
    fixture_text = path.read_text(encoding="utf-8")
    assert not re.search(r"\d{2}[A-Z]?｜", fixture_text)

    endpoints = _fixture()["endpoints"]
    for node in _walk(endpoints):
        if "watchlist_total" in node:
            assert node["watchlist_total"] == 32
        groups = node.get("watchlist_groups")
        if not isinstance(groups, list):
            continue
        for group in groups:
            assert re.fullmatch(r"sample-group-\d{2}", str(group.get("id") or ""))
            assert group.get("group_id") == group.get("id")
            assert group.get("label_zh") in SAFE_GROUP_NAMES
            assert group.get("description_zh") == "确定性示例分组"
            assert set(group.get("symbols") or []) <= SAFE_SYMBOLS
            assert group.get("count") == len(group.get("symbols") or [])


def test_watchlist_fixture_uses_only_sanitized_groups_and_symbols():
    endpoints = _fixture()["endpoints"]
    group_payload = endpoints["/api/workbench/watchlist/groups"]["groups"]
    assert group_payload
    assert endpoints["/api/workbench/watchlist/groups"]["count"] == len(group_payload)
    for group in group_payload:
        assert group["name"] in SAFE_GROUP_NAMES
        assert set(group["symbols"]) <= SAFE_SYMBOLS
        assert group["count"] == len(group["symbols"])

    watchlist_payload = endpoints["/api/workbench/watchlist"]
    watchlist = watchlist_payload["items"]
    assert watchlist
    assert watchlist_payload["count"] == len(watchlist)
    for item in watchlist:
        assert item["symbol"] in SAFE_SYMBOLS
        assert item["group"] in SAFE_GROUP_NAMES
        assert item["note"] == ""
        assert item["in_portfolio"] is False


def test_nested_workbench_pulse_watchlist_is_sanitized():
    pulse_payload = _fixture()["endpoints"]["/api/workbench/pulse"]["watchlist"]
    pulse = pulse_payload["items"]
    assert pulse
    assert pulse_payload["count"] == len(pulse)
    for item in pulse:
        assert item["symbol"] in SAFE_SYMBOLS
        assert item["group"] in SAFE_GROUP_NAMES
        assert item["in_portfolio"] is False


def test_fixture_cannot_advertise_live_trading_or_fake_email_delivery():
    endpoints = _fixture()["endpoints"]
    for node in _walk(endpoints):
        for key in (
            "can_execute_live",
            "can_submit_live_order",
            "live_channel_enabled",
            "live_trading_unlocked",
            "live_unlocked",
        ):
            if key in node:
                assert node[key] is False, f"{key} must stay closed in public fixtures"
        for key in ("live_trading_locked", "requires_second_confirmation"):
            if key in node:
                assert node[key] is True, f"{key} must stay locked in public fixtures"
        for key in ("delivery_stage", "latest_delivery_stage"):
            if key in node:
                assert node[key] != "PROVIDER_ACCEPTED"
        if "email_configured" in node:
            assert node["email_configured"] is False


def test_account_deployment_and_signal_fixtures_are_synthetic():
    endpoints = _fixture()["endpoints"]

    active = endpoints["/api/signals/active"]
    assert active["account_equity"] == 100000
    assert active["as_of"] == "2026-01-05T00:00:00+00:00"
    for key in ("l1_risk_exits", "l2_trade_opportunities", "l3_watchlist"):
        for item in active[key]:
            assert item["price"] == 100
            assert item["change_percent"] == 0
            assert item["price_as_of"] == "2026-01-05T00:00:00+00:00"

    accounts = endpoints["/api/trading/accounts"]
    assert accounts["count"] == 1
    assert accounts["accounts"][0]["id"] == 9001
    assert accounts["accounts"][0]["name"] == "示例模拟账户"
    assert accounts["accounts"][0]["access_mode"] == "READ_ONLY_PAPER"
    snapshot = accounts["accounts"][0]["latest_snapshot"]
    assert snapshot["total_equity"] == 100000
    assert snapshot["available_cash"] == 98400
    assert snapshot["holdings_value"] == 1600
    assert all(position["symbol"] in SAFE_SYMBOLS for position in snapshot["positions"])

    deployments = endpoints["/api/engine/deployments"]
    assert deployments["count"] == 2
    assert [item["id"] for item in deployments["items"]] == [9101, 9102]
    assert [item["name_zh"] for item in deployments["items"]] == [
        "示例模拟策略 01",
        "示例模拟策略 02",
    ]
    for item in deployments["items"]:
        assert item["initial_capital"] == item["current_equity"] == 100000
        assert item["total_virtual_trades"] == 0
        assert item["visibility"] == "PUBLIC"
        account = endpoints[f"/api/engine/deployments/{item['id']}/virtual-account"]
        assert account["deployment"]["id"] == item["id"]
        assert account["positions"] == []
        assert account["orders"] == []
        assert account["equity_curve"]
        assert all(point["equity"] == 100000 for point in account["equity_curve"])

    signals = endpoints["/api/engine/formal-signals"]
    assert signals["count"] == 3
    assert [item["id"] for item in signals["items"]] == [9301, 9302, 9303]
    assert [item["symbol"] for item in signals["items"]] == ["AAPL", "MSFT", "NVDA"]
    for item in signals["items"]:
        assert item["signal_uid"].startswith("sample-signal-")
        assert item["data_quality"] == "SAMPLE"
        assert item["ret_1d_pct"] is None
        assert item["delivery_status"] == "NOT_CONFIGURED"


def test_fixture_session_is_synthetic_read_only_and_private_domains_are_zeroed():
    endpoints = _fixture()["endpoints"]

    session = endpoints["/api/qp/session"]
    assert session["authenticated"] is True
    assert session["role"] == "local_owner"
    assert session["access_tier"] == "FIXTURE_READ_ONLY"
    assert session["can_access_private"] is True
    assert session["can_mutate"] is False
    assert session["can_execute_live"] is False

    audit = endpoints["/api/engine/deployments/deviation-audit"]
    assert audit["virtual_execution_audit"]["total_orders"] == 0
    assert audit["virtual_execution_audit"]["filled_count"] == 0
    assert audit["recent_oms_fills"] == []
    assert audit["position_ownership"] == []

    autopilot = endpoints["/api/engine/autopilot/status"]
    assert autopilot["fleet_count"] == 2
    assert autopilot["total_equity"] == 200000
    assert autopilot["total_virtual_trades"] == 0
    assert autopilot["recent_orders"] == []
    assert all(item["name_zh"].startswith("示例模拟策略 ") for item in autopilot["deployments"])


def test_fixture_has_no_recorded_sources_sentinel_values_or_live_timestamps():
    path = Path(__file__).resolve().parents[2] / "frontend/e2e/fixtures/design-api.fixtures.json"
    fixture_text = path.read_text(encoding="utf-8")
    lowered = fixture_text.lower()
    payload = json.loads(fixture_text)

    for token in RECORDED_SOURCE_TOKENS:
        assert token not in lowered, f"recorded source leaked into fixture: {token}"
    for sentinel in (
        "205874.7",
        "150.57",
        "262985282",
        "99,472.53",
        "59616.00",
        "1334166.58",
        "200160.02",
        "222361.1",
        "207039.17",
        "226256994304",
        "c8547cccf0f2eb1929ad6a4efae11d51cabdb44deed07e8ba91fbd59a960da74",
        "cdbc015db63fd0dd4c9b4ec40b8f69bb2344121346cb64efcb027bc68694a9e2",
    ):
        assert sentinel not in fixture_text, f"recorded market value leaked into fixture: {sentinel}"
    assert not re.search(r"\b2026-12-0[1-9]T\d{2}:\d{2}", fixture_text)
    assert "fixture_sample" in lowered
    assert "synthetic" in lowered
    assert "不包含录制行情" in payload["__comment__"]
    assert "deterministic synthetic fixture" in payload["generated_from"]


def test_fixture_has_no_personal_emails_paths_or_credential_like_tokens():
    path = Path(__file__).resolve().parents[2] / "frontend/e2e/fixtures/design-api.fixtures.json"
    fixture_text = path.read_text(encoding="utf-8")

    for match in re.finditer(
        r"[A-Z0-9._%+-]+@([A-Z0-9.-]+\.[A-Z]{2,})",
        fixture_text,
        flags=re.IGNORECASE,
    ):
        domain = match.group(1).lower()
        assert (
            domain in {"example.com", "example.invalid"}
            or domain.endswith(".example.com")
            or domain.endswith(".example.invalid")
        ), f"non-placeholder email domain leaked: {domain}"

    assert not re.search(
        r'(?:^|[\"\'\\s])(?:/Users/|/home/|/private/tmp/|/var/folders/|[A-Za-z]:\\\\Users\\\\)',
        fixture_text,
        flags=re.IGNORECASE,
    )
    assert not re.search(
        r"\b(?:sk-|re_|ghp_|github_pat_|xox[baprs]-|AKIA[0-9A-Z]{16})[\w.-]{12,}",
        fixture_text,
    )
    assert not re.search(r"Bearer\s+[\w._~+/=-]{16,}", fixture_text, flags=re.IGNORECASE)


def test_every_bar_fixture_is_deterministic_sample_data():
    endpoints = _fixture()["endpoints"]
    bar_endpoints = {
        path: payload
        for path, payload in endpoints.items()
        if path.startswith("/api/market/bars/")
    }
    assert len(bar_endpoints) >= 15
    for path, bars in bar_endpoints.items():
        assert isinstance(bars, list) and len(bars) == 6, path
        for index, bar in enumerate(bars):
            base = 100 + index * 2
            assert bar == {
                "date": SAMPLE_BAR_DATES[index],
                "open": base - 1,
                "high": base + 2,
                "low": base - 2,
                "close": base + 0.5,
                "volume": 1_000_000 + index * 100_000,
            }, path


def test_quotes_signals_screener_and_daily_brief_are_explicit_samples():
    endpoints = _fixture()["endpoints"]

    quote = endpoints["/api/market/quote/NVDA"]
    assert quote["price"] == 100
    assert quote["change"] == 0
    assert quote["change_percent"] == 0
    assert quote["source"] == "FIXTURE_SAMPLE"
    assert quote["quality_status"] == "SAMPLE"
    assert quote["updated_at"] == SAMPLE_TIME
    assert quote["fallback_chain_tried"] == ["FIXTURE_SAMPLE"]

    for quote_item in endpoints["/api/market/quotes"]:
        assert quote_item["price"] == 100
        assert quote_item["change_percent"] == 0
        assert quote_item["source"] == "FIXTURE_SAMPLE"
        assert quote_item["quality_status"] == "SAMPLE"
        assert quote_item["updated_at"] == SAMPLE_TIME

    for sector in endpoints["/api/market/sectors"]["items"]:
        assert sector["price"] == 100
        assert sector["change_percent"] == 0
        assert sector["source"] == "FIXTURE_SAMPLE"
        assert sector["quality_status"] == "SAMPLE"

    screener = endpoints["/api/screener/scan"]
    assert screener["all_items"]
    for item in screener["all_items"]:
        assert item["price"] == 100
        assert item["change_percent"] == 0
        assert item["price_quality"] == "SAMPLE"
        assert item["price_as_of"] == SAMPLE_TIME

    daily = endpoints["/api/signals/daily-brief"]
    assert daily["markdown"].startswith("# 示例晨报")
    assert "合成测试数据" in daily["markdown"]
    assert "合成测试数据" in daily["html"]
    assert "FIXTURE" not in daily["markdown"]
    assert not re.search(
        r"(?:10Y|VIX|AAPL|NVDA|META|600519\.SH|000001\.SZ).*?\d+(?:\.\d+)?%",
        daily["markdown"],
    )


def test_news_and_source_catalog_metadata_are_synthetic():
    endpoints = _fixture()["endpoints"]
    news = endpoints["/api/intelligence/news"]
    assert news["count"] == len(news["items"])
    assert news["quality_status"] == "SAMPLE"
    assert news["sources_used"] == ["FIXTURE_SAMPLE"]
    for item in news["items"]:
        assert item["title"] == "示例研究提醒（合成数据）"
        assert "合成测试数据" in item["summary"]
        assert item["url"] == "https://example.com/sample-fixture"
        assert item["source"] == "FIXTURE_SAMPLE"
        assert item["published_at"] == SAMPLE_TIME

    catalog = endpoints["/api/intelligence/data-catalog"]
    for source in catalog["sources"]:
        assert source["source_id"] == "FIXTURE_SAMPLE"
        assert "示例数据源" in source["name_zh"]
        assert "合成测试数据" in source["plain_summary_zh"]

    provider_catalog = endpoints["/api/market/providers/catalog"]
    for provider in provider_catalog["providers"]:
        assert provider["id"] == "FIXTURE_SAMPLE"
        assert provider["name"] == "示例数据源（非真实来源）"
        assert provider["tier"] == "SAMPLE"
        assert provider["last_sync"] == SAMPLE_TIME
    for chain in provider_catalog["fallback_chains"].values():
        assert all("示例数据源" in item or item in {"local_db", "local_db_cache"} for item in chain)
        assert all(token not in " ".join(chain).lower() for token in RECORDED_SOURCE_TOKENS)


def test_trading_diagnostics_contains_only_synthetic_money_and_risk_values():
    diagnostics = _fixture()["endpoints"]["/api/trading/portfolio/diagnostics"]
    assert diagnostics["fx_quality"] == "SAMPLE"
    assert diagnostics["fx_rates_per_usd"] == {
        "USD": 1,
        "CNY": 1,
        "HKD": 1,
        "USDT": 1,
        "USDC": 1,
    }
    assert diagnostics["summary"]["top3_concentration_pct"] == 0
    assert diagnostics["summary"]["annualized_vol_pct"] == 0
    assert diagnostics["summary"]["diversification_benefit_pct"] == 0
    assert diagnostics["summary"]["avg_pairwise_corr"] == 0.25
    assert diagnostics["summary"]["ledoit_wolf_shrinkage"] == 0.5

    for bucket in diagnostics["multi_fx_totals"].values():
        assert bucket["total_equity"] == 100000
        assert bucket["holdings_value"] == 100000
        assert bucket["cvar_95_1d_amount"] == 1000

    for position in diagnostics["positions"]:
        assert position["value_by_fx"] == {"CNY": 1600, "USD": 1600, "HKD": 1600}
        assert position["current_weight_pct"] == 0
        assert position["risk_contribution_pct"] == 0
        assert position["beta_spy"] == 1

    for scenario in diagnostics["stress_scenarios"]:
        assert scenario["title_zh"] == (
            "合成测试数据，仅用于界面布局与回归测试，"
            "不代表真实行情、新闻、交易或投资建议。"
        )
        assert scenario["worst_driver_shock_pct"] == 0
        for bucket in scenario["multi_fx"].values():
            assert bucket["total_shock_pnl"] == 0
            assert bucket["asset_shock_pnl"] == 0
            assert bucket["fx_shock_pnl"] == 0
            assert bucket["shock_pct"] == 0
            assert bucket["post_stress_nav"] == 100000

    assert all(value == 0.25 for row in diagnostics["correlation_grid"] for value in row)
    for left, row in diagnostics["correlation_matrix"].items():
        for right, value in row.items():
            assert value == (1 if left == right else 0.25)
