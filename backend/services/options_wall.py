"""US Equity Options Anomaly Wall, Directional Dollar PCR & ATM Straddle Expected Move.

100% original MIT implementation for QuantPilot-AI:
- Supports US equities & ETFs only (HK/A-shares/crypto/indices return `supported=False` gracefully).
- The Yahoo/yfinance options path is policy-gated before cache lookup or network I/O.
- Selects optimal 2-11 day Friday weekly main expiration (skips expiring 0DTE after 15:45 ET).
- Filters penny contracts (< $0.05) and deep-ITM synthetic rolls (Call >= 0.975*spot, Put <= 1.025*spot).
- Computes blended PCR (0.45 volume PCR + 0.55 directional dollar PCR) with semantic inversion for
  inverse ETFs (SQQQ / SOXS / VIXY / ...).
- Identifies top Call Resistance Wall & Put Support Wall with 1.35x unusual-opening boost (vol > 1.2 * OI).
- Estimates weekly Expected Move band (ATM Straddle * 0.85) & ATM Implied Volatility.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from data_gateway.access_policy import SourceAccessDenied
from data_gateway.source_guard import evaluate_provider_access, provider_authorization_summary
from data_gateway.symbols import resolve_symbol_identity
from services.market_regime import INVERSE_HEDGE_SYMBOLS

logger = logging.getLogger(__name__)

_ET_TZ = ZoneInfo("America/New_York")
DEFAULT_OPTIONS_TTL_SECONDS = 1800.0  # 30 minutes

_OPTIONS_LOCK = threading.Lock()
_OPTIONS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_OPTIONS_PROVIDER = "yfinance"

# Test seam: fn(symbol) -> (expiration_str, spot_price, calls_list, puts_list)
_OPTIONS_FETCHER_OVERRIDE: Optional[
    Callable[[str], Tuple[Optional[str], Optional[float], List[Dict[str, Any]], List[Dict[str, Any]]]]
] = None


def set_options_chain_fetcher(
    fn: Optional[Callable[[str], Tuple[Optional[str], Optional[float], List[Dict[str, Any]], List[Dict[str, Any]]]]]
) -> None:
    """Test seam: inject offline options chain fetcher returning (expiry, spot, calls, puts)."""
    global _OPTIONS_FETCHER_OVERRIDE
    _OPTIONS_FETCHER_OVERRIDE = fn


def clear_options_cache() -> None:
    with _OPTIONS_LOCK:
        _OPTIONS_CACHE.clear()


def _options_access_decision():
    """Evaluate the registered options provider without performing any network I/O."""
    return evaluate_provider_access(
        _OPTIONS_PROVIDER,
        market="US",
        capability_kind="options",
    )


def _authorization_unavailable(
    canonical: str,
    market: str,
    decision,
) -> Dict[str, Any]:
    summary = provider_authorization_summary(_OPTIONS_PROVIDER)
    status = str(decision.data_authorization or summary["authorization_status"])
    label = str(summary["authorization_label_zh"])
    return {
        "symbol": canonical,
        "market": market,
        "supported": True,
        "available": False,
        "degraded": False,
        "reason": f"美股期权链来源未获授权（{label}），本次不读取上游，也不返回旧缓存。",
        "reason_zh": f"美股期权链来源未获授权（{label}），本次不读取上游，也不返回旧缓存。",
        "authorization_status": status,
        "authorization_label_zh": label,
        "authorization_note_zh": summary["authorization_note_zh"],
        "public_display_allowed": False,
        "request_allowed": False,
        "cache_hit": False,
        "source": "unavailable",
    }


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def select_main_expiration(expirations: Sequence[str], now_et: Optional[datetime] = None) -> Optional[str]:
    """Select preferred 2-11 day Friday weekly main expiration, skipping late-day 0DTE."""
    if not expirations:
        return None
    ref = now_et or datetime.now(_ET_TZ)
    today = ref.date()
    hr = ref.hour + ref.minute / 60.0

    valid: List[Tuple[int, str]] = []
    fridays: List[Tuple[int, str]] = []
    for raw in expirations[:8]:
        try:
            ed = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        days_out = (ed - today).days
        if days_out < 0 or (days_out == 0 and hr >= 15.75):
            continue
        valid.append((days_out, str(raw)[:10]))
        if 2 <= days_out <= 11 and ed.weekday() == 4:
            fridays.append((days_out, str(raw)[:10]))

    if fridays:
        fridays.sort(key=lambda x: x[0])
        return fridays[0][1]
    ge2 = [x for x in valid if x[0] >= 2]
    if ge2:
        ge2.sort(key=lambda x: x[0])
        return ge2[0][1]
    if valid:
        valid.sort(key=lambda x: x[0])
        return valid[0][1]
    return str(expirations[0])[:10]


def _normalize_contracts(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, float]]:
    out: List[Dict[str, float]] = []
    for r in rows:
        strike = _safe_float(r.get("strike"), 0.0)
        if strike <= 0:
            continue
        vol = max(0.0, _safe_float(r.get("volume"), 0.0))
        oi = max(0.0, _safe_float(r.get("openInterest", r.get("open_interest")), 0.0))
        last_px = max(0.0, _safe_float(r.get("lastPrice", r.get("last_price")), 0.0))
        bid = max(0.0, _safe_float(r.get("bid"), 0.0))
        ask = max(0.0, _safe_float(r.get("ask"), 0.0))
        mid = (bid + ask) * 0.5 if (bid > 0 and ask > 0) else 0.0
        eff_price = last_px if last_px > 0 else mid
        iv = max(0.0, _safe_float(r.get("impliedVolatility", r.get("implied_volatility")), 0.0))
        out.append(
            {
                "strike": strike,
                "volume": vol,
                "open_interest": oi,
                "eff_price": eff_price,
                "dollar_val": vol * eff_price * 100.0,
                "iv": iv,
            }
        )
    return out


def _filter_directional_band(contracts: List[Dict[str, float]], opt_type: str, spot: float) -> List[Dict[str, float]]:
    """Filter out deep-ITM synthetic rolls (keep OTM + near-ATM directional flow)."""
    if spot <= 0:
        return contracts
    if opt_type == "Call":
        return [c for c in contracts if c["strike"] >= spot * 0.975 and c["strike"] <= spot * 1.45]
    return [c for c in contracts if c["strike"] <= spot * 1.025 and c["strike"] >= spot * 0.65]


def _pick_wall(contracts: List[Dict[str, float]], opt_type: str, spot: float) -> Optional[Dict[str, Any]]:
    active = [c for c in contracts if c["volume"] >= 10] or [c for c in contracts if c["volume"] > 0]
    if not active:
        return None
    non_penny = [c for c in active if c["eff_price"] >= 0.05]
    pool = non_penny if non_penny else active
    directional = _filter_directional_band(pool, opt_type, spot)
    if directional:
        pool = directional
    elif spot > 0:
        near = [c for c in pool if spot * 0.70 <= c["strike"] <= spot * 1.40]
        if near:
            pool = near

    def _score(c: Dict[str, float]) -> float:
        unusual = 1.35 if (c["open_interest"] > 0 and c["volume"] > c["open_interest"] * 1.2) else 1.0
        return c["dollar_val"] * unusual

    top = max(pool, key=_score)
    is_unusual = bool(top["open_interest"] > 0 and top["volume"] > top["open_interest"] * 1.2)
    return {
        "strike": round(top["strike"], 2),
        "volume": int(round(top["volume"])),
        "open_interest": int(round(top["open_interest"])),
        "dollar_premium": round(top["dollar_val"], 1),
        "unusual_opening": is_unusual,
        "option_type": opt_type,
    }


def analyze_options_chain(
    symbol: str,
    expiration: str,
    calls_raw: Sequence[Dict[str, Any]],
    puts_raw: Sequence[Dict[str, Any]],
    *,
    spot_price: Optional[float] = None,
    today_et: Optional[date] = None,
) -> Dict[str, Any]:
    """Deterministically compute Directional Dollar PCR, Call/Put walls, ATM IV, and Expected Move."""
    sym = symbol.strip().upper()
    calls = _normalize_contracts(calls_raw)
    puts = _normalize_contracts(puts_raw)

    if not calls and not puts:
        return {
            "symbol": sym,
            "supported": True,
            "available": False,
            "reason": "未获取到有效美股期权合约数据。",
        }

    spot = _safe_float(spot_price, 0.0)
    if spot <= 0:
        active_strikes = sorted(c["strike"] for c in (calls + puts) if c["volume"] > 0)
        if not active_strikes:
            active_strikes = sorted(c["strike"] for c in (calls + puts))
        spot = active_strikes[len(active_strikes) // 2] if active_strikes else 0.0

    call_vol = sum(c["volume"] for c in calls)
    put_vol = sum(p["volume"] for p in puts)
    if call_vol <= 0 and put_vol <= 0:
        return {
            "symbol": sym,
            "supported": True,
            "available": False,
            "reason": "当期期权成交量为零。",
        }

    volume_pcr = round(put_vol / call_vol, 2) if call_vol > 0 else 1.0

    # Directional dollar PCR (excludes penny contracts & deep-ITM synthetic rolls)
    dir_calls = _filter_directional_band([c for c in calls if c["eff_price"] >= 0.05], "Call", spot)
    dir_puts = _filter_directional_band([p for p in puts if p["eff_price"] >= 0.05], "Put", spot)
    call_dollar = sum(c["dollar_val"] for c in dir_calls)
    put_dollar = sum(p["dollar_val"] for p in dir_puts)
    dollar_pcr = round(put_dollar / call_dollar, 2) if call_dollar > 0 else volume_pcr
    effective_pcr = round(0.45 * volume_pcr + 0.55 * dollar_pcr, 2)

    is_inverse = sym in INVERSE_HEDGE_SYMBOLS
    if is_inverse:
        if effective_pcr <= 0.75:
            sentiment = "HEDGE_BEARISH_MARKET"
            sentiment_tone = "caution"
            sentiment_zh = "买 Call 对冲（偏空大盘）"
        elif effective_pcr >= 1.25:
            sentiment = "HEDGE_BULLISH_MARKET"
            sentiment_tone = "positive"
            sentiment_zh = "买 Put 押注回落（利好大盘）"
        else:
            sentiment = "NEUTRAL"
            sentiment_tone = "neutral"
            sentiment_zh = "对冲博弈均衡"
    else:
        if effective_pcr < 0.85:
            sentiment = "BULLISH"
            sentiment_tone = "positive"
            sentiment_zh = "期权资金偏多看涨"
        elif effective_pcr <= 1.15:
            sentiment = "NEUTRAL"
            sentiment_tone = "neutral"
            sentiment_zh = "期权多空均衡"
        else:
            sentiment = "BEARISH"
            sentiment_tone = "negative"
            sentiment_zh = "期权资金偏空对冲"

    call_wall = _pick_wall(calls, "Call", spot)
    put_wall = _pick_wall(puts, "Put", spot)

    # ATM Straddle Expected Move & ATM IV
    atm_iv_pct: Optional[float] = None
    expected_move_pct: Optional[float] = None
    expected_low: Optional[float] = None
    expected_high: Optional[float] = None
    days_to_expiry: Optional[int] = None
    ref_today = today_et or datetime.now(_ET_TZ).date()
    try:
        days_to_expiry = max(1, (datetime.strptime(expiration[:10], "%Y-%m-%d").date() - ref_today).days)
    except ValueError:
        days_to_expiry = 3

    if spot > 0 and calls and puts:
        atm_c = min(calls, key=lambda c: abs(c["strike"] - spot))
        atm_p = min(puts, key=lambda p: abs(p["strike"] - spot))
        straddle = atm_c["eff_price"] + atm_p["eff_price"]
        if straddle > 0:
            expected_move_pct = round(min(35.0, max(0.8, (straddle * 0.85 / spot) * 100.0)), 1)
            expected_low = round(spot * (1.0 - expected_move_pct / 100.0), 2)
            expected_high = round(spot * (1.0 + expected_move_pct / 100.0), 2)
        iv_vals = [v for v in (atm_c["iv"], atm_p["iv"]) if 0.05 < v < 4.5]
        if iv_vals:
            atm_iv_pct = round((sum(iv_vals) / len(iv_vals)) * 100.0, 1)
        elif straddle > 0 and days_to_expiry:
            approx_iv = (straddle / (0.798 * spot * math.sqrt(days_to_expiry / 365.0))) * 100.0
            atm_iv_pct = round(min(280.0, max(8.0, approx_iv)), 1)

    return {
        "symbol": sym,
        "supported": True,
        "available": True,
        "expiration": expiration,
        "days_to_expiry": days_to_expiry,
        "spot_price": round(spot, 2) if spot > 0 else None,
        "is_inverse_etf": is_inverse,
        "call_volume": int(round(call_vol)),
        "put_volume": int(round(put_vol)),
        "call_dollar_premium": round(call_dollar, 1),
        "put_dollar_premium": round(put_dollar, 1),
        "volume_pcr": volume_pcr,
        "dollar_pcr": dollar_pcr,
        "effective_pcr": effective_pcr,
        "sentiment": sentiment,
        "sentiment_tone": sentiment_tone,
        "sentiment_zh": sentiment_zh,
        "call_wall": call_wall,
        "put_wall": put_wall,
        "atm_iv_pct": atm_iv_pct,
        "expected_move_pct": expected_move_pct,
        "expected_low": expected_low,
        "expected_high": expected_high,
        "source": "yahoo_options",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _fetch_live_yfinance_chain(
    yahoo_symbol: str,
) -> Tuple[Optional[str], Optional[float], List[Dict[str, Any]], List[Dict[str, Any]]]:
    decision = _options_access_decision()
    if not decision.allowed:
        raise SourceAccessDenied(decision)

    import yfinance as yf

    tk = yf.Ticker(yahoo_symbol)
    exps = list(tk.options or [])
    if not exps:
        return None, None, [], []
    exp = select_main_expiration(exps)
    if not exp:
        return None, None, [], []
    chain = tk.option_chain(exp)
    calls_df = getattr(chain, "calls", None)
    puts_df = getattr(chain, "puts", None)
    calls = calls_df.to_dict("records") if calls_df is not None and not calls_df.empty else []
    puts = puts_df.to_dict("records") if puts_df is not None and not puts_df.empty else []
    spot: Optional[float] = None
    try:
        fi = getattr(tk, "fast_info", None)
        if fi is not None:
            raw_lp = fi.get("lastPrice") if hasattr(fi, "get") else getattr(fi, "last_price", None)
            if raw_lp and float(raw_lp) > 0:
                spot = float(raw_lp)
    except Exception:
        pass
    return exp, spot, calls, puts


def get_options_wall(
    symbol: str,
    *,
    spot_price: Optional[float] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch & analyze the policy-gated US options wall with authorization-aware caching."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]

    if market != "us_equity" or canonical.startswith("^") or "=" in canonical:
        return {
            "symbol": canonical,
            "market": market,
            "supported": False,
            "available": False,
            "reason": "公开期权主力墙仅支持美股正股与美股 ETF。",
        }

    # Authorization is evaluated before cache lookup so a policy change or old
    # cache entry can never widen access.
    decision = _options_access_decision()
    if not decision.allowed:
        logger.info(
            "Options wall blocked by source authorization for %s: %s",
            canonical,
            decision.code,
        )
        return _authorization_unavailable(canonical, market, decision)

    if not force_refresh and _OPTIONS_FETCHER_OVERRIDE is None:
        now_m = time.monotonic()
        with _OPTIONS_LOCK:
            cached = _OPTIONS_CACHE.get(canonical)
            if cached and (now_m - cached[0]) < DEFAULT_OPTIONS_TTL_SECONDS:
                out = dict(cached[1])
                out["cache_hit"] = True
                return out

    try:
        if _OPTIONS_FETCHER_OVERRIDE is not None:
            exp, fetched_spot, calls, puts = _OPTIONS_FETCHER_OVERRIDE(canonical)
        else:
            exp, fetched_spot, calls, puts = _fetch_live_yfinance_chain(ident["yahoo"])
    except SourceAccessDenied as exc:
        logger.info("Options wall authorization changed during fetch for %s: %s", canonical, exc)
        return _authorization_unavailable(canonical, market, exc.decision)
    except Exception as exc:
        logger.debug("Options chain fetch degraded for %s: %s", canonical, exc)
        return {
            "symbol": canonical,
            "market": market,
            "supported": True,
            "available": False,
            "degraded": True,
            "reason": "期权链数据源暂不可用，已静默降级。",
        }

    if not exp or (not calls and not puts):
        return {
            "symbol": canonical,
            "market": market,
            "supported": True,
            "available": False,
            "reason": "该标的暂无公开活跃期权链。",
        }

    eff_spot = spot_price if (spot_price is not None and spot_price > 0) else fetched_spot
    result = analyze_options_chain(
        canonical,
        exp,
        calls,
        puts,
        spot_price=eff_spot,
    )
    result["market"] = market
    result["cache_hit"] = False
    authorization = provider_authorization_summary(_OPTIONS_PROVIDER)
    result["authorization_status"] = str(
        decision.data_authorization or authorization["authorization_status"]
    )
    result["authorization_label_zh"] = authorization["authorization_label_zh"]
    result["authorization_note_zh"] = authorization["authorization_note_zh"]
    result["public_display_allowed"] = False
    result["request_allowed"] = True
    if result.get("available") and _OPTIONS_FETCHER_OVERRIDE is None:
        with _OPTIONS_LOCK:
            _OPTIONS_CACHE[canonical] = (time.monotonic(), dict(result))
    return result
