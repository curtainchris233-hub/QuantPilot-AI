import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from config import settings
from data_gateway.gateway import gateway
from data_gateway.faults import describe_provider_health
from data_gateway.quality import QualityStatus
from data_gateway.symbols import (
    SUPPORT_INVALID,
    SUPPORT_NEEDS_OPTION,
    SUPPORT_SUPPORTED,
    SUPPORT_UNRESOLVED,
    SUPPORT_UNSUPPORTED,
    InvalidSymbolError,
    classify_instrument,
    has_disallowed_control_or_whitespace,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_market_tables
from models.market import DataSourceHealth
from schemas.market import (
    BarItem,
    DataQualityAuditResponse,
    DataSourceHealthItem,
    DatasetImportResponse,
    FundamentalsResponse,
    FxRatesResponse,
    MacroCalendarResponse,
    MacroRatesResponse,
    MarketOverviewResponse,
    MarketRegimeResponse,
    MarketSnapshotResponse,
    MarketSyncResponse,
    MarketTemperatureResponse,
    OptionsWallResponse,
    ProviderCatalogResponse,
    QuoteResponse,
    SectorHeatmapResponse,
    SrAnchorsResponse,
    SymbolGuardsResponse,
)
from security.local_auth import QuantPilotHttpError

router = APIRouter(prefix="/api/market", tags=["Market Data"])
logger = logging.getLogger(__name__)


def _invalid_symbol_http(exc: InvalidSymbolError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_SYMBOL", "message": str(exc)},
    )


def _instrument_gate_http(classification: Dict[str, str]) -> HTTPException:
    status = classification.get("support_status") or SUPPORT_UNRESOLVED
    reason = classification.get("reason_zh") or "当前标的未通过行情身份门禁。"
    status_code = 400 if status == SUPPORT_INVALID else 422
    if status == SUPPORT_NEEDS_OPTION:
        code = "PERMISSION_MISSING"
    elif status == SUPPORT_UNRESOLVED:
        code = "UNRESOLVED"
    elif status == SUPPORT_INVALID:
        code = "INVALID_SYMBOL"
    else:
        code = "UNSUPPORTED"
    return HTTPException(
        status_code=status_code,
        detail={
            "code": code,
            "message": reason,
            "reason_zh": reason,
            "support_status": status,
            "instrument_type": classification.get("instrument_type") or "unknown",
            "symbol": classification.get("input") or "",
            "canonical_symbol": classification.get("canonical") or "",
        },
    )


def _require_supported_instrument(symbol: str) -> Dict[str, str]:
    """Return a provider-routable identity or reject before any network request."""
    classification = classify_instrument(symbol)
    if classification.get("support_status") != SUPPORT_SUPPORTED:
        raise _instrument_gate_http(classification)
    canonical = str(classification.get("canonical") or "").strip()
    if not canonical:
        classification = {
            **classification,
            "support_status": SUPPORT_UNRESOLVED,
            "reason_zh": "标的分类成功但缺少规范代码，无法建立行情路由。",
        }
        raise _instrument_gate_http(classification)
    try:
        resolve_symbol_identity(canonical)
    except InvalidSymbolError:
        classification = {
            **classification,
            "support_status": SUPPORT_UNSUPPORTED,
            "reason_zh": "该指数引用仅用于目录展示，当前行情路由尚不能解析。",
        }
        raise _instrument_gate_http(classification)
    return classification


def _unavailable_batch_quote(symbol: str) -> Dict[str, Any]:
    """Keep a valid batch request successful when one gateway lookup fails unexpectedly."""
    classification = _require_supported_instrument(symbol)
    canonical = classification["canonical"]
    return {
        "symbol": classification["input"],
        "canonical_symbol": canonical,
        "name": canonical,
        "exchange": classification.get("venue"),
        "currency": classification.get("currency"),
        "market": classification.get("market_code"),
        "market_timezone": classification.get("timezone"),
        "price": None,
        "change": None,
        "change_percent": None,
        "open": None,
        "high": None,
        "low": None,
        "previous_close": None,
        "volume": None,
        "quality_status": QualityStatus.UNAVAILABLE,
        "source": "none",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "fallback_chain_tried": ["gateway_exception"],
        "cache_hit": False,
        "error": "Quote lookup failed temporarily; retry later.",
    }


def _safe_batch_quote(symbol: str) -> Dict[str, Any]:
    try:
        return gateway.get_quote(symbol)
    except Exception as exc:
        logger.warning("Batch quote lookup failed for %s: %s", symbol, exc)
        return _unavailable_batch_quote(symbol)


@router.get(
    "/overview",
    response_model=MarketOverviewResponse,
    response_model_exclude_unset=True,
)
def get_market_overview():
    """
    Get top global market indices (SPY, QQQ, DIA, ^VIX) and sentiment regime.
    """
    return gateway.get_market_overview()


@router.get(
    "/quote/{symbol}",
    response_model=QuoteResponse,
    response_model_exclude_unset=True,
)
def get_quote(symbol: str, refresh: bool = False):
    """
    Get real-time / delayed quote with quality status and source provenance.
    """
    classification = _require_supported_instrument(symbol)
    canonical = classification["canonical"]
    try:
        quote = gateway.get_quote(canonical, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)

    if quote.get("quality_status") == QualityStatus.UNAVAILABLE and (quote.get("price") or 0) <= 0:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "QUOTE_UNAVAILABLE",
                "message": f"Market quote unavailable for {canonical}",
            },
        )
    return quote


