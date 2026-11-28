"""Orderflow Lens API Router (`v3.6` Track C).

Exposes `GET /api/orderflow/{symbol}` with mandatory 3-tier delta provenance
(`TRUE` / `LTF_PROXY` / `BAR_PROXY`), session-anchored CVD, Delta Pulse heatmap/climax,
and Active-Leg Net-Delta Price Profile (`POC` / `dPOC`).
"""

from fastapi import APIRouter, HTTPException, Query

from data_gateway.symbols import InvalidSymbolError
from orderflow.service import OrderflowDataUnavailableError, analyze_symbol_orderflow
from schemas.orderflow import OrderflowAnalysisResponse

router = APIRouter(prefix="/api/orderflow", tags=["Orderflow Lens"])


@router.get(
    "/{symbol}",
    response_model=OrderflowAnalysisResponse,
    response_model_exclude_unset=True,
)
def get_symbol_orderflow(
    symbol: str,
    interval: str = Query("1d", description="1d | 60m"),
    lookback: int = Query(160, ge=30, le=400, description="Number of bars to analyze"),
    anchor: str = Query("session", description="session | continuous"),
    refresh: bool = Query(False, description="Force refresh upstream bars / Binance taker-buy data"),
):
    """Run strictly causal Orderflow Lens (CVD, Delta Pulse, Leg Delta Profile) with honest delta provenance."""
    try:
        return analyze_symbol_orderflow(
            symbol=symbol,
            interval=interval,
            lookback=lookback,
            anchor=anchor,
            force_refresh=refresh,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )
    except OrderflowDataUnavailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_ORDERFLOW_DATA", "message": str(exc)},
        )
