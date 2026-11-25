"""Workbench Pulse, Personal Multi-Market Watchlist, News Feed & Event Impact API."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from data_gateway.symbols import InvalidSymbolError
from intelligence.event_analyzer import analyze_market_event
from intelligence.news_service import get_market_news
from intelligence.workbench_service import (
    add_watchlist_item,
    get_watchlist,
    get_workbench_pulse,
    remove_watchlist_item,
    replace_watchlist,
)

router = APIRouter(tags=["Workbench & Market Intelligence"])


def _invalid_symbol_http(exc: InvalidSymbolError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_SYMBOL", "message": str(exc)},
    )


@router.get("/api/workbench/pulse")
def workbench_pulse(refresh: bool = Query(False, description="Force refresh live quotes")):
    """Cross-market global pulse (US/HK/CN/Macro), session clocks, watchlist quotes, movers, and earnings radar."""
    return get_workbench_pulse(refresh=refresh)


@router.get("/api/workbench/watchlist")
def workbench_get_watchlist():
    """Return persisted personal multi-market watchlist."""
    return get_watchlist()


@router.put("/api/workbench/watchlist")
def workbench_replace_watchlist(payload: Dict[str, Any] = Body(...)):
    """Replace the entire personal watchlist with validated multi-market entries."""
    items = payload.get("items")
    try:
        return replace_watchlist(items)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_WATCHLIST", "message": str(exc)},
        )


@router.post("/api/workbench/watchlist/items")
def workbench_add_watchlist_item(payload: Dict[str, Any] = Body(...)):
    """Add or update a single symbol in the personal watchlist."""
    symbol = str(payload.get("symbol") or "").strip()
    if not symbol:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": "请输入股票代码，例如 NVDA、0700.HK 或 600519.SH。"},
        )
    group = payload.get("group")
    note = payload.get("note")
    try:
        watchlist, entry, existed = add_watchlist_item(
            symbol=symbol,
            group=str(group) if group is not None else None,
            note=str(note) if note is not None else None,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "WATCHLIST_LIMIT", "message": str(exc)},
        )
    return {
        "status": "UPDATED" if existed else "ADDED",
        "item": entry,
        "watchlist": watchlist,
    }


@router.delete("/api/workbench/watchlist/items/{symbol}")
def workbench_remove_watchlist_item(symbol: str):
    """Remove a symbol from the personal watchlist."""
    try:
        watchlist, removed = remove_watchlist_item(symbol)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    return {
        "status": "REMOVED" if removed else "NOT_FOUND",
        "watchlist": watchlist,
    }


@router.get("/api/intelligence/news")
def intelligence_market_news(
    scope: str = Query("all", description="all | watchlist | us | hk | cn | macro"),
    symbol: Optional[str] = Query(None, description="Optional single symbol filter"),
    limit: int = Query(30, ge=1, le=60),
    refresh: bool = Query(False),
):
    """Multi-source market dynamics & watchlist-linked news feed with honest provenance."""
    try:
        return get_market_news(scope=scope, symbol=symbol, limit=limit, refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )


@router.post("/api/intelligence/analyze-event")
def intelligence_analyze_event(payload: Dict[str, Any] = Body(...)):
    """Generate an evidence-grounded impact analysis for a news item or market dynamic."""
    raw_syms = payload.get("symbols") or payload.get("affected_symbols")
    symbols: Optional[List[str]] = raw_syms if isinstance(raw_syms, list) else None
    try:
        return analyze_market_event(
            news_id=payload.get("news_id"),
            title=payload.get("title"),
            summary=payload.get("summary"),
            source=payload.get("source"),
            url=payload.get("url"),
            published_at=payload.get("published_at"),
            market=payload.get("market"),
            category=payload.get("category"),
            symbols=symbols,
            force_refresh=bool(payload.get("refresh", False)),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_EVENT", "message": str(exc)},
        )
