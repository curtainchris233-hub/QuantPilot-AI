from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Request

from data_gateway.symbols import InvalidSymbolError
from research.service import ResearchDataUnavailableError, generate_research_brief
from schemas.research import ResearchBriefResponse, ThesisStressTestResponse

router = APIRouter(prefix="/api/research", tags=["AI Research"])


@router.get(
    "/{symbol}",
    response_model=ResearchBriefResponse,
    response_model_exclude_unset=True,
)
def get_research_brief(
    request: Request,
    symbol: str,
    refresh: bool = False,
    as_of_utc: Optional[str] = Query(
        None,
        description="Optional point-in-time UTC cutoff excluding later-disclosed fundamentals",
    ),
):
    """
    Generate an evidence-grounded 10-dimension research brief for a symbol.

    - Strictly separates `facts`, `inferences`, `falsification_conditions`, and
      optional `ai_interpretation`.
    - Returns HTTP 400 on malformed ticker symbols.
    - Returns HTTP 422 when real quote data is unavailable.
    """
    allow_llm = bool(getattr(request.state, "can_access_private_data", False))
    try:
        if as_of_utc is not None:
            return generate_research_brief(
                symbol,
                force_refresh=refresh,
                as_of_utc=as_of_utc,
                allow_llm=allow_llm,
            )
        return generate_research_brief(symbol, force_refresh=refresh, allow_llm=allow_llm)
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
    except ResearchDataUnavailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PRICE_DATA", "message": str(exc)},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "RESEARCH_FAILED", "message": f"投研简报生成失败：{type(exc).__name__}"},
        )


@router.post(
    "/{symbol}/stress-test",
    response_model=ThesisStressTestResponse,
    response_model_exclude_unset=True,
)
def post_research_stress_test(symbol: str, refresh: bool = False):
    """Run TradingAgents-inspired Devil's Advocate & 6-Month Pre-Mortem thesis stress test."""
    from trading.ai_veto import run_thesis_stress_test

    try:
        return run_thesis_stress_test(symbol, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        )
    except ResearchDataUnavailableError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PRICE_DATA", "message": str(exc)},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "STRESS_TEST_FAILED", "message": f"论点压力测试失败：{type(exc).__name__}"},
        )
