"""Historical bar retrieval, caching and provenance."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from zoneinfo import ZoneInfo

from data_gateway.cache import TTL_KLINE, build_composite_market_cache_key
from data_gateway.quality import QualityStatus, assess_bar_series_quality
from data_gateway.symbols import resolve_bar_instrument_meta, resolve_symbol_identity

from .common import _BG_PERSIST_EXECUTOR, logger
from .contracts import _attach_provenance_contract, _downgrade_stale_quality, _strict_gateway_bars
from .periods import (
    INTRADAY_INTERVALS,
    PERIOD_SPECS,
    _bars_cover_period_window,
    _compute_target_start,
    _is_bar_closed_for_market,
    _merge_unique,
    _normalize_interval,
    _normalize_period,
    _plan_bar_sync,
    _resample_bars,
    _slice_bars_to_period,
)


class BarsMixin:
    # ------------------------------------------------------------------
    # Historical OHLCV Bars (F5, MD-1, MD-2, H3, H9, MD-10)
    # ------------------------------------------------------------------
    def get_bars_with_provenance(
        self,
        symbol: str,
        period: str = "2y",
        interval: str = "1d",
        force_refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        norm_period = _normalize_period(period)
        norm_interval = _normalize_interval(interval)
        canonical = ident["canonical"]

        # Intraday minute/hourly intervals (1m/5m/15m/30m/60m/4h) route through multi-provider intraday store
        if norm_interval in INTRADAY_INTERVALS:
            trend_bars, trend_prov = self.get_trend_bars(
                symbol,
                interval=norm_interval,
                period=norm_period,
                force_refresh=force_refresh,
            )
            now_utc = datetime.now(timezone.utc)
            today_local = now_utc.astimezone(ZoneInfo(ident["timezone"])).date()
            cutoff_date = _compute_target_start(norm_period, today_local).isoformat()
            sliced_intra = [
                b for b in trend_bars if str(b.get("date") or b.get("label") or "")[:10] >= cutoff_date
            ]
            if not sliced_intra:
                sliced_intra = list(trend_bars)
            clean_intra: List[Dict[str, Any]] = []
            for b in sliced_intra:
                item: Dict[str, Any] = {
                    "date": str(b.get("date") or b.get("label") or ""),
                    "open": round(float(b["open"]), 8),
                    "high": round(float(b["high"]), 8),
                    "low": round(float(b["low"]), 8),
                    "close": round(float(b["close"]), 8),
                    "volume": round(max(0.0, float(b.get("volume", 0.0) or 0.0)), 8),
                }
                if "closed" in b or "is_closed" in b:
                    c_flag = bool(b.get("closed") if "closed" in b else b.get("is_closed", True))
                    item["closed"] = c_flag
                clean_intra.append(item)
            return clean_intra, trend_prov

        cache_key = build_composite_market_cache_key(
            "bars",
            canonical_symbol=canonical,
            market=meta["market_code"],
            instrument_id=meta["instrument_id"],
            interval=norm_interval,
            source_id="auto",
            adjustment="default",
            currency=ident["currency"],
            range_or_version=norm_period,
        )

        if force_refresh:
            self.cache.invalidate_prefix(f"bars:{canonical}:")
        else:
            cached = self.cache.get(cache_key)
            if (
                isinstance(cached, dict)
                and isinstance(cached.get("bars"), list)
                and isinstance(cached.get("provenance"), dict)
            ):
                prov = dict(cached["provenance"])
                prov["cache_hit"] = True
                return list(cached["bars"]), _attach_provenance_contract(
                    prov,
                    bars=list(cached["bars"]),
                    market=ident["market"],
                    currency=ident["currency"],
                )

        now_utc = datetime.now(timezone.utc)
        today_local = now_utc.astimezone(ZoneInfo(ident["timezone"])).date()
        existing_bars_raw, db_meta = self._load_bars_from_db(canonical)
        existing_bars, existing_validation, existing_status = _strict_gateway_bars(
            existing_bars_raw,
            interval="1d",
            ident=ident,
            require_closed=False,
        )
        plan = _plan_bar_sync(
            existing_bars,
            db_meta,
            norm_period,
            today_local,
            force_refresh,
            market=ident["market"],
            now_utc=now_utc,
        )

        # Fresh DB cache skip (zero network calls)
        if plan["action"] == "skip_fresh":
            sliced = _slice_bars_to_period(
                existing_bars, norm_period, today_local, allow_stale_anchor=True
            )
            if sliced:
                resampled = _resample_bars(sliced, norm_interval)
                provenance = {
                    "source": (db_meta.get("source") if db_meta else None) or "local_db_cache",
                    "quality_status": assess_bar_series_quality(
                        sliced, ident["timezone"], from_db_cache=False
                    ),
                    "fetched_at": (db_meta.get("updated_at") if db_meta else None)
                    or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": ["local_db_cache"],
                    "cache_hit": True,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": plan["db_mode"],
                }
                provenance = _downgrade_stale_quality(
                    provenance, resampled, market=ident["market"], interval=norm_interval
                )
                self.cache.set(
                    cache_key,
                    {"bars": resampled, "provenance": provenance},
                    ttl_seconds=TTL_KLINE,
                )
                base_status = existing_status if existing_validation["rejected_count"] else "OK"
                if provenance.get("quality_status") == QualityStatus.STALE:
                    base_status = "STALE"
                return resampled, _attach_provenance_contract(
                    provenance,
                    bars=resampled,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=base_status,
                    interval=norm_interval,
                )

        # Live provider chain fetch
        bar_result, tried = self._fetch_live_bars_chain(
            ident,
            yahoo_range=plan["yahoo_range"],
            tencent_count=plan["tencent_count"],
            force_refresh=force_refresh,
        )

        live_status = "OK"
        if bar_result is not None and bar_result.bars:
            valid_live_bars, live_validation, live_status = _strict_gateway_bars(
                bar_result.bars,
                interval="1d",
                ident=ident,
                require_closed=False,
            )
            if not valid_live_bars:
                tried = _merge_unique(tried, ["strict_bar_validation"])
                bar_result = None
            else:
                bar_result.bars = valid_live_bars
                bar_result.meta = {
                    **(bar_result.meta or {}),
                    "bar_validation": live_validation,
                }

        if bar_result is not None and bar_result.bars:
            db_mode = plan["db_mode"]
            fetched_mode = bar_result.adjustment_mode
            final_daily: List[Dict[str, Any]] = []
            used_adj_mode = fetched_mode
            use_live_result = True

            # MD-1: Never mix incompatible adjustment modes into DB!
            if db_mode is not None and fetched_mode != db_mode:
                if (
                    plan["action"] == "fetch_full"
                    and fetched_mode in ("adjusted", "qfq")
                    and db_mode == "unadjusted"
                ):
                    if self._is_read_only_db_guard():
                        written = 0
                    elif self._should_defer_db_write():
                        _BG_PERSIST_EXECUTOR.submit(
                            self._upsert_bars_to_db,
                            canonical_symbol=canonical,
                            bars=list(bar_result.bars),
                            source=bar_result.source,
                            adjustment_mode=fetched_mode,
                            market_tz=ident["timezone"],
                            currency=ident["currency"],
                            replace_incompatible=True,
                        )
                        written = 0
                    else:
                        written = self._upsert_bars_to_db(
                            canonical_symbol=canonical,
                            bars=bar_result.bars,
                            source=bar_result.source,
                            adjustment_mode=fetched_mode,
                            market_tz=ident["timezone"],
                            currency=ident["currency"],
                            replace_incompatible=True,
                        )
                    if written > 0:
                        reloaded, _ = self._load_bars_from_db(canonical)
                        final_daily = reloaded if reloaded else list(bar_result.bars)
                    else:
                        final_daily = list(bar_result.bars)
                else:
                    self_consistent_bars = bar_result.bars
                    if plan["action"] == "fetch_incremental" and bar_result.source != "stooq":
                        full_spec = PERIOD_SPECS[norm_period]
                        try:
                            full_res = self._dispatch_bar_provider(
                                bar_result.source,
                                ident,
                                yahoo_range=full_spec["yahoo_range"],
                                tencent_count=full_spec["tencent_count"],
                            )
                            if full_res and full_res.bars:
                                self_consistent_bars = full_res.bars
                                used_adj_mode = full_res.adjustment_mode
                        except Exception as exc:
                            logger.warning(
                                "Full self-consistent refetch via %s failed for %s: %s",
                                bar_result.source,
                                canonical,
                                exc,
                            )
                    if (
                        plan["action"] == "fetch_incremental"
                        and not _bars_cover_period_window(
                            self_consistent_bars, norm_period, today_local
                        )
                        and _bars_cover_period_window(existing_bars, norm_period, today_local)
                    ):
                        use_live_result = False
                    else:
                        final_daily = self_consistent_bars
            else:
                if self._is_read_only_db_guard():
                    written = 0
                elif self._should_defer_db_write():
                    _BG_PERSIST_EXECUTOR.submit(
                        self._upsert_bars_to_db,
                        canonical_symbol=canonical,
                        bars=list(bar_result.bars),
                        source=bar_result.source,
                        adjustment_mode=fetched_mode,
                        market_tz=ident["timezone"],
                        currency=ident["currency"],
                        replace_incompatible=bool(plan["replace_incompatible"]),
                    )
                    written = 0
                else:
                    written = self._upsert_bars_to_db(
                        canonical_symbol=canonical,
                        bars=bar_result.bars,
                        source=bar_result.source,
                        adjustment_mode=fetched_mode,
                        market_tz=ident["timezone"],
                        currency=ident["currency"],
                        replace_incompatible=bool(plan["replace_incompatible"]),
                    )
                if written > 0:
                    reloaded, _ = self._load_bars_from_db(canonical)
                    final_daily = reloaded if reloaded else list(bar_result.bars)
                elif (
                    existing_bars
                    and db_mode == fetched_mode
                    and not plan["replace_incompatible"]
                ):
                    merged: Dict[str, Dict[str, Any]] = {
                        b["date"]: b for b in existing_bars
                    }
                    for b in bar_result.bars:
                        merged[b["date"]] = b
                    final_daily = [merged[d] for d in sorted(merged.keys())]
                else:
                    final_daily = list(bar_result.bars)

            if use_live_result:
                from data_gateway.split_guard import detect_and_heal_bars

                guarded_daily, split_meta = detect_and_heal_bars(
                    canonical,
                    ident["market"],
                    final_daily,
                    yahoo_symbol=ident["yahoo"],
                    allow_network_lookup=True,
                )
                sliced = _slice_bars_to_period(
                    guarded_daily, norm_period, today_local, allow_stale_anchor=True
                )
                resampled = _resample_bars(sliced, norm_interval)
                provenance = {
                    "source": bar_result.source,
                    "quality_status": assess_bar_series_quality(
                        sliced, ident["timezone"], from_db_cache=False
                    ),
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": False,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": used_adj_mode,
                    "split_guard": split_meta,
                }
                self.cache.set(
                    cache_key,
                    {"bars": resampled, "provenance": provenance},
                    ttl_seconds=TTL_KLINE,
                )
                return resampled, _attach_provenance_contract(
                    provenance,
                    bars=resampled,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=live_status,
                )

        # All live providers failed -> DB cache fallback (STALE)
        if existing_bars:
            from data_gateway.split_guard import detect_and_heal_bars

            guarded_db, split_meta = detect_and_heal_bars(
                canonical,
                ident["market"],
                existing_bars,
                yahoo_symbol=ident["yahoo"],
                allow_network_lookup=False,
            )
            sliced = _slice_bars_to_period(
                guarded_db, norm_period, today_local, allow_stale_anchor=True
            )
            resampled = _resample_bars(sliced, norm_interval)
            tried = _merge_unique(tried, ["local_db_cache"])
            db_modes = set(db_meta.get("adjustment_modes") or set()) if db_meta else set()
            adj_mode = next(iter(db_modes)) if len(db_modes) == 1 else "unknown"
            provenance = {
                "source": (db_meta.get("source") if db_meta else None) or "local_db_cache",
                "quality_status": QualityStatus.STALE,
                "fetched_at": (db_meta.get("updated_at") if db_meta else None)
                or datetime.now(timezone.utc).isoformat(),
                "fallback_chain_tried": tried,
                "cache_hit": True,
                "canonical_symbol": canonical,
                "market": ident["market"],
                "timezone": ident["timezone"],
                "currency": ident["currency"],
                "adjustment_mode": adj_mode,
                "split_guard": split_meta,
            }
            return resampled, _attach_provenance_contract(
                provenance,
                bars=resampled,
                market=ident["market"],
                currency=ident["currency"],
                status=existing_status if existing_validation["rejected_count"] else "STALE",
            )

        # Secondary offline fallback: warm LocalMarketStore Parquet snapshot (excluding USER_IMPORTED!)
        try:
            from storage.local_market_store import local_market_store

            snap_fallback = local_market_store.query_snapshot(
                canonical,
                interval="1d",
                adjustment=None,
                include_user_imported=False,
            )
            if snap_fallback and snap_fallback.get("bars"):
                pq_daily = [
                    {
                        "date": str(b.get("session_date") or b["date"])[:10],
                        "open": float(b["open"]),
                        "high": float(b["high"]),
                        "low": float(b["low"]),
                        "close": float(b["close"]),
                        "volume": float(b["volume"]),
                    }
                    for b in snap_fallback["bars"]
                ]
                pq_valid, _pq_validation, pq_status = _strict_gateway_bars(
                    pq_daily,
                    interval="1d",
                    ident=ident,
                    require_closed=False,
                )
                if not pq_valid:
                    raise ValueError("Parquet bars failed strict validation")
                sliced_pq = _slice_bars_to_period(
                    pq_valid, norm_period, today_local, allow_stale_anchor=True
                )
                resampled_pq = _resample_bars(sliced_pq, norm_interval)
                tried = _merge_unique(tried, ["local_parquet_store"])
                provenance = {
                    "source": snap_fallback.get("source_id") or "local_parquet_store",
                    "quality_status": QualityStatus.STALE,
                    "fetched_at": snap_fallback.get("fetched_at_utc")
                    or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": True,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": snap_fallback.get("adjustment") or "raw",
                }
                return resampled_pq, _attach_provenance_contract(
                    provenance,
                    bars=resampled_pq,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=pq_status,
                )
        except Exception:
            pass

        # Cold empty DB + all live providers failed -> UNAVAILABLE (INV-01)
        provenance = {
            "source": "none",
            "quality_status": QualityStatus.UNAVAILABLE,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": tried,
            "cache_hit": False,
            "canonical_symbol": canonical,
            "market": ident["market"],
            "timezone": ident["timezone"],
            "currency": ident["currency"],
            "adjustment_mode": None,
        }
        return [], _attach_provenance_contract(
            provenance,
            bars=[],
            market=ident["market"],
            currency=ident["currency"],
            status="UNAVAILABLE",
        )

    def get_historical_bars(
        self,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        force_refresh: bool = False,
        closed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        bars, prov = self.get_bars_with_provenance(
            symbol,
            period=period,
            interval=interval,
            force_refresh=force_refresh,
        )
        if (interval or "").strip().lower() in ("4h", "240m") and bars:
            bars = self._enforce_4h_contract(symbol, bars)
        bars = self._audit_outgoing_bars(symbol, interval or "1d", bars)
        if not closed_only or not bars:
            return bars
        mkt = prov.get("market")
        now_utc = datetime.now(timezone.utc)
        out: List[Dict[str, Any]] = []
        for b in bars:
            if "closed" in b and b["closed"] is not None:
                if bool(b["closed"]):
                    out.append(b)
            elif "is_closed" in b and b["is_closed"] is not None:
                if bool(b["is_closed"]):
                    out.append(b)
            elif _is_bar_closed_for_market(str(b.get("date") or ""), mkt, now_utc):
                out.append({**b, "is_closed": True, "closed": True})
        return out

    def get_bars(
        self,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        force_refresh: bool = False,
        closed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Unified OHLCV bar accessor (`1d`/`1wk`/`1mo`/`1m`/`5m`/`15m`/`30m`/`1h`/`4h`)."""
        raw_interval_text = (interval or "1d").strip()
        raw_iv = raw_interval_text.lower()
        # "1M" is monthly; lowercasing first would turn it into one-minute data.
        if raw_interval_text not in ("1M", "1MO", "1Mo") and raw_iv in (
            "1m",
            "5m",
            "15m",
            "30m",
            "60m",
            "1h",
            "4h",
            "240m",
        ):
            bars, _ = self.get_trend_bars(
                symbol,
                interval=raw_iv,
                period=period,
                force_refresh=force_refresh,
            )
            if raw_iv in ("4h", "240m"):
                # The cache path can hold a series produced before the contract existed,
                # so the 4h gate must sit on the way out, not only on aggregation.
                bars = self._enforce_4h_contract(symbol, bars)
            bars = self._audit_outgoing_bars(symbol, raw_interval_text, bars)
            if closed_only:
                # Intraday providers sometimes expose an explicit `closed` flag. Keep
                # the latest still-forming bar out of scans, alerts and backtests while
                # preserving provider series that have no close marker.
                bars = [
                    bar
                    for bar in bars
                    if not (
                        ("closed" in bar and bar.get("closed") is False)
                        or ("is_closed" in bar and bar.get("is_closed") is False)
                    )
                ]
            return bars

        bars = self.get_historical_bars(
            symbol,
            period=period,
            interval=interval,
            force_refresh=force_refresh,
            closed_only=closed_only,
        )
        return self._stamp_daily_closed_flags(symbol, interval, bars)
