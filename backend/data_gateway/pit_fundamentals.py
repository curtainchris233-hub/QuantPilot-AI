"""Point-in-Time (PIT) disclosure & availability guard for financial fundamentals (v4.5 B02 / A12).

Enforces two non-negotiable invariants from Manual v1.1 §5.1 & §8.3:
1. Missing / unavailable / PIT-excluded metrics MUST be represented as ``None`` (JSON ``null``),
   NEVER coerced to ``0`` or ``0.0`` (while genuine reported ``0.0`` values are preserved).
2. Historical / ``as_of_utc`` evaluations MUST exclude any fundamental snapshot whose
   ``available_at_utc`` (or ``disclosed_at_utc``) is later than the evaluation cutoff, or lacks
   verifiable availability on or before ``as_of_utc``.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import math
from typing import Any, Dict, List, Optional, Tuple

FUNDAMENTAL_METRIC_KEYS: Tuple[str, ...] = (
    "sector",
    "industry",
    "market_cap",
    "pe_ttm",
    "forward_pe",
    "pb",
    "ps_ttm",
    "ev_ebitda",
    "peg_ratio",
    "roe",
    "gross_margin",
    "operating_margin",
    "revenue_growth_yoy",
    "earnings_growth_yoy",
    "debt_to_equity",
    "current_ratio",
    "free_cash_flow",
    "total_revenue",
    "fcf_to_revenue",
    "dividend_yield",
    "beta",
    "next_earnings_days",
)

EXTENDED_FINANCIAL_KEYS: Tuple[str, ...] = (
    "net_income",
    "operating_cash_flow",
    "total_assets",
    "total_liabilities",
    "shareholders_equity",
    "diluted_shares",
    "roic",
)

_MARKET_LIVE_VALUATION_KEYS: Tuple[str, ...] = (
    "market_cap",
    "pe_ttm",
    "forward_pe",
    "pb",
    "ps_ttm",
    "ev_ebitda",
    "peg_ratio",
    "dividend_yield",
    "beta",
    "next_earnings_days",
)

_STRING_METRIC_KEYS = frozenset({"sector", "industry"})
_INT_METRIC_KEYS = frozenset({"next_earnings_days"})
_MISSING_TEXT = frozenset({"", "nan", "none", "nat", "null", "<na>"})


def nullable_date_text(value: Any) -> Optional[str]:
    """Recognize missing scalars before datetime handling (pandas NaT is a datetime)."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text.lower() in _MISSING_TEXT else text


def latest_sec_report_period(sec: Dict[str, Any]) -> Optional[str]:
    """The primary metric may be annual even when newer quarterly facts exist."""
    periods = sec.get("periods") or {}
    candidates = [(sec.get("sec_filing") or {}).get("report_period")]
    for kind in ("annual", "quarterly"):
        candidates.extend(row.get("end") for row in periods.get(kind) or [])
    ends = []
    for value in candidates:
        raw = nullable_date_text(value)
        if raw:
            try:
                ends.append(date.fromisoformat(raw).isoformat())
            except ValueError:
                continue
    return max(ends, default=None)


