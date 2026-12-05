"""QP-003 标的身份与市场识别回归。

背景（真实缺陷）：在加入 ``classify_instrument`` 之前，``resolve_symbol_identity``
只认美股/港股/A股，``VOD.L``、``CEG.UK``、``FANG.AU``、``7203.JP``、``.VIX.US``
这类代码会被静默解析成美股，随后去请求不存在的美股行情。

本文件用「不涉及任何私人自选数据」的合成代码把 13 类边界固定下来，
并守住两条底线：

1. 境外/期权/指数/加密/待识别都必须给出明确状态，不能静默归入 US；
2. 重复分类结果稳定（幂等），不会因为大小写或再次调用而漂移。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from data_gateway.symbols import (
    ETF_INSTRUMENT_CATALOG,
    KNOWN_ETF_SYMBOLS,
    SUPPORT_INVALID,
    SUPPORT_NEEDS_MARKET,
    SUPPORT_NEEDS_OPTION,
    SUPPORT_SUPPORTED,
    SUPPORT_UNSUPPORTED,
    SUPPORT_UNRESOLVED,
    classify_instrument,
    resolve_bar_instrument_meta,
)


# 13 类代表性边界输入 → (market_code, instrument_type, support_status)
BOUNDARY_CASES = [
    # 美股普通股
    ("AAPL", "US", "equity", SUPPORT_SUPPORTED),
    # 港股（保留前导零）
    ("0700.HK", "HK", "equity", SUPPORT_SUPPORTED),
    # 沪市
    ("600519.SH", "CN", "equity", SUPPORT_SUPPORTED),
    # 深市
    ("000001.SZ", "CN", "equity", SUPPORT_SUPPORTED),
    # ETF：来自可审计产品清单，按 ETF 单独分类
    ("SPY", "US", "etf", SUPPORT_SUPPORTED),
    # 指数：可作行情参考，但不是可买股票
    ("^IXIC", "US", "index", SUPPORT_SUPPORTED),
    # 期权合约：需要期权行情权限
    ("AAPL260116C00200000", "US", "option", SUPPORT_NEEDS_OPTION),
    # 英国
    ("VOD.L", "UK", "equity", SUPPORT_NEEDS_MARKET),
    # 德国
    ("SAP.DE", "DE", "equity", SUPPORT_NEEDS_MARKET),
    # 澳大利亚
    ("BHP.AX", "AU", "equity", SUPPORT_NEEDS_MARKET),
    # 日本（数字代码 + .T）
    ("7203.T", "JP", "equity", SUPPORT_NEEDS_MARKET),
    # 加密现货
    ("BTC-USDT", "CRYPTO", "crypto", SUPPORT_SUPPORTED),
    # 待识别
    ("XYZ.NA", "UNKNOWN", "unknown", SUPPORT_UNRESOLVED),
]


@pytest.mark.parametrize(("raw", "market", "kind", "status"), BOUNDARY_CASES)
def test_boundary_classes_map_to_expected_identity(raw, market, kind, status):
    result = classify_instrument(raw)
    assert result["market_code"] == market, result
    assert result["instrument_type"] == kind, result
    assert result["support_status"] == status, result


@pytest.mark.parametrize(
    "raw",
    ["VOD.L", "SAP.DE", "BHP.AX", "7203.T", "XYZ.NA", "CEG.UK", "FANG.AU", "LPK.DE", "7203.JP", "OpenAI.NA"],
)
def test_foreign_codes_never_silently_become_us_equity(raw):
    """静默归入 US 会让系统去请求根本不存在的美股行情，必须杜绝。"""
    result = classify_instrument(raw)
    assert not (result["market_code"] == "US" and result["support_status"] == SUPPORT_SUPPORTED), result


def test_source_market_label_is_authoritative_for_supported_markets():
    """原表用 .UK/.AU/.DE/.JP 标上市地；带源市场时必须按源市场归类。"""
    assert classify_instrument("CEG.UK", "UK")["market_code"] == "UK"
    assert classify_instrument("FANG.AU", "AU")["market_code"] == "AU"
    assert classify_instrument("7203.JP", "JP")["market_code"] == "JP"


def test_crypto_market_label_builds_spot_pair():
    result = classify_instrument("BTCUSD.HAS", "HAS")
    assert result["market_code"] == "CRYPTO"
    assert result["instrument_type"] == "crypto"
    assert result["support_status"] == SUPPORT_SUPPORTED
    assert result["canonical"] == "BTC-USD"


def test_index_reference_is_not_a_buyable_equity():
    result = classify_instrument(".VIX.US", "US")
    assert result["instrument_type"] == "index"
    assert "不可作为股票买入" in result["reason_zh"]


def test_verified_etf_catalog_is_explicit_sourced_and_used_for_simulation_meta():
    assert len(KNOWN_ETF_SYMBOLS) == len(ETF_INSTRUMENT_CATALOG)
    assert {
        "SPY",
        "QQQ",
        "QQQM",
        "IVV",
        "BIL",
        "TLT",
        "2800.HK",
        "3033.HK",
        "7226.HK",
    }.issubset(KNOWN_ETF_SYMBOLS)
    assert "AAPL" not in KNOWN_ETF_SYMBOLS
    assert all(sources for sources in ETF_INSTRUMENT_CATALOG.values())
    for symbol, sources in ETF_INSTRUMENT_CATALOG.items():
        assert symbol == symbol.upper()
        assert all(str(source).strip() for source in sources)

    etf = classify_instrument("SPY")
    assert etf["instrument_type"] == "etf"
    assert etf["support_status"] == SUPPORT_SUPPORTED
    assert resolve_bar_instrument_meta("SPY")["asset_type"] == "etf"
    assert classify_instrument("AAPL")["instrument_type"] == "equity"


def test_verified_etf_catalog_sources_resolve_to_repository_evidence():
    backend_root = Path(__file__).resolve().parents[1]
    for symbol, sources in ETF_INSTRUMENT_CATALOG.items():
        for source in sources:
            relative_path, separator, token = source.partition(":")
            assert separator and token, source
            source_path = backend_root / relative_path
            assert source_path.is_file(), source
            source_text = source_path.read_text(encoding="utf-8")
            assert token.split(".", 1)[0] in source_text, source
            assert symbol in source_text, (symbol, source)


def test_futures_are_rejected_before_quote_or_bar_routing():
    result = classify_instrument("NQ=F")
    assert result["instrument_type"] == "futures"
    assert result["support_status"] == SUPPORT_UNSUPPORTED
    assert "不开放" in result["reason_zh"]


def test_option_detection_tolerates_broker_strike_widths():
    """券商导出的期权代码行权价可能是 5–8 位，不能因此被判成无效代码。"""
    for raw in ("DRAM270115C55000.US", "GOOGL270319C350000.US"):
        result = classify_instrument(raw, "US")
        assert result["instrument_type"] == "option", (raw, result)
        assert result["support_status"] == SUPPORT_NEEDS_OPTION, (raw, result)


def test_classification_is_idempotent_and_case_insensitive():
    first = classify_instrument("aapl")
    second = classify_instrument("AAPL")
    assert first["identity_key"] == second["identity_key"]
    assert classify_instrument("0700.hk")["identity_key"] == classify_instrument("0700.HK")["identity_key"]


def test_unresolved_instruments_are_not_silently_dropped():
    """未识别也必须返回可保存的记录，而不是抛异常或静默丢弃。"""
    result = classify_instrument("OpenAI.NA", "NA")
    assert result["support_status"] == SUPPORT_UNRESOLVED
    assert result["reason_zh"], "未识别必须给出原因，供页面显示"
    assert result["identity_key"]


def test_control_characters_are_rejected_not_guessed():
    result = classify_instrument("AA\u0001PL")
    assert result["support_status"] == SUPPORT_INVALID
    assert result["reason_zh"]
