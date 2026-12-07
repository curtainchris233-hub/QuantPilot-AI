"""Pre-populated public showcase dataset builder for zero-cost Cloudflare Workers delivery.

Generates 5 strictly public-safe, desensitized JSON packs under `snapshots/showcase/*.json`:
  1. `bars_1d_pack.json`  — Real 2-year daily OHLCV bars (compact 6-tuple per bar) for ~65 curated
                            US / HK / CN / Crypto leaders, ETFs & market indices.
  2. `quotes_pack.json`   — Latest EOD quotes & valuation metadata for all curated symbols.
  3. `screener_pack.json` — Public screener universe (`watchlist_groups: []`) + pre-scanned pools
                            (`US`, `HK`, `CN`, `CRYPTO`, `US_ETF`, and 4 public theme pools).
  4. `research_pack.json` — Real quantitative scores, fundamentals, and deterministic 10-dimension
                            research briefs for flagship cross-market symbols.
  5. `catalog_pack.json`  — 13 built-in strategy specs, indicator/strategy library metadata, public
                            universes, AI Copilot presets, theme rotation, and sanitized news.

Hard privacy guarantees:
  - Uses ONLY public curated pools (`MARKET_POOLS` / `THEME_POOLS` / benchmarks).
  - Never touches personal watchlists, custom groups, broker accounts, or private credentials.
  - Validates every generated payload through `assert_no_private_data_in_snapshot()`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from storage.edge_snapshot import _strip_private_fields, assert_no_private_data_in_snapshot

logger = logging.getLogger(__name__)

SHOWCASE_SNAPSHOT_KEYS: Dict[str, str] = {
    "showcase/bars_1d": "snapshots/showcase/bars_1d_pack.json",
    "showcase/bars_intraday": "snapshots/showcase/bars_intraday_pack.json",
    "showcase/quotes": "snapshots/showcase/quotes_pack.json",
    "showcase/screener": "snapshots/showcase/screener_pack.json",
    "showcase/research": "snapshots/showcase/research_pack.json",
    "showcase/catalog": "snapshots/showcase/catalog_pack.json",
}

INTRADAY_CORE_SYMBOLS: List[str] = [
    "NVDA",
    "AAPL",
    "MSFT",
    "TSLA",
    "SOXL",
    "SPY",
    "0700.HK",
    "600519.SH",
    "BTC-USDT",
    "ETH-USDT",
]

BENCHMARK_SYMBOLS: List[str] = [
    "^IXIC",
    "^GSPC",
    "^DJI",
    "^HSI",
    "000001.SH",
    "000300.SH",
    "399006.SZ",
    "^VIX",
]

FLAGSHIP_RESEARCH_SYMBOLS: List[str] = [
    "NVDA",
    "AAPL",
    "MSFT",
    "TSLA",
    "AMD",
    "AVGO",
    "AMZN",
    "GOOGL",
    "META",
    "SPY",
    "QQQ",
    "DIA",
    "SOXL",
    "TQQQ",
    "0700.HK",
    "9988.HK",
    "600519.SH",
    "300750.SZ",
    "BTC-USDT",
    "ETH-USDT",
]

PUBLIC_SHOWCASE_POOL_IDS: List[str] = ["US", "HK", "CN", "CRYPTO", "US_ETF"]
PUBLIC_SHOWCASE_THEME_IDS: List[str] = ["semiconductor", "ai_infra", "optical", "power"]


def _curated_public_symbols() -> List[str]:
    from api.screener import MARKET_POOLS, THEME_POOLS

    ordered: List[str] = []
    for pid in PUBLIC_SHOWCASE_POOL_IDS:
        spec = MARKET_POOLS.get(pid) or {}
        ordered.extend(spec.get("symbols") or [])
    for tid in PUBLIC_SHOWCASE_THEME_IDS:
        spec = THEME_POOLS.get(tid) or {}
        ordered.extend((spec.get("symbols") or [])[:8])
    ordered.extend(BENCHMARK_SYMBOLS)
    ordered.extend(["SOXL", "TQQQ", "DIA", "IWM", "TLT", "GLD"])
    return list(dict.fromkeys(str(s).strip().upper() for s in ordered if str(s).strip()))


def _pack_bars(
    bars: Sequence[Dict[str, Any]],
    max_bars: int = 540,
    preserve_time: bool = False,
) -> List[List[Any]]:
    out: List[List[Any]] = []
    sliced = list(bars)[-max_bars:]
    for b in sliced:
        raw_dt = str(b.get("date") or b.get("time") or "").strip()
        dt = raw_dt.replace(" ", "T") if preserve_time else raw_dt[:10]
        if not dt:
            continue
        try:
            o = round(float(b["open"]), 4)
            h = round(float(b["high"]), 4)
            low = round(float(b["low"]), 4)
            c = round(float(b["close"]), 4)
            v = round(float(b.get("volume") or 0.0), 2)
        except (KeyError, TypeError, ValueError):
            continue
        if c <= 0:
            continue
        out.append([dt, o, h, low, c, v])
    return out


def _mark_showcase(payload: Dict[str, Any], generated_at: str) -> Dict[str, Any]:
    cleaned = _strip_private_fields(payload)
    out = dict(cleaned) if isinstance(cleaned, dict) else {}
    out["edge_snapshot"] = True
    out["offline_snapshot"] = True
    out["showcase_pack"] = True
    out["snapshot_status"] = "STALE_SNAPSHOT"
    out["quality_status"] = "STALE"
    out["snapshot_generated_at"] = generated_at
    assert_no_private_data_in_snapshot(out)
    return out


def _quote_from_bars(
    symbol: str,
    meta: Dict[str, Any],
    packed: List[List[Any]],
    raw_quote: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    q = dict(raw_quote or {})
    price = q.get("price")
    prev_close = q.get("previous_close")
    open_p = q.get("open")
    high_p = q.get("high")
    low_p = q.get("low")
    volume = q.get("volume")
    chg = q.get("change")
    chg_pct = q.get("change_percent")
    updated_at = q.get("updated_at") or meta.get("updated_at")

    if packed:
        last = packed[-1]
        prev = packed[-2] if len(packed) >= 2 else last
        if price is None or (isinstance(price, (int, float)) and price <= 0):
            price = last[4]
        if open_p is None:
            open_p = last[1]
        if high_p is None:
            high_p = last[2]
        if low_p is None:
            low_p = last[3]
        if volume is None:
            volume = last[5]
        if prev_close is None or (isinstance(prev_close, (int, float)) and prev_close <= 0):
            prev_close = prev[4]
        if chg is None and isinstance(price, (int, float)) and isinstance(prev_close, (int, float)) and prev_close > 0:
            chg = round(float(price) - float(prev_close), 4)
        if chg_pct is None and isinstance(price, (int, float)) and isinstance(prev_close, (int, float)) and prev_close > 0:
            chg_pct = round(((float(price) - float(prev_close)) / float(prev_close)) * 100.0, 2)
        if not updated_at:
            updated_at = f"{last[0]}T00:00:00Z"

    recent_252 = packed[-252:] if packed else []
    hi_52 = max((b[2] for b in recent_252), default=q.get("fifty_two_week_high"))
    lo_52 = min((b[3] for b in recent_252), default=q.get("fifty_two_week_low"))

    return {
        "symbol": symbol,
        "name": q.get("name") or meta.get("name") or symbol,
        "exchange": q.get("exchange") or meta.get("market") or "",
        "currency": q.get("currency") or meta.get("currency") or "USD",
        "price": round(float(price), 4) if isinstance(price, (int, float)) and price > 0 else None,
        "change": round(float(chg), 4) if isinstance(chg, (int, float)) else None,
        "change_percent": round(float(chg_pct), 2) if isinstance(chg_pct, (int, float)) else None,
        "open": round(float(open_p), 4) if isinstance(open_p, (int, float)) else None,
        "high": round(float(high_p), 4) if isinstance(high_p, (int, float)) else None,
        "low": round(float(low_p), 4) if isinstance(low_p, (int, float)) else None,
        "previous_close": round(float(prev_close), 4) if isinstance(prev_close, (int, float)) else None,
        "volume": round(float(volume), 2) if isinstance(volume, (int, float)) else None,
        "market_cap": q.get("market_cap"),
        "pe_ratio": q.get("pe_ratio"),
        "pb_ratio": q.get("pb_ratio"),
        "dividend_yield": q.get("dividend_yield"),
        "fifty_two_week_high": round(float(hi_52), 4) if isinstance(hi_52, (int, float)) else None,
        "fifty_two_week_low": round(float(lo_52), 4) if isinstance(lo_52, (int, float)) else None,
        "source": q.get("source") or meta.get("source") or "showcase_eod_db",
        "quality_status": "STALE",
        "updated_at": updated_at,
    }


def build_public_showcase_pack(
    *,
    refresh: bool = False,
    max_bars: int = 2550,
    include_research_briefs: bool = True,
    fast_bars_only: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Build all sanitized public showcase packs from real market data (up to 10y daily + intraday)."""
    from api.backtest import list_strategies
    from api.engine import get_engine_copilot_presets, get_engine_library
    from api.screener import MARKET_POOLS, get_universe, scan_stocks
    from database import SessionLocal
    from data_gateway.gateway import gateway
    from data_gateway.symbols import resolve_symbol_identity
    from intelligence.news_service import get_market_news
    from intelligence.sector_rotation import get_theme_rotation
    from models.market import HistoricalBar, StockQuote
    from research.service import generate_research_brief
    from scoring.fusion import ScoreFusionEngine

    generated_at = datetime.now(timezone.utc).isoformat()
    symbols = _curated_public_symbols()
    logger.info("Building public showcase pack for %d curated public symbols (max_bars=%d)...", len(symbols), max_bars)

    # 1. Bars & quotes pack — DB-first bulk read avoids live upstream saturation and Neon NullPool churn
    bars_map: Dict[str, Dict[str, Any]] = {}
    quotes_map: Dict[str, Dict[str, Any]] = {}

    db_bars_by_canon: Dict[str, List[Dict[str, Any]]] = {}
    db_quotes_by_canon: Dict[str, Dict[str, Any]] = {}
    if not refresh:
        canon_targets: set[str] = set()
        for sym in symbols:
            canon_targets.add(sym)
            try:
                canon_targets.add(resolve_symbol_identity(sym)["canonical"])
            except Exception:
                pass
        cutoff_10y = f"{datetime.now(timezone.utc).year - 10}-01-01"
        target_list = sorted(canon_targets)
        db = SessionLocal()
        try:
            q_rows = db.query(StockQuote).filter(StockQuote.symbol.in_(target_list)).all()
            for qr in q_rows:
                db_quotes_by_canon[str(qr.symbol).upper()] = {
                    "symbol": qr.symbol,
                    "name": qr.name,
                    "price": qr.price,
                    "change": qr.change,
                    "change_percent": qr.change_percent,
                    "open": qr.open,
                    "high": qr.high,
                    "low": qr.low,
                    "previous_close": qr.previous_close,
                    "volume": qr.volume,
                    "market_cap": qr.market_cap,
                    "pe_ratio": qr.pe_ratio,
                    "pb_ratio": qr.pb_ratio,
                    "dividend_yield": qr.dividend_yield,
                    "source": qr.source,
                    "updated_at": qr.updated_at.replace(tzinfo=timezone.utc).isoformat() if qr.updated_at else generated_at,
                }
            # Chunked 20-symbol reads avoid large single-response proxy stalls over WAN Postgres
            for i in range(0, len(target_list), 20):
                batch_syms = target_list[i : i + 20]
                b_rows = (
                    db.query(
                        HistoricalBar.symbol,
                        HistoricalBar.date,
                        HistoricalBar.open,
                        HistoricalBar.high,
                        HistoricalBar.low,
                        HistoricalBar.close,
                        HistoricalBar.volume,
                        HistoricalBar.source,
                    )
                    .filter(
                        HistoricalBar.interval == "1d",
                        HistoricalBar.symbol.in_(batch_syms),
                        HistoricalBar.date >= cutoff_10y,
                    )
                    .order_by(HistoricalBar.symbol.asc(), HistoricalBar.date.asc())
                    .all()
                )
                for sym_v, d_v, o_v, h_v, l_v, c_v, vol_v, src_v in b_rows:
                    k = str(sym_v).upper()
                    db_bars_by_canon.setdefault(k, []).append(
                        {
                            "date": str(d_v)[:10],
                            "open": o_v,
                            "high": h_v,
                            "low": l_v,
                            "close": c_v,
                            "volume": vol_v,
                            "source": src_v,
                        }
                    )
        except Exception as exc:
            logger.warning("Showcase bulk DB load failed, falling back to gateway: %s", exc)
        finally:
            db.close()

    for sym in symbols:
        try:
            ident = resolve_symbol_identity(sym)
            canon = ident["canonical"]
            meta = {
                "symbol": sym,
                "canonical_symbol": canon,
                "name": ident.get("name") or db_quotes_by_canon.get(canon.upper(), {}).get("name") or canon,
                "market": ident.get("market") or "us_equity",
                "currency": ident.get("currency") or "USD",
                "market_timezone": ident.get("market_timezone") or "America/New_York",
                "source": "showcase_eod_db",
                "updated_at": generated_at,
            }
        except Exception:
            canon = sym
            meta = {
                "symbol": sym,
                "canonical_symbol": sym,
                "name": db_quotes_by_canon.get(sym.upper(), {}).get("name") or sym,
                "market": "us_equity",
                "currency": "USD",
                "market_timezone": "America/New_York",
                "source": "showcase_eod_db",
                "updated_at": generated_at,
            }

        packed: List[List[Any]] = []
        raw_bars = db_bars_by_canon.get(canon.upper()) or db_bars_by_canon.get(sym.upper()) or []
        if refresh or (len(raw_bars) < 20 and not fast_bars_only) or (fast_bars_only and canon.upper() in ("SOXL", "TQQQ", "DIA", "IWM", "TLT", "GLD", "^DJI") and len(raw_bars) < 20):
            try:
                live_bars = gateway.get_bars(sym, period="10y", interval="1d")
                if isinstance(live_bars, list) and live_bars:
                    raw_bars = live_bars
            except Exception as exc:
                logger.debug("Showcase live bars unavailable for %s: %s", sym, exc)

        # QPR-013: guard against legacy unscaled CBOE _DJX (<2000) bars for ^DJI
        if canon.upper() == "^DJI" and raw_bars:
            fixed_dji = []
            for row in raw_bars:
                c_val = row.get("close")
                if isinstance(c_val, (int, float)) and 0 < c_val < 2000:
                    fixed_dji.append(
                        {
                            **row,
                            "open": round(float(row["open"]) * 100.0, 4),
                            "high": round(float(row["high"]) * 100.0, 4),
                            "low": round(float(row["low"]) * 100.0, 4),
                            "close": round(float(c_val) * 100.0, 4),
                        }
                    )
                else:
                    fixed_dji.append(row)
            raw_bars = fixed_dji

        if raw_bars:
            eff_limit = max(max_bars, 2550)
            packed = _pack_bars(raw_bars, max_bars=eff_limit)

        raw_q = db_quotes_by_canon.get(canon.upper()) or db_quotes_by_canon.get(sym.upper())
        if canon.upper() == "^DJI" and isinstance(raw_q, dict) and isinstance(raw_q.get("price"), (int, float)) and 0 < raw_q["price"] < 2000:
            raw_q = {
                **raw_q,
                "price": round(float(raw_q["price"]) * 100.0, 2),
                "change": round(float(raw_q["change"]) * 100.0, 2) if isinstance(raw_q.get("change"), (int, float)) else None,
                "open": round(float(raw_q["open"]) * 100.0, 2) if isinstance(raw_q.get("open"), (int, float)) else None,
                "high": round(float(raw_q["high"]) * 100.0, 2) if isinstance(raw_q.get("high"), (int, float)) else None,
                "low": round(float(raw_q["low"]) * 100.0, 2) if isinstance(raw_q.get("low"), (int, float)) else None,
                "previous_close": round(float(raw_q["previous_close"]) * 100.0, 2) if isinstance(raw_q.get("previous_close"), (int, float)) else None,
            }
        if raw_q is None and not fast_bars_only and (refresh or not packed):
            try:
                raw_q = gateway.get_quote(sym)
            except Exception:
                raw_q = None
        if isinstance(raw_q, dict) and raw_q.get("name"):
            meta["name"] = raw_q["name"]
        if isinstance(raw_q, dict) and raw_q.get("source"):
            meta["source"] = raw_q["source"]
        if isinstance(raw_q, dict) and raw_q.get("updated_at"):
            meta["updated_at"] = raw_q["updated_at"]

        if packed:
            bars_map[canon] = {**meta, "bars": packed}
        quotes_map[canon] = _quote_from_bars(canon, meta, packed, raw_q if isinstance(raw_q, dict) else None)
        if sym != canon:
            quotes_map[sym] = dict(quotes_map[canon], symbol=sym)

    # Alias for Yahoo-style Shanghai index symbol requested by top ticker bar
    if "000001.SH" in quotes_map and "000001.SS" not in quotes_map:
        quotes_map["000001.SS"] = dict(quotes_map["000001.SH"], symbol="000001.SS")
    if "000001.SH" in bars_map and "000001.SS" not in bars_map:
        bars_map["000001.SS"] = dict(bars_map["000001.SH"], symbol="000001.SS")

    if fast_bars_only:
        intraday_map: Dict[str, Dict[str, Any]] = {}
        for sym in ("BTC-USDT", "ETH-USDT", "SOL-USDT"):
            entry: Dict[str, Any] = {}
            for iv_key, gw_iv, limit_n in (("1h", "60m", 180), ("4h", "4h", 140)):
                try:
                    iv_bars, iv_prov = gateway.get_trend_bars(sym, interval=gw_iv, period="3mo")
                    if isinstance(iv_bars, list) and len(iv_bars) >= 15:
                        packed_iv = _pack_bars(iv_bars, max_bars=limit_n, preserve_time=True)
                        if packed_iv:
                            entry[iv_key] = {
                                "interval": iv_key,
                                "source": (iv_prov or {}).get("source") or "crypto_public",
                                "updated_at": generated_at,
                                "bar_count": len(packed_iv),
                                "first_bar_at": packed_iv[0][0],
                                "last_bar_at": packed_iv[-1][0],
                                "is_closed_only": True,
                                "bars": packed_iv,
                            }
                except Exception as exc:
                    logger.debug("Showcase %s intraday unavailable for %s: %s", iv_key, sym, exc)
            if entry:
                intraday_map[sym] = entry
        return {
            SHOWCASE_SNAPSHOT_KEYS["showcase/bars_1d"]: _mark_showcase(
                {"as_of": generated_at, "symbol_count": len(bars_map), "symbols": bars_map},
                generated_at,
            ),
            SHOWCASE_SNAPSHOT_KEYS["showcase/bars_intraday"]: _mark_showcase(
                {"as_of": generated_at, "symbol_count": len(intraday_map), "symbols": intraday_map},
                generated_at,
            ),
            SHOWCASE_SNAPSHOT_KEYS["showcase/quotes"]: _mark_showcase(
                {"as_of": generated_at, "symbol_count": len(quotes_map), "quotes": quotes_map},
                generated_at,
            ),
        }

    # 2. Screener pack (strictly public pools, zero private watchlist groups)
    universe_payload: Dict[str, Any] = {}
    try:
        uni = get_universe()
        if isinstance(uni, dict):
            universe_payload = dict(uni)
            universe_payload["watchlist_groups"] = []
            universe_payload["watchlist_total"] = 0
    except Exception as exc:
        logger.warning("Showcase screener universe build failed: %s", exc)

    screener_pools: Dict[str, Any] = {}
    for pid in PUBLIC_SHOWCASE_POOL_IDS:
        try:
            res = scan_stocks(
                {
                    "pool": pid,
                    "min_investment_score": 0,
                    "min_timing_score": 0,
                    "max_risk_score": 100,
                    "min_composite_score": 0,
                    "max_pe": 999,
                    "sort_by": "composite_score",
                    "sort_desc": True,
                }
            )
            if isinstance(res, dict):
                screener_pools[pid] = _strip_private_fields(res)
                for row in res.get("all_items") or []:
                    sym_k = str(row.get("canonical_symbol") or row.get("symbol") or "").upper()
                    if sym_k and sym_k in quotes_map:
                        if quotes_map[sym_k].get("pe_ratio") is None and row.get("pe_ratio") is not None:
                            quotes_map[sym_k]["pe_ratio"] = row["pe_ratio"]
                        if quotes_map[sym_k].get("pb_ratio") is None and row.get("pb_ratio") is not None:
                            quotes_map[sym_k]["pb_ratio"] = row["pb_ratio"]
                        if quotes_map[sym_k].get("market_cap") is None and row.get("market_cap") is not None:
                            quotes_map[sym_k]["market_cap"] = row["market_cap"]
                        if row.get("name") and quotes_map[sym_k].get("name") == sym_k:
                            quotes_map[sym_k]["name"] = row["name"]
                            if sym_k in bars_map:
                                bars_map[sym_k]["name"] = row["name"]
        except Exception as exc:
            logger.warning("Showcase screener scan failed for pool %s: %s", pid, exc)

    for tid in PUBLIC_SHOWCASE_THEME_IDS:
        try:
            res = scan_stocks(
                {
                    "pool": f"theme:{tid}",
                    "min_investment_score": 0,
                    "min_timing_score": 0,
                    "max_risk_score": 100,
                    "min_composite_score": 0,
                    "max_pe": 999,
                    "sort_by": "composite_score",
                    "sort_desc": True,
                }
            )
            if isinstance(res, dict):
                screener_pools[tid] = _strip_private_fields(res)
                screener_pools[f"theme:{tid}"] = screener_pools[tid]
        except Exception as exc:
            logger.warning("Showcase screener scan failed for theme %s: %s", tid, exc)

    # 3. Research, score & fundamentals pack for flagship symbols
    scores_map: Dict[str, Any] = {}
    fundamentals_map: Dict[str, Any] = {}
    briefs_map: Dict[str, Any] = {}

    if include_research_briefs:
        for sym in FLAGSHIP_RESEARCH_SYMBOLS:
            try:
                sc = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
                if isinstance(sc, dict):
                    scores_map[sym] = _strip_private_fields(sc)
            except Exception as exc:
                logger.debug("Showcase score skipped for %s: %s", sym, exc)
            try:
                fn = gateway.get_fundamentals(sym)
                if isinstance(fn, dict):
                    fundamentals_map[sym] = _strip_private_fields(fn)
            except Exception as exc:
                logger.debug("Showcase fundamentals skipped for %s: %s", sym, exc)
            try:
                br = generate_research_brief(sym, force_refresh=False)
                if isinstance(br, dict):
                    cleaned_br = _strip_private_fields(br)
                    cleaned_br["llm_configured"] = False
                    cleaned_br["ai_interpretation"] = None
                    briefs_map[sym] = cleaned_br
            except Exception as exc:
                logger.debug("Showcase research brief skipped for %s: %s", sym, exc)

    # 4. Catalog pack (strategies, library, public universes, copilot presets, theme rotation, news)
    strategies_list: List[Dict[str, Any]] = []
    try:
        strategies_list = list_strategies() or []
    except Exception as exc:
        logger.warning("Showcase strategies list failed: %s", exc)

    engine_library: Dict[str, Any] = {"strategies_count": 0, "indicators_count": 0, "strategies": [], "indicators": []}
    try:
        lib = get_engine_library(kind="all")
        if isinstance(lib, dict):
            engine_library = _strip_private_fields(lib)
    except Exception as exc:
        logger.warning("Showcase engine library failed: %s", exc)

    copilot_presets: Dict[str, Any] = {"presets": [], "llm_configured": False}
    try:
        cp = get_engine_copilot_presets()
        if isinstance(cp, dict):
            copilot_presets = {
                "presets": cp.get("presets") or [],
                "llm_configured": False,
            }
    except Exception as exc:
        logger.warning("Showcase copilot presets failed: %s", exc)

    public_universes = {
        "watchlist_total": 0,
        "public_pools": [
            {
                "id": f"pool:{pid}",
                "group_id": idx + 1,
                "label_zh": str(MARKET_POOLS[pid]["label_zh"]),
                "count": len(MARKET_POOLS[pid]["symbols"]),
                "symbols": list(MARKET_POOLS[pid]["symbols"]),
                "description_zh": str(MARKET_POOLS[pid]["description_zh"]),
            }
            for idx, pid in enumerate(PUBLIC_SHOWCASE_POOL_IDS)
            if pid in MARKET_POOLS
        ],
    }

    theme_rotation: Dict[str, Any] = {"themes": [], "overlap_warnings": [], "plain_takeaway_zh": "公开预置主线轮动快照"}
    try:
        tr = get_theme_rotation(horizon="5d", include_sectors=True, refresh=refresh)
        if isinstance(tr, dict):
            theme_rotation = _strip_private_fields(tr)
            theme_rotation["overlap_warnings"] = []
    except Exception as exc:
        logger.warning("Showcase theme rotation failed: %s", exc)

    news_all: Dict[str, Any] = {"items": [], "count": 0, "scope": "all", "as_of": generated_at, "quality_status": "STALE"}
    try:
        nw = get_market_news(scope="all", limit=20)
        if isinstance(nw, dict):
            news_all = _strip_private_fields(nw)
            for item in news_all.get("items") or []:
                if isinstance(item, dict):
                    item["in_watchlist"] = False
                    item["in_portfolio"] = False
    except Exception as exc:
        logger.warning("Showcase news failed: %s", exc)

    # 1b. Representative closed 1h & 4h intraday slices (never fabricated from daily bars: QPR-002)
    # Use DB-cached intraday rows plus fast zero-key public crypto klines to avoid upstream queue saturation.
    intraday_map: Dict[str, Dict[str, Any]] = {}
    for sym in INTRADAY_CORE_SYMBOLS:
        is_crypto = sym.endswith("-USDT")
        entry: Dict[str, Any] = {}
        for iv_key, gw_iv, limit_n in (("1h", "60m", 180), ("4h", "4h", 140)):
            if not is_crypto and not refresh:
                continue
            try:
                iv_bars, iv_prov = gateway.get_trend_bars(sym, interval=gw_iv, period="3mo")
                if isinstance(iv_bars, list) and len(iv_bars) >= 15:
                    packed_iv = _pack_bars(iv_bars, max_bars=limit_n, preserve_time=True)
                    if packed_iv:
                        entry[iv_key] = {
                            "interval": iv_key,
                            "source": (iv_prov or {}).get("source") or "gateway_intraday",
                            "updated_at": generated_at,
                            "bar_count": len(packed_iv),
                            "first_bar_at": packed_iv[0][0],
                            "last_bar_at": packed_iv[-1][0],
                            "is_closed_only": True,
                            "bars": packed_iv,
                        }
            except Exception as exc:
                logger.debug("Showcase %s intraday unavailable for %s: %s", iv_key, sym, exc)
        if entry:
            intraday_map[sym] = entry

    artifacts: Dict[str, Dict[str, Any]] = {
        SHOWCASE_SNAPSHOT_KEYS["showcase/bars_1d"]: _mark_showcase(
            {"as_of": generated_at, "symbol_count": len(bars_map), "symbols": bars_map},
            generated_at,
        ),
        SHOWCASE_SNAPSHOT_KEYS["showcase/bars_intraday"]: _mark_showcase(
            {"as_of": generated_at, "symbol_count": len(intraday_map), "symbols": intraday_map},
            generated_at,
        ),
        SHOWCASE_SNAPSHOT_KEYS["showcase/quotes"]: _mark_showcase(
            {"as_of": generated_at, "symbol_count": len(quotes_map), "quotes": quotes_map},
            generated_at,
        ),
        SHOWCASE_SNAPSHOT_KEYS["showcase/screener"]: _mark_showcase(
            {"as_of": generated_at, "universe": universe_payload, "pools": screener_pools},
            generated_at,
        ),
        SHOWCASE_SNAPSHOT_KEYS["showcase/research"]: _mark_showcase(
            {
                "as_of": generated_at,
                "scores": scores_map,
                "fundamentals": fundamentals_map,
                "briefs": briefs_map,
            },
            generated_at,
        ),
        SHOWCASE_SNAPSHOT_KEYS["showcase/catalog"]: _mark_showcase(
            {
                "as_of": generated_at,
                "strategies": strategies_list,
                "engine_library": engine_library,
                "engine_universes": public_universes,
                "copilot_presets": copilot_presets,
                "theme_rotation": theme_rotation,
                "news_all": news_all,
            },
            generated_at,
        ),
    }

    return artifacts