def _clean_financial_fields(value: Any, key: str = "") -> Any:
    """Clean nested periods, individual filings and provenance without mutating the source."""
    if isinstance(value, dict):
        return {k: _clean_financial_fields(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_financial_fields(v) for v in value]
    if key in {"filed", "start", "end", "date", "data_as_of"} or key.endswith(
        ("_date", "_utc", "_at", "period_end", "period_start", "_fy_end")
    ):
        return nullable_date_text(value)
    if key in {"value", "val"} and nullable_date_text(value) is None:
        return None
    return value


def parse_utc_datetime(
    ts: Any,
    *,
    end_of_day_if_date: bool = False,
) -> Optional[datetime]:
    """Parse datetime or ISO-8601 string into timezone-aware UTC datetime."""
    raw = nullable_date_text(ts)
    if raw is None:
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        suffix = "T23:59:59+00:00" if end_of_day_if_date else "T00:00:00+00:00"
        raw = f"{raw}{suffix}"
    elif raw.endswith("Z"):
        raw = f"{raw[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_utc_iso(ts: Any, *, end_of_day_if_date: bool = False) -> Optional[str]:
    dt = parse_utc_datetime(ts, end_of_day_if_date=end_of_day_if_date)
    return dt.isoformat() if dt is not None else None


def to_naive_utc(ts: Any) -> Optional[datetime]:
    dt = parse_utc_datetime(ts)
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _sanitize_metric_value(key: str, val: Any) -> Any:
    if val is None:
        return None
    if key in _STRING_METRIC_KEYS:
        s = str(val).strip()
        return None if s.lower() in _MISSING_TEXT else s
    if isinstance(val, bool):
        return None
    if key in _INT_METRIC_KEYS:
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(f):
            return None
        return int(round(f))
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def attach_pit_metadata(
    snapshot: Dict[str, Any],
    *,
    disclosed_at_utc: Any = None,
    available_at_utc: Any = None,
) -> Dict[str, Any]:
    """Attach canonical disclosed_at_utc / available_at_utc metadata and sanitize NaN/Inf -> None."""
    out = _clean_financial_fields(snapshot)
    prov = dict(out.get("provenance") or {})

    for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS):
        if k in out:
            out[k] = _sanitize_metric_value(k, out.get(k))

    disc_dt = parse_utc_datetime(
        disclosed_at_utc
        if disclosed_at_utc is not None
        else (out.get("disclosed_at_utc") or prov.get("disclosed_at_utc"))
    )
    avail_dt = parse_utc_datetime(
        available_at_utc
        if available_at_utc is not None
        else (out.get("available_at_utc") or prov.get("available_at_utc"))
    )

    availability_supplied = (
        available_at_utc is not None or "available_at_utc" in out or "available_at_utc" in prov
    )
    if disc_dt is not None and avail_dt is not None:
        if avail_dt < disc_dt:
            avail_dt = disc_dt
    elif not availability_supplied and disc_dt is not None:
        avail_dt = disc_dt
    elif not availability_supplied:
        mkt = str(out.get("market") or "").lower()
        q_status = str(prov.get("quality_status") or "").upper()
        if mkt != "crypto" and q_status != "UNAVAILABLE":
            avail_dt = parse_utc_datetime(prov.get("fetched_at"))

    disc_iso = disc_dt.isoformat() if disc_dt is not None else None
    avail_iso = avail_dt.isoformat() if avail_dt is not None else None

    out["disclosed_at_utc"] = disc_iso
    out["available_at_utc"] = avail_iso
    prov["disclosed_at_utc"] = disc_iso
    prov["available_at_utc"] = avail_iso

    mkt_lower = str(out.get("market") or "").lower()
    q_upper = str(prov.get("quality_status") or "").upper()
    default_status = (
        "NOT_APPLICABLE_CRYPTO"
        if mkt_lower == "crypto"
        else ("UNAVAILABLE" if q_upper == "UNAVAILABLE" else "LIVE_LATEST")
    )
    out.setdefault("pit_filtered", False)
    out.setdefault("pit_status", default_status)
    prov.setdefault("pit_filtered", bool(out["pit_filtered"]))
    prov.setdefault("pit_status", out["pit_status"])
    out["provenance"] = prov
    return out


def validate_as_of_utc(as_of_utc: Optional[Any]) -> Optional[str]:
    """Validate optional as_of_utc cutoff; return normalized ISO-8601 UTC string or None."""
    if as_of_utc is None:
        return None
    if isinstance(as_of_utc, str) and as_of_utc.strip() == "":
        raise ValueError(f"Invalid as_of_utc timestamp: {as_of_utc!r}")
    cutoff_dt = parse_utc_datetime(as_of_utc, end_of_day_if_date=True)
    if cutoff_dt is None:
        raise ValueError(f"Invalid as_of_utc timestamp: {as_of_utc!r}")
    return cutoff_dt.isoformat()


def _is_fact_eligible_as_of(fact: Any, cutoff_dt: datetime) -> bool:
    if not isinstance(fact, dict):
        return False
    filed = fact.get("filed") or fact.get("filing_date") or fact.get("disclosed_at_utc") or fact.get("available_at_utc")
    filed_dt = parse_utc_datetime(filed, end_of_day_if_date=True)
    return filed_dt is not None and filed_dt <= cutoff_dt


