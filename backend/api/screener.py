from fastapi import APIRouter, Body
from typing import Dict, Any, List, Optional
from config import settings
from scoring.fusion import ScoreFusionEngine
from data_gateway.gateway import gateway

router = APIRouter(prefix="/api/screener", tags=["Stock Screener"])

# Extended universe for screening
SCREENER_UNIVERSE = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AMD", "AVGO", "COST", "NFLX", "PLTR", "QCOM", "TXN",
    "CRM", "INTC", "MU", "SMCI", "UBER", "PANW", "COIN"
]

@router.post("/scan")
def scan_stocks(filters: Optional[Dict[str, Any]] = Body(default={})):
    """
    Multi-factor scanner filtering by 3D score, PE ratio, market cap, and momentum.
    """
    min_inv = float(filters.get("min_investment_score", 0.0))
    min_tim = float(filters.get("min_timing_score", 0.0))
    max_risk = float(filters.get("max_risk_score", 100.0))
    min_comp = float(filters.get("min_composite_score", 0.0))
    max_pe = float(filters.get("max_pe", 999.0))
    sort_by = filters.get("sort_by", "composite_score")
    sort_desc = filters.get("sort_desc", True)

    results = []

    for sym in SCREENER_UNIVERSE:
        try:
            scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            quote = gateway.get_quote(sym)
            pe = quote.get("pe_ratio") or 0.0
            mkt_cap = quote.get("market_cap") or 0.0

            # Filter checks
            if scores["investment_score"] < min_inv:
                continue
            if scores["timing_score"] < min_tim:
                continue
            if scores["risk_score"] > max_risk:
                continue
            if scores["composite_score"] < min_comp:
                continue
            if max_pe < 900 and pe > max_pe and pe > 0:
                continue

            results.append({
                "symbol": sym,
                "name": quote.get("name", sym),
                "price": quote.get("price", 0.0),
                "change_percent": quote.get("change_percent", 0.0),
                "market_cap": mkt_cap,
                "pe_ratio": round(pe, 1) if pe else None,
                "pb_ratio": round(quote.get("pb_ratio", 0), 1) if quote.get("pb_ratio") else None,
                "investment_score": scores["investment_score"],
                "timing_score": scores["timing_score"],
                "risk_score": scores["risk_score"],
                "composite_score": scores["composite_score"]
            })
        except Exception:
            continue

    # Sort results
    if sort_by in ["composite_score", "investment_score", "timing_score", "risk_score", "price", "change_percent", "market_cap"]:
        results.sort(key=lambda x: (x.get(sort_by) is not None, x.get(sort_by) or 0.0), reverse=sort_desc)

    return {
        "total_scanned": len(SCREENER_UNIVERSE),
        "matches_count": len(results),
        "items": results
    }
