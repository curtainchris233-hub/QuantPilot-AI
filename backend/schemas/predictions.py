"""Authoritative OpenAPI response schemas for /api/predictions/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema
from schemas.ml import ModelCard


class PredictionsRadarResponse(FlexibleSchema):
    available: bool
    model_version: str
    reason: Optional[str] = None
    generated_at: Optional[str] = None
    items: List[Dict[str, Any]] = []
    oos_scorecard: Optional[Dict[str, Any]] = None
    quality_gate: Optional[Dict[str, Any]] = None
    model_card: Optional[ModelCard] = None
    formal_signal_eligible: Optional[bool] = None
    snapshot_meta: Optional[Dict[str, Any]] = None
    triple_barrier_spec: Optional[Dict[str, Any]] = None
    feature_importance: Optional[List[Dict[str, Any]]] = None


class PredictionsTrainResponse(FlexibleSchema):
    available: Optional[bool] = None
    model_version: Optional[str] = None
    generated_at: Optional[str] = None
    items: Optional[List[Dict[str, Any]]] = None
    oos_scorecard: Optional[Dict[str, Any]] = None
    quality_gate: Optional[Dict[str, Any]] = None
    model_card: Optional[ModelCard] = None
    formal_signal_eligible: Optional[bool] = None
    snapshot_meta: Optional[Dict[str, Any]] = None


class OrderflowAblationResponse(FlexibleSchema):
    available: bool
    generated_at: Optional[str] = None
    horizon_days: Optional[int] = None
    embargo_days: Optional[int] = None
    train_rows: Optional[int] = None
    oos_rows: Optional[int] = None
    symbols_count: Optional[int] = None
    delta_source: Optional[str] = None
    decision: Optional[str] = None
    verdict_label_zh: Optional[str] = None
    baseline_24f: Optional[Dict[str, Any]] = None
    augmented_28f: Optional[Dict[str, Any]] = None
    deltas: Optional[Dict[str, Any]] = None
    orderflow_features: Optional[List[Any]] = None


class SymbolPredictionResponse(FlexibleSchema):
    available: bool
    source: Optional[str] = None
    symbol: str
    market: Optional[str] = None
    model_version: str
    reason: Optional[str] = None
    generated_at: Optional[str] = None
    data_cutoff_date: Optional[str] = None
    snapshot_meta: Optional[Dict[str, Any]] = None
    triple_barrier_spec: Optional[Dict[str, Any]] = None
    quality_gate: Optional[Dict[str, Any]] = None
    model_card: Optional[ModelCard] = None
    formal_signal_eligible: Optional[bool] = None
    prediction: Optional[Dict[str, Any]] = None
    spacetime_15d: Optional[Dict[str, Any]] = None
    oos_scorecard: Optional[Dict[str, Any]] = None
    feature_importance: Optional[List[Dict[str, Any]]] = None
