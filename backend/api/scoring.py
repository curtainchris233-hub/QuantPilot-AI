from fastapi import APIRouter, HTTPException, Body
from typing import Dict, Any, Optional
from scoring.fusion import ScoreFusionEngine
from database import SessionLocal
from models.score import ScoreRecord
import json

router = APIRouter(prefix="/api/scoring", tags=["3D Scoring"])

@router.get("/evaluate/{symbol}")
def evaluate_symbol(symbol: str):
    """
    Computes 3D Scores (Investment Value, Timing, Risk, Composite) with full
    calculation trace, input provenance and data-quality flags.
    """
    try:
        result = ScoreFusionEngine.evaluate_symbol(symbol)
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
                "message": f"未取得 {symbol.upper()} 的有效行情，无法评分。",
            },
        )
    return result

@router.post("/custom-evaluate")
def custom_evaluate(payload: Dict[str, Any] = Body(...)):
    """
    Computes 3D Scores with custom user weight overrides.
    """
    symbol = payload.get("symbol", "NVDA")
    weights = payload.get("weights", {})
    try:
        result = ScoreFusionEngine.evaluate_symbol(symbol, custom_weights=weights, save_to_db=False)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/history/{symbol}")
def get_score_history(symbol: str, limit: int = 30):
    """
    Get historical score changes for a symbol to evaluate score stability.
    """
    db = SessionLocal()
    try:
        rows = db.query(ScoreRecord).filter_by(symbol=symbol.upper()).order_by(ScoreRecord.id.desc()).limit(limit).all()
        return [
            {
                "id": r.id,
                "symbol": r.symbol,
                "date": r.date,
                "investment_score": r.investment_score,
                "timing_score": r.timing_score,
                "risk_score": r.risk_score,
                "composite_score": r.composite_score,
                "created_at": r.created_at.isoformat() if r.created_at else None
            }
            for r in rows
        ]
    finally:
        db.close()
