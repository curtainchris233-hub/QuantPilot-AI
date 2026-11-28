"""K-Line Trend Workbench (Chanlun + Multi-TF Resonance + Replay + Delta Alerts) Router."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from data_gateway.symbols import InvalidSymbolError
from schemas.trend import (
    PineScriptExportResponse,
    TrendAlertsListResponse,
    TrendAlertsMarkReadResponse,
    TrendAnalysisResponse,
    WatchlistTrendSummaryResponse,
)
from trend.monitor import list_trend_alerts, mark_trend_alerts_read, scan_watchlist_trends
from trend.service import TrendDataUnavailableError, analyze_symbol_trend

router = APIRouter(prefix="/api/trend", tags=["K-Line Trend Workbench"])


@router.get(
    "/analyze/{symbol}",
    response_model=TrendAnalysisResponse,
    response_model_exclude_unset=True,
)
def get_symbol_trend_analysis(
    symbol: str,
    interval: str = Query("1d", description="1mo | 1wk | 1d | 60m"),
    period: Optional[str] = Query(None, description="Optional window override (e.g. 6mo, 1y, 2y, 3y)"),
    cutoff_index: Optional[int] = Query(None, ge=0, description="Anti-lookahead replay cutoff bar index"),
    allow_short: bool = Query(False, description="Enable bidirectional short setups in addition to long"),
    reveal_outcome: bool = Query(False, description="Evaluate post-cutoff outcome when cutoff_index is active"),
    preset: str = Query("practical", description="Chanlun preset: practical | strict | loose"),
    ma_filter: bool = Query(False, description="Tag counter-trend signals against causal MA60"),
    refresh: bool = Query(False, description="Force refresh upstream K-line data"),
):
    """Run deterministic Chanlun decomposition, multi-TF stage verdict, structural plan & replay."""
    try:
        return analyze_symbol_trend(
            symbol=symbol,
            interval=interval,
            period=period,
            cutoff_index=cutoff_index,
            allow_short=allow_short,
            reveal_outcome=reveal_outcome,
            force_refresh=refresh,
            preset=preset,
            ma_trend_filter=ma_filter,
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
    except TrendDataUnavailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_TREND_DATA", "message": str(exc)},
        )


@router.get(
    "/watchlist/summary",
    response_model=WatchlistTrendSummaryResponse,
    response_model_exclude_unset=True,
)
def get_watchlist_trend_summary(refresh: bool = Query(False)):
    """Return multi-timeframe resonance radar for all personal watchlist symbols & detect new deltas."""
    return scan_watchlist_trends(trigger_alerts=True, force_refresh=refresh)


@router.post(
    "/watchlist/scan",
    response_model=WatchlistTrendSummaryResponse,
    response_model_exclude_unset=True,
)
def trigger_watchlist_delta_scan(payload: Dict[str, Any] = Body(default={})):
    """Force scan personal watchlist for structural changes and emit delta-only alerts / webhooks."""
    force = bool(payload.get("refresh", True))
    return scan_watchlist_trends(trigger_alerts=True, force_refresh=force)


@router.get(
    "/alerts",
    response_model=TrendAlertsListResponse,
    response_model_exclude_unset=True,
)
def get_trend_alerts(
    unread_only: bool = Query(False),
    limit: int = Query(40, ge=1, le=100),
):
    """List persisted structural delta alerts with unread badge count."""
    return list_trend_alerts(unread_only=unread_only, limit=limit)


@router.post(
    "/alerts/mark-read",
    response_model=TrendAlertsMarkReadResponse,
    response_model_exclude_unset=True,
)
def mark_alerts_read(payload: Dict[str, Any] = Body(default={})):
    """Mark a single alert (`alert_id`) or all alerts (`all: true`) as read."""
    alert_id = payload.get("alert_id")
    mark_all = bool(payload.get("all"))
    return mark_trend_alerts_read(
        alert_id=int(alert_id) if alert_id is not None else None,
        mark_all=mark_all,
    )


@router.get(
    "/{symbol}/pine",
    response_model=PineScriptExportResponse,
    response_model_exclude_unset=True,
)
def get_symbol_pine_script(
    symbol: str,
    interval: str = Query("1d", description="1mo | 1wk | 1d | 60m"),
    allow_short: bool = Query(False, description="Enable bidirectional short setups"),
    preset: str = Query("practical", description="Chanlun preset: practical | strict | loose"),
    entry: Optional[float] = Query(None, description="Optional custom entry price override"),
    stop_loss: Optional[float] = Query(None, description="Optional custom stop-loss override"),
    target_1: Optional[float] = Query(None, description="Optional custom Target 1 override"),
    target_2: Optional[float] = Query(None, description="Optional custom Target 2 override"),
    verdict: Optional[str] = Query(None, description="Optional desk verdict label override"),
    p_win: Optional[float] = Query(None, description="Optional calibrated win probability override"),
    ev_r: Optional[float] = Query(None, description="Optional expected value in R override"),
    refresh: bool = Query(False, description="Force refresh upstream K-line data"),
):
    """Export clean-room MIT TradingView Pine Script v6 plan & Chanlun Zhongshu indicator."""
    from services.pine_export import export_symbol_pine_script

    try:
        return export_symbol_pine_script(
            symbol=symbol,
            interval=interval,
            allow_short=allow_short,
            preset=preset,
            entry_override=entry,
            stop_override=stop_loss,
            target_1_override=target_1,
            target_2_override=target_2,
            verdict_override=verdict,
            p_win_override=p_win,
            ev_r_override=ev_r,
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
    except TrendDataUnavailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_TREND_DATA", "message": str(exc)},
        )