@router.get(
    "/quotes",
    response_model=List[QuoteResponse],
    response_model_exclude_unset=True,
)
def get_batch_quotes(symbols: Optional[str] = Query(None, description="Comma-separated symbols")):
    """
    Get batch quotes for stock ticker ribbon or watchlist.
    Validates every requested symbol up front and returns UNAVAILABLE items cleanly
    for valid symbols whose upstream providers are currently unreachable.
    """
    if symbols is None:
        from runtime_config import get_runtime_config
        symbol_list = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)
    else:
        if has_disallowed_control_or_whitespace(symbols):
            raise _invalid_symbol_http(
                InvalidSymbolError(
                    "Invalid control or whitespace character in symbols parameter."
                )
            )
        raw_tokens = [tok for part in symbols.split(",") if (tok := part.strip(" "))]
        if not raw_tokens:
            raise _invalid_symbol_http(
                InvalidSymbolError("At least one valid symbol is required.")
            )
        symbol_list = [
            _require_supported_instrument(tok)["canonical"]
            for tok in raw_tokens
        ]

    if symbols is None:
        symbol_list = [
            _require_supported_instrument(tok)["canonical"]
            for tok in symbol_list
        ]

    if len(symbol_list) > 60:
        symbol_list = symbol_list[:60]

    if len(symbol_list) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=min(8, len(symbol_list))) as pool:
            return list(pool.map(_safe_batch_quote, symbol_list))

    results = []
    for sym in symbol_list:
        results.append(_safe_batch_quote(sym))
    return results


@router.get(
    "/bars/{symbol}",
    response_model=List[BarItem],
    response_model_exclude_unset=True,
)
def get_bars(
    symbol: str,
    period: str = Query("1y", description="5d, 1mo, 3mo, 6mo, 1y, 2y, 3y, 5y"),
    interval: str = Query("1d", description="1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"),
):
    """
    Get historical OHLCV bars for candlestick charts and quantitative calculation.
    Preserves bare Bar[] response shape (H3).
    """
    classification = _require_supported_instrument(symbol)
    canonical = classification["canonical"]
    try:
        bars = gateway.get_historical_bars(canonical, period=period, interval=interval)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )

    if not bars:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "BARS_UNAVAILABLE",
                "message": f"Historical bars unavailable for {canonical}",
            },
        )
    return bars


@router.get(
    "/fundamentals/{symbol}",
    response_model=FundamentalsResponse,
    response_model_exclude_unset=True,
)
def get_fundamentals(
    symbol: str,
    refresh: bool = False,
    as_of_utc: Optional[str] = Query(
        None,
        description="Optional point-in-time UTC cutoff (ISO-8601) excluding later-disclosed filings",
    ),
):
    """
    Get real financial fundamental metrics snapshot (22 nullable fields) with provenance & PIT guard.
    """
    from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard

    canonical = _require_supported_instrument(symbol)["canonical"]
    try:
        if as_of_utc is not None:
            try:
                snapshot = gateway.get_fundamentals(
                    canonical, force_refresh=refresh, as_of_utc=as_of_utc
                )
            except TypeError:
                snapshot = gateway.get_fundamentals(canonical, force_refresh=refresh)
            snapshot = apply_fundamentals_pit_guard(snapshot, as_of_utc=as_of_utc)
        else:
            snapshot = gateway.get_fundamentals(canonical, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )

    prov = snapshot.get("provenance") or {}
    if prov.get("quality_status") == QualityStatus.UNAVAILABLE:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "FUNDAMENTALS_UNAVAILABLE",
                "message": f"Fundamental data unavailable for {canonical}",
                "fallback_chain_tried": prov.get("fallback_chain_tried", []),
            },
        )
    from scoring.financial_semantics import pe_semantics

    snapshot = dict(snapshot)
    snapshot.update(
        pe_semantics(
            snapshot.get("pe_ttm"),
            net_income=snapshot.get("net_income"),
            asset_class=snapshot.get("asset_class") or snapshot.get("market"),
        )
    )
    if not snapshot.get("pe_ttm_applicable"):
        snapshot["pe_ttm_raw"] = snapshot.get("pe_ttm_raw", snapshot.get("pe_ttm"))
        snapshot["pe_ttm"] = None
    return snapshot


