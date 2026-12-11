"""Structured multi-market Chinese Daily Research Report generator (v3.9).

Generates a 10-section structured report covering CN / US / HK / Crypto markets,
macro/rates/liquidity, sector ETF flow proxies, watchlist changes vs previous
report, evidence-backed focus picks (0-5, never padded), L1 exits & holdings
risk, macro/earnings/holiday calendar, running strategy & signal ledger status,
and today's concrete action checklist.

Every investment judgment attaches 5 explicit provenance fields:
``source``, ``as_of``, ``basis``, ``risks``, ``invalidation``.

Non-trading days never repackage stale closing quotes as fresh market moves,
while crypto spot markets remain monitored 24/7.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from config import settings
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import Base, SessionLocal, _migrate_columns, engine
from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator
from decision.report_email import (
    _fmt_pct,
    _fmt_price,
    build_email_subject,
    render_daily_report_html,
    render_daily_report_text,
)
from models.signal import DailyBrief, DailyReportDelivery
from research.roles import derive_research_roles
from scoring.fusion import ScoreFusionEngine
from services.market_calendar import (
    BJT,
    CALENDAR_MODE_FALLBACK,
    MARKET_LABEL_ZH,
    MARKETS,
    bjt_today,
    market_for_symbol_market,
    market_session_context,
    normalize_market,
    quote_is_current_for_session,
    upcoming_closures,
)

logger = logging.getLogger(__name__)

MAX_UNIVERSE_SYMBOLS = 24
MAX_FOCUS_PICKS = 5

MARKET_BENCHMARKS: Dict[str, List[Dict[str, Any]]] = {
    "CN": [
        {"symbol": "000001.SH", "name": "上证指数", "currency": "CNY", "is_index": True},
        {"symbol": "000300.SH", "name": "沪深300", "currency": "CNY", "is_index": True},
        {"symbol": "399006.SZ", "name": "创业板指", "currency": "CNY", "is_index": True},
    ],
    "US": [
        {"symbol": "SPY", "name": "标普500 ETF", "currency": "USD", "is_index": False},
        {"symbol": "QQQ", "name": "纳斯达克100 ETF", "currency": "USD", "is_index": False},
        {"symbol": "DIA", "name": "道琼斯 ETF", "currency": "USD", "is_index": False},
        {"symbol": "^VIX", "name": "恐慌指数 VIX", "currency": "USD", "is_index": True},
    ],
    "HK": [
        {"symbol": "^HSI", "name": "恒生指数", "currency": "HKD", "is_index": True},
        {"symbol": "2800.HK", "name": "盈富基金", "currency": "HKD", "is_index": False},
        {"symbol": "3033.HK", "name": "恒生科技 ETF", "currency": "HKD", "is_index": False},
    ],
    "CRYPTO": [
        {"symbol": "BTC-USDT", "name": "比特币 (CEX 现货)", "currency": "USDT", "is_index": False},
        {"symbol": "ETH-USDT", "name": "以太坊 (CEX 现货)", "currency": "USDT", "is_index": False},
        {"symbol": "SOL-USDT", "name": "Solana (CEX 现货)", "currency": "USDT", "is_index": False},
    ],
}

US_SECTOR_ETFS: List[Dict[str, str]] = [
    {"symbol": "XLK", "name": "科技"},
    {"symbol": "XLC", "name": "通信服务"},
    {"symbol": "XLI", "name": "工业"},
    {"symbol": "XLP", "name": "必需消费"},
    {"symbol": "XLU", "name": "公用事业"},
    {"symbol": "XLRE", "name": "房地产"},
    {"symbol": "XLV", "name": "医疗保健"},
    {"symbol": "XLF", "name": "金融"},
    {"symbol": "XLE", "name": "能源"},
    {"symbol": "XLB", "name": "原材料"},
    {"symbol": "XLY", "name": "可选消费"},
]

CN_SECTOR_ETFS: List[Dict[str, str]] = [
    {"symbol": "510300.SH", "name": "沪深300"},
    {"symbol": "512480.SH", "name": "半导体"},
    {"symbol": "515030.SH", "name": "新能源车"},
    {"symbol": "512880.SH", "name": "证券"},
    {"symbol": "512010.SH", "name": "医药"},
]

DEFAULT_CRYPTO_UNIVERSE = ["BTC-USDT", "ETH-USDT"]


_daily_report_tables_ready_engine_id: Optional[int] = None


def ensure_daily_report_tables(target_engine=None) -> None:
    global _daily_report_tables_ready_engine_id
    import database as _db_mod

    if target_engine is None and _db_mod.is_db_read_only_guard_enabled():
        _daily_report_tables_ready_engine_id = id(_db_mod.engine)
        return
    eng = target_engine or _db_mod.engine
    if target_engine is None and _daily_report_tables_ready_engine_id == id(eng):
        return
    Base.metadata.create_all(
        bind=eng,
        tables=[DailyBrief.__table__, DailyReportDelivery.__table__],
    )
    _migrate_columns(eng)
    if target_engine is None:
        _daily_report_tables_ready_engine_id = id(eng)


def _fmt_bjt(dt: Optional[datetime] = None) -> str:
    d = dt or datetime.now(timezone.utc)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(BJT).strftime("%Y-%m-%d %H:%M BJT")


def _parse_iso_to_bjt(raw: Any) -> str:
    if not raw:
        return "时间未披露"
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BJT).strftime("%Y-%m-%d %H:%M BJT")
    except Exception:
        return str(raw)


def _make_provenance(
    *,
    source: str,
    as_of: str,
    basis: str,
    risks: str,
    invalidation: str,
) -> Dict[str, str]:
    return {
        "source": source or "QuantPilot 数据网关",
        "as_of": as_of or _fmt_bjt(),
        "basis": basis or "基于最新实测数据与规则判定",
        "risks": risks or "市场波动与数据源延迟可能影响判断时效",
        "invalidation": invalidation or "下一交易时段新数据刷新或核心条件反向突破时失效",
    }


def _safe_float(val: Any) -> Optional[float]:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _parse_markets(markets: Optional[Sequence[str]]) -> List[str]:
    if markets is None:
        raw = [x.strip() for x in (settings.DAILY_REPORT_MARKETS or "CN,HK,US,CRYPTO").split(",") if x.strip()]
    else:
        raw = list(markets)
    out: List[str] = []
    for m in raw:
        try:
            nm = normalize_market(m)
            if nm not in out:
                out.append(nm)
        except ValueError:
            continue
    return out or list(MARKETS)


def _build_universe(explicit_universe: Optional[Sequence[str]], enabled_markets: List[str]) -> List[str]:
    if explicit_universe:
        seen: List[str] = []
        for s in explicit_universe:
            val = str(s or "").strip()
            if val and val not in seen:
                seen.append(val)
        return seen[:MAX_UNIVERSE_SYMBOLS]

    from runtime_config import get_runtime_config

    cfg = get_runtime_config() or {}
    merged: List[str] = []

    def _add(sym: str) -> None:
        s = str(sym or "").strip()
        if not s:
            return
        try:
            ident = resolve_symbol_identity(s)
            canon = ident["canonical"]
            mkt = market_for_symbol_market(ident["market"])
        except InvalidSymbolError:
            canon = s.upper()
            mkt = "US"
        if mkt in enabled_markets and canon not in merged:
            merged.append(canon)

    for s in cfg.get("default_universe") or settings.DEFAULT_UNIVERSE:
        _add(s)
    if "CN" in enabled_markets:
        for s in cfg.get("cn_universe") or settings.DEFAULT_CN_UNIVERSE:
            _add(s)
    try:
        from intelligence.workbench_service import get_watchlist

        wl = get_watchlist() or {}
        for item in wl.get("items") or []:
            _add(item.get("canonical_symbol") or item.get("symbol") or "")
    except Exception:
        pass
    if "CRYPTO" in enabled_markets:
        for s in DEFAULT_CRYPTO_UNIVERSE:
            _add(s)
    return merged[:MAX_UNIVERSE_SYMBOLS]


def _collect_market_section(
    market: str,
    now_utc: datetime,
    us_overview_cache: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ctx = market_session_context(market, now_utc)
    now_bjt = _fmt_bjt(now_utc)
    if not ctx["fresh"]:
        return {
            **ctx,
            "skipped_stale": True,
            "quotes": [],
            "environment_zh": ctx["status_zh"],
            "provenance": _make_provenance(
                source=f"market_calendar({ctx['calendar_mode']})",
                as_of=now_bjt,
                basis=f"{ctx['label_zh']} 过去 24 小时无新收盘（最近交易日 {ctx['last_session']}），按规则跳过旧行情包装",
                risks="休市期间海外关联市场或宏观突发事件可能在下一交易日开盘形成跳空缺口",
                invalidation=f"下一交易日 {ctx['next_session'] or '开盘后'} 产生新的收盘数据时失效",
            ),
        }

    benchmarks = MARKET_BENCHMARKS.get(market) or []
    quotes_out: List[Dict[str, Any]] = []
    sources: List[str] = []
    valid_changes: List[float] = []
    latest_ts = ""

    us_indices = (us_overview_cache or {}).get("indices") or {}
    for b in benchmarks:
        sym = b["symbol"]
        q: Dict[str, Any] = {}
        try:
            if market == "US" and sym in us_indices and isinstance(us_indices[sym], dict):
                q = us_indices[sym]
            else:
                q = gateway.get_quote(sym) or {}
        except Exception as exc:
            q = {"quality_status": QualityStatus.UNAVAILABLE, "error": type(exc).__name__}

        price = _safe_float(q.get("price"))
        chg = _safe_float(q.get("change_percent"))
        quality = str(q.get("quality_status") or QualityStatus.UNAVAILABLE)
        avail = quality != QualityStatus.UNAVAILABLE and price is not None and price > 0
        src = str(q.get("source") or "unknown")
        as_of_raw = q.get("updated_at") or q.get("as_of")
        stale_quote = avail and not quote_is_current_for_session(q, ctx)
        if avail:
            if src and src not in sources:
                sources.append(src)
            if not b.get("is_index") or sym != "^VIX":
                if chg is not None:
                    valid_changes.append(chg)
            if as_of_raw and str(as_of_raw) > latest_ts:
                latest_ts = str(as_of_raw)
        quotes_out.append(
            {
                "symbol": sym,
                "name": b["name"],
                "currency": b["currency"],
                "is_index": bool(b.get("is_index")),
                "price": round(price, 4) if price is not None else None,
                "change_percent": round(chg, 2) if chg is not None else None,
                "quality_status": quality,
                "source": src if avail else None,
                "as_of": as_of_raw,
                "available": avail,
                "is_stale_quote": stale_quote,
            }
        )

    if not valid_changes:
        env_zh = f"{ctx['label_zh']} 基准行情暂缺，无法判断市场强弱（请勿按缺失数据臆测趋势）。"
    else:
        avg_chg = round(sum(valid_changes) / len(valid_changes), 2)
        if avg_chg >= 1.0:
            tone = "偏强上攻"
        elif avg_chg <= -1.0:
            tone = "偏弱承压"
        else:
            tone = "震荡分化"
        extra = "（注：加密资产为 CEX 现货参考价，链上 DEX 监控将于第五阶段接入）" if market == "CRYPTO" else ""
        env_zh = f"{ctx['label_zh']}核心指数/基准均值 {avg_chg:+.2f}%，整体表现{tone}。{extra}"

    stale_cnt = sum(1 for x in quotes_out if x["is_stale_quote"])
    risk_note = "行情存在滞后报价，需以盘口实时成交为准" if stale_cnt else "盘中波动或宏观突发消息可能迅速改变短线节奏"
    return {
        **ctx,
        "skipped_stale": False,
        "quotes": quotes_out,
        "environment_zh": env_zh,
        "provenance": _make_provenance(
            source=", ".join(sources) if sources else "行情网关(暂缺)",
            as_of=_parse_iso_to_bjt(latest_ts) if latest_ts else now_bjt,
            basis=f"基于 {ctx['label_zh']} 基准标的最近有效报价（{sum(1 for x in quotes_out if x['available'])}/{len(quotes_out)} 可用）",
            risks=risk_note,
            invalidation="下一交易时段核心指数反向突破前一日高低点或波动率大幅抬升时失效",
        ),
    }


def _collect_macro_section(now_utc: datetime, us_overview: Dict[str, Any]) -> Dict[str, Any]:
    now_bjt = _fmt_bjt(now_utc)
    metrics: List[Dict[str, str]] = []
    sources: List[str] = []
    risk_flags: List[str] = []

    # 1. Fed Treasury Yields & SOFR
    try:
        rates = gateway.get_macro_rates(force_refresh=False) or {}
        if rates.get("available"):
            yields = rates.get("yields") or {}
            y10 = yields.get("10Y")
            y2 = yields.get("2Y")
            sp = rates.get("spread_10y_2y")
            sofr = (rates.get("sofr") or {}).get("rate_pct")
            parts = []
            if y10 is not None:
                parts.append(f"10Y {y10:.2f}%")
            if y2 is not None:
                parts.append(f"2Y {y2:.2f}%")
            if sp is not None:
                parts.append(f"10Y-2Y 利差 {sp:+.2f}%")
            if sofr is not None:
                parts.append(f"SOFR {sofr:.2f}%")
            label = rates.get("curve_label_zh") or ""
            metrics.append({"label": "美债收益率与资金利率", "value": " · ".join(parts) + (f"（{label}）" if label else "")})
            sources.extend(rates.get("sources_used") or ["federal_reserve_h15"])
            if rates.get("inverted"):
                risk_flags.append("美债 10Y-2Y 收益率曲线倒挂")
        else:
            metrics.append({"label": "美债收益率与资金利率", "value": "暂不可用（Fed H.15 / NY Fed 数据源未返回）"})
    except Exception:
        metrics.append({"label": "美债收益率与资金利率", "value": "暂不可用"})

    # 2. VIX Regime
    try:
        from services.market_regime import get_cross_market_liquidity, get_vix_regime_snapshot

        vs = get_vix_regime_snapshot(force_refresh=False) or {}
        vix_spot = _safe_float(vs.get("vix_spot")) or _safe_float(us_overview.get("vix_level"))
        ratio = _safe_float(vs.get("vix_term_ratio"))
        if vix_spot is not None:
            r_str = f"，期限结构 VIX/VIX3M = {ratio:.2f}" if ratio is not None else ""
            brake = "（触发波动率硬刹车）" if vs.get("hard_brake") else ""
            metrics.append({"label": "波动率与风险情绪", "value": f"VIX {vix_spot:.2f}{r_str}{brake}"})
            sources.append("market_regime(VIX)")
            if vs.get("hard_brake") or vix_spot >= 25:
                risk_flags.append(f"VIX 高位 ({vix_spot:.1f})")
        else:
            metrics.append({"label": "波动率与风险情绪", "value": "VIX 暂不可用"})

        liq = get_cross_market_liquidity(force_refresh=False) or {}
        if liq.get("available"):
            metrics.append({"label": "跨市场流动性", "value": liq.get("summary_zh") or liq.get("badge_zh") or "正常"})
            sources.append("cross_market_liquidity")
            if liq.get("stress_count"):
                risk_flags.append(f"流动性压力信号 {liq['stress_count']} 项")
        else:
            metrics.append({"label": "跨市场流动性", "value": "暂不可用（降级跳过）"})
    except Exception:
        metrics.append({"label": "波动率与流动性", "value": "暂不可用"})

    # 3. FX Rates
    try:
        from services.fx_rates import get_units_per_usd_snapshot

        fx = get_units_per_usd_snapshot(force_refresh=False) or {}
        r = fx.get("rates_per_usd") or {}
        cny = _safe_float(r.get("CNY"))
        hkd = _safe_float(r.get("HKD"))
        if cny and hkd:
            metrics.append({"label": "主要汇率基准", "value": f"USD/CNY {cny:.4f} · USD/HKD {hkd:.4f}（质量：{fx.get('fx_quality') or 'unknown'}）"})
            sources.append("fx_rates")
    except Exception:
        pass

    # 4. Cached macro headlines (best-effort, non-blocking)
    headlines: List[Dict[str, Any]] = []
    try:
        from intelligence.news_service import get_market_news

        news = get_market_news(scope="macro", limit=5, refresh=False, public_only=True) or {}
        for item in (news.get("items") or [])[:5]:
            headlines.append(
                {
                    "title": item.get("title"),
                    "source": item.get("source"),
                    "sentiment_label_zh": item.get("sentiment_label_zh"),
                    "published_at": item.get("published_at"),
                    "published_at_bjt": _parse_iso_to_bjt(item.get("published_at")),
                }
            )
        if headlines:
            sources.append("market_news")
    except Exception:
        pass

    uniq_src = list(dict.fromkeys(sources))
    return {
        "metrics": metrics,
        "headlines": headlines,
        "risk_flags": risk_flags,
        "provenance": _make_provenance(
            source=", ".join(uniq_src) if uniq_src else "宏观数据源(暂缺)",
            as_of=now_bjt,
            basis="聚合美债收益率曲线、SOFR、VIX 期限结构、跨市场流动性与汇率快照",
            risks="；".join(risk_flags) if risk_flags else "若央行表态或通胀/就业数据超预期，利率与波动率将快速重定价",
            invalidation="10Y 美债收益率单日波动超 15bps 或 VIX 突破 25 / 出现期限倒挂时重估宏观环境",
        ),
    }


def _collect_sector_group(
    label_zh: str,
    market: str,
    etfs: Sequence[Dict[str, str]],
    market_ctx: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    if market_ctx is None or not market_ctx.get("fresh"):
        return {
            "market": market,
            "label_zh": label_zh,
            "available": False,
            "note": f"{MARKET_LABEL_ZH.get(market, market)}休市（非交易日），不重复包装旧板块涨跌",
            "leaders": [],
            "laggards": [],
            "items": [],
        }

    items: List[Dict[str, Any]] = []
    sources: List[str] = []
    for meta in etfs:
        try:
            q = gateway.get_quote(meta["symbol"]) or {}
            price = _safe_float(q.get("price"))
            chg = _safe_float(q.get("change_percent"))
            qual = str(q.get("quality_status") or QualityStatus.UNAVAILABLE)
            if qual != QualityStatus.UNAVAILABLE and price is not None and price > 0 and chg is not None:
                src = str(q.get("source") or "gateway")
                if src not in sources:
                    sources.append(src)
                items.append(
                    {
                        "symbol": meta["symbol"],
                        "name": meta["name"],
                        "price": round(price, 3),
                        "change_percent": round(chg, 2),
                        "source": src,
                        "as_of": q.get("updated_at"),
                    }
                )
        except Exception:
            continue

    if not items:
        return {
            "market": market,
            "label_zh": label_zh,
            "available": False,
            "note": "板块 ETF 行情暂不可用",
            "leaders": [],
            "laggards": [],
            "items": [],
        }

    ranked = sorted(items, key=lambda x: x["change_percent"], reverse=True)
    return {
        "market": market,
        "label_zh": label_zh,
        "available": True,
        "note": None,
        "leaders": ranked[:3],
        "laggards": list(reversed(ranked[-3:])) if len(ranked) >= 3 else list(reversed(ranked)),
        "items": ranked,
        "sources": sources,
    }


def _collect_sectors_section(
    now_utc: datetime,
    markets_by_code: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    groups: List[Dict[str, Any]] = []
    sources: List[str] = []
    if "US" in markets_by_code:
        g_us = _collect_sector_group("美股 SPDR 行业板块 (1日代理)", "US", US_SECTOR_ETFS, markets_by_code["US"])
        groups.append(g_us)
        sources.extend(g_us.get("sources") or [])
    if "CN" in markets_by_code:
        g_cn = _collect_sector_group("A股主要行业 ETF (1日代理)", "CN", CN_SECTOR_ETFS, markets_by_code["CN"])
        groups.append(g_cn)
        sources.extend(g_cn.get("sources") or [])

    return {
        "proxy_note": "注：板块强弱与资金倾向以代表性行业 ETF 涨跌幅作为代理指标（非交易所逐笔资金净流入数据）。",
        "groups": groups,
        "provenance": _make_provenance(
            source=", ".join(dict.fromkeys(sources)) if sources else "行业 ETF 行情(休市或暂缺)",
            as_of=_fmt_bjt(now_utc),
            basis="按各主要行业代表 ETF 最新交易日涨跌幅横向排序",
            risks="单日板块轮动噪声较大，ETF 涨跌幅不等同于主力资金持续净流入",
            invalidation="领涨板块连续 2 个交易日回吐涨幅并跌破 5 日均线时趋势判断失效",
        ),
    }


def _compute_watchlist_changes(
    date_bjt: str,
    evaluated_map: Dict[str, str],
    now_utc: datetime,
) -> Dict[str, Any]:
    """Diff today's evaluated universe & L1/L2 levels against the previous DailyBrief."""
    now_bjt = _fmt_bjt(now_utc)
    prev_date: Optional[str] = None
    prev_map: Dict[str, str] = {}

    db = SessionLocal()
    try:
        prev = (
            db.query(DailyBrief)
            .filter(DailyBrief.date_str < date_bjt)
            .order_by(DailyBrief.date_str.desc())
            .first()
        )
        if prev is not None and prev.report_json:
            parsed = json.loads(prev.report_json)
            pm = parsed.get("symbol_levels")
            if isinstance(pm, dict) and pm:
                prev_date = prev.date_str
                prev_map = {str(k): str(v) for k, v in pm.items()}
    except Exception as exc:
        logger.debug("Previous daily report diff skipped: %s", exc)
    finally:
        db.close()

    if not prev_date:
        return {
            "has_baseline": False,
            "baseline_date": None,
            "newly_l2": [],
            "newly_l1": [],
            "exited_l2": [],
            "added_symbols": [],
            "removed_symbols": [],
            "summary_zh": "首次生成结构化日报，尚无前期对比基线；本期自选池与候选池快照已归档为明日基线。",
            "provenance": _make_provenance(
                source="daily_briefs 历史库",
                as_of=now_bjt,
                basis=f"本期已归档 {len(evaluated_map)} 只监控标的等级快照",
                risks="缺少前期基线时无法自动识别当日新增异动，请结合各标的评分明细复核",
                invalidation="次日生成新日报后自动建立滚动对比基线",
            ),
        }

    newly_l2 = sorted(s for s, lvl in evaluated_map.items() if lvl == "L2" and prev_map.get(s) != "L2")
    newly_l1 = sorted(s for s, lvl in evaluated_map.items() if lvl == "L1" and prev_map.get(s) != "L1")
    exited_l2 = sorted(s for s, lvl in prev_map.items() if lvl == "L2" and evaluated_map.get(s) != "L2")
    added = sorted(s for s in evaluated_map if s not in prev_map)
    removed = sorted(s for s in prev_map if s not in evaluated_map)

    return {
        "has_baseline": True,
        "baseline_date": prev_date,
        "newly_l2": newly_l2,
        "newly_l1": newly_l1,
        "exited_l2": exited_l2,
        "added_symbols": added,
        "removed_symbols": removed,
        "summary_zh": f"对比 {prev_date}：新晋 L2 {len(newly_l2)} 只、新触发 L1 {len(newly_l1)} 只、退出 L2 {len(exited_l2)} 只。",
        "provenance": _make_provenance(
            source=f"daily_briefs ({prev_date} vs {date_bjt})",
            as_of=now_bjt,
            basis="按同口径对比两期报告中各标的决策矩阵等级与自选池成员集合",
            risks="标的停牌或行情暂缺会导致该标的暂时移出有效评估集，需区分真实降级与数据缺失",
            invalidation="人工调整自选池或修改评分/决策阈值后，基线对比口径同步更新",
        ),
    }


