import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from database import SessionLocal
from models.score import ScoreRecord
from data_gateway.gateway import gateway
from runtime_config import get_runtime_config
from scoring.investment import InvestmentScorer
from scoring.timing import TimingScorer
from scoring.risk import RiskScorer

logger = logging.getLogger(__name__)


class ScoreFusionEngine:
    """
    Synthesizes Investment, Timing, and Risk scores into a unified profile.
    Saves calculation history and persists full trace.

    Every result carries a `data_quality` block so the UI can distinguish a
    score computed from real quotes and bars from one computed on stale or
    missing inputs.
    """

    @classmethod
    def evaluate_symbol(
        cls,
        symbol: str,
        custom_weights: Optional[Dict[str, Any]] = None,
        save_to_db: bool = True,
    ) -> Dict[str, Any]:
        symbol = symbol.upper().strip()
        quote = gateway.get_quote(symbol)
        bars = gateway.get_historical_bars(symbol, period="6mo")
        overview = gateway.get_market_overview()

        vix_quote = overview.get("indices", {}).get("^VIX", {})
        raw_vix = overview.get("vix_level")
        if "vix_available" in overview:
            vix_available = bool(overview.get("vix_available")) and isinstance(raw_vix, (int, float)) and float(raw_vix) > 0
        else:
            vix_available = (
                vix_quote.get("quality_status") != "UNAVAILABLE"
                and isinstance(raw_vix, (int, float))
                and float(raw_vix) > 0
            )
        vix: Optional[float] = float(raw_vix) if vix_available else None

        inv = InvestmentScorer.evaluate(
            symbol, quote, custom_weights.get("investment") if custom_weights else None
        )
        tim = TimingScorer.evaluate(
            symbol, bars, custom_weights.get("timing") if custom_weights else None
        )
        rsk = RiskScorer.evaluate(
            symbol,
            quote,
            bars,
            market_vix=vix,
            custom_weights=custom_weights.get("risk") if custom_weights else None,
        )

        inv_score = inv["score"]
        tim_score = tim["score"]
        rsk_score = rsk["score"]

        # Read active composite weights from persisted runtime config unless
        # explicitly overridden by caller.
        runtime_sw = get_runtime_config().get("scoring_weights", {})
        override_sw = (custom_weights or {}).get("composite") if isinstance(custom_weights, dict) else None
        sw = {**runtime_sw, **(override_sw or {})}

        inv_w = float(sw.get("investment_weight", 0.50))
        tim_w = float(sw.get("timing_weight", 0.50))
        risk_pen = max(0.0, min(1.0, float(sw.get("risk_penalty", 0.40))))
        opp_sum = inv_w + tim_w
        if opp_sum <= 0:
            inv_w, tim_w, opp_sum = 0.50, 0.50, 1.0
        norm_inv_w = inv_w / opp_sum
        norm_tim_w = tim_w / opp_sum

        raw_opportunity = inv_score * norm_inv_w + tim_score * norm_tim_w
        risk_penalty_factor = max(0.2, (100.0 - rsk_score) / 100.0)
        composite_score = round(
            raw_opportunity * ((1.0 - risk_pen) + risk_pen * risk_penalty_factor),
            1,
        )

        quote_quality = quote.get("quality_status", "UNAVAILABLE")
        price = quote.get("price", 0.0) or 0.0

        result = {
            "symbol": symbol,
            "name": quote.get("name", symbol),
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "price": price,
            "change_percent": quote.get("change_percent", 0.0),
            "price_as_of": quote.get("updated_at"),
            "investment_score": inv_score,
            "timing_score": tim_score,
            "risk_score": rsk_score,
            "composite_score": composite_score,
            "breakdown": {
                "investment": inv["breakdown"],
                "timing": tim["breakdown"],
                "risk": rsk["breakdown"],
            },
            "provenance": {
                "investment": inv.get("provenance"),
                "timing": tim.get("provenance"),
                "risk": rsk.get("provenance"),
            },
            "data_quality": {
                "quote_quality": quote_quality,
                "quote_source": quote.get("source"),
                "quote_updated_at": quote.get("updated_at"),
                "bars_count": len(bars or []),
                "vix_available": vix_available,
                "vix_level": vix,
                "price_available": bool(price and price > 0),
                "score_status": cls._score_status(quote_quality, price, bars),
            },
            "calculation_trace": {
                "investment_trace": inv["trace"],
                "timing_trace": tim["trace"],
                "risk_trace": rsk["trace"],
                "composite_weights": {
                    "investment_weight": round(norm_inv_w, 4),
                    "timing_weight": round(norm_tim_w, 4),
                    "risk_penalty": round(risk_pen, 4),
                },
                "composite_formula": (
                    f"(Inv * {norm_inv_w:.2f} + Tim * {norm_tim_w:.2f}) * "
                    f"({1.0 - risk_pen:.2f} + {risk_pen:.2f} * max(0.2, (100 - Risk)/100))"
                ),
            },
        }

        if save_to_db and price > 0:
            cls._save_record(result)

        return result

    @staticmethod
    def _score_status(quote_quality: str, price: float, bars) -> str:
        if not price or price <= 0:
            return "UNAVAILABLE"
        if quote_quality == "STALE":
            return "STALE_INPUT"
        if not bars or len(bars) < 20:
            return "PARTIAL"
        return "OK"

    @classmethod
    def _save_record(cls, res: Dict[str, Any]):
        db = SessionLocal()
        try:
            rec = ScoreRecord(
                symbol=res["symbol"],
                date=res["date"],
                investment_score=res["investment_score"],
                timing_score=res["timing_score"],
                risk_score=res["risk_score"],
                composite_score=res["composite_score"],
                breakdown_json=json.dumps(res["breakdown"]),
                calculation_trace_json=json.dumps(res["calculation_trace"]),
            )
            db.add(rec)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.warning("Could not persist score for %s: %s", res.get("symbol"), e)
        finally:
            db.close()