@router.get(
    "/status",
    response_model=List[DataSourceHealthItem],
    response_model_exclude_unset=True,
)
def get_data_health():
    """
    Get data source health monitoring statistics.
    """
    ensure_market_tables()
    db = SessionLocal()
    try:
        records = (
            db.query(DataSourceHealth)
            .order_by(DataSourceHealth.source_name.asc())
            .all()
        )
        live_providers = (gateway.resilience.snapshot() or {}).get("providers") or {}
        out = []
        for r in records:
            last_sync = r.last_sync_at.isoformat() if r.last_sync_at else None
            base = describe_provider_health(
                source=r.source_name,
                status=r.status,
                details=r.details,
                error_count=r.error_count,
                last_sync=last_sync,
                live_state=(
                    live_providers.get(r.source_name)
                    if isinstance(live_providers, dict)
                    else None
                ),
            )
            base["latency_ms"] = r.latency_ms
            base["last_sync"] = last_sync
            out.append(base)
        return out
    finally:
        db.close()


@router.get(
    "/macro",
    response_model=MacroRatesResponse,
    response_model_exclude_unset=True,
)
def get_macro_rates(refresh: bool = Query(False, description="Force refresh Fed H.15 yield curve & SOFR")):
    """
    Authoritative Federal Reserve H.15 US Treasury Yield Curve (3M-30Y, 10Y-2Y spread)
    and NY Fed SOFR field definitions, subject to the registered data-access policy.
    """
    return gateway.get_macro_rates(force_refresh=refresh)


@router.get(
    "/providers/catalog",
    response_model=ProviderCatalogResponse,
    response_model_exclude_unset=True,
)
def get_market_providers_catalog():
    """
    Provider transport catalog with policy-backed authorization plus last-observed
    connectivity telemetry. Connectivity does not imply data-use or display rights.
    """
    return gateway.get_provider_catalog_with_health()


_SECTOR_BENCHMARKS = [
    {"symbol": "XLK", "name": "科技", "en_name": "Technology"},
    {"symbol": "XLC", "name": "通信", "en_name": "Communication"},
    {"symbol": "XLI", "name": "工业", "en_name": "Industrials"},
    {"symbol": "XLV", "name": "医疗保健", "en_name": "Health Care"},
    {"symbol": "XLF", "name": "金融", "en_name": "Financials"},
    {"symbol": "XLE", "name": "能源", "en_name": "Energy"},
    {"symbol": "XLB", "name": "原材料", "en_name": "Materials"},
    {"symbol": "XLY", "name": "可选消费", "en_name": "Consumer Disc."},
]


