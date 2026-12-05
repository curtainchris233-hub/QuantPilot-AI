"""Cross-Market Multi-Currency FX Snapshot & Zero-Residual Attribution Service (`v3.7` PR-B).

Supports `CNY` (default display currency per user preference), `USD`, `HKD`, and `USDT` (`USDC`):
- Fetches policy-gated FX pairs (`CNY=X` for `USD/CNY`, `HKD=X` for `USD/HKD`, `USDT-USD`) via
  `DataGateway` with 600s TTL cache.
- When upstream FX quotes are offline/unavailable, falls back to conservative reference anchor
  rates and explicitly stamps `fx_quality = "STATIC_FALLBACK"` (never silent).
- Implements exact zero-residual Brinson/Karnosky-Singer position & roundtrip P&L decomposition:
    `Total Base PnL = Asset Price Alpha (at spot FX) + FX Translation PnL (on cost basis)`
  satisfying `round(asset_pnl + fx_pnl, 2) == total_pnl` in all currency directions.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from data_gateway.symbols import resolve_symbol_identity

logger = logging.getLogger(__name__)

SUPPORTED_DISPLAY_CURRENCIES = ("CNY", "USD", "HKD")

# Units of currency per 1.00 USD (conservative offline reference anchors)
STATIC_UNITS_PER_USD: Dict[str, float] = {
    "USD": 1.0,
    "CNY": 7.24,
    "HKD": 7.78,
    "USDT": 1.0,
    "USDC": 1.0,
}

_FX_BOUNDS_PER_USD: Dict[str, Tuple[float, float]] = {
    "CNY": (5.50, 9.50),
    "HKD": (7.50, 8.10),
    "USDT": (0.94, 1.06),
}

_FX_LOCK = threading.Lock()
_FX_CACHE: Optional[Tuple[float, Dict[str, Any]]] = None
_FX_TTL_SECONDS = 600.0


def normalize_currency_code(raw: Optional[str], fallback: str = "CNY") -> str:
    c = (raw or "").strip().upper()
    if c in ("RMB", "CNH", "CNY"):
        return "CNY"
    if c in ("USD", "HKD", "USDT", "USDC"):
        return c
    return fallback


def infer_native_currency(symbol: str, explicit_currency: Optional[str] = None) -> str:
    if explicit_currency and explicit_currency.strip():
        return normalize_currency_code(explicit_currency, fallback="USD")
    s = (symbol or "").strip().upper()
    if s.endswith("-USDT"):
        return "USDT"
    if s.endswith("-USDC"):
        return "USDC"
    try:
        ident = resolve_symbol_identity(s)
        return normalize_currency_code(ident.get("currency"), fallback="USD")
    except Exception:
        if s.endswith(".HK"):
            return "HKD"
        if s.endswith((".SH", ".SS", ".SZ", ".BJ")):
            return "CNY"
        return "USD"


def get_units_per_usd_snapshot(force_refresh: bool = False) -> Dict[str, Any]:
    """Return `{rates_per_usd, fx_quality, as_of, sources}` with 10-minute in-memory TTL cache."""
    global _FX_CACHE
    now = time.monotonic()
    if not force_refresh and _FX_CACHE is not None:
        ts, snap = _FX_CACHE
        if (now - ts) < _FX_TTL_SECONDS:
            return snap

    rates = dict(STATIC_UNITS_PER_USD)
    sources: Dict[str, str] = {"USD": "IDENTITY"}
    live_hits = 0

    try:
        from data_gateway.gateway import gateway

        pairs = [
            ("CNY", "CNY=X", False),
            ("HKD", "HKD=X", False),
            ("USDT", "USDT-USD", True),  # USDT-USD is USD per 1 USDT -> invert for USDT per 1 USD
        ]
        for ccy, ticker, invert in pairs:
            try:
                q = gateway.get_quote(ticker, force_refresh=force_refresh)
                px = q.get("price")
                qual = str(q.get("quality_status") or "UNAVAILABLE").upper()
                if px is not None and qual != "UNAVAILABLE":
                    val = (1.0 / float(px)) if (invert and float(px) > 0) else float(px)
                    lo, hi = _FX_BOUNDS_PER_USD[ccy]
                    if math.isfinite(val) and lo <= val <= hi:
                        rates[ccy] = round(val, 6)
                        sources[ccy] = str(q.get("source") or "live_quote")
                        if ccy in ("CNY", "HKD"):
                            live_hits += 1
                        continue
            except Exception as exc:
                logger.debug("FX lookup degraded for %s (%s): %s", ccy, ticker, exc)
            sources[ccy] = "STATIC_FALLBACK"
    except Exception:
        sources["CNY"] = "STATIC_FALLBACK"
        sources["HKD"] = "STATIC_FALLBACK"
        sources["USDT"] = "STATIC_FALLBACK"

    rates["USDC"] = 1.0
    fx_quality = "LIVE" if live_hits == 2 else ("PARTIAL_LIVE" if live_hits == 1 else "STATIC_FALLBACK")
    snap = {
        "rates_per_usd": rates,
        "fx_quality": fx_quality,
        "sources": sources,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }
    with _FX_LOCK:
        _FX_CACHE = (now, snap)
    return snap


def cross_rate(
    src_currency: str,
    dst_currency: str,
    rates_per_usd: Optional[Dict[str, float]] = None,
) -> float:
    """Compute exact symmetric cross rate `1 unit of src_currency -> X units of dst_currency`."""
    r = rates_per_usd or STATIC_UNITS_PER_USD
    s = normalize_currency_code(src_currency, fallback="USD")
    d = normalize_currency_code(dst_currency, fallback="CNY")
    if s == d:
        return 1.0
    r_src = float(r.get(s) or STATIC_UNITS_PER_USD.get(s, 1.0))
    r_dst = float(r.get(d) or STATIC_UNITS_PER_USD.get(d, 1.0))
    return r_dst / max(r_src, 1e-9)


def serialize_fx_rates_anchor(rates_per_usd: Optional[Dict[str, float]] = None) -> str:
    snap = rates_per_usd or get_units_per_usd_snapshot()["rates_per_usd"]
    compact = {k: round(float(snap.get(k, v)), 6) for k, v in STATIC_UNITS_PER_USD.items()}
    return json.dumps(compact, separators=(",", ":"))


def parse_fx_rates_anchor(raw_json: Optional[str]) -> Optional[Dict[str, float]]:
    if not raw_json or not isinstance(raw_json, str):
        return None
    try:
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            return None
        out = dict(STATIC_UNITS_PER_USD)
        valid_any = False
        for k in STATIC_UNITS_PER_USD:
            if k in parsed and parsed[k] is not None:
                v = float(parsed[k])
                if math.isfinite(v) and v > 0:
                    out[k] = v
                    valid_any = True
        return out if valid_any else None
    except Exception:
        return None


def decompose_fx_position_pnl(
    *,
    quantity: float,
    entry_price: float,
    current_price: float,
    native_currency: str,
    base_currency: str,
    spot_rates_per_usd: Dict[str, float],
    entry_rates_per_usd: Optional[Dict[str, float]] = None,
    fees_native: float = 0.0,
) -> Dict[str, Any]:
    """Decompose position/roundtrip P&L in `base_currency` with 0.00 rounding residual.

    Identity (before fees):
      `Q * (P_t * FX_t - P_0 * FX_0) = Q * (P_t - P_0) * FX_t  +  Q * P_0 * (FX_t - FX_0)`
                                       |--- Asset Price Alpha ---|   |--- FX Translation ---|
    """
    src = normalize_currency_code(native_currency, fallback="USD")
    dst = normalize_currency_code(base_currency, fallback="CNY")
    fx_spot = cross_rate(src, dst, spot_rates_per_usd)

    if src == dst:
        fx_entry = 1.0
        fx_basis = "SAME_CURRENCY"
    elif entry_rates_per_usd is not None:
        fx_entry = cross_rate(src, dst, entry_rates_per_usd)
        fx_basis = "RECORDED_ENTRY_FX"
    else:
        fx_entry = fx_spot
        fx_basis = "SPOT_ASSUMED"

    qty = float(quantity)
    p0 = float(entry_price)
    pt = float(current_price)
    fee_base = float(fees_native or 0.0) * fx_spot

    mkt_val_base = qty * pt * fx_spot
    cost_basis_base = qty * p0 * fx_entry

    raw_total_pnl_base = mkt_val_base - cost_basis_base - fee_base
    raw_asset_alpha_base = qty * (pt - p0) * fx_spot - fee_base

    total_pnl_base = round(raw_total_pnl_base, 2)
    if fx_basis in ("SAME_CURRENCY", "SPOT_ASSUMED"):
        asset_alpha_base = total_pnl_base
        fx_pnl_base = 0.0
    else:
        asset_alpha_base = round(raw_asset_alpha_base, 2)
        fx_pnl_base = round(total_pnl_base - asset_alpha_base, 2)

    base_ret_pct = (total_pnl_base / cost_basis_base * 100.0) if cost_basis_base > 1e-9 else 0.0

    return {
        "native_currency": src,
        "base_currency": dst,
        "spot_fx_rate": round(fx_spot, 6),
        "entry_fx_rate": round(fx_entry, 6),
        "fx_basis": fx_basis,
        "market_value_base": round(mkt_val_base, 2),
        "cost_basis_base": round(cost_basis_base, 2),
        "total_pnl_base": total_pnl_base,
        "asset_alpha_pnl_base": asset_alpha_base,
        "fx_translation_pnl_base": fx_pnl_base,
        "base_return_pct": round(base_ret_pct, 2),
    }


def get_fx_matrix_response(base: str = "CNY", force_refresh: bool = False) -> Dict[str, Any]:
    """Build public `/api/market/fx-rates` response anchored to `base` (`CNY` default)."""
    target = normalize_currency_code(base, fallback="CNY")
    if target not in SUPPORTED_DISPLAY_CURRENCIES:
        target = "CNY"
    snap = get_units_per_usd_snapshot(force_refresh=force_refresh)
    r = snap["rates_per_usd"]

    conversions = {
        ccy: round(cross_rate(ccy, target, r), 6)
        for ccy in ("CNY", "USD", "HKD", "USDT")
    }
    return {
        "base_currency": target,
        "supported_base_currencies": list(SUPPORTED_DISPLAY_CURRENCIES),
        "fx_quality": snap["fx_quality"],
        "as_of": snap["as_of"],
        "rates_to_base": conversions,
        "rates_per_usd": r,
        "sources": snap["sources"],
    }
