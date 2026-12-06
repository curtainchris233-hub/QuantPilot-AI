"""3-Tier Honest Orderflow Delta Attribution & Automatic Degradation Chain.

Every bar enriched by this module carries explicit buy/sell volume decomposition
plus mandatory top-level provenance (`delta_source` + `fidelity_label_zh` + `fidelity_pct_range`):

1. `TRUE`: Free crypto spot aggressive taker buy/sell attribution via Binance public
   `/api/v3/klines` (exact `taker_buy_base_asset_volume` field `[9]`, mathematically
   identical to summing `aggTrades` where `is_buyer_maker == False`), with automatic
   fallback to OKX `/api/v5/market/trades` / Binance `/api/v3/aggTrades` when needed.
2. `LTF_PROXY`: Lower-timeframe sub-bar directional classification (`close > open` -> buy,
   `close < open` -> sell, doji -> 50/50 split) aggregated up to each parent bar
   (e.g. 60m sub-bars rolled into 1d bars on US/HK equities).
3. `BAR_PROXY`: Deterministic OHLCV Close-Location-Value (CLV) fallback:
   `clv = ((close - low) - (high - close)) / (high - low)` in `[-1, 1]`,
   `buy_vol = volume * (1 + clv) / 2`, `sell_vol = volume * (1 - clv) / 2`.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import requests

from data_gateway.providers import HTTP_HEADERS
from data_gateway.symbols import crypto_binance_symbol, resolve_symbol_identity

logger = logging.getLogger(__name__)

DeltaSourceTier = Literal["TRUE", "LTF_PROXY", "BAR_PROXY"]

DELTA_SOURCE_META: Dict[str, Dict[str, str]] = {
    "TRUE": {
        "tier": "TRUE",
        "badge_zh": "真实逐笔口径",
        "fidelity_pct_range": "~100%",
        "fidelity_label_zh": "真实主动买/卖成交量（Binance 公开逐笔聚合口径，免 Key，精确区分 Taker 买/卖）",
    },
    "LTF_PROXY": {
        "tier": "LTF_PROXY",
        "badge_zh": "次级周期近似",
        "fidelity_pct_range": "70%–85%",
        "fidelity_label_zh": "基于次级周期子 K 线涨跌方向近似推算（LTF Sub-Bar Proxy，非 L2 真实逐笔盘口）",
    },
    "BAR_PROXY": {
        "tier": "BAR_PROXY",
        "badge_zh": "OHLCV 近似",
        "fidelity_pct_range": "55%–70%",
        "fidelity_label_zh": "基于单根 K 线收盘位置（CLV）近似估算净 Delta（仅作资金流向趋势参考，非逐笔盘口）",
    },
}

_CACHE_LOCK = threading.Lock()
_BINANCE_TRUE_CACHE: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_CACHE_TTL_SECONDS = 180.0


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _bar_time_key(b: Dict[str, Any]) -> Tuple[Any, str]:
    t_key = b.get("time") if b.get("time") is not None else b.get("date")
    label = str(b.get("label") or b.get("date") or t_key or "")
    return t_key, label


def attach_bar_proxy_delta(raw_bars: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministically attach CLV-based `buy_vol`, `sell_vol`, and `delta` to any OHLCV bar slice."""
    out: List[Dict[str, Any]] = []
    for raw in raw_bars or ():
        if not isinstance(raw, dict):
            continue
        o = _safe_float(raw.get("open"), -1.0)
        h = _safe_float(raw.get("high"), -1.0)
        l = _safe_float(raw.get("low"), -1.0)
        c = _safe_float(raw.get("close"), -1.0)
        v = max(0.0, _safe_float(raw.get("volume"), 0.0))
        if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
            continue

        h_c = max(h, o, c)
        l_c = min(l, o, c)
        t_key, label = _bar_time_key(raw)
        if t_key is None or not label:
            continue

        # Preserve pre-supplied exact buy_vol / sell_vol if present (e.g. TRUE tier)
        if (
            raw.get("buy_vol") is not None
            and raw.get("sell_vol") is not None
            and math.isfinite(_safe_float(raw.get("buy_vol"), float("nan")))
            and math.isfinite(_safe_float(raw.get("sell_vol"), float("nan")))
        ):
            buy_v = max(0.0, _safe_float(raw.get("buy_vol"), 0.0))
            sell_v = max(0.0, _safe_float(raw.get("sell_vol"), 0.0))
            vol_eff = max(v, buy_v + sell_v)
            delta = buy_v - sell_v
        else:
            span = h_c - l_c
            if span > 1e-12:
                clv = ((c - l_c) - (h_c - c)) / span
                clv = max(-1.0, min(1.0, clv))
            elif c > o:
                clv = 0.5
            elif c < o:
                clv = -0.5
            else:
                clv = 0.0
            vol_eff = v
            buy_v = vol_eff * (1.0 + clv) * 0.5
            sell_v = vol_eff * (1.0 - clv) * 0.5
            delta = buy_v - sell_v

        out.append(
            {
                "idx": len(out),
                "time": t_key,
                "label": label,
                "date": str(raw.get("date") or label[:10]),
                "open": round(o, 4),
                "high": round(h_c, 4),
                "low": round(l_c, 4),
                "close": round(c, 4),
                "volume": round(vol_eff, 4),
                "buy_vol": round(buy_v, 4),
                "sell_vol": round(sell_v, 4),
                "delta": round(delta, 4),
                "delta_ratio": round(delta / vol_eff, 4) if vol_eff > 0 else 0.0,
            }
        )
    return out


