"""Workbench Pulse, Personal Multi-Market Watchlist, News Feed & Event Impact API."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request

from data_gateway.gateway import gateway
from data_gateway.source_registry import build_data_source_catalog_report
from data_gateway.symbols import InvalidSymbolError
from intelligence.anomaly_radar import scan_anomaly_radar
from intelligence.company_events import get_company_events_intelligence
from intelligence.event_analyzer import analyze_market_event
from intelligence.industry_kpi import get_industry_kpis
from intelligence.news_service import get_market_news
from intelligence.sector_rotation import get_theme_rotation
from intelligence.short_otc import get_short_otc_intelligence
from intelligence.themes import THEME_VERSION, compute_theme_overlap_warnings, list_versioned_themes
from intelligence.workbench_service import (
    DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
    MAX_WATCHLIST_IMPORT_BATCH_SIZE,
    MAX_WATCHLIST_IMPORT_RUNS,
    MIN_WATCHLIST_IMPORT_BATCH_SIZE,
    WatchlistImportError,
    add_symbol_to_group,
    add_watchlist_item,
    create_watchlist_group,
    delete_watchlist_group,
    get_watchlist,
    get_watchlist_import_run,
    get_watchlist_page,
    get_workbench_pulse,
    import_watchlist_from_payload,
    list_watchlist_groups,
    list_watchlist_import_runs,
    merge_default_watchlist_catalog,
    preview_watchlist_import,
    remove_symbol_from_group,
    remove_watchlist_item,
    replace_watchlist,
)
from schemas.intelligence import (
    AnomalyRadarResponse,
    CompanyEventsResponse,
    DataSourceCatalogResponse,
    EventAnalysisResponse,
    IndustryKpiResponse,
    IntelligenceCandidateFactorsResponse,
    MarketNewsResponse,
    ShortOtcResponse,
    ThemeMasterListResponse,
    ThemeRotationResponse,
    WatchlistCatalogImportResponse,
    WatchlistGroupMutationResponse,
    WatchlistGroupsResponse,
    WatchlistImportPreviewResponse,
    WatchlistImportRunDetailResponse,
    WatchlistImportRunResponse,
    WatchlistImportRunsResponse,
    WatchlistItemMutationResponse,
    WatchlistRemoveItemResponse,
    WatchlistResponse,
    WorkbenchBootstrapResponse,
    WorkbenchPulseResponse,
)
from strategy_lab.factors import list_intelligence_candidate_factors

router = APIRouter(tags=["Workbench & Market Intelligence"])


def _invalid_symbol_http(exc: InvalidSymbolError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_SYMBOL", "message": str(exc)},
    )


def _import_error_http(exc: WatchlistImportError) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": exc.code, "message": str(exc), **exc.details},
    )


async def _raw_request_body(request: Request) -> Optional[bytes]:
    """Return the exact request bytes (for an honest source SHA-256), or None when unavailable."""
    try:
        body = await request.body()
    except Exception:
        return None
    return body or None


@router.get(
    "/api/workbench/pulse",
    response_model=WorkbenchPulseResponse,
    response_model_exclude_unset=True,
)
def workbench_pulse(request: Request, refresh: bool = Query(False, description="Force refresh live quotes")):
    """Cross-market global pulse (US/HK/CN/Macro), session clocks, watchlist quotes, movers, and earnings radar."""
    return get_workbench_pulse(refresh=refresh, public_only=not request.state.can_access_private_data)


@router.get(
    "/api/workbench/bootstrap",
    response_model=WorkbenchBootstrapResponse,
    response_model_exclude_unset=True,
)
def workbench_bootstrap(refresh: bool = Query(False, description="Force refresh public bootstrap snapshot")):
    """Aggregated public-safe workbench payload designed for low-invocation Cloudflare edge delivery."""
    from storage.edge_snapshot import build_public_workbench_bootstrap

    return build_public_workbench_bootstrap(refresh=refresh)


@router.get(
    "/api/workbench/watchlist",
    response_model=WatchlistResponse,
    response_model_exclude_unset=True,
)
def workbench_get_watchlist(
    offset: int = Query(0, ge=0, description="Zero-based offset for paginated watchlist hydration"),
    limit: Optional[int] = Query(None, ge=1, le=2000, description="Optional page size; omit to return full watchlist"),
):
    """Return persisted personal multi-market watchlist (full or paginated slice preserving original order)."""
    return get_watchlist_page(offset=offset, limit=limit)


@router.put(
    "/api/workbench/watchlist",
    response_model=WatchlistResponse,
    response_model_exclude_unset=True,
)
def workbench_replace_watchlist(payload: Dict[str, Any] = Body(...)):
    """Replace the entire personal watchlist with validated multi-market entries."""
    items = payload.get("items")
    try:
        return replace_watchlist(items)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_WATCHLIST", "message": str(exc)},
        )


@router.post(
    "/api/workbench/watchlist/items",
    response_model=WatchlistItemMutationResponse,
    response_model_exclude_unset=True,
)
def workbench_add_watchlist_item(payload: Dict[str, Any] = Body(...)):
    """Add or update a single symbol in the personal watchlist."""
    symbol = str(payload.get("symbol") or "").strip()
    if not symbol:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": "请输入股票代码，例如 NVDA、0700.HK 或 600519.SH。"},
        )
    group = payload.get("group")
    note = payload.get("note")
    try:
        watchlist, entry, existed = add_watchlist_item(
            symbol=symbol,
            group=str(group) if group is not None else None,
            note=str(note) if note is not None else None,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "WATCHLIST_LIMIT", "message": str(exc)},
        )
    return {
        "status": "UPDATED" if existed else "ADDED",
        "item": entry,
        "watchlist": watchlist,
    }


@router.delete(
    "/api/workbench/watchlist/items/{symbol}",
    response_model=WatchlistRemoveItemResponse,
    response_model_exclude_unset=True,
)
def workbench_remove_watchlist_item(symbol: str):
    """Remove a symbol from the personal watchlist."""
    try:
        watchlist, removed = remove_watchlist_item(symbol)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    return {
        "status": "REMOVED" if removed else "NOT_FOUND",
        "watchlist": watchlist,
    }


@router.post(
    "/api/workbench/watchlist/import-catalog",
    response_model=WatchlistCatalogImportResponse,
    response_model_exclude_unset=True,
)
def workbench_import_watchlist_catalog():
    """Merge the full built-in 708-stock / 19-group multi-market catalog into the personal watchlist."""
    return merge_default_watchlist_catalog()


@router.post(
    "/api/workbench/watchlist/import/preview",
    response_model=WatchlistImportPreviewResponse,
    response_model_exclude_unset=True,
)
async def workbench_preview_watchlist_import(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    batch_size: int = Query(
        DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
        ge=MIN_WATCHLIST_IMPORT_BATCH_SIZE,
        le=MAX_WATCHLIST_IMPORT_BATCH_SIZE,
        description="Dry-run batch size used for the per-batch audit summary",
    ),
):
    """Dry-run a personal watchlist source document (no writes): per-item status + reason + counts."""
    raw = await _raw_request_body(request)
    try:
        return preview_watchlist_import(payload, raw_bytes=raw, batch_size=batch_size)
    except WatchlistImportError as exc:
        raise _import_error_http(exc)


@router.post(
    "/api/workbench/watchlist/import",
    response_model=WatchlistImportRunResponse,
    response_model_exclude_unset=True,
)
async def workbench_import_watchlist_source(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    batch_size: int = Query(
        DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE,
        ge=MIN_WATCHLIST_IMPORT_BATCH_SIZE,
        le=MAX_WATCHLIST_IMPORT_BATCH_SIZE,
        description="Batch size used for per-batch import audit counts",
    ),
):
    """Atomically merge a personal watchlist source document; idempotent and audited."""
    raw = await _raw_request_body(request)
    try:
        return import_watchlist_from_payload(payload, raw_bytes=raw, batch_size=batch_size)
    except WatchlistImportError as exc:
        raise _import_error_http(exc)


@router.get(
    "/api/workbench/watchlist/import/runs",
    response_model=WatchlistImportRunsResponse,
    response_model_exclude_unset=True,
)
def workbench_list_watchlist_import_runs(
    limit: int = Query(MAX_WATCHLIST_IMPORT_RUNS, ge=1, le=MAX_WATCHLIST_IMPORT_RUNS),
):
    """List stored watchlist import run summaries (source sha256, batches, counts, timing)."""
    return list_watchlist_import_runs(limit=limit)


@router.get(
    "/api/workbench/watchlist/import/runs/{run_id}",
    response_model=WatchlistImportRunDetailResponse,
    response_model_exclude_unset=True,
)
def workbench_get_watchlist_import_run(run_id: str):
    """Return one stored watchlist import run, including per-item statuses."""
    try:
        return get_watchlist_import_run(run_id)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail={"code": "IMPORT_RUN_NOT_FOUND", "message": "未找到该导入运行记录。"},
        )


@router.get(
    "/api/workbench/watchlist/groups",
    response_model=WatchlistGroupsResponse,
    response_model_exclude_unset=True,
)
def workbench_list_watchlist_groups():
    """List custom named watchlist groups."""
    return list_watchlist_groups()


@router.post(
    "/api/workbench/watchlist/groups",
    response_model=WatchlistGroupMutationResponse,
    response_model_exclude_unset=True,
)
def workbench_create_watchlist_group(payload: Dict[str, Any] = Body(...)):
    """Create a new custom named watchlist group."""
    try:
        res = create_watchlist_group(
            name=str(payload.get("name") or ""),
            description=str(payload.get("description") or ""),
            symbols=payload.get("symbols") if isinstance(payload.get("symbols"), list) else None,
        )
        return {"status": "CREATED", **res}
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_GROUP", "message": str(exc)})


@router.delete(
    "/api/workbench/watchlist/groups/{group_id}",
    response_model=WatchlistGroupMutationResponse,
    response_model_exclude_unset=True,
)
def workbench_delete_watchlist_group(group_id: str):
    """Delete a custom named watchlist group."""
    saved, removed = delete_watchlist_group(group_id)
    if not removed:
        raise HTTPException(status_code=404, detail={"code": "GROUP_NOT_FOUND", "message": "未找到该自选分组。"})
    return {"status": "DELETED", **saved}


@router.post(
    "/api/workbench/watchlist/groups/{group_id}/items",
    response_model=WatchlistGroupMutationResponse,
    response_model_exclude_unset=True,
)
def workbench_add_symbol_to_group(group_id: str, payload: Dict[str, Any] = Body(...)):
    """Add a symbol to a custom named watchlist group."""
    symbol = str(payload.get("symbol") or "").strip()
    if not symbol:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": "请输入股票代码。"})
    try:
        saved, group, already = add_symbol_to_group(group_id, symbol)
        return {"status": "EXISTS" if already else "ADDED", "group": group, **saved}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "GROUP_NOT_FOUND", "message": str(exc)})
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "GROUP_LIMIT", "message": str(exc)})


@router.delete(
    "/api/workbench/watchlist/groups/{group_id}/items/{symbol}",
    response_model=WatchlistGroupMutationResponse,
    response_model_exclude_unset=True,
)
def workbench_remove_symbol_from_group(group_id: str, symbol: str):
    """Remove a symbol from a custom named watchlist group."""
    try:
        saved, group, removed = remove_symbol_from_group(group_id, symbol)
        return {"status": "REMOVED" if removed else "NOT_FOUND", "group": group, **saved}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "GROUP_NOT_FOUND", "message": str(exc)})
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/api/intelligence/news",
    response_model=MarketNewsResponse,
    response_model_exclude_unset=True,
)
def intelligence_market_news(
    request: Request,
    scope: str = Query("all", description="all | watchlist | us | hk | cn | macro"),
    symbol: Optional[str] = Query(None, description="Optional single symbol filter"),
    limit: int = Query(30, ge=1, le=60),
    refresh: bool = Query(False),
):
    """Multi-source market dynamics & watchlist-linked news feed with honest provenance."""
    try:
        return get_market_news(
            scope=scope, symbol=symbol, limit=limit, refresh=refresh,
            public_only=not request.state.can_access_private_data,
        )
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PARAMETER", "message": str(exc)},
        )


@router.post(
    "/api/intelligence/analyze-event",
    response_model=EventAnalysisResponse,
    response_model_exclude_unset=True,
)
def intelligence_analyze_event(request: Request, payload: Dict[str, Any] = Body(...)):
    """Generate an evidence-grounded impact analysis for a news item or market dynamic."""
    raw_syms = payload.get("symbols") or payload.get("affected_symbols")
    symbols: Optional[List[str]] = raw_syms if isinstance(raw_syms, list) else None
    public_only = not getattr(request.state, "can_access_private_data", True)
    try:
        return analyze_market_event(
            news_id=payload.get("news_id"),
            title=payload.get("title"),
            summary=payload.get("summary"),
            source=payload.get("source"),
            url=payload.get("url"),
            published_at=payload.get("published_at"),
            market=payload.get("market"),
            category=payload.get("category"),
            symbols=symbols,
            force_refresh=bool(payload.get("refresh", False)),
            public_only=public_only,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_EVENT", "message": str(exc)},
        )


@router.get(
    "/api/intelligence/data-catalog",
    response_model=DataSourceCatalogResponse,
    response_model_exclude_unset=True,
)
def intelligence_data_catalog():
    """Plain-language transparency catalog of free public, optional user-key, and unlicensed paid data sources."""
    try:
        catalog = gateway.get_provider_catalog_with_health()
        health = {
            "providers": [
                {
                    "id": provider["id"],
                    "status": provider["runtime_status"],
                    "last_sync": provider.get("last_sync"),
                }
                for provider in catalog["providers"]
            ]
        }
    except Exception:
        health = {}
    return build_data_source_catalog_report(gateway_health=health)


@router.get(
    "/api/intelligence/themes",
    response_model=ThemeMasterListResponse,
    response_model_exclude_unset=True,
)
def intelligence_themes(
    symbols: Optional[str] = Query(None, description="Comma-separated symbols to check duplicate theme exposure"),
):
    """Versioned thematic baskets with constituent evidence and duplicate-exposure warnings."""
    themes = list_versioned_themes()
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else []
    return {
        "version": THEME_VERSION,
        "count": len(themes),
        "themes": themes,
        "overlap_warnings": compute_theme_overlap_warnings(sym_list),
    }


@router.get(
    "/api/intelligence/rotation",
    response_model=ThemeRotationResponse,
    response_model_exclude_unset=True,
)
def intelligence_theme_rotation(
    request: Request,
    horizon: str = Query("5d", description="1d | 5d | 20d | 60d"),
    include_sectors: bool = Query(True, description="Include broad US sector ETFs"),
    refresh: bool = Query(False, description="Force refresh underlying close series"),
):
    """Multi-horizon theme & sector rotation with RS vs benchmark, breadth, concentration, and coverage guards."""
    wl_syms: List[str] = []
    if getattr(request.state, "can_access_private_data", False):
        try:
            wl = get_watchlist()
            wl_syms = [str(it.get("symbol") or "") for it in (wl.get("items") or []) if it.get("symbol")]
        except Exception:
            wl_syms = []
    return get_theme_rotation(
        horizon=horizon,
        include_sectors=include_sectors,
        watchlist_symbols=wl_syms,
        refresh=refresh,
    )


@router.get(
    "/api/intelligence/anomalies",
    response_model=AnomalyRadarResponse,
    response_model_exclude_unset=True,
)
def intelligence_anomaly_radar(
    symbols: Optional[str] = Query(None, description="Optional comma-separated symbols to scan"),
    only_notable: bool = Query(False, description="Return only notable volume/price anomalies"),
    limit: int = Query(15, ge=1, le=50),
):
    """Volume & abnormal move/gap observation radar (strictly OBSERVATION, never formal trade orders)."""
    sym_list = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    return scan_anomaly_radar(symbols=sym_list, only_notable=only_notable, limit=limit)


@router.get(
    "/api/intelligence/company-events/{symbol}",
    response_model=CompanyEventsResponse,
    response_model_exclude_unset=True,
)
def intelligence_company_events(
    symbol: str,
    limit: int = Query(12, ge=1, le=30),
):
    """Official SEC EDGAR filings, Form 4 reading rules, A/H disclosure links, and honest consensus status."""
    try:
        return get_company_events_intelligence(symbol, limit=limit)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/api/intelligence/industry-kpis",
    response_model=IndustryKpiResponse,
    response_model_exclude_unset=True,
)
def intelligence_industry_kpis(
    theme_id: Optional[str] = Query(None, description="Optional theme filter, e.g. ai_infra | storage | power"),
    symbol: Optional[str] = Query(None, description="Optional symbol filter, e.g. NVDA | MU | CEG"),
):
    """Structured verifiable Industry KPI definitions & public-source observations."""
    return get_industry_kpis(theme_id=theme_id, symbol=symbol)


@router.get(
    "/api/intelligence/short-otc/{symbol}",
    response_model=ShortOtcResponse,
    response_model_exclude_unset=True,
)
def intelligence_short_otc(symbol: str):
    """Lag-aware FINRA Short Interest vs Daily Short Sale Volume vs Weekly ATS honesty report."""
    try:
        return get_short_otc_intelligence(symbol)
    except InvalidSymbolError as exc:
        raise _invalid_symbol_http(exc)


@router.get(
    "/api/intelligence/candidate-factors",
    response_model=IntelligenceCandidateFactorsResponse,
    response_model_exclude_unset=True,
)
def intelligence_candidate_factors():
    """List isolated market-intelligence RESEARCH_CANDIDATE factors (never mutating formal scoring weights)."""
    factors = list_intelligence_candidate_factors()
    return {
        "count": len(factors),
        "lifecycle_stage": "RESEARCH_CANDIDATE",
        "mutates_formal_scoring": False,
        "plain_summary_zh": (
            "这些市场情报候选因子目前仅用于研究回测，严格通过无未来函数校验，尚未改动正式策略评分权重。"
        ),
        "factors": factors,
    }

