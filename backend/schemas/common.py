"""Shared base Pydantic v2 models for authoritative OpenAPI 3.1 response contracts (v4.5 E02 / A39 / HZ-02)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union
import numpy as np
from pydantic import BaseModel, ConfigDict, model_validator


def _sanitize_numpy_scalars(obj: Any) -> Any:
    """Recursively convert NumPy scalars/arrays into Python primitives before Rust serialization."""
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, dict):
        return {k: _sanitize_numpy_scalars(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_numpy_scalars(v) for v in obj]
    return obj


class FlexibleSchema(BaseModel):
    """Authoritative OpenAPI response base model.

    - extra='allow': preserves 100% of dynamic/nested dictionary keys (HZ-02 zero key stripping).
    - from_attributes=True: supports ORM/attribute objects seamlessly.
    - _coerce_numpy: prevents PydanticSerializationError on numpy.bool_/float64/int64 in extra dicts.
    """

    model_config = ConfigDict(extra="allow", from_attributes=True, populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _coerce_numpy(cls, data: Any) -> Any:
        if isinstance(data, (dict, list, tuple, np.generic, np.ndarray)):
            return _sanitize_numpy_scalars(data)
        return data


class ApiErrorDetail(FlexibleSchema):
    code: Optional[str] = None
    message: Optional[str] = None


class ApiErrorEnvelope(FlexibleSchema):
    detail: Union[ApiErrorDetail, str, List[Dict[str, Any]]]
    code: Optional[str] = None


class FactorAvailabilityItem(FlexibleSchema):
    """Truthful per-factor availability contract shared by factor and backtest reports."""

    factor_id: str
    name_zh: str
    available: bool
    used_in_result: bool = False
    reason_zh: str
    data_as_of: Optional[str] = None
    sample_start: Optional[str] = None
    sample_end: Optional[str] = None
    observations: int = 0
    coverage_pct: Optional[float] = None


class RootStatusResponse(FlexibleSchema):
    name: str
    version: str
    status: str
    docs_url: Optional[str] = None
    endpoints: List[str]
