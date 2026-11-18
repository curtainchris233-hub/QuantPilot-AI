"""Three-Dimensional Scoring Fusion Engine (Investment / Timing / Risk).

Implements PRD V2.1 §3.2:
- Investment Score (0-100): Fundamental Quality (20%), Profitability (20%),
  Growth (20%), Financial Health (15%), Valuation (15%), Cash Flow (10%)
  + UZI-Skill Jury Consensus Modifier (±5 pts)
- Timing Score (0-100): Multi-period Trend (25%), MA Alignment (20%),
  RSI+MACD (15%), Volume Change (15%), Breakout/Pullback (15%), Momentum/RS (10%)
  + UZI-Skill Serenity Positioning Modifier (±3 pts)
- Risk Score (0-100, higher = riskier): Historical Volatility (20%),
  Max Drawdown (20%), Valuation Risk (15%), Earnings Event Risk (15%),
  Sector Concentration/Beta (15%), Market Systemic Risk (15%)

Every sub-factor records its exact raw value, unit, formula, weight, data source,
and human-readable evidence string. Scores are persisted in `score_history`.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

from app.adapters.uzi_skill_adapter import uzi_skill_adapter
from app.cache import TTL_SCORES, cache
from app.db import db, utc_now_iso
from app.models.schemas import (
    DimensionScoreDetail,
    FundamentalSnapshot,
    ScoreModifier,
    ScoreWeightsConfig,
    StockScoreResponse,
    SubFactorScore,
)
from app.services.decision_matrix import (
    build_trade_plan,
    evaluate_decision_matrix,
    get_decision_matrix_config,
)
from app.services.indicators import compute_technical_snapshot
from app.services.market_data import market_gateway, resolve_symbol_identity

logger = logging.getLogger(__name__)


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return round(max(lo, min(hi, float(v))), 2)


def _linear_map(val: Optional[float], x0: float, x1: float, y0: float = 15.0, y1: float = 95.0, default: float = 50.0) -> float:
    if val is None:
        return default
    if x1 == x0:
        return default
    t = (val - x0) / (x1 - x0)
    t = max(0.0, min(1.0, t))
    return _clamp(y0 + t * (y1 - y0))


def get_score_weights() -> ScoreWeightsConfig:
    saved = db.get_setting("score_weights")
    if isinstance(saved, dict):
        try:
            return ScoreWeightsConfig(**saved)
        except Exception:
            pass
    return ScoreWeightsConfig()


def _get_live_vix_level() -> Tuple[Optional[float], str]:
    cached = cache.get("macro:vix_level")
    if cached is not None:
        return cached.get("vix"), cached.get("source", "yahoo_v8")
    try:
        q = market_gateway.get_quote("^VIX")
        cache.set("macro:vix_level", {"vix": q.price, "source": q.provenance.source}, ttl_seconds=600)
        return q.price, q.provenance.source
    except Exception:
        return None, "unavailable"


def _compute_watchlist_sector_share(sector: Optional[str]) -> float:
    if not sector:
        return 0.20
    rows = db.fetchall("SELECT sector FROM watchlist")
    if not rows:
        return 0.20
    same = sum(1 for r in rows if (r.get("sector") or "").lower() == sector.lower())
    return round(same / max(1, len(rows)), 3)


class ThreeDimensionalScoringEngine:
    """Computes, explains, and persists Investment / Timing / Risk scores."""

    def score_stock(
        self,
        raw_symbol: str,
        custom_weights: Optional[ScoreWeightsConfig] = None,
        persist_history: bool = True,
        force_refresh: bool = False,
    ) -> StockScoreResponse:
        ident = resolve_symbol_identity(raw_symbol)
        canonical = ident["canonical"]
        weights = custom_weights or get_score_weights()
        matrix_cfg = get_decision_matrix_config()

        cache_key = f"score3d:{canonical}:{ hash(json.dumps(weights.model_dump(), sort_keys=True)) }"
        if not force_refresh and custom_weights is None:
            cached = cache.get(cache_key)
            if cached:
                resp = StockScoreResponse(**cached)
                resp.provenance.cache_hit = True
                return resp

        bars, bar_prov = market_gateway.get_daily_bars(raw_symbol, lookback_years=2, force_refresh=force_refresh)

        # Optional benchmark bars for relative strength
        bench_sym = "SPY" if ident["market"] == "us_equity" else ("2800.HK" if ident["market"] == "hk_equity" else "000300.SS")
        bench_bars = None
        if canonical != bench_sym:
            try:
                bench_bars, _ = market_gateway.get_daily_bars(bench_sym, lookback_years=1)
            except Exception:
                bench_bars = None

        tech = compute_technical_snapshot(bars, benchmark_bars=bench_bars)

        try:
            fund: Optional[FundamentalSnapshot] = market_gateway.get_fundamentals(raw_symbol, force_refresh=force_refresh)
        except Exception as exc:
            logger.warning("Fundamentals unavailable for %s (%s); scoring with partial notice.", canonical, exc)
            fund = None

        now_iso = utc_now_iso()
        fund_src = fund.provenance.source if fund else "unavailable (neutral fallback)"
        bar_src = bar_prov.source

        # UZI-Skill Jury Consensus Modifiers
        uzi_eval = uzi_skill_adapter.evaluate_consensus(
            fundamentals=fund.model_dump() if fund else {},
            technicals=tech,
        )

        # =====================================================================
        # A. Investment Score (0 - 100)
        # =====================================================================
        gm = fund.gross_margin if fund else None
        om = fund.operating_margin if fund else None
        fq_score = (
            _clamp(0.55 * _linear_map(gm, 0.15, 0.65, 25, 95) + 0.45 * _linear_map(om, 0.05, 0.35, 25, 95))
            if (gm is not None or om is not None)
            else 50.0
        )

        roe = fund.roe if fund else None
        prof_score = _linear_map(roe, 0.03, 0.30, 20, 96, default=50.0)

        rev_g = fund.revenue_growth_yoy if fund else None
        earn_g = fund.earnings_growth_yoy if fund else None
        if rev_g is not None and earn_g is not None:
            grw_score = _clamp(0.6 * _linear_map(rev_g, -0.05, 0.30, 20, 96) + 0.4 * _linear_map(earn_g, -0.10, 0.35, 20, 96))
        elif rev_g is not None:
            grw_score = _linear_map(rev_g, -0.05, 0.30, 20, 96)
        else:
            grw_score = 50.0

        dte = fund.debt_to_equity if fund else None
        cr = fund.current_ratio if fund else None
        dte_sub = _linear_map(dte, 220.0, 15.0, 20, 95, default=55.0)
        cr_sub = _linear_map(cr, 0.7, 2.5, 25, 92, default=55.0)
        health_score = _clamp(0.65 * dte_sub + 0.35 * cr_sub)

        pe = fund.pe_ttm if fund else None
        peg = fund.peg_ratio if fund else None
        if pe is not None and pe > 0:
            pe_sub = _linear_map(pe, 55.0, 12.0, 22, 92)
        elif pe is not None and pe < 0:
            pe_sub = 20.0
        else:
            pe_sub = 50.0
        peg_sub = _linear_map(peg, 3.0, 0.8, 25, 95, default=pe_sub)
        val_score = _clamp(0.6 * pe_sub + 0.4 * peg_sub)

        fcf_rev = fund.fcf_to_revenue if fund else None
        cf_score = _linear_map(fcf_rev, -0.02, 0.25, 20, 96, default=50.0)

        inv_w = weights.investment
        inv_factors = [
            SubFactorScore(
                key="fundamental_quality",
                label="基本面质量 (Gross & Operating Margin)",
                score=fq_score,
                weight=inv_w["fundamental_quality"],
                weighted_contribution=round(fq_score * inv_w["fundamental_quality"], 2),
                raw_value={"gross_margin": gm, "operating_margin": om},
                unit="ratio",
                formula="0.55×Map(GrossMargin,[15%,65%]) + 0.45×Map(OpMargin,[5%,35%])",
                data_source=fund_src,
                evidence=f"毛利率={f'{gm*100:.1f}%' if gm is not None else 'N/A'}, 营业利润率={f'{om*100:.1f}%' if om is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="profitability",
                label="盈利能力 (ROE)",
                score=prof_score,
                weight=inv_w["profitability"],
                weighted_contribution=round(prof_score * inv_w["profitability"], 2),
                raw_value=roe,
                unit="ratio",
                formula="LinearMap(ROE, [3%, 30%] -> [20, 96])",
                data_source=fund_src,
                evidence=f"ROE={f'{roe*100:.1f}%' if roe is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="growth",
                label="成长能力 (Revenue & Earnings YoY)",
                score=grw_score,
                weight=inv_w["growth"],
                weighted_contribution=round(grw_score * inv_w["growth"], 2),
                raw_value={"revenue_yoy": rev_g, "earnings_yoy": earn_g},
                unit="ratio",
                formula="0.6×Map(RevYoY,[-5%,30%]) + 0.4×Map(EarnYoY,[-10%,35%])",
                data_source=fund_src,
                evidence=f"营收同比={f'{rev_g*100:.1f}%' if rev_g is not None else 'N/A'}, 利润同比={f'{earn_g*100:.1f}%' if earn_g is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="financial_health",
                label="财务健康度 (Debt/Equity & Liquidity)",
                score=health_score,
                weight=inv_w["financial_health"],
                weighted_contribution=round(health_score * inv_w["financial_health"], 2),
                raw_value={"debt_to_equity": dte, "current_ratio": cr},
                unit="ratio",
                formula="0.65×InvMap(D/E,[15%,220%]) + 0.35×Map(CurrentRatio,[0.7,2.5])",
                data_source=fund_src,
                evidence=f"资产负债比(D/E)={f'{dte:.1f}%' if dte is not None else 'N/A'}, 流动比率={f'{cr:.2f}' if cr is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="valuation",
                label="估值合理性 (PE_TTM & PEG)",
                score=val_score,
                weight=inv_w["valuation"],
                weighted_contribution=round(val_score * inv_w["valuation"], 2),
                raw_value={"pe_ttm": pe, "peg": peg},
                unit="x",
                formula="0.6×InvMap(PE,[12,55]) + 0.4×InvMap(PEG,[0.8,3.0])",
                data_source=fund_src,
                evidence=f"PE(TTM)={f'{pe:.1f}x' if pe is not None else 'N/A'}, PEG={f'{peg:.2f}' if peg is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="cash_flow",
                label="现金流质量 (FCF / Revenue)",
                score=cf_score,
                weight=inv_w["cash_flow"],
                weighted_contribution=round(cf_score * inv_w["cash_flow"], 2),
                raw_value=fcf_rev,
                unit="ratio",
                formula="LinearMap(FCF/Revenue, [-2%, 25%] -> [20, 96])",
                data_source=fund_src,
                evidence=f"自由现金流/营收={f'{fcf_rev*100:.1f}%' if fcf_rev is not None else 'N/A'}",
            ),
        ]
        inv_base = _clamp(sum(f.weighted_contribution for f in inv_factors))
        inv_mod_val = float(uzi_eval["investment_modifier"])
        inv_total = _clamp(inv_base + inv_mod_val)
        inv_detail = DimensionScoreDetail(
            dimension="investment",
            label="Investment Score (投资价值评分)",
            total_score=inv_total,
            base_score=inv_base,
            modifiers=[
                ScoreModifier(
                    name="UZI 多流派评审团共识修正",
                    delta=inv_mod_val,
                    source=uzi_eval["source"],
                    rationale="; ".join(f"{v['school']}:{v['stance']}({v['score']:+.1f})" for v in uzi_eval["school_votes"]),
                )
            ],
            factors=inv_factors,
            updated_at=now_iso,
        )

        # =====================================================================
        # B. Timing Score (0 - 100)
        # =====================================================================
        r20 = tech.get("return_20d") or 0.0
        r60 = tech.get("return_60d")
        r120 = tech.get("return_120d")
        trend_score = _clamp(
            0.45 * _linear_map(r20, -0.12, 0.14, 15, 95)
            + 0.35 * _linear_map(r60, -0.18, 0.25, 15, 95, default=50.0)
            + 0.20 * _linear_map(r120, -0.25, 0.40, 15, 95, default=50.0)
        )

        close_p = float(tech["last_close"])
        ma5, ma20, ma60 = tech.get("ma5"), tech.get("ma20"), tech.get("ma60")
        ma_pts = 25.0
        if ma5 and close_p > ma5:
            ma_pts += 15.0
        if ma20 and close_p > ma20:
            ma_pts += 25.0
        if ma60 and close_p > ma60:
            ma_pts += 15.0
        if tech.get("ma20_above_ma60"):
            ma_pts += 15.0
        ma_score = _clamp(ma_pts)

        rsi14 = float(tech.get("rsi_14") or 50.0)
        # Sweet spot for momentum trend is RSI 50-68; >78 is overbought risk; <30 is oversold bounce candidate
        if 50 <= rsi14 <= 68:
            rsi_sub = 84.0
        elif 40 <= rsi14 < 50:
            rsi_sub = 60.0
        elif 68 < rsi14 <= 78:
            rsi_sub = 68.0
        elif rsi14 > 78:
            rsi_sub = 42.0
        else:
            rsi_sub = 52.0  # oversold mean-reversion zone
        macd_sub = 82.0 if tech.get("macd_bullish") else (58.0 if (tech.get("macd_hist") or 0.0) > -0.05 else 32.0)
        rsi_macd_score = _clamp(0.5 * rsi_sub + 0.5 * macd_sub)

        vol_ratio = float(tech.get("volume_ratio_20d") or 1.0)
        if r20 >= 0:
            vol_score = _linear_map(vol_ratio, 0.65, 1.55, 35, 92)
        else:
            vol_score = _linear_map(vol_ratio, 1.55, 0.65, 25, 72)

        dist_52w = float(tech.get("dist_from_52w_high") or -0.15)
        bp_score = _linear_map(dist_52w, -0.35, -0.01, 25, 92)
        if ma20 and 0.0 <= (close_p - ma20) / ma20 <= 0.03 and tech.get("ma20_above_ma60"):
            bp_score = _clamp(bp_score + 8.0)

        rs60 = tech.get("relative_strength_60d")
        mom_rs_score = _linear_map(rs60 if rs60 is not None else r20, -0.15, 0.18, 20, 95, default=55.0)

        tim_w = weights.timing
        tim_factors = [
            SubFactorScore(
                key="multi_period_trend",
                label="多周期趋势 (20D/60D/120D Trend)",
                score=trend_score,
                weight=tim_w["multi_period_trend"],
                weighted_contribution=round(trend_score * tim_w["multi_period_trend"], 2),
                raw_value={"ret_20d": r20, "ret_60d": r60, "ret_120d": r120},
                unit="ratio",
                formula="0.45×Map(Ret20D) + 0.35×Map(Ret60D) + 0.20×Map(Ret120D)",
                data_source=bar_src,
                evidence=f"20D={r20*100:+.1f}%, 60D={f'{r60*100:+.1f}%' if r60 is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="ma_alignment",
                label="均线排列 (Price vs MA5/20/60)",
                score=ma_score,
                weight=tim_w["ma_alignment"],
                weighted_contribution=round(ma_score * tim_w["ma_alignment"], 2),
                raw_value={"close": close_p, "ma5": ma5, "ma20": ma20, "ma60": ma60},
                unit="price",
                formula="StepScore(Close>MA5, Close>MA20, Close>MA60, MA20>MA60)",
                data_source=bar_src,
                evidence=f"Close={close_p:.2f}, MA20={f'{ma20:.2f}' if ma20 else 'N/A'}, MA60={f'{ma60:.2f}' if ma60 else 'N/A'}",
            ),
            SubFactorScore(
                key="rsi_macd",
                label="RSI + MACD 动量状态",
                score=rsi_macd_score,
                weight=tim_w["rsi_macd"],
                weighted_contribution=round(rsi_macd_score * tim_w["rsi_macd"], 2),
                raw_value={"rsi_14": rsi14, "macd_hist": tech.get("macd_hist")},
                unit="index",
                formula="0.5×Regime(RSI14) + 0.5×Signal(MACD_DIF>DEA & Hist↑)",
                data_source=bar_src,
                evidence=f"RSI14={rsi14:.1f}, MACD柱={tech.get('macd_hist', 0.0):+.3f}",
            ),
            SubFactorScore(
                key="volume_change",
                label="成交量变化 (5D/20D Volume Ratio)",
                score=vol_score,
                weight=tim_w["volume_change"],
                weighted_contribution=round(vol_score * tim_w["volume_change"], 2),
                raw_value=vol_ratio,
                unit="x",
                formula="DirectionSignedMap(Vol5D / Vol20D)",
                data_source=bar_src,
                evidence=f"5日/20日均量比={vol_ratio:.2f}x",
            ),
            SubFactorScore(
                key="breakout_pullback",
                label="突破与回踩结构 (52W High & MA20 Support)",
                score=bp_score,
                weight=tim_w["breakout_pullback"],
                weighted_contribution=round(bp_score * tim_w["breakout_pullback"], 2),
                raw_value=dist_52w,
                unit="ratio",
                formula="Map(DistFrom52WHigh, [-35%, -1%]) + PullbackBonus",
                data_source=bar_src,
                evidence=f"距52周高点={dist_52w*100:.1f}%",
            ),
            SubFactorScore(
                key="momentum_rs",
                label="动量与相对强弱 (60D Alpha vs Benchmark)",
                score=mom_rs_score,
                weight=tim_w["momentum_rs"],
                weighted_contribution=round(mom_rs_score * tim_w["momentum_rs"], 2),
                raw_value=rs60,
                unit="ratio",
                formula="LinearMap(Ret60D - BenchRet60D, [-15%, +18%])",
                data_source=bar_src,
                evidence=f"60D超额收益={f'{rs60*100:+.1f}%' if rs60 is not None else 'Using absolute momentum'}",
            ),
        ]
        tim_base = _clamp(sum(f.weighted_contribution for f in tim_factors))
        tim_mod_val = float(uzi_eval["timing_modifier"])
        tim_total = _clamp(tim_base + tim_mod_val)
        tim_detail = DimensionScoreDetail(
            dimension="timing",
            label="Timing Score (交易时机评分)",
            total_score=tim_total,
            base_score=tim_base,
            modifiers=[
                ScoreModifier(
                    name="Serenity AI 技术卡位修正",
                    delta=tim_mod_val,
                    source=uzi_eval["source"],
                    rationale="结合均线结构、量能配合与 RSI 过热保护修正右侧时机分",
                )
            ],
            factors=tim_factors,
            updated_at=now_iso,
        )

        # =====================================================================
        # C. Risk Score (0 - 100, HIGHER = MORE DANGEROUS)
        # =====================================================================
        ann_vol = float(tech.get("annual_volatility_60d") or 0.28)
        vol_risk = _linear_map(ann_vol, 0.14, 0.65, 12, 95)

        max_dd = float(tech.get("max_drawdown_252d") or 0.15)
        dd_risk = _linear_map(max_dd, 0.06, 0.48, 12, 95)

        if pe is not None and pe < 0:
            val_risk = 82.0
        elif pe is not None:
            val_risk = _linear_map(pe, 14.0, 75.0, 15, 92)
        else:
            val_risk = 45.0

        earn_days = fund.next_earnings_days if fund else None
        if earn_days is not None and 0 <= earn_days <= 7:
            event_risk = 85.0
        elif earn_days is not None and 7 < earn_days <= 21:
            event_risk = 55.0
        else:
            event_risk = 25.0

        beta = fund.beta if (fund and fund.beta is not None) else 1.0
        sec_share = _compute_watchlist_sector_share(fund.sector if fund else None)
        conc_risk = _clamp(0.55 * _linear_map(beta, 0.6, 1.9, 15, 88) + 0.45 * _linear_map(sec_share, 0.15, 0.75, 18, 85))

        vix_val, vix_src = _get_live_vix_level()
        sys_risk = _linear_map(vix_val, 13.0, 34.0, 18, 92, default=38.0)

        rsk_w = weights.risk
        rsk_factors = [
            SubFactorScore(
                key="historical_volatility",
                label="历史波动率风险 (60D Annualized Vol)",
                score=vol_risk,
                weight=rsk_w["historical_volatility"],
                weighted_contribution=round(vol_risk * rsk_w["historical_volatility"], 2),
                raw_value=ann_vol,
                unit="ratio",
                formula="LinearMap(Vol60D_Ann, [14%, 65%] -> [12, 95])",
                data_source=bar_src,
                evidence=f"60日年化波动率={ann_vol*100:.1f}%",
            ),
            SubFactorScore(
                key="max_drawdown",
                label="最大回撤风险 (252D Max Drawdown)",
                score=dd_risk,
                weight=rsk_w["max_drawdown"],
                weighted_contribution=round(dd_risk * rsk_w["max_drawdown"], 2),
                raw_value=max_dd,
                unit="ratio",
                formula="LinearMap(MaxDD_252D, [6%, 48%] -> [12, 95])",
                data_source=bar_src,
                evidence=f"过去一年最大回撤=-{max_dd*100:.1f}%",
            ),
            SubFactorScore(
                key="valuation_risk",
                label="估值泡沫/亏损风险 (PE Stretch)",
                score=val_risk,
                weight=rsk_w["valuation_risk"],
                weighted_contribution=round(val_risk * rsk_w["valuation_risk"], 2),
                raw_value=pe,
                unit="x",
                formula="NegativePE->82; else LinearMap(PE, [14, 75] -> [15, 92])",
                data_source=fund_src,
                evidence=f"PE(TTM)={f'{pe:.1f}x' if pe is not None else 'N/A'}",
            ),
            SubFactorScore(
                key="earnings_event_risk",
                label="财报事件窗口风险 (Earnings Proximity)",
                score=event_risk,
                weight=rsk_w["earnings_event_risk"],
                weighted_contribution=round(event_risk * rsk_w["earnings_event_risk"], 2),
                raw_value=earn_days,
                unit="days",
                formula="0..7d->85; 8..21d->55; >21d->25",
                data_source=fund_src,
                evidence=f"距下次财报={f'{earn_days}天' if earn_days is not None else '非临近窗口'}",
            ),
            SubFactorScore(
                key="sector_concentration",
                label="Beta与候选池行业集中度 (Risk X-Ray)",
                score=conc_risk,
                weight=rsk_w["sector_concentration"],
                weighted_contribution=round(conc_risk * rsk_w["sector_concentration"], 2),
                raw_value={"beta": beta, "sector_pool_share": sec_share},
                unit="ratio",
                formula="0.55×Map(Beta,[0.6,1.9]) + 0.45×Map(SectorPoolShare,[15%,75%])",
                data_source=fund_src,
                evidence=f"Beta={beta:.2f}, 候选池同行业占比={sec_share*100:.0f}%",
            ),
            SubFactorScore(
                key="market_systemic_risk",
                label="市场系统性风险 (CBOE VIX Regime)",
                score=sys_risk,
                weight=rsk_w["market_systemic_risk"],
                weighted_contribution=round(sys_risk * rsk_w["market_systemic_risk"], 2),
                raw_value=vix_val,
                unit="pts",
                formula="LinearMap(VIX, [13, 34] -> [18, 92])",
                data_source=vix_src,
                evidence=f"实时 VIX={f'{vix_val:.2f}' if vix_val is not None else '中性默认'}",
            ),
        ]
        rsk_total = _clamp(sum(f.weighted_contribution for f in rsk_factors))
        rsk_detail = DimensionScoreDetail(
            dimension="risk",
            label="Risk Score (风险评分 · 越高越危险)",
            total_score=rsk_total,
            base_score=rsk_total,
            modifiers=[],
            factors=rsk_factors,
            updated_at=now_iso,
        )

        # Decision Matrix & Trade Plan
        sig_level, dec_label, dec_action, matched_rule = evaluate_decision_matrix(
            investment_score=inv_total,
            timing_score=tim_total,
            risk_score=rsk_total,
            cfg=matrix_cfg,
        )

        trade_plan = build_trade_plan(
            symbol=canonical,
            currency=ident["currency"],
            current_price=close_p,
            technicals=tech,
            investment_score=inv_total,
            timing_score=tim_total,
            risk_score=rsk_total,
            signal_level=sig_level,
            cfg=matrix_cfg,
        )

        composite_rank = round(0.45 * inv_total + 0.35 * tim_total + 0.20 * (100.0 - rsk_total), 2)
        stock_name = fund.name if fund else canonical

        result = StockScoreResponse(
            symbol=raw_symbol.strip().upper(),
            canonical_symbol=canonical,
            name=stock_name,
            market=ident["market"],
            price=round(close_p, 4),
            currency=ident["currency"],
            investment=inv_detail,
            timing=tim_detail,
            risk=rsk_detail,
            composite_rank_score=composite_rank,
            signal_level=sig_level,
            decision_label=dec_label,
            decision_action=dec_action,
            matched_rule=matched_rule,
            trade_plan=trade_plan,
            provenance=bar_prov,
        )

        if persist_history:
            db.execute(
                """
                INSERT INTO score_history
                (symbol, market, investment_score, timing_score, risk_score, signal_level, decision_label, breakdown_json, weights_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    canonical,
                    ident["market"],
                    inv_total,
                    tim_total,
                    rsk_total,
                    sig_level,
                    dec_label,
                    json.dumps(
                        {
                            "price": close_p,
                            "composite_rank_score": composite_rank,
                            "matched_rule": matched_rule,
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(weights.model_dump(), ensure_ascii=False),
                    now_iso,
                ),
            )

        if custom_weights is None:
            cache.set(cache_key, result.model_dump(), ttl_seconds=TTL_SCORES)
        return result

    def get_score_history(self, raw_symbol: str, limit: int = 30) -> List[Dict[str, Any]]:
        ident = resolve_symbol_identity(raw_symbol)
        rows = db.fetchall(
            """
            SELECT id, symbol, market, investment_score, timing_score, risk_score,
                   signal_level, decision_label, breakdown_json, recorded_at
            FROM score_history
            WHERE symbol = ?
            ORDER BY recorded_at DESC
            LIMIT ?
            """,
            (ident["canonical"], max(1, min(limit, 200))),
        )
        out = []
        for r in reversed(rows):
            extra = {}
            try:
                extra = json.loads(r["breakdown_json"])
            except Exception:
                pass
            out.append(
                {
                    "id": r["id"],
                    "symbol": r["symbol"],
                    "investment_score": r["investment_score"],
                    "timing_score": r["timing_score"],
                    "risk_score": r["risk_score"],
                    "signal_level": r["signal_level"],
                    "decision_label": r["decision_label"],
                    "price": extra.get("price"),
                    "composite_rank_score": extra.get("composite_rank_score"),
                    "recorded_at": r["recorded_at"],
                }
            )
        return out


scoring_engine = ThreeDimensionalScoringEngine()
