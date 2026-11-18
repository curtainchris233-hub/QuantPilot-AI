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
    Computes 3D Scores (Investment Value, Timing, Risk, Composite) with full calculation trace.
    """
    try:
        result = ScoreFusionEngine.evaluate_symbol(symbol)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Scoring computation failed for {symbol}: {str(e)}")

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