@router.get(
    "/sectors",
    response_model=SectorHeatmapResponse,
    response_model_exclude_unset=True,
)
def get_sector_heatmap(
    period: str = Query("1d", description="1d | 5d | 1m"),
    refresh: bool = Query(False, description="Force refresh underlying sector ETF quotes"),
):
    """
    Real equal-weight US sector ETF heatmap backed by SPDR sector ETFs (XLK..XLY).
    Never fabricates returns: unavailable feeds return `available=False` and `change_percent=None`.
    """
    from datetime import datetime, timezone

    norm_period = (period or "1d").strip().lower()
    if norm_period not in {"1d", "5d", "1m"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": "period must be one of: 1d, 5d, 1m"},
        )

    from concurrent.futures import ThreadPoolExecutor
    import os

    lookback_bars = 5 if norm_period == "5d" else (21 if norm_period == "1m" else 1)
    bar_period = "1mo" if norm_period == "5d" else "3mo"

    def _eval_sector(meta: Dict[str, str]) -> Dict[str, Any]:
        sym = meta["symbol"]
        try:
            if norm_period == "1d":
                q = gateway.get_quote(sym, force_refresh=refresh)
                quality = q.get("quality_status") or QualityStatus.UNAVAILABLE
                price = q.get("price")
                usable = quality != QualityStatus.UNAVAILABLE and isinstance(price, (int, float)) and price > 0
                raw_chg = q.get("change_percent") if usable else None
                chg_pct = round(float(raw_chg), 2) if isinstance(raw_chg, (int, float)) else None
                return {
                    "symbol": sym,
                    "name": meta["name"],
                    "en_name": meta["en_name"],
                    "price": round(float(price), 2) if usable and price is not None else None,
                    "change_percent": chg_pct,
                    "quality_status": quality,
                    "source": q.get("source"),
                    "as_of": q.get("updated_at"),
                    "available": usable and chg_pct is not None,
                }

            if "get_historical_bars" in getattr(gateway, "__dict__", {}) and "get_bars_with_provenance" not in getattr(
                gateway, "__dict__", {}
            ):
                bars, bar_prov = (gateway.get_historical_bars(sym, period=bar_period, interval="1d") or [], {})
            elif hasattr(gateway, "get_bars_with_provenance"):
                bars, bar_prov = gateway.get_bars_with_provenance(
                    sym, period=bar_period, interval="1d", force_refresh=refresh
                )
            else:
                bars, bar_prov = (gateway.get_historical_bars(sym, period=bar_period, interval="1d") or [], {})
            valid_bars = [
                b
                for b in (bars or [])
                if isinstance(b, dict) and isinstance(b.get("close"), (int, float)) and float(b["close"]) > 0
            ]
            if len(valid_bars) >= 2:
                idx = -(lookback_bars + 1) if len(valid_bars) > lookback_bars else 0
                base = float(valid_bars[idx]["close"])
                last = float(valid_bars[-1]["close"])
                chg_pct = round(((last - base) / base) * 100.0, 2) if base > 0 else None
                return {
                    "symbol": sym,
                    "name": meta["name"],
                    "en_name": meta["en_name"],
                    "price": round(last, 2),
                    "change_percent": chg_pct,
                    "quality_status": bar_prov.get("quality_status") or QualityStatus.EOD,
                    "source": bar_prov.get("source") or "historical_bars",
                    "as_of": str(valid_bars[-1].get("date") or ""),
                    "bars_used": min(lookback_bars, len(valid_bars) - 1),
                    "available": chg_pct is not None,
                }

            return {
                "symbol": sym,
                "name": meta["name"],
                "en_name": meta["en_name"],
                "price": None,
                "change_percent": None,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": None,
                "as_of": None,
                "available": False,
            }
        except Exception:
            return {
                "symbol": sym,
                "name": meta["name"],
                "en_name": meta["en_name"],
                "price": None,
                "change_percent": None,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": None,
                "as_of": None,
                "available": False,
            }

    if not os.environ.get("PYTEST_CURRENT_TEST"):
        with ThreadPoolExecutor(max_workers=4) as pool:
            items = list(pool.map(_eval_sector, _SECTOR_BENCHMARKS))
    else:
        items = [_eval_sector(m) for m in _SECTOR_BENCHMARKS]

    return {
        "period": norm_period,
        "basis": "US SPDR Sector ETFs (等权重矩阵，无虚构市值面积)",
        "as_of": datetime.now(timezone.utc).isoformat(),
        "items": items,
    }


@router.get(
    "/regime",
    response_model=MarketRegimeResponse,
    response_model_exclude_unset=True,
)
def get_market_regime(
    refresh: bool = Query(False, description="Force refresh VIX term structure, liquidity & macro calendar"),
):
    """
    Aggregated market regime snapshot:
    - VIX term-structure state machine (^VIX / ^VIX3M / ^VXN / ^VVIX)
    - Cross-market liquidity 3-factor stress (HYG/IEF, DXY/UUP, USD/JPY)
    - Defensive-flight divergence (spot regular hours / futures proxy off-hours)
    - Tier-1 US macro calendar 15-minute blackout status
    """
    from services.market_regime import get_full_market_regime

    return get_full_market_regime(force_refresh=refresh)


@router.get(
    "/options/{symbol}",
    response_model=OptionsWallResponse,
    response_model_exclude_unset=True,
)
def get_symbol_options_wall(
    symbol: str,
    refresh: bool = Query(False, description="Force refresh options chain cache"),
):
    """
    US equity/ETF options anomaly wall, directional dollar PCR, ATM IV & weekly Expected Move.
    Non-US markets gracefully return `supported: false` without error noise.
    """
    from services.options_wall import get_options_wall

    classification = _require_supported_instrument(symbol)
    canonical = classification["canonical"]
    try:
        spot: Optional[float] = None
        if (
            classification.get("market_code") == "US"
            and classification.get("instrument_type") in {"equity", "etf"}
        ):
            try:
                q = gateway.get_quote(canonical, force_refresh=False)
                px = q.get("price")
                if isinstance(px, (int, float)) and px > 0 and q.get("quality_status") != QualityStatus.UNAVAILABLE:
                    spot = float(px)
            except Exception:
                spot = None
        return get_options_wall(canonical, spot_price=spot, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/macro-calendar",
    response_model=MacroCalendarResponse,
    response_model_exclude_unset=True,
)
def get_us_macro_calendar(
    refresh: bool = Query(False, description="Force refresh Tier-1 US macro calendar"),
):
    """
    Weekly Tier-1 US macro releases (CPI / Core CPI / PPI / PCE / NFP / FOMC)
    and real-time 15-minute anti-whipsaw blackout evaluation.
    """
    from services.macro_calendar import get_macro_calendar_snapshot

    return get_macro_calendar_snapshot(force_refresh=refresh)


