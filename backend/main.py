import logging
import os
import threading
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from config import (
    configure_local_file_logging,
    get_effective_runtime_mode,
    is_scheduler_enabled,
    settings,
)
import database
from database import init_db
from sqlalchemy.exc import SQLAlchemyError
from data_gateway.scheduler import start_scheduler, stop_scheduler
from schemas.common import RootStatusResponse
from security.local_auth import (
    QuantPilotHttpError,
    is_request_loopback_origin_valid,
    is_valid_loopback_origin,
)
from security.service_auth import gateway_auth_enabled, require_gateway_access
from api.settings_connections import router as settings_connections_router
from api.v2_workbench import router as v2_workbench_router
from api.v2_strategy import router as v2_strategy_router
from api.v2_research import router as v2_research_router
from api.v2_research_factors import router as v2_research_factors_router
from api.v2_portfolio import router as v2_portfolio_router
from api.v2_analytics import router as v2_analytics_router
from api import (
    market_router,
    scoring_router,
    signals_router,
    backtest_router,
    screener_router,
    settings_router,
    research_router,
    intelligence_router,
    trend_router,
    trading_router,
    alerts_router,
    predictions_router,
    orderflow_router,
    reports_router,
    monitor_router,
    strategy_lab_router,
    jobs_router,
    engine_router,
    securities_router,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("QuantPilot")


def _cloud_pg_schema_ready() -> bool:
    """Fast O(1) check whether an already-initialized cloud PostgreSQL schema exists."""
    if getattr(database.engine.dialect, "name", "") != "postgresql":
        return False
    if get_effective_runtime_mode() != "cloud":
        return False
    try:
        from sqlalchemy import text

        with database.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT to_regclass('public.app_settings'), "
                    "to_regclass('public.engine_deployments')"
                )
            ).fetchone()
            return bool(row and row[0] is not None and row[1] is not None)
    except Exception:
        return False


def _run_bootstrap_tasks() -> None:
    try:
        init_db()
    except Exception as exc:
        logger.warning(f"Deferred init_db skipped: {exc}")
    try:
        from models.v2_hypotheses import ensure_v2_hypothesis_tables

        ensure_v2_hypothesis_tables(database.engine)
    except Exception as exc:
        logger.warning(f"v2 hypothesis tables init skipped: {exc}")
    try:
        from engine.autopilot import ensure_default_shadow_fleet

        fleet_boot = ensure_default_shadow_fleet()
        if fleet_boot.get("created_deployments"):
            logger.info(
                "Autonomous shadow virtual-paper fleet initialized (%s new deployments).",
                fleet_boot["created_deployments"],
            )
    except Exception as exc:
        logger.warning(f"Default shadow fleet bootstrap skipped: {exc}")


def _run_startup_quote_warmup() -> None:
    try:
        from intelligence.workbench_service import warmup_workbench_quotes

        res = warmup_workbench_quotes()
        logger.info(
            "Startup non-blocking quote warmup completed (%s/%s symbols warmed).",
            res.get("warmed", 0),
            res.get("requested", 0),
        )
    except Exception as exc:
        logger.debug("Startup quote warmup skipped: %s", exc)

    # 报价预热完再预热"信号评分"：首屏 /api/signals/active 冷启动实测 25 秒，
    # 根因是没人提前算过，不是算法慢。这里在后台把默认股票池算一遍放进进程缓存。
    try:
        from services.score_cache import warm_scores

        from api.screener import SCREENER_UNIVERSE
        from config import settings as _settings
        from runtime_config import get_runtime_config

        universe = list(
            dict.fromkeys(
                [
                    *(get_runtime_config().get("default_universe") or _settings.DEFAULT_UNIVERSE),
                    *SCREENER_UNIVERSE,
                ]
            )
        )
        state = warm_scores(universe, max_workers=4)
        logger.info(
            "Startup score warmup finished (%s/%s evaluated, %s failed).",
            state.get("done", 0),
            state.get("total", 0),
            state.get("failed", 0),
        )
    except Exception as exc:
        logger.debug("Startup score warmup skipped: %s", exc)


def _should_run_startup_warmup() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if os.environ.get("QP_DISABLE_STARTUP_WARMUP", "").strip().lower() in ("1", "true", "yes"):
        return False
    if get_effective_runtime_mode() == "local_research":
        return os.environ.get("QP_ENABLE_LOCAL_STARTUP_WARMUP", "").strip().lower() in ("1", "true", "yes")
    return True


