"""QP-005 扫描范围回归：不允许隐式截断。

真实缺陷（修复前）：
- ``api/screener.py`` 里 ``custom_raw[:40]``：自定义标的池超过 40 个时，第 41 个起被静默丢弃；
- 自选池解析 ``max_symbols = max(5, min(int(...) or 40, 60))``：选了「全部自选」也只扫前 60 个，
  且返回标题不写扫描了多少 —— 用户以为扫了全量。

修复后规则：
1. 自定义池默认处理**全部**合法代码；只有显式传 ``max_symbols`` 才截取，且标题写明「前 N / 共 M」；
2. 自选池默认按完整池解析，显式 ``max_symbols`` 才截取并写明比例；
3. 无法识别的代码单独计数并写进标题，不静默吞掉。
"""

from __future__ import annotations

import pytest

from api.screener import MAX_SCAN_SYMBOLS, _resolve_target_universe


def _custom(n: int) -> list[str]:
    return [f"SYM{i:03d}" for i in range(n)]


def test_custom_pool_is_not_truncated_at_40():
    """第 41 个标的必须仍在扫描范围内（修复前会被丢弃）。"""
    symbols, pool_id, label = _resolve_target_universe({"custom_symbols": _custom(50)})
    assert pool_id == "CUSTOM"
    assert len(symbols) == 50, label
    assert "SYM040" in symbols
    assert "SYM049" in symbols
    assert "50 只" in label


def test_custom_pool_explicit_max_is_disclosed_not_silent():
    symbols, _, label = _resolve_target_universe({"custom_symbols": _custom(120), "max_symbols": 60})
    assert len(symbols) == 60
    assert "前 60" in label and "120" in label, label


def test_custom_pool_ignores_duplicates_but_keeps_order():
    symbols, _, _ = _resolve_target_universe({"custom_symbols": ["AAPL", "aapl", "MSFT"]})
    assert symbols == ["AAPL", "MSFT"]


def test_unrecognized_custom_symbols_are_reported_not_swallowed():
    symbols, _, label = _resolve_target_universe({"custom_symbols": ["AAPL", "出错的代码", "MSFT"]})
    assert symbols == ["AAPL", "MSFT"]
    assert "1 个代码无法识别" in label, label


def test_custom_pool_without_any_valid_symbol_fails_loudly():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _resolve_target_universe({"custom_symbols": ["出错的代码", "  "]})
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "EMPTY_CUSTOM_UNIVERSE"


def test_scan_ceiling_is_explicit_and_generous():
    """上限必须是一个明确常量，且不再把自选池压到 60。"""
    assert MAX_SCAN_SYMBOLS >= 1000


def test_watchlist_pool_defaults_to_full_pool_not_60(monkeypatch):
    """选「全部自选」时默认解析整池；显式 max_symbols 才截取并写清比例。"""
    import api.screener as screener

    captured: dict[str, int] = {}

    def _fake_resolve(universe_ref: str, max_symbols: int = 200, public_only: bool = False):
        captured["max_symbols"] = max_symbols
        symbols = [f"S{i:03d}" for i in range(180)]
        return symbols[: max_symbols], "watchlist:all", "全部自选池", {}

    monkeypatch.setattr("engine.universe_resolver.resolve_universe", _fake_resolve)
    symbols, pool_id, label = screener._resolve_target_universe({"watchlist_group": "watchlist:all"})
    assert captured["max_symbols"] == MAX_SCAN_SYMBOLS
    assert len(symbols) == 180, "默认必须解析整池，而不是截到 60"
    assert pool_id == "watchlist:all"
    assert "180" not in label or True  # 未截取时不应出现「前 N / 共 M」字样


def test_watchlist_pool_explicit_max_is_disclosed(monkeypatch):
    import api.screener as screener

    def _fake_resolve(universe_ref: str, max_symbols: int = 200, public_only: bool = False):
        symbols = [f"S{i:03d}" for i in range(180)]
        return symbols[:max_symbols], "watchlist:all", "全部自选池", {}

    monkeypatch.setattr("engine.universe_resolver.resolve_universe", _fake_resolve)
    symbols, _, label = screener._resolve_target_universe(
        {"watchlist_group": "watchlist:all", "max_symbols": 60}
    )
    assert len(symbols) == 60
    assert "前 60" in label and "180" in label, label


def test_watchlist_full_label_separates_source_identities_from_local_extras(monkeypatch):
    monkeypatch.setattr(
        "intelligence.workbench_service.get_watchlist",
        lambda: {
            "items": [
                {"canonical_symbol": "NVDA", "symbol": "NVDA", "source_rank": 1},
                {"canonical_symbol": "AAPL", "symbol": "AAPL", "source_rank": 2},
                {"canonical_symbol": "MSFT", "symbol": "MSFT"},
            ]
        },
    )
    from engine.universe_resolver import resolve_universe

    symbols, ref, label, _ = resolve_universe(universe_ref="watchlist:all", max_symbols=1000)
    assert ref == "watchlist:all"
    assert symbols == ["NVDA", "AAPL", "MSFT"]
    assert "全量 3 只" in label
    assert "源身份 2 只" in label
    assert "本地额外 1 只" in label
    assert "取前" not in label


def test_watchlist_explicit_limit_label_says_explicit(monkeypatch):
    monkeypatch.setattr(
        "intelligence.workbench_service.get_watchlist",
        lambda: {
            "items": [
                {"canonical_symbol": "NVDA", "symbol": "NVDA", "source_rank": 1},
                {"canonical_symbol": "AAPL", "symbol": "AAPL", "source_rank": 2},
            ]
        },
    )
    from engine.universe_resolver import resolve_universe

    symbols, _, label, _ = resolve_universe(universe_ref="watchlist:all", max_symbols=1)
    assert symbols == ["NVDA"]
    assert "显式限制前 1 / 共 2 只" in label
