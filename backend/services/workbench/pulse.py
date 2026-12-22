"""Market sessions, quote warmup, holdings, earnings and watchlist pulse."""

from __future__ import annotations

import copy
import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import database
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables, ensure_market_tables
from models.market import FundamentalSnapshotRecord
from models.trade import PortfolioHolding

from .watchlist import (
    _load_watchlist_state,
    _WATCHLIST_CACHE_TTL_SECONDS,
    PULSE_WATCHLIST_WINDOW_LIMIT,
    PULSE_WATCHLIST_HARD_CAP,
    _watchlist_cache_lock,
    _watchlist_cache,
    _watchlist_cache_key,
    _normalize_raw_watchlist_entries,
    _load_watchlist_pg_projected_slice,
    get_watchlist,
)
from .watchlist_catalog import (
    WATCHLIST_ROW_KEY,
    MAX_PULSE_LIVE_QUOTES,
    _DEFAULT_NAME_BY_SYMBOL,
    PULSE_BENCHMARKS,
    CRYPTO_PULSE_BENCHMARKS,
)

logger = logging.getLogger("intelligence.workbench_service")


def get_market_sessions(
    now_utc: Optional[datetime] = None,
    *,
    include_crypto: bool = False,
) -> List[Dict[str, Any]]:
    """Compute real-time trading session state honoring holidays, early closes, DST, and lunch breaks."""
    from services.market_calendar import get_all_live_market_sessions

    markets: Tuple[str, ...] = ("US", "HK", "CN", "CRYPTO") if include_crypto else ("US", "HK", "CN")
    return get_all_live_market_sessions(now_utc=now_utc, markets=markets)


