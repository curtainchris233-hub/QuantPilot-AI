"""Local dataset readiness. No provider calls, account data or raw job errors."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import inspect, or_, select
from sqlalchemy.orm import Session

from data_gateway.symbols import InvalidSymbolError, resolve_bar_instrument_meta
from models.local_job import LocalResearchJob
from models.market import FundamentalSnapshotRecord
from schemas.v2 import (
    V2DataHealthJobSummary,
    V2DataHealthResponse,
    V2DataHealthSummaryResponse,
    V2DatasetHealth,
)
from services import market_calendar as calendar
from services.status_cache import StatusSnapshot, TtlStatusCache
from storage.local_market_store import LocalMarketStore

_REGISTERED = (("US", "1d"), ("US", "4h"), ("HK", "1d"), ("CN", "1d"), ("CRYPTO", "1d"))
_MACRO = ("^VIX", "VIX", "^TNX", "US10Y")
_INTERVALS = {"1d": "日线", "1wk": "周线", "1mo": "月线", "1h": "小时线", "4h": " 4 小时线"}
_DAY = timedelta(days=1)


@dataclass(frozen=True)
class _Coverage:
    latest: date | None = None
    symbols: int = 0
    rows: int = 0
    has_records: bool = False


@dataclass(frozen=True)
class _Result:
    datasets: list[V2DatasetHealth]
    job: V2DataHealthJobSummary | None


def _identity(market: str, interval: str) -> tuple[str, str]:
    if interval == "macro":
        return "macro_series", "波动率与美债收益率"
    kind = {"1d": "daily", "1wk": "weekly", "1mo": "monthly"}.get(interval, "intraday")
    name = calendar.MARKET_LABEL_ZH.get(market, market)
    return f"{market.lower()}_{kind}_{interval}", name + _INTERVALS.get(interval, f" {interval}")


@lru_cache(maxsize=16)
def expected_report_period(today_et: date) -> date:
    """Calendar-year dataset benchmark, not an individual issuer's filing obligation."""
    from pandas.tseries.holiday import USFederalHolidayCalendar
    from pandas.tseries.offsets import CustomBusinessDay

    business_day = CustomBusinessDay(calendar=USFederalHolidayCalendar())
    end = today_et.replace(month=((today_et.month - 1) // 3) * 3 + 1, day=1) - _DAY
    while True:
        due = end + timedelta(days=60 if end.month == 12 else 45)
        # A weekend or federal holiday moves the deadline to the following business day.
        if today_et > business_day.rollforward(due).date():
            return end
        end = end.replace(month=end.month - 2, day=1) - _DAY


def _reports(db: Session, tables: set[str], now: datetime) -> V2DatasetHealth:
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    expected = expected_report_period(today)
    fund = FundamentalSnapshotRecord
    ends: list[date] = []
    unknown = 0
    if fund.__tablename__ in tables:
        cutoff = now.replace(tzinfo=None)
        periods = db.scalars(select(fund.sec_report_period).where(
            fund.available_at_utc <= cutoff,
            fund.disclosed_at_utc <= cutoff,
            or_(fund.sec_report_period.is_not(None), fund.source.ilike("%sec_edgar%"), fund.source == "edgar"),
        ))
        for raw in periods:
            try:
                end = date.fromisoformat(raw or "")
            except ValueError:
                unknown += 1
                continue
            if end <= today:
                ends.append(end)

    latest = max(ends, default=None)
    lag = None
    reason = "本机暂无可核验的美股财报。"
    if latest is not None:
        lag = max(0, (expected.year - latest.year) * 4 + (expected.month - 1) // 3 - (latest.month - 1) // 3)
        reason = f"落后 {lag} 个报告期。" if lag else "已覆盖最近到期的报告期。"
    if unknown:
        reason += f"有 {unknown} 份快照缺少可核验的报告期。"
    return V2DatasetHealth(
        dataset_id="sec_xbrl_pit", label_zh="美股财报", semantics="report_period",
        status="missing" if latest is None else "stale" if lag else "ok",
        as_of=latest, expected_as_of=expected, lag_units=lag,
        symbol_count=len(ends), row_count=len(ends),
        reason_zh=reason + "按自然季估算，季报约 45 天、年报约 60 天，休息日顺延。",
    )


def _jobs(db: Session, tables: set[str]) -> tuple[V2DataHealthJobSummary | None, dict[tuple[str, str], str]]:
    job = LocalResearchJob
    if job.__tablename__ not in tables:
        return None, {}
    recent = db.execute(select(
        job.job_type, job.status, job.created_at_utc, job.progress_done, job.progress_total,
    ).order_by(job.id.desc()).limit(1)).first()
    if recent is None:
        return None, {}
    states = {}
    # Only a matching download can explain the state of a partition. Never return its payload.
    downloads = db.execute(select(job.status, job.payload_json).where(
        job.job_type == "data_backfill",
    ).order_by(job.id.desc()).limit(30))
    for status, raw in downloads:
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(payload, dict) or payload.get("mode") == "scan_inventory":
            continue
        market = payload.get("market")
        interval = payload.get("timeframe")
        if not isinstance(interval, str):
            continue
        symbols = payload.get("symbols") or []
        if not symbols and market in calendar.MARKETS:
            states.setdefault((market, interval), status)
        if not isinstance(symbols, list):
            continue
        for symbol in symbols:
            if not isinstance(symbol, str):
                continue
            if interval == "1d" and symbol in _MACRO:
                states.setdefault(("US", "macro"), status)
                continue
            try:
                mkt = market if market in calendar.MARKETS else resolve_bar_instrument_meta(symbol)["market_code"]
            except InvalidSymbolError:
                continue
            states.setdefault((mkt, interval), status)
    return V2DataHealthJobSummary.model_validate(recent), states


def _bar_coverage(paths: list[Path], now: datetime, expected: date, *, split_macro: bool) -> dict[bool, _Coverage]:
    """Project only timing and identity columns. Exclude unclosed and unavailable bars before aggregation."""
    import polars as pl

    def available(column: str) -> pl.Expr:
        # UTC columns may carry an explicit offset or a naive UTC timestamp.
        stamp = pl.col(column).str.replace(r"(T\d\d:\d\d)(Z|[+-]\d\d:\d\d|$)", "$1:00$2")
        return pl.coalesce(
            stamp.str.to_datetime("%+", time_zone="UTC", strict=False),
            stamp.str.to_datetime("%Y-%m-%dT%H:%M:%S%.f", time_zone="UTC", strict=False),
        ) <= now

    session = pl.col("session_date").str.to_date("%Y-%m-%d", strict=False)
    macro = pl.col("symbol").is_in(_MACRO) if split_macro else pl.lit(False)
    eligible = pl.col("closed") & available("bar_end_utc") & available("available_at_utc") & (session <= expected)
    usable = pl.col("usable")
    groups = (
        pl.scan_parquet(paths, hive_partitioning=False)
        .with_columns(macro.alias("macro"), eligible.fill_null(False).alias("usable"))
        .group_by("macro")
        .agg(session.filter(usable).max(), pl.col("symbol").filter(usable).n_unique(), usable.sum())
        .collect()
    )
    return {key: _Coverage(latest, symbols, rows, has_records=True) for key, latest, symbols, rows in groups.iter_rows()}


def _trade_dataset(
    market: str, interval: str, coverage: _Coverage, expected: date | None, fallback: bool, job: str | None,
) -> V2DatasetHealth:
    dataset_id, label = _identity(market, interval)
    lag = None
    latest = coverage.latest
    if expected is None:
        status, reason = "error", "暂时无法确定最近收盘日。"
    elif latest is None:
        status = "missing"
        reason = "已有记录，暂无可用的已收盘行情。" if coverage.has_records else "本机未找到已下载或导入的行情。"
    else:
        lag = 0
        for offset in range((expected - latest).days):
            trading, mode = calendar.is_trading_day(market, expected - offset * _DAY)
            fallback |= mode == calendar.CALENDAR_MODE_FALLBACK
            lag += int(trading)
        status = "stale" if lag else "ok"
        reason = f"落后 {lag} 个交易日。" if lag else "已覆盖最近收盘日。"
    if job == "FAILED":
        status, reason = "error", "最近一次补齐失败。" + reason
    elif job in ("QUEUED", "RUNNING"):
        status, reason = "computing", "正在补齐。" if job == "RUNNING" else "补齐任务正在排队。"
    elif job == "QUEUED_OFFLINE_WAITING_NETWORK":
        reason += "补齐任务正在等待联网。"
    if fallback:
        reason += "交易日历不完整，部分日期按周一至周五估算。"
    return V2DatasetHealth(
        dataset_id=dataset_id, label_zh=label, semantics="trade_date", status=status,
        as_of=latest, expected_as_of=expected, lag_units=lag,
        symbol_count=coverage.symbols, row_count=coverage.rows, reason_zh=reason,
    )


def _collect(store: LocalMarketStore, open_session: Callable[[], Session], now: datetime) -> _Result:
    files, _, _, errors = store.list_storage_partitions()
    if errors:
        raise OSError("Incomplete local partition scan")
    with open_session() as db:
        tables = set(inspect(db.connection()).get_table_names())
        recent, jobs = _jobs(db, tables)
        reports = _reports(db, tables, now)

    contexts = {market: calendar.market_session_context(market, now) for market in calendar.MARKETS}
    datasets = []
    keys = dict.fromkeys((*_REGISTERED, *sorted(files), ("US", "macro")))
    macro = _Coverage()
    for market, interval in keys:
        context = contexts.get(market, {})
        last = context.get("last_session")
        expected = date.fromisoformat(last) if last else None
        if market == "CRYPTO":
            # The current UTC day still trades around the clock.
            expected = now.date() - _DAY
        coverage = macro if interval == "macro" else _Coverage()
        partitions = files.get((market, interval))
        if partitions and expected:
            split_macro = (market, interval) == ("US", "1d")
            stats = _bar_coverage([path for path, _ in partitions], now, expected, split_macro=split_macro)
            coverage = stats.get(False, _Coverage())
            if split_macro:
                macro = stats.get(True, _Coverage())
        datasets.append(_trade_dataset(
            market, interval, coverage, expected, context.get("calendar_mode") == calendar.CALENDAR_MODE_FALLBACK,
            jobs.get((market, interval)),
        ))
    return _Result([*datasets, reports], recent)


def _summary(snapshot: StatusSnapshot[_Result]) -> V2DataHealthSummaryResponse:
    result = snapshot.value
    counts = Counter(d.status for d in result.datasets) if result else Counter()
    error = "本机数据检查失败，请稍后重试。" if snapshot.last_error else None
    if error:
        status = "degraded"
        message = "检查失败，显示上次成功结果。" if result else error
    elif snapshot.computing or result is None:
        status = "computing"
        message = "正在更新，显示上次检查结果。" if result else "正在检查本机数据…"
    else:
        if counts["missing"] == len(result.datasets):
            status = "missing"
        elif counts["error"] or counts["stale"]:
            status = "degraded"
        elif counts["computing"]:
            status = "computing"
        else:
            status = "degraded" if counts["missing"] else "ok"
        labels = {"ok": "已更新", "stale": "滞后", "missing": "缺失", "computing": "处理中", "error": "失败"}
        message = "，".join(f"{counts[key]} 项{label}" for key, label in labels.items() if counts[key]) + "。"
    return V2DataHealthSummaryResponse(
        overall_status=status, summary_zh=message,
        survivorship_coverage_ratio=None, survivorship_warning=True,
        validity_tag="EXPLORATORY_SURVIVORSHIP_BIASED",
        computing=snapshot.computing, stale=snapshot.stale or bool(error and result),
        last_success_at=snapshot.last_success_at, last_error=error,
        recent_job_summary=result.job if result else None,
    )


class DataHealth:
    """One cache per workbench. Both routes observe the same completed scan."""

    def __init__(self, store: Callable[[], LocalMarketStore], open_session: Callable[[], Session]) -> None:
        self.cache = TtlStatusCache(
            lambda: _collect(store(), open_session, datetime.now(timezone.utc)), ttl_seconds=15,
        )

    def summary(self) -> V2DataHealthSummaryResponse:
        return _summary(self.cache.get())

    def read(self, *, refresh: bool = False) -> V2DataHealthResponse:
        snapshot = self.cache.refresh_sync() if refresh else self.cache.get()
        summary = _summary(snapshot)
        datasets = snapshot.value.datasets if snapshot.value else []
        return V2DataHealthResponse(**summary.model_dump(), datasets=datasets)
