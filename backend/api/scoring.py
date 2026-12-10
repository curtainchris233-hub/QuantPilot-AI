from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, HTTPException, Query
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal
from models.score import ScoreRecord
from runtime_config import get_runtime_config
from schemas.scoring import ScoreHistoryItem, ScoreResultResponse
from scoring.fusion import ScoreFusionEngine, build_score_cache_key
from services import score_cache

router = APIRouter(prefix="/api/scoring", tags=["3D Scoring"])


@router.get(
    "/evaluate/{symbol}",
    response_model=ScoreResultResponse,
    response_model_exclude_unset=True,
)
def evaluate_symbol(
    symbol: str,
    as_of_utc: Optional[str] = Query(
        None,
        description="Optional point-in-time UTC cutoff excluding later-disclosed fundamentals",
    ),
):
    """
    Computes 3D Scores (Investment Value, Timing, Risk, Composite) with full
    calculation trace, input provenance and data-quality flags.
    """
    try:
        if as_of_utc is not None:
            result = ScoreFusionEngine.evaluate_symbol(symbol, save_to_db=False, as_of_utc=as_of_utc)
        else:
            canonical = resolve_symbol_identity(symbol)["canonical"]
            cached = score_cache.get_score(canonical)
            runtime_sw = (get_runtime_config() or {}).get("scoring_weights") or {}
            expected_cache_key = build_score_cache_key(canonical, runtime_sw)
            actual_cache_key = (
                ((cached or {}).get("calculation_trace") or {}).get("cache_key")
            )
            if cached is not None and actual_cache_key == expected_cache_key:
                result = cached
            else:
                result = ScoreFusionEngine.evaluate_symbol(symbol)
                score_cache.put_score(result.get("canonical_symbol") or symbol, result)
    except InvalidSymbolError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(e)},
        )
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(e)},
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"code": "SCORE_FAILED", "message": f"{symbol} 评分计算失败：{type(e).__name__}"},
        )
    if result.get("data_quality", {}).get("score_status") == "UNAVAILABLE":
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NO_PRICE_DATA",
                "message": f"未取得 {result.get('symbol', symbol.upper())} 的有效行情，无法评分。",
            },
        )
    return result


@router.post(
    "/custom-evaluate",
    response_model=ScoreResultResponse,
    response_model_exclude_unset=True,
)
def custom_evaluate(payload: Dict[str, Any] = Body(...)):
    """
    Computes 3D Scores with custom user weight overrides without persisting to history.
    """
    symbol = payload.get("symbol", "NVDA")
    weights = payload.get("weights", {})
    as_of_utc = payload.get("as_of_utc")
    try:
        if as_of_utc is not None:
            result = ScoreFusionEngine.evaluate_symbol(
                symbol,
                custom_weights=weights,
                save_to_db=False,
                as_of_utc=str(as_of_utc),
            )
        else:
            result = ScoreFusionEngine.evaluate_symbol(
                symbol,
                custom_weights=weights,
                save_to_db=False,
            )
    except InvalidSymbolError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(e)},
        )
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(e)},
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail={"code": "SCORE_FAILED", "message": f"{symbol} 自定义评分失败：{type(e).__name__}"},
        )
    if result.get("data_quality", {}).get("score_status") == "UNAVAILABLE":
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NO_PRICE_DATA",
                "message": f"未取得 {result.get('symbol', str(symbol).upper())} 的有效行情，无法评分。",
            },
        )
    return result


@router.get(
    "/history/{symbol}",
    response_model=List[ScoreHistoryItem],
    response_model_exclude_unset=True,
)
def get_score_history(symbol: str, limit: int = 30):
    """
    Get historical score changes for a symbol to evaluate score stability.
    """
    try:
        canonical = resolve_symbol_identity(symbol)["canonical"]
    except InvalidSymbolError as e:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(e)},
        )
    db = SessionLocal()
    try:
        rows = (
            db.query(ScoreRecord)
            .filter_by(symbol=canonical)
            .order_by(ScoreRecord.id.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": r.id,
                "symbol": r.symbol,
                "date": r.date,
                "investment_score": r.investment_score,
                "timing_score": r.timing_score,
                "risk_score": r.risk_score,
                "composite_score": r.composite_score,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    finally:
        db.close()
