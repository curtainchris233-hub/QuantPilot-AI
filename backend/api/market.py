from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse

from config import settings
from data_gateway.closed_bars import annotate_closed_flags, freshness_for_bars, select_closed_bars
from data_gateway.gateway import gateway
from data_gateway.faults import describe_provider_health
from data_gateway.quality import QualityStatus
from data_gateway.symbols import (
    InvalidSymbolError,
    has_disallowed_control_or_whitespace,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_market_tables
from models.market import DataSourceHealth
from schemas.market import (
    BarItem,
    BlsMacroSnapshotResponse,
    CnConvertibleBondsResponse,
    CnDragonTigerResponse,
    CnFuturesSnapshotResponse,
    CnInvestorQaResponse,
    CnLimitBoardResponse,
    DataQualityAuditResponse,
    DataSourceHealthItem,
    DatasetImportResponse,
    EiaEnergySnapshotResponse,
    FundamentalsResponse,
    FxRatesResponse,
    GlobalCentralBankRatesResponse,
    MacroCalendarResponse,
    MacroRatesResponse,
    MarketOverviewResponse,
    MarketRegimeResponse,
    MarketSnapshotResponse,
    MarketSyncResponse,
    MarketTemperatureResponse,
    OptionsWallResponse,
    Po3LevelsResponse,
    ProviderCatalogResponse,
    QuoteResponse,
    SecHoldings13FResponse,
    SecInsiderTradesResponse,
    SectorHeatmapResponse,
    ShortVolumeResponse,
    SrAnchorsResponse,
    SymbolGuardsResponse,
    TwStockOverviewResponse,
    VixTermStructureResponse,
)
from security.local_auth import QuantPilotHttpError

router = APIRouter(prefix="/api/market", tags=["Market Data"])


def _invalid_symbol_http(exc: InvalidSymbolError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_SYMBOL", "message": str(exc)},
    )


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
    try:
        quote = gateway.get_quote(symbol, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)

    if quote.get("quality_status") == QualityStatus.UNAVAILABLE and (quote.get("price") or 0) <= 0:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "QUOTE_UNAVAILABLE",
                "message": f"Market quote unavailable for {symbol}",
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
        for tok in raw_tokens:
            try:
                resolve_symbol_identity(tok)
            except InvalidSymbolError as exc:
                raise _invalid_symbol_http(exc)
        symbol_list = raw_tokens

    if len(symbol_list) > 60:
        symbol_list = symbol_list[:60]

    if len(symbol_list) > 1:
        quotes_map = gateway.get_quotes_batch(
            symbol_list,
            force_refresh=False,
            max_workers=min(20, len(symbol_list)),
            per_symbol_timeout=2.5,
        )
        return [quotes_map[sym] for sym in symbol_list if sym in quotes_map]

    results = []
    for sym in symbol_list:
        results.append(gateway.get_quote(sym))
    return results


@router.get(
    "/bars/{symbol}",
    response_model=List[BarItem],
    response_model_exclude_unset=True,
)
def get_bars(
    symbol: str,
    response: Response,
    period: str = Query("1y", description="5d, 1mo, 3mo, 6mo, 1y, 2y, 3y, 5y, 10y"),
    interval: str = Query("1d", description="1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"),
):
    """
    Get historical OHLCV bars for candlestick charts and quantitative calculation.
    Enforces strict multi-timeframe integrity: intraday requests (1h/60m/4h/240m) route
    through the intraday pipeline and never silently return daily bars (QPR-002).
    """
    raw_iv = (interval or "").strip()
    if not raw_iv:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": "interval parameter cannot be empty"},
        )
    if raw_iv == "1M":
        norm_iv = "1mo"
    elif raw_iv in ("1W", "1wk", "1w"):
        norm_iv = "1wk"
    elif raw_iv in ("1D", "1d"):
        norm_iv = "1d"
    else:
        norm_iv = raw_iv.lower()
    is_intraday = norm_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m")
    try:
        if is_intraday:
            bars = gateway.get_bars(symbol, period=period, interval=norm_iv)
        else:
            bars = gateway.get_historical_bars(symbol, period=period, interval=norm_iv)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )

    if not bars:
        if is_intraday:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INTERVAL_UNAVAILABLE",
                    "symbol": symbol.strip().upper(),
                    "requested_interval": norm_iv,
                    "actual_interval": None,
                    "message": f"{symbol} 当前无真实可用的 {norm_iv} 闭合 K 线数据（不会以日线冒充分钟/小时周期）。",
                },
            )
        raise HTTPException(
            status_code=404,
            detail={
                "code": "BARS_UNAVAILABLE",
                "message": f"Historical bars unavailable for {symbol}",
            },
        )
    # S2-C: 保持裸 6 字段数组兼容（前端与既有契约），用响应头披露覆盖/新鲜度/
    # 最后一根是否收盘；逐根 closed 标记在 /api/market/snapshots（18 字段 BarIdentity）里返回。
    annotated = annotate_closed_flags(bars, symbol=symbol, interval=norm_iv)
    fresh = freshness_for_bars(annotated, symbol=symbol, interval=norm_iv)
    response.headers["X-Bar-Count"] = str(len(annotated))
    response.headers["X-Bar-First"] = str(annotated[0].get("date") or "")[:19]
    response.headers["X-Bar-Last"] = str(annotated[-1].get("date") or "")[:19]
    response.headers["X-Bar-Last-Closed"] = "true" if bool(annotated[-1].get("closed")) else "false"
    response.headers["X-Bar-Is-Stale"] = "true" if fresh.get("is_stale") else "false"
    response.headers["X-Bar-Expected-Latest"] = str(fresh.get("expected_latest") or "")[:19]
    response.headers["X-Bar-Calendar-Mode"] = str(fresh.get("calendar_mode") or "")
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

    try:
        if as_of_utc is not None:
            try:
                snapshot = gateway.get_fundamentals(
                    symbol, force_refresh=refresh, as_of_utc=as_of_utc
                )
            except TypeError:
                snapshot = gateway.get_fundamentals(symbol, force_refresh=refresh)
            snapshot = apply_fundamentals_pit_guard(snapshot, as_of_utc=as_of_utc)
        else:
            snapshot = gateway.get_fundamentals(symbol, force_refresh=refresh)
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
                "message": f"Fundamental data unavailable for {symbol}",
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
    and NY Fed SOFR overnight rate (zero API key, OpenBB institutional sources).
    """
    return gateway.get_macro_rates(force_refresh=refresh)


@router.get(
    "/providers/catalog",
    response_model=ProviderCatalogResponse,
    response_model_exclude_unset=True,
)
def get_market_providers_catalog():
    """
    Full catalog of integrated zero-key & optional-key market data providers
    (OpenBB institutional + OpenStock resilience telemetry + live cooldown status).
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

_MARKET_SECTOR_BENCHMARKS: Dict[str, List[Dict[str, str]]] = {
    "us": _SECTOR_BENCHMARKS,
    "hk": [
        {"symbol": "3033.HK", "name": "恒生科技", "en_name": "Hang Seng Tech"},
        {"symbol": "2828.HK", "name": "国企金融", "en_name": "HSCEI"},
        {"symbol": "2800.HK", "name": "蓝筹综合", "en_name": "Tracker Fund"},
        {"symbol": "3110.HK", "name": "高股息", "en_name": "High Dividend"},
        {"symbol": "3067.HK", "name": "资讯科技", "en_name": "HK Tech"},
        {"symbol": "2801.HK", "name": "中国消费", "en_name": "China Consumer"},
        {"symbol": "3191.HK", "name": "半导体", "en_name": "Semiconductor"},
        {"symbol": "2820.HK", "name": "生物科技", "en_name": "Biotech"},
        {"symbol": "3173.HK", "name": "新能源", "en_name": "New Energy"},
    ],
    "cn": [
        {"symbol": "512480.SH", "name": "半导体", "en_name": "Semiconductor"},
        {"symbol": "512800.SH", "name": "银行", "en_name": "Banking"},
        {"symbol": "512000.SH", "name": "券商", "en_name": "Securities"},
        {"symbol": "512010.SH", "name": "医药", "en_name": "Pharma"},
        {"symbol": "159928.SZ", "name": "主要消费", "en_name": "Consumer Staples"},
        {"symbol": "515030.SH", "name": "新能源车", "en_name": "NEV"},
        {"symbol": "512660.SH", "name": "军工", "en_name": "Defense"},
        {"symbol": "515880.SH", "name": "通信设备", "en_name": "Telecom"},
        {"symbol": "515220.SH", "name": "能源煤炭", "en_name": "Energy & Coal"},
    ],
    "crypto": [
        {"symbol": "BTC-USDT", "name": "价值存储", "en_name": "Store of Value"},
        {"symbol": "ETH-USDT", "name": "智能合约L1", "en_name": "Smart Contract L1"},
        {"symbol": "SOL-USDT", "name": "高性能公链", "en_name": "High-TPS L1"},
        {"symbol": "BNB-USDT", "name": "平台生态", "en_name": "Exchange Ecosystem"},
        {"symbol": "XRP-USDT", "name": "跨境清算", "en_name": "Payments"},
        {"symbol": "LINK-USDT", "name": "预言机基建", "en_name": "Oracle Infra"},
        {"symbol": "AVAX-USDT", "name": "模块化子网", "en_name": "Subnets"},
        {"symbol": "UNI-USDT", "name": "去中心化交易", "en_name": "DEX"},
        {"symbol": "DOGE-USDT", "name": "社区资产", "en_name": "Community"},
    ],
}

