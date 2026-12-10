"""V2.0 W0 真实性守卫：账户权益缺失不得用 10 万美元顶替，名义推演必须披露口径。"""

import datetime as dt

import pytest

import trading.execution_service as execution_service
import trading.trade_laws as trade_laws
from trading.portfolio_diagnostics import _resolve_basket

RATES = {"USD": 1.0, "CNY": 7.2, "HKD": 7.8}


def test_symbol_trade_laws_without_account_equity_fails_closed(monkeypatch):
    """账户权益缺失/为 0 时，18 法则必须拒绝，而不是按 10 万美元批准仓位。"""
    monkeypatch.setattr(execution_service, "_ensure_defaults", lambda db: (object(), object()))
    monkeypatch.setattr(execution_service, "_serialize_policy", lambda policy: {})
    monkeypatch.setattr(
        execution_service,
        "_load_account_risk_context",
        lambda db, acct, canonical: {},
    )
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    payload = {
        "symbol": "NVDA",
        "side": "BUY",
        "metrics": {
            "last_bar_date": today,
            "last_close": 100.0,
            "atr14": 2.0,
            "avg_volume_20d": 1_000_000,
            "avg_dollar_volume_20d": 100_000_000,
        },
        "entry_price": 100.0,
        "stop_loss_price": 95.0,
        "target_1_price": 110.0,
        "target_2_price": 120.0,
        "thesis": "测试用论点",
        "invalidation": "跌破 95 失效",
        "p_win": 0.55,
    }

    result = trade_laws.evaluate_symbol_trade_laws(payload)

    assert result["verdict"] == "NO_GO"
    assert result["equity"] == 0.0
    assert result["veto_equivalent"] == "VETO_BLOCK"
    details = " ".join(str(item.get("detail") or "") for item in result["results"])
    assert "账户有效净值" in details


def test_preview_basket_discloses_notional_100k_basis(monkeypatch):
    """账户没有可用权益时，自选观察池预演必须标明按名义 10 万美元试算。"""
    monkeypatch.setattr(
        execution_service,
        "get_aggregated_portfolio",
        lambda: {"totals_by_currency": {}, "positions": []},
    )
    import intelligence.workbench_service as workbench_service

    monkeypatch.setattr(workbench_service, "get_watchlist", lambda: ["NVDA", "AAPL", "0700.HK"])

    basket = _resolve_basket(custom_items=None, public_only=False, rates_per_usd=RATES)

    assert basket["source_mode"] == "WATCHLIST_PREVIEW"
    assert basket["equity_basis"] == "NOTIONAL_100K"
    assert "示例篮子" in basket["source_note_zh"]
    assert "不是你的自选" in basket["source_note_zh"]
    assert "名义基准" in basket["source_note_zh"]
    assert "不是真实账户权益" in basket["source_note_zh"]


def test_custom_basket_is_always_notional():
    basket = _resolve_basket(
        custom_items=[
            {"symbol": "NVDA", "weight_pct": 60},
            {"symbol": "AAPL", "weight_pct": 40},
        ],
        public_only=False,
        rates_per_usd=RATES,
    )
    assert basket["source_mode"] == "CUSTOM_BASKET"
    assert basket["equity_basis"] == "NOTIONAL_100K"
    assert basket["total_equity_usd"] == pytest.approx(100_000.0)


def test_personal_watchlist_never_auto_seeds():
    """首次读取没有自选就是空：708 只系统目录不得自动变成「我的自选」。"""
    from intelligence.workbench_service import (
        get_watchlist,
        invalidate_watchlist_cache,
        replace_watchlist,
    )

    previous = list(get_watchlist()["items"])
    try:
        replace_watchlist([])
        invalidate_watchlist_cache()
        assert get_watchlist()["items"] == []
    finally:
        if previous:
            replace_watchlist(previous)
        invalidate_watchlist_cache()


def test_holdings_basket_without_account_equity_discloses_holdings_value(monkeypatch):
    """有持仓但账户权益不可用：按持仓市值口径披露，不假装 10 万美元账户。"""
    monkeypatch.setattr(
        execution_service,
        "get_aggregated_portfolio",
        lambda: {
            "totals_by_currency": {},
            "positions": [
                {"symbol": "NVDA", "quantity": 10, "market_value": 1200.0, "currency": "USD"},
                {"symbol": "AAPL", "quantity": 5, "market_value": 800.0, "currency": "USD"},
            ],
        },
    )
    basket = _resolve_basket(custom_items=None, public_only=False, rates_per_usd=RATES)
    assert basket["source_mode"] == "HOLDINGS"
    assert basket["equity_basis"] == "HOLDINGS_VALUE"
    assert basket["total_equity_usd"] == pytest.approx(2000.0)
    assert "持仓市值口径" in basket["source_note_zh"]
    assert "不等于真实账户权益" in basket["source_note_zh"]
