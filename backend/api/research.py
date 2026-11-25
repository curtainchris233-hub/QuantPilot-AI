from fastapi import APIRouter, HTTPException

from data_gateway.symbols import InvalidSymbolError
from research.service import ResearchDataUnavailableError, generate_research_brief

router = APIRouter(prefix="/api/research", tags=["AI Research"])


@router.get("/{symbol}")
def get_research_brief(symbol: str, refresh: bool = False):
    """
    Generate an evidence-grounded 10-dimension research brief for a symbol.

    - Strictly separates `facts`, `inferences`, `falsification_conditions`, and
      optional `ai_interpretation`.
    - Returns HTTP 400 on malformed ticker symbols.
    - Returns HTTP 422 when real quote data is unavailable.
    """
    try:
        return generate_research_brief(symbol, force_refresh=refresh)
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
            detail={"code": "RESEARCH_FAILED", "message": f"投研简报生成失败：{type(exc).__name__}"},
        )


@router.post("/{symbol}/stress-test")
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