def _filter_structured_period(
    period: Any,
    cutoff_dt: datetime,
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Filter a structured SEC period dict per-fact against `cutoff_dt`.

    Returns `(filtered_period_or_None, dropped_any_fact)`.
    """
    if not isinstance(period, dict):
        return None, False

    raw_facts = period.get("facts")
    if isinstance(raw_facts, dict) and raw_facts:
        kept_facts: Dict[str, Dict[str, Any]] = {}
        dropped_any = False
        for metric_key, fact in raw_facts.items():
            if _is_fact_eligible_as_of(fact, cutoff_dt):
                kept_facts[metric_key] = dict(fact)
            else:
                dropped_any = True
        if not kept_facts:
            return None, True

        rebuilt = dict(period)
        rebuilt["facts"] = kept_facts
        fact_field_map = (
            ("revenue", "revenue"),
            ("gross_profit", "gross_profit"),
            ("operating_income", "operating_income"),
            ("net_income", "net_income"),
            ("ocf", "ocf"),
            ("capex", "capex"),
            ("total_assets", "total_assets"),
            ("total_liabilities", "total_liabilities"),
            ("stockholders_equity", "stockholders_equity"),
            ("long_term_debt", "long_term_debt"),
            ("current_assets", "current_assets"),
            ("current_liabilities", "current_liabilities"),
            ("diluted_shares", "diluted_shares"),
        )
        for period_key, fact_key in fact_field_map:
            rebuilt[period_key] = (
                kept_facts[fact_key].get("value") if fact_key in kept_facts else None
            )

        rev = _sanitize_metric_value("total_revenue", rebuilt.get("revenue"))
        gp = _sanitize_metric_value("total_revenue", rebuilt.get("gross_profit"))
        oi = _sanitize_metric_value("total_revenue", rebuilt.get("operating_income"))
        ocf = _sanitize_metric_value("operating_cash_flow", rebuilt.get("ocf"))
        capex = _sanitize_metric_value("operating_cash_flow", rebuilt.get("capex"))
        rebuilt["fcf"] = round(ocf - abs(capex), 2) if (ocf is not None and capex is not None) else None
        rebuilt["gross_margin"] = round(gp / rev, 4) if (gp is not None and rev is not None and rev > 0) else None
        rebuilt["operating_margin"] = round(oi / rev, 4) if (oi is not None and rev is not None and rev > 0) else None

        filed_dates = [str(f.get("filed") or "")[:10] for f in kept_facts.values() if f.get("filed")]
        rebuilt["filed"] = max(filed_dates) if filed_dates else None
        primary_f = (
            kept_facts.get("revenue")
            or kept_facts.get("net_income")
            or next(iter(kept_facts.values()), None)
        )
        if primary_f:
            rebuilt["form"] = primary_f.get("form")
            rebuilt["accn"] = primary_f.get("accn")
            rebuilt["sec_url"] = primary_f.get("sec_url")
            rebuilt["currency"] = primary_f.get("currency")
        return rebuilt, dropped_any

    # Period dict without per-fact dict: filter on period-level `filed`
    if _is_fact_eligible_as_of(period, cutoff_dt):
        return dict(period), False
    return None, True


def _reconstruct_snapshot_from_structured_pit(
    out: Dict[str, Any],
    cutoff_dt: datetime,
    cutoff_iso: str,
    effective_avail: Optional[datetime],
) -> Optional[Dict[str, Any]]:
    """Reconstruct PIT-clean metrics per-fact when structured SEC periods/facts exist."""
    raw_companyfacts = out.get("sec_companyfacts")
    if isinstance(raw_companyfacts, dict) and isinstance(raw_companyfacts.get("facts"), dict):
        from data_gateway.openbb_providers import parse_sec_companyfacts

        reparsed = parse_sec_companyfacts(raw_companyfacts, as_of_utc=cutoff_iso, cik=out.get("cik"))
        reconstructed = dict(out)
        reconstructed.update(reparsed)
        # Clear live market valuation fields if snapshot-level availability exceeded cutoff
        if effective_avail is None or effective_avail > cutoff_dt:
            for k in _MARKET_LIVE_VALUATION_KEYS:
                if k in reconstructed:
                    reconstructed[k] = None
        has_any = any(
            reconstructed.get(k) is not None
            for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS)
        )
        prov = dict(reconstructed.get("provenance") or {})
        if not has_any:
            for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS):
                if k in reconstructed or k in FUNDAMENTAL_METRIC_KEYS:
                    reconstructed[k] = None
            reconstructed["pit_filtered"] = True
            reconstructed["pit_status"] = "PIT_EXCLUDED_FUTURE"
            prov["pit_filtered"] = True
            prov["pit_status"] = "PIT_EXCLUDED_FUTURE"
            prov["quality_status"] = "PIT_FILTERED"
        else:
            dropped = bool(effective_avail is None or effective_avail > cutoff_dt)
            reconstructed["pit_filtered"] = dropped
            reconstructed["pit_status"] = "PIT_RECONSTRUCTED" if dropped else "PIT_PASS"
            prov["pit_filtered"] = dropped
            prov["pit_status"] = reconstructed["pit_status"]
            prov["disclosed_at_utc"] = reconstructed.get("disclosed_at_utc")
            prov["available_at_utc"] = reconstructed.get("available_at_utc")
        reconstructed["provenance"] = prov
        return reconstructed

    periods = out.get("periods")
    facts_prov = out.get("facts_provenance")
    has_structured_periods = isinstance(periods, dict) and (
        bool(periods.get("annual")) or bool(periods.get("quarterly"))
    )
    has_structured_facts = isinstance(facts_prov, dict) and bool(facts_prov)
    if not has_structured_periods and not has_structured_facts:
        return None

    dropped_any = False
    kept_annual: List[Dict[str, Any]] = []
    kept_quarterly: List[Dict[str, Any]] = []

    if has_structured_periods:
        for p in periods.get("annual") or []:
            fp, dropped = _filter_structured_period(p, cutoff_dt)
            dropped_any = dropped_any or dropped
            if fp is not None:
                kept_annual.append(fp)
        for p in periods.get("quarterly") or []:
            fp, dropped = _filter_structured_period(p, cutoff_dt)
            dropped_any = dropped_any or dropped
            if fp is not None:
                kept_quarterly.append(fp)
        kept_annual.sort(key=lambda item: str(item.get("end") or ""), reverse=True)
        kept_quarterly.sort(key=lambda item: str(item.get("end") or ""), reverse=True)

    kept_facts_prov: Dict[str, Dict[str, Any]] = {}
    if has_structured_facts:
        for fk, fval in facts_prov.items():
            if _is_fact_eligible_as_of(fval, cutoff_dt):
                kept_facts_prov[fk] = dict(fval)
            else:
                dropped_any = True

    prov = dict(out.get("provenance") or {})
    if not kept_annual and not kept_quarterly and not kept_facts_prov:
        for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS):
            if k in out or k in FUNDAMENTAL_METRIC_KEYS:
                out[k] = None
        if has_structured_periods:
            out["periods"] = {"annual": [], "quarterly": []}
        if has_structured_facts:
            out["facts_provenance"] = {}
        if "metric_traces" in out:
            out["metric_traces"] = {}
        out["sec_filing"] = None
        out["pit_filtered"] = True
        out["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["pit_filtered"] = True
        prov["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["quality_status"] = "PIT_FILTERED"
        out["provenance"] = prov
        return out

    # If nothing was dropped and snapshot availability already passes, preserve as PIT_PASS
    if not dropped_any and effective_avail is not None and effective_avail <= cutoff_dt:
        out["pit_filtered"] = False
        out["pit_status"] = "PIT_PASS"
        prov["pit_filtered"] = False
        prov["pit_status"] = "PIT_PASS"
        out["provenance"] = prov
        return out

    # Reconstruct flat metrics strictly from surviving PIT-eligible periods/facts
    if has_structured_periods:
        out["periods"] = {"annual": kept_annual, "quarterly": kept_quarterly}

    latest_p = kept_annual[0] if kept_annual else (kept_quarterly[0] if kept_quarterly else None)
    prior_p = kept_annual[1] if len(kept_annual) >= 2 else (kept_quarterly[1] if (not kept_annual and len(kept_quarterly) >= 2) else None)

    if effective_avail is None or effective_avail > cutoff_dt:
        for k in _MARKET_LIVE_VALUATION_KEYS:
            if k in out:
                out[k] = None

    if latest_p is not None:
        rev = _sanitize_metric_value("total_revenue", latest_p.get("revenue"))
        prev_rev = _sanitize_metric_value("total_revenue", prior_p.get("revenue")) if prior_p else None
        gp = _sanitize_metric_value("total_revenue", latest_p.get("gross_profit"))
        oi = _sanitize_metric_value("total_revenue", latest_p.get("operating_income"))
        ni = _sanitize_metric_value("net_income", latest_p.get("net_income"))
        prev_ni = _sanitize_metric_value("net_income", prior_p.get("net_income")) if prior_p else None
        ocf = _sanitize_metric_value("operating_cash_flow", latest_p.get("ocf"))
        capex = _sanitize_metric_value("operating_cash_flow", latest_p.get("capex"))
        assets = _sanitize_metric_value("total_assets", latest_p.get("total_assets"))
        liab = _sanitize_metric_value("total_liabilities", latest_p.get("total_liabilities"))
        eq = _sanitize_metric_value("shareholders_equity", latest_p.get("stockholders_equity"))
        ltd = _sanitize_metric_value("total_liabilities", latest_p.get("long_term_debt"))
        ca = _sanitize_metric_value("total_assets", latest_p.get("current_assets"))
        cl = _sanitize_metric_value("total_liabilities", latest_p.get("current_liabilities"))
        shares = _sanitize_metric_value("diluted_shares", latest_p.get("diluted_shares"))

        fcf = round(ocf - abs(capex), 2) if (ocf is not None and capex is not None) else None
        debt_val = ltd if ltd is not None else liab
        ic = (eq + max(0.0, ltd or 0.0)) if eq is not None else None

        out["total_revenue"] = rev
        out["net_income"] = ni
        out["operating_cash_flow"] = ocf
        out["total_assets"] = assets
        out["total_liabilities"] = liab
        out["shareholders_equity"] = eq
        if "diluted_shares" in out or shares is not None:
            out["diluted_shares"] = shares
        out["free_cash_flow"] = fcf
        out["fcf_to_revenue"] = round(fcf / rev, 4) if (fcf is not None and rev is not None and rev > 0) else None
        out["gross_margin"] = round(gp / rev, 4) if (gp is not None and rev is not None and rev > 0) else None
        out["operating_margin"] = round(oi / rev, 4) if (oi is not None and rev is not None and rev > 0) else None
        out["roe"] = round(ni / eq, 4) if (ni is not None and eq is not None and eq > 0) else None
        out["current_ratio"] = round(ca / cl, 4) if (ca is not None and cl is not None and cl > 0) else None
        out["debt_to_equity"] = round((debt_val / eq) * 100.0, 2) if (debt_val is not None and eq is not None and eq > 0) else None
        out["roic"] = round((oi * 0.79) / ic, 4) if (oi is not None and ic is not None and ic > 0) else None
        out["revenue_growth_yoy"] = (
            round((rev - prev_rev) / prev_rev, 4)
            if (rev is not None and prev_rev is not None and prev_rev > 0)
            else None
        )
        out["earnings_growth_yoy"] = (
            round((ni - prev_ni) / prev_ni, 4)
            if (ni is not None and prev_ni is not None and prev_ni > 0)
            else None
        )
        if isinstance(latest_p.get("facts"), dict):
            kept_facts_prov = {
                **kept_facts_prov,
                **{k: dict(v) for k, v in latest_p["facts"].items()},
            }
        # Rebuild metric_traces strictly from surviving PIT-eligible periods so no future numbers leak
        ccy = latest_p.get("currency") or out.get("reporting_currency") or out.get("financial_currency")
        p_end = latest_p.get("end")
        p_pair = f"{p_end} vs {prior_p.get('end')}" if prior_p and prior_p.get("end") else p_end
        rebuilt_traces: Dict[str, Dict[str, Any]] = {}
        rebuilt_traces["gross_margin"] = {
            "value": out["gross_margin"],
            "formula": "gross_profit / revenue",
            "numerator": gp,
            "denominator": rev,
            "period": p_end,
            "currency": ccy,
            "unit": "ratio",
            "status": "OK" if out["gross_margin"] is not None else "MISSING_INPUT",
            "note_zh": "毛利润 ÷ 营业总收入（PIT 重建）",
        }
        rebuilt_traces["operating_margin"] = {
            "value": out["operating_margin"],
            "formula": "operating_income / revenue",
            "numerator": oi,
            "denominator": rev,
            "period": p_end,
            "currency": ccy,
            "unit": "ratio",
            "status": "OK" if out["operating_margin"] is not None else "MISSING_INPUT",
            "note_zh": "营业利润 ÷ 营业总收入（PIT 重建）",
        }
        rebuilt_traces["roe"] = {
            "value": out["roe"],
            "formula": "net_income / stockholders_equity",
            "numerator": ni,
            "denominator": eq,
            "period": p_end,
            "currency": ccy,
            "unit": "ratio",
            "status": "OK" if out["roe"] is not None else ("NON_POSITIVE_EQUITY" if (eq is not None and eq <= 0) else "MISSING_INPUT"),
            "note_zh": "净利润 ÷ 股东权益（PIT 重建）",
        }
        debt_basis = "long_term_debt / stockholders_equity" if ltd is not None else "total_liabilities / stockholders_equity"
        rebuilt_traces["debt_to_equity"] = {
            "value": out["debt_to_equity"],
            "ratio": round(debt_val / eq, 4) if (debt_val is not None and eq is not None and eq > 0) else None,
            "unit": "%",
            "basis": debt_basis,
            "formula": f"({debt_basis}) * 100%",
            "numerator": debt_val,
            "denominator": eq,
            "period": p_end,
            "currency": ccy,
            "status": "OK" if out["debt_to_equity"] is not None else ("NON_POSITIVE_EQUITY" if (eq is not None and eq <= 0) else "MISSING_INPUT"),
            "note_zh": "债务 ÷ 股东权益（单位：%，PIT 重建）",
        }
        rebuilt_traces["roic"] = {
            "value": out["roic"],
            "formula": "operating_income * (1 - tax_rate) / (stockholders_equity + max(0, long_term_debt))",
            "tax_rate": 0.21,
            "tax_rate_mode": "21pct_assumed",
            "numerator": round(oi * 0.79, 2) if oi is not None else None,
            "denominator": round(ic, 2) if ic is not None else None,
            "period": p_end,
            "currency": ccy,
            "unit": "ratio",
            "status": "OK" if out["roic"] is not None else ("NON_POSITIVE_INVESTED_CAPITAL" if (ic is not None and ic <= 0) else "MISSING_INPUT"),
            "note_zh": "NOPAT ÷ 投入资本（采用 21.0% 假设税率，PIT 重建）",
        }
        rebuilt_traces["revenue_growth_yoy"] = {
            "value": out["revenue_growth_yoy"],
            "formula": "(revenue - prev_revenue) / prev_revenue",
            "numerator": round(rev - prev_rev, 2) if (rev is not None and prev_rev is not None) else None,
            "denominator": prev_rev,
            "period": p_pair,
            "currency": ccy,
            "unit": "ratio",
            "status": (
                "OK"
                if out["revenue_growth_yoy"] is not None
                else ("PRIOR_NON_POSITIVE" if (prev_rev is not None and prev_rev <= 0) else "MISSING_PRIOR")
            ),
            "note_zh": "上期营收为负或零，同比增速无意义" if (prev_rev is not None and prev_rev <= 0) else "连续两期年度营收同比增速（PIT 重建）",
        }
        rebuilt_traces["earnings_growth_yoy"] = {
            "value": out["earnings_growth_yoy"],
            "formula": "(net_income - prev_net_income) / prev_net_income",
            "numerator": round(ni - prev_ni, 2) if (ni is not None and prev_ni is not None) else None,
            "denominator": prev_ni,
            "period": p_pair,
            "currency": ccy,
            "unit": "ratio",
            "status": (
                "OK"
                if out["earnings_growth_yoy"] is not None
                else ("PRIOR_NON_POSITIVE" if (prev_ni is not None and prev_ni <= 0) else "MISSING_PRIOR")
            ),
            "note_zh": "上期净利润为负或零，同比增速无意义" if (prev_ni is not None and prev_ni <= 0) else "连续两期年度净利润同比增速（PIT 重建）",
        }
        if "metric_traces" in out or rebuilt_traces:
            out["metric_traces"] = rebuilt_traces

        out["sec_filing"] = {
            "cik": out.get("cik"),
            "form": latest_p.get("form"),
            "accession_number": latest_p.get("accn"),
            "filing_date": latest_p.get("filed"),
            "report_period": latest_p.get("end"),
            "url": latest_p.get("sec_url"),
            "currency": latest_p.get("currency"),
        }
    else:
        if "metric_traces" in out:
            out["metric_traces"] = {}
        # Only facts_provenance present: keep only metrics backed by eligible facts
        for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS):
            if k in _STRING_METRIC_KEYS:
                continue
            if k in kept_facts_prov:
                out[k] = _sanitize_metric_value(k, kept_facts_prov[k].get("value"))
            elif k in out:
                out[k] = None

    if has_structured_facts or kept_facts_prov:
        out["facts_provenance"] = kept_facts_prov

    all_filed: List[str] = []
    for p in (*kept_annual, *kept_quarterly):
        if p.get("filed"):
            all_filed.append(str(p["filed"])[:10])
    for f in kept_facts_prov.values():
        if isinstance(f, dict) and f.get("filed"):
            all_filed.append(str(f["filed"])[:10])
    max_filed = max(all_filed) if all_filed else None
    recon_iso = f"{max_filed}T23:59:59+00:00" if max_filed else None
    out["disclosed_at_utc"] = recon_iso
    out["available_at_utc"] = recon_iso
    out["pit_filtered"] = True
    out["pit_status"] = "PIT_RECONSTRUCTED"
    prov["disclosed_at_utc"] = recon_iso
    prov["available_at_utc"] = recon_iso
    prov["pit_filtered"] = True
    prov["pit_status"] = "PIT_RECONSTRUCTED"
    out["provenance"] = prov
    return out


def apply_fundamentals_pit_guard(
    snapshot: Optional[Dict[str, Any]],
    as_of_utc: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """Enforce point-in-time cutoff on a fundamentals snapshot without ever coercing None to 0."""
    cutoff_iso = validate_as_of_utc(as_of_utc)
    if not isinstance(snapshot, dict):
        return snapshot

    out = attach_pit_metadata(snapshot)
    if cutoff_iso is None:
        return out

    cutoff_dt = parse_utc_datetime(cutoff_iso)
    assert cutoff_dt is not None
    prov = dict(out.get("provenance") or {})
    out["as_of_utc"] = cutoff_iso
    prov["as_of_utc"] = cutoff_iso

    q_upper = str(prov.get("quality_status") or out.get("quality_status") or "").upper()
    src_lower = str(prov.get("source") or out.get("source") or "").strip().lower()
    has_any_metric = any(
        out.get(k) is not None for k in (*FUNDAMENTAL_METRIC_KEYS, *EXTENDED_FINANCIAL_KEYS)
    )
    if q_upper == "UNAVAILABLE" or (src_lower in ("none", "unavailable") and not has_any_metric):
        for k in FUNDAMENTAL_METRIC_KEYS:
            out[k] = None
        for k in EXTENDED_FINANCIAL_KEYS:
            if k in out:
                out[k] = None
        out["pit_filtered"] = False
        out["pit_status"] = "UNAVAILABLE"
        prov["quality_status"] = "UNAVAILABLE"
        prov["pit_filtered"] = False
        prov["pit_status"] = "UNAVAILABLE"
        out["provenance"] = prov
        return out

    mkt_lower = str(out.get("market") or "").lower()
    disc_dt = parse_utc_datetime(out.get("disclosed_at_utc"))
    avail_dt = parse_utc_datetime(out.get("available_at_utc"))
    candidates = [dt for dt in (disc_dt, avail_dt) if dt is not None]
    effective_avail = (
        max(candidates)
        if candidates
        else parse_utc_datetime(prov.get("fetched_at"))
    )

    if mkt_lower == "crypto":
        if effective_avail is None or effective_avail > cutoff_dt:
            out["market_cap"] = None
            out["beta"] = None
        out["pit_filtered"] = False
        out["pit_status"] = "NOT_APPLICABLE_CRYPTO"
        prov["pit_filtered"] = False
        prov["pit_status"] = "NOT_APPLICABLE_CRYPTO"
        out["provenance"] = prov
        return out

    # Per-fact / per-period PIT reconstruction when structured SEC periods/facts exist
    structured_res = _reconstruct_snapshot_from_structured_pit(
        out, cutoff_dt, cutoff_iso, effective_avail
    )
    if structured_res is not None:
        return structured_res

    if effective_avail is None or effective_avail > cutoff_dt:
        for k in FUNDAMENTAL_METRIC_KEYS:
            out[k] = None
        for k in EXTENDED_FINANCIAL_KEYS:
            if k in out:
                out[k] = None
        out["pit_filtered"] = True
        out["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["pit_filtered"] = True
        prov["pit_status"] = "PIT_EXCLUDED_FUTURE"
        prov["quality_status"] = "PIT_FILTERED"
    else:
        out["pit_filtered"] = False
        out["pit_status"] = "PIT_PASS"
        prov["pit_filtered"] = False
        prov["pit_status"] = "PIT_PASS"

    out["provenance"] = prov
    return out


enforce_fundamentals_pit = apply_fundamentals_pit_guard