@router.get(
    "/guards/{symbol}",
    response_model=SymbolGuardsResponse,
    response_model_exclude_unset=True,
)
def get_symbol_guards(symbol: str):
    """
    Single-stock defensive guard status across all markets:
    - ATR-adaptive crash halt & 3-day anti-knife-catching cooldown
    - Stock split / reverse-split anomaly & self-healing provenance
    """
    from services.market_regime import evaluate_crash_halt

    classification = _require_supported_instrument(symbol)
    try:
        canonical = classification["canonical"]
        ident = resolve_symbol_identity(canonical)
        bars, bar_prov = gateway.get_bars_with_provenance(
            canonical, period="1mo", interval="1d", force_refresh=False
        )
        quote: Dict[str, Any] = {}
        try:
            quote = gateway.get_quote(canonical, force_refresh=False) or {}
        except Exception:
            quote = {}
        px = quote.get("price")
        chg = quote.get("change_percent")
        hi = quote.get("high")
        crash_halt = evaluate_crash_halt(
            canonical,
            bars,
            live_price=float(px) if isinstance(px, (int, float)) and px > 0 else None,
            live_change_pct=float(chg) if isinstance(chg, (int, float)) else None,
            intraday_high=float(hi) if isinstance(hi, (int, float)) and hi > 0 else None,
        )
        return {
            "symbol": canonical,
            "market": ident["market"],
            "crash_halt": crash_halt,
            "split_guard": (bar_prov or {}).get("split_guard"),
        }
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/sr-anchors/{symbol}",
    response_model=SrAnchorsResponse,
    response_model_exclude_unset=True,
)
def get_symbol_sr_anchors(
    symbol: str,
    refresh: bool = Query(False, description="Force recompute daily static S/R anchors"),
):
    """
    Daily static-locked S1/S2/R1/R2 chip & structure anchors with 5-state S/R polarity flip
    and macro VIX / crash-halt bottom suppression. Never drifts intraday with spot ticks.
    """
    from services.sr_anchor import get_or_lock_daily_sr_anchors

    try:
        return get_or_lock_daily_sr_anchors(symbol, force_recompute=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/temperature",
    response_model=MarketTemperatureResponse,
    response_model_exclude_unset=True,
)
def get_market_temperature(
    refresh: bool = Query(False, description="Force refresh NQ=F/ES=F sentinel & 4D thermometer"),
):
    """
    24H Index-Futures Lead Sentinel (NQ=F / ES=F) + Pure-US-Equity 4D Bubble/Bottom Thermometer.
    Strictly excludes Crypto, Commodities, Bonds, and Inverse/Volatility ETFs (0.0 contamination).
    """
    from services.market_temperature import get_market_temperature_snapshot

    return get_market_temperature_snapshot(force_refresh=refresh)