def _split_workbench_sessions(
    now_utc: Optional[datetime] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Compute all 4 market sessions once and reuse the 3-market prefix for `sessions`."""
    all_sessions = get_market_sessions(now_utc=now_utc, include_crypto=True)
    core_sessions = [s for s in all_sessions if s.get("market_code") != "CRYPTO"]
    return core_sessions, all_sessions


def warmup_workbench_quotes() -> Dict[str, Any]:
    """Non-blocking startup warmup for pulse benchmarks and top watchlist quotes."""
    bench_syms: List[str] = [
        spec["symbol"]
        for specs in PULSE_BENCHMARKS.values()
        for spec in specs
    ] + [spec["symbol"] for spec in CRYPTO_PULSE_BENCHMARKS]
    try:
        wl_items = get_watchlist().get("items") or []
    except Exception:
        wl_items = []
    top_wl = [
        it["canonical_symbol"]
        for it in wl_items
        if isinstance(it, dict) and not it.get("pending") and it.get("canonical_symbol")
    ][:12]
    all_syms = list(dict.fromkeys(bench_syms + top_wl))
    quotes = gateway.get_quotes_batch(
        all_syms,
        force_refresh=False,
        max_workers=min(20, max(1, len(all_syms))),
        per_symbol_timeout=3.0,
    )
    ok_count = sum(1 for q in quotes.values() if _usable_price(q) is not None)
    return {"requested": len(all_syms), "warmed": ok_count}


def _usable_price(q: Dict[str, Any]) -> Optional[float]:
    if not isinstance(q, dict):
        return None
    if q.get("quality_status") == QualityStatus.UNAVAILABLE:
        return None
    raw = q.get("price")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    val = float(raw)
    return val if math.isfinite(val) and val > 0 else None


def _usable_change(q: Dict[str, Any]) -> Optional[float]:
    if _usable_price(q) is None:
        return None
    raw = q.get("change_percent")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    val = float(raw)
    return round(val, 2) if math.isfinite(val) else None


def _load_holding_map(db: Any = None) -> Dict[str, Dict[str, Any]]:
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        rows = session.query(PortfolioHolding).filter(PortfolioHolding.quantity > 0).all()
        out: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            try:
                canon = resolve_symbol_identity(r.symbol)["canonical"]
            except InvalidSymbolError:
                canon = str(r.symbol).upper()
            out[canon] = {
                "symbol": canon,
                "quantity": float(r.quantity),
                "avg_cost": float(r.avg_cost or 0.0),
            }
        return out
    except Exception:
        return {}
    finally:
        if owns_session:
            session.close()


def _load_earnings_radar(
    target_symbols: List[str],
    holdings: Dict[str, Dict[str, Any]],
    *,
    db: Any = None,
) -> Dict[str, Any]:
    """Read real `next_earnings_days` from persisted fundamentals snapshots (never fabricated)."""
    ensure_market_tables()
    upcoming: List[Dict[str, Any]] = []
    undisclosed: List[str] = []
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        rows = (
            session.query(
                FundamentalSnapshotRecord.symbol,
                FundamentalSnapshotRecord.name,
                FundamentalSnapshotRecord.market,
                FundamentalSnapshotRecord.next_earnings_days,
                FundamentalSnapshotRecord.fetched_at,
            )
            .filter(FundamentalSnapshotRecord.symbol.in_(target_symbols))
            .all()
            if target_symbols
            else []
        )
        by_sym = {r[0]: r for r in rows}
        for sym in target_symbols:
            rec = by_sym.get(sym)
            days = rec[3] if rec is not None else None
            if isinstance(days, int) and 0 <= days <= 180:
                fetched_at = rec[4]
                upcoming.append(
                    {
                        "symbol": sym,
                        "name": (rec[1] if rec else None) or sym,
                        "market": (rec[2] if rec else None) or "us_equity",
                        "next_earnings_days": days,
                        "in_portfolio": sym in holdings,
                        "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                        "as_of": fetched_at.replace(tzinfo=timezone.utc).isoformat()
                        if fetched_at
                        else None,
                    }
                )
            else:
                undisclosed.append(sym)
    except Exception as exc:
        logger.warning("Failed to load earnings radar: %s", exc)
    finally:
        if owns_session:
            session.close()

    upcoming.sort(key=lambda x: x["next_earnings_days"])
    return {
        "upcoming": upcoming,
        "undisclosed_symbols": undisclosed,
        "undisclosed_count": len(undisclosed),
    }


def _load_pulse_pg_single_roundtrip(
    *,
    win_limit: int,
    hard_cap: int,
    skip_earnings_db: bool,
) -> Optional[Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Any]]]:
    """Fetch projected watchlist window + holdings + earnings radar in ONE single PostgreSQL SQL roundtrip.

    Uses AUTOCOMMIT on a single pooled connection (zero BEGIN/ROLLBACK RTTs, zero writes).
    """
    if getattr(database.engine.dialect, "name", "") != "postgresql":
        return None
    try:
        earns_cte = (
            "earns AS (SELECT '[]'::jsonb AS earnings_json)"
            if skip_earnings_db
            else """
            radar_syms AS (
                SELECT DISTINCT sym FROM (
                    SELECT COALESCE(item->>'canonical_symbol', item->>'symbol') AS sym
                    FROM selected
                    WHERE NOT COALESCE((item->>'pending')::boolean, false)
                    UNION
                    SELECT symbol AS sym FROM portfolio_holdings WHERE quantity > 0
                ) s WHERE sym IS NOT NULL
            ),
            earns AS (
                SELECT COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'symbol', f.symbol,
                            'name', f.name,
                            'market', f.market,
                            'next_earnings_days', f.next_earnings_days,
                            'fetched_at', f.fetched_at
                        )
                    ),
                    '[]'::jsonb
                ) AS earnings_json
                FROM fundamentals_snapshots f
                WHERE f.symbol IN (SELECT sym FROM radar_syms)
            )
            """
        )
        sql_str = f"""
            WITH wl AS (
                SELECT value_json::jsonb AS doc
                FROM app_settings
                WHERE key = :wl_key
                LIMIT 1
            ),
            elems AS (
                SELECT elem, ord
                FROM wl, jsonb_array_elements(COALESCE(wl.doc->'items', '[]'::jsonb)) WITH ORDINALITY AS t(elem, ord)
            ),
            selected AS (
                SELECT
                    ord,
                    jsonb_build_object(
                        'symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'canonical_symbol', COALESCE(elem->>'canonical_symbol', elem->>'symbol'),
                        'name', COALESCE(elem->>'name', ''),
                        'market', elem->>'market',
                        'currency', elem->>'currency',
                        'market_timezone', elem->>'market_timezone',
                        'group', COALESCE(elem->>'group', ''),
                        'note', COALESCE(elem->>'note', ''),
                        'pinned', COALESCE((elem->>'pinned')::boolean, false),
                        'pending', COALESCE((elem->>'pending')::boolean, false),
                        'added_at', COALESCE(elem->>'added_at', ''),
                        'raw_code', elem->>'raw_code',
                        'resolution_status', elem->>'resolution_status',
                        'resolution_reason', elem->>'resolution_reason'
                    ) AS item
                FROM elems
                WHERE ord <= :win_end OR COALESCE((elem->>'pinned')::boolean, false)
                ORDER BY ord
                LIMIT :hard_cap
            ),
            holds AS (
                SELECT COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'symbol', symbol,
                            'quantity', quantity,
                            'avg_cost', COALESCE(avg_cost, 0)
                        )
                    ),
                    '[]'::jsonb
                ) AS holdings_json
                FROM portfolio_holdings
                WHERE quantity > 0
            ),
            {earns_cte}
            SELECT
                EXISTS(SELECT 1 FROM wl) AS row_exists,
                (SELECT count(*) FROM elems) AS total_count,
                (SELECT count(*) FROM elems WHERE COALESCE((elem->>'pending')::boolean, false)) AS pending_count,
                (SELECT doc->>'updated_at' FROM wl) AS updated_at,
                COALESCE((SELECT jsonb_agg(item ORDER BY ord) FROM selected), '[]'::jsonb)::text AS items_json,
                (SELECT holdings_json::text FROM holds) AS holdings_json,
                (SELECT earnings_json::text FROM earns) AS earnings_json
            """
        row = database.execute_pg_readonly_fetchone(
            sql_str,
            {"wl_key": WATCHLIST_ROW_KEY, "win_end": win_limit, "hard_cap": hard_cap},
        )
        if row is None:
            return None
        row_exists = bool(row[0])
        if not row_exists:
            wl_data = {
                "items": [],
                "count": 0,
                "total_count": 0,
                "loaded_count": 0,
                "next_offset": 0,
                "has_more": False,
                "pending_count": 0,
                "persisted": False,
                "updated_at": None,
            }
        else:
            total_count = int(row[1] or 0)
            pending_count = int(row[2] or 0)
            updated_at = row[3]
            raw_items = json.loads(row[4] or "[]")
            items = _normalize_raw_watchlist_entries(raw_items if isinstance(raw_items, list) else [])
            next_off = min(total_count, win_limit)
            wl_data = {
                "items": items,
                "count": total_count,
                "total_count": total_count,
                "loaded_count": len(items),
                "next_offset": next_off,
                "has_more": next_off < total_count,
                "pending_count": pending_count,
                "persisted": True,
                "updated_at": updated_at,
            }

        holdings: Dict[str, Dict[str, Any]] = {}
        for h in json.loads(row[5] or "[]"):
            try:
                canon = resolve_symbol_identity(h.get("symbol"))["canonical"]
            except InvalidSymbolError:
                canon = str(h.get("symbol") or "").upper()
            if canon:
                holdings[canon] = {
                    "symbol": canon,
                    "quantity": float(h.get("quantity") or 0.0),
                    "avg_cost": float(h.get("avg_cost") or 0.0),
                }

        active_syms = [it["canonical_symbol"] for it in wl_data["items"] if not it.get("pending")]
        radar_symbols = list(dict.fromkeys(list(holdings.keys()) + active_syms[:120]))
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            by_sym = {
                str(e.get("symbol") or ""): e
                for e in json.loads(row[6] or "[]")
                if isinstance(e, dict) and e.get("symbol")
            }
            upcoming: List[Dict[str, Any]] = []
            undisclosed: List[str] = []
            for sym in radar_symbols:
                rec = by_sym.get(sym)
                days = rec.get("next_earnings_days") if rec is not None else None
                if isinstance(days, int) and 0 <= days <= 180:
                    fetched_raw = rec.get("fetched_at")
                    as_of_iso: Optional[str] = None
                    if isinstance(fetched_raw, str) and fetched_raw:
                        as_of_iso = fetched_raw if ("+" in fetched_raw or fetched_raw.endswith("Z")) else f"{fetched_raw}+00:00"
                    upcoming.append(
                        {
                            "symbol": sym,
                            "name": rec.get("name") or sym,
                            "market": rec.get("market") or "us_equity",
                            "next_earnings_days": days,
                            "in_portfolio": sym in holdings,
                            "urgency": "HIGH" if days <= 7 else ("MEDIUM" if days <= 21 else "NORMAL"),
                            "as_of": as_of_iso,
                        }
                    )
                else:
                    undisclosed.append(sym)
            upcoming.sort(key=lambda x: x["next_earnings_days"])
            earnings_radar = {
                "upcoming": upcoming,
                "undisclosed_symbols": undisclosed,
                "undisclosed_count": len(undisclosed),
            }
        return wl_data, holdings, earnings_radar
    except Exception as exc:
        logger.debug("PostgreSQL single-roundtrip pulse bundle fallback: %s", exc)
        return None


def _load_pulse_db_bundle(
    *,
    public_only: bool,
    watchlist_limit: Optional[int],
    skip_earnings_db: bool,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Load watchlist window, holdings, and earnings radar over ONE single DB session."""
    if public_only:
        # 公开访客没有个人自选：返回空，不用 708 只系统目录冒充「我的自选」。
        wl_items: List[Dict[str, Any]] = []
        wl_data: Dict[str, Any] = {
            "items": wl_items,
            "count": 0,
            "total_count": 0,
            "loaded_count": 0,
            "next_offset": 0,
            "has_more": False,
            "pending_count": 0,
            "persisted": False,
            "updated_at": None,
        }
        holdings: Dict[str, Dict[str, Any]] = {}
        radar_symbols = [it["canonical_symbol"] for it in wl_items if not it.get("pending")][:120]
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            earnings_radar = _load_earnings_radar(radar_symbols, holdings)
        return wl_data, holdings, earnings_radar

    # Check warm full watchlist cache first
    cached_wl: Optional[Dict[str, Any]] = None
    key = _watchlist_cache_key()
    now_mono = time.monotonic()
    with _watchlist_cache_lock:
        hit = _watchlist_cache.get(key)
        if hit is not None and hit[0] > now_mono:
            cached_wl = copy.deepcopy(hit[1])

    ensure_intelligence_tables()
    ensure_market_tables()

    if cached_wl is None and getattr(database.engine.dialect, "name", "") == "postgresql":
        eff_limit = watchlist_limit if watchlist_limit is not None else PULSE_WATCHLIST_WINDOW_LIMIT
        single_res = _load_pulse_pg_single_roundtrip(
            win_limit=eff_limit,
            hard_cap=max(eff_limit, PULSE_WATCHLIST_HARD_CAP),
            skip_earnings_db=skip_earnings_db,
        )
        if single_res is not None:
            return single_res
    db = SessionLocal()
    try:
        if cached_wl is not None:
            all_items = list(cached_wl.get("items") or [])
            total_count = len(all_items)
            if watchlist_limit is not None and total_count > watchlist_limit:
                sel = all_items[:watchlist_limit]
                sel_syms = {it["canonical_symbol"] for it in sel}
                for it in all_items[watchlist_limit:]:
                    if it.get("pinned") and it["canonical_symbol"] not in sel_syms and len(sel) < PULSE_WATCHLIST_HARD_CAP:
                        sel.append(it)
                        sel_syms.add(it["canonical_symbol"])
                wl_data = {
                    "items": sel,
                    "count": total_count,
                    "total_count": total_count,
                    "loaded_count": len(sel),
                    "next_offset": min(total_count, watchlist_limit),
                    "has_more": watchlist_limit < total_count,
                    "pending_count": sum(1 for it in all_items if it.get("pending")),
                    "persisted": bool(cached_wl.get("persisted")),
                    "updated_at": cached_wl.get("updated_at"),
                }
            else:
                wl_data = {
                    "items": all_items,
                    "count": total_count,
                    "total_count": total_count,
                    "loaded_count": total_count,
                    "next_offset": total_count,
                    "has_more": False,
                    "pending_count": sum(1 for it in all_items if it.get("pending")),
                    "persisted": bool(cached_wl.get("persisted")),
                    "updated_at": cached_wl.get("updated_at"),
                }
        else:
            is_pg = getattr(database.engine.dialect, "name", "") == "postgresql"
            eff_limit = watchlist_limit if watchlist_limit is not None else (PULSE_WATCHLIST_WINDOW_LIMIT if is_pg else None)
            proj = (
                _load_watchlist_pg_projected_slice(
                    db,
                    offset=0,
                    limit=eff_limit,
                    include_pinned=True,
                    hard_cap=max(eff_limit, PULSE_WATCHLIST_HARD_CAP),
                )
                if (is_pg and eff_limit is not None)
                else None
            )
            if proj is not None:
                wl_data = proj
            else:
                items, persisted, updated_at = _load_watchlist_state(db)
                total_count = len(items)
                full_res = {
                    "items": items,
                    "count": total_count,
                    "persisted": persisted,
                    "updated_at": updated_at,
                }
                with _watchlist_cache_lock:
                    _watchlist_cache[key] = (
                        time.monotonic() + _WATCHLIST_CACHE_TTL_SECONDS,
                        copy.deepcopy(full_res),
                    )
                if eff_limit is not None and total_count > eff_limit:
                    sel = items[:eff_limit]
                    sel_syms = {it["canonical_symbol"] for it in sel}
                    for it in items[eff_limit:]:
                        if it.get("pinned") and it["canonical_symbol"] not in sel_syms and len(sel) < PULSE_WATCHLIST_HARD_CAP:
                            sel.append(it)
                            sel_syms.add(it["canonical_symbol"])
                    wl_data = {
                        "items": sel,
                        "count": total_count,
                        "total_count": total_count,
                        "loaded_count": len(sel),
                        "next_offset": min(total_count, eff_limit),
                        "has_more": eff_limit < total_count,
                        "pending_count": sum(1 for it in items if it.get("pending")),
                        "persisted": persisted,
                        "updated_at": updated_at,
                    }
                else:
                    wl_data = {
                        "items": items,
                        "count": total_count,
                        "total_count": total_count,
                        "loaded_count": total_count,
                        "next_offset": total_count,
                        "has_more": False,
                        "pending_count": sum(1 for it in items if it.get("pending")),
                        "persisted": persisted,
                        "updated_at": updated_at,
                    }

        holdings = _load_holding_map(db=db)
        active_syms = [it["canonical_symbol"] for it in wl_data["items"] if not it.get("pending")]
        radar_symbols = list(dict.fromkeys(list(holdings.keys()) + active_syms[:120]))
        if skip_earnings_db:
            earnings_radar = {
                "upcoming": [],
                "undisclosed_symbols": radar_symbols,
                "undisclosed_count": len(radar_symbols),
            }
        else:
            earnings_radar = _load_earnings_radar(radar_symbols, holdings, db=db)
        return wl_data, holdings, earnings_radar
    finally:
        db.close()


