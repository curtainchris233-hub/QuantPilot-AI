"""Single-issuer, as-reported SEC factors. Consume normalized facts, never raw XBRL."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timezone
import math

from data_gateway.pit_fundamentals import parse_utc_datetime
from research.ollama_guard import _is_fred_record

FUNDAMENTAL_IDS = (
    "earnings_yield_pit", "book_to_market_pit", "roe_pit",
    "gross_profitability_pit", "asset_growth_pit", "accruals_ratio_pit",
)
_ALIASES = {
    "stockholders_equity": "equity", "shareholders_equity": "equity",
    "total_equity": "equity", "book_value": "equity",
    "operating_cash_flow": "ocf", "operating_cashflow": "ocf",
    "operating_cash_flow_ttm": "ocf_ttm", "ttm_net_income": "net_income_ttm",
    "total_revenue": "revenue", "cost_of_revenue": "cogs", "cost_of_goods_sold": "cogs",
    "accounts_receivable": "receivables", "accounts_receivable_net": "receivables",
    "total_debt": "debt", "ebt": "pretax_income", "income_before_tax": "pretax_income",
    "assets": "total_assets", "market_capitalization": "market_cap",
    "ttm_gross_profit": "gross_profit_ttm", "ttm_operating_cash_flow": "ocf_ttm",
}
_BALANCES = {"total_assets", "equity", "receivables", "inventory", "debt", "market_cap"}
_FLOWS = {"net_income", "gross_profit", "ocf", "revenue", "cogs", "ebit", "pretax_income", "operating_income"}
_TTM = {f"{k}_ttm" for k in _FLOWS}


def finite(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def ratio(numerator, denominator) -> float | None:
    return finite(numerator / denominator) if numerator is not None and denominator else None


def statement_values(row: Mapping) -> dict[str, float | None]:
    """Normalize both the gateway's metric_key/val shape and wide statement rows."""
    items = [(row["metric_key"], row.get("val", row.get("value")))] if "metric_key" in row else row.items()
    values = {}
    for name, value in items:
        key = _ALIASES.get(name, name)
        if key in _BALANCES or key in _FLOWS or key in _TTM:
            values[key] = finite(value)
    return values


def period_end(row: Mapping) -> date | None:
    year = row.get("fiscal_year") or row.get("year")
    raw = row.get("period_end") or row.get("report_period") or row.get("fiscal_date") or row.get("end")
    try:
        return date.fromisoformat(str(raw)) if raw else date(int(year), 12, 31)
    except (TypeError, ValueError, OverflowError):
        return None


def _timestamp(value) -> datetime | None:
    dt = parse_utc_datetime(value, end_of_day_if_date=True)
    if dt and len(str(value).strip()) == 10:
        return dt.replace(microsecond=999999)
    return dt


def disclosure_cutoff(value) -> datetime:
    """An ISO date includes its final fractional second. Never advance past now."""
    now = datetime.now(timezone.utc)
    cutoff = _timestamp(value) if value is not None else now
    if cutoff is None:
        raise ValueError("请提供有效的财报截止日期或时间")
    return min(now, cutoff)


def _availability(row: Mapping, cutoff: datetime) -> datetime | None:
    if row.get("pit_verified", True) not in (1, True):
        return None
    # A date alone cannot establish intraday availability. Never substitute
    # first_filed_date for the actual release time of a subsequent vintage.
    filed = row.get("filing_date", row.get("filed"))
    filing = parse_utc_datetime(filed)
    if filed is not None and (filing is None or filing > cutoff):
        return None
    times = [_timestamp(row[k]) for k in ("acceptance_datetime", "acceptanceDateTime", "available_at_utc")
             if row.get(k) is not None]
    if not times:
        return _timestamp(filed)
    if None in times:
        return None
    return max([*times, filing]) if filing else max(times)


