"""FastAPI Router for v3.5 5Y Calibrated LightGBM Radar & 15D Spacetime Cycle Projection."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from schemas.predictions import (
    OrderflowAblationResponse,
    PredictionsRadarResponse,
    PredictionsTrainResponse,
    SymbolPredictionResponse,
)
from security.service_auth import require_admin_service

router = APIRouter(prefix="/api/predictions", tags=["AI Predictions & 15D Spacetime"])


class TrainRadarRequest(BaseModel):
    symbols: Optional[List[str]] = Field(
        default=None,
        description="Optional list of symbols to train & snapshot; defaults to multi-market radar universe.",
    )
    period: str = Field(
        default="5y",
        description="Historical bar window (`2y` or `5y`).",
    )
    horizon: int = Field(
        default=10,
        ge=5,
        le=20,
        description="Triple-barrier forward trading-day horizon.",
    )


@router.get(
    "/radar",
    response_model=PredictionsRadarResponse,
    response_model_exclude_unset=True,
)
def get_predictions_radar(
    reanchor_live: bool = Query(
        True,
        description="Re-anchor precomputed 15D cycle corridors onto latest spot prices (<50ms)",
    ),
) -> Dict[str, Any]:
    """Return multi-asset 5Y calibrated LightGBM leaderboard, OOS ROC-AUC/Brier scorecard & feature importance."""
    from ml.predictor_5y import get_cached_radar_snapshot

    return get_cached_radar_snapshot(reanchor_live=reanchor_live)


@router.post(
    "/train",
    response_model=PredictionsTrainResponse,
    response_model_exclude_unset=True,
)
def trigger_predictions_training(
    payload: Optional[TrainRadarRequest] = Body(default=None),
    _admin: Dict[str, str] = Depends(require_admin_service),
) -> Dict[str, Any]:
    """Offline/admin or local zero-config trigger to build 5Y Parquet panel & calibrated ML snapshot."""
    req = payload or TrainRadarRequest()
    norm_period = (req.period or "5y").strip().lower()
    if norm_period not in {"1y", "2y", "3y", "5y"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PERIOD", "message": "period must be one of: 1y, 2y, 3y, 5y"},
        )

    from ml.predictor_5y import DEFAULT_RADAR_UNIVERSE, train_and_snapshot_5y_radar

    symbols = req.symbols or list(DEFAULT_RADAR_UNIVERSE)
    cleaned: List[str] = []
    for raw_sym in symbols[:30]:
        try:
            ident = resolve_symbol_identity(raw_sym)
            cleaned.append(ident["canonical"])
        except InvalidSymbolError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_SYMBOL", "message": str(exc)},
            )

    snap = train_and_snapshot_5y_radar(
        symbols=cleaned,
        period=norm_period,
        horizon=req.horizon,
    )
    return {k: v for k, v in snap.items() if k != "projections"}


@router.get(
    "/ablation",
    response_model=OrderflowAblationResponse,
    response_model_exclude_unset=True,
)
def get_orderflow_ml_ablation(
    request: Request,
    refresh: bool = Query(False, description="Force recompute 24F vs 28F purged OOS orderflow ablation"),
) -> Dict[str, Any]:
    """Return Purged OOS Ablation scorecard comparing 24-feature baseline vs 28-feature orderflow LightGBM."""
    if refresh and not bool(getattr(request.state, "can_access_private_data", True)):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ADMIN_REQUIRED",
                "message": "重算 24F vs 28F 订单流消融实验需管理员权限；公开访客可直接查看已缓存基准结果。",
            },
        )
    from ml.ablation import get_or_compute_orderflow_ablation

    return get_or_compute_orderflow_ablation(force_refresh=refresh)


@router.get(
    "/{symbol}",
    response_model=SymbolPredictionResponse,
    response_model_exclude_unset=True,
)
def get_symbol_prediction(
    symbol: str,
    reanchor_live: bool = Query(
        True,
        description="Re-anchor 15D spacetime projection corridor to latest spot quote",
    ),
    refresh_live: Optional[bool] = Query(
        None,
        description="Alias for reanchor_live",
    ),
) -> Dict[str, Any]:
    """Return single-symbol calibrated probabilities + live-reanchored 15D spacetime projection."""
    try:
        resolve_symbol_identity(symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        )

    from ml.predictor_5y import get_symbol_prediction_and_projection

    effective_reanchor = refresh_live if refresh_live is not None else reanchor_live
    return get_symbol_prediction_and_projection(symbol, reanchor_live=effective_reanchor)