def _collect_holding_risks(
    evaluated_items: Dict[str, Dict[str, Any]],
    now_utc: datetime,
) -> Tuple[List[Dict[str, Any]], str]:
    """Cross-reference real holdings with L1 risk exits and unrealized drawdown.

    S3-C1: the deployment virtual ledger (engine_virtual_positions) is the primary book;
    legacy PortfolioHolding is only a historical read-only fallback when no deployment exists.
    """
    from services.deployment_ledger import get_fleet_positions

    now_bjt = _fmt_bjt(now_utc)
    fleet_positions = get_fleet_positions()
    if fleet_positions:
        holdings = {
            item["symbol"]: {
                "quantity": item["quantity"],
                "avg_cost": item["avg_entry_price"],
                "last_price": item.get("last_price"),
                "currency": item.get("currency"),
            }
            for item in fleet_positions
        }
        ledger_scope = "部署舰队统一账本"
    else:
        from intelligence.workbench_service import _load_holding_map

        holdings = _load_holding_map() or {}
        ledger_scope = "legacy 历史只读账本"
    if not holdings:
        return [], "当前组合账本暂无记录在册的持仓（部署舰队与 legacy 均为空）。"

    risks_out: List[Dict[str, Any]] = []
    for sym, h in holdings.items():
        qty = float(h.get("quantity") or 0.0)
        avg_cost = float(h.get("avg_cost") or 0.0)
        item = evaluated_items.get(sym)
        price = item.get("price") if item else None
        source = (item.get("quote_source") if item else None) or "portfolio_holdings"
        as_of = (item.get("price_as_of_bjt") if item else None) or now_bjt
        if price is None:
            last_price = _safe_float(h.get("last_price"))
            if last_price is not None and last_price > 0:
                price = last_price
                source = ledger_scope
        if price is None:
            try:
                q = gateway.get_quote(sym) or {}
                if q.get("quality_status") != QualityStatus.UNAVAILABLE:
                    price = _safe_float(q.get("price"))
                    source = str(q.get("source") or source)
                    as_of = _parse_iso_to_bjt(q.get("updated_at"))
            except Exception:
                price = None

        pnl_pct = round(((price - avg_cost) / avg_cost) * 100.0, 2) if (price and avg_cost > 0) else None
        reasons: List[str] = []
        if item and item.get("level") == "L1":
            reasons.append(f"触发 L1 风险退出（风险分 {item.get('risk_score')}：{item.get('rationale')}）")
        if pnl_pct is not None and pnl_pct <= -5.0:
            reasons.append(f"持仓浮亏达 {pnl_pct:+.2f}%（超 5% 警戒线）")
        if price is None:
            reasons.append("无法取得最新行情，持仓风险敞口未能实时核算")

        if reasons:
            risks_out.append(
                {
                    "symbol": sym,
                    "quantity": qty,
                    "avg_cost": round(avg_cost, 4),
                    "current_price": round(price, 4) if price is not None else None,
                    "unrealized_pnl_pct": pnl_pct,
                    "summary_zh": "；".join(reasons),
                    "provenance": _make_provenance(
                        source=f"{ledger_scope} + {source}",
                        as_of=as_of,
                        basis=f"持仓成本 {avg_cost:.2f}、最新价 {price:.2f}" if price else "持仓行情缺失",
                        risks="若继续放任亏损扩大或忽视 L1 风险信号，可能突破组合回撤上限",
                        invalidation="减仓/止损完成，或风险评分回落至 L1 阈值下方且浮亏收窄至 5% 以内",
                    ),
                }
            )

    if not risks_out:
        return [], f"已核查 {len(holdings)} 只在册持仓（{ledger_scope}），未触发 L1 风险退出或 5% 浮亏警戒线。"
    return risks_out, f"共 {len(holdings)} 只在册持仓（{ledger_scope}），其中 {len(risks_out)} 只触发风险提示。"