@router.get(
    "/fx-rates",
    response_model=FxRatesResponse,
    response_model_exclude_unset=True,
)
def get_market_fx_rates(
    base: str = Query("CNY", description="Target display base currency: CNY | USD | HKD"),
    refresh: bool = Query(False, description="Force refresh live FX rates"),
):
    """Return cross-currency conversion matrix (`CNY`, `USD`, `HKD`, `USDT`) with explicit FX provenance."""
    from services.fx_rates import get_fx_matrix_response

    return get_fx_matrix_response(base=base, force_refresh=refresh)


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-Sent Events (SSE) market quote burst stream",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def stream_market_quotes(
    request: Request,
    symbols: Optional[str] = Query(None, description="Comma-separated symbols (max 12)"),
    interval: float = Query(4.0, ge=0.05, le=15.0, description="Seconds between SSE quote bursts"),
    max_events: int = Query(6, ge=1, le=12, description="Max events per bounded serverless stream burst"),
):
    """Lightweight serverless-safe Server-Sent Events (SSE) quote stream.

    Streams up to ``max_events`` quote bursts (~24s default) and closes cleanly with
    ``event: end`` so browser ``EventSource`` reconnects without hitting Vercel / BFF
    gateway idle timeouts.
    """
    import asyncio
    import json
    from datetime import datetime, timezone

    if symbols is None:
        from runtime_config import get_runtime_config

        raw_list = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)[:8]
    else:
        if has_disallowed_control_or_whitespace(symbols):
            raise _invalid_symbol_http(
                InvalidSymbolError("Invalid control or whitespace character in symbols parameter.")
            )
        raw_list = [tok for part in symbols.split(",") if (tok := part.strip(" "))]
        if not raw_list:
            raise _invalid_symbol_http(InvalidSymbolError("At least one valid symbol is required."))
        if len(raw_list) > 12:
            raise HTTPException(
                status_code=400,
                detail={"code": "TOO_MANY_SYMBOLS", "message": "SSE 实时流单连接最多支持 12 只标的。"},
            )

    canonical_list: List[str] = []
    seen = set()
    for tok in raw_list:
        canon = _require_supported_instrument(tok)["canonical"]
        if canon not in seen:
            seen.add(canon)
            canonical_list.append(canon)

    def _collect_batch() -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for sym in canonical_list:
            try:
                out.append(gateway.get_quote(sym))
            except Exception:
                out.append({"symbol": sym, "price": None, "quality_status": QualityStatus.UNAVAILABLE})
        return out

    async def _event_generator():
        yield f"retry: {max(2000, int(interval * 1000))}\n\n"
        for seq in range(1, max_events + 1):
            if await request.is_disconnected():
                break
            quotes = await asyncio.to_thread(_collect_batch)
            payload = {
                "seq": seq,
                "max_events": max_events,
                "as_of": datetime.now(timezone.utc).isoformat(),
                "quotes": quotes,
            }
            yield f"event: quotes\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if seq < max_events:
                if await request.is_disconnected():
                    break
                await asyncio.sleep(interval)
        end_payload = {"reason": "burst_complete", "events_sent": max_events}
        yield f"event: end\ndata: {json.dumps(end_payload)}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/snapshots/{symbol}",
    response_model=MarketSnapshotResponse,
    response_model_exclude_unset=True,
)
def get_market_snapshot(
    request: Request,
    symbol: str,
    interval: str = Query("1d", description="1d | 1h | 60m | 4h | 240m | 1wk | 1mo"),
    adjustment: str = Query("raw", description="raw | unadjusted | qfq | hfq | adjusted"),
    period: Optional[str] = Query(None, description="Lookback window when cold or refresh=true"),
    start: Optional[str] = Query(None, description="Optional ISO start date/timestamp"),
    end: Optional[str] = Query(None, description="Optional ISO end date/timestamp"),
    source_id: Optional[str] = Query(None, description="Optional source_id filter"),
    quote_currency: Optional[str] = Query(None, description="Optional quote_currency assertion"),
    dataset_version: Optional[str] = Query(None, description="Optional frozen dataset_version"),
    snapshot_id: Optional[str] = Query(None, description="Optional frozen snapshot_id"),
    refresh: bool = Query(False, description="Force upstream refresh"),
):
    """Read-through local float64 Parquet + DuckDB market snapshot with 18-field BarIdentity (D03 / E03 / A07)."""
    from storage.local_market_store import BarIdentityMismatchError, InvalidSnapshotQueryError

    clean_src = source_id.strip() if isinstance(source_id, str) and source_id.strip() else None
    can_access_private_data = bool(getattr(request.state, "can_access_private_data", False))
    if clean_src == "USER_IMPORTED" and not can_access_private_data:
        raise QuantPilotHttpError(
            status_code=403,
            code="ADMIN_ROLE_REQUIRED",
            detail="ADMIN_ROLE_REQUIRED",
        )

    canonical = _require_supported_instrument(symbol)["canonical"]
    try:
        snap = gateway.get_or_fetch_market_snapshot(
            canonical,
            interval=interval,
            adjustment=adjustment,
            period=period,
            start=start,
            end=end,
            source_id=clean_src,
            quote_currency=quote_currency,
            dataset_version=dataset_version,
            snapshot_id=snapshot_id,
            refresh=refresh,
            allow_user_imported=can_access_private_data,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except BarIdentityMismatchError:
        raise QuantPilotHttpError(
            status_code=422,
            code="BAR_IDENTITY_MISMATCH",
            detail="BAR_IDENTITY_MISMATCH",
        )
    except (InvalidSnapshotQueryError, ValueError) as exc:
        raise QuantPilotHttpError(
            status_code=400,
            code="INVALID_PARAMETER",
            detail=str(exc),
        )

    if snap is None:
        raise QuantPilotHttpError(
            status_code=404,
            code="SNAPSHOT_UNAVAILABLE",
            detail=f"Market snapshot unavailable for {canonical}",
        )
    return snap


@router.post(
    "/datasets/import",
    response_model=DatasetImportResponse,
    response_model_exclude_unset=True,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["symbol", "file"],
                        "properties": {
                            "symbol": {"type": "string"},
                            "market": {"type": "string"},
                            "interval": {"type": "string", "default": "1d"},
                            "adjustment": {"type": "string", "default": "raw"},
                            "quote_currency": {"type": "string"},
                            "exchange_timezone": {"type": "string"},
                            "format": {"type": "string", "enum": ["csv", "parquet"], "default": "csv"},
                            "file": {"type": "string", "format": "binary"},
                        },
                    }
                },
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["symbol"],
                        "properties": {
                            "symbol": {"type": "string"},
                            "market": {"type": "string"},
                            "interval": {"type": "string", "default": "1d"},
                            "adjustment": {"type": "string", "default": "raw"},
                            "quote_currency": {"type": "string"},
                            "exchange_timezone": {"type": "string"},
                            "format": {"type": "string", "enum": ["csv", "parquet"], "default": "csv"},
                            "content": {"type": "string"},
                            "content_base64": {"type": "string"},
                        },
                    }
                },
            },
        }
    },
)
async def import_market_dataset(request: Request):
    """Import and validate a local CSV or Parquet research dataset tagged USER_IMPORTED (F11)."""
    import base64
    from storage.local_market_store import (
        BarIdentityMismatchError,
        InvalidDatasetSchemaError,
        local_market_store,
    )

    content_type = (request.headers.get("content-type") or "").lower()
    raw_bytes = b""
    symbol = ""
    market: Optional[str] = None
    interval = "1d"
    adjustment = "raw"
    quote_currency: Optional[str] = None
    exchange_timezone: Optional[str] = None
    fmt = "csv"

    if "multipart/form-data" in content_type:
        form = await request.form()
        symbol = str(form.get("symbol") or "").strip()
        market = str(form.get("market") or "").strip() or None
        interval = str(form.get("interval") or "1d").strip()
        adjustment = str(form.get("adjustment") or "raw").strip()
        quote_currency = str(form.get("quote_currency") or "").strip() or None
        exchange_timezone = str(form.get("exchange_timezone") or "").strip() or None
        fmt_raw = str(form.get("format") or "").strip().lower()
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            if not fmt_raw:
                fname = str(getattr(upload, "filename", "") or "").lower()
                fmt = "parquet" if fname.endswith((".parquet", ".pq")) else "csv"
            else:
                fmt = fmt_raw
        else:
            fmt = fmt_raw or "csv"
            txt = form.get("content") or form.get("csv_content") or ""
            raw_bytes = txt.encode("utf-8") if isinstance(txt, str) else bytes(txt)
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_DATASET_SCHEMA",
                detail="INVALID_DATASET_SCHEMA",
                extra={"errors": [f"Malformed JSON request body: {exc}"]},
            )
        if not isinstance(body, dict):
            raise QuantPilotHttpError(
                status_code=422,
                code="INVALID_DATASET_SCHEMA",
                detail="INVALID_DATASET_SCHEMA",
                extra={"errors": ["JSON body must be an object"]},
            )
        symbol = str(body.get("symbol") or "").strip()
        market = str(body.get("market") or "").strip() or None
        interval = str(body.get("interval") or "1d").strip()
        adjustment = str(body.get("adjustment") or "raw").strip()
        quote_currency = str(body.get("quote_currency") or "").strip() or None
        exchange_timezone = str(body.get("exchange_timezone") or "").strip() or None
        fmt = str(body.get("format") or "csv").strip().lower()
        b64 = body.get("content_base64") or body.get("parquet_base64")
        if isinstance(b64, str) and b64.strip():
            try:
                raw_bytes = base64.b64decode(b64.strip(), validate=True)
            except Exception as exc:
                raise QuantPilotHttpError(
                    status_code=422,
                    code="INVALID_DATASET_SCHEMA",
                    detail="INVALID_DATASET_SCHEMA",
                    extra={"errors": [f"Invalid base64 payload: {exc}"]},
                )
        else:
            txt = body.get("content") or body.get("csv_content") or body.get("csv_text") or ""
            raw_bytes = txt.encode("utf-8") if isinstance(txt, str) else b""

    if not symbol:
        raise QuantPilotHttpError(
            status_code=400,
            code="INVALID_SYMBOL",
            detail="Missing symbol for dataset import",
        )

    try:
        return local_market_store.import_dataset_bytes(
            symbol=symbol,
            raw_bytes=raw_bytes,
            fmt=fmt,
            market=market,
            interval=interval,
            adjustment=adjustment,
            quote_currency=quote_currency,
            exchange_timezone=exchange_timezone,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except BarIdentityMismatchError:
        raise QuantPilotHttpError(
            status_code=422,
            code="BAR_IDENTITY_MISMATCH",
            detail="BAR_IDENTITY_MISMATCH",
        )
    except InvalidDatasetSchemaError as exc:
        raise QuantPilotHttpError(
            status_code=422,
            code="INVALID_DATASET_SCHEMA",
            detail="INVALID_DATASET_SCHEMA",
            extra={"errors": exc.errors},
        )


@router.get(
    "/datasets/export",
    response_class=Response,
    responses={
        200: {
            "description": "Exported CSV or float64 Parquet dataset bytes",
            "content": {
                "text/csv": {"schema": {"type": "string"}},
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
            },
        }
    },
)
def export_market_dataset(
    symbol: str = Query(..., description="Ticker symbol to export"),
    interval: str = Query("1d", description="1d | 1h | 60m | 4h | 240m | 1wk | 1mo"),
    source_id: str = Query("USER_IMPORTED", description="Dataset source_id"),
    adjustment: str = Query("raw", description="raw | unadjusted | qfq | hfq | adjusted"),
    format: str = Query("csv", description="csv | parquet"),
    start: Optional[str] = Query(None, description="Optional ISO start date"),
    end: Optional[str] = Query(None, description="Optional ISO end date"),
    dataset_version: Optional[str] = Query(None, description="Optional frozen dataset_version"),
):
    """Export validated local dataset as UTF-8 CSV or float64 Parquet (F11)."""
    from storage.local_market_store import (
        BarIdentityMismatchError,
        InvalidSnapshotQueryError,
        local_market_store,
    )

    canonical = _require_supported_instrument(symbol)["canonical"]
    try:
        exported = local_market_store.export_dataset_bytes(
            symbol=canonical,
            interval=interval,
            source_id=source_id,
            adjustment=adjustment,
            fmt=format,
            start=start,
            end=end,
            dataset_version=dataset_version,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except BarIdentityMismatchError:
        raise QuantPilotHttpError(
            status_code=422,
            code="BAR_IDENTITY_MISMATCH",
            detail="BAR_IDENTITY_MISMATCH",
        )
    except InvalidSnapshotQueryError as exc:
        raise QuantPilotHttpError(
            status_code=400,
            code="INVALID_PARAMETER",
            detail=str(exc),
        )

    if exported is None:
        raise QuantPilotHttpError(
            status_code=404,
            code="DATASET_NOT_FOUND",
            detail="DATASET_NOT_FOUND",
        )

    payload_bytes, media_type, filename = exported
    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/data-quality/{symbol}",
    response_model=DataQualityAuditResponse,
    response_model_exclude_unset=True,
)
def get_symbol_data_quality(
    symbol: str,
    period: str = Query("1y", description="5d, 1mo, 3mo, 6mo, 1y, 2y, 3y, 5y"),
    interval: str = Query("1d", description="1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"),
):
    """Run unified OHLCV structural, outlier, gap, freshness, and fundamental coverage audit (V2.0 Phase 1)."""
    from data_gateway.anomaly import audit_symbol_data_quality

    canonical = _require_supported_instrument(symbol)["canonical"]
    try:
        return audit_symbol_data_quality(
            canonical,
            period=period,
            interval=interval,
            gateway_instance=gateway,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )


@router.post(
    "/sync",
    response_model=MarketSyncResponse,
    response_model_exclude_unset=True,
)
def trigger_market_incremental_sync(payload: Dict[str, Any] = Body(default={})):
    """Admin-only on-demand incremental sync for quotes, OHLCV bars, fundamentals, and OHLCV anomaly audits."""
    raw_symbols = payload.get("symbols")
    pool_id = str(payload.get("pool") or "").strip().upper()
    period = str(payload.get("period") or "3mo").strip().lower()
    refresh_fundamentals = bool(payload.get("refresh_fundamentals", True))
    force_refresh = bool(payload.get("force_refresh", False))

    symbol_list: List[str] = []
    if isinstance(raw_symbols, list) and raw_symbols:
        for tok in raw_symbols:
            if not isinstance(tok, str) or not tok.strip():
                continue
            symbol_list.append(_require_supported_instrument(tok.strip())["canonical"])
    elif pool_id:
        from api.screener import MARKET_POOLS

        pool_cfg = MARKET_POOLS.get(pool_id)
        if not pool_cfg:
            raise HTTPException(
                status_code=400,
                detail={"code": "UNKNOWN_POOL", "message": f"未知标的池：{pool_id}"},
            )
        symbol_list = [
            _require_supported_instrument(tok)["canonical"]
            for tok in pool_cfg["symbols"]
        ]
    else:
        from runtime_config import get_runtime_config

        symbol_list = [
            _require_supported_instrument(tok)["canonical"]
            for tok in (
                get_runtime_config().get("default_universe")
                or settings.DEFAULT_UNIVERSE
            )
        ]

    try:
        return gateway.sync_universe_incremental(
            symbol_list,
            period=period,
            refresh_fundamentals=refresh_fundamentals,
            force_refresh=force_refresh,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )





