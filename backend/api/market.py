from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from config import settings
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import (
    InvalidSymbolError,
    has_disallowed_control_or_whitespace,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_market_tables
from models.market import DataSourceHealth

router = APIRouter(prefix="/api/market", tags=["Market Data"])


def _invalid_symbol_http(exc: InvalidSymbolError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_SYMBOL", "message": str(exc)},
    )


@router.get("/overview")
def get_market_overview():
    """
    Get top global market indices (SPY, QQQ, DIA, ^VIX) and sentiment regime.
    """
    return gateway.get_market_overview()


@router.get("/quote/{symbol}")
def get_quote(symbol: str, refresh: bool = False):
    """
    Get real-time / delayed quote with quality status and source provenance.
    """
    try:
        quote = gateway.get_quote(symbol, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)

    if quote.get("quality_status") == QualityStatus.UNAVAILABLE and (quote.get("price") or 0) <= 0:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "QUOTE_UNAVAILABLE",
                "message": f"Market quote unavailable for {symbol}",
            },
        )
    return quote


@router.get("/quotes")
def get_batch_quotes(symbols: Optional[str] = Query(None, description="Comma-separated symbols")):
    """
    Get batch quotes for stock ticker ribbon or watchlist.
    Validates every requested symbol up front and returns UNAVAILABLE items cleanly
    for valid symbols whose upstream providers are currently unreachable.
    """
    if symbols is None:
        from runtime_config import get_runtime_config
        symbol_list = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)
    else:
        if has_disallowed_control_or_whitespace(symbols):
            raise _invalid_symbol_http(
                InvalidSymbolError(
                    "Invalid control or whitespace character in symbols parameter."
                )
            )
        raw_tokens = [tok for part in symbols.split(",") if (tok := part.strip(" "))]
        if not raw_tokens:
            raise _invalid_symbol_http(
                InvalidSymbolError("At least one valid symbol is required.")
            )
        for tok in raw_tokens:
            try:
                resolve_symbol_identity(tok)
            except InvalidSymbolError as exc:
                raise _invalid_symbol_http(exc)
        symbol_list = raw_tokens

    results = []
    for sym in symbol_list:
        results.append(gateway.get_quote(sym))
    return results


@router.get("/bars/{symbol}")
def get_bars(
    symbol: str,
    period: str = Query("1y", description="5d, 1mo, 3mo, 6mo, 1y, 2y, 3y, 5y"),
    interval: str = Query("1d", description="1d, 1wk, 1mo (case-insensitive: 1D, 1W, 1M)"),
):
    """
    Get historical OHLCV bars for candlestick charts and quantitative calculation.
    Preserves bare Bar[] response shape (H3).
    """
    try:
        bars = gateway.get_historical_bars(symbol, period=period, interval=interval)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )

    if not bars:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "BARS_UNAVAILABLE",
                "message": f"Historical bars unavailable for {symbol}",
            },
        )
    return bars


@router.get("/fundamentals/{symbol}")
def get_fundamentals(symbol: str, refresh: bool = False):
    """
    Get real financial fundamental metrics snapshot (22 nullable fields) with provenance.
    """
    try:
        snapshot = gateway.get_fundamentals(symbol, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)

    prov = snapshot.get("provenance") or {}
    if prov.get("quality_status") == QualityStatus.UNAVAILABLE:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "FUNDAMENTALS_UNAVAILABLE",
                "message": f"Fundamental data unavailable for {symbol}",
                "fallback_chain_tried": prov.get("fallback_chain_tried", []),
            },
        )
    return snapshot


@router.get("/status")
def get_data_health():
    """
    Get data source health monitoring statistics.
    """
    ensure_market_tables()
    db = SessionLocal()
    try:
        records = (
            db.query(DataSourceHealth)
            .order_by(DataSourceHealth.source_name.asc())
            .all()
        )
        return [
            {
                "source": r.source_name,
                "status": r.status,
                "latency_ms": r.latency_ms,
                "error_count": r.error_count,
                "last_sync": r.last_sync_at.isoformat() if r.last_sync_at else None,
                "details": r.details,
            }
            for r in records
        ]
    finally:
        db.close()

