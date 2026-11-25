from fastapi import APIRouter, Query, HTTPException
from typing import List, Optional
from data_gateway.gateway import gateway
from config import settings

router = APIRouter(prefix="/api/market", tags=["Market Data"])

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
    quote = gateway.get_quote(symbol, force_refresh=refresh)
    if quote.get("quality_status") == "UNAVAILABLE" and (quote.get("price") or 0) <= 0:
        raise HTTPException(status_code=404, detail=f"Market quote unavailable for {symbol}")
    return quote

@router.get("/quotes")
def get_batch_quotes(symbols: Optional[str] = Query(None, description="Comma-separated symbols")):
    """
    Get batch quotes for stock ticker ribbon or watchlist.
    """
    symbol_list = [s.strip().upper() for s in symbols.split(",")] if symbols else settings.DEFAULT_UNIVERSE
    results = []
    for sym in symbol_list:
        try:
            q = gateway.get_quote(sym)
            results.append(q)
        except Exception:
            continue
    return results

@router.get("/bars/{symbol}")
def get_bars(
    symbol: str,
    period: str = Query("1y", description="1mo, 3mo, 6mo, 1y, 2y, 5y"),
    interval: str = Query("1d", description="1d, 1wk")
):
    """
    Get historical OHLCV bars for candlestick charts and quantitative calculation.
    """
    bars = gateway.get_historical_bars(symbol, period=period, interval=interval)
    if not bars:
        raise HTTPException(status_code=404, detail=f"Historical bars unavailable for {symbol}")
    return bars

@router.get("/status")
def get_data_health():
    """
    Get data source health monitoring statistics.
    """
    from database import SessionLocal
    from models.market import DataSourceHealth
    db = SessionLocal()
    try:
        records = db.query(DataSourceHealth).all()
        return [
            {
                "source": r.source_name,
                "status": r.status,
                "latency_ms": r.latency_ms,
                "error_count": r.error_count,
                "last_sync": r.last_sync_at.isoformat() if r.last_sync_at else None,
                "details": r.details
            }
            for r in records
        ]
    finally:
        db.close()
