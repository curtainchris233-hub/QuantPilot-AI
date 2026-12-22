"""Market provider selection, capability checks and dispatch."""

import os
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from config import settings
from data_gateway.commercial_providers import supports_alpha_vantage, supports_fmp, supports_polygon
from data_gateway.openbb_providers import (
    supports_cboe,
    supports_federal_reserve,
    supports_finnhub,
    supports_nasdaq,
)
from data_gateway.providers import (
    MARKET_BAR_PROVIDERS,
    MARKET_QUOTE_PROVIDERS,
    BarFetchResult,
    cn_tencent_volume_multiplier,
)

from .common import RETIRED_AUTO_PROVIDERS, logger
from .contracts import normalize_tencent_a_share_bars, tag_fred_macro_compliance
from .sources import _sources


class ProviderRoutingMixin:
    # ------------------------------------------------------------------
    # Thin mockable provider wrapper seams (all live HTTP/yfinance lives in providers.py / openbb_providers.py)
    # ------------------------------------------------------------------
    def _fetch_yahoo_v8_bars(
        self,
        ident: Dict[str, str],
        range_str: str = "2y",
        interval: str = "1d",
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        return _sources().fetch_yahoo_v8_bars(
            ident, range_str=range_str, interval=interval, prefer_raw=prefer_raw
        )

    def _fetch_yfinance_bars(
        self,
        ident: Dict[str, str],
        period: str = "2y",
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        return _sources().fetch_yfinance_bars(ident, period=period, prefer_raw=prefer_raw)

    def _fetch_cboe_bars(self, ident: Dict[str, str]) -> BarFetchResult:
        return _sources().fetch_cboe_bars(ident)

    def _fetch_nasdaq_bars(self, ident: Dict[str, str], limit: int = 520) -> BarFetchResult:
        return _sources().fetch_nasdaq_bars(ident, limit=limit)

    def _fetch_tencent_bars(self, ident: Dict[str, str], count: int = 520) -> BarFetchResult:
        res = _sources().fetch_tencent_bars(ident, count=count)
        mult = float(cn_tencent_volume_multiplier(ident))
        # providers.fetch_tencent_bars already applies cn_tencent_volume_multiplier;
        # normalize any bar explicitly marked in raw lots without double-scaling.
        clean_bars = normalize_tencent_a_share_bars(res.bars, ident, raw_unit="shares")
        meta = dict(res.meta or {})
        meta["volume_unit"] = "shares"
        meta["tencent_a_share_lot_multiplier"] = mult
        return BarFetchResult(
            bars=clean_bars,
            source=res.source,
            adjustment_mode=res.adjustment_mode,
            meta=meta,
        )

    def _fetch_stooq_bars(self, ident: Dict[str, str]) -> BarFetchResult:
        # Deprecated / disabled (ADR-05): 2026-12-13 live probes confirmed Stooq blocks
        # automated CSV requests with a JS browser-verification challenge (0/5 succeeded).
        raise RuntimeError(
            f"Stooq automatic bar fetch is disabled (live JS anti-bot block) for {ident.get('canonical', '')}; "
            "download CSV manually and import as USER_IMPORTED instead."
        )

    def _fetch_yahoo_v8_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_yahoo_v8_quote(ident)

    def _fetch_yfinance_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_yfinance_quote(ident)

    def _fetch_cboe_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_cboe_quote(ident)

    def _fetch_nasdaq_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_nasdaq_quote(ident)

    def _fetch_finnhub_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_finnhub_quote(ident)

    def _fetch_fed_us10y_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_fed_us10y_quote(ident)

    def _fetch_tencent_rt_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_tencent_rt_quote(ident)

    def _fetch_okx_public_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_okx_public_quote(ident)

    def _fetch_binance_public_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_binance_public_quote(ident)

    def _fetch_okx_public_bars(
        self, ident: Dict[str, str], interval: str = "1d", limit: int = 300
    ) -> BarFetchResult:
        return _sources().fetch_okx_public_bars(ident, interval=interval, limit=limit)

    def _fetch_binance_public_bars(
        self, ident: Dict[str, str], interval: str = "1d", limit: int = 365
    ) -> BarFetchResult:
        return _sources().fetch_binance_public_bars(ident, interval=interval, limit=limit)

    def _fetch_yfinance_info(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_yfinance_info(ident)

    def _fetch_tencent_valuation(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_tencent_valuation(ident)

    def _fetch_sec_edgar_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_sec_edgar_fundamentals(ident)

    def _fetch_nasdaq_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_nasdaq_fundamentals(ident)

    def _fetch_fed_treasury_yields(self) -> Dict[str, Any]:
        return _sources().fetch_fed_treasury_yields()

    def _fetch_nyfed_sofr(self) -> Dict[str, Any]:
        return _sources().fetch_nyfed_sofr()

    def _fetch_fred_macro_indicators(self) -> Dict[str, Any]:
        return tag_fred_macro_compliance(_sources().fetch_fred_macro_indicators()) or {
            "available": False,
            "copyright_class": "THIRD_PARTY_RESTRICTED",
            "ai_training_allowed": False,
            "research_scope": "LOCAL_NON_TRAINING_ONLY",
        }

    def _fetch_polygon_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_polygon_quote(ident)

    def _fetch_polygon_bars(
        self, ident: Dict[str, str], *, days_back: int = 365, interval: str = "1d", adjusted: bool = True
    ) -> BarFetchResult:
        return _sources().fetch_polygon_bars(ident, days_back=days_back, interval=interval, adjusted=adjusted)

    def _fetch_fmp_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_fmp_quote(ident)

    def _fetch_fmp_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_fmp_fundamentals(ident)

    def _fetch_alpha_vantage_bars(self, ident: Dict[str, str], *, outputsize: str = "compact") -> BarFetchResult:
        return _sources().fetch_alpha_vantage_bars(ident, outputsize=outputsize)

    def _fetch_alpha_vantage_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return _sources().fetch_alpha_vantage_fundamentals(ident)

    def _fetch_yahoo_v8_intraday_bars(
        self, ident: Dict[str, str], range_str: str = "3mo", interval: str = "60m"
    ) -> BarFetchResult:
        return _sources().fetch_yahoo_v8_intraday_bars(ident, range_str=range_str, interval=interval)

    def _fetch_yfinance_intraday_bars(
        self, ident: Dict[str, str], period: str = "3mo", interval: str = "60m"
    ) -> BarFetchResult:
        return _sources().fetch_yfinance_intraday_bars(ident, period=period, interval=interval)

    @staticmethod
    def _is_toolkits_v2_profile() -> bool:
        raw = (os.getenv("QUANTPILOT_DATA_PROFILE") or settings.QUANTPILOT_DATA_PROFILE or "").strip().lower()
        return raw == "toolkits_v2"

    @staticmethod
    def _allow_tier_d_providers() -> bool:
        raw = os.getenv("ALLOW_TIER_D_PROVIDERS")
        if raw is not None and raw.strip():
            return raw.strip().lower() in ("1", "true", "yes", "on")
        return bool(settings.ALLOW_TIER_D_PROVIDERS)

    def _effective_bar_providers(self, market: str) -> Optional[List[str]]:
        if not self._is_toolkits_v2_profile():
            raw_chain = MARKET_BAR_PROVIDERS.get(market)
            if raw_chain is None:
                return None
            # Exclude retired automated providers (e.g. stooq blocked by live JS anti-bot gate).
            return [p for p in raw_chain if p not in RETIRED_AUTO_PROVIDERS]
        tier_d = self._allow_tier_d_providers()
        if market == "us_equity":
            # "stooq" permanently excluded (live JS anti-bot block, ADR-05).
            base = ["sina_us_daily", "cboe_cdn", "polygon", "alpha_vantage", "tencent"]
            return base + (["yahoo_v8", "yfinance", "nasdaq_api"] if tier_d else [])
        if market == "hk_equity":
            base = ["tencent_hk_toolkit", "tencent"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "a_share":
            base = ["tencent_cn_toolkit", "tencent"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "crypto":
            base = ["okx_public", "binance_public"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        raw_chain = MARKET_BAR_PROVIDERS.get(market)
        if raw_chain is None:
            return None
        return [p for p in raw_chain if p not in RETIRED_AUTO_PROVIDERS]

    def _effective_quote_providers(self, market: str) -> Optional[List[str]]:
        if not self._is_toolkits_v2_profile():
            return MARKET_QUOTE_PROVIDERS.get(market)
        tier_d = self._allow_tier_d_providers()
        if market == "us_equity":
            base = [
                "tencent_rt",
                "sina_us_rt",
                "eastmoney_push2",
                "cboe_cdn",
                "finnhub",
                "polygon",
                "fmp",
                "federal_reserve",
            ]
            return base + (["yahoo_v8", "yfinance", "nasdaq_api"] if tier_d else [])
        if market == "hk_equity":
            base = ["tencent_rt", "sina_hk_rt", "eastmoney_push2"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "a_share":
            base = ["tencent_rt"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "crypto":
            base = ["okx_public", "binance_public"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        return MARKET_QUOTE_PROVIDERS.get(market)

    def _dispatch_bar_provider(
        self,
        prov_name: str,
        ident: Dict[str, str],
        yahoo_range: str,
        tencent_count: int,
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        if prov_name == "sina_us_daily":
            return _sources().fetch_sina_us_daily_bars(ident, count=tencent_count)
        if prov_name == "tencent_hk_toolkit":
            return _sources().fetch_tencent_hk_bars(ident, interval="1d", count=tencent_count)
        if prov_name == "tencent_cn_toolkit":
            cn_res = _sources().fetch_cn_tencent_kline(
                ident,
                interval="1d",
                count=tencent_count,
                adjust="" if prefer_raw else "qfq",
            )
            cn_meta = dict(cn_res.meta or {})
            cn_meta["volume_unit"] = "shares"
            cn_meta["tencent_a_share_lot_multiplier"] = float(cn_tencent_volume_multiplier(ident))
            return BarFetchResult(
                bars=normalize_tencent_a_share_bars(cn_res.bars, ident, raw_unit="shares"),
                source=cn_res.source,
                adjustment_mode=cn_res.adjustment_mode,
                meta=cn_meta,
            )
        if prov_name == "yahoo_v8":
            if prefer_raw:
                try:
                    return self._fetch_yahoo_v8_bars(
                        ident, range_str=yahoo_range, interval="1d", prefer_raw=True
                    )
                except TypeError:
                    return self._fetch_yahoo_v8_bars(ident, range_str=yahoo_range, interval="1d")
            return self._fetch_yahoo_v8_bars(ident, range_str=yahoo_range, interval="1d")
        if prov_name == "yfinance":
            if prefer_raw:
                try:
                    return self._fetch_yfinance_bars(ident, period=yahoo_range, prefer_raw=True)
                except TypeError:
                    return self._fetch_yfinance_bars(ident, period=yahoo_range)
            return self._fetch_yfinance_bars(ident, period=yahoo_range)
        if prov_name == "cboe_cdn":
            return self._fetch_cboe_bars(ident)
        if prov_name == "nasdaq_api":
            return self._fetch_nasdaq_bars(ident, limit=max(60, tencent_count))
        if prov_name == "polygon":
            days_back = max(30, int(tencent_count * 1.5))
            return self._fetch_polygon_bars(
                ident, days_back=days_back, interval="1d", adjusted=not prefer_raw
            )
        if prov_name == "alpha_vantage":
            out_size = "full" if tencent_count > 90 else "compact"
            return self._fetch_alpha_vantage_bars(ident, outputsize=out_size)
        if prov_name == "tencent":
            return self._fetch_tencent_bars(ident, count=tencent_count)
        if prov_name == "stooq":
            return self._fetch_stooq_bars(ident)
        if prov_name == "okx_public":
            return self._fetch_okx_public_bars(ident, interval="1d", limit=min(300, max(60, tencent_count)))
        if prov_name == "binance_public":
            return self._fetch_binance_public_bars(ident, interval="1d", limit=min(1000, max(60, tencent_count)))
        raise ValueError(f"Unknown bar provider: {prov_name}")

    def _dispatch_quote_provider(self, prov_name: str, ident: Dict[str, str]) -> Dict[str, Any]:
        if prov_name == "sina_us_rt":
            return _sources().fetch_sina_us_quote(ident)
        if prov_name == "sina_hk_rt":
            return _sources().fetch_sina_hk_quote(ident)
        if prov_name == "eastmoney_push2":
            return _sources().fetch_eastmoney_us_hk_quote(ident)
        if prov_name == "yahoo_v8":
            return self._fetch_yahoo_v8_quote(ident)
        if prov_name == "yfinance":
            return self._fetch_yfinance_quote(ident)
        if prov_name == "cboe_cdn":
            return self._fetch_cboe_quote(ident)
        if prov_name == "nasdaq_api":
            return self._fetch_nasdaq_quote(ident)
        if prov_name == "finnhub":
            return self._fetch_finnhub_quote(ident)
        if prov_name == "polygon":
            return self._fetch_polygon_quote(ident)
        if prov_name == "fmp":
            return self._fetch_fmp_quote(ident)
        if prov_name == "federal_reserve":
            return self._fetch_fed_us10y_quote(ident)
        if prov_name == "tencent_rt":
            return self._fetch_tencent_rt_quote(ident)
        if prov_name == "okx_public":
            return self._fetch_okx_public_quote(ident)
        if prov_name == "binance_public":
            return self._fetch_binance_public_quote(ident)
        raise ValueError(f"Unknown quote provider: {prov_name}")

    def _provider_supports_symbol(self, prov_name: str, ident: Dict[str, str]) -> bool:
        if prov_name in ("sina_us_rt", "sina_us_daily"):
            canon = (ident.get("canonical") or "").strip()
            return ident.get("market") == "us_equity" and bool(canon) and not canon.startswith("^") and "=" not in canon
        if prov_name in ("sina_hk_rt", "tencent_hk_toolkit"):
            return ident.get("market") == "hk_equity"
        if prov_name == "tencent_cn_toolkit":
            return ident.get("market") == "a_share"
        if prov_name == "eastmoney_push2":
            canon = (ident.get("canonical") or "").strip()
            return ident.get("market") in ("us_equity", "hk_equity") and not canon.startswith("^") and "=" not in canon
        if prov_name == "cboe_cdn":
            return supports_cboe(ident)
        if prov_name == "nasdaq_api":
            return supports_nasdaq(ident)
        if prov_name == "finnhub":
            return supports_finnhub(ident)
        if prov_name == "polygon":
            return supports_polygon(ident)
        if prov_name == "fmp":
            return supports_fmp(ident)
        if prov_name == "alpha_vantage":
            return supports_alpha_vantage(ident)
        if prov_name == "federal_reserve":
            return supports_federal_reserve(ident)
        if prov_name in ("tencent", "tencent_rt"):
            return bool(ident.get("tencent"))
        if prov_name == "stooq":
            # Retired from automated fallback chains due to live JS anti-bot block (ADR-05).
            return False
        if prov_name in ("okx_public", "binance_public"):
            return ident.get("market") == "crypto"
        if prov_name in ("yahoo_v8", "yfinance"):
            return bool(ident.get("yahoo"))
        return False


    # ------------------------------------------------------------------
    # Live bar fallback helper (shared by get_bars_with_provenance & get_quote)
    # ------------------------------------------------------------------
    def _fetch_live_bars_chain(
        self,
        ident: Dict[str, str],
        yahoo_range: str,
        tencent_count: int,
        skip_providers: Optional[Set[str]] = None,
        force_refresh: bool = False,
        *,
        prefer_raw: bool = False,
        deadline: Optional[float] = None,
    ) -> Tuple[Optional[BarFetchResult], List[str]]:
        providers = self._effective_bar_providers(ident["market"])
        if providers is None:
            return None, [f"unsupported_market:{ident['market']}"]
        skipped = skip_providers or set()
        tried: List[str] = []
        deferred_cooldown: List[str] = []

        def _try_provider(prov_name: str) -> Optional[BarFetchResult]:
            tried.append(prov_name)
            t0 = time.perf_counter()
            was_fallback = len(tried) > 1 or bool(skipped)
            try:
                with self.resilience.acquire_slot(prov_name):
                    if prefer_raw:
                        result = self._dispatch_bar_provider(
                            prov_name,
                            ident,
                            yahoo_range=yahoo_range,
                            tencent_count=tencent_count,
                            prefer_raw=True,
                        )
                    else:
                        result = self._dispatch_bar_provider(
                            prov_name,
                            ident,
                            yahoo_range=yahoo_range,
                            tencent_count=tencent_count,
                        )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if result and result.bars:
                    self.resilience.record_success(prov_name)
                    self._record_health(prov_name, elapsed_ms, True, was_fallback=was_fallback)
                    return result
                raise RuntimeError(f"{prov_name} returned empty bars for {ident['canonical']}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.resilience.record_failure(prov_name, str(exc))
                self._record_health(
                    prov_name,
                    elapsed_ms,
                    False,
                    str(exc),
                    was_fallback=was_fallback,
                )
                logger.warning("Bar fetch failed via %s for %s: %s", prov_name, ident["canonical"], exc)
                return None

        for prov_name in providers:
            if deadline is not None and time.perf_counter() >= deadline:
                break
            if prov_name in skipped:
                continue
            if not self._provider_supports_symbol(prov_name, ident):
                continue
            if not force_refresh and self.resilience.is_in_cooldown(prov_name):
                deferred_cooldown.append(prov_name)
                continue
            result = _try_provider(prov_name)
            if result is not None:
                return result, tried

        # Half-open recovery probe: if all non-cooled-down providers failed, probe deferred providers once
        for prov_name in deferred_cooldown:
            if deadline is not None and time.perf_counter() >= deadline:
                break
            result = _try_provider(prov_name)
            if result is not None:
                return result, tried

        return None, tried
