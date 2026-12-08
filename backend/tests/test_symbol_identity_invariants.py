"""证券标识统一性的回归测试（审计 03 §7 遗留项）。

两条红线：
1. 港股指数不能按美股身份处理（恒指以 HKD 计价、香港时段运行），否则顶栏币种与
   "盘前/盘中/收盘"状态会算错；
2. 同一只证券只能有一个 canonical：BRK-B 与 BRK.B 必须归一，不能把同一家公司
   拆成两只标的（自选、缓存、评分会各算各的）。
"""

from __future__ import annotations

import pytest

from data_gateway.symbols import resolve_symbol_identity

EXACT_KEYS = {"input", "canonical", "yahoo", "tencent", "stooq", "market", "timezone", "currency"}


@pytest.mark.parametrize("symbol", ["^HSI", "^HSCE", "^HSTECH"])
def test_hong_kong_indices_use_hong_kong_identity(symbol):
    ident = resolve_symbol_identity(symbol)
    assert ident["canonical"] == symbol
    assert ident["market"] == "hk_equity"
    assert ident["currency"] == "HKD"
    assert ident["timezone"] == "Asia/Hong_Kong"


@pytest.mark.parametrize("symbol", ["^GSPC", "^DJI", "^IXIC", "^VIX", "^NDX"])
def test_us_indices_keep_the_us_identity(symbol):
    ident = resolve_symbol_identity(symbol)
    assert ident["market"] == "us_equity"
    assert ident["currency"] == "USD"
    assert ident["timezone"] == "America/New_York"


@pytest.mark.parametrize(("dash", "dot"), [("BRK-B", "BRK.B"), ("BF-B", "BF.B")])
def test_class_shares_share_one_canonical(dash, dot):
    from_dash = resolve_symbol_identity(dash)
    from_dot = resolve_symbol_identity(dot)
    assert from_dash["canonical"] == dot
    assert from_dot["canonical"] == dot
    assert from_dash["yahoo"] == from_dot["yahoo"] == dot.replace(".", "-")
    assert from_dash["market"] == from_dot["market"] == "us_equity"
    # 自选/缓存以 canonical 为键：两种写法必须命中同一条记录
    assert from_dash["canonical"] == from_dot["canonical"]


def test_crypto_and_futures_are_not_rewritten_by_class_share_rule():
    btc = resolve_symbol_identity("BTC-USDT")
    assert btc["canonical"] == "BTC-USDT"
    assert btc["market"] == "crypto"
    gold = resolve_symbol_identity("GC=F")
    assert gold["canonical"] == "GC=F"
    assert gold["market"] == "us_equity"


def test_a_share_suffixes_normalize_to_one_canonical():
    assert resolve_symbol_identity("600519.SS")["canonical"] == "600519.SH"
    assert resolve_symbol_identity("600519.SH")["canonical"] == "600519.SH"
    assert resolve_symbol_identity("399001.SZ")["market"] == "a_share"


@pytest.mark.parametrize(
    "symbol",
    ["^HSI", "^GSPC", "BRK-B", "BRK.B", "AAPL", "GC=F", "BTC-USDT", "0700.HK", "600519.SS", "000300.SH"],
)
def test_identity_contract_is_exact_and_canonical_is_idempotent(symbol):
    ident = resolve_symbol_identity(symbol)
    assert set(ident) == EXACT_KEYS
    again = resolve_symbol_identity(ident["canonical"])
    assert again["canonical"] == ident["canonical"]
    assert again["market"] == ident["market"]
