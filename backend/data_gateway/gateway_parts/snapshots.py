"""Market snapshot contracts and local store integration."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from data_gateway.bar_validation import (
    BarSeriesValidationError,
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.quality import QualityStatus, assess_bar_series_quality
from data_gateway.symbols import resolve_bar_instrument_meta, resolve_symbol_identity

from .periods import PERIOD_SPECS, _normalize_period, _resample_bars, _slice_bars_to_period


class MarketSnapshotsMixin:
    @staticmethod
    def _enrich_snapshot_contract(
        snap: Optional[Dict[str, Any]],
        canonical: str,
        interval: str,
    ) -> Optional[Dict[str, Any]]:
        """Attach admission + calendar freshness to a snapshot response (S2-C).

        Never mutates data: it only reports whether the series is stale or quarantined and
        whether it may feed formal signals. The HTTP layer decides how to surface it.
        """
        if not snap:
            return snap
        from data_gateway.closed_bars import freshness_for_bars
        from data_gateway.series_admission import evaluate_series_admission

        bars = list(snap.get("bars") or [])
        if not snap.get("admission"):
            snap["admission"] = evaluate_series_admission(
                bars,
                symbol=canonical,
                interval=snap.get("interval") or interval,
                source_id=snap.get("source_id"),
                adjustment=snap.get("adjustment"),
                fetched_at=snap.get("fetched_at_utc"),
            ).to_dict()
        # S3-E B1: admission drops exactly one forming tail bar (WARN). Keep the marker and
        # never expose that bar as closed history; the rest of the series stays readable.
        if (
            snap["admission"].get("partial_last_bar_dropped")
            and not snap.get("partial_last_bar_trimmed")
            and len(bars) > 1
        ):
            dropped = bars[-1]
            bars = bars[:-1]
            snap["bars"] = bars
            snap["partial_last_bar_dropped"] = True
            snap["partial_last_bar_trimmed"] = True
            snap["partial_last_bar_trimmed_bar"] = {
                "date": dropped.get("date"),
                "bar_end_utc": dropped.get("bar_end_utc"),
            }
            snap["partial_last_bar_note_zh"] = (
                "最后一根 bar 的 bar_end 晚于抓取时间（未完成），已丢弃该单根并保留其余已收盘序列。"
            )
        # Keep API metadata in lockstep with the trimmed bars, and make repeated
        # enrichment idempotent (never delete a second historical bar).
        if snap.get("partial_last_bar_trimmed"):
            last = bars[-1] if bars else {}
            last_end = last.get("bar_end_utc") or last.get("available_at_utc") or last.get("date")
            snap["row_count"] = len(bars)
            snap["bar_count"] = len(bars)
            snap["bar_end_utc"] = last_end
            snap["data_as_of"] = last.get("available_at_utc") or last_end
            snap["data_as_of_utc"] = snap["data_as_of"]
        freshness = freshness_for_bars(bars, symbol=canonical, interval=snap.get("interval") or interval)
        snap.setdefault("available", True)
        snap["freshness"] = freshness
        snap["is_stale"] = bool(freshness.get("is_stale"))
        snap["expected_latest"] = freshness.get("expected_latest")
        snap["actual_latest"] = freshness.get("actual_latest")
        if str(freshness.get("interval") or "") == "1d":
            snap["lag_sessions"] = freshness.get("missed_bars")
        if str(snap["admission"].get("status")) == "QUARANTINED":
            snap["quality"] = "UNAVAILABLE"
            snap["allow_formal_signals"] = False
        elif not snap["admission"].get("allow_formal_signals", True):
            snap["allow_formal_signals"] = False
        return snap

    def get_or_fetch_market_snapshot(
        self,
        symbol: str,
        *,
        interval: str = "1d",
        adjustment: str = "raw",
        period: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        source_id: Optional[str] = None,
        quote_currency: Optional[str] = None,
        dataset_version: Optional[str] = None,
        snapshot_id: Optional[str] = None,
        refresh: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Snapshot-first local analytical market history reader with atomic Parquet write-through (D03 / E03 / A07)."""
        from storage.local_market_store import (
            BarIdentityMismatchError,
            local_market_store,
            normalize_adjustment_mode,
            normalize_snapshot_interval,
            validate_iso_date_or_timestamp,
        )

        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        canonical = ident["canonical"]
        norm_iv = normalize_snapshot_interval(interval)
        norm_adj = normalize_adjustment_mode(adjustment)
        validate_iso_date_or_timestamp(start, param_name="start")
        validate_iso_date_or_timestamp(end, param_name="end")

        if quote_currency and quote_currency.strip():
            req_ccy = quote_currency.strip().upper()
            if req_ccy != meta["quote_currency"].upper():
                raise BarIdentityMismatchError(
                    f"BAR_IDENTITY_MISMATCH: quote_currency={req_ccy!r} conflicts with {canonical} ({meta['quote_currency']!r})"
                )

        # Frozen version / explicit USER_IMPORTED lookup never triggers live provider overwrite
        if source_id == "USER_IMPORTED" or dataset_version or snapshot_id:
            return self._enrich_snapshot_contract(
                local_market_store.query_snapshot(
                    canonical,
                    interval=norm_iv,
                    adjustment=norm_adj,
                    source_id=source_id,
                    dataset_version=dataset_version,
                    snapshot_id=snapshot_id,
                    quote_currency=quote_currency,
                    start=start,
                    end=end,
                    include_user_imported=True,
                ),
                canonical,
                norm_iv,
            )

        if not refresh:
            warm = local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=source_id,
                quote_currency=quote_currency,
                start=start,
                end=end,
                include_user_imported=False,
            )
            if warm is not None and warm.get("available") is not False:
                warm["cache_hit"] = True
                return self._enrich_snapshot_contract(warm, canonical, norm_iv)

        # Cold or refresh=True -> fetch from live providers
        fetched_bars: List[Dict[str, Any]] = []
        eff_source = source_id or "yahoo_v8"
        eff_quality = QualityStatus.EOD

        if norm_iv in ("1h", "4h"):
            target_iv = "4h" if norm_iv == "4h" else "60m"
            provider_iv = "60m" if target_iv == "4h" else target_iv
            use_range = (period or "3mo").strip().lower()
            if use_range not in ("5d", "1mo", "3mo", "6mo"):
                use_range = "3mo"
            intraday_chain: List[Tuple[str, Any]] = []
            if ident["market"] == "crypto":
                intraday_chain.extend(
                    [
                        ("okx_public", lambda: self._fetch_okx_public_bars(ident, interval=provider_iv, limit=300)),
                        ("binance_public", lambda: self._fetch_binance_public_bars(ident, interval=provider_iv, limit=500)),
                    ]
                )
            if ident.get("yahoo"):
                intraday_chain.extend(
                    [
                        ("yahoo_v8", lambda: self._fetch_yahoo_v8_intraday_bars(ident, range_str=use_range, interval=provider_iv)),
                        ("yfinance", lambda: self._fetch_yfinance_intraday_bars(ident, period=use_range, interval=provider_iv)),
                    ]
                )
            for pname, fn in intraday_chain:
                if source_id and pname != source_id:
                    continue
                t0 = time.perf_counter()
                try:
                    res = fn()
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if res and res.bars:
                        if target_iv == "4h":
                            aggregation = aggregate_60m_bars_to_4h_result(
                                res.bars,
                                ident["timezone"],
                                market=ident["market"],
                                require_closed=True,
                            )
                            from data_gateway.bar_validation import (
                                UnsupportedAggregationError,
                                four_hour_unavailable_reason,
                                has_usable_4h_history,
                            )

                            if not has_usable_4h_history(aggregation):
                                raise UnsupportedAggregationError(
                                    aggregation.error_code or "INSUFFICIENT_4H_HISTORY",
                                    four_hour_unavailable_reason(aggregation),
                                    aggregation,
                                )
                            from data_gateway.bar_contract import audit_bars as _audit_contract2

                            _contract2 = _audit_contract2(aggregation.bars, interval="4h", symbol=canonical)
                            if not _contract2["ok"]:
                                _bad2 = [i["code"] for i in _contract2["issues"] if i["severity"] == "error"]
                                raise UnsupportedAggregationError(
                                    "INVALID_4H_SERIES",
                                    "聚合出的 4h 序列不满足行情契约（"
                                    + ", ".join(_bad2)
                                    + "），按不可用处理，不以日线冒充。",
                                    aggregation,
                                )
                            fetched_bars = list(aggregation.bars)
                        else:
                            strict_validation = validate_bar_series(
                                res.bars,
                                interval="60m",
                                market=ident["market"],
                                timezone_name=ident["timezone"],
                                require_closed=True,
                            )
                            if not strict_validation.valid_bars:
                                raise BarSeriesValidationError(strict_validation)
                            fetched_bars = strict_validation.valid_bars
                            res.meta = {
                                **(res.meta or {}),
                                "bar_validation": strict_validation.metadata(),
                            }
                        self._record_health(pname, elapsed_ms, True)
                        eff_source = res.source
                        eff_quality = (
                            QualityStatus.REALTIME
                            if pname in ("okx_public", "binance_public")
                            else QualityStatus.DELAYED
                        )
                        break
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self._record_health(pname, elapsed_ms, False, str(exc))
        else:
            default_p = "5y"
            norm_p = _normalize_period(period or default_p)
            spec = PERIOD_SPECS[norm_p]
            prefer_raw = norm_adj in ("raw", "unadjusted")
            bar_res, _ = self._fetch_live_bars_chain(
                ident,
                yahoo_range=spec["yahoo_range"],
                tencent_count=spec["tencent_count"],
                force_refresh=True,
                prefer_raw=prefer_raw,
            )
            if bar_res is not None and bar_res.bars:
                from data_gateway.split_guard import detect_and_heal_bars

                guarded, _ = detect_and_heal_bars(
                    canonical,
                    ident["market"],
                    bar_res.bars,
                    yahoo_symbol=ident["yahoo"],
                    allow_network_lookup=True,
                )
                today_local = datetime.now(timezone.utc).astimezone(ZoneInfo(ident["timezone"])).date()
                sliced = (
                    _slice_bars_to_period(guarded, norm_p, today_local, allow_stale_anchor=True)
                    if period
                    else list(guarded)
                )
                fetched_bars = _resample_bars(sliced, norm_iv)
                eff_source = bar_res.source
                eff_quality = assess_bar_series_quality(sliced, ident["timezone"], from_db_cache=False)

        if fetched_bars:
            fetched_now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            commit_meta = local_market_store.commit_snapshot(
                symbol=canonical,
                raw_bars=fetched_bars,
                interval=norm_iv,
                source_id=eff_source,
                adjustment=norm_adj,
                fetched_at_utc=fetched_now,
                quality=eff_quality,
                mode="merge",
            )
            fresh_snap = local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=commit_meta["source_id"],
                dataset_version=commit_meta["dataset_version"],
                start=start,
                end=end,
                include_user_imported=False,
            )
            if fresh_snap is not None:
                fresh_snap["cache_hit"] = False
                return self._enrich_snapshot_contract(fresh_snap, canonical, norm_iv)

        # Upstream failed during refresh or offline -> preserve prior snapshot & original fetched_at_utc!
        fallback = self._enrich_snapshot_contract(
            local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=source_id,
                quote_currency=quote_currency,
                start=start,
                end=end,
                include_user_imported=False,
            ),
            canonical,
            norm_iv,
        )
        if fallback is not None:
            fallback["cache_hit"] = True
            fallback["quality"] = QualityStatus.STALE
            return fallback

        return None
