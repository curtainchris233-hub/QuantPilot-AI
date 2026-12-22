"""Read-only factor, accounting and SQLite research routes."""

from fastapi import APIRouter, HTTPException
import polars as pl

from api.v2_analytics import _AnalyticsRoute, _cutoff, _daily
from config import get_effective_runtime_mode
import database
from factor_lab.alpha_catalog import ALPHA_IDS, ALPHA_SPECS, compute_alpha_factors, screen_alpha_factors
from factor_lab.fundamental_pit import compute_fundamental_factors, disclosure_cutoff, select_pit_statements
from research.financial_quality import compute_dupont_series, detect_accounting_anomalies
from research.local_sql_semantics import (
    FRED_BLOCKED, QueryRejected, build_semantic_catalog, execute_read_only_query,
)
from schemas.v2_research_factors import (
    V2AlphaRequest, V2AlphaResponse, V2DupontRequest, V2DupontResponse,
    V2SqlCatalog, V2SqlRequest, V2SqlResult,
)
from storage.local_market_store import local_market_store

router = APIRouter(prefix="/api/v2/research", tags=["v2-research"], route_class=_AnalyticsRoute)


@router.post("/factors/alpha-catalog", response_model=V2AlphaResponse)
def alpha_catalog(req: V2AlphaRequest = V2AlphaRequest()):
    """List GTJA definitions or evaluate closed local daily bars through the requested cutoff."""
    result = {"factors": list(ALPHA_SPECS), "symbol": req.symbol}
    if not req.symbol:
        return {**result, "status": "catalog"}
    daily = _daily(local_market_store, req.symbol, _cutoff(req.replay_cutoff_utc))
    if daily.empty:
        return {**result, "status": "insufficient_data"}
    # The local daily projection contains no trade-level VWAP.
    bars = pl.from_pandas(daily).with_columns(
        symbol=pl.lit(req.symbol), trade_date=pl.Series(daily.index.tolist())
    )
    factors = compute_alpha_factors(bars)
    screening = screen_alpha_factors(factors, bars["open"])
    return {
        **result, "status": screening["vif_filter"]["status"],
        "trade_date": daily.index[-1], "latest": factors.select(ALPHA_IDS).row(-1, named=True),
        "vwap_basis": "typical_price", "screening": screening,
    }


@router.post("/financial-quality/dupont", response_model=V2DupontResponse)
def financial_quality(req: V2DupontRequest):
    """Up to ten fiscal years, latest independent flags and, for dated inputs, six PIT factors."""
    records = req.pit_records if req.pit_records is not None else req.annual_statements
    statements = records
    factors = None
    try:
        if req.as_of_date is not None or any(
            key in row for row in records for key in ("filing_date", "filed", "acceptance_datetime",
                                                       "acceptanceDateTime", "available_at_utc")
        ):
            cutoff = disclosure_cutoff(req.as_of_date)
            statements = select_pit_statements(records, cutoff, annual_only=True)
            factors = compute_fundamental_factors(records, cutoff, req.market_cap)
        return {
            "series": compute_dupont_series(statements),
            "anomalies": detect_accounting_anomalies(statements),
            "fundamental_factors": factors,
        }
    except (ValueError, OverflowError, TypeError) as exc:
        if str(exc) == FRED_BLOCKED:
            raise HTTPException(403, detail={"code": FRED_BLOCKED}) from exc
        raise HTTPException(422, "请检查报表期间、标的、货币和披露时间") from exc


def _local_db_path():
    if get_effective_runtime_mode() == "cloud":
        raise HTTPException(403, "仅限本地研究")
    url = database.engine.url
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise HTTPException(503, "本地研究数据库尚不可用")
    return url.database


def _sql_result(operation, **kwargs):
    try:
        return operation(_local_db_path(), **kwargs)
    except QueryRejected as exc:
        status = {FRED_BLOCKED: 403, "SQL_ACCESS_DENIED": 403, "QUERY_TIMEOUT": 408,
                  "LOCAL_SQL_UNAVAILABLE": 503}.get(str(exc), 422)
        raise HTTPException(status, detail={"code": str(exc)}) from exc


@router.get("/sql/catalog", response_model=V2SqlCatalog)
def sql_catalog():
    """Return only visible tables and columns from the active local SQLite database."""
    return _sql_result(build_semantic_catalog)


@router.post("/sql/query", response_model=V2SqlResult)
def sql_query(req: V2SqlRequest):
    """Execute one bounded, authorized SELECT in a read-only SQLite snapshot."""
    return _sql_result(execute_read_only_query, sql=req.sql, limit=req.limit)