def select_pit_statements(filings: Iterable[Mapping], as_of_date, *, annual_only=False) -> list[dict]:
    """Resolve vintages per period, duration and metric before joining balances.

    Wide statements default to fiscal years. Only explicitly standalone
    quarters may form trailing sums. A year-to-date amount is never a quarter.
    """
    cutoff = _timestamp(as_of_date)
    if cutoff is None:
        raise ValueError("请提供有效的财报截止日期或时间")
    chosen = {}
    issuers, units = set(), set()
    for record in filings:
        row = dict(record)
        available = _availability(row, cutoff)
        end = period_end(row)
        if not available or available > cutoff or not end or end > available.date():
            continue
        if (_is_fred_record(row) or row.get("ai_training_allowed", True) not in (1, True)
                or row.get("copyright_class") == "THIRD_PARTY_RESTRICTED"):
            raise ValueError("FRED_BLOCKED_COMPLIANCE")
        kind = str(row.get("period_kind") or row.get("period_type") or row.get("form") or "ANNUAL_FY")
        kind = kind.upper().removesuffix("/A")
        if kind in {"ANNUAL", "FY", "10-K", "20-F", "40-F"}:
            kind = "ANNUAL_FY"
        if kind in {"QUARTER", "QUARTERLY", "Q"}:
            kind = "Q_STANDALONE"
        # A 10-Q by itself does not distinguish cumulative and standalone flows.
        if kind == "10-Q":
            kind = "INSTANT"
        if kind not in {"ANNUAL_FY", "Q_STANDALONE", "INSTANT", "TTM"}:
            continue
        values = statement_values(row)
        if not values:
            continue
        issuer = row.get("instrument_id") or row.get("symbol") or row.get("cik")
        if issuer:
            issuers.add(issuer)
        if row.get("unit"):
            units.add(row["unit"])
        if len(issuers) > 1 or len(units) > 1:
            raise ValueError("请仅提供同一标的、同一货币单位的财报")
        order = (available, int(row.get("vintage_seq") or 1), str(row.get("accn") or ""))
        for key, value in values.items():
            if kind == "INSTANT" and key not in _BALANCES and key not in _TTM:
                continue
            if kind == "TTM" and key in _FLOWS:
                key += "_ttm"
            group = "INSTANT" if key in _BALANCES or key in _TTM else kind
            ident = (end, group, key)
            if ident not in chosen or order > chosen[ident][0]:
                chosen[ident] = (order, value)
            elif order == chosen[ident][0] and value != chosen[ident][1]:
                # Two values without an ordering key cannot be resolved by input order.
                chosen[ident] = (order, None)

    periods = defaultdict(lambda: defaultdict(dict))
    for (end, kind, key), (_, value) in chosen.items():
        periods[end][kind][key] = value
    quarters = []
    statements = []
    for end, groups in sorted(periods.items()):
        year = groups.get("ANNUAL_FY", {})
        if annual_only and not year:
            continue
        row = {"period_end": end.isoformat(), **groups.get("INSTANT", {}), **year}
        if "Q_STANDALONE" in groups:
            quarters.append((end, groups["Q_STANDALONE"]))
        recent = quarters[-4:]
        if len(recent) == 4 and recent[-1][0] == end and all(
            75 <= (b[0] - a[0]).days <= 105 for a, b in zip(recent, recent[1:])
        ):
            for key in _FLOWS:
                amounts = [q.get(key) for _, q in recent]
                if key not in year and None not in amounts and not annual_only:
                    row.setdefault(key + "_ttm", finite(sum(amounts)))
        statements.append(row)
    return statements


def compute_fundamental_factors(
    filings: Iterable[Mapping], as_of_date, market_cap=None, *, max_age_days: int = 550,
) -> dict[str, float | None]:
    """Market cap must be observed at the cutoff. ROE uses ending book equity.

    Assets for YoY and average assets must be from comparable fiscal periods
    (including 52/53-week years). A stale economic period stays stale on amendment.
    """
    statements = select_pit_statements(filings, as_of_date)
    cutoff = _timestamp(as_of_date).date()
    if not statements or (cutoff - period_end(statements[-1])).days > max_age_days:
        return dict.fromkeys(FUNDAMENTAL_IDS)
    latest = statements[-1]
    end = period_end(latest)
    prior = next((s for s in reversed(statements[:-1]) if 350 <= (end - period_end(s)).days <= 380), {})
    cap = finite(market_cap) if market_cap is not None else latest.get("market_cap")
    assets, old = latest.get("total_assets"), prior.get("total_assets")
    equity = latest.get("equity")
    income = latest.get("net_income_ttm", latest.get("net_income"))
    ocf = latest.get("ocf_ttm", latest.get("ocf"))
    gross = latest.get("gross_profit_ttm", latest.get("gross_profit"))
    average = assets / 2 + old / 2 if assets is not None and old is not None else None
    return {
        "earnings_yield_pit": ratio(income, cap),
        "book_to_market_pit": ratio(equity, cap),
        "roe_pit": ratio(income, equity),
        "gross_profitability_pit": ratio(gross, assets),
        "asset_growth_pit": ratio(assets - old, old) if average is not None else None,
        "accruals_ratio_pit": ratio(income - ocf, average) if income is not None and ocf is not None else None,
    }
