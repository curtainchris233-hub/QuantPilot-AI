"""Live, batched and stale quote retrieval."""

import time
from concurrent.futures import wait as futures_wait
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set

from data_gateway.cache import TTL_BENCHMARK_QUOTE, TTL_QUOTE
from data_gateway.faults import is_rate_limited
from data_gateway.providers import safe_float, safe_str
from data_gateway.quality import QualityStatus, assess_bar_series_quality, normalize_quality_status
from data_gateway.symbols import default_exchange_for, resolve_symbol_identity

from .common import (
    _QUOTE_BATCH_EXECUTOR,
    BENCHMARK_QUOTE_SYMBOLS,
    QUOTE_BATCH_DEFAULT_TIMEOUT_SEC,
    QUOTE_BATCH_MAX_WORKERS,
    logger,
)
from .contracts import _attach_quote_contract, _data_time_from_bars
from .periods import _merge_unique


class QuotesMixin:
    def _quote_ttl_for_symbol(self, canonical: str) -> int:
        return TTL_BENCHMARK_QUOTE if canonical in BENCHMARK_QUOTE_SYMBOLS else TTL_QUOTE

    def _remember_stale_quote(self, canonical: str, quote_data: Dict[str, Any]) -> None:
        if not isinstance(quote_data, dict):
            return
        if quote_data.get("quality_status") == QualityStatus.UNAVAILABLE:
            return
        price = safe_float(quote_data.get("price"))
        if price is None or price <= 0:
            return
        with self._stale_quotes_lock:
            if len(self._stale_quotes) >= 1024 and canonical not in self._stale_quotes:
                self._stale_quotes.pop(next(iter(self._stale_quotes)))
            self._stale_quotes[canonical] = dict(quote_data)

    def _get_stale_quote(self, ident: Dict[str, str]) -> Optional[Dict[str, Any]]:
        canonical = ident["canonical"]
        with self._stale_quotes_lock:
            hit = self._stale_quotes.get(canonical)
            if hit is None:
                return None
            out = dict(hit)
        out["symbol"] = ident["input"]
        out["canonical_symbol"] = canonical
        out["quality_status"] = QualityStatus.STALE
        out["cache_hit"] = True
        out["timeout_fallback"] = True
        return _attach_quote_contract(
            out,
            market=ident["market"],
            currency=ident["currency"],
            data_time=out.get("updated_at"),
            status="STALE",
        )


    # Fast-fail budget & short negative cache for confirmed nonexistent symbols
    QUOTE_FETCH_BUDGET_SEC: float = 4.5
    TTL_UNAVAILABLE_QUOTE: int = 45

    @staticmethod
    def _is_authoritative_not_found_error(err_msg: str) -> bool:
        """Return True when a live provider cleanly confirms a symbol does not exist
        (as opposed to transient network, rate-limit, server, or missing-API-key errors)."""
        msg = (err_msg or "").strip().lower()
        if not msg or is_rate_limited(msg):
            return False
        transient_markers = (
            "timeout",
            "timed out",
            "500",
            "502",
            "503",
            "504",
            "bad gateway",
            "service unavailable",
            "connection",
            "connecterror",
            "readerror",
            "remoteprotocolerror",
            "ssl",
            "eof",
            "reset",
            "dns",
            "not configured",
            "missing api key",
            "api key",
            "unauthorized",
            "401",
            "403",
            "forbidden",
            "circuit",
            "cooldown",
        )
        if any(tok in msg for tok in transient_markers):
            return False
        not_found_markers = (
            "404",
            "not found",
            "no data",
            "empty",
            "non-positive price",
            "no valid price",
            "no price",
            "invalid symbol",
            "unknown symbol",
            "delisted",
            "no quote",
            "missing quote",
            "no chart",
            "unrecognized",
        )
        return any(tok in msg for tok in not_found_markers)


    # ------------------------------------------------------------------
    # Public Quote API (F4, H1, H2, MD-4, INV-01)
    # ------------------------------------------------------------------
    @staticmethod
    def _quote_from_bars(
        ident: Dict[str, str],
        bars: List[Dict[str, Any]],
        source: str,
        quality_status: str,
        tried: List[str],
        cache_hit: bool,
        latency_ms: float,
        updated_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        last = bars[-1]
        prev = bars[-2] if len(bars) >= 2 else last
        price = float(last["close"])
        prev_close = float(prev["close"])
        change = price - prev_close
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        return _attach_quote_contract({
            "symbol": ident["input"],
            "canonical_symbol": ident["canonical"],
            "name": ident["canonical"],
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "market": ident["market"],
            "market_timezone": ident["timezone"],
            "price": round(price, 4),
            "change": round(change, 4),
            "change_percent": round(change_pct, 2),
            "open": round(float(last["open"]), 4),
            "high": round(float(last["high"]), 4),
            "low": round(float(last["low"]), 4),
            "previous_close": round(prev_close, 4),
            "volume": round(max(0.0, float(last["volume"])), 2),
            "amount": safe_float(last.get("amount")),
            "turnover_rate": safe_float(last.get("turnover_rate")),
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "source": source,
            "quality_status": normalize_quality_status(quality_status),
            "updated_at": updated_at or datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": list(tried),
            "cache_hit": cache_hit,
            "latency_ms": round(latency_ms, 2),
        }, market=ident["market"], currency=ident["currency"], data_time=_data_time_from_bars(bars))

    def get_quote(self, symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
        cache_key = f"quote:{canonical}"
        neg_cache_key = f"quote_neg:{canonical}"

        if force_refresh:
            self.cache.invalidate_prefix(neg_cache_key)
        else:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("quality_status") != QualityStatus.UNAVAILABLE:
                out = dict(cached)
                out["symbol"] = ident["input"]
                out["canonical_symbol"] = canonical
                out["cache_hit"] = True
                out["latency_ms"] = 0.0
                return _attach_quote_contract(
                    out,
                    market=ident["market"],
                    currency=ident["currency"],
                )
            neg_cached = self.cache.get(neg_cache_key)
            if isinstance(neg_cached, dict) and neg_cached.get("quality_status") == QualityStatus.UNAVAILABLE:
                out = dict(neg_cached)
                out["symbol"] = ident["input"]
                out["canonical_symbol"] = canonical
                out["cache_hit"] = True
                out["latency_ms"] = 0.0
                return _attach_quote_contract(
                    out,
                    market=ident["market"],
                    currency=ident["currency"],
                    status="UNAVAILABLE",
                )

        def _compute_quote() -> Dict[str, Any]:
            return self._fetch_quote_uncached(ident, cache_key, force_refresh=force_refresh)

        quote_data, _ = self.resilience.run_coalesced(f"quote:{canonical}:{int(force_refresh)}", _compute_quote)
        out = dict(quote_data)
        out["symbol"] = ident["input"]
        out["canonical_symbol"] = canonical
        return out

    def get_quotes_batch(
        self,
        symbols: Sequence[str],
        *,
        force_refresh: bool = False,
        max_workers: int = QUOTE_BATCH_MAX_WORKERS,
        per_symbol_timeout: float = QUOTE_BATCH_DEFAULT_TIMEOUT_SEC,
    ) -> Dict[str, Dict[str, Any]]:
        """Fetch quotes for multiple symbols concurrently with a hard per-batch deadline.

        Symbols that exceed `per_symbol_timeout` degrade gracefully to stale cache or
        UNAVAILABLE without blocking the batch while the background fetch finishes warming
        the cache for subsequent requests.
        """
        ordered_syms: List[str] = []
        seen_raw: Set[str] = set()
        ident_by_sym: Dict[str, Dict[str, str]] = {}
        for raw in symbols:
            if not raw or raw in seen_raw:
                continue
            seen_raw.add(raw)
            ordered_syms.append(raw)
            try:
                ident_by_sym[raw] = resolve_symbol_identity(raw)
            except Exception:
                pass

        if not ordered_syms:
            return {}

        results: Dict[str, Dict[str, Any]] = {}
        to_fetch: List[str] = []
        has_custom_get_quote = "get_quote" in self.__dict__

        # Fast-path warm cache reads without spawning executor work
        if not force_refresh and not has_custom_get_quote:
            for sym in ordered_syms:
                ident = ident_by_sym.get(sym)
                if ident is None:
                    to_fetch.append(sym)
                    continue
                canonical = ident["canonical"]
                cached = self.cache.get(f"quote:{canonical}")
                if isinstance(cached, dict) and cached.get("quality_status") != QualityStatus.UNAVAILABLE:
                    out = dict(cached)
                    out["symbol"] = ident["input"]
                    out["canonical_symbol"] = canonical
                    out["cache_hit"] = True
                    out["latency_ms"] = 0.0
                    results[sym] = _attach_quote_contract(
                        out,
                        market=ident["market"],
                        currency=ident["currency"],
                    )
                else:
                    to_fetch.append(sym)
        else:
            to_fetch = list(ordered_syms)

        if not to_fetch:
            return results

        def _fallback_quote(sym: str, reason: str) -> Dict[str, Any]:
            ident = ident_by_sym.get(sym)
            if ident is not None:
                stale = self._get_stale_quote(ident)
                if stale is not None:
                    return stale
                cached_any = self.cache.get(f"quote:{ident['canonical']}")
                if isinstance(cached_any, dict) and (safe_float(cached_any.get("price")) or 0.0) > 0:
                    out = dict(cached_any)
                    out["symbol"] = ident["input"]
                    out["canonical_symbol"] = ident["canonical"]
                    out["quality_status"] = QualityStatus.STALE
                    out["cache_hit"] = True
                    return _attach_quote_contract(
                        out,
                        market=ident["market"],
                        currency=ident["currency"],
                        data_time=out.get("updated_at"),
                        status="STALE",
                    )
                return _attach_quote_contract(
                    {
                        "symbol": ident["input"],
                        "canonical_symbol": ident["canonical"],
                        "name": ident["canonical"],
                        "exchange": default_exchange_for(ident),
                        "currency": ident["currency"],
                        "market": ident["market"],
                        "market_timezone": ident["timezone"],
                        "price": 0.0,
                        "change": 0.0,
                        "change_percent": 0.0,
                        "open": 0.0,
                        "high": 0.0,
                        "low": 0.0,
                        "previous_close": 0.0,
                        "volume": 0.0,
                        "source": reason,
                        "quality_status": QualityStatus.UNAVAILABLE,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": [reason],
                        "cache_hit": False,
                        "latency_ms": round(per_symbol_timeout * 1000.0, 2),
                    },
                    market=ident["market"],
                    currency=ident["currency"],
                    status="UNAVAILABLE",
                )
            return {
                "symbol": sym,
                "canonical_symbol": sym,
                "price": 0.0,
                "change": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": reason,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }

        def _run_one(sym: str) -> Dict[str, Any]:
            if force_refresh:
                try:
                    return self.get_quote(sym, force_refresh=True)
                except TypeError:
                    return self.get_quote(sym)
            return self.get_quote(sym)

        timeout_sec = max(0.05, float(per_symbol_timeout))
        future_map = {_QUOTE_BATCH_EXECUTOR.submit(_run_one, sym): sym for sym in to_fetch}
        done, not_done = futures_wait(future_map.keys(), timeout=timeout_sec)

        for fut in done:
            sym = future_map[fut]
            try:
                results[sym] = fut.result()
            except Exception as exc:
                logger.warning("Batch quote fetch failed for %s: %s", sym, exc)
                results[sym] = _fallback_quote(sym, "error_fallback")

        for fut in not_done:
            sym = future_map[fut]
            logger.warning(
                "Batch quote fetch timed out after %.2fs for %s; returning fallback while background fetch completes",
                timeout_sec,
                sym,
            )
            results[sym] = _fallback_quote(sym, "timeout_fallback")

        return results

    def _fetch_quote_uncached(
        self,
        ident: Dict[str, str],
        cache_key: str,
        *,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        canonical = ident["canonical"]
        total_t0 = time.perf_counter()
        budget_sec = float(getattr(self, "QUOTE_FETCH_BUDGET_SEC", 4.5) or 4.5)
        deadline = total_t0 + max(0.5, budget_sec)
        tried: List[str] = []
        failed_live: Set[str] = set()
        deferred_cooldown: List[str] = []
        not_found_confirmations = 0
        yahoo_authoritative_404 = False
        quote_providers = self._effective_quote_providers(ident["market"])
        if quote_providers is None:
            quote_providers = []
            tried.append(f"unsupported_market:{ident['market']}")

        def _try_quote(prov_name: str) -> Optional[Dict[str, Any]]:
            nonlocal not_found_confirmations, yahoo_authoritative_404
            tried.append(prov_name)
            t0 = time.perf_counter()
            was_fallback = len(tried) > 1
            try:
                with self.resilience.acquire_slot(prov_name):
                    raw_quote = self._dispatch_quote_provider(prov_name, ident)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                price_val = safe_float(raw_quote.get("price")) if isinstance(raw_quote, dict) else None
                if price_val is None or price_val <= 0:
                    raise RuntimeError(f"{prov_name} returned non-positive price for {canonical}")

                self.resilience.record_success(prov_name)
                self._record_health(prov_name, elapsed_ms, True, was_fallback=was_fallback)
                total_ms = (time.perf_counter() - total_t0) * 1000.0

                raw_open = safe_float(raw_quote.get("open"))
                open_val = raw_open if (raw_open is not None and raw_open > 0) else price_val
                raw_high = safe_float(raw_quote.get("high"))
                high_val = (
                    max(raw_high, open_val, price_val)
                    if (raw_high is not None and raw_high > 0)
                    else max(open_val, price_val)
                )
                raw_low = safe_float(raw_quote.get("low"))
                low_val = (
                    min(raw_low, open_val, price_val)
                    if (raw_low is not None and raw_low > 0)
                    else min(open_val, price_val)
                )
                raw_prev = safe_float(raw_quote.get("previous_close"))
                prev_val = raw_prev if (raw_prev is not None and raw_prev > 0) else price_val
                raw_vol = safe_float(raw_quote.get("volume"))
                vol_val = max(0.0, raw_vol) if raw_vol is not None else 0.0
                raw_chg = safe_float(raw_quote.get("change"))
                raw_chg_pct = safe_float(raw_quote.get("change_percent"))

                quote_data = {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": safe_str(raw_quote.get("name")) or canonical,
                    "exchange": safe_str(raw_quote.get("exchange")) or default_exchange_for(ident),
                    "currency": safe_str(raw_quote.get("currency")) or ident["currency"],
                    "market": ident["market"],
                    "market_timezone": ident["timezone"],
                    "price": round(price_val, 4),
                    "change": round(raw_chg if raw_chg is not None else (price_val - prev_val), 4),
                    "change_percent": round(
                        raw_chg_pct
                        if raw_chg_pct is not None
                        else ((price_val - prev_val) / prev_val * 100.0 if prev_val > 0 else 0.0),
                        2,
                    ),
                    "open": round(open_val, 4),
                    "high": round(high_val, 4),
                    "low": round(low_val, 4),
                    "previous_close": round(prev_val, 4),
                    "volume": round(vol_val, 2),
                    "amount": safe_float(raw_quote.get("amount")),
                    "turnover_rate": safe_float(raw_quote.get("turnover_rate")),
                    "market_cap": safe_float(raw_quote.get("market_cap")),
                    "pe_ratio": safe_float(raw_quote.get("pe_ratio")),
                    "pb_ratio": safe_float(raw_quote.get("pb_ratio")),
                    "dividend_yield": safe_float(raw_quote.get("dividend_yield")),
                    "fifty_two_week_high": safe_float(raw_quote.get("fifty_two_week_high")),
                    "fifty_two_week_low": safe_float(raw_quote.get("fifty_two_week_low")),
                    "source": raw_quote.get("source") or prov_name,
                    "quality_status": normalize_quality_status(raw_quote.get("quality_status")),
                    "updated_at": raw_quote.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": list(tried),
                    "cache_hit": False,
                    "latency_ms": round(total_ms, 2),
                }
                quote_data = _attach_quote_contract(
                    quote_data,
                    market=ident["market"],
                    currency=ident["currency"],
                    data_time=raw_quote.get("data_time") or raw_quote.get("timestamp"),
                    status="OK",
                )
                self._remember_stale_quote(canonical, quote_data)
                self._save_quote_to_db(quote_data)
                self.cache.set(cache_key, quote_data, ttl_seconds=self._quote_ttl_for_symbol(canonical))
                return dict(quote_data)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                err_str = str(exc)
                is_not_found = self._is_authoritative_not_found_error(err_str)
                if is_not_found:
                    not_found_confirmations += 1
                    if prov_name == "yahoo_v8" and "404" in err_str:
                        yahoo_authoritative_404 = True
                elif yahoo_authoritative_404 and prov_name == "cboe_cdn" and "403" in err_str:
                    # CBOE CDN returns 403 for unknown US tickers; paired with Yahoo HTTP 404 this confirms nonexistent symbol
                    not_found_confirmations += 1
                    is_not_found = True
                # Authoritative symbol-not-found must NOT trip provider circuit-breaker cooldowns for valid symbols
                if not is_not_found:
                    self.resilience.record_failure(prov_name, err_str)
                self._record_health(
                    prov_name, elapsed_ms, False, err_str, was_fallback=was_fallback
                )
                failed_live.add(prov_name)
                logger.warning("Quote fetch failed via %s for %s: %s", prov_name, canonical, exc)
                return None

        # Tier 1: Market-ordered live quote providers (bounded by wall-clock budget & authoritative not-found fast-fail)
        for prov_name in quote_providers:
            if not_found_confirmations >= 2 or yahoo_authoritative_404 or time.perf_counter() >= deadline:
                break
            if yahoo_authoritative_404 and prov_name == "yfinance":
                # yfinance hits the exact same Yahoo backend and wastes 4-5s retrying 404s
                continue
            if not self._provider_supports_symbol(prov_name, ident):
                continue
            if not force_refresh and self.resilience.is_in_cooldown(prov_name):
                deferred_cooldown.append(prov_name)
                continue
            q_res = _try_quote(prov_name)
            if q_res is not None:
                return q_res

        # Half-open recovery probe if all non-cooled-down quote providers failed (skip if fast-failed or over budget)
        if not_found_confirmations < 2 and not yahoo_authoritative_404 and time.perf_counter() < deadline:
            for prov_name in deferred_cooldown:
                if not_found_confirmations >= 2 or yahoo_authoritative_404 or time.perf_counter() >= deadline:
                    break
                q_res = _try_quote(prov_name)
                if q_res is not None:
                    return q_res

        # Tier 2: Remaining live bar providers (skip when authoritative not-found confirmed or budget exhausted)
        if not_found_confirmations < 2 and not yahoo_authoritative_404 and time.perf_counter() < deadline:
            bar_result, bar_tried = self._fetch_live_bars_chain(
                ident,
                yahoo_range="1mo",
                tencent_count=40,
                skip_providers=failed_live,
                deadline=deadline,
            )
            tried = _merge_unique(tried, bar_tried)
        else:
            bar_result = None
        if bar_result is not None and bar_result.bars:
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            q_status = assess_bar_series_quality(
                bar_result.bars, ident["timezone"], from_db_cache=False
            )
            quote_data = self._quote_from_bars(
                ident=ident,
                bars=bar_result.bars,
                source=bar_result.source,
                quality_status=q_status,
                tried=tried,
                cache_hit=False,
                latency_ms=total_ms,
            )
            self._remember_stale_quote(canonical, quote_data)
            self._save_quote_to_db(quote_data)
            self.cache.set(cache_key, quote_data, ttl_seconds=self._quote_ttl_for_symbol(canonical))
            return dict(quote_data)

        # Tier 3: Local DB fallback (StockQuote first, then persisted HistoricalBar)
        db_quote = self._get_quote_from_db(canonical)
        if db_quote is not None and (safe_float(db_quote.get("price")) or 0.0) > 0:
            tried = _merge_unique(tried, ["local_db_cache"])
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            db_quote["symbol"] = ident["input"]
            db_quote["canonical_symbol"] = canonical
            db_quote["market"] = ident["market"]
            db_quote["market_timezone"] = ident["timezone"]
            db_quote["quality_status"] = QualityStatus.STALE
            db_quote["fallback_chain_tried"] = tried
            db_quote["cache_hit"] = True
            db_quote["latency_ms"] = round(total_ms, 2)
            return _attach_quote_contract(
                db_quote,
                market=ident["market"],
                currency=ident["currency"],
                data_time=db_quote.get("updated_at"),
                status="STALE",
            )

        db_bars, db_meta = self._load_bars_from_db(canonical)
        if db_bars:
            tried = _merge_unique(tried, ["local_db_cache"])
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            return self._quote_from_bars(
                ident=ident,
                bars=db_bars,
                source=(db_meta.get("source") if db_meta else None) or "local_db_cache",
                quality_status=QualityStatus.STALE,
                tried=tried,
                cache_hit=True,
                latency_ms=total_ms,
                updated_at=db_meta.get("updated_at") if db_meta else None,
            )

        # Tier 4: Explicit UNAVAILABLE (INV-01 — never fabricated, never persisted to DB)
        total_ms = (time.perf_counter() - total_t0) * 1000.0
        unavail = _attach_quote_contract({
            "symbol": ident["input"],
            "canonical_symbol": canonical,
            "name": canonical,
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "market": ident["market"],
            "market_timezone": ident["timezone"],
            "price": 0.0,
            "change": 0.0,
            "change_percent": 0.0,
            "open": None,
            "high": None,
            "low": None,
            "previous_close": None,
            "volume": 0.0,
            "amount": None,
            "turnover_rate": None,
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": tried,
            "cache_hit": False,
            "latency_ms": round(total_ms, 2),
            "error": f"Real quote unavailable for {ident['input']}",
        }, market=ident["market"], currency=ident["currency"], status="UNAVAILABLE")
        if not_found_confirmations >= 2 or yahoo_authoritative_404:
            self.cache.set(
                f"quote_neg:{canonical}",
                dict(unavail),
                ttl_seconds=int(getattr(self, "TTL_UNAVAILABLE_QUOTE", 45) or 45),
            )
        return unavail
