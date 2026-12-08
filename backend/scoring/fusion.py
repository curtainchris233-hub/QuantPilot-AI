"""Three-Dimensional Score Fusion Engine (`measured_v2`).

Synthesizes Investment (real fundamentals), Timing (real indicators + MACD + RS),
and Risk (volatility, drawdown, PE, earnings proximity, VIX) scores into a
unified, traceable profile backed by:
- Single-pass multi-market data fetching (`resolve_symbol_identity` + `gateway`)
- UZI-Skill deterministic multi-school consensus modifiers (`[-5,+5]` & `[-3,+3]`)
- Vibe-Research zero-sentinel valuation digestion (`digestion_years` & `peg`)
- Persisted `runtime_config` composite weights (INV-04)
- Deterministic SHA-256 cache key generation (SC-6)
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from adapters.uzi_skill_adapter import uzi_skill_adapter
from adapters.vibe_research_adapter import vibe_research_adapter
from data_gateway.gateway import gateway
from data_gateway.gateway import _is_bar_closed_for_market
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal
from models.score import ScoreRecord
from runtime_config import get_runtime_config
from scoring.financial_semantics import pe_semantics
from scoring.indicators import compute_technical_indicators
from scoring.investment import InvestmentScorer
from scoring.risk import RiskScorer
from scoring.timing import TimingScorer

logger = logging.getLogger(__name__)


def _market_benchmark_symbol(market: str) -> str:
    if market == "hk_equity":
        return "2800.HK"
    if market == "a_share":
        return "000300.SH"
    return "SPY"


def filter_closed_bars(
    bars: Optional[List[Dict[str, Any]]],
    market: Optional[str],
    now_utc: Optional[datetime] = None,
) -> tuple[List[Dict[str, Any]], int]:
    """Drop still-forming (unclosed) daily bars, reusing the gateway's own session rule.

    Why: `get_bars_with_provenance` returns whatever the provider gave, including the
    in-progress daily bar. Feeding it into indicators makes the same symbol report two
    different RSI/ATR values depending on which API path asked (measured 7% ATR gap on a
    real BTC-USDT row set). Rating therefore defaults to closed bars only; callers that
    explicitly want an intraday estimate must opt in via `include_unclosed_bars=True`.

    Returns `(closed_bars, dropped_count)`.
    """
    raw = list(bars or [])
    if not raw:
        return [], 0
    kept: List[Dict[str, Any]] = []
    for bar in raw:
        closed = bar.get("closed") if "closed" in bar else bar.get("is_closed")
        if closed is not None:
            if bool(closed):
                kept.append(bar)
            continue
        if _is_bar_closed_for_market(str(bar.get("date") or ""), market, now_utc):
            kept.append({**bar, "is_closed": True, "closed": True})
    return kept, len(raw) - len(kept)


#: 指标口径（评级对外承诺的唯一口径），随响应返回，便于前端与审计核对。
INDICATOR_CONVENTIONS: Dict[str, str] = {
    "source": "quant_core.indicators (SMA/EMA/RSI/ATR/MACD/ADX/BOLL/OBV 唯一实现)",
    "rsi_14": "Wilder 平滑（不是滚动 SMA/Cutler）",
    "atr_14": "Wilder ATR（SMA 种子），atr_pct = atr_14 / close",
    "macd_hist": "hist = dif - dea（×1 canonical）；2 倍柱仅用于展示，不参与评分",
    "bar_window": "默认只用已收盘日线（closed_only）；`include_unclosed_bars=True` 时才含进行中 bar",
}


def build_score_cache_key(
    canonical_symbol: str,
    weights: Optional[Dict[str, Any]] = None,
) -> str:
    """Deterministic SHA-256 cache key (never uses salted Python `hash()` — SC-6)."""
    payload = json.dumps(weights or {}, sort_keys=True, ensure_ascii=False, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"score3d:{canonical_symbol}:{digest}"


class ScoreFusionEngine:
    """Synthesizes Investment, Timing, and Risk scores into a unified profile."""

    @classmethod
    def evaluate_symbol(
        cls,
        symbol: str,
        custom_weights: Optional[Dict[str, Any]] = None,
        save_to_db: bool = True,
        force_refresh: bool = False,
        _prefetched: Optional[Dict[str, Any]] = None,
        as_of_utc: Optional[str] = None,
        asset_class_override: Optional[str] = None,
        include_unclosed_bars: bool = False,
    ) -> Dict[str, Any]:
        from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard, validate_as_of_utc

        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
        market = ident["market"]
        normalized_as_of = validate_as_of_utc(as_of_utc)
        has_as_of_cutoff = normalized_as_of is not None

        pre = _prefetched if isinstance(_prefetched, dict) else {}

        quote = pre.get("quote")
        if quote is None:
            quote = gateway.get_quote(canonical, force_refresh=force_refresh)

        bars = pre.get("bars")
        bar_prov = pre.get("bar_provenance")
        bars_from_caller = bars is not None
        if bars is None:
            if hasattr(gateway, "get_bars_with_provenance"):
                try:
                    bars, bar_prov = gateway.get_bars_with_provenance(
                        canonical, period="2y", interval="1d", force_refresh=force_refresh
                    )
                except Exception as exc:
                    logger.warning("get_bars_with_provenance failed for %s: %s", canonical, exc)
                    bars, bar_prov = [], {}
            else:
                bars = gateway.get_historical_bars(canonical, period="6mo")
                bar_prov = {}

        # 评级一律只用已收盘 bar —— 无论数据来自网关还是调用方预取。曾按"调用方传入即信任"
        # 放行，导致 /api/research 与 /api/scoring/evaluate 对同一标的给出不同时机分
        # （实测 85.8 vs 84.7）；评级口径必须与入口无关。
        unclosed_dropped = 0
        if not include_unclosed_bars:
            bars, unclosed_dropped = filter_closed_bars(bars, market)

        bench_bars = pre.get("benchmark_bars")
        bench_sym = _market_benchmark_symbol(market)
        if bench_bars is None and canonical != bench_sym:
            try:
                if hasattr(gateway, "get_bars_with_provenance"):
                    bench_bars, _ = gateway.get_bars_with_provenance(
                        bench_sym, period="1y", interval="1d", force_refresh=False
                    )
                else:
                    bench_bars = gateway.get_historical_bars(bench_sym, period="1y")
            except Exception:
                bench_bars = []
        # 基准同样必须过滤：预取的基准若含当天未收盘 bar，相对强度会与自取路径不同，
        # 而相对强度会进入时机分。
        bench_unclosed_dropped = 0
        if not include_unclosed_bars and bench_bars:
            bench_bars, bench_unclosed_dropped = filter_closed_bars(bench_bars, market)

        fundamentals = pre.get("fundamentals")
        if fundamentals is None and "fundamentals" not in pre:
            if hasattr(gateway, "get_fundamentals"):
                try:
                    if has_as_of_cutoff:
                        try:
                            fundamentals = gateway.get_fundamentals(
                                canonical, force_refresh=force_refresh, as_of_utc=normalized_as_of
                            )
                        except TypeError:
                            fundamentals = gateway.get_fundamentals(
                                canonical, force_refresh=force_refresh
                            )
                    else:
                        fundamentals = gateway.get_fundamentals(
                            canonical, force_refresh=force_refresh
                        )
                except ValueError:
                    raise
                except Exception as exc:
                    logger.warning("Fundamentals fetch failed for %s: %s", canonical, exc)
                    fundamentals = None
            else:
                fundamentals = None
        if isinstance(fundamentals, dict) and has_as_of_cutoff:
            fundamentals = apply_fundamentals_pit_guard(fundamentals, as_of_utc=normalized_as_of)
        elif has_as_of_cutoff and not isinstance(fundamentals, dict):
            fundamentals = {
                "symbol": canonical,
                "canonical_symbol": canonical,
                "market": market,
                "as_of_utc": normalized_as_of,
                "pit_filtered": True,
                "pit_status": "UNAVAILABLE_AT_AS_OF",
                "provenance": {
                    "source": None,
                    "quality_status": "UNAVAILABLE",
                    "as_of_utc": normalized_as_of,
                    "pit_filtered": True,
                    "pit_status": "UNAVAILABLE_AT_AS_OF",
                },
            }

        if isinstance(fundamentals, dict) and asset_class_override:
            fundamentals = {
                **fundamentals,
                "asset_class": str(asset_class_override).strip().lower(),
            }

        overview = pre.get("overview")
        if overview is None:
            overview = gateway.get_market_overview()

        vix_quote = overview.get("indices", {}).get("^VIX", {})
        raw_vix = overview.get("vix_level")
        if "vix_available" in overview:
            vix_available = (
                bool(overview.get("vix_available"))
                and isinstance(raw_vix, (int, float))
                and not isinstance(raw_vix, bool)
                and float(raw_vix) > 0
            )
        else:
            vix_available = (
                vix_quote.get("quality_status") != "UNAVAILABLE"
                and isinstance(raw_vix, (int, float))
                and not isinstance(raw_vix, bool)
                and float(raw_vix) > 0
            )
        vix: Optional[float] = float(raw_vix) if vix_available else None

        indicators = pre.get("indicators")
        # 预取指标若是在含未收盘 bar 的原始序列上算的，过滤后必须重算，否则同一标的
        # 仍会因入口不同得出不同时机分（指标与 bar 窗口必须来自同一份输入）。
        if indicators is None or unclosed_dropped > 0 or bench_unclosed_dropped > 0:
            indicators = compute_technical_indicators(bars, benchmark_bars=bench_bars)

        consensus = uzi_skill_adapter.evaluate_consensus(
            fundamentals=fundamentals,
            technicals=indicators,
        )

        # Valuation digestion from real PE & growth rate (zero sentinels, zero live quote leak on PIT/as_of_utc!)
        fund_dict = fundamentals if isinstance(fundamentals, dict) else {}
        fund_prov_early = fund_dict.get("provenance") if isinstance(fund_dict.get("provenance"), dict) else {}
        is_pit_filtered = bool(fund_dict.get("pit_filtered") or fund_prov_early.get("pit_filtered"))
        block_live_valuation = bool(
            is_pit_filtered
            or has_as_of_cutoff
            or fund_dict.get("as_of_utc")
            or fund_prov_early.get("as_of_utc")
        )
        pe_for_digestion = fund_dict.get("pe_ttm")
        if pe_for_digestion is None and not block_live_valuation:
            pe_for_digestion = quote.get("pe_ratio")
        pe_meta = pe_semantics(
            pe_for_digestion,
            net_income=fund_dict.get("net_income"),
            asset_class=fund_dict.get("asset_class") or fund_dict.get("market") or quote.get("market"),
        )
        comparable_pe = pe_meta["pe_ttm_comparable"]
        growth_for_digestion = fund_dict.get("earnings_growth_yoy")
        if growth_for_digestion is None:
            growth_for_digestion = fund_dict.get("revenue_growth_yoy")

        digestion = vibe_research_adapter.calculate_valuation_digestion(
            pe_ttm=comparable_pe,
            growth_rate=growth_for_digestion,
            anchor_pe=25.0,
        )

        inv = InvestmentScorer.evaluate(
            canonical,
            quote,
            custom_weights=custom_weights.get("investment") if isinstance(custom_weights, dict) else None,
            fundamentals=fundamentals,
            uzi_modifier=consensus["investment_modifier"],
            as_of_utc=normalized_as_of,
        )
        tim = TimingScorer.evaluate(
            canonical,
            bars,
            custom_weights=custom_weights.get("timing") if isinstance(custom_weights, dict) else None,
            benchmark_bars=bench_bars,
            indicators=indicators,
            uzi_modifier=consensus["timing_modifier"],
        )
        rsk = RiskScorer.evaluate(
            canonical,
            quote,
            bars,
            market_vix=vix,
            custom_weights=custom_weights.get("risk") if isinstance(custom_weights, dict) else None,
            fundamentals=fundamentals,
            indicators=indicators,
            as_of_utc=normalized_as_of,
        )

        inv_score = inv["score"]
        tim_score = tim["score"]
        rsk_score = rsk["score"]

        # Read active composite weights from persisted runtime config unless
        # explicitly overridden by caller.
        runtime_sw = get_runtime_config().get("scoring_weights", {})
        override_sw = (
            custom_weights.get("composite") if isinstance(custom_weights, dict) else None
        )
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
        fund_prov = fund_dict.get("provenance") if isinstance(fund_dict.get("provenance"), dict) else {}

        fundamentals_summary = {
            "asset_class": fund_dict.get("asset_class") or market,
            "sector": fund_dict.get("sector"),
            "industry": fund_dict.get("industry"),
            "market_cap": fund_dict.get("market_cap") if (fund_dict.get("market_cap") is not None or block_live_valuation) else quote.get("market_cap"),
            "pe_ttm": comparable_pe if pe_meta["pe_ttm_applicable"] else None,
            "pe_ttm_raw": pe_for_digestion,
            **pe_meta,
            "forward_pe": fund_dict.get("forward_pe"),
            "pb": fund_dict.get("pb") if (fund_dict.get("pb") is not None or block_live_valuation) else quote.get("pb_ratio"),
            "peg_ratio": fund_dict.get("peg_ratio"),
            "roe": fund_dict.get("roe"),
            "gross_margin": fund_dict.get("gross_margin"),
            "operating_margin": fund_dict.get("operating_margin"),
            "revenue_growth_yoy": fund_dict.get("revenue_growth_yoy"),
            "earnings_growth_yoy": fund_dict.get("earnings_growth_yoy"),
            "debt_to_equity": fund_dict.get("debt_to_equity"),
            "current_ratio": fund_dict.get("current_ratio"),
            "fcf_to_revenue": fund_dict.get("fcf_to_revenue"),
            "beta": fund_dict.get("beta"),
            "next_earnings_days": (
                None
                if str(fund_dict.get("asset_class") or "").strip().lower()
                in {"crypto", "etf", "fund", "index"}
                else fund_dict.get("next_earnings_days")
            ),
            "net_income": fund_dict.get("net_income"),
            "source": fund_prov.get("source"),
            "quality_status": fund_prov.get("quality_status"),
            "disclosed_at_utc": fund_dict.get("disclosed_at_utc") or fund_prov.get("disclosed_at_utc"),
            "available_at_utc": fund_dict.get("available_at_utc") or fund_prov.get("available_at_utc"),
            "pit_filtered": is_pit_filtered,
            "pit_status": fund_dict.get("pit_status") or fund_prov.get("pit_status"),
        }

        cache_key = build_score_cache_key(canonical, sw)

        result: Dict[str, Any] = {
            "symbol": canonical,
            "canonical_symbol": canonical,
            "name": quote.get("name", canonical),
            "market": market,
            "currency": quote.get("currency") or ident["currency"],
            "market_timezone": quote.get("market_timezone") or ident["timezone"],
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "price": price,
            "change_percent": quote.get("change_percent", 0.0),
            "price_as_of": quote.get("updated_at"),
            "investment_score": inv_score,
            "timing_score": tim_score,
            "risk_score": rsk_score,
            "composite_score": composite_score,
            # 3D（本引擎）是平台唯一评级；6D `/api/engine/quant-analysis` 标注为 research_only。
            "score_kind": "rating",
            "canonical_rating": True,
            "rating_note_zh": (
                "平台唯一评级口径：投资价值 / 交易时机 / 风险 三维融合 + 风险惩罚。"
                "研究视图的 6 维综合分不参与评级。"
            ),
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
            "consensus": consensus,
            "valuation_digestion": digestion,
            "fundamentals_summary": fundamentals_summary,
            "indicators_summary": indicators,
            "adapters": {
                "uzi_skill": consensus,
                "vibe_research": {"valuation_digestion": digestion},
            },
            "indicator_conventions": INDICATOR_CONVENTIONS,
            "data_quality": {
                "quote_quality": quote_quality,
                "quote_source": quote.get("source"),
                "quote_updated_at": quote.get("updated_at"),
                "bars_count": len(bars or []),
                "bars_source": (bar_prov or {}).get("source"),
                "bar_window": "closed_only" if not include_unclosed_bars else "include_unclosed",
                "unclosed_bars_dropped": unclosed_dropped,
                "benchmark_unclosed_bars_dropped": bench_unclosed_dropped,
                "bars_from_caller": bars_from_caller,
                "indicator_source": INDICATOR_CONVENTIONS["source"],
                "fundamentals_quality": fund_prov.get("quality_status"),
                "fundamentals_source": fund_prov.get("source"),
                "vix_available": vix_available,
                "vix_level": vix,
                "price_available": bool(price and price > 0),
                "inputs_complete": (
                    (inv.get("provenance") or {}).get("status")
                    in ("OK", "NOT_APPLICABLE_CRYPTO", "NOT_APPLICABLE_ASSET")
                    and (rsk.get("provenance") or {}).get("status")
                    in ("OK", "NOT_APPLICABLE_CRYPTO", "NOT_APPLICABLE_ASSET")
                    and bool(bars and len(bars) >= 20)
                ),
                "score_status": cls._score_status(
                    quote_quality,
                    price,
                    bars,
                    inv_status=(inv.get("provenance") or {}).get("status"),
                    rsk_status=(rsk.get("provenance") or {}).get("status"),
                ),
            },
            "calculation_trace": {
                "cache_key": cache_key,
                "investment_trace": inv["trace"],
                "timing_trace": tim["trace"],
                "risk_trace": rsk["trace"],
                "consensus": consensus,
                "valuation_digestion": digestion,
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

        if save_to_db and price > 0 and quote_quality != "UNAVAILABLE":
            cls._save_record(result)

        return result

    @staticmethod
    def _score_status(
        quote_quality: str,
        price: float,
        bars: Any,
        *,
        inv_status: Optional[str] = None,
        rsk_status: Optional[str] = None,
    ) -> str:
        if quote_quality == "UNAVAILABLE" or not price or price <= 0:
            return "UNAVAILABLE"
        if quote_quality == "STALE":
            return "STALE_INPUT"
        if not bars or len(bars) < 20:
            return "PARTIAL"
        if inv_status not in (None, "OK", "NOT_APPLICABLE_CRYPTO", "NOT_APPLICABLE_ASSET") or rsk_status not in (
            None,
            "OK",
            "NOT_APPLICABLE_CRYPTO",
            "NOT_APPLICABLE_ASSET",
        ):
            return "PARTIAL_INPUTS"
        return "OK"

    @classmethod
    def _save_record(cls, res: Dict[str, Any]) -> None:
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
                calculation_trace_json=json.dumps(res["calculation_trace"], default=str),
            )
            db.add(rec)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.warning("Could not persist score for %s: %s", res.get("symbol"), e)
        finally:
            db.close()