def _is_read_only_db_guard() -> bool:
    return os.environ.get("QP_DB_READ_ONLY_GUARD", "").strip().lower() in ("1", "true", "yes")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup:
    configure_local_file_logging()
    logger.info(
        f"Starting {settings.APP_NAME} v{settings.APP_VERSION} (runtime_mode={get_effective_runtime_mode()})..."
    )
    if _is_read_only_db_guard():
        database.mark_all_tables_ready_read_only()
        logger.info("QP_DB_READ_ONLY_GUARD enabled: skipping startup DDL/migrations/seed writes.")
    elif _cloud_pg_schema_ready():
        logger.info("Fast cloud cold-wake enabled (PostgreSQL schema present); deferring DDL/fleet sync to background thread.")
        threading.Thread(target=_run_bootstrap_tasks, name="qp-cloud-bootstrap", daemon=True).start()
    else:
        init_db()
        try:
            from engine.autopilot import ensure_default_shadow_fleet

            fleet_boot = ensure_default_shadow_fleet()
            if fleet_boot.get("created_deployments"):
                logger.info(
                    "Autonomous shadow virtual-paper fleet initialized (%s new deployments).",
                    fleet_boot["created_deployments"],
                )
        except Exception as e:
            logger.warning(f"Default shadow fleet bootstrap skipped: {e}")
    if _should_run_startup_warmup():
        threading.Thread(target=_run_startup_quote_warmup, name="qp-quote-warmup", daemon=True).start()
    if is_scheduler_enabled():
        try:
            start_scheduler()
        except Exception as e:
            logger.warning(f"Background scheduler start skipped: {e}")
    else:
        logger.info("Background scheduler disabled in API process.")
    yield
    # Shutdown:
    logger.info("Shutting down QuantPilot AI...")
    try:
        stop_scheduler()
    except Exception:
        pass


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Professional AI Research and Quantitative Investment Decision Platform",
    lifespan=lifespan,
    dependencies=[Depends(require_gateway_access)],
    docs_url=None if gateway_auth_enabled() else "/docs",
    redoc_url=None if gateway_auth_enabled() else "/redoc",
    openapi_url=None if gateway_auth_enabled() else "/openapi.json",
)


def _quantpilot_custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi
    from schemas.common import ApiErrorDetail
    from schemas.market import BarIdentity

    schema = get_openapi(
        title=app.title,
        version=settings.APP_VERSION,
        description=app.description,
        routes=app.routes,
    )
    comps = schema.setdefault("components", {}).setdefault("schemas", {})
    for extra_model in (BarIdentity, ApiErrorDetail):
        model_schema = extra_model.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        defs = model_schema.pop("$defs", None)
        if isinstance(defs, dict):
            for def_name, def_body in defs.items():
                comps.setdefault(def_name, def_body)
        comps.setdefault(extra_model.__name__, model_schema)
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _quantpilot_custom_openapi  # type: ignore[method-assign]



@app.exception_handler(StarletteHTTPException)
async def quantpilot_http_exception_handler(_request: Request, exc: StarletteHTTPException):
    if isinstance(exc, QuantPilotHttpError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code, **exc.extra},
            headers=exc.headers,
        )
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.detail["code"]},
            headers=exc.headers,
        )
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


# CORS Setup (supports dynamic loopback ports in desktop local_research mode)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=r"^(http://(127\.0\.0\.1|localhost)(:[1-9]\d{0,4})?|app://quantpilot\.local)\Z",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def local_research_origin_guard_middleware(request: Request, call_next):
    if get_effective_runtime_mode() == "local_research":
        if not is_request_loopback_origin_valid(request):
            return JSONResponse(
                status_code=403,
                content={"detail": "ORIGIN_FORBIDDEN", "code": "ORIGIN_FORBIDDEN"},
            )
    return await call_next(request)


from observability.telemetry import install_telemetry_middleware

install_telemetry_middleware(app)


# Mount all Routers
app.include_router(market_router)
app.include_router(scoring_router)
app.include_router(signals_router)
app.include_router(backtest_router)
app.include_router(screener_router)
app.include_router(settings_router)
app.include_router(settings_connections_router)
app.include_router(research_router)
app.include_router(intelligence_router)
app.include_router(trend_router)
app.include_router(trading_router)
app.include_router(alerts_router)
app.include_router(predictions_router)
app.include_router(orderflow_router)
app.include_router(reports_router)
app.include_router(monitor_router)
app.include_router(strategy_lab_router)
app.include_router(jobs_router)
app.include_router(engine_router)
app.include_router(securities_router)
app.include_router(v2_workbench_router)
app.include_router(v2_strategy_router)
app.include_router(v2_research_router)
app.include_router(v2_research_factors_router)
app.include_router(v2_portfolio_router)
app.include_router(v2_analytics_router)


# Preserve gateway and local-owner permission checks for requests from old clients.
@app.get("/api/settings/adapters", include_in_schema=False)
@app.api_route("/api/trading/onchain/assets", methods=["GET", "POST"], include_in_schema=False)
@app.post("/api/trading/onchain/pretrade-check", include_in_schema=False)
@app.post("/api/sync/handshake", include_in_schema=False)
@app.get("/api/sync/pull", include_in_schema=False)
@app.post("/api/sync/push", include_in_schema=False)
@app.post("/api/sync/experiments/submit", include_in_schema=False)
@app.get("/api/sync/experiments", include_in_schema=False)
@app.get("/api/sync/experiments/{submission_id}", include_in_schema=False)
def retired_endpoint():
    raise StarletteHTTPException(
        status_code=410,
        detail={"code": "ENDPOINT_RETIRED", "message": "此功能已下线，未读取或写入数据。"},
    )


_HEALTHZ_DB_CACHE: dict[str, object] = {
    "engine_id": None,
    "checked_mono": 0.0,
    "ok": False,
    "ms": None,
    "table_count": None,
}


@app.get("/healthz", include_in_schema=False)
def healthz(response: Response, deep: bool = False):
    import time as _time

    eng = database.engine
    eng_id = id(eng)
    db_dialect = getattr(eng.dialect, "name", "unknown")
    git_sha = os.environ.get("GIT_COMMIT_SHA", "local").strip() or "local"
    table_count: int | None = None
    data_version = None
    now_mono = _time.monotonic()
    # In cloud PostgreSQL (Neon Serverless), cache the SELECT 1 ping + table count for 600s unless ?deep=true
    # so 30s container healthchecks never keep Neon compute awake 24/7 (C01 / C06).
    cache_matches_engine = _HEALTHZ_DB_CACHE.get("engine_id") == eng_id
    skip_pg_ping = (
        not deep
        and db_dialect != "sqlite"
        and cache_matches_engine
        and bool(_HEALTHZ_DB_CACHE.get("ok"))
        and (now_mono - float(_HEALTHZ_DB_CACHE.get("checked_mono") or 0.0)) < 600.0
    )
    db_latency_ms = _HEALTHZ_DB_CACHE.get("ms") if cache_matches_engine else None
    if skip_pg_ping:
        cached_tc = _HEALTHZ_DB_CACHE.get("table_count")
        table_count = int(cached_tc) if isinstance(cached_tc, int) else None
    else:
        t0 = _time.monotonic()
        try:
            with eng.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
                table_count = database.query_database_table_count(connection, db_dialect)
                if db_dialect == "sqlite":
                    dv_row = connection.exec_driver_sql("PRAGMA data_version").fetchone()
                    data_version = int(dv_row[0]) if dv_row else None
            db_latency_ms = round((_time.monotonic() - t0) * 1000.0, 1)
            _HEALTHZ_DB_CACHE.update(
                {
                    "engine_id": eng_id,
                    "checked_mono": now_mono,
                    "ok": True,
                    "ms": db_latency_ms,
                    "table_count": table_count,
                }
            )
        except SQLAlchemyError:
            _HEALTHZ_DB_CACHE.update(
                {
                    "engine_id": eng_id,
                    "checked_mono": now_mono,
                    "ok": False,
                    "ms": None,
                    "table_count": None,
                }
            )
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {"status": "DEGRADED", "version": settings.APP_VERSION, "git_sha": git_sha}
    db_schema_version = f"{settings.APP_VERSION}#{table_count}" if table_count is not None else None
    return {
        "status": "HEALTHY",
        "version": settings.APP_VERSION,
        "app_version": settings.APP_VERSION,
        "git_sha": git_sha,
        "db_dialect": db_dialect,
        "db_latency_ms": db_latency_ms,
        "db_table_count": table_count,
        "db_schema_version": db_schema_version,
        "data_version": data_version,
        "live_trading_enabled": False,
    }


@app.get("/", response_model=RootStatusResponse, response_model_exclude_unset=True)
def root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "ONLINE",
        "docs_url": "/docs",
        "endpoints": [
            "/api/workbench/pulse",
            "/api/workbench/watchlist",
            "/api/workbench/watchlist/groups",
            "/api/search",
            "/api/securities/search",
            "/api/securities/coverage",
            "/api/alerts",
            "/api/intelligence/news",
            "/api/intelligence/analyze-event",
            "/api/predictions/radar",
            "/api/predictions/{symbol}",
            "/api/predictions/train",
            "/api/orderflow/{symbol}",
            "/api/trend/analyze/{symbol}",
            "/api/trend/watchlist/summary",
            "/api/trend/alerts",
            "/api/trend/scorecard",
            "/api/trading/accounts",
            "/api/trading/portfolio/overview",
            "/api/trading/risk-policy",
            "/api/trading/kill-switch",
            "/api/trading/orders/intent",
            "/api/market/overview",
            "/api/market/macro",
            "/api/market/regime",
            "/api/market/temperature",
            "/api/market/sr-anchors/{symbol}",
            "/api/market/options/{symbol}",
            "/api/market/macro-calendar",
            "/api/market/guards/{symbol}",
            "/api/market/providers/catalog",
            "/api/market/quotes",
            "/api/market/fundamentals/{symbol}",
            "/api/scoring/evaluate/{symbol}",
            "/api/research/{symbol}",
            "/api/signals/active",
            "/api/signals/daily-brief",
            "/api/signals/ledger",
            "/api/signals/ledger/backfill",
            "/api/backtest/strategies",
            "/api/screener/scan",
            "/api/settings/health",
            "/api/settings/llm",
            "/api/settings/webhook",
            "/api/market/snapshots/{symbol}",
            "/api/market/datasets/import",
            "/api/market/datasets/export",
            "/api/jobs",
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)
