"""Authoritative OpenAPI 3.1 standardized ML ModelCard schemas (Q03 / F19 / A25)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from schemas.common import FlexibleSchema


class ModelCardWindow(FlexibleSchema):
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    sample_count: int = 0
    embargo_days: Optional[int] = None


class ModelCardSampleCounts(FlexibleSchema):
    total_settled: int = 0
    train_samples: int = 0
    oos_samples: int = 0
    symbols_count: int = 0


class ModelCardMissingness(FlexibleSchema):
    feature_missing_rate: float = 0.0
    label_unsettled_rate: float = 0.0
    per_feature_max_missing_rate: float = 0.0


class ModelCardCalibration(FlexibleSchema):
    method: str = "platt_sigmoid_chrono_cv"
    long_brier_score: Optional[float] = None
    short_brier_score: Optional[float] = None
    long_ece: Optional[float] = None
    short_ece: Optional[float] = None
    calibration_quality: Literal["GOOD", "MODERATE", "POOR", "INSUFFICIENT"] = "INSUFFICIENT"


class ModelCardNullBaseline(FlexibleSchema):
    method: str = "constant_train_prior"
    null_roc_auc: float = 0.5
    prior_long_rate: Optional[float] = None
    prior_short_rate: Optional[float] = None
    null_brier_long: Optional[float] = None
    null_brier_short: Optional[float] = None
    brier_skill_score_long: Optional[float] = None
    brier_skill_score_short: Optional[float] = None
    beats_null_baseline: bool = False


class ModelCardConfidenceInterval95(FlexibleSchema):
    method: str = "deterministic_bootstrap_200"
    n_bootstrap: int = 200
    long_roc_auc_ci_95: Optional[List[float]] = None
    short_roc_auc_ci_95: Optional[List[float]] = None
    long_brier_ci_95: Optional[List[float]] = None
    short_brier_ci_95: Optional[List[float]] = None


class ModelCard(FlexibleSchema):
    """Standardized ML ModelCard required on all /api/predictions/* responses (Manual v1.1 §8.5 / F19)."""

    schema_version: str = "1.1"
    model_version: str
    generated_at: Optional[str] = None
    data_cutoff_date: Optional[str] = None
    target_definition: str
    prediction_horizon_days: int = 10
    train_window: ModelCardWindow
    oos_window: ModelCardWindow
    sample_count: ModelCardSampleCounts
    missingness: ModelCardMissingness
    calibration: ModelCardCalibration
    null_baseline: ModelCardNullBaseline
    confidence_interval_95: ModelCardConfidenceInterval95
    direction_models: Dict[str, Any] = {}
    market_breakdown: Dict[str, Any] = {}
    quality_gate_status: Literal["VERIFIED", "WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS"] = "INSUFFICIENT_OOS"
    quality_gate_passed: bool = False
    formal_signal_eligible: bool = False
    formal_signal_block_reason: str = "MODEL_QUALITY_GATE_FAILED"
    roc_auc_disclaimer: str = (
        "ROC-AUC 仅衡量历史排序区分能力，不等同于未来预测胜率，亦不构成自动交易或正式信号资格。"
    )