def get_workbench_pulse(
    refresh: bool = False,
    *,
    public_only: bool = False,
    watchlist_limit: Optional[int] = None,
    skip_earnings_db: bool = False,
) -> Dict[str, Any]:
    """Aggregate cross-market benchmarks, sessions, watchlist quotes, movers, and earnings radar."""
    scope = "public" if public_only else "owner"
    eng_id = id(database.engine)
    fast_cache_key = f"workbench_pulse:{scope}:{eng_id}:{watchlist_limit or 'auto'}:{int(skip_earnings_db)}"
    t_req_start = time.perf_counter()

    if not refresh:
        cached = gateway.cache.get(fast_cache_key)
        if isinstance(cached, dict):
            out = dict(cached)
            core_sessions, all_sessions = _split_workbench_sessions()
            out["sessions"] = core_sessions
            out["all_sessions"] = all_sessions
            out["cache_hit"] = True
            return out

    # 1. Start static benchmark + crypto quotes IMMEDIATELY (zero DB dependency),
    #    overlapping completely with the single-session DB bundle read.
    benchmark_syms: List[str] = [
        spec["symbol"]
        for specs in PULSE_BENCHMARKS.values()
        for spec in specs
    ]
    crypto_syms: List[str] = [spec["symbol"] for spec in CRYPTO_PULSE_BENCHMARKS]
    static_syms = list(dict.fromkeys(benchmark_syms + crypto_syms))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_static_quotes = pool.submit(
            gateway.get_quotes_batch,
            static_syms,
            force_refresh=refresh,
            max_workers=min(12, max(1, len(static_syms))),
            per_symbol_timeout=2.0,
        )
        wl_data, holdings, earnings_radar = _load_pulse_db_bundle(
            public_only=public_only,
            watchlist_limit=watchlist_limit,
            skip_earnings_db=skip_earnings_db,
        )

        wl_items = wl_data["items"]
        active_items = [it for it in wl_items if not it.get("pending")]
        pending_items = [it for it in wl_items if it.get("pending")]

        # Priority order: active holdings -> pinned items -> top watchlist items (capped at MAX_PULSE_LIVE_QUOTES)
        priority_live_syms: List[str] = []
        priority_seen = set()
        for it in active_items:
            sym = it["canonical_symbol"]
            if sym in holdings and sym not in priority_seen:
                priority_seen.add(sym)
                priority_live_syms.append(sym)
        for it in active_items:
            sym = it["canonical_symbol"]
            if it.get("pinned") and sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
                priority_seen.add(sym)
                priority_live_syms.append(sym)
        for it in active_items:
            sym = it["canonical_symbol"]
            if sym not in priority_seen and len(priority_live_syms) < MAX_PULSE_LIVE_QUOTES:
                priority_seen.add(sym)
                priority_live_syms.append(sym)

        static_set = set(static_syms)
        extra_wl_syms = [s for s in priority_live_syms if s not in static_set]
        elapsed_so_far = time.perf_counter() - t_req_start
        # Preserve snappy cold first-paint under high-RTT WAN (<=5s budget): if DB connect
        # already consumed most of the budget, bound synchronous wait while background workers
        # continue warming gateway.cache for instant subsequent SSE/deferred hydration.
        extra_timeout = 1.6 if refresh else min(1.6, max(0.25, 4.30 - elapsed_so_far))
        f_extra_quotes = (
            pool.submit(
                gateway.get_quotes_batch,
                extra_wl_syms,
                force_refresh=refresh,
                max_workers=min(16, max(1, len(extra_wl_syms))),
                per_symbol_timeout=extra_timeout,
            )
            if extra_wl_syms
            else None
        )
        batch_quotes: Dict[str, Dict[str, Any]] = dict(f_static_quotes.result())
        if f_extra_quotes is not None:
            batch_quotes.update(f_extra_quotes.result())

    markets_pulse: Dict[str, List[Dict[str, Any]]] = {}
    vix_quote: Dict[str, Any] = {}
    for region, specs in PULSE_BENCHMARKS.items():
        region_cards: List[Dict[str, Any]] = []
        for spec in specs:
            sym = spec["symbol"]
            q = batch_quotes.get(sym) or {
                "symbol": sym,
                "canonical_symbol": sym,
                "price": None,
                "change_percent": None,
                "currency": spec["unit"] if spec["unit"] in ("USD", "HKD", "CNY") else "USD",
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "updated_at": None,
            }
            if sym == "^VIX":
                vix_quote = q
            price = _usable_price(q)
            chg = _usable_change(q)
            region_cards.append(
                {
                    "symbol": sym,
                    "label": spec["label"],
                    "name": spec["name"],
                    "unit": spec["unit"],
                    "currency": q.get("currency") or (spec["unit"] if spec["unit"] in ("USD", "HKD", "CNY") else "USD"),
                    "price": price,
                    "change": q.get("change") if price is not None else None,
                    "change_percent": chg,
                    "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
                    "source": q.get("source") or "none",
                    "updated_at": q.get("updated_at"),
                }
            )
        markets_pulse[region] = region_cards

    # Phase 1 VIX honesty preserved verbatim (<14 COMPLACENT, >25 HIGH_VOLATILITY, else NORMAL; None when unavailable)
    vix_price = _usable_price(vix_quote)
    vix_available = vix_price is not None
    if vix_available:
        if vix_price > 25.0:
            market_regime: Optional[str] = "HIGH_VOLATILITY"
        elif vix_price < 14.0:
            market_regime = "COMPLACENT"
        else:
            market_regime = "NORMAL"
    else:
        market_regime = None

    # 2. Personal watchlist live quotes (reusing concurrent batch results + instant cached/deferred catalog passthrough)
    live_quotes_map: Dict[str, Dict[str, Any]] = {
        sym: batch_quotes[sym]
        for sym in priority_live_syms
        if sym in batch_quotes
    }

    watchlist_quotes: List[Dict[str, Any]] = []
    movers: List[Dict[str, Any]] = []
    for item in wl_items:
        sym = item["canonical_symbol"]
        if item.get("pending"):
            watchlist_quotes.append(
                {
                    **item,
                    "price": None,
                    "change": None,
                    "change_percent": None,
                    "volume": None,
                    "pe_ratio": None,
                    "market_cap": None,
                    "quality_status": QualityStatus.UNAVAILABLE,
                    "quote_deferred": True,
                    "source": "pending_resolution",
                    "updated_at": None,
                    "in_portfolio": False,
                    "holding_quantity": 0.0,
                }
            )
            continue
        q = live_quotes_map.get(sym)
        quote_deferred = False
        if q is None:
            cached_q = gateway.cache.get(f"quote:{sym}")
            if isinstance(cached_q, dict):
                q = cached_q
            else:
                quote_deferred = True
                q = {
                    "symbol": sym,
                    "canonical_symbol": sym,
                    "name": item.get("name") or _DEFAULT_NAME_BY_SYMBOL.get(sym, sym),
                    "price": None,
                    "change_percent": None,
                    "currency": item["currency"],
                    "market": item["market"],
                    "quality_status": "DEFERRED",
                    "source": "watchlist_catalog",
                    "updated_at": None,
                }
        price = _usable_price(q)
        chg = _usable_change(q)
        holding = holdings.get(sym)
        row = {
            **item,
            "name": q.get("name") or item.get("name") or _DEFAULT_NAME_BY_SYMBOL.get(sym, sym),
            "price": price,
            "change": q.get("change") if price is not None else None,
            "change_percent": chg,
            "volume": q.get("volume") if price is not None else None,
            "pe_ratio": q.get("pe_ratio") if price is not None else None,
            "market_cap": q.get("market_cap") if price is not None else None,
            "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
            "quote_deferred": quote_deferred,
            "source": q.get("source") or "none",
            "updated_at": q.get("updated_at"),
            "in_portfolio": holding is not None,
            "holding_quantity": holding["quantity"] if holding else 0.0,
        }
        watchlist_quotes.append(row)

        if price is not None and chg is not None and abs(chg) >= 3.0:
            movers.append(
                {
                    "symbol": sym,
                    "name": row["name"],
                    "market": row["market"],
                    "currency": row["currency"],
                    "price": price,
                    "change_percent": chg,
                    "direction": "UP" if chg > 0 else "DOWN",
                    "reason": f"日内显著{'上涨' if chg > 0 else '下跌'} {chg:+.2f}%",
                    "in_portfolio": row["in_portfolio"],
                    "quality_status": row["quality_status"],
                }
            )

    movers.sort(key=lambda m: abs(m["change_percent"]), reverse=True)

    crypto_cards: List[Dict[str, Any]] = []
    for spec in CRYPTO_PULSE_BENCHMARKS:
        sym = spec["symbol"]
        q = batch_quotes.get(sym) or {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": None,
            "change_percent": None,
            "currency": "USD",
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "updated_at": None,
        }
        price = _usable_price(q)
        chg = _usable_change(q)
        crypto_cards.append(
            {
                "symbol": sym,
                "label": spec["label"],
                "name": spec["name"],
                "unit": spec["unit"],
                "currency": q.get("currency") or "USD",
                "price": price,
                "change": q.get("change") if price is not None else None,
                "change_percent": chg,
                "quality_status": q.get("quality_status") or QualityStatus.UNAVAILABLE,
                "source": q.get("source") or "none",
                "updated_at": q.get("updated_at"),
            }
        )

    total_wl_count = int(wl_data.get("total_count", wl_data.get("count", len(watchlist_quotes))))
    total_pending_count = int(wl_data.get("pending_count", len(pending_items)))
    next_wl_offset = int(wl_data.get("next_offset", len(watchlist_quotes)))
    has_more_wl = bool(wl_data.get("has_more", next_wl_offset < total_wl_count))
    core_sessions, all_sessions = _split_workbench_sessions()
    payload = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "cache_hit": False,
        "sessions": core_sessions,
        "all_sessions": all_sessions,
        "vix_available": vix_available,
        "vix_level": vix_price,
        "market_regime": market_regime,
        "markets": markets_pulse,
        "crypto_pulse": crypto_cards,
        "watchlist": {
            "items": watchlist_quotes,
            "count": total_wl_count,
            "total_count": total_wl_count,
            "loaded_count": len(watchlist_quotes),
            "next_offset": next_wl_offset,
            "has_more": has_more_wl,
            "pending_count": total_pending_count,
            "persisted": wl_data["persisted"],
            "updated_at": wl_data["updated_at"],
        },
        "movers": movers[:8],
        "earnings_radar": earnings_radar,
    }
    gateway.cache.set(fast_cache_key, payload, ttl_seconds=60)
    return payload