def _collect_event_calendar(
    now_utc: datetime,
    universe: Sequence[str],
    enabled_markets: Sequence[str],
) -> Dict[str, Any]:
    now_bjt = _fmt_bjt(now_utc)
    sources: List[str] = []

    macro_events: List[Dict[str, Any]] = []
    blackout_banner = ""
    macro_note = "本周暂无高影响美国宏观事件。"
    try:
        from services.macro_calendar import get_macro_calendar_snapshot

        cal = get_macro_calendar_snapshot(force_refresh=False, now_utc=now_utc) or {}
        if cal.get("available"):
            sources.append(cal.get("source") or "forexfactory")
            blackout_banner = cal.get("banner_zh") or ""
            for ev in (cal.get("events") or [])[:8]:
                macro_events.append(
                    {
                        "title_zh": ev.get("title_zh") or ev.get("title"),
                        "title": ev.get("title"),
                        "scheduled_at_utc": ev.get("scheduled_at_utc"),
                        "time_bjt": _parse_iso_to_bjt(ev.get("scheduled_at_utc")),
                        "forecast": ev.get("forecast"),
                        "previous": ev.get("previous"),
                        "in_blackout": bool(ev.get("in_blackout")),
                    }
                )
        else:
            macro_note = "宏观事件日历源暂不可用（已降级，未伪造事件）。"
    except Exception:
        macro_note = "宏观事件日历源暂不可用。"

    # Upcoming earnings (next 14 days from persisted fundamentals)
    earnings_upcoming: List[Dict[str, Any]] = []
    try:
        from models.market import FundamentalSnapshotRecord

        db = SessionLocal()
        try:
            rows = (
                db.query(FundamentalSnapshotRecord)
                .filter(FundamentalSnapshotRecord.symbol.in_([s.upper() for s in universe]))
                .all()
                if universe
                else []
            )
            for r in rows:
                edays = getattr(r, "next_earnings_days", None)
                if edays is None and getattr(r, "payload_json", None):
                    try:
                        edays = json.loads(r.payload_json or "{}").get("next_earnings_days")
                    except Exception:
                        edays = None
                if isinstance(edays, (int, float)) and 0 <= edays <= 14:
                    earnings_upcoming.append(
                        {
                            "symbol": r.symbol,
                            "days": int(edays),
                            "action": "48h 财报硬黑窗禁开新仓" if edays <= 2 else "财报临近控制仓位",
                        }
                    )
            if rows:
                sources.append("fundamental_snapshots")
        finally:
            db.close()
    except Exception:
        pass
    earnings_upcoming.sort(key=lambda x: x["days"])

    # Upcoming holiday closures (next 7 days)
    today_bjt_d = bjt_today(now_utc)
    market_holidays: List[Dict[str, Any]] = []
    for mkt in enabled_markets:
        if mkt == "CRYPTO":
            continue
        market_holidays.extend(upcoming_closures(mkt, today_bjt_d, days=7))
    if market_holidays:
        sources.append("market_calendar")

    return {
        "macro_blackout_banner": blackout_banner,
        "macro_events": macro_events,
        "macro_note_zh": macro_note,
        "earnings_upcoming": earnings_upcoming,
        "market_holidays": market_holidays,
        "onchain_and_policy_note": "说明：政策快讯与链上重大事件日历（代币解锁/协议升级/大额流向）尚未接入独立权威源，将在后续阶段接入，此处不虚构条目。",
        "provenance": _make_provenance(
            source=", ".join(dict.fromkeys(sources)) if sources else "本地日历",
            as_of=now_bjt,
            basis="汇总高影响宏观日程、已入库财报倒计时及交易所未来 7 日休市安排",
            risks="临近重磅宏观发布或财报窗口易出现大幅跳空与滑点放大",
            invalidation="事件落地公布并经过 15 分钟高波动黑窗后解除事件风险约束",
        ),
    }


def _collect_strategy_status(now_utc: datetime) -> Dict[str, Any]:
    now_bjt = _fmt_bjt(now_utc)
    sources: List[str] = []

    shadow_info = {
        "total_sessions": 0,
        "running_count": 0,
        "killed_count": 0,
        "graduation_ready_count": 0,
        "top_survivors": [],
        "obituaries": [],
    }
    try:
        from trading.shadow_engine import list_shadow_sessions

        res = list_shadow_sessions(include_archived=True) or {}
        sessions = list(res.get("sessions") or [])
        survivors = [
            {
                "name": s.get("name"),
                "symbol": s.get("symbol"),
                "strategy_id": s.get("strategy_id"),
                "return_pct": (s.get("stats") or {}).get("total_return_pct"),
                "return_drift_pct": (s.get("stats") or {}).get("return_drift_pct"),
                "max_drawdown_pct": s.get("max_drawdown_pct"),
                "graduation_ready": (s.get("stats") or {}).get("graduation_ready"),
            }
            for s in sessions
            if s.get("status") in ("RUNNING", "GRADUATED") and not s.get("is_archived")
        ]
        survivors.sort(key=lambda x: float(x.get("return_pct") or 0.0), reverse=True)
        obituaries = [
            {
                "name": s.get("name"),
                "symbol": s.get("symbol"),
                "strategy_id": s.get("strategy_id"),
                "max_drawdown_pct": s.get("max_drawdown_pct"),
                "cause": (s.get("obituary") or {}).get("cause_of_death") or s.get("last_note"),
            }
            for s in sessions
            if s.get("status") == "KILLED_BY_MORTALITY"
        ][:3]
        shadow_info = {
            "total_sessions": int(res.get("count") or 0),
            "running_count": int(res.get("running_count") or 0),
            "killed_count": int(res.get("killed_count") or 0),
            "graduation_ready_count": int(res.get("graduation_ready_count") or 0),
            "top_survivors": survivors[:3],
            "obituaries": obituaries,
        }
        sources.append("shadow_engine")
    except Exception:
        pass

    bots_info = {"total": 0, "running": 0, "paused": 0, "halted": 0}
    risk_policy_info = {"mode": "READ_ONLY_PAPER", "kill_switch_active": False}
    try:
        from models.bot import TradingBot
        from models.trading import RiskPolicy

        db = SessionLocal()
        try:
            bots = [b for b in db.query(TradingBot).all() if not bool(getattr(b, "is_archived", False))]
            bots_info = {
                "total": len(bots),
                "running": sum(1 for b in bots if b.status == "RUNNING"),
                "paused": sum(1 for b in bots if b.status == "PAUSED"),
                "halted": sum(1 for b in bots if b.status == "HALTED_BY_RISK"),
            }
            rp = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
            if rp is not None:
                risk_policy_info = {
                    "mode": rp.execution_mode,
                    "kill_switch_active": bool(rp.kill_switch_active),
                }
            sources.append("trading_bots/risk_policy")
        finally:
            db.close()
    except Exception:
        pass

    ledger_info: Dict[str, Any] = {
        "total_records": 0,
        "formal_signals_count": 0,
        "research_candidates_count": 0,
        "avg_expectation_drift_pct": None,
        "long_win_rate_pct": None,
        "brier_score": None,
    }
    try:
        from services.signal_ledger import get_signal_calibration_report, get_signal_ledger_summary

        s30 = get_signal_ledger_summary(days=30, limit=20) or {}
        cal = get_signal_calibration_report(days=180) or {}
        ledger_info = {
            "total_records": int(s30.get("total_records") or 0),
            "formal_signals_count": int(s30.get("formal_signals_count") or 0),
            "research_candidates_count": int(s30.get("research_candidates_count") or 0),
            "avg_expectation_drift_pct": s30.get("avg_expectation_drift_pct"),
            "long_win_rate_pct": (s30.get("long_stats") or {}).get("win_rate_pct"),
            "defense_effectiveness_pct": (s30.get("defense_stats") or {}).get("effectiveness_pct"),
            "brier_score": cal.get("brier_score"),
            "calibration_active": bool(cal.get("calibration_active")),
        }
        sources.append("signal_ledger")
    except Exception:
        pass

    # 6-Part Credible Strategy Governance Snapshot (v4.1)
    governance_info: Dict[str, Any] = {
        "verified_strategies": [],
        "recent_experiments": [],
        "formal_signals": [],
        "research_candidates_active": 0,
        "drift_warnings": [],
        "continue_research": [],
        "retire_recommended": [],
        "total_trials_searched": 0,
    }
    try:
        from services.realtime_monitor import list_signal_events
        from strategy_lab.registry import build_strategy_leaderboard_and_triage, list_experiment_trials

        triage_res = build_strategy_leaderboard_and_triage()
        exps_res = list_experiment_trials(limit=5)
        formal_evs = list_signal_events(signal_tier="FORMAL", limit=5)

        verified_rows = [
            {
                "version_tag": v["version_tag"],
                "strategy_name": v["strategy_name"],
                "lifecycle_state": v["lifecycle_state"],
                "symbol": (v.get("validation_summary") or {}).get("symbol") or v.get("target_symbol"),
                "oos_sharpe": (v.get("validation_summary") or {}).get("oos_sharpe"),
                "oos_return_pct": (v.get("validation_summary") or {}).get("oos_return_pct"),
                "dsr_pct": (v.get("validation_summary") or {}).get("dsr_pct"),
                "pbo": (v.get("validation_summary") or {}).get("pbo"),
            }
            for v in (triage_res.get("triage") or {}).get("verified_active") or []
        ][:5]
        cont_rows = [
            {
                "version_tag": v["version_tag"],
                "strategy_name": v["strategy_name"],
                "reason_zh": v.get("triage_reason_zh"),
            }
            for v in (triage_res.get("triage") or {}).get("continue_research") or []
        ][:4]
        retire_rows = [
            {
                "version_tag": v["version_tag"],
                "strategy_name": v["strategy_name"],
                "reason_zh": v.get("triage_reason_zh"),
            }
            for v in (triage_res.get("triage") or {}).get("retire_recommended") or []
        ][:4]
        formal_sig_rows = [
            {
                "symbol": ev["symbol"],
                "market": ev["market"],
                "direction": ev["direction"],
                "strategy_version_tag": ev.get("strategy_version_tag") or ev["strategy_name"],
                "trigger_price": ev.get("trigger_price"),
                "trigger_basis": ev.get("trigger_basis"),
            }
            for ev in (formal_evs.get("items") or [])
            if ev.get("state") in ("CONFIRMED", "NOTIFIED", "ESCALATED")
        ][:5]

        rd_summary: Dict[str, Any] = {
            "total_sessions": 0,
            "total_hypotheses": 0,
            "promoted_shadow_candidates": 0,
            "eliminated_or_rejected": 0,
            "latest_hypotheses": [],
        }
        try:
            from strategy_lab.rd_loop import get_rd_agent_overview

            rd_ov = get_rd_agent_overview(limit_sessions=3, limit_hypotheses=4)
            rc = rd_ov.get("counts") or {}
            rd_summary = {
                "total_sessions": int(rc.get("total_sessions") or 0),
                "total_hypotheses": int(rc.get("total_hypotheses") or 0),
                "promoted_shadow_candidates": int(rc.get("promoted_shadow_candidates") or 0),
                "eliminated_or_rejected": int(rc.get("eliminated_or_rejected") or 0),
                "latest_hypotheses": [
                    {
                        "title_zh": h["title_zh"],
                        "verdict": h["verdict"],
                        "dev_wfo_sharpe": h.get("dev_wfo_sharpe"),
                        "holdout_oos_sharpe": h.get("holdout_oos_sharpe"),
                    }
                    for h in (rd_ov.get("hypotheses") or [])[:3]
                ],
            }
        except Exception:
            pass

        governance_info = {
            "verified_strategies": verified_rows,
            "recent_experiments": (exps_res.get("items") or [])[:4],
            "rd_agent_summary": rd_summary,
            "formal_signals": formal_sig_rows,
            "research_candidates_active": int((formal_evs.get("active_counts") or {}).get("RESEARCH_CANDIDATE") or 0),
            "drift_warnings": (triage_res.get("recent_drift_events") or [])[:4],
            "continue_research": cont_rows,
            "retire_recommended": retire_rows,
            "total_trials_searched": int((triage_res.get("counts") or {}).get("total_trials_searched") or 0),
        }
        sources.append("strategy_lab_12stage")
    except Exception:
        pass

    # Unified V5.3 Authoritative Formal Signal Ledger & Virtual Accounts (Manual Ch. 11 & 12)
    v5_deployments_info: Dict[str, Any] = {
        "running_count": 0,
        "guardian_alert_count": 0,
        "formal_active_count": 0,
        "research_active_count": 0,
        "formal_signals": [],
        "virtual_accounts": [],
    }
    try:
        from engine.deployments.deployment_runner import list_deployments, list_formal_signals_ledger

        deps_res = list_deployments(include_archived=False)
        sigs_res = list_formal_signals_ledger(
            classification="FORMAL",
            opportunity_status="ACTIVE_OR_NEW",
            limit=10,
        )
        res_obs = list_formal_signals_ledger(
            classification="RESEARCH_OBSERVE",
            opportunity_status="ACTIVE_OR_NEW",
            limit=5,
        )
        v5_deployments_info = {
            "running_count": int(deps_res.get("running_count") or 0),
            "guardian_alert_count": int(deps_res.get("guardian_alert_count") or 0),
            "formal_active_count": int(sigs_res.get("formal_active_count") or 0),
            "research_active_count": int(res_obs.get("research_active_count") or 0),
            "formal_signals": [
                {
                    "signal_uid": s["signal_uid"],
                    "symbol": s["symbol"],
                    "market": s["market"],
                    "action": s["action"],
                    "target_weight_pct": s["target_weight_pct"],
                    "strategy_name_zh": s["strategy_name_zh"],
                    "version_tag": s["version_tag"],
                    "bar_date": s["bar_date"],
                    "valid_until_date": s["valid_until_date"],
                    "reference_price": s["reference_price"],
                    "reason_zh": s["reason_zh"],
                }
                for s in (sigs_res.get("items") or [])[:6]
            ],
            "virtual_accounts": [
                {
                    "id": d["id"],
                    "name_zh": d["name_zh"],
                    "version_tag": d["version_tag"],
                    "mode": d["mode"],
                    "current_equity": d["current_equity"],
                    "total_return_pct": d["total_return_pct"],
                    "max_drawdown_pct": d["max_drawdown_pct"],
                    "guardian_state": d["guardian_state"],
                    "last_watermark_date": d["last_watermark_date"],
                }
                for d in (deps_res.get("items") or [])[:6]
            ],
        }
        sources.append("v5_formal_signal_ledger")
    except Exception:
        pass

    # S3-C1: unified deployment virtual ledger summary (single simulated book).
    try:
        from services.deployment_ledger import get_fleet_ledger

        fleet = get_fleet_ledger()
        if fleet.get("available"):
            usd_view = (fleet.get("views") or {}).get("USD") or {}
            cny_view = (fleet.get("views") or {}).get("CNY") or {}
            v5_deployments_info["ledger_source"] = fleet.get("source")
            v5_deployments_info["fleet"] = {
                "deployments_count": int(fleet.get("deployments_count") or 0),
                "position_rows_count": int(fleet.get("position_rows_count") or 0),
                "non_zero_positions_count": int(fleet.get("non_zero_positions_count") or 0),
                "distinct_symbols_count": int(fleet.get("distinct_symbols_count") or 0),
                "filled_orders_count": int((fleet.get("orders") or {}).get("filled_total") or 0),
                "total_equity_usd": usd_view.get("equity"),
                "total_equity_cny": cny_view.get("equity"),
                "cash_usd": usd_view.get("cash"),
                "holdings_value_usd": usd_view.get("holdings_value"),
                "realized_pnl": (fleet.get("orders") or {}).get("realized_pnl"),
                "realized_pnl_base_currency": "CNY",
                "realized_pnl_native": ((fleet.get("orders") or {}).get("native") or {}).get("realized_pnl"),
            }
            v5_deployments_info["legacy_simulated_account"] = fleet.get("legacy_simulated_account")
            sources.append("deployment_virtual_ledger")
    except Exception:
        pass

    return {
        "shadow": shadow_info,
        "bots": bots_info,
        "risk_policy": risk_policy_info,
        "signal_ledger_30d": ledger_info,
        "governance": governance_info,
        "v5_unified_ledger": v5_deployments_info,
        "provenance": _make_provenance(
            source=", ".join(sources) if sources else "本地策略库",
            as_of=now_bjt,
            basis="汇总唯一权威正式策略信号账本（仅限盲测 PASS 版本与闭合行情水位）、独立多标的虚拟账户净值、策略健康守护与观察提醒分流",
            risks="三维评分、形态扫描与未达 PASS 的研究候选均归为观察参考，绝不混入正式策略信号统计，亦不直接触发真实资金委托",
            invalidation="任一部署前向回撤触及红线或数据延迟超期时，守护器自动阻断新增开仓信号并标记待复核",
        ),
    }


def build_plain_intelligence_digest(report: Dict[str, Any]) -> Dict[str, Any]:
    """Build the 6-part plain-Chinese 3-minute Market Intelligence Digest (`v4.6.0` · I17).

    Written strictly in everyday human language with clear separation between
    observation reminders and verified strategy signals, plus honest data coverage notes.
    """
    conc = report.get("three_minute_conclusion") or {}
    sec = report.get("sectors") or {}
    opp = report.get("opportunities_and_risks") or {}
    cal = report.get("event_calendar") or {}
    strat = report.get("strategy_status") or {}
    counts = report.get("counts") or {}
    failed = report.get("failed_signals") or []
    gov = strat.get("governance") or {}
    v5_led = strat.get("v5_unified_ledger") or {}

    # 1. Three-minute takeaway
    takeaway = str(conc.get("headline") or "今日市场行情已汇总，请重点核对风险提醒与自选波动。")

    # 2. Sector & theme rotation highlights
    sec_lines: List[str] = []
    for grp in (sec.get("groups") or []):
        if grp.get("available"):
            lead = "、".join(f"{x['name']}({x['change_percent']:+.2f}%)" for x in (grp.get("leaders") or [])[:2] if x.get("change_percent") is not None)
            lag = "、".join(f"{x['name']}({x['change_percent']:+.2f}%)" for x in (grp.get("laggards") or [])[:2] if x.get("change_percent") is not None)
            sec_lines.append(f"{grp['label_zh']}：走强 {lead or '暂无'}；偏弱 {lag or '暂无'}")
    if not sec_lines:
        sec_lines.append("今日暂无可用行业板块涨跌样本（可能休市或数据源暂不可用）。")

    # 3. Watchlist highlights & anomaly observations
    wl_highlights: List[str] = []
    for item in (opp.get("l3_highlights") or [])[:4]:
        wl_highlights.append(
            f"{item['symbol']}（{item.get('change_pct', 0):+.2f}%）：{item.get('rationale') or '纳入日常观察'}"
        )
    if not wl_highlights:
        wl_highlights.append("自选池今日整体波动平稳，暂无特别突出的放量或异常波动。")

    # 4. Observation reminders vs verified formal signals (Manual Ch. 11 & 12)
    formal_cnt = len(gov.get("formal_signals") or []) + int(v5_led.get("formal_active_count") or 0)
    obs_cnt = (
        int(counts.get("l3") or 0)
        + int(gov.get("research_candidates_active") or 0)
        + int(v5_led.get("research_active_count") or 0)
    )
    v5_items: List[str] = []
    for fs in (v5_led.get("formal_signals") or [])[:4]:
        v5_items.append(
            f"[正式信号] {fs['symbol']} · {fs['action']}（目标仓位 {fs['target_weight_pct']}%，来自 {fs['strategy_name_zh']} {fs['version_tag']}，有效期至 {fs['valid_until_date']}）"
        )
    verified_vs_obs = (
        f"已通过盲测验真的正式策略信号：{formal_cnt} 条"
        + ("（当前暂无合格正式机会，宁缺毋滥）" if formal_cnt == 0 else "")
        + f"；仅供参考的市场与研究观察：{obs_cnt} 条（两者严格分账，观察提醒不是买卖指令）。"
    )
    fleet_meta = v5_led.get("fleet") or {}
    if fleet_meta:
        verified_vs_obs += (
            f" 当前模拟账本：部署虚拟盘统一账本（{fleet_meta.get('deployments_count', 0)} 个部署 / "
            f"{fleet_meta.get('position_rows_count', 0)} 条持仓记录 / "
            f"{fleet_meta.get('filled_orders_count', 0)} 笔 FILLED 成交；"
            f"总净值 ${float(fleet_meta.get('total_equity_usd') or 0.0):,.2f}）；"
            "legacy SimulatedAccount 仅历史只读。"
        )
    obs_section_items = [verified_vs_obs] + v5_items

    # 5. Risks & upcoming events
    risk_items: List[str] = []
    if cal.get("macro_blackout_banner"):
        risk_items.append(str(cal["macro_blackout_banner"]))
    for h in (opp.get("holding_risks") or [])[:3]:
        risk_items.append(f"持仓留意 {h['symbol']}：{h.get('summary_zh') or '注意仓位与回撤控制'}")
    for s in (opp.get("l1_exits") or [])[:3]:
        risk_items.append(f"风险提醒 {s['symbol']}：{s.get('rationale') or '触发止损或风险阈值'}")
    for ev in (cal.get("earnings_upcoming") or [])[:3]:
        risk_items.append(f"即将发财报：{ev['symbol']}（距发布约 {ev['days']} 天）")
    if not risk_items:
        risk_items.append("近期未检测到紧急持仓止损或重磅宏观避险窗口。")

    # 6. Honest data & system coverage status
    evaluated_cnt = int(counts.get("evaluated") or 0)
    failed_cnt = len(failed)
    data_status = (
        f"本次共核验 {evaluated_cnt} 只标的"
        + (f"（其中 {failed_cnt} 只暂缺完整行情，已跳过不强行给分）" if failed_cnt else "，数据覆盖完整")
        + "；未接入的付费实时暗池、逐笔大单与分析师目标价均保持诚实空缺，绝不编造。"
    )

    return {
        "version": "4.6",
        "plain_sections": [
            {"id": "takeaway", "title_zh": "1. 今日三分钟结论", "summary_zh": takeaway, "items": list((conc.get("bullets") or [])[:3])},
            {"id": "rotation", "title_zh": "2. 行业与热门主线强弱", "summary_zh": sec_lines[0], "items": sec_lines},
            {"id": "watchlist_events", "title_zh": "3. 自选重点动态与观察异动", "summary_zh": wl_highlights[0], "items": wl_highlights},
            {"id": "obs_vs_verified", "title_zh": "4. 观察提醒 vs 已验真策略信号", "summary_zh": verified_vs_obs, "items": obs_section_items},
            {"id": "risks_events", "title_zh": "5. 风险提醒与近期大事", "summary_zh": risk_items[0], "items": risk_items},
            {"id": "data_honesty", "title_zh": "6. 数据来源与覆盖情况", "summary_zh": data_status, "items": [data_status]},
        ],
    }


def _render_markdown(report: Dict[str, Any]) -> str:
    date_bjt = report["date_bjt"]
    gen_bjt = report["generated_at_bjt"]
    conc = report["three_minute_conclusion"]
    lines: List[str] = [
        f"# QuantPilot AI · 每日投研与量化晨报 ({date_bjt})",
        f"> 生成时间：{gen_bjt} · 日历模式：`{report['calendar_mode']}`",
        "",
        "## 1. 三分钟核心投资结论",
        f"**{conc['headline']}**",
    ]
    for b in conc["bullets"]:
        lines.append(f"- {b}")
    plain_digest = report.get("intelligence_brief_v46")
    if isinstance(plain_digest, dict) and plain_digest.get("plain_sections"):
        lines.append("")
        lines.append("### 正常人三分钟速读清单")
        for ps_sec in plain_digest["plain_sections"]:
            lines.append(f"- **{ps_sec['title_zh']}**：{ps_sec['summary_zh']}")
    p1 = conc["provenance"]
    lines.append(f"- *溯源*：来源 `{p1['source']}` | 时间 `{p1['as_of']}` | 依据：{p1['basis']} | 风险：{p1['risks']} | 失效条件：{p1['invalidation']}")

    lines.extend(["", "## 2. 多市场表现与市场环境"])
    for m in report["markets"]:
        status_tag = "7×24" if m["market"] == "CRYPTO" else (f"交易日 {m['last_session']}" if m["fresh"] else "休市")
        lines.append(f"### {m['label_zh']}（{status_tag}）")
        if not m["fresh"]:
            lines.append(f"- {m['status_zh']}；下一交易日：`{m['next_session'] or '待定'}`。")
        else:
            for q in m["quotes"]:
                if q["available"]:
                    stale = " [报价滞后]" if q["is_stale_quote"] else ""
                    lines.append(
                        f"- **{q['name']} ({q['symbol']})**: {_fmt_price(q['price'], q['currency'], q['is_index'])} "
                        f"({_fmt_pct(q['change_percent'])}) · `{q['source']}/{q['quality_status']}`{stale}"
                    )
                else:
                    lines.append(f"- **{q['name']} ({q['symbol']})**: 行情不可用（本次未取得有效报价，请勿据此判断市场）")
            lines.append(f"- 环境判断：{m['environment_zh']}")
        pm = m["provenance"]
        lines.append(f"- *溯源*：来源 `{pm['source']}` | 时间 `{pm['as_of']}` | 依据：{pm['basis']} | 风险：{pm['risks']} | 失效条件：{pm['invalidation']}")

    lines.extend(["", "## 3. 全球宏观、利率、流动性与重大事件"])
    macro = report["macro"]
    for item in macro["metrics"]:
        lines.append(f"- **{item['label']}**: {item['value']}")
    for n in macro["headlines"][:5]:
        lines.append(f"- [{n.get('sentiment_label_zh') or '中性'}] {n['title']} (`{n.get('source')}` · {n.get('published_at_bjt')})")
    pmac = macro["provenance"]
    lines.append(f"- *溯源*：来源 `{pmac['source']}` | 时间 `{pmac['as_of']}` | 依据：{pmac['basis']} | 风险：{pmac['risks']} | 失效条件：{pmac['invalidation']}")

    lines.extend(["", "## 4. 热门行业、重点板块与资金流向代理"])
    sec = report["sectors"]
    lines.append(f"- {sec['proxy_note']}")
    for grp in sec["groups"]:
        if not grp["available"]:
            lines.append(f"- **{grp['label_zh']}**: {grp['note']}")
        else:
            lead = "、".join(f"{x['name']}({x['symbol']} {_fmt_pct(x['change_percent'])})" for x in grp["leaders"])
            lag = "、".join(f"{x['name']}({x['symbol']} {_fmt_pct(x['change_percent'])})" for x in grp["laggards"])
            lines.append(f"- **{grp['label_zh']}** · 领涨：{lead} | 领跌：{lag}")
    ps = sec["provenance"]
    lines.append(f"- *溯源*：来源 `{ps['source']}` | 时间 `{ps['as_of']}` | 依据：{ps['basis']} | 风险：{ps['risks']} | 失效条件：{ps['invalidation']}")

    lines.extend(["", "## 5. 核心自选池与候选投资池变化"])
    wl = report["watchlist_changes"]
    lines.append(f"- {wl['summary_zh']}")
    if wl["has_baseline"]:
        lines.append(f"- 新晋 L2：{'、'.join(wl['newly_l2']) or '无'} | 新触发 L1：{'、'.join(wl['newly_l1']) or '无'} | 退出 L2：{'、'.join(wl['exited_l2']) or '无'}")
    pw = wl["provenance"]
    lines.append(f"- *溯源*：来源 `{pw['source']}` | 时间 `{pw['as_of']}` | 依据：{pw['basis']} | 风险：{pw['risks']} | 失效条件：{pw['invalidation']}")

    picks = report["focus_picks"]
    lines.extend(["", f"## 6. 值得重点研究的投资标的 ({len(picks)} / {MAX_FOCUS_PICKS} · 宁缺毋滥)"])
    if not picks:
        lines.append(f"- {report['focus_picks_empty_reason_zh']}")
    else:
        for p in picks:
            plan = p["trade_plan"]
            ccy = p["currency"]
            lines.append(
                f"- **{p['symbol']} ({p['market_label_zh']})**: {_fmt_price(p['price'], ccy)} ({_fmt_pct(p['change_pct'])}) | "
                f"价值 `{p['investment_score']}` 时机 `{p['timing_score']}` 风险 `{p['risk_score']}` | "
                f"参考入场 {_fmt_price(plan['entry_price'], ccy)} · 止损 {_fmt_price(plan['stop_loss'], ccy)} · "
                f"目标1 {_fmt_price(plan['target_1'], ccy)} (1:{plan['risk_reward_ratio']})"
            )
            pp = p["provenance"]
            lines.append(f"  - *溯源*：来源 `{pp['source']}` | 时间 `{pp['as_of']}` | 依据：{pp['basis']} | 风险：{pp['risks']} | 失效条件：{pp['invalidation']}")
            roles = p.get("research_roles") or {}
            if roles.get("summary_zh"):
                lines.append(f"  - *六维角色*：{roles['summary_zh']}")

    opp = report["opportunities_and_risks"]
    lines.extend(["", "## 7. 交易机会、风险退出与已有持仓风险"])
    lines.append(f"- **持仓风险**：{opp['holdings_note_zh']}")
    for h in opp["holding_risks"]:
        lines.append(f"  - **{h['symbol']}** (持仓 {h['quantity']}, 浮亏 {_fmt_pct(h['unrealized_pnl_pct'])}): {h['summary_zh']}")
    lines.append(f"- **L1 风险退出 ({len(opp['l1_exits'])})**：{opp['l1_empty_note_zh'] if not opp['l1_exits'] else ''}")
    for s in opp["l1_exits"]:
        lines.append(
            f"  - **{s['symbol']}**: {_fmt_price(s['price'], s['currency'])} ({_fmt_pct(s['change_pct'])}) · 风险评分 `{s['risk_score']}` · {s['rationale']}"
        )
        pl1 = s["provenance"]
        lines.append(f"    - *溯源*：来源 `{pl1['source']}` | 时间 `{pl1['as_of']}` | 依据：{pl1['basis']} | 风险：{pl1['risks']} | 失效条件：{pl1['invalidation']}")
    if opp["l3_highlights"]:
        lines.append(f"- **L3 观察池动态（前 {min(len(opp['l3_highlights']), 6)} 条）**：")
        for s in opp["l3_highlights"][:6]:
            lines.append(
                f"  - **{s['symbol']}**: {_fmt_price(s['price'], s['currency'])} ({_fmt_pct(s['change_pct'])}) | 综合 `{s['composite_score']}` · {s['rationale']}"
            )

    cal = report["event_calendar"]
    lines.extend(["", "## 8. 关键财报、经济数据与休市日历"])
    if cal["macro_blackout_banner"]:
        lines.append(f"- **警告**：{cal['macro_blackout_banner']}")
    if cal["macro_events"]:
        for ev in cal["macro_events"][:6]:
            fc = f"（预期 {ev['forecast']} / 前值 {ev['previous'] or '—'}）" if ev.get("forecast") else ""
            lines.append(f"- 宏观：{ev['time_bjt']} · **{ev['title_zh']}**{fc}")
    else:
        lines.append(f"- 宏观：{cal['macro_note_zh']}")
    if cal["earnings_upcoming"]:
        for ev in cal["earnings_upcoming"][:6]:
            lines.append(f"- 财报：**{ev['symbol']}** 距发布 {ev['days']} 天（{ev['action']}）")
    else:
        lines.append("- 财报：监控池内近 14 日暂无已披露财报。")
    if cal["market_holidays"]:
        lines.append("- 未来 7 日休市：" + "、".join(f"{h['label_zh']} {h['date']}" for h in cal["market_holidays"]))
    lines.append(f"- {cal['onchain_and_policy_note']}")

    strat = report["strategy_status"]
    sh, bots, rp, sl = strat["shadow"], strat["bots"], strat["risk_policy"], strat["signal_ledger_30d"]
    gov = strat.get("governance") or {}
    drift_txt = (
        f"{sl['avg_expectation_drift_pct']:+.2f}%"
        if sl.get("avg_expectation_drift_pct") is not None
        else "暂无已结算正式信号对比样本"
    )
    lines.extend(
        [
            "",
            "## 9. 量化策略有效性追踪、研究成果与淘汰治理",
            f"- **风控总闸与执行态**：模式 `{rp['mode']}` · 全局熔断：{'已激活' if rp['kill_switch_active'] else '未触发'} · 影子盘运行 {sh['running_count']} / 淘汰墓碑 {sh['killed_count']} · Bot 运行 {bots['running']}/{bots['total']}",
            f"- **已验证策略表现**：当前通过 10+ 阶验真活跃版本 {len(gov.get('verified_strategies') or [])} 个"
            + (
                "（"
                + "；".join(
                    f"{v['version_tag']}[{v['lifecycle_state']}] OOS Sharpe {v.get('oos_sharpe')}, DSR {v.get('dsr_pct')}%"
                    for v in (gov.get("verified_strategies") or [])[:3]
                )
                + "）"
                if gov.get("verified_strategies")
                else "（暂无通过全量样本外准入的策略版本，当前全部按研究候选隔离管理）"
            ),
            f"- **最新研究试验归档**：累计记录参数/回测探索 N={gov.get('total_trials_searched', 0)} 次"
            + (
                "；最近试验："
                + "、".join(
                    f"{ex['strategy_id']}({ex['symbol']}·{ex['experiment_type']}->{ex['status']})"
                    for ex in (gov.get("recent_experiments") or [])[:3]
                )
                if gov.get("recent_experiments")
                else ""
            )
            + (
                f"；RD-Agent 自动研发累计假设 {(gov.get('rd_agent_summary') or {}).get('total_hypotheses', 0)} 项"
                f"（影子候选 {(gov.get('rd_agent_summary') or {}).get('promoted_shadow_candidates', 0)} / 淘汰 {(gov.get('rd_agent_summary') or {}).get('eliminated_or_rejected', 0)}）"
                if (gov.get("rd_agent_summary") or {}).get("total_hypotheses", 0) > 0
                else ""
            ),
            f"- **正式信号 vs 研究候选**：活跃正式可执行策略信号 {len(gov.get('formal_signals') or [])} 条 · 隔离研究候选观察信号 {gov.get('research_candidates_active', 0)} 条",
            f"- **实际收益与历史预期偏差**：近 30 日结算信号均值偏差 {drift_txt} · 做多胜率 {str(sl['long_win_rate_pct']) + '%' if sl.get('long_win_rate_pct') is not None else '样本不足'} · Brier 分 {sl.get('brier_score') if sl.get('brier_score') is not None else '样本不足'}",
            f"- **策略失效与漂移预警**：{'；'.join(d['detail_zh'] for d in (gov.get('drift_warnings') or [])[:2]) if gov.get('drift_warnings') else '暂无样本外漂移越界停机事件'}",
            f"- **继续研究 vs 建议淘汰**：继续研究 {len(gov.get('continue_research') or [])} 个（{', '.join(v['version_tag'] for v in (gov.get('continue_research') or [])[:3]) or '无'}） | 建议淘汰/已停用 {len(gov.get('retire_recommended') or [])} 个（{', '.join(v['version_tag'] for v in (gov.get('retire_recommended') or [])[:3]) or '无'}）",
        ]
    )

    lines.extend(["", "## 10. 今日关注事项与交易计划"])
    for idx, act in enumerate(report["action_plan"], start=1):
        lines.append(f"{idx}. {act}")

    lines.extend(
        [
            "",
            "---",
            f"*{report['data_note']}*",
        ]
    )
    return "\n".join(lines)


def generate_daily_report(
    *,
    universe: Optional[Sequence[str]] = None,
    markets: Optional[Sequence[str]] = None,
    now_utc: Optional[datetime] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """Generate the full multi-market daily research report and optionally persist it."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    date_bjt = bjt_today(now).isoformat()
    gen_bjt = _fmt_bjt(now)
    enabled_markets = _parse_markets(markets)

    # 1. US overview (kept for backward compatibility in API/tests; reused by US market section)
    try:
        us_overview = gateway.get_market_overview() or {}
    except Exception as exc:
        logger.warning("get_market_overview failed during daily report: %s", type(exc).__name__)
        us_overview = {"indices": {}, "market_regime": None, "vix_level": None, "vix_available": False}

    # 2. Per-market sections respecting trading calendars
    market_sections: List[Dict[str, Any]] = []
    markets_by_code: Dict[str, Dict[str, Any]] = {}
    cal_modes = set()
    for mkt in enabled_markets:
        ms = _collect_market_section(mkt, now, us_overview_cache=us_overview if mkt == "US" else None)
        market_sections.append(ms)
        markets_by_code[mkt] = ms
        if ms.get("calendar_mode") and ms["calendar_mode"] != "24x7":
            cal_modes.add(ms["calendar_mode"])
    calendar_mode = CALENDAR_MODE_FALLBACK if CALENDAR_MODE_FALLBACK in cal_modes else "exchange_calendars"

    # 3. Account equity for TradePlan sizing (S3-C1: deployment fleet first; legacy read-only fallback)
    equity: Optional[float] = None
    try:
        from services.deployment_ledger import get_fleet_ledger

        fleet_ledger = get_fleet_ledger()
        if fleet_ledger.get("available"):
            usd_equity = float(((fleet_ledger.get("views") or {}).get("USD") or {}).get("equity") or 0.0)
            equity = usd_equity if usd_equity > 0 else None
    except Exception:
        equity = None
    if equity is None:
        try:
            from models.trade import PortfolioHolding, SimulatedAccount

            db = SessionLocal()
            try:
                acct = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
                if acct is not None:
                    eq = float(acct.cash or 0.0)
                    for h in db.query(PortfolioHolding).all():
                        eq += float(h.quantity or 0.0) * float(h.current_price or h.avg_cost or 0.0)
                    equity = eq if eq > 0 else None
            finally:
                db.close()
        except Exception:
            equity = None

    # 4. Evaluate universe
    target_universe = _build_universe(universe, enabled_markets)
    l1_signals: List[Dict[str, Any]] = []
    l2_signals: List[Dict[str, Any]] = []
    l3_signals: List[Dict[str, Any]] = []
    failed: List[Dict[str, str]] = []
    methods_seen = set()
    partial_fundamentals: List[str] = []
    evaluated_items: Dict[str, Dict[str, Any]] = {}
    symbol_levels: Dict[str, str] = {}

    for sym in target_universe:
        try:
            try:
                ident = resolve_symbol_identity(sym)
                canon = ident["canonical"]
                mkt_code = market_for_symbol_market(ident["market"])
                ccy = ident["currency"]
            except InvalidSymbolError:
                canon, mkt_code, ccy = sym.upper(), "US", "USD"

            scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            dq = scores.get("data_quality") or {}
            if dq.get("score_status") == "UNAVAILABLE":
                failed.append({"symbol": canon, "reason": "行情不可用"})
                continue

            price = _safe_float(scores.get("price"))
            chg = _safe_float(scores.get("change_percent"))
            if price is None or price <= 0:
                failed.append({"symbol": canon, "reason": "报价缺失"})
                continue

            inv_prov = (scores.get("provenance") or {}).get("investment") or {}
            method = inv_prov.get("method") or "measured_v2"
            methods_seen.add(method)
            has_partial = bool(inv_prov.get("unavailable_inputs"))
            if has_partial:
                partial_fundamentals.append(canon)

            decision = DecisionMatrixEngine.evaluate(canon, scores)
            level = decision.get("level") or "L3"
            quote_src = dq.get("quote_source") or "gateway"
            quote_qual = dq.get("quote_quality") or "UNKNOWN"
            as_of_bjt = _parse_iso_to_bjt(scores.get("price_as_of"))
            mkt_fresh = bool((markets_by_code.get(mkt_code) or {}).get("fresh", True))
            risk_parts = []
            if not mkt_fresh:
                risk_parts.append(f"{MARKET_LABEL_ZH.get(mkt_code, mkt_code)}当前非交易日，数据为前收盘口径")
            if has_partial:
                risk_parts.append("部分财报子项缺失已按中性降级")
            if quote_qual in ("DELAYED", "EOD", "STALE"):
                risk_parts.append(f"行情质量为 {quote_qual}")
            if not risk_parts:
                risk_parts.append("个股波动与突发事件可能打破当前量化评分")

            # 与研报/交易机会共用同一套六维角色：日报不再自己造一套结论。
            research_view = derive_research_roles(
                score_res=scores,
                indicators={
                    **(scores.get("indicators_summary") or {}),
                    "close": price,
                },
                digestion=scores.get("valuation_digestion") or {},
                fundamentals=scores.get("fundamentals_summary") or {},
            )

            trade_plan = None
            invalidation = (
                f"风险评分回落至 L1 警戒线下方且趋势修复时解除预警"
                if level == "L1"
                else f"综合评分跌破决策阈值或日线收盘跌破参考止损位时失效"
            )
            if level == "L2":
                trade_plan = TradePlanGenerator.generate_plan(
                    canon,
                    price,
                    scores,
                    portfolio_equity=equity,
                    price_as_of=scores.get("price_as_of"),
                    price_source=quote_src,
                    price_quality=quote_qual,
                )
                if trade_plan and trade_plan.get("invalidation_condition"):
                    invalidation = trade_plan["invalidation_condition"]

            item = {
                "symbol": canon,
                "market": mkt_code,
                "market_label_zh": MARKET_LABEL_ZH.get(mkt_code, mkt_code),
                "market_fresh": mkt_fresh,
                "currency": scores.get("currency") or ccy,
                "price": round(price, 4),
                "change_pct": round(chg, 2) if chg is not None else 0.0,
                "change_pct_raw": round(chg, 2) if chg is not None else None,
                "investment_score": scores["investment_score"],
                "timing_score": scores["timing_score"],
                "risk_score": scores["risk_score"],
                "composite_score": scores["composite_score"],
                "level": level,
                "title": decision["title"],
                "rationale": decision["rationale"],
                "action": decision["action_required"],
                "quote_source": quote_src,
                "quote_quality": quote_qual,
                "price_as_of": scores.get("price_as_of"),
                "price_as_of_bjt": as_of_bjt,
                "trade_plan": trade_plan,
                "research_roles": {
                    "summary_zh": research_view["summary_zh"],
                    "conflicts": research_view["conflicts"],
                    "stances": {
                        role["role"]: role["stance"] for role in research_view["roles"]
                    },
                },
                "provenance": _make_provenance(
                    source=f"{quote_src} + ScoreFusion({method})",
                    as_of=as_of_bjt,
                    basis=f"价值 {scores['investment_score']} / 时机 {scores['timing_score']} / 风险 {scores['risk_score']} · {decision['rationale']}",
                    risks="；".join(risk_parts),
                    invalidation=invalidation,
                ),
            }
            evaluated_items[canon] = item
            symbol_levels[canon] = level
            if level == "L1":
                l1_signals.append(item)
            elif level == "L2":
                l2_signals.append(item)
            else:
                l3_signals.append(item)
        except Exception as exc:
            failed.append({"symbol": str(sym), "reason": type(exc).__name__})

    l1_signals.sort(key=lambda x: float(x["risk_score"]), reverse=True)
    l2_signals.sort(key=lambda x: float(x["composite_score"]), reverse=True)
    l3_signals.sort(key=lambda x: float(x["composite_score"]), reverse=True)

    # 5. Evidence-backed Focus Picks (0..5, never padded)
    focus_picks: List[Dict[str, Any]] = []
    for item in l2_signals:
        plan = item.get("trade_plan") or {}
        rr = _safe_float(plan.get("risk_reward_ratio"))
        if (
            item.get("quote_quality") not in (QualityStatus.UNAVAILABLE, QualityStatus.STALE)
            and plan.get("entry_price")
            and plan.get("stop_loss")
            and plan.get("target_1")
            and rr is not None
            and rr >= 2.0
        ):
            focus_picks.append(item)
        if len(focus_picks) >= MAX_FOCUS_PICKS:
            break

    if len(evaluated_items) == 0 and failed:
        focus_empty_reason = (
            f"数据异常：本次巡检的 {len(failed)} 只开盘标的均未取得有效行情，暂无法评估重点研究标的，亦不构成无风险结论。"
        )
    else:
        focus_empty_reason = (
            "今日无标的满足全部证据门槛（L2 规则触发 + 有效报价 + ≥2:1 盈亏比交易计划），遵循宁缺毋滥原则，不为凑数量强行推荐。"
            if not focus_picks
            else None
        )

    # 6. Collect remaining sections
    macro_sec = _collect_macro_section(now, us_overview)
    sectors_sec = _collect_sectors_section(now, markets_by_code)
    wl_changes = _compute_watchlist_changes(date_bjt, symbol_levels, now)
    holding_risks, holdings_note = _collect_holding_risks(evaluated_items, now)
    event_cal = _collect_event_calendar(now, target_universe, enabled_markets)
    strat_status = _collect_strategy_status(now)

    # 7. Three-minute executive conclusion
    fresh_mkts = [m["label_zh"] for m in market_sections if m["fresh"] and m["market"] != "CRYPTO"]
    closed_mkts = [m["label_zh"] for m in market_sections if not m["fresh"]]
    if len(evaluated_items) == 0 and failed:
        headline = f"数据异常：本次巡检 {len(failed)} 只标的均未取得有效行情，暂无法生成无风险或机会结论，请优先排查数据源。"
    elif holding_risks or l1_signals:
        headline = f"防御优先：检测到 {len(holding_risks)} 项持仓风险与 {len(l1_signals)} 条 L1 风险退出信号，请优先核查风控敞口。"
    elif focus_picks:
        headline = f"结构性关注：{len(focus_picks)} 只标的满足全部证据门槛进入重点研究，未触发持仓 L1 退出。"
    else:
        headline = "观察为主：今日无标的满足全部 L2 重点研究门槛，严守宁缺毋滥纪律，耐心等待高赔率结构。"

    bullets: List[str] = []
    mkt_bits = []
    if fresh_mkts:
        mkt_bits.append(f"有新收盘：{'、'.join(fresh_mkts)}")
    if closed_mkts:
        mkt_bits.append(f"休市不复述旧行情：{'、'.join(closed_mkts)}")
    if "CRYPTO" in markets_by_code:
        mkt_bits.append("加密资产 7×24 监控中")
    bullets.append("多市场状态：" + "；".join(mkt_bits) + "。")
    if macro_sec["risk_flags"]:
        bullets.append("宏观风控提醒：" + "；".join(macro_sec["risk_flags"]) + "。")
    elif macro_sec["metrics"]:
        bullets.append(f"宏观基调：{macro_sec['metrics'][0]['label']} — {macro_sec['metrics'][0]['value']}。")
    if focus_picks:
        bullets.append("重点研究标的：" + "、".join(p["symbol"] for p in focus_picks) + "（须人工复核入场区间、仓位与止损位）。")
    else:
        bullets.append("重点研究标的：0 只（证据不足，不强行凑数）。")
    if failed:
        bullets.append(f"数据完整度提示：{len(failed)} 只标的本次数据缺失或评估失败（{', '.join(f['symbol'] for f in failed[:6])}），不构成无风险结论。")

    conclusion = {
        "headline": headline,
        "bullets": bullets,
        "provenance": _make_provenance(
            source="多市场网关 + ScoreFusion + 交易日历 + 持仓台账",
            as_of=gen_bjt,
            basis=f"综合 {len(market_sections)} 个市场日历、{len(evaluated_items)} 只有效标的与宏观快照生成",
            risks=f"存在 {len(failed)} 只数据缺失标的" if failed else "宏观突发事件或盘中剧烈波动可能迅速改变当日结构",
            invalidation="盘中出现 L1 风险升级、持仓触及止损或重磅宏观数据触发黑窗时结论失效",
        ),
    }

    # 8. Action plan
    action_plan: List[str] = []
    if holding_risks:
        action_plan.append(f"优先核查持仓风险标的：{'、'.join(h['symbol'] for h in holding_risks)}，确认是否执行减仓或止损。")
    if l1_signals:
        action_plan.append(f"复核 L1 风险退出信号（{'、'.join(s['symbol'] for s in l1_signals[:5])}），禁止逆势加仓。")
    if focus_picks:
        action_plan.append(
            f"重点复核 {len(focus_picks)} 只候选标的（{'、'.join(p['symbol'] for p in focus_picks)}）的入场区间、止损位与单笔 ≤1.5% 风险预算。"
        )
    else:
        action_plan.append("今日无满足条件的 L2 重点研究标的，保持轻仓观望，避免情绪化交易。")
    if event_cal["macro_blackout_banner"]:
        action_plan.append(f"严守事件黑窗：{event_cal['macro_blackout_banner']}")
    elif event_cal["earnings_upcoming"]:
        action_plan.append(
            "关注临近财报标的：" + "、".join(f"{e['symbol']}({e['days']}天)" for e in event_cal["earnings_upcoming"][:4]) + "，财报前 48 小时不新开仓。"
        )
    if closed_mkts:
        action_plan.append(f"{'、'.join(closed_mkts)}当前休市，关注下一交易日开盘跳空风险；加密资产继续由后台监控跟踪。")
    if strat_status["risk_policy"]["kill_switch_active"]:
        action_plan.append("注意：全局紧急熔断处于激活状态，所有自动开仓已冻结。")

    # 9. Data note (preserves measured_v2 contract for existing E2E assertions)
    method_str = ", ".join(sorted(methods_seen)) if methods_seen else "measured_v2"
    cal_note = "；部分市场日期超出内置节假日表已按工作日降级" if calendar_mode == CALENDAR_MODE_FALLBACK else ""
    if partial_fundamentals:
        data_note = (
            f"三维评分采用真实财报与行情实测模型（{method_str}）；"
            f"{', '.join(partial_fundamentals[:6])} 存在部分财报字段缺失，缺失子项已按中性 50 分降级并在溯源中披露{cal_note}。"
        )
    else:
        data_note = (
            f"三维评分采用真实财报与行情实测模型（{method_str}），所有数值均来自多源数据网关实测，"
            f"缺失项与休市市场均已显式标注，未伪造任何行情{cal_note}；本晨报由规则拼装，非投资建议。"
        )

    l1_empty_note = (
        f"本次检查有 {len(failed)} 只标的数据缺失/评估失败（{', '.join(f['symbol'] for f in failed[:6])}），不构成「无风险」结论。"
        if failed
        else "本次检查覆盖全部有效标的且均评估成功，未发现触发 L1 规则的标的。"
    )

    report: Dict[str, Any] = {
        "schema_version": "3.9",
        "date": date_bjt,
        "date_bjt": date_bjt,
        "generated_at": now.isoformat(),
        "generated_at_bjt": gen_bjt,
        "calendar_mode": calendar_mode,
        "enabled_markets": enabled_markets,
        "counts": {
            "l1": len(l1_signals),
            "l2": len(l2_signals),
            "l3": len(l3_signals),
            "focus_picks": len(focus_picks),
            "holding_risks": len(holding_risks),
            "failed": len(failed),
            "evaluated": len(evaluated_items),
        },
        "three_minute_conclusion": conclusion,
        "markets": market_sections,
        "macro": macro_sec,
        "sectors": sectors_sec,
        "watchlist_changes": wl_changes,
        "focus_picks": focus_picks,
        "focus_picks_empty_reason_zh": focus_empty_reason,
        "opportunities_and_risks": {
            "holding_risks": holding_risks,
            "holdings_note_zh": holdings_note,
            "l1_exits": l1_signals,
            "l1_empty_note_zh": l1_empty_note,
            "l2_opportunities": l2_signals,
            "l3_highlights": l3_signals[:8],
        },
        "event_calendar": event_cal,
        "strategy_status": strat_status,
        "action_plan": action_plan,
        "symbol_levels": symbol_levels,
        "failed_signals": failed,
        "data_note": data_note,
    }
    report["intelligence_brief_v46"] = build_plain_intelligence_digest(report)

    markdown = _render_markdown(report)
    report["markdown"] = markdown
    public_url = (settings.PUBLIC_BASE_URL or "").strip()
    html_body = render_daily_report_html(report, public_base_url=public_url)
    text_body = render_daily_report_text(report, public_base_url=public_url)
    subject = build_email_subject(report, is_test=False)

    brief_id: Optional[int] = None
    persist_error: Optional[str] = None
    if persist:
        ensure_daily_report_tables()
        db = SessionLocal()
        try:
            rec = db.query(DailyBrief).filter_by(date_str=date_bjt).first()
            if rec is None:
                rec = DailyBrief(date_str=date_bjt)
                db.add(rec)
            rec.market_overview_json = json.dumps(us_overview, ensure_ascii=False)
            rec.l1_count = len(l1_signals)
            rec.l2_count = len(l2_signals)
            rec.l3_count = len(l3_signals)
            rec.full_markdown = markdown
            rec.report_json = json.dumps(report, ensure_ascii=False)
            rec.html_body = html_body
            rec.text_body = text_body
            rec.generated_at = now.replace(tzinfo=None)
            rec.calendar_mode = calendar_mode
            db.commit()
            db.refresh(rec)
            brief_id = rec.id
        except Exception as exc:
            db.rollback()
            persist_error = f"{type(exc).__name__}: {exc}"
            logger.error("Failed to persist daily report %s: %s", date_bjt, persist_error)
        finally:
            db.close()

    return {
        "id": brief_id,
        "date": date_bjt,
        "date_bjt": date_bjt,
        "generated_at": now.isoformat(),
        "generated_at_bjt": gen_bjt,
        "calendar_mode": calendar_mode,
        "subject": subject,
        "market_overview": us_overview,
        "l1_count": len(l1_signals),
        "l2_count": len(l2_signals),
        "l3_count": len(l3_signals),
        "l1_signals": l1_signals,
        "l2_signals": l2_signals,
        "l3_signals": l3_signals,
        "focus_picks": focus_picks,
        "failed_signals": failed,
        "failed_count": len(failed),
        "markdown": markdown,
        "html": html_body,
        "text": text_body,
        "data_note": data_note,
        "report": report,
        "persist_error": persist_error,
    }
