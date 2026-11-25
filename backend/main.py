import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from config import settings
from database import init_db
from data_gateway.scheduler import start_scheduler, stop_scheduler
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
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("QuantPilot")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup:
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}...")
    init_db()
    if settings.ENABLE_SCHEDULER:
        try:
            start_scheduler()
        except Exception as e:
            logger.warning(f"Background scheduler start skipped: {e}")
    else:
        logger.info("Background scheduler disabled in API process (ENABLE_SCHEDULER=false).")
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
    lifespan=lifespan
)

# CORS Setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Open for development and frontend integration
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all Routers
app.include_router(market_router)
app.include_router(scoring_router)
app.include_router(signals_router)
app.include_router(backtest_router)
app.include_router(screener_router)
app.include_router(settings_router)
app.include_router(research_router)
app.include_router(intelligence_router)
app.include_router(trend_router)
app.include_router(trading_router)
app.include_router(alerts_router)

@app.get("/")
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
            "/api/alerts",
            "/api/intelligence/news",
            "/api/intelligence/analyze-event",
            "/api/trend/analyze/{symbol}",
            "/api/trend/watchlist/summary",
            "/api/trend/alerts",
            "/api/trading/accounts",
            "/api/trading/portfolio/overview",
            "/api/trading/risk-policy",
            "/api/trading/kill-switch",
            "/api/trading/orders/intent",
            "/api/market/overview",
            "/api/market/macro",
            "/api/market/regime",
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
            "/api/settings/webhook"
        ]
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=settings.DEBUG)