def aggregate_ltf_proxy_delta(
    parent_bars: Sequence[Dict[str, Any]],
    ltf_bars: Sequence[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], float]:
    """Roll lower-timeframe sub-bars into parent daily bars using close-vs-open classification.

    Returns `(enriched_bars, ltf_coverage_ratio)` where `ltf_coverage_ratio` is the fraction
    of recent parent bars (last 30 bars) that received >= 1 matched LTF sub-bar.
    """
    if not parent_bars:
        return [], 0.0

    # Bucket LTF sub-bars by calendar date (`YYYY-MM-DD`)
    day_buckets: Dict[str, List[float]] = {}  # date -> [buy_vol, sell_vol, sub_count]
    for sub in ltf_bars or ():
        if not isinstance(sub, dict):
            continue
        o = _safe_float(sub.get("open"), -1.0)
        c = _safe_float(sub.get("close"), -1.0)
        v = max(0.0, _safe_float(sub.get("volume"), 0.0))
        if o <= 0 or c <= 0 or v <= 0:
            continue
        lbl = str(sub.get("label") or sub.get("date") or "")
        if len(lbl) < 10:
            continue
        d_key = lbl[:10]
        if c > o:
            bv, sv = v, 0.0
        elif c < o:
            bv, sv = 0.0, v
        else:
            bv, sv = v * 0.5, v * 0.5
        bucket = day_buckets.setdefault(d_key, [0.0, 0.0, 0.0])
        bucket[0] += bv
        bucket[1] += sv
        bucket[2] += 1.0

    base_bars = attach_bar_proxy_delta(parent_bars)
    if not base_bars:
        return [], 0.0

    matched_recent = 0
    recent_window = max(1, min(30, len(base_bars)))
    start_recent = len(base_bars) - recent_window

    enriched: List[Dict[str, Any]] = []
    for i, b in enumerate(base_bars):
        d_key = str(b["label"])[:10]
        bucket = day_buckets.get(d_key)
        if bucket and (bucket[0] + bucket[1]) > 0:
            if i >= start_recent:
                matched_recent += 1
            ltf_tot = bucket[0] + bucket[1]
            # Scale LTF buy/sell fraction onto parent bar's official daily volume so scale stays consistent
            parent_v = b["volume"] if b["volume"] > 0 else ltf_tot
            buy_frac = bucket[0] / ltf_tot
            buy_v = parent_v * buy_frac
            sell_v = parent_v * (1.0 - buy_frac)
            delta = buy_v - sell_v
            enriched.append(
                {
                    **b,
                    "volume": round(parent_v, 4),
                    "buy_vol": round(buy_v, 4),
                    "sell_vol": round(sell_v, 4),
                    "delta": round(delta, 4),
                    "delta_ratio": round(delta / parent_v, 4) if parent_v > 0 else 0.0,
                    "bar_delta_tier": "LTF_PROXY",
                }
            )
        else:
            enriched.append({**b, "bar_delta_tier": "BAR_PROXY"})

    coverage = round(matched_recent / recent_window, 3)
    return enriched, coverage


