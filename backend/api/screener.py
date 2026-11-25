import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, Body

from scoring.fusion import ScoreFusionEngine
from data_gateway.gateway import gateway

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/screener", tags=["Stock Screener"])

# Extended universe for screening
SCREENER_UNIVERSE = [
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "AMD", "AVGO", "COST", "NFLX", "PLTR", "QCOM", "TXN",
    "CRM", "INTC", "MU", "SMCI", "UBER", "PANW", "COIN",
]

SORTABLE_FIELDS = {
    "composite_score",
    "investment_score",
    "timing_score",
    "risk_score",
    "price",
    "change_percent",
    "market_cap",
    "pe_ratio",
}


@router.get("/universe")
def get_universe():
    """The fixed symbol universe this screener scans."""
    return {"symbols": SCREENER_UNIVERSE, "count": len(SCREENER_UNIVERSE)}


@router.post("/scan")
def scan_stocks(filters: Optional[Dict[str, Any]] = Body(default={})):
    """
    Filters the fixed universe by 3D score, PE and sort order.

    Failures are never swallowed: each symbol that could not be evaluated is
    returned in `errors` with a reason so the UI can say "scan partially failed"
    instead of "no matches".
    """
    filters = filters or {}
    min_inv = float(filters.get("min_investment_score", 0.0) or 0.0)
    min_tim = float(filters.get("min_timing_score", 0.0) or 0.0)
    max_risk = float(filters.get("max_risk_score", 100.0) or 100.0)
    min_comp = float(filters.get("min_composite_score", 0.0) or 0.0)
    max_pe = float(filters.get("max_pe", 999.0) or 999.0)
    sort_by = filters.get("sort_by", "composite_score")
    sort_desc = bool(filters.get("sort_desc", True))
    if sort_by not in SORTABLE_FIELDS:
        sort_by = "composite_score"

    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    excluded: Dict[str, int] = {
        "investment": 0,
        "timing": 0,
        "risk": 0,
        "composite": 0,
        "pe": 0,
        "no_price": 0,
    }

    for sym in SCREENER_UNIVERSE:
        try:
            scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            quote = gateway.get_quote(sym)
            quality = quote.get("quality_status")

            price = quote.get("price") or 0.0
            if not price:
                errors.append({"symbol": sym, "message": "行情不可用，已排除"})
                excluded["no_price"] += 1
                continue

            pe_raw = quote.get("pe_ratio")
            pe = float(pe_raw) if pe_raw else 0.0
            mkt_cap = quote.get("market_cap") or 0.0

            if scores["investment_score"] < min_inv:
                excluded["investment"] += 1
                continue
            if scores["timing_score"] < min_tim:
                excluded["timing"] += 1
                continue
            if scores["risk_score"] > max_risk:
                excluded["risk"] += 1
                continue
            if scores["composite_score"] < min_comp:
                excluded["composite"] += 1
                continue
            if max_pe < 900 and pe > max_pe and pe > 0:
                excluded["pe"] += 1
                continue

            inv_prov = (scores.get("provenance") or {}).get("investment") or {}
            score_method = inv_prov.get("method") or "measured_v2"
            results.append(
                {
                    "symbol": sym,
                    "name": quote.get("name", sym),
                    "price": price,
                    "change_percent": quote.get("change_percent", 0.0),
                    "price_as_of": quote.get("updated_at"),
                    "price_quality": quality,
                    "market_cap": mkt_cap,
                    "pe_ratio": round(pe, 1) if pe else None,
                    "pb_ratio": round(quote["pb_ratio"], 1) if quote.get("pb_ratio") else None,
                    "investment_score": scores["investment_score"],
                    "timing_score": scores["timing_score"],
                    "risk_score": scores["risk_score"],
                    "composite_score": scores["composite_score"],
                    "score_status": scores.get("data_quality", {}).get("score_status"),
                    "score_method": score_method,
                    "fundamentals_status": inv_prov.get("status"),
                }
            )
        except Exception as e:  # noqa: BLE001 - surfaced to the client
            logger.warning("Screener evaluation failed for %s: %s", sym, e)
            errors.append({"symbol": sym, "message": f"评估失败：{type(e).__name__}"})

    # Sort results
    results.sort(
        key=lambda x: (x.get(sort_by) is not None, x.get(sort_by) or 0.0),
        reverse=sort_desc,
    )

    failed_count = len(errors)
    scanned_ok = len(SCREENER_UNIVERSE) - failed_count
    methods_used = sorted({r.get("score_method", "measured_v2") for r in results}) or ["measured_v2"]
    partial_fund_count = sum(1 for r in results if r.get("fundamentals_status") not in (None, "OK"))
    if partial_fund_count:
        score_note = (
            f"投资评分采用真实财报多因子模型（{', '.join(methods_used)}）；"
            f"其中 {partial_fund_count} 只标的存在部分财报指标缺失并按中性 50 分降级，筛选结果不构成买入建议。"
        )
    else:
        score_note = (
            f"投资评分采用真实财报多因子模型（{', '.join(methods_used)}），"
            "由毛利率、营业利润率、ROE、营收/利润增速、负债流动比、PE/PEG 与自由现金流实测计算；仅用于筛选排序，不构成买入建议。"
        )

    return {
        "status": "PARTIAL" if failed_count else "OK",
        "total_scanned": len(SCREENER_UNIVERSE),
        "evaluated_count": scanned_ok,
        "failed_count": failed_count,
        "matches_count": len(results),
        "excluded": excluded,
        "filters_applied": {
            "min_investment_score": min_inv,
            "min_timing_score": min_tim,
            "max_risk_score": max_risk,
            "min_composite_score": min_comp,
            "max_pe": max_pe,
            "sort_by": sort_by,
            "sort_desc": sort_desc,
        },
        "errors": errors,
        "items": results,
        "score_note": score_note,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }
