"""Outgoing series audits, closed bars and trend timeframes."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from data_gateway.bar_validation import (
    BarSeriesValidationError,
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.cache import build_composite_market_cache_key
from data_gateway.commercial_providers import supports_polygon
from data_gateway.providers import BarFetchResult
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_bar_instrument_meta, resolve_symbol_identity

from .common import logger
from .contracts import _attach_provenance_contract, _strict_gateway_bars
from .periods import _contract_interval, _is_bar_closed_for_market, _merge_unique, _normalize_interval
from .sources import _sources


class TrendMixin:
    #: Violations that make a series unusable as *evidence* (as opposed to merely thin).
    _HARD_BAR_VIOLATIONS = frozenset(
        {
            "OHLC_INVALID",
            "DUPLICATE_TIMESTAMP",
            "UNSORTED",
            "NON_POSITIVE_PRICE",
            "NEGATIVE_VOLUME",
            "INTERVAL_MISMATCH",
            "MISSING_FIELD",
            "TIME_UNPARSEABLE",
        }
    )

    def _audit_outgoing_bars(
        self, symbol: str, interval: str, bars: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """W1 §04: chart, scoring and backtest must share one bar contract.

        Hard violations (inverted OHLC, duplicate timestamps, a daily series labelled 4h,
        non-positive prices) are refused here instead of being multiplied by every caller.
        Soft issues (thin history, coverage gaps, inferred daily close) stay as warnings so a
        newly listed symbol still charts — but they are reported, never hidden.
        """
        if not bars:
            return bars
        from data_gateway.bar_contract import audit_bars

        audit = audit_bars(bars, interval=_contract_interval(interval), symbol=symbol)
        hard = [
            issue
            for issue in audit["issues"]
            if issue["severity"] == "error" and issue["code"] in self._HARD_BAR_VIOLATIONS
        ]
        if hard:
            raise ValueError(
                f"{symbol} {interval} 行情不满足契约：" + "; ".join(f"[{i['code']}] {i['detail']}" for i in hard)[:400]
            )
        return bars

    def _enforce_4h_contract(self, symbol: str, bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Every 4h series leaving the gateway must satisfy the bar contract."""
        from data_gateway.bar_contract import audit_bars
        from data_gateway.bar_validation import UnsupportedAggregationError

        if not bars:
            # Empty is "no data", which callers already report as INTERVAL_UNAVAILABLE.
            return bars
        audit = audit_bars(bars, interval="4h", symbol=symbol)
        if not audit["ok"]:
            codes = [issue["code"] for issue in audit["issues"] if issue["severity"] == "error"]
            raise UnsupportedAggregationError(
                "INVALID_4H_SERIES",
                "4h 序列不满足行情契约（" + ", ".join(codes) + "），按不可用处理，不以日线冒充。",
            )
        return bars

    def _stamp_daily_closed_flags(
        self, symbol: str, interval: str, bars: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """D2: make `is_closed` explicit on every daily/weekly bar.

        Providers return daily bars without a closure flag, so each consumer had to guess
        (and one of them guessed wrong during the session). Stamping it here means the
        chart, the rating engine and the backtest all read the same boolean.
        """
        raw_iv = _contract_interval(interval)
        if raw_iv not in ("1d", "1wk", "1mo") or not bars:
            return bars
        try:
            market = resolve_symbol_identity(symbol)["market"]
        except Exception:
            market = None
        now_utc = datetime.now(timezone.utc)
        out: List[Dict[str, Any]] = []
        for bar in bars:
            if bar.get("is_closed") is not None or bar.get("closed") is not None:
                out.append(bar)
                continue
            closed = _is_bar_closed_for_market(str(bar.get("date") or ""), market, now_utc)
            out.append({**bar, "is_closed": closed, "closed": closed})
        return out

    def get_trend_bars(
        self,
        symbol: str,
        interval: str = "1d",
        period: Optional[str] = None,
        force_refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Fetch multi-timeframe OHLCV bars (`1mo`, `1wk`, `1d`, `4h`, `60m`, `30m`, `15m`, `5m`, `1m`)."""
        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        canonical = ident["canonical"]
        raw_text = (interval or "1d").strip()
        raw_iv = "1mo" if raw_text in ("1M", "1MO", "1Mo") else raw_text.lower()

        if raw_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m"):
            if raw_iv in ("4h", "240m"):
                target_iv = "4h"
                store_iv = "4h"
            elif raw_iv in ("60m", "1h"):
                target_iv = "60m"
                store_iv = "1h"
            else:
                target_iv = raw_iv
                store_iv = raw_iv

            if target_iv == "1m":
                range_str = "5d"
            elif target_iv in ("5m", "15m", "30m"):
                req_r = (period or "1mo").strip().lower()
                range_str = req_r if req_r in ("5d", "1mo") else "1mo"
            else:
                req_r = (period or "3mo").strip().lower()
                range_str = req_r if req_r in ("5d", "1mo", "3mo", "6mo") else "3mo"

            ns = f"trend_{target_iv}"
            cache_key = build_composite_market_cache_key(
                ns,
                canonical_symbol=canonical,
                market=meta["market_code"],
                instrument_id=meta["instrument_id"],
                interval=target_iv,
                source_id="auto",
                adjustment="raw",
                currency=ident["currency"],
                range_or_version=range_str,
            )
            if not force_refresh:
                cached = self.cache.get(cache_key)
                if isinstance(cached, dict) and isinstance(cached.get("bars"), list):
                    cache_bars, cache_validation, cache_status = _strict_gateway_bars(
                        list(cached["bars"]),
                        interval=target_iv,
                        ident=ident,
                        require_closed=True,
                    )
                    if cache_bars:
                        prov = dict(cached.get("provenance") or {})
                        prov["cache_hit"] = True
                        prov["bar_validation"] = cache_validation
                        return cache_bars, _attach_provenance_contract(
                            prov,
                            bars=cache_bars,
                            market=ident["market"],
                            currency=ident["currency"],
                            status=cache_status,
                        )

            tried: List[str] = []
            intraday_candidates: List[Tuple[str, Any]] = []

            def _from_60m_if_needed(result: BarFetchResult) -> BarFetchResult:
                if target_iv != "4h":
                    return result
                aggregation = aggregate_60m_bars_to_4h_result(
                    result.bars,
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
                from data_gateway.bar_contract import audit_bars as _audit_contract

                _contract = _audit_contract(aggregation.bars, interval="4h", symbol=canonical)
                if not _contract["ok"]:
                    _bad = [i["code"] for i in _contract["issues"] if i["severity"] == "error"]
                    from data_gateway.bar_validation import UnsupportedAggregationError

                    raise UnsupportedAggregationError(
                        "INVALID_4H_SERIES",
                        f"聚合出的 4h 序列不满足行情契约（{', '.join(_bad)}），按不可用处理，不以日线冒充："
                        + "; ".join(i["detail"] for i in _contract["issues"] if i["severity"] == "error")[:300],
                        aggregation,
                    )
                return BarFetchResult(
                    bars=aggregation.bars,
                    source=result.source,
                    adjustment_mode=result.adjustment_mode,
                    meta={
                        **(result.meta or {}),
                        "aggregation": aggregation.metadata(),
                        "aggregated_from": "60m",
                    },
                )

            def _crypto_interval() -> str:
                return "60m" if target_iv == "4h" else target_iv

            provider_interval = "60m" if target_iv == "4h" else target_iv
            try:
                from data_gateway.commercial_providers import (
                    fetch_twelvedata_bars,
                    supports_twelvedata,
                )

                if supports_twelvedata(ident):
                    intraday_candidates.append(
                        (
                            "twelvedata",
                            lambda: fetch_twelvedata_bars(
                                ident,
                                period=range_str,
                                interval=target_iv,
                            ),
                        )
                    )
            except Exception:
                pass
            if ident["market"] == "crypto":
                intraday_candidates.extend(
                    [
                        (
                            "okx_public",
                            lambda: _from_60m_if_needed(
                                self._fetch_okx_public_bars(
                                    ident,
                                    interval=_crypto_interval(),
                                    limit=300,
                                )
                            ),
                        ),
                        (
                            "binance_public",
                            lambda: _from_60m_if_needed(
                                self._fetch_binance_public_bars(
                                    ident,
                                    interval=_crypto_interval(),
                                    limit=500,
                                )
                            ),
                        ),
                    ]
                )
            if self._is_toolkits_v2_profile():
                if ident["market"] == "a_share":
                    intraday_candidates.append(
                        (
                            "tencent_cn_toolkit",
                            lambda: _from_60m_if_needed(
                                _sources().fetch_cn_tencent_kline(
                                    ident,
                                    interval=provider_interval,
                                    count=320,
                                    adjust="",
                                )
                            ),
                        )
                    )
                elif ident["market"] == "hk_equity":
                    intraday_candidates.append(
                        (
                            "tencent_hk_toolkit",
                            lambda: _from_60m_if_needed(
                                _sources().fetch_tencent_hk_bars(
                                    ident,
                                    interval=provider_interval,
                                    count=320,
                                )
                            ),
                        )
                    )
            if ident.get("yahoo") and (not self._is_toolkits_v2_profile() or self._allow_tier_d_providers()):
                intraday_candidates.extend(
                    [
                        (
                            "yahoo_v8",
                            lambda: _from_60m_if_needed(
                                self._fetch_yahoo_v8_intraday_bars(
                                    ident,
                                    range_str=range_str,
                                    interval=provider_interval,
                                )
                            ),
                        ),
                        (
                            "yfinance",
                            lambda: _from_60m_if_needed(
                                self._fetch_yfinance_intraday_bars(
                                    ident,
                                    period=range_str,
                                    interval=provider_interval,
                                )
                            ),
                        ),
                    ]
                )
            if supports_polygon(ident):
                days_map = {"5d": 7, "1mo": 31, "3mo": 92, "6mo": 184}
                intraday_candidates.append(
                    (
                        "polygon",
                        lambda: _from_60m_if_needed(
                            self._fetch_polygon_bars(
                                ident,
                                days_back=days_map.get(range_str, 31),
                                interval="60m" if target_iv == "4h" else target_iv,
                                adjusted=True,
                            )
                        ),
                    )
                )

            # Native 60m feeds are the only source that can prove a complete equity
            # session: Yahoo's hourly grid leaves the 13:00 A-share / lunch HK slots
            # empty, so a 4h bucket built from it is refused as UNSUPPORTED.  Keep the
            # Tencent 60m feed as an always-on fallback (free public S2 source) so
            # A-share / HK 1h+4h do not silently disappear outside toolkits_v2.
            _candidate_names = {name for name, _fn in intraday_candidates}
            if ident["market"] == "a_share" and "tencent_cn_toolkit" not in _candidate_names:
                intraday_candidates.append(
                    (
                        "tencent_cn_toolkit",
                        lambda: _from_60m_if_needed(
                            _sources().fetch_cn_tencent_kline(
                                ident,
                                interval=provider_interval,
                                count=320,
                                adjust="",
                            )
                        ),
                    )
                )
            elif ident["market"] == "hk_equity" and "tencent_hk_toolkit" not in _candidate_names:
                intraday_candidates.append(
                    (
                        "tencent_hk_toolkit",
                        lambda: _from_60m_if_needed(
                            _sources().fetch_tencent_hk_bars(
                                ident,
                                interval=provider_interval,
                                count=320,
                            )
                        ),
                    )
                )

            for prov_name, fn in intraday_candidates:
                tried.append(prov_name)
                t0 = time.perf_counter()
                try:
                    res = fn()
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if res.bars:
                        strict_bars, validation_meta, validation_status = _strict_gateway_bars(
                            res.bars,
                            interval=target_iv,
                            ident=ident,
                            require_closed=True,
                        )
                        if not strict_bars:
                            raise BarSeriesValidationError(
                                validate_bar_series(
                                    res.bars,
                                    interval=target_iv,
                                    market=ident["market"],
                                    timezone_name=ident["timezone"],
                                    require_closed=True,
                                )
                            )
                        res.bars = strict_bars
                        res.meta = {
                            **(res.meta or {}),
                            "bar_validation": validation_meta,
                        }
                        self._record_health(prov_name, elapsed_ms, True)
                        fetched_iso = datetime.now(timezone.utc).isoformat()
                        qual = (
                            QualityStatus.REALTIME
                            if prov_name in ("okx_public", "binance_public")
                            else QualityStatus.DELAYED
                        )
                        try:
                            from storage.local_market_store import local_market_store

                            local_market_store.commit_snapshot(
                                symbol=canonical,
                                raw_bars=res.bars,
                                interval=store_iv,
                                source_id=res.source,
                                adjustment="raw",
                                fetched_at_utc=fetched_iso,
                                quality=qual,
                                mode="merge",
                            )
                        except Exception as store_exc:
                            logger.debug("Intraday Parquet commit skipped for %s: %s", canonical, store_exc)

                        prov = {
                            "source": res.source,
                            "quality_status": qual,
                            "fetched_at": fetched_iso,
                            "fallback_chain_tried": tried,
                            "cache_hit": False,
                            "canonical_symbol": canonical,
                            "market": ident["market"],
                            "timezone": ident["timezone"],
                            "currency": ident["currency"],
                            "interval": target_iv,
                            "bar_validation": validation_meta,
                        }
                        if res.meta.get("aggregation"):
                            prov["aggregation"] = res.meta["aggregation"]
                        prov = _attach_provenance_contract(
                            prov,
                            bars=res.bars,
                            market=ident["market"],
                            currency=ident["currency"],
                            status=validation_status,
                        )
                        self.cache.set(cache_key, {"bars": res.bars, "provenance": prov}, ttl_seconds=180)
                        return res.bars, prov
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self._record_health(prov_name, elapsed_ms, False, str(exc))
                    logger.warning("%s bar fetch failed via %s for %s: %s", target_iv, prov_name, canonical, exc)

            # Offline fallback to persisted LocalMarketStore intraday snapshot
            try:
                from storage.local_market_store import local_market_store

                snap_intra = local_market_store.query_snapshot(
                    canonical,
                    interval=store_iv,
                    adjustment=None,
                    include_user_imported=False,
                )
                if snap_intra and snap_intra.get("bars"):
                    restored: List[Dict[str, Any]] = []
                    for b in snap_intra["bars"]:
                        ts_iso = str(b.get("bar_start_utc") or "").replace("Z", "+00:00")
                        try:
                            ts_int = int(datetime.fromisoformat(ts_iso).timestamp())
                        except Exception:
                            ts_int = 0
                        lbl = str(b.get("date") or b.get("session_date") or "")
                        c_flag = bool(b.get("closed", True))
                        restored.append(
                            {
                                "time": ts_int or lbl,
                                "label": lbl,
                                "date": lbl,
                                "open": float(b["open"]),
                                "high": float(b["high"]),
                                "low": float(b["low"]),
                                "close": float(b["close"]),
                                "volume": float(b["volume"]),
                                "closed": c_flag,
                                "is_closed": c_flag,
                            }
                        )
                    restored, cache_validation, cache_status = _strict_gateway_bars(
                        restored,
                        interval=target_iv,
                        ident=ident,
                        require_closed=True,
                    )
                    if not restored:
                        raise ValueError("Persisted intraday snapshot failed strict validation")
                    tried = _merge_unique(tried, ["local_parquet_store"])
                    prov = {
                        "source": snap_intra.get("source_id") or "local_parquet_store",
                        "quality_status": QualityStatus.STALE,
                        "fetched_at": snap_intra.get("fetched_at_utc") or datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": tried,
                        "cache_hit": True,
                        "canonical_symbol": canonical,
                        "market": ident["market"],
                        "timezone": ident["timezone"],
                        "currency": ident["currency"],
                        "interval": target_iv,
                        "bar_validation": cache_validation,
                    }
                    return restored, _attach_provenance_contract(
                        prov,
                        bars=restored,
                        market=ident["market"],
                        currency=ident["currency"],
                        status=cache_status,
                    )
            except Exception:
                pass

            label_zh = "4 小时" if target_iv == "4h" else "60 分钟"
            reason = (
                f"A 股免费源暂不提供稳定的 {label_zh}复权数据"
                if ident["market"] == "a_share"
                else f"当前上游 {label_zh} K 线暂不可用"
            )
            unavailable_status = "UNSUPPORTED" if target_iv == "4h" else "UNAVAILABLE"
            unavailable_error = (
                "UNSUPPORTED_4H_AGGREGATION" if target_iv == "4h" else "UPSTREAM_DATA_UNAVAILABLE"
            )
            prov = {
                "source": "none",
                "quality_status": QualityStatus.UNAVAILABLE,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "fallback_chain_tried": tried,
                "cache_hit": False,
                "canonical_symbol": canonical,
                "market": ident["market"],
                "timezone": ident["timezone"],
                "currency": ident["currency"],
                "interval": target_iv,
                "unavailable_reason": reason,
                "error_code": unavailable_error,
            }
            return [], _attach_provenance_contract(
                prov,
                bars=[],
                market=ident["market"],
                currency=ident["currency"],
                status=unavailable_status,
            )

        norm_iv = _normalize_interval(interval)
        default_period = "5y" if norm_iv == "1mo" else ("3y" if norm_iv == "1wk" else "1y")
        use_period = period or default_period
        raw_bars, prov = self.get_bars_with_provenance(
            canonical,
            period=use_period,
            interval=norm_iv,
            force_refresh=force_refresh,
        )
        normalized = [
            {
                "time": b["date"],
                "label": b["date"],
                "date": b["date"],
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": b.get("volume", 0.0),
            }
            for b in raw_bars
        ]
        prov_out = dict(prov)
        prov_out["interval"] = norm_iv
        return normalized, _attach_provenance_contract(
            prov_out,
            bars=normalized,
            market=ident["market"],
            currency=ident["currency"],
        )