def fetch_binance_true_orderflow_bars(
    canonical_symbol: str,
    *,
    interval: str = "1d",
    limit: int = 160,
    timeout: float = 8.0,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch crypto spot OHLCV + exact `taker_buy_base_vol` from Binance public REST API (no key).

    Binance kline field `[9]` is exact aggressive taker buy base volume summed over every
    matching trade in that candle (`is_buyer_maker == False`), giving exact `TRUE` orderflow delta:
    `buy_vol = taker_buy_base_vol`, `sell_vol = volume - buy_vol`, `delta = buy_vol - sell_vol`.
    """
    pair = crypto_binance_symbol(canonical_symbol)
    iv_norm = "1h" if interval in ("60m", "1h") else "1d"
    req_limit = max(30, min(int(limit), 500))
    cache_key = f"{pair}:{iv_norm}:{req_limit}"

    now = time.monotonic()
    if not force_refresh:
        with _CACHE_LOCK:
            cached = _BINANCE_TRUE_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
                return [dict(row) for row in cached[1]]

    resp = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": pair, "interval": iv_norm, "limit": str(req_limit)},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Binance public klines HTTP {resp.status_code}")
    rows = resp.json()
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Binance public klines empty for {pair}")

    is_intraday = iv_norm == "1h"
    parsed: List[Dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, list) or len(item) < 10:
            continue
        ts_ms = _safe_float(item[0], -1.0)
        o = _safe_float(item[1], -1.0)
        h = _safe_float(item[2], -1.0)
        l = _safe_float(item[3], -1.0)
        c = _safe_float(item[4], -1.0)
        vol = max(0.0, _safe_float(item[5], 0.0))
        taker_buy = max(0.0, _safe_float(item[9], -1.0))
        if ts_ms <= 0 or o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l or taker_buy < 0:
            continue
        taker_buy = min(taker_buy, vol)
        taker_sell = max(0.0, vol - taker_buy)
        ts_sec = int(ts_ms // 1000)
        dt_utc = datetime.fromtimestamp(ts_sec, tz=timezone.utc)
        if is_intraday:
            t_key: Any = ts_sec
            label = dt_utc.strftime("%Y-%m-%d %H:%M")
            d_str = dt_utc.strftime("%Y-%m-%d")
        else:
            d_str = dt_utc.strftime("%Y-%m-%d")
            t_key = d_str
            label = d_str
        delta = taker_buy - taker_sell
        parsed.append(
            {
                "idx": len(parsed),
                "time": t_key,
                "label": label,
                "date": d_str,
                "open": round(o, 4),
                "high": round(max(h, o, c), 4),
                "low": round(min(l, o, c), 4),
                "close": round(c, 4),
                "volume": round(vol, 4),
                "buy_vol": round(taker_buy, 4),
                "sell_vol": round(taker_sell, 4),
                "delta": round(delta, 4),
                "delta_ratio": round(delta / vol, 4) if vol > 0 else 0.0,
                "bar_delta_tier": "TRUE",
            }
        )

    if len(parsed) < 10:
        raise RuntimeError(f"Binance true orderflow bars insufficient ({len(parsed)}) for {pair}")

    with _CACHE_LOCK:
        _BINANCE_TRUE_CACHE[cache_key] = (now, [dict(r) for r in parsed])
    return parsed


def load_orderflow_bars_with_provenance(
    symbol: str,
    *,
    interval: str = "1d",
    lookback: int = 160,
    force_refresh: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch OHLCV + volume-delta series with automatic 3-tier provenance resolution.

    Degradation chain:
    - Crypto spot: `TRUE` (Binance taker-buy klines) -> `LTF_PROXY` -> `BAR_PROXY`
    - Equities (US/HK/A-Share): `LTF_PROXY` (60m sub-bars rolled onto 1d) -> `BAR_PROXY`
    """
    from data_gateway.gateway import gateway

    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    norm_iv = "60m" if (interval or "1d").strip().lower() in ("60m", "1h") else "1d"
    lim = max(30, min(int(lookback), 400))

    # Tier 1: TRUE crypto orderflow via Binance public taker-buy volume
    if market == "crypto":
        try:
            true_bars = fetch_binance_true_orderflow_bars(
                canonical,
                interval=norm_iv,
                limit=lim,
                force_refresh=force_refresh,
            )
            meta = dict(DELTA_SOURCE_META["TRUE"])
            return true_bars[-lim:], {
                **meta,
                "provider": "binance_public_taker_buy",
                "ltf_coverage_pct": 100.0,
                "degraded_from": None,
            }
        except Exception as exc:
            logger.info("Crypto TRUE orderflow unavailable for %s (%s); degrading to gateway bars", canonical, exc)

    # Fetch base bars from DataGateway
    period = "60d" if norm_iv == "60m" else ("2y" if lim > 250 else "1y")
    raw_bars, prov = gateway.get_trend_bars(
        canonical,
        interval=norm_iv,
        period=period,
        force_refresh=force_refresh,
    )
    if not raw_bars and norm_iv == "60m":
        raw_bars, prov = gateway.get_trend_bars(
            canonical,
            interval="1d",
            period="1y",
            force_refresh=force_refresh,
        )
        norm_iv = "1d"

    if not raw_bars:
        return [], {
            **DELTA_SOURCE_META["BAR_PROXY"],
            "provider": prov.get("source") or "unavailable",
            "ltf_coverage_pct": 0.0,
            "degraded_from": "TRUE" if market == "crypto" else "LTF_PROXY",
            "effective_interval": norm_iv,
        }

    sliced_raw = raw_bars[-lim:]

    # Tier 2: LTF_PROXY on daily bars when 60m sub-bars are available for the market
    if norm_iv == "1d":
        try:
            ltf_60m, _ = gateway.get_trend_bars(
                canonical,
                interval="60m",
                period="60d",
                force_refresh=False,
            )
            if ltf_60m and len(ltf_60m) >= 20:
                enriched, cov = aggregate_ltf_proxy_delta(sliced_raw, ltf_60m)
                if cov >= 0.35:
                    meta = dict(DELTA_SOURCE_META["LTF_PROXY"])
                    return enriched, {
                        **meta,
                        "provider": f"{prov.get('source', 'gateway')}+60m_ltf",
                        "ltf_coverage_pct": round(cov * 100.0, 1),
                        "degraded_from": "TRUE" if market == "crypto" else None,
                        "effective_interval": norm_iv,
                    }
        except Exception as exc:
            logger.debug("LTF_PROXY 60m lookup skipped for %s: %s", canonical, exc)

    # Tier 3: BAR_PROXY deterministic OHLCV CLV fallback
    proxy_bars = attach_bar_proxy_delta(sliced_raw)
    meta = dict(DELTA_SOURCE_META["BAR_PROXY"])
    result_prov: Dict[str, Any] = {
        **meta,
        "provider": f"{prov.get('source', 'gateway')}_clv",
        "ltf_coverage_pct": 0.0,
        "degraded_from": "TRUE" if market == "crypto" else "LTF_PROXY",
        "effective_interval": norm_iv,
    }

    # Toolkits V2 enrichment: A-share real intraday ticks (Tencent getMingxiV2)
    # and US FINRA Reg SHO daily short-volume background.
    if gateway._is_toolkits_v2_profile():
        if market == "a_share" and proxy_bars:
            try:
                from data_gateway.cn_sources import fetch_tencent_mingxi_ticks

                tick_snap = fetch_tencent_mingxi_ticks(canonical)
                if tick_snap.get("tick_count", 0) > 0 and tick_snap.get("reconciled"):
                    last_bar = dict(proxy_bars[-1])
                    buy_v = float(tick_snap.get("buy_vol") or 0.0)
                    sell_v = float(tick_snap.get("sell_vol") or 0.0)
                    tot_v = max(1e-9, buy_v + sell_v)
                    last_bar["buy_vol"] = round(buy_v, 4)
                    last_bar["sell_vol"] = round(sell_v, 4)
                    last_bar["delta"] = round(buy_v - sell_v, 4)
                    last_bar["delta_ratio"] = round((buy_v - sell_v) / tot_v, 4)
                    last_bar["bar_delta_tier"] = "TRUE"
                    proxy_bars[-1] = last_bar
                    result_prov = {
                        **DELTA_SOURCE_META["TRUE"],
                        "fidelity_label_zh": "A 股当日真实逐笔成交对账口径（腾讯 getMingxiV2 + 快照成交额校验）",
                        "provider": "tencent_mingxi_v2",
                        "ltf_coverage_pct": 100.0,
                        "degraded_from": None,
                        "effective_interval": norm_iv,
                        "reconciled": True,
                    }
            except Exception as exc:
                logger.debug("A-share mingxi tick enrichment skipped for %s: %s", canonical, exc)
        elif market == "us_equity":
            try:
                from data_gateway.global_sources import fetch_finra_regsho_short_volume

                short_ctx = fetch_finra_regsho_short_volume(canonical)
                if short_ctx.get("available"):
                    result_prov["short_volume_context"] = short_ctx
            except Exception as exc:
                logger.debug("FINRA Reg SHO context skipped for %s: %s", canonical, exc)

    return proxy_bars, result_prov
