"""Annual accounting identities and independent, nullable diagnostic flags."""

import math

from factor_lab.fundamental_pit import finite, period_end, ratio, statement_values


def _annual(annual_statements):
    dated = {}
    for row in annual_statements:
        end = period_end(row)
        if not end or end.year in dated:
            raise ValueError("请提供每个财年唯一的年度报表，重报数据请先按披露时间筛选")
        dated[end.year] = (end, statement_values(row))
    return sorted(dated.values())[-10:]


def _product(*terms):
    return None if None in terms else finite(math.prod(terms))


def _ratios(row):
    sales, cogs = row.get("revenue"), row.get("cogs")
    profit = row.get("gross_profit")
    if profit is None and sales is not None and cogs is not None:
        profit = sales - cogs
    if cogs is None and sales is not None and profit is not None:
        cogs = sales - profit
    ni, cash = row.get("net_income"), row.get("ocf")
    return {
        "dso": _product(365, ratio(row.get("receivables"), sales)),
        "dio": _product(365, ratio(row.get("inventory"), cogs)),
        "accrual_gap": finite(ni - cash) if ni is not None and cash is not None else None,
        "gross_margin": ratio(profit, sales),
        "debt_to_assets": ratio(row.get("debt"), row.get("total_assets")),
    }


def compute_dupont_series(annual_statements) -> list[dict]:
    """Use year-end book values consistently, including the earliest year.

    Missing EBIT or pretax income affects only the five-factor identity.
    Operating income and long-term debt are not proxies for EBIT and total debt.
    """
    series = []
    for end, row in _annual(annual_statements):
        revenue, income = row.get("revenue"), row.get("net_income")
        assets, equity = row.get("total_assets"), row.get("equity")
        pretax, ebit = row.get("pretax_income"), row.get("ebit")
        margin, turnover, multiplier = ratio(income, revenue), ratio(revenue, assets), ratio(assets, equity)
        tax, interest, operating = ratio(income, pretax), ratio(pretax, ebit), ratio(ebit, revenue)
        roe = ratio(income, equity)
        three = _product(margin, turnover, multiplier)
        five = _product(tax, interest, operating, turnover, multiplier)
        series.append({
            "year": end.year, "period_end": end.isoformat(), "roe": roe,
            "net_margin": margin, "asset_turnover": turnover, "equity_multiplier": multiplier,
            "tax_burden": tax, "interest_burden": interest, "ebit_margin": operating,
            "roe_3_factor": three, "roe_5_factor": five,
            "identity_error_3": finite(abs(three - roe)) if None not in (three, roe) else None,
            "identity_error_5": finite(abs(five - roe)) if None not in (five, roe) else None,
            **_ratios(row),
        })
    return series


def detect_accounting_anomalies(annual_statements) -> dict[str, bool | None]:
    """Latest fiscal year only. None denotes unavailable or non-comparable evidence.

    For positive bases, rising closing AR/sales or inventory/COGS is exactly
    growth outpacing its denominator. No discretionary day threshold is needed.
    """
    observations = _annual(annual_statements)
    latest = observations[-1][1] if observations else {}
    ratios = [_ratios(values) for _, values in observations]

    def last(key, count):
        if len(observations) < count:
            return None
        recent = observations[-count:]
        if any(not 350 <= (b[0] - a[0]).days <= 380 for a, b in zip(recent, recent[1:])):
            return None
        values = [r[key] for r in ratios[-count:]]
        return None if None in values else values

    def rising(key):
        pair = last(key, 2)
        return pair[1] > pair[0] if pair else None

    income, cash = latest.get("net_income"), latest.get("ocf")
    conflict = income is not None and cash is not None and income > 0 > cash
    margins, leverage = last("gross_margin", 3), rising("debt_to_assets")
    return {
        "receivables_vs_revenue_divergence": rising("dso"),
        "inventory_vs_cogs_divergence": rising("dio"),
        "profit_vs_ocf_divergence": conflict or rising("accrual_gap"),
        "gross_margin_deterioration_and_leverage_jump": (
            margins[0] > margins[1] > margins[2] and leverage
            if margins and leverage is not None else None
        ),
    }
