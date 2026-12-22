"""Financial statements, valuations and point-in-time fundamentals."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from data_gateway.cache import TTL_FUNDAMENTALS
from data_gateway.commercial_providers import supports_alpha_vantage, supports_fmp
from data_gateway.openbb_providers import supports_nasdaq, supports_sec_edgar
from data_gateway.providers import normalize_yf_dividend_yield, safe_float, safe_str
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity

from .common import FINANCIAL_STATEMENT_6_FIELDS, FUNDAMENTAL_22_FIELDS, logger
from .sources import _sources


class FundamentalsMixin:
    # ------------------------------------------------------------------
    # Real Financial Fundamentals Snapshot (F7 + MD-6 + v4.5 B02 PIT)
    # ------------------------------------------------------------------
    def get_fundamentals(
        self,
        symbol: str,
        force_refresh: bool = False,
        as_of_utc: Optional[str] = None,
    ) -> Dict[str, Any]:
        from data_gateway.pit_fundamentals import (
            apply_fundamentals_pit_guard,
            attach_pit_metadata,
            latest_sec_report_period,
        )

        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
        cache_key = f"fundamentals:{canonical}"

        if not force_refresh:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict):
                out = dict(cached)
                out["symbol"] = ident["input"]
                prov = dict(out.get("provenance") or {})
                prov["cache_hit"] = True
                out["provenance"] = prov
                return apply_fundamentals_pit_guard(out, as_of_utc=as_of_utc)
            if as_of_utc is not None:
                db_pit_snap = self._get_fundamentals_from_db(ident, ["local_db_pit"])
                if db_pit_snap is not None:
                    return apply_fundamentals_pit_guard(db_pit_snap, as_of_utc=as_of_utc)

        if ident["market"] == "crypto":
            # Crypto spot assets have no corporate 10-K/PE/PB/ROE/earnings statements.
            # Return explicit NOT_APPLICABLE_CRYPTO metadata while preserving market_cap/beta if available.
            crypto_mcap: Optional[float] = None
            crypto_beta: Optional[float] = None
            crypto_name = canonical
            try:
                q_crypto = self.get_quote(canonical)
                crypto_mcap = safe_float(q_crypto.get("market_cap"))
                crypto_name = safe_str(q_crypto.get("name")) or canonical
            except Exception:
                pass
            not_applicable = [
                k for k in FUNDAMENTAL_22_FIELDS if k not in ("market_cap", "beta")
            ]
            crypto_payload: Dict[str, Any] = attach_pit_metadata(
                {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": crypto_name,
                    "market": "crypto",
                    "asset_class": "crypto",
                    "market_timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "financial_currency": ident["currency"],
                    **{k: None for k in FUNDAMENTAL_22_FIELDS},
                    "market_cap": crypto_mcap,
                    "beta": crypto_beta,
                    "not_applicable_fields": not_applicable,
                    "provenance": {
                        "source": "crypto_spot_profile",
                        "quality_status": QualityStatus.EOD if crypto_mcap is not None else QualityStatus.DELAYED,
                        "note": "加密现货资产无公司财报估值指标（PE/PB/ROE/股息/财报日均标为 N/A）",
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": ["crypto_spot_profile"],
                        "cache_hit": False,
                    },
                }
            )
            self.cache.set(cache_key, crypto_payload, ttl_seconds=TTL_FUNDAMENTALS)
            return apply_fundamentals_pit_guard(dict(crypto_payload), as_of_utc=as_of_utc)

        tried: List[str] = []
        info: Dict[str, Any] = {}
        yf_succeeded = False

        # Tier 2a: yfinance .info
        tried.append("yfinance")
        t0 = time.perf_counter()
        try:
            raw_info = self._fetch_yfinance_info(ident)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if isinstance(raw_info, dict) and raw_info:
                info = raw_info
                yf_succeeded = True
                self._record_health("yfinance", elapsed_ms, True)
            else:
                raise RuntimeError(f"yfinance returned empty info for {canonical}")
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._record_health("yfinance", elapsed_ms, False, str(exc))
            logger.warning("yfinance fundamentals failed for %s: %s", canonical, exc)

        # Extract raw yfinance values with strict safe_float / safe_str (no sentinel defaults!)
        yf_pe = safe_float(info.get("trailingPE"))
        yf_pb = safe_float(info.get("priceToBook"))
        yf_mcap = safe_float(info.get("marketCap"))
        rev_growth = safe_float(info.get("revenueGrowth"))
        earn_growth = safe_float(info.get("earningsGrowth"))
        fcf = safe_float(info.get("freeCashflow"))
        tot_rev = safe_float(info.get("totalRevenue"))

        yf_raw_fields: Dict[str, Any] = {
            "sector": safe_str(info.get("sector")),
            "industry": safe_str(info.get("industry")),
            "market_cap": yf_mcap,
            "pe_ttm": yf_pe,
            "forward_pe": safe_float(info.get("forwardPE")),
            "pb": yf_pb,
            "ps_ttm": safe_float(info.get("priceToSalesTrailing12Months")),
            "ev_ebitda": safe_float(info.get("enterpriseToEbitda")),
            "peg_ratio": safe_float(info.get("pegRatio"))
            if safe_float(info.get("pegRatio")) is not None
            else safe_float(info.get("trailingPegRatio")),
            "roe": safe_float(info.get("returnOnEquity")),
            "gross_margin": safe_float(info.get("grossMargins")),
            "operating_margin": safe_float(info.get("operatingMargins")),
            "revenue_growth_yoy": rev_growth,
            "earnings_growth_yoy": earn_growth,
            "debt_to_equity": safe_float(info.get("debtToEquity")),
            "current_ratio": safe_float(info.get("currentRatio")),
            "free_cash_flow": fcf,
            "total_revenue": tot_rev,
            "dividend_yield": normalize_yf_dividend_yield(info),
            "beta": safe_float(info.get("beta")),
        }

        # Tier 2b: Tencent valuation supplement whenever pe_ttm / pb / market_cap is missing (MD-6a)
        tc_fields: Dict[str, Any] = {}
        if ident.get("tencent") and (yf_pe is None or yf_pb is None or yf_mcap is None):
            tried.append("tencent_rt")
            t1 = time.perf_counter()
            try:
                tc_raw = self._fetch_tencent_valuation(ident)
                elapsed_ms = (time.perf_counter() - t1) * 1000.0
                if isinstance(tc_raw, dict):
                    tc_fields = tc_raw
                    self.resilience.record_success("tencent_rt")
                    self._record_health("tencent_rt", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"Tencent valuation empty for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t1) * 1000.0
                self.resilience.record_failure("tencent_rt", str(exc))
                self._record_health(
                    "tencent_rt", elapsed_ms, False, str(exc), was_fallback=True
                )
                logger.warning("Tencent valuation failed for %s: %s", canonical, exc)

        # Tier 2c: SEC EDGAR XBRL audited GAAP fallback/supplement for US equities (OpenBB institutional)
        sec_fields: Dict[str, Any] = {}
        needs_sec_gaap = any(
            yf_raw_fields[k] is None
            for k in ("total_revenue", "gross_margin", "operating_margin", "roe", "free_cash_flow")
        )
        if supports_sec_edgar(ident) and needs_sec_gaap and not self.resilience.is_in_cooldown("sec_edgar"):
            tried.append("sec_edgar")
            t2 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("sec_edgar"):
                    sec_raw = self._fetch_sec_edgar_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t2) * 1000.0
                if isinstance(sec_raw, dict) and any(
                    v is not None for k, v in sec_raw.items() if k != "name"
                ):
                    sec_fields = sec_raw
                    self.resilience.record_success("sec_edgar")
                    self._record_health("sec_edgar", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"SEC EDGAR returned no GAAP fields for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t2) * 1000.0
                self.resilience.record_failure("sec_edgar", str(exc))
                self._record_health("sec_edgar", elapsed_ms, False, str(exc), was_fallback=True)
                logger.debug("SEC EDGAR fundamentals skipped/failed for %s: %s", canonical, exc)

        # Tier 2d: Nasdaq Official Summary supplement for US sector / valuation gaps
        ndq_fields: Dict[str, Any] = {}
        pe_so_far = yf_pe if yf_pe is not None else safe_float(tc_fields.get("pe_ttm"))
        mcap_so_far = yf_mcap if yf_mcap is not None else safe_float(tc_fields.get("market_cap"))
        needs_nasdaq_profile = (
            yf_raw_fields["sector"] is None
            or yf_raw_fields["industry"] is None
            or pe_so_far is None
            or mcap_so_far is None
        )
        if supports_nasdaq(ident) and needs_nasdaq_profile and not self.resilience.is_in_cooldown("nasdaq_api"):
            tried.append("nasdaq_api")
            t3 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("nasdaq_api"):
                    ndq_raw = self._fetch_nasdaq_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t3) * 1000.0
                if isinstance(ndq_raw, dict) and any(v is not None for v in ndq_raw.values()):
                    ndq_fields = ndq_raw
                    self.resilience.record_success("nasdaq_api")
                    self._record_health("nasdaq_api", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"Nasdaq summary empty for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t3) * 1000.0
                self.resilience.record_failure("nasdaq_api", str(exc))
                self._record_health("nasdaq_api", elapsed_ms, False, str(exc), was_fallback=True)
                logger.debug("Nasdaq fundamentals skipped/failed for %s: %s", canonical, exc)

        # Merge using explicit `is not None` so real 0.0 values are NEVER overwritten (MD-6b)
        def _pick_float(*vals: Any) -> Optional[float]:
            for v in vals:
                f = safe_float(v)
                if f is not None:
                    return f
            return None

        pe_ttm = _pick_float(yf_pe, tc_fields.get("pe_ttm"), ndq_fields.get("pe_ttm"))
        pb = _pick_float(yf_pb, tc_fields.get("pb"))
        market_cap = _pick_float(yf_mcap, tc_fields.get("market_cap"), ndq_fields.get("market_cap"))
        forward_pe = _pick_float(yf_raw_fields["forward_pe"], ndq_fields.get("forward_pe"))
        dividend_yield = _pick_float(yf_raw_fields["dividend_yield"], ndq_fields.get("dividend_yield"))

        roe = _pick_float(yf_raw_fields["roe"], sec_fields.get("roe"))
        gross_margin = _pick_float(yf_raw_fields["gross_margin"], sec_fields.get("gross_margin"))
        # Tier 2e: Optional commercial fundamentals (FMP / Alpha Vantage — skipped cleanly when keys unset)
        fmp_fields: Dict[str, Any] = {}
        if supports_fmp(ident) and not self.resilience.is_in_cooldown("fmp"):
            tried.append("fmp")
            t4 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("fmp"):
                    fmp_raw = self._fetch_fmp_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t4) * 1000.0
                if isinstance(fmp_raw, dict) and any(v is not None for v in fmp_raw.values()):
                    fmp_fields = fmp_raw
                    self.resilience.record_success("fmp")
                    self._record_health("fmp", elapsed_ms, True, was_fallback=True)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t4) * 1000.0
                self.resilience.record_failure("fmp", str(exc))
                self._record_health("fmp", elapsed_ms, False, str(exc), was_fallback=True)

        av_fields: Dict[str, Any] = {}
        if supports_alpha_vantage(ident) and (pe_so_far is None or yf_raw_fields["roe"] is None) and not self.resilience.is_in_cooldown("alpha_vantage"):
            tried.append("alpha_vantage")
            t5 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("alpha_vantage"):
                    av_raw = self._fetch_alpha_vantage_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t5) * 1000.0
                if isinstance(av_raw, dict) and any(v is not None for k, v in av_raw.items() if k != "name"):
                    av_fields = av_raw
                    self.resilience.record_success("alpha_vantage")
                    self._record_health("alpha_vantage", elapsed_ms, True, was_fallback=True)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t5) * 1000.0
                self.resilience.record_failure("alpha_vantage", str(exc))
                self._record_health("alpha_vantage", elapsed_ms, False, str(exc), was_fallback=True)

        # Tier 2f: Toolkits V2 fundamentals supplements (Eastmoney US/HK GMAININDICATOR + Sina CN)
        tk_fields: Dict[str, Any] = {}
        if self._is_toolkits_v2_profile():
            if ident["market"] in ("us_equity", "hk_equity") and not self.resilience.is_in_cooldown("eastmoney_gmain"):
                tried.append("eastmoney_gmain")
                t6 = time.perf_counter()
                try:
                    with self.resilience.acquire_slot("eastmoney_gmain"):
                        em_raw = _sources().fetch_eastmoney_us_hk_fundamentals(ident)
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    if isinstance(em_raw, dict) and any(v is not None for k, v in em_raw.items() if k != "name"):
                        tk_fields = em_raw
                        self.resilience.record_success("eastmoney_gmain")
                        self._record_health("eastmoney_gmain", elapsed_ms, True, was_fallback=True)
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    self.resilience.record_failure("eastmoney_gmain", str(exc))
                    self._record_health("eastmoney_gmain", elapsed_ms, False, str(exc), was_fallback=True)
            elif ident["market"] == "a_share" and not self.resilience.is_in_cooldown("sina_cn_financials"):
                tried.append("sina_cn_financials")
                t6 = time.perf_counter()
                try:
                    with self.resilience.acquire_slot("sina_cn_financials"):
                        sn_raw = _sources().fetch_sina_cn_financials(ident)
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    if isinstance(sn_raw, dict) and any(v is not None for v in sn_raw.values()):
                        tk_fields = sn_raw
                        self.resilience.record_success("sina_cn_financials")
                        self._record_health("sina_cn_financials", elapsed_ms, True, was_fallback=True)
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    self.resilience.record_failure("sina_cn_financials", str(exc))
                    self._record_health("sina_cn_financials", elapsed_ms, False, str(exc), was_fallback=True)

        operating_margin = _pick_float(
            yf_raw_fields["operating_margin"],
            sec_fields.get("operating_margin"),
            tk_fields.get("operating_margin"),
            fmp_fields.get("operating_margin"),
            av_fields.get("operating_margin"),
        )
        debt_to_equity = _pick_float(
            yf_raw_fields["debt_to_equity"],
            sec_fields.get("debt_to_equity"),
            tk_fields.get("debt_to_equity"),
            fmp_fields.get("debt_to_equity"),
        )
        current_ratio = _pick_float(
            yf_raw_fields["current_ratio"],
            sec_fields.get("current_ratio"),
            tk_fields.get("current_ratio"),
            fmp_fields.get("current_ratio"),
        )
        fcf_merged = _pick_float(fcf, sec_fields.get("free_cash_flow"))
        tot_rev_merged = _pick_float(tot_rev, sec_fields.get("total_revenue"), tk_fields.get("total_revenue"), av_fields.get("total_revenue"))
        rev_growth_merged = _pick_float(rev_growth, sec_fields.get("revenue_growth_yoy"), tk_fields.get("revenue_growth_yoy"), av_fields.get("revenue_growth_yoy"))
        earn_growth_merged = _pick_float(earn_growth, sec_fields.get("earnings_growth_yoy"), tk_fields.get("earnings_growth_yoy"), av_fields.get("earnings_growth_yoy"))
        pe_ttm = _pick_float(pe_ttm, fmp_fields.get("pe_ttm"), av_fields.get("pe_ttm"))
        pb = _pick_float(pb, fmp_fields.get("pb"), av_fields.get("pb"))
        ps_ttm_merged = _pick_float(yf_raw_fields["ps_ttm"], fmp_fields.get("ps_ttm"), av_fields.get("ps_ttm"))
        ev_ebitda_merged = _pick_float(yf_raw_fields["ev_ebitda"], fmp_fields.get("ev_ebitda"), av_fields.get("ev_ebitda"))
        roe = _pick_float(roe, tk_fields.get("roe"), fmp_fields.get("roe"), av_fields.get("roe"))
        gross_margin = _pick_float(gross_margin, tk_fields.get("gross_margin"), fmp_fields.get("gross_margin"))
        market_cap = _pick_float(market_cap, av_fields.get("market_cap"))
        dividend_yield = _pick_float(dividend_yield, fmp_fields.get("dividend_yield"), av_fields.get("dividend_yield"))

        # Extended financial statement & ROIC fields (V2.0 Phase 1)
        net_income_merged = _pick_float(info.get("netIncomeToCommon"), sec_fields.get("net_income"))
        operating_cash_flow_merged = _pick_float(info.get("operatingCashflow"), sec_fields.get("operating_cash_flow"))
        total_assets_merged = _pick_float(sec_fields.get("total_assets"))
        total_liabilities_merged = _pick_float(sec_fields.get("total_liabilities"))
        shareholders_equity_merged = _pick_float(sec_fields.get("shareholders_equity"))
        roic_merged = _pick_float(sec_fields.get("roic"), fmp_fields.get("roic"))

        sector = (
            yf_raw_fields["sector"]
            if yf_raw_fields["sector"] is not None
            else (safe_str(ndq_fields.get("sector")) or safe_str(av_fields.get("sector")))
        )
        industry = (
            yf_raw_fields["industry"]
            if yf_raw_fields["industry"] is not None
            else (safe_str(ndq_fields.get("industry")) or safe_str(av_fields.get("industry")))
        )

        fcf_to_rev = (
            round(fcf_merged / tot_rev_merged, 4)
            if (fcf_merged is not None and tot_rev_merged is not None and tot_rev_merged > 0)
            else None
        )

        # MD-6c: PEG computation preserving earnings_growth_yoy == 0.0 (never falling back on falsy 0.0!)
        peg_ratio = _pick_float(yf_raw_fields["peg_ratio"], fmp_fields.get("peg_ratio"), av_fields.get("peg_ratio"))
        if peg_ratio is None and pe_ttm is not None and pe_ttm > 0:
            growth = earn_growth_merged if earn_growth_merged is not None else rev_growth_merged
            if growth is not None and growth > 0.01:
                peg_ratio = round(pe_ttm / (growth * 100.0), 2)

        # MD-6d: next_earnings_days strictly in [0, 180], rejecting past timestamps (even -1s ago!)
        next_earnings_days: Optional[int] = None
        ets = safe_float(info.get("earningsTimestamp"))
        if ets is None or ets <= 0:
            ets = safe_float(info.get("earningsTimestampStart"))
        if ets is None or ets <= 0:
            ets = safe_float(info.get("earningsTimestampEnd"))
        if ets is not None and ets > 0:
            now_ts = time.time()
            delta_sec = ets - now_ts
            if 0.0 <= delta_sec <= 180.0 * 86400.0:
                next_earnings_days = int(delta_sec // 86400.0)

        fields: Dict[str, Any] = {
            "sector": sector,
            "industry": industry,
            "market_cap": market_cap,
            "pe_ttm": pe_ttm,
            "forward_pe": _pick_float(forward_pe, av_fields.get("forward_pe")),
            "pb": pb,
            "ps_ttm": ps_ttm_merged,
            "ev_ebitda": ev_ebitda_merged,
            "peg_ratio": peg_ratio,
            "roe": roe,
            "gross_margin": gross_margin,
            "operating_margin": operating_margin,
            "revenue_growth_yoy": rev_growth_merged,
            "earnings_growth_yoy": earn_growth_merged,
            "debt_to_equity": debt_to_equity,
            "current_ratio": current_ratio,
            "free_cash_flow": fcf_merged,
            "total_revenue": tot_rev_merged,
            "fcf_to_revenue": fcf_to_rev,
            "dividend_yield": dividend_yield,
            "beta": _pick_float(yf_raw_fields["beta"], av_fields.get("beta")),
            "next_earnings_days": next_earnings_days,
            "net_income": net_income_merged,
            "operating_cash_flow": operating_cash_flow_merged,
            "total_assets": total_assets_merged,
            "total_liabilities": total_liabilities_merged,
            "shareholders_equity": shareholders_equity_merged,
            "roic": roic_merged,
        }

        has_any_real_metric = any(
            fields[k] is not None for k in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS)
        )
        if has_any_real_metric:
            contributors: List[str] = []
            yf_contributed = yf_succeeded and (
                any(v is not None for v in yf_raw_fields.values())
                or next_earnings_days is not None
            )
            if yf_contributed:
                contributors.append("yfinance")
            tc_contributed = bool(
                (yf_pe is None and safe_float(tc_fields.get("pe_ttm")) is not None)
                or (yf_pb is None and safe_float(tc_fields.get("pb")) is not None)
                or (yf_mcap is None and safe_float(tc_fields.get("market_cap")) is not None)
            )
            if tc_contributed:
                contributors.append("tencent_rt")
            sec_contributed = bool(
                sec_fields
                and any(
                    yf_raw_fields.get(k) is None and safe_float(sec_fields.get(k)) is not None
                    for k in (
                        "total_revenue",
                        "gross_margin",
                        "operating_margin",
                        "roe",
                        "debt_to_equity",
                        "current_ratio",
                        "free_cash_flow",
                        "revenue_growth_yoy",
                        "earnings_growth_yoy",
                        "net_income",
                        "operating_cash_flow",
                        "total_assets",
                        "total_liabilities",
                        "shareholders_equity",
                        "roic",
                    )
                )
            )
            if sec_contributed:
                contributors.append("sec_edgar")
            ndq_contributed = bool(
                ndq_fields
                and (
                    (yf_raw_fields["sector"] is None and safe_str(ndq_fields.get("sector")) is not None)
                    or (yf_raw_fields["industry"] is None and safe_str(ndq_fields.get("industry")) is not None)
                    or (pe_so_far is None and safe_float(ndq_fields.get("pe_ttm")) is not None)
                    or (mcap_so_far is None and safe_float(ndq_fields.get("market_cap")) is not None)
                    or (yf_raw_fields["forward_pe"] is None and safe_float(ndq_fields.get("forward_pe")) is not None)
                    or (yf_raw_fields["dividend_yield"] is None and safe_float(ndq_fields.get("dividend_yield")) is not None)
                )
            )
            if ndq_contributed:
                contributors.append("nasdaq_api")
            if fmp_fields:
                contributors.append("fmp")
            if av_fields:
                contributors.append("alpha_vantage")
            source = "+".join(contributors) if contributors else "yfinance"

            name = (
                safe_str(info.get("shortName"))
                or safe_str(info.get("longName"))
                or safe_str(tc_fields.get("name"))
                or safe_str(sec_fields.get("name"))
                or canonical
            )
            # Trading currency applies to market_cap & share price; financial_currency applies to GAAP/IFRS revenue & FCF.
            currency = safe_str(info.get("currency")) or ident["currency"]
            financial_currency = safe_str(info.get("financialCurrency")) or currency
            now_iso = datetime.now(timezone.utc).isoformat()
            sec_disclosed = sec_fields.get("disclosed_at_utc") if isinstance(sec_fields, dict) else None
            payload: Dict[str, Any] = attach_pit_metadata(
                {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": name,
                    "market": ident["market"],
                    "asset_class": "equity",
                    "market_timezone": ident["timezone"],
                    "currency": currency,
                    "financial_currency": financial_currency,
                    **fields,
                    "provenance": {
                        "source": source,
                        "quality_status": QualityStatus.DELAYED,
                        "fetched_at": now_iso,
                        "fallback_chain_tried": tried,
                        "cache_hit": False,
                    },
                },
                disclosed_at_utc=sec_disclosed,
                available_at_utc=sec_disclosed or now_iso,
            )
            self._upsert_fundamentals_to_db({
                **payload,
                "sec_report_period": latest_sec_report_period(sec_fields) if sec_disclosed else None,
            })
            self.cache.set(cache_key, payload, ttl_seconds=TTL_FUNDAMENTALS)
            return apply_fundamentals_pit_guard(dict(payload), as_of_utc=as_of_utc)

        # Tier 3: SQLAlchemy DB STALE fallback
        db_snapshot = self._get_fundamentals_from_db(ident, tried)
        if db_snapshot is not None:
            return apply_fundamentals_pit_guard(db_snapshot, as_of_utc=as_of_utc)

        # Tier 4: Explicit UNAVAILABLE with all 22 fields strictly None (INV-02)
        unavailable_payload = attach_pit_metadata(
            {
                "symbol": ident["input"],
                "canonical_symbol": canonical,
                "name": canonical,
                "market": ident["market"],
                "asset_class": "equity",
                "market_timezone": ident["timezone"],
                "currency": ident["currency"],
                "financial_currency": ident["currency"],
                **{k: None for k in FUNDAMENTAL_22_FIELDS},
                "provenance": {
                    "source": "none",
                    "quality_status": QualityStatus.UNAVAILABLE,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": False,
                },
            }
        )
        return apply_fundamentals_pit_guard(unavailable_payload, as_of_utc=as_of_utc)
