"""Incremental symbol and universe synchronization."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from data_gateway.quality import QualityStatus, normalize_quality_status
from data_gateway.symbols import resolve_symbol_identity


class SyncMixin:
    # ------------------------------------------------------------------
    # Incremental Market Sync + Anomaly Verification (V2.0 Phase 1)
    # ------------------------------------------------------------------
    def sync_symbol_incremental(
        self,
        symbol: str,
        *,
        period: str = "3mo",
        refresh_fundamentals: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Incrementally sync quote, historical OHLCV bars, and optional fundamentals with anomaly audit."""
        from data_gateway.anomaly import audit_ohlcv_bars

        try:
            ident = resolve_symbol_identity(symbol)
            canonical = ident["canonical"]
            quote = self.get_quote(canonical, force_refresh=force_refresh)
            bars, bar_prov = self.get_bars_with_provenance(
                canonical, period=period, interval="1d", force_refresh=force_refresh
            )
            fund_ok = False
            if refresh_fundamentals:
                try:
                    f_snap = self.get_fundamentals(canonical, force_refresh=force_refresh)
                    f_qual = (f_snap.get("provenance") or {}).get("quality_status")
                    fund_ok = f_qual != QualityStatus.UNAVAILABLE
                except Exception:
                    fund_ok = False

            bar_audit = audit_ohlcv_bars(
                bars,
                symbol=canonical,
                market=ident["market"],
                interval="1d",
                timezone_name=ident["timezone"],
                source=str(bar_prov.get("source") or "unknown"),
                quality_status=str(bar_prov.get("quality_status") or QualityStatus.UNAVAILABLE),
                split_guard_meta=bar_prov.get("split_guard"),
            )
            q_qual = normalize_quality_status(quote.get("quality_status"))
            ok = q_qual != QualityStatus.UNAVAILABLE and len(bars) > 0
            return {
                "symbol": symbol,
                "canonical_symbol": canonical,
                "ok": ok,
                "price": quote.get("price") if ok else None,
                "quote_source": quote.get("source"),
                "quote_quality": q_qual,
                "bars_count": len(bars),
                "bars_source": bar_prov.get("source"),
                "anomaly_count": int(bar_audit["anomaly_count"]),
                "quality_status": bar_audit["status"],
                "fundamentals_refreshed": fund_ok,
                "error": None if ok else (quote.get("error") or "QUOTE_OR_BARS_UNAVAILABLE"),
            }
        except Exception as exc:
            return {
                "symbol": symbol,
                "canonical_symbol": None,
                "ok": False,
                "price": None,
                "quote_source": None,
                "quote_quality": QualityStatus.UNAVAILABLE,
                "bars_count": 0,
                "bars_source": None,
                "anomaly_count": 0,
                "quality_status": "UNAVAILABLE",
                "fundamentals_refreshed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def sync_universe_incremental(
        self,
        symbols: List[str],
        *,
        period: str = "3mo",
        refresh_fundamentals: bool = True,
        force_refresh: bool = False,
        max_workers: int = 4,
    ) -> Dict[str, Any]:
        """Incrementally sync a batch of symbols with per-symbol OHLCV anomaly counts and latency stats."""
        from concurrent.futures import ThreadPoolExecutor

        started_dt = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        clean_syms = list(dict.fromkeys([s.strip() for s in symbols if isinstance(s, str) and s.strip()]))[:60]

        if len(clean_syms) > 1 and max_workers > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(clean_syms))) as pool:
                items = list(
                    pool.map(
                        lambda s: self.sync_symbol_incremental(
                            s,
                            period=period,
                            refresh_fundamentals=refresh_fundamentals,
                            force_refresh=force_refresh,
                        ),
                        clean_syms,
                    )
                )
        else:
            items = [
                self.sync_symbol_incremental(
                    s,
                    period=period,
                    refresh_fundamentals=refresh_fundamentals,
                    force_refresh=force_refresh,
                )
                for s in clean_syms
            ]

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        finished_dt = datetime.now(timezone.utc)
        synced_count = sum(1 for it in items if it["ok"])
        failed_count = len(items) - synced_count
        total_anomalies = sum(int(it.get("anomaly_count") or 0) for it in items)

        summary_zh = (
            f"增量同步完成：成功 {synced_count}/{len(items)} 只"
            f"（失败 {failed_count} 只，检出 K 线异常 {total_anomalies} 项，耗时 {duration_ms:.0f} ms）。"
        )
        return {
            "ok": len(items) == 0 or synced_count > 0,
            "started_at": started_dt.isoformat(),
            "finished_at": finished_dt.isoformat(),
            "duration_ms": duration_ms,
            "period": period,
            "requested_count": len(items),
            "synced_count": synced_count,
            "failed_count": failed_count,
            "total_anomalies": total_anomalies,
            "summary_plain_zh": summary_zh,
            "items": items,
        }