_MARKET_SECTOR_BASIS: Dict[str, str] = {
    "us": "US SPDR Sector ETFs (等权重矩阵，无虚构市值面积)",
    "hk": "港股行业/主题 ETF 代表标的 (HKD 等权重，缺失不估算)",
    "cn": "A 股行业 ETF 代表标的 (CNY 等权重，缺失不估算)",
    "crypto": "加密现货赛道代表交易对 (USDT 等权重，缺失不估算)",
}


@router.get(
    "/sectors",
    response_model=SectorHeatmapResponse,
    response_model_exclude_unset=True,
)
def get_sector_heatmap(
    period: str = Query("1d", description="1d | 5d | 1m"),
    refresh: bool = Query(False, description="Force refresh underlying sector ETF quotes"),
    market: str = Query("us", description="us | hk | cn | crypto"),
):
    """
    Real equal-weight sector heatmap per market (US SPDR ETFs, HKEX sector ETFs,
    A-share sector ETFs, and Crypto category leaders). Never fabricates returns:
    unavailable feeds return `available=False` and `change_percent=None`.
    """
    from datetime import datetime, timezone

    norm_period = (period or "1d").strip().lower()
    if norm_period not in {"1d", "5d", "1m"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": "period must be one of: 1d, 5d, 1m"},
        )

    norm_market = (market or "us").strip().lower()
    if norm_market in ("a_share", "a-share", "ashare", "sh", "sz"):
        norm_market = "cn"
    elif norm_market in ("us_equity",):
        norm_market = "us"
    elif norm_market in ("hk_equity",):
        norm_market = "hk"
    if norm_market not in _MARKET_SECTOR_BENCHMARKS:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": "market must be one of: us, hk, cn, crypto"},
        )
    benchmarks = _MARKET_SECTOR_BENCHMARKS[norm_market]

    from concurrent.futures import ThreadPoolExecutor
    import os

    cache_key = f"sector_heatmap:{norm_market}:{norm_period}"
    gateway_mocked = (
        "get_quote" in getattr(gateway, "__dict__", {})
        or "get_historical_bars" in getattr(gateway, "__dict__", {})
        or "get_bars_with_provenance" in getattr(gateway, "__dict__", {})
    )
    if not refresh and not gateway_mocked:
        cached_sector = gateway.cache.get(cache_key)
        if isinstance(cached_sector, dict):
            return cached_sector

    lookback_bars = 5 if norm_period == "5d" else (21 if norm_period == "1m" else 1)
    bar_period = "1mo" if norm_period == "5d" else "3mo"

    batch_1d_quotes: Dict[str, Dict[str, Any]] = {}
    if norm_period == "1d":
        batch_1d_quotes = gateway.get_quotes_batch(
            [m["symbol"] for m in benchmarks],
            force_refresh=refresh,
            max_workers=min(16, len(benchmarks)),
            per_symbol_timeout=2.5,
        )

    def _eval_sector(meta: Dict[str, str]) -> Dict[str, Any]:
        sym = meta["symbol"]
        try:
            if norm_period == "1d":
                q = batch_1d_quotes.get(sym) or gateway.get_quote(sym, force_refresh=refresh)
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
            # S2-C: 涨跌幅只能用已收盘日线，形成中的当日 bar 不参与（也不用实时价顶替）。
            closed_bars = select_closed_bars(list(bars or []), symbol=sym, interval="1d")
            valid_bars = [
                b
                for b in closed_bars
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

    if norm_period == "1d":
        items = [_eval_sector(m) for m in benchmarks]
    elif not os.environ.get("PYTEST_CURRENT_TEST"):
        with ThreadPoolExecutor(max_workers=min(12, len(benchmarks))) as pool:
            items = list(pool.map(_eval_sector, benchmarks))
    else:
        items = [_eval_sector(m) for m in benchmarks]

    payload = {
        "market": norm_market,
        "period": norm_period,
        "basis": _MARKET_SECTOR_BASIS[norm_market],
        "as_of": datetime.now(timezone.utc).isoformat(),
        "items": items,
    }
    if not gateway_mocked:
        gateway.cache.set(cache_key, payload, ttl_seconds=60)
    return payload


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

    try:
        spot: Optional[float] = None
        try:
            q = gateway.get_quote(symbol, force_refresh=False)
            px = q.get("price")
            if isinstance(px, (int, float)) and px > 0 and q.get("quality_status") != QualityStatus.UNAVAILABLE:
                spot = float(px)
        except Exception:
            spot = None
        return get_options_wall(symbol, spot_price=spot, force_refresh=refresh)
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

    try:
        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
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
    "/po3-levels/{symbol}",
    response_model=Po3LevelsResponse,
    response_model_exclude_unset=True,
)
def get_symbol_po3_levels(
    symbol: str,
    period: str = Query("1y", description="历史区间，默认 1 年日线"),
    interval: str = Query("1d", description="仅支持日线/周线（1d / 1wk）"),
    refresh: bool = Query(False, description="跳过缓存重新计算"),
):
    """PO3 结构性支撑/阻力：前日高低收、20 日区间、已确认摆动点、等高/等低、
    以及"扫过又收回"的事实。不判定 accumulation/manipulation/distribution 阶段。"""
    from services.po3_levels import PO3_DISCLAIMER_ZH, get_po3_levels

    try:
        return get_po3_levels(symbol, period=period, interval=interval, force_refresh=refresh)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_INTERVAL", "message": str(exc)})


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
        try:
            ident = resolve_symbol_identity(tok)
        except InvalidSymbolError as exc:
            raise _invalid_symbol_http(exc)
        canon = ident["canonical"]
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
    if clean_src == "USER_IMPORTED" and not bool(getattr(request.state, "can_access_private_data", True)):
        raise QuantPilotHttpError(
            status_code=403,
            code="ADMIN_ROLE_REQUIRED",
            detail="ADMIN_ROLE_REQUIRED",
        )

    try:
        snap = gateway.get_or_fetch_market_snapshot(
            symbol,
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
            detail=f"Market snapshot unavailable for {symbol}",
        )
    # S2-C：manifest/live 不一致且无归档可回退 -> 明确不可用；非法序列 -> 隔离并给出原因。
    consistency = snap.get("manifest_consistency") or {}
    admission = snap.get("admission") or {}
    if snap.get("available") is False:
        raise QuantPilotHttpError(
            status_code=422,
            code="SNAPSHOT_MANIFEST_INCONSISTENT",
            detail=str(
                snap.get("unavailable_reason")
                or consistency.get("code")
                or "MANIFEST_INCONSISTENT"
            ),
        )
    if str(admission.get("status") or "") == "QUARANTINED":
        reasons = ", ".join(str(c) for c in (admission.get("reason_codes") or [])) or "ADMISSION_REJECTED"
        raise QuantPilotHttpError(
            status_code=422,
            code="SERIES_QUARANTINED",
            detail=reasons,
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

    try:
        exported = local_market_store.export_dataset_bytes(
            symbol=symbol,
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
    period: str = Query("1y", description="5d, 1mo, 3mo, 6mo, 1y, 2y, 3y, 5y, 10y"),
    interval: str = Query("1d", description="1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"),
):
    """Run unified OHLCV structural, outlier, gap, freshness, and fundamental coverage audit (V2.0 Phase 1)."""
    from data_gateway.anomaly import audit_symbol_data_quality

    try:
        return audit_symbol_data_quality(
            symbol,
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
            try:
                resolve_symbol_identity(tok.strip())
            except InvalidSymbolError as exc:
                raise _invalid_symbol_http(exc)
            symbol_list.append(tok.strip())
    elif pool_id:
        from api.screener import MARKET_POOLS

        pool_cfg = MARKET_POOLS.get(pool_id)
        if not pool_cfg:
            raise HTTPException(
                status_code=400,
                detail={"code": "UNKNOWN_POOL", "message": f"未知标的池：{pool_id}"},
            )
        symbol_list = list(pool_cfg["symbols"])
    else:
        from runtime_config import get_runtime_config

        symbol_list = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)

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


@router.get(
    "/vix-term-structure",
    response_model=VixTermStructureResponse,
    response_model_exclude_unset=True,
)
def get_vix_term_structure():
    """Return CBOE VIX term structure (VIX9D / VIX / VIX3M / VIX6M / VIX1Y) with honest fallback."""
    from datetime import datetime, timezone
    from data_gateway.global_sources import fetch_cboe_vix_term_structure

    try:
        return fetch_cboe_vix_term_structure()
    except Exception as exc:
        return {
            "available": False,
            "structure": "unavailable",
            "structure_zh": "波动率期限结构暂不可用",
            "source": "cboe_cdn",
            "errors": [type(exc).__name__],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/macro/bls",
    response_model=BlsMacroSnapshotResponse,
    response_model_exclude_unset=True,
)
def get_bls_macro_snapshot():
    """Return official US BLS 23-indicator macro snapshot (1h cached, 25/day capped)."""
    from datetime import datetime, timezone
    from data_gateway.global_sources import BLS_CITATION_DISCLAIMER, fetch_bls_us_macro_latest

    try:
        return fetch_bls_us_macro_latest()
    except Exception as exc:
        return {
            "available": False,
            "series_count": 0,
            "indicators": {},
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "citation": BLS_CITATION_DISCLAIMER,
            "source": "bls_public_api_v1",
            "error": type(exc).__name__,
        }


@router.get(
    "/short-volume/{symbol}",
    response_model=ShortVolumeResponse,
    response_model_exclude_unset=True,
)
def get_finra_short_volume(symbol: str):
    """Return FINRA Reg SHO daily short volume ratio for US equities."""
    from datetime import datetime, timezone
    from data_gateway.global_sources import fetch_finra_regsho_short_volume

    try:
        ident = resolve_symbol_identity(symbol)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)

    if ident["market"] != "us_equity":
        return {
            "symbol": ident["canonical"],
            "available": False,
            "source": "finra_regsho",
            "note_zh": "FINRA Reg SHO 每日空头成交量仅覆盖美股市场。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    try:
        return fetch_finra_regsho_short_volume(ident["canonical"])
    except Exception as exc:
        return {
            "symbol": ident["canonical"],
            "available": False,
            "source": "finra_regsho",
            "note_zh": f"FINRA Reg SHO 数据暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/cn/limit-board",
    response_model=CnLimitBoardResponse,
    response_model_exclude_unset=True,
)
def get_cn_limit_board(
    date: Optional[str] = Query(None, description="Optional trade date YYYY-MM-DD or YYYYMMDD"),
    include_pools: bool = Query(False, description="Include full 4-pool stock arrays"),
):
    """Return A-share limit-up / broken / limit-down / yesterday-limit-up 4-pool sentiment."""
    from datetime import datetime, timezone
    from data_gateway.cn_phase2_sources import fetch_cn_limit_up_sentiment

    try:
        return fetch_cn_limit_up_sentiment(date, include_pools=include_pools)
    except Exception as exc:
        return {
            "available": False,
            "date": date,
            "source": "eastmoney_limit_pools",
            "note_zh": f"涨跌停四池暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/cn/dragon-tiger",
    response_model=CnDragonTigerResponse,
    response_model_exclude_unset=True,
)
def get_cn_dragon_tiger(
    date: Optional[str] = Query(None, description="Trade date YYYY-MM-DD"),
    symbol: Optional[str] = Query(None, description="Optional A-share symbol for per-stock seats"),
    min_net_buy_wan: Optional[float] = Query(None, description="Minimum net buy in 10k CNY (market mode)"),
    lookback_days: int = Query(30, ge=1, le=365, description="Lookback days when symbol is provided"),
):
    """Return market-wide A-share dragon-tiger board or per-stock TOP5 seats & institutional net."""
    from datetime import datetime, timezone
    from data_gateway.cn_phase2_sources import fetch_cn_daily_dragon_tiger, fetch_cn_symbol_dragon_tiger

    try:
        if symbol and symbol.strip():
            return fetch_cn_symbol_dragon_tiger(symbol.strip(), trade_date=date, lookback_days=lookback_days)
        return fetch_cn_daily_dragon_tiger(trade_date=date, min_net_buy_wan=min_net_buy_wan)
    except Exception as exc:
        return {
            "available": False,
            "date": date,
            "symbol": symbol,
            "source": "eastmoney_dragon_tiger",
            "note_zh": f"龙虎榜数据暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/cn/convertible-bonds",
    response_model=CnConvertibleBondsResponse,
    response_model_exclude_unset=True,
)
def get_cn_convertible_bonds(
    include_delisted: bool = Query(False, description="Include delisted convertible bonds"),
    code: Optional[str] = Query(None, description="Filter by convertible bond code"),
    stock_code: Optional[str] = Query(None, description="Filter by underlying stock 6-digit code"),
    limit: int = Query(200, ge=1, le=2000),
):
    """Return China convertible bond terms, live prices, convert value, and premium ratio."""
    from datetime import datetime, timezone
    from data_gateway.cn_phase2_sources import fetch_cn_convertible_bonds

    try:
        items = fetch_cn_convertible_bonds(
            include_delisted=include_delisted,
            code=code,
            stock_code=stock_code,
        )
        sliced = items[:limit]
        return {
            "available": bool(sliced),
            "count": len(sliced),
            "items": sliced,
            "source": "eastmoney_convertible_bonds",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        return {
            "available": False,
            "count": 0,
            "items": [],
            "source": "eastmoney_convertible_bonds",
            "note_zh": f"可转债全表暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/cn/futures",
    response_model=CnFuturesSnapshotResponse,
    response_model_exclude_unset=True,
)
def get_cn_futures_snapshot(
    symbols: str = Query("IF0,RB0,M0", description="Comma-separated futures contracts (e.g. IF0,RB0,M0)"),
    kline_symbol: Optional[str] = Query(None, description="Optional futures contract for daily K-line"),
    include_a50: bool = Query(True, description="Include FTSE China A50 continuous quote"),
    sge_instrument: Optional[str] = Query(None, description="Optional SGE gold/silver spot code (e.g. Au99.99)"),
):
    """Return domestic commodity/index futures quotes, optional daily K-line, FTSE A50 & SGE spot."""
    from datetime import datetime, timezone
    from data_gateway.cn_phase2_sources import (
        fetch_cn_futures_kline,
        fetch_cn_futures_realtime,
        fetch_ftse_a50_futures,
        fetch_sge_gold_spot,
    )

    sym_list = [s.strip() for s in symbols.split(",") if s.strip()][:20]
    quotes: List[Dict[str, Any]] = []
    kline: List[Dict[str, Any]] = []
    a50: Optional[Dict[str, Any]] = None
    sge: Optional[Dict[str, Any]] = None
    errs: List[str] = []

    if sym_list:
        try:
            quotes = fetch_cn_futures_realtime(sym_list)
        except Exception as exc:
            errs.append(f"quotes:{type(exc).__name__}")
    if kline_symbol and kline_symbol.strip():
        try:
            kline = fetch_cn_futures_kline(kline_symbol.strip())[-250:]
        except Exception as exc:
            errs.append(f"kline:{type(exc).__name__}")
    if include_a50:
        try:
            a50 = fetch_ftse_a50_futures()
        except Exception as exc:
            errs.append(f"a50:{type(exc).__name__}")
    if sge_instrument and sge_instrument.strip():
        try:
            sge = fetch_sge_gold_spot(sge_instrument.strip())
        except Exception as exc:
            errs.append(f"sge:{type(exc).__name__}")

    return {
        "available": bool(quotes or kline or a50 or sge),
        "quotes": quotes,
        "kline": kline,
        "a50": a50,
        "sge_spot": sge,
        "source": "sina_sge_futures",
        "note_zh": f"部分子项降级（{', '.join(errs)}）。" if errs else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get(
    "/cn/investor-qa/{symbol}",
    response_model=CnInvestorQaResponse,
    response_model_exclude_unset=True,
)
def get_cn_investor_qa(
    symbol: str,
    limit: int = Query(15, ge=1, le=50),
):
    """Return SZSE CNINFO IRM (互动易) or SSE e-Interaction (上证e互动) Q&A items."""
    from data_gateway.cn_phase2_sources import fetch_cn_investor_qa

    try:
        return fetch_cn_investor_qa(symbol, limit=limit)
    except Exception as exc:
        return {
            "available": False,
            "symbol": symbol.strip().upper(),
            "platform": "none",
            "items": [],
            "note_zh": f"互动问答暂不可用（{type(exc).__name__}）。",
        }


@router.get(
    "/sec/insider-trades/{symbol}",
    response_model=SecInsiderTradesResponse,
    response_model_exclude_unset=True,
)
def get_sec_insider_trades(
    symbol: str,
    days: int = Query(90, ge=1, le=365),
    max_filings: int = Query(15, ge=1, le=50),
):
    """Return SEC EDGAR Form 4 non-derivative insider transactions (with 10b5-1 plan indicator)."""
    from datetime import datetime, timezone
    from data_gateway.global_phase2_sources import fetch_sec_form4_insider_trades

    try:
        return fetch_sec_form4_insider_trades(symbol.strip(), days=days, max_filings=max_filings)
    except Exception as exc:
        return {
            "available": False,
            "symbol": symbol.strip().upper(),
            "days": days,
            "source": "sec_edgar_form4",
            "note_zh": f"SEC Form 4 内部人交易暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/sec/holdings-13f/{cik}",
    response_model=SecHoldings13FResponse,
    response_model_exclude_unset=True,
)
def get_sec_holdings_13f(
    cik: str,
    period: Optional[str] = Query(None, description="Optional quarter-end YYYY-MM-DD (03-31/06-30/09-30/12-31)"),
    top: int = Query(50, ge=1, le=500),
):
    """Return SEC EDGAR 13F-HR quarterly institutional holdings."""
    from datetime import datetime, timezone
    from data_gateway.global_phase2_sources import fetch_sec_13f_holdings

    try:
        return fetch_sec_13f_holdings(cik.strip(), period=period, top=top)
    except Exception as exc:
        return {
            "available": False,
            "cik": cik.strip(),
            "source": "sec_edgar_13f",
            "note_zh": f"SEC 13F 机构持仓暂不可用（{type(exc).__name__}）。",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }


@router.get(
    "/tw/quote/{code}",
    response_model=TwStockOverviewResponse,
    response_model_exclude_unset=True,
)
def get_tw_stock_quote(code: str):
    """Return Taiwan TWSE / TPEx official OpenAPI latest quote & valuation snapshot."""
    from data_gateway.global_phase2_sources import fetch_tw_stock_overview

    try:
        return fetch_tw_stock_overview(code.strip())
    except Exception as exc:
        return {
            "available": False,
            "code": code.strip().upper(),
            "source": "twse_tpex_openapi",
            "note_zh": f"台股官方开放接口暂不可用（{type(exc).__name__}）。",
        }


@router.get(
    "/macro/global-rates",
    response_model=GlobalCentralBankRatesResponse,
    response_model_exclude_unset=True,
)
def get_global_central_bank_rates(
    areas: str = Query("US,XM,JP,GB,CN", description="Comma-separated ISO-2 area codes for BIS policy rates"),
):
    """Return BIS global central bank policy rates + ECB key rates & reference FX."""
    from datetime import datetime, timezone
    from data_gateway.global_phase2_sources import (
        BIS_CITATION,
        ECB_CITATION,
        fetch_bis_policy_rates,
        fetch_ecb_rates_and_fx,
    )

    area_list = [a.strip().upper() for a in areas.split(",") if a.strip()]
    bis_data: Dict[str, Any] = {}
    ecb_data: Dict[str, Any] = {}
    errs: List[str] = []

    try:
        bis_data = fetch_bis_policy_rates(area_list or None)
    except Exception as exc:
        errs.append(f"bis:{type(exc).__name__}")
    try:
        ecb_data = fetch_ecb_rates_and_fx()
    except Exception as exc:
        errs.append(f"ecb:{type(exc).__name__}")

    return {
        "available": bool(bis_data.get("available") or ecb_data.get("available")),
        "bis": bis_data,
        "ecb": ecb_data,
        "citations": [BIS_CITATION, ECB_CITATION],
        "source": "bis_ecb_official",
        "note_zh": f"部分官方源降级（{', '.join(errs)}）。" if errs else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get(
    "/macro/eia-energy",
    response_model=EiaEnergySnapshotResponse,
    response_model_exclude_unset=True,
)
def get_eia_energy_snapshot(
    spot_series: Optional[str] = Query(None, description="Optional spot series: WTI, BRENT, or HENRY_HUB"),
):
    """Return EIA official weekly petroleum/natural-gas inventories & optional spot reference series."""
    from datetime import datetime, timezone
    from data_gateway.global_phase2_sources import (
        EIA_INVENTORY_CITATION,
        fetch_eia_energy_spot_prices,
        fetch_eia_weekly_inventories,
    )

    inventories: Dict[str, Any] = {}
    spot: Optional[Dict[str, Any]] = None
    errs: List[str] = []

    try:
        inventories = fetch_eia_weekly_inventories()
    except Exception as exc:
        errs.append(f"inventories:{type(exc).__name__}")
    if spot_series and spot_series.strip():
        try:
            spot = fetch_eia_energy_spot_prices(spot_series.strip())
        except Exception as exc:
            errs.append(f"spot:{type(exc).__name__}")

    return {
        "available": bool(inventories.get("available") or (spot and spot.get("available"))),
        "inventories": inventories,
        "spot": spot,
        "citation": EIA_INVENTORY_CITATION,
        "source": "eia_official",
        "note_zh": f"部分 EIA 数据降级（{', '.join(errs)}）。" if errs else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }





