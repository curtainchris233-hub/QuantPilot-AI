"""Local factor evaluation endpoint."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException

from data_gateway.symbols import InvalidSymbolError
from factor_lab.polars_engine import evaluate_local_parquet_factors
from schemas.v2_quant import V2FactorLabRequest
from storage.local_market_store import InvalidSnapshotQueryError

from .market_data import get_market_store


def evaluate_v2_factor_lab(req: V2FactorLabRequest) -> Dict[str, Any]:
    """Evaluate strictly causal Polars factors on real `LocalMarketStore` Parquet bars."""
    try:
        return evaluate_local_parquet_factors(
            symbols=req.symbols,
            factors=req.factors,
            timeframe=req.timeframe,
            adjustment=req.adjustment,
            primary_horizon=req.primary_horizon,
            horizons=req.horizons,
            in_sample_ratio=req.in_sample_ratio,
            mad_sigma=req.mad_sigma,
            survivorship_coverage_ratio=req.survivorship_coverage_ratio,
            include_user_imported=req.include_user_imported,
            compile_top_draft=req.compile_top_draft,
            store=get_market_store(),
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "LOCAL_BARS_NOT_FOUND", "message": str(exc)},
        ) from exc
    except (InvalidSymbolError, InvalidSnapshotQueryError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "FACTOR_LAB_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
