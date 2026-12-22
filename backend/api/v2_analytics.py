"""Read-only statistics over closed local daily bars or explicit return matrices."""

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
import pandas as pd

from data_gateway.closed_bars import select_closed_bars
from data_gateway.pit_fundamentals import parse_utc_datetime
from models.market_manifest import ParquetSnapshotManifest as Manifest
from quant_core import market_breadth as breadth
from quant_core import risk_analytics as risk
from quant_core.portfolio_attribution import compute_fama_macbeth
from schemas.v2_analytics import (
    V2BreadthRequest,
    V2BreadthResponse,
    V2FamaMacBethRequest,
    V2FamaMacBethResponse,
    V2RiskRequest,
    V2RiskResponse,
)
from services.market_calendar import is_trading_day
from storage.local_market_store import LocalMarketStore, local_market_store


class _AnalyticsRoute(APIRoute):
    """Never echo submitted financial data in validation errors. A rejected NaN
    or overflowing exponent would itself break FastAPI's default JSON error response.
    """

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def validated(request: Request):
            try:
                return await handle(request)
            except RequestValidationError as exc:
                errors = [{k: err[k] for k in ("loc", "msg", "type")} for err in exc.errors()]
                raise HTTPException(422, detail=errors) from exc

        return validated


router = APIRouter(prefix="/api/v2/analytics", tags=["v2-analytics"], route_class=_AnalyticsRoute)


def _cutoff(raw: str | None) -> datetime:
    now = datetime.now(timezone.utc)
    if raw is None:
        return now
    parsed = parse_utc_datetime(raw, end_of_day_if_date=True)
    if parsed is None:
        raise HTTPException(422, "请提供有效的回放截止日期或时间")
    return min(now, parsed)


def _daily(store: LocalMarketStore, symbol: str, cutoff: datetime) -> pd.DataFrame:
    snap = (
        store.query_snapshot(
            symbol,
            interval="1d",
            adjustment=None,
            include_user_imported=True,
            end=cutoff.date().isoformat(),
            columns=(
                "date",
                "session_date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "closed",
                "available_at_utc",
                "bar_end_utc",
            ),
        )
        or {}
    )
    rows = {}
    if snap.get("available", True) and snap.get("quality") != "UNAVAILABLE":
        for bar in select_closed_bars(snap.get("bars"), symbol=symbol, interval="1d", now_utc=cutoff):
            available = parse_utc_datetime(bar.get("available_at_utc"), end_of_day_if_date=True)
            end = parse_utc_datetime(bar.get("bar_end_utc"), end_of_day_if_date=True)
            if available is None or end is None or max(available, end) > cutoff:
                continue
            day = str(bar.get("session_date") or bar.get("date"))[:10]
            rows[day] = bar
    # Preserve missing trading sessions as holes so adjacent observations cannot
    # turn a multi-day move into an overnight or one-day return.
    dates = sorted(rows)
    for a, b in zip(dates, dates[1:]):
        day, stop = date.fromisoformat(a) + timedelta(days=1), date.fromisoformat(b)
        while day < stop:
            if is_trading_day(snap["market"], day)[0]:
                rows[day.isoformat()] = {}
            day += timedelta(days=1)
    return pd.DataFrame.from_dict(
        rows, orient="index", columns=["open", "high", "low", "close", "volume"], dtype=float
    ).sort_index()


def _returns(frame: pd.DataFrame) -> pd.Series:
    return frame.close.pct_change(fill_method=None).iloc[1:]


@router.post("/risk", response_model=V2RiskResponse)
def risk_analytics(req: V2RiskRequest):
    """Daily risk with signed drawdowns. Dates label local close indices, returns start at index one."""
    dates, liquidity = [], None
    benchmark = req.benchmark_returns
    if req.symbol:
        cutoff = _cutoff(req.replay_cutoff_utc)
        frame = _daily(local_market_store, req.symbol, cutoff)
        dates = frame.index.tolist()
        returns = _returns(frame)
        drawdown = risk.compute_drawdown_analytics(frame.close, input_kind="equity")
        liquidity = risk.compute_amihud_liquidity(frame.close, frame.volume)
        if req.benchmark:
            ref = _daily(local_market_store, req.benchmark, cutoff)
            # Both ends of the return interval must match, also across exchange holidays.
            previous = ref.index.to_series().shift().reindex(frame.index)
            aligned = previous == frame.index.to_series().shift()
            benchmark = _returns(ref).reindex(returns.index).where(aligned)
    else:
        returns = req.returns
        drawdown = risk.compute_drawdown_analytics(returns, input_kind="returns")
    tail = risk.compute_tail_risk(returns, req.confidence)
    beta = risk.compute_rolling_beta(returns, benchmark, req.window) if benchmark is not None else None
    return dict(
        status="ok" if tail["var"] is not None else "insufficient_data",
        symbol=req.symbol,
        benchmark=req.benchmark,
        dates=dates,
        tail_risk=tail,
        drawdown=drawdown,
        rolling_beta=beta,
        liquidity=liquidity,
    )


def _local_universe(store: LocalMarketStore) -> list[str]:
    with store._open_session() as db:
        query = db.query(Manifest.symbol).filter(Manifest.is_latest.is_(True), Manifest.interval == "1d")
        return [row[0] for row in query.distinct().order_by(Manifest.symbol)]


def _diagnostics(frame: pd.DataFrame, returns: pd.Series) -> dict:
    return dict(
        status="ok" if returns.notna().any() else "insufficient_data",
        dates=frame.index.tolist(),
        volatility_cone=breadth.compute_volatility_cone(frame.close),
        seasonality=breadth.compute_calendar_seasonality(returns.index, returns),
        persistence=breadth.compute_return_persistence(returns),
        overnight_vs_intraday=breadth.compute_overnight_vs_intraday(frame.open, frame.close),
    )


@router.post("/breadth", response_model=V2BreadthResponse)
def breadth_analytics(req: V2BreadthRequest):
    """Use the supplied basket or the local daily universe. No survivorship adjustment."""
    cutoff = _cutoff(req.replay_cutoff_utc)
    selected = [req.symbol] if req.symbol else req.symbols or []
    universe = set(req.symbols or _local_universe(local_market_store))
    if req.symbol and not req.symbols:
        universe.add(req.symbol)
    panel, returns, securities, unavailable = {}, {}, {}, []
    for symbol in sorted(universe.union(selected)):
        frame = _daily(local_market_store, symbol, cutoff)
        changes = _returns(frame)
        if not changes.notna().any():
            unavailable.append(symbol)
        if symbol in universe and not frame.empty:
            panel[symbol] = frame.tail(breadth.HIGH_LOW_WINDOW)
            returns[symbol] = changes
        if symbol in selected:
            securities[symbol] = _diagnostics(frame, changes)
    internals = breadth.compute_market_internals(panel)
    dispersion = breadth.compute_cross_sectional_dispersion(pd.DataFrame(returns).sort_index())
    return dict(
        status=internals["status"],
        unavailable_symbols=unavailable,
        internals=internals,
        dispersion=dispersion,
        securities=securities,
    )


@router.post("/attribution/fama-macbeth", response_model=V2FamaMacBethResponse)
def fama_macbeth(req: V2FamaMacBethRequest):
    return compute_fama_macbeth(
        req.asset_returns, req.factor_returns, window=req.window, newey_west_lag=req.newey_west_lag
    )
