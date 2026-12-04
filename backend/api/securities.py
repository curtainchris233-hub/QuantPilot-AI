"""Unified securities directory search and four-level coverage API."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from intelligence.securities_directory import (
    MAX_COVERAGE_ITEMS,
    MAX_SEARCH_LIMIT,
    InvalidDirectoryQuery,
    get_coverage,
    search_directory,
)
from schemas.securities import SecurityCoverageResponse, SecuritySearchResponse

router = APIRouter(tags=["Securities Directory"])


def _invalid_query_http(exc: InvalidDirectoryQuery) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_DIRECTORY_QUERY", "message": str(exc)},
    )


def _is_private_request(request: Request) -> bool:
    return bool(getattr(request.state, "can_access_private_data", False))


@router.get(
    "/api/search",
    response_model=SecuritySearchResponse,
    response_model_exclude_unset=True,
)
@router.get(
    "/api/securities/search",
    response_model=SecuritySearchResponse,
    response_model_exclude_unset=True,
)
def search_securities(
    request: Request,
    q: str = Query(..., min_length=1, max_length=80, description="代码、原始代码、名称、交易所或分组"),
    market: Optional[str] = Query(None, description="可选市场代码，如 US/HK/CN/CRYPTO"),
    limit: int = Query(20, ge=1, le=MAX_SEARCH_LIMIT),
    include_unsupported: bool = Query(True, description="是否返回待支持、待识别和期权等非准入品种"),
):
    """Search the complete public or owner directory without requesting quotes or bars."""
    try:
        return search_directory(
            q,
            public_only=not _is_private_request(request),
            market=market,
            limit=limit,
            include_unsupported=include_unsupported,
        )
    except InvalidDirectoryQuery as exc:
        raise _invalid_query_http(exc)


@router.get(
    "/api/securities/coverage",
    response_model=SecurityCoverageResponse,
    response_model_exclude_unset=True,
)
def securities_coverage(
    request: Request,
    market: Optional[str] = Query(None, description="可选市场代码，如 US/HK/CN/CRYPTO"),
    include_items: bool = Query(True, description="是否返回逐标的覆盖与排除原因"),
    limit: int = Query(MAX_COVERAGE_ITEMS, ge=1, le=MAX_COVERAGE_ITEMS),
):
    """Return A/B/C/D coverage with real local-data evidence and exclusion reasons."""
    try:
        return get_coverage(
            public_only=not _is_private_request(request),
            market=market,
            include_items=include_items,
            limit=limit,
        )
    except InvalidDirectoryQuery as exc:
        raise _invalid_query_http(exc)
