"""Market overview, macro rates and provider health catalog."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np

from data_gateway.openbb_providers import get_provider_catalog
from data_gateway.quality import QualityStatus
from models.market import DataSourceHealth

from .contracts import tag_fred_macro_compliance
from .sources import _sources


class OverviewMixin:
    # ------------------------------------------------------------------
    # Market Overview (Phase 1 VIX honesty preserved verbatim)
    # ------------------------------------------------------------------
    def get_market_overview(self) -> Dict[str, Any]:
        indices = ["SPY", "QQQ", "DIA", "^VIX"]
        if "get_quote" in self.__dict__:
            results: Dict[str, Any] = {sym: self.get_quote(sym) for sym in indices}
        else:
            results = self.get_quotes_batch(indices, max_workers=4, per_symbol_timeout=2.0)

        # Only derive market_regime from a real, positive VIX reading.
        # When ^VIX is UNAVAILABLE (or carries the 0.0 missing-price sentinel),
        # return None instead of fabricating 18.0 or classifying 0.0 as COMPLACENT.
        vix = results.get("^VIX", {})
        vix_raw = vix.get("price")
        vix_available = (
            vix.get("quality_status") != QualityStatus.UNAVAILABLE
            and not isinstance(vix_raw, bool)
            and isinstance(vix_raw, (int, float))
            and not np.isnan(vix_raw)
            and not np.isinf(vix_raw)
            and float(vix_raw) > 0
        )

        if vix_available:
            vix_price: Optional[float] = float(vix_raw)
            if vix_price > 25.0:
                regime: Optional[str] = "HIGH_VOLATILITY"
            elif vix_price < 14.0:
                regime = "COMPLACENT"
            else:
                regime = "NORMAL"
        else:
            vix_price = None
            regime = None

        try:
            from services.market_calendar import get_all_live_market_sessions

            sessions = get_all_live_market_sessions()
        except Exception:
            sessions = []

        return {
            "indices": results,
            "sessions": sessions,
            "market_regime": regime,
            "vix_level": vix_price,
            "vix_available": vix_available,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------------
    # Authoritative Macro Rates: Fed H.15 Yield Curve + NY Fed SOFR (OpenBB)
    # ------------------------------------------------------------------
    def get_macro_rates(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Fetch US Treasury Yield Curve (Fed H.15) & NY Fed SOFR with 1h caching and honest degradation."""
        cache_key = "macro:fed_yields_sofr"
        if not force_refresh:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict):
                out = dict(cached)
                out["cache_hit"] = True
                return out

        yields_data: Optional[Dict[str, Any]] = None
        sofr_data: Optional[Dict[str, Any]] = None
        errors: List[str] = []
        sources_used: List[str] = []

        t0 = time.perf_counter()
        try:
            with self.resilience.acquire_slot("federal_reserve"):
                yields_data = self._fetch_fed_treasury_yields()
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.resilience.record_success("federal_reserve")
            self._record_health("federal_reserve", elapsed, True)
            sources_used.append("federal_reserve_h15")
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.resilience.record_failure("federal_reserve", str(exc))
            self._record_health("federal_reserve", elapsed, False, str(exc))
            errors.append(f"fed_h15: {exc}")

        try:
            sofr_data = self._fetch_nyfed_sofr()
            sources_used.append("nyfed_sofr")
        except Exception as exc:
            errors.append(f"nyfed_sofr: {exc}")

        macro_indicators: Optional[Dict[str, Any]] = None
        try:
            macro_indicators = tag_fred_macro_compliance(self._fetch_fred_macro_indicators())
            if isinstance(macro_indicators, dict) and macro_indicators.get("available"):
                sources_used.append(str(macro_indicators.get("source") or "fred_public_csv"))
        except Exception as exc:
            errors.append(f"fred_macro: {exc}")

        has_data = bool(
            yields_data
            or sofr_data
            or (isinstance(macro_indicators, dict) and macro_indicators.get("available"))
        )
        yields_map = yields_data.get("yields", {}) if yields_data else {}
        prev_map = yields_data.get("prev_yields", {}) if yields_data else {}
        curve_points = []
        for tenor in ("3M", "1Y", "2Y", "5Y", "10Y", "30Y"):
            val = yields_map.get(tenor)
            prev_val = prev_map.get(tenor)
            if val is not None:
                curve_points.append(
                    {
                        "tenor": tenor,
                        "yield_pct": val,
                        "change_bps": round((val - prev_val) * 100.0, 1) if prev_val is not None else None,
                    }
                )

        spread_10_2 = yields_data.get("spread_10y_2y") if yields_data else None
        spread_10_3m = yields_data.get("spread_10y_3m") if yields_data else None
        inverted = bool(yields_data.get("inverted")) if yields_data else False

        curve_signal = "UNAVAILABLE"
        curve_label_zh = "暂不可用"
        if spread_10_2 is not None:
            if spread_10_2 < 0:
                curve_signal = "INVERTED"
                curve_label_zh = "收益率倒挂（防御警惕）"
            elif spread_10_2 < 0.25:
                curve_signal = "FLAT"
                curve_label_zh = "曲线平坦（周期过渡）"
            else:
                curve_signal = "NORMAL"
                curve_label_zh = "正向陡峭（扩张常态）"

        fred_present = bool(
            isinstance(macro_indicators, dict)
            and (
                macro_indicators.get("available")
                or any("fred" in str(src).lower() for src in sources_used)
            )
        )
        payload: Dict[str, Any] = {
            "available": has_data,
            "quality_status": QualityStatus.EOD if has_data else QualityStatus.UNAVAILABLE,
            "copyright_class": "THIRD_PARTY_RESTRICTED" if fred_present else "PUBLIC_DOMAIN",
            "ai_training_allowed": False if fred_present else True,
            "as_of_date": (yields_data.get("as_of_date") if yields_data else None)
            or (sofr_data.get("effective_date") if sofr_data else None)
            or (macro_indicators.get("cpi_as_of") if isinstance(macro_indicators, dict) else None),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "cache_hit": False,
            "sources_used": sources_used,
            "errors": errors,
            "curve": curve_points,
            "yields": yields_map,
            "spread_10y_2y": spread_10_2,
            "spread_10y_3m": spread_10_3m,
            "inverted": inverted,
            "curve_signal": curve_signal,
            "curve_label_zh": curve_label_zh,
            "sofr": sofr_data,
            "macro_indicators": macro_indicators,
        }
        if has_data:
            self.cache.set(cache_key, payload, ttl_seconds=3600)
        return payload

    def get_provider_catalog_with_health(self) -> Dict[str, Any]:
        """Combine static OpenBB/OpenStock provider catalog with live health & resilience metrics."""
        catalog = get_provider_catalog()
        resilience_snap = self.resilience.snapshot()
        health_mem = self.health_registry.snapshot()

        db_health_map: Dict[str, Dict[str, Any]] = {}
        try:
            _sources().ensure_market_tables()
            db = _sources().SessionLocal()
            try:
                for row in db.query(DataSourceHealth).all():
                    db_health_map[row.source_name] = {
                        "status": row.status,
                        "latency_ms": row.latency_ms,
                        "success_rate": row.success_rate,
                        "error_count": row.error_count,
                        "last_sync": row.last_sync_at.isoformat() if row.last_sync_at else None,
                        "details": row.details,
                    }
            finally:
                db.close()
        except Exception:
            pass

        enriched = []
        for item in catalog:
            pid = item["id"]
            db_h = db_health_map.get(pid)
            res_p = resilience_snap["providers"].get(pid)
            mem_h = health_mem.get(pid)
            runtime_status = "READY"
            if not item["configured"]:
                runtime_status = "OPTIONAL_UNCONFIGURED"
            elif res_p and res_p.get("in_cooldown"):
                runtime_status = "COOLDOWN"
            elif db_h and db_h.get("status") == "DEGRADED":
                runtime_status = "DEGRADED"
            elif db_h and db_h.get("status") == "HEALTHY":
                runtime_status = "HEALTHY"
            enriched.append(
                {
                    **item,
                    "runtime_status": runtime_status,
                    "latency_ms": (db_h or {}).get("latency_ms") or (mem_h or {}).get("avg_latency_ms"),
                    "error_count": (db_h or {}).get("error_count", 0),
                    "last_sync": (db_h or {}).get("last_sync"),
                    "in_cooldown": bool(res_p and res_p.get("in_cooldown")),
                    "cooldown_remaining_s": (res_p or {}).get("cooldown_remaining_s", 0.0),
                    "cooldown_reason": (res_p or {}).get("cooldown_reason"),
                }
            )

        return {
            "providers": enriched,
            "fallback_chains": self.fallback_chains,
            "resilience": resilience_snap,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
