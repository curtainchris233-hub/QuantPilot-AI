"""Macro Market Regime, Cross-Market Liquidity, Defensive Flight & Single-Stock Crash Halt Engine.

100% original MIT implementation designed for QuantPilot-AI:
- Policy-gated VIX term-structure state machine (^VIX / ^VIX3M / ^VXN / ^VVIX) with strict causal
  forward-fill alignment (never backfills) and 4 states:
    BACKWARDATION_BRAKE | WASHOUT_BOTTOM_WINDOW | ELEVATED_CAUTION | CALM_CONTANGO (+ UNAVAILABLE)
- Cross-market liquidity 3-factor pressure monitor (HYG/IEF credit ratio, DXY/UUP dollar index,
  JPY=X carry unwind)
- Defensive-flight institutional deleveraging divergence (spot during US regular hours,
  futures proxy NQ=F / ZB=F / GC=F off-hours)
- Single-stock ATR-adaptive crash halt & 3-day anti-knife-catching cooldown (exempts inverse
  hedge ETFs such as SQQQ / SOXS / VIXY)
- Deterministic LLM risk-lock evaluator & post-generation regex safety net
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import requests

from data_gateway.access_policy import SourceAccessDenied
from data_gateway.providers import HTTP_HEADERS
from data_gateway.source_guard import evaluate_provider_access, provider_authorization_summary

logger = logging.getLogger(__name__)

_ET_TZ = ZoneInfo("America/New_York")

VIX_SERIES_SYMBOLS: Tuple[str, ...] = ("^VIX", "^VIX3M", "^VXN", "^VVIX")
LIQUIDITY_SYMBOLS: Tuple[str, ...] = ("HYG", "IEF", "DX-Y.NYB", "JPY=X")

DEFENSIVE_SPOT_BASKET: Tuple[str, ...] = ("TLT", "GLD", "XLP", "XLV")
OFFENSIVE_SPOT_BASKET: Tuple[str, ...] = ("QQQ", "SMH", "NVDA")
OVERNIGHT_FUTURES_BASKET: Tuple[str, ...] = ("NQ=F", "ZB=F", "GC=F")

INVERSE_HEDGE_SYMBOLS = frozenset(
    {"SQQQ", "SOXS", "VIXY", "UVXY", "SDOW", "SPXU", "7552.HK", "7500.HK"}
)

_REGIME_CACHE_LOCK = threading.Lock()
_REGIME_CACHE: Dict[str, Tuple[float, float, Dict[str, Any]]] = {}
DEFAULT_CACHE_TTL_SECONDS = 180.0
NEGATIVE_CACHE_TTL_SECONDS = 30.0

# Optional test injection seams (None in production)
_SERIES_FETCHER_OVERRIDE: Optional[Callable[[Sequence[str]], Dict[str, List[Tuple[str, float]]]]] = None
_QUOTE_CHG_FETCHER_OVERRIDE: Optional[Callable[[Sequence[str]], Dict[str, Optional[float]]]] = None
_YAHOO_PROVIDER = "yahoo_v8"
_CBOE_PROVIDER = "cboe_cdn"

_AGGRESSIVE_BUY_PATTERNS: Tuple[str, ...] = (
    "重仓抄底",
    "满仓买入",
    "全仓买入",
    "满仓抄底",
    "果断抄底",
    "立刻抄底",
    "立即抄底",
    "立刻买入",
    "逢低重仓",
    "加杠杆买入",
    "加杠杆做多",
    "无脑抄底",
    "大胆抄底",
    "积极抄底",
    "全力做多",
)

_NEGATION_PREFIXES: Tuple[str, ...] = (
    "禁止",
    "严禁",
    "切勿",
    "切忌",
    "不要",
    "不宜",
    "避免",
    "不可",
    "勿",
    "不建议",
    "不构成",
    "暂停",
    "停止",
    "拒绝",
    "并非",
    "无需",
)

RISK_OVERRIDE_BANNER = (
    "⚠️ 【系统代码级硬风控覆盖提示】当前处于硬风控锁定期（VIX 期限倒挂 / 单标暴跌熔断防接刀），"
    "上述 AI 解读中若出现左侧抄底或激进做多措辞，一律以确定性风控铁律为准：严禁左侧接飞刀，优先防守与等待右侧企稳。"
)


def set_series_fetcher(
    fn: Optional[Callable[[Sequence[str]], Dict[str, List[Tuple[str, float]]]]]
) -> None:
    """Test seam: inject offline (date_str, close) series fetcher for regime & liquidity."""
    global _SERIES_FETCHER_OVERRIDE
    _SERIES_FETCHER_OVERRIDE = fn


def set_quote_change_fetcher(
    fn: Optional[Callable[[Sequence[str]], Dict[str, Optional[float]]]]
) -> None:
    """Test seam: inject offline symbol -> daily_pct_change fetcher for defensive flight."""
    global _QUOTE_CHG_FETCHER_OVERRIDE
    _QUOTE_CHG_FETCHER_OVERRIDE = fn


def clear_regime_cache() -> None:
    """Clear in-memory regime & liquidity TTL cache (used in tests and manual refresh)."""
    with _REGIME_CACHE_LOCK:
        _REGIME_CACHE.clear()


def _access_decision(provider: str):
    return evaluate_provider_access(
        provider,
        market="US",
        capability_kind="bars",
    )


def _series_access_context() -> Dict[str, Any]:
    yahoo = _access_decision(_YAHOO_PROVIDER)
    cboe = _access_decision(_CBOE_PROVIDER)
    signature = "|".join(
        f"{provider}:{int(decision.allowed)}:{decision.data_authorization or 'NA'}"
        for provider, decision in (
            (_YAHOO_PROVIDER, yahoo),
            (_CBOE_PROVIDER, cboe),
        )
    )
    return {
        _YAHOO_PROVIDER: yahoo,
        _CBOE_PROVIDER: cboe,
        "signature": signature,
    }


def _authorization_metadata(
    decisions: Dict[str, Any],
    providers: Sequence[str],
) -> Dict[str, Any]:
    rows: Dict[str, Dict[str, Any]] = {}
    statuses: List[str] = []
    allowed_any = False
    for provider in providers:
        decision = decisions[provider]
        summary = provider_authorization_summary(provider)
        status = str(decision.data_authorization or summary["authorization_status"])
        statuses.append(status)
        allowed_any = allowed_any or bool(decision.allowed)
        rows[provider] = {
            "authorization_status": status,
            "authorization_label_zh": summary["authorization_label_zh"],
            "authorization_note_zh": summary["authorization_note_zh"],
            "public_display_allowed": False,
            "request_allowed": bool(decision.allowed),
        }
    if "PROHIBITED" in statuses:
        overall_status = "PROHIBITED"
    elif "UNREGISTERED" in statuses:
        overall_status = "UNREGISTERED"
    elif statuses and all(status == "NOT_VERIFIED" for status in statuses):
        overall_status = "NOT_VERIFIED"
    else:
        overall_status = statuses[0] if statuses else "UNREGISTERED"
    return {
        "authorization_status": overall_status,
        "public_display_allowed": False,
        "research_request_allowed": allowed_any,
        "source_authorization": rows,
    }


def _attach_authorization(
    payload: Dict[str, Any],
    context: Dict[str, Any],
    providers: Sequence[str],
) -> Dict[str, Any]:
    out = dict(payload)
    out.update(
        _authorization_metadata(
            {provider: context[provider] for provider in providers},
            providers,
        )
    )
    return out


def _cache_get(key: str) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    with _REGIME_CACHE_LOCK:
        entry = _REGIME_CACHE.get(key)
        if entry and (now - entry[0]) < entry[1]:
            return dict(entry[2])
    return None


def _cache_set(key: str, payload: Dict[str, Any], ttl: float = DEFAULT_CACHE_TTL_SECONDS) -> None:
    with _REGIME_CACHE_LOCK:
        _REGIME_CACHE[key] = (time.monotonic(), float(ttl), dict(payload))


def peek_cached_vix_regime(session_code: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Return fresh cached VIX regime snapshot without triggering any network I/O."""
    context = _series_access_context()
    if not context[_YAHOO_PROVIDER].allowed and not context[_CBOE_PROVIDER].allowed:
        return None
    return _cache_get(
        f"vix_regime:{session_code or 'auto'}:{context['signature']}"
    )


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _us_market_session_code(now_utc: Optional[datetime] = None) -> str:
    """Return US equity session code honoring XNYS holidays, DST, and early closes (e.g. 13:00 ET Black Friday)."""
    dt_utc = now_utc or datetime.now(timezone.utc)
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    try:
        from services.market_calendar import get_live_market_session

        sess = get_live_market_session("US", now_utc=dt_utc)
        st = str(sess.get("status") or "").upper()
        if st == "OPEN":
            return "REGULAR"
        if st == "PRE_MARKET":
            return "PRE_MARKET"
        if st == "AFTER_HOURS":
            return "POST_MARKET"
        if sess.get("is_holiday"):
            return "HOLIDAY"
        et = dt_utc.astimezone(_ET_TZ)
        return "WEEKEND" if et.weekday() >= 5 else "OVERNIGHT"
    except Exception:
        et = dt_utc.astimezone(_ET_TZ)
        if et.weekday() >= 5:
            return "WEEKEND"
        mins = et.hour * 60 + et.minute
        if 9 * 60 + 30 <= mins < 16 * 60:
            return "REGULAR"
        if 4 * 60 <= mins < 9 * 60 + 30:
            return "PRE_MARKET"
        if 16 * 60 <= mins < 20 * 60:
            return "POST_MARKET"
        return "OVERNIGHT"


def _fetch_yahoo_chart_closes(symbol: str, range_str: str = "1mo", timeout: float = 5.0) -> List[Tuple[str, float]]:
    """Fetch daily closes from Yahoo only when the registered policy allows a request."""
    decision = _access_decision(_YAHOO_PROVIDER)
    if not decision.allowed:
        raise SourceAccessDenied(decision)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    resp = requests.get(
        url,
        params={"interval": "1d", "range": range_str},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo v8 HTTP {resp.status_code} for {symbol}")
    data = resp.json()
    results = (data.get("chart") or {}).get("result") or []
    if not results:
        return []
    res = results[0]
    timestamps = res.get("timestamp") or []
    quote_block = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote_block.get("close") or []
    by_date: Dict[str, float] = {}
    for ts, c in zip(timestamps, closes):
        cf = _safe_float(c)
        if ts is None or cf is None or cf <= 0:
            continue
        d_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        by_date[d_str] = cf
    # Append real-time regularMarketPrice for today if newer than last bar
    meta = res.get("meta") or {}
    rmp = _safe_float(meta.get("regularMarketPrice"))
    rmt = meta.get("regularMarketTime")
    if rmp is not None and rmp > 0 and rmt is not None:
        try:
            d_live = datetime.fromtimestamp(int(rmt), tz=timezone.utc).strftime("%Y-%m-%d")
            by_date[d_live] = rmp
        except Exception:
            pass
    return sorted(by_date.items(), key=lambda x: x[0])


def _fetch_cboe_vix_fallback(timeout: float = 5.0) -> List[Tuple[str, float]]:
    """Fallback for ^VIX via CBOE official public CDN (_VIX)."""
    decision = _access_decision(_CBOE_PROVIDER)
    if not decision.allowed:
        raise SourceAccessDenied(decision)
    from data_gateway.openbb_providers import fetch_cboe_bars

    res = fetch_cboe_bars({"canonical": "^VIX", "yahoo": "^VIX", "market": "us_equity"}, timeout=timeout)
    out: List[Tuple[str, float]] = []
    for b in res.bars[-25:]:
        c = _safe_float(b.get("close"))
        d = str(b.get("date") or "")[:10]
        if d and c is not None and c > 0:
            out.append((d, c))
    return out


def _fetch_series_batch(symbols: Sequence[str], range_str: str = "1mo", timeout: float = 5.0) -> Dict[str, List[Tuple[str, float]]]:
    """Fetch multiple daily close series concurrently with graceful per-symbol fallback."""
    if _SERIES_FETCHER_OVERRIDE is not None:
        return _SERIES_FETCHER_OVERRIDE(symbols)

    out: Dict[str, List[Tuple[str, float]]] = {}
    yahoo_allowed = _access_decision(_YAHOO_PROVIDER).allowed
    cboe_allowed = _access_decision(_CBOE_PROVIDER).allowed

    def _one(sym: str) -> Tuple[str, List[Tuple[str, float]]]:
        if yahoo_allowed:
            try:
                pts = _fetch_yahoo_chart_closes(sym, range_str=range_str, timeout=timeout)
                if pts:
                    return sym, pts
            except Exception as exc:
                logger.debug("Yahoo v8 series fetch failed for %s: %s", sym, exc)

        # Symbol-specific policy-gated fallbacks
        if sym == "^VIX" and cboe_allowed:
            try:
                pts = _fetch_cboe_vix_fallback(timeout=timeout)
                if pts:
                    return sym, pts
            except Exception as exc:
                logger.debug("CBOE _VIX fallback failed: %s", exc)
        elif sym == "DX-Y.NYB" and yahoo_allowed:
            try:
                pts = _fetch_yahoo_chart_closes("UUP", range_str=range_str, timeout=timeout)
                if pts:
                    return sym, pts
            except Exception as exc:
                logger.debug("UUP fallback for DXY failed: %s", exc)
        return sym, []

    max_workers = min(6, max(1, len(symbols)))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_one, s) for s in symbols]
        for fut in as_completed(futs):
            try:
                s, pts = fut.result(timeout=timeout + 2.0)
                out[s] = pts
            except Exception:
                pass
    return out


def _clean_series(points: Optional[Sequence[Tuple[str, float]]], as_of_date: Optional[str] = None) -> List[Tuple[str, float]]:
    if not points:
        return []
    by_date: Dict[str, float] = {}
    for raw_d, raw_v in points:
        d = str(raw_d or "")[:10]
        v = _safe_float(raw_v)
        if not d or v is None or v <= 0:
            continue
        if as_of_date and d > as_of_date:
            continue
        by_date[d] = v
    return sorted(by_date.items(), key=lambda x: x[0])


def _causal_ratio_series(
    num_pts: List[Tuple[str, float]],
    den_pts: List[Tuple[str, float]],
) -> List[Tuple[str, float]]:
    """Compute num/den using strictly causal forward-fill alignment (never backfills)."""
    if not num_pts or not den_pts:
        return []
    num_map = dict(num_pts)
    den_map = dict(den_pts)
    all_dates = sorted(set(num_map.keys()) | set(den_map.keys()))
    last_num: Optional[float] = None
    last_den: Optional[float] = None
    out: List[Tuple[str, float]] = []
    for d in all_dates:
        if d in num_map:
            last_num = num_map[d]
        if d in den_map:
            last_den = den_map[d]
        if last_num is not None and last_den is not None and last_den > 0:
            out.append((d, last_num / last_den))
    return out


def _spot_prev_and_pct(pts: List[Tuple[str, float]]) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    if not pts:
        return None, None, None
    cur = pts[-1][1]
    prev = pts[-2][1] if len(pts) >= 2 else None
    pct = round(((cur - prev) / prev) * 100.0, 2) if (prev is not None and prev > 0) else None
    return cur, prev, pct


def _spot_1d_5d(pts: List[Tuple[str, float]], digits: int = 2) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    if not pts:
        return None, None, None
    cur = pts[-1][1]
    prev1 = pts[-2][1] if len(pts) >= 2 else None
    pct1 = round(((cur - prev1) / prev1) * 100.0, 2) if (prev1 and prev1 > 0) else None
    ref5 = pts[-6][1] if len(pts) >= 6 else (pts[0][1] if len(pts) >= 2 else None)
    pct5 = round(((cur - ref5) / ref5) * 100.0, 2) if (ref5 and ref5 > 0) else None
    return round(cur, digits), pct1, pct5


# ---------------------------------------------------------------------------
# 1. VIX Term Structure State Machine
# ---------------------------------------------------------------------------


def compute_vix_regime_from_series(
    vix_series: Optional[Sequence[Tuple[str, float]]] = None,
    vix3m_series: Optional[Sequence[Tuple[str, float]]] = None,
    vxn_series: Optional[Sequence[Tuple[str, float]]] = None,
    vvix_series: Optional[Sequence[Tuple[str, float]]] = None,
    *,
    session_code: Optional[str] = None,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute causal 4-state VIX term-structure regime snapshot."""
    now_iso = datetime.now(timezone.utc).isoformat()
    sess = (session_code or _us_market_session_code()).strip().upper()

    vix_pts = _clean_series(vix_series, as_of_date=as_of_date)
    vix3m_pts = _clean_series(vix3m_series, as_of_date=as_of_date)
    vxn_pts = _clean_series(vxn_series, as_of_date=as_of_date)
    vvix_pts = _clean_series(vvix_series, as_of_date=as_of_date)

    available_symbols = [
        s
        for s, pts in (("^VIX", vix_pts), ("^VIX3M", vix3m_pts), ("^VXN", vxn_pts), ("^VVIX", vvix_pts))
        if pts
    ]

    if not vix_pts:
        return {
            "available": False,
            "degraded": True,
            "state": "UNAVAILABLE",
            "tone": "neutral",
            "badge_zh": "VIX 体制暂缺",
            "summary_zh": "波动率期限数据源暂不可用，已诚实降级并继续按现有风控指标运行。",
            "session_code": sess,
            "hard_brake": False,
            "bottom_window_active": False,
            "bottom_premarket_preview": False,
            "vix_spot": None,
            "vix_pct": None,
            "vix3m_spot": None,
            "vix_term_ratio": None,
            "term_structure_state": "UNKNOWN",
            "term_structure_zh": "远期暂缺",
            "vix_10d_peak": None,
            "vix_drawdown_from_peak_pct": None,
            "vxn_spot": None,
            "vxn_vix_spread": None,
            "tech_deleverage": False,
            "tech_fear_zh": "科技波动暂缺",
            "vvix_spot": None,
            "available_symbols": available_symbols,
            "as_of": None,
            "updated_at": now_iso,
        }

    vix_spot, vix_prev, vix_pct = _spot_prev_and_pct(vix_pts)
    vix3m_spot, _, _ = _spot_prev_and_pct(vix3m_pts)
    vxn_spot, _, _ = _spot_prev_and_pct(vxn_pts)
    vvix_spot, _, _ = _spot_prev_and_pct(vvix_pts)
    assert vix_spot is not None

    vix_is_down_today = bool(vix_prev is not None and vix_spot < vix_prev)

    # 10-trading-day causal rolling peak & drawdown
    vix_10d = [v for _, v in vix_pts[-10:]]
    vix_10d_peak = max(vix_10d)
    vix_dd_pct = round(((vix_10d_peak - vix_spot) / vix_10d_peak) * 100.0, 2) if vix_10d_peak > 0 else 0.0

    # Causal term ratio series (VIX / VIX3M)
    ratio_pts = _causal_ratio_series(vix_pts, vix3m_pts)
    vix_term_ratio: Optional[float] = None
    vix_term_10d_peak: Optional[float] = None
    if ratio_pts:
        vix_term_ratio = round(ratio_pts[-1][1], 3)
        vix_term_10d_peak = round(max(v for _, v in ratio_pts[-10:]), 3)

    # VVIX 10d drawdown (optional supporting confirmation)
    vvix_dd_pct: Optional[float] = None
    if vvix_pts and vvix_spot is not None:
        vvix_peak = max(v for _, v in vvix_pts[-10:])
        if vvix_peak > 0:
            vvix_dd_pct = round(((vvix_peak - vvix_spot) / vvix_peak) * 100.0, 2)

    # Nasdaq-100 fear premium (VXN - VIX)
    vxn_vix_spread: Optional[float] = None
    tech_deleverage = False
    if vxn_spot is not None:
        vxn_vix_spread = round(vxn_spot - vix_spot, 2)
        vxn_peak = max(v for _, v in vxn_pts[-10:])
        vxn_dd = round(((vxn_peak - vxn_spot) / vxn_peak) * 100.0, 2) if vxn_peak > 0 else 0.0
        if vxn_spot >= 32.0 and vxn_vix_spread >= 5.5:
            tech_deleverage = True
            tech_fear_zh = "科技/半导体极端去杠杆"
        elif vxn_peak >= 32.0 and vxn_dd >= 8.0:
            tech_fear_zh = "科技恐慌回落"
        elif vxn_spot >= 26.0:
            tech_fear_zh = "科技避险升温"
        else:
            tech_fear_zh = "科技波动平稳"
    else:
        tech_fear_zh = "科技波动暂缺"

    if vix_term_ratio is None:
        term_structure_state = "UNKNOWN"
        term_structure_zh = "远期暂缺"
    elif vix_term_ratio >= 1.00:
        term_structure_state = "BACKWARDATION"
        term_structure_zh = "期限倒挂 · 机构抢买近端保护"
    elif vix_term_ratio >= 0.92:
        term_structure_state = "ELEVATED"
        term_structure_zh = "期限收窄 · 避险升温"
    else:
        term_structure_state = "CONTANGO"
        term_structure_zh = "正常升水 · 结构平稳"

    # State A: Hard Brake (backwardation or extreme VIX spot)
    hard_brake = bool((vix_term_ratio is not None and vix_term_ratio >= 1.00) or vix_spot >= 30.0)

    # State B: Panic Washout Right-Side Window (strictly anti-rebound gated)
    had_extreme_panic_10d = bool(
        vix_10d_peak >= 26.0 or (vix_term_10d_peak is not None and vix_term_10d_peak >= 1.00)
    )
    ratio_cooled = bool(
        vix_term_ratio is not None
        and vix_term_10d_peak is not None
        and vix_term_ratio < 0.97
        and (vix_term_ratio < vix_term_10d_peak or (vix_term_10d_peak - vix_term_ratio) >= 0.06)
    )
    vol_cooled = bool(vix_dd_pct >= 5.0 or (vvix_dd_pct is not None and vvix_dd_pct >= 5.0 and vix_is_down_today))
    no_rebound_spike = bool(vix_pct is None or vix_pct <= 3.0)

    raw_bottom = bool((not hard_brake) and had_extreme_panic_10d and ratio_cooled and vol_cooled and no_rebound_spike)
    bottom_window_active = bool(raw_bottom and sess == "REGULAR")
    bottom_premarket_preview = bool(raw_bottom and sess != "REGULAR")

    if hard_brake:
        state = "BACKWARDATION_BRAKE"
        tone = "negative"
        ratio_txt = f" ({vix_term_ratio:.2f})" if vix_term_ratio is not None else ""
        badge_zh = f"倒挂硬刹车{ratio_txt}" if (vix_term_ratio is not None and vix_term_ratio >= 1.00) else f"极端恐慌硬刹车 ({vix_spot:.1f})"
        summary_zh = "VIX 期限倒挂或恐慌越线（≥30），系统硬风控锁定：禁止自动左侧抄底，需待比值回落至 0.97 下方且恐慌见顶回撤 ≥5%。"
    elif bottom_window_active or bottom_premarket_preview:
        state = "WASHOUT_BOTTOM_WINDOW"
        tone = "positive"
        badge_zh = "恐慌出清观察窗" if bottom_window_active else "恐慌出清（盘前预热）"
        summary_zh = (
            f"近 10 日恐慌峰值 {vix_10d_peak:.1f} 已回撤 {vix_dd_pct:.1f}% 且期限比回落至 {vix_term_ratio:.2f}（<0.97），"
            + ("右侧企稳观察窗已开启。" if bottom_window_active else "待美东常规盘开盘后确认生效。")
        )
    elif (vix_term_ratio is not None and vix_term_ratio >= 0.92) or vix_spot >= 20.0:
        state = "ELEVATED_CAUTION"
        tone = "caution"
        badge_zh = f"避险升温 ({vix_term_ratio:.2f})" if vix_term_ratio is not None else f"避险升温 ({vix_spot:.1f})"
        summary_zh = "波动率抬升或期限结构收窄，建议控制单笔仓位并严守结构止损。"
    else:
        state = "CALM_CONTANGO"
        tone = "neutral"
        badge_zh = f"升水平稳 ({vix_term_ratio:.2f})" if vix_term_ratio is not None else f"平稳 ({vix_spot:.1f})"
        summary_zh = "VIX 期限结构保持正常升水，系统性恐慌水平温和。"

    return {
        "available": True,
        "degraded": False,
        "state": state,
        "tone": tone,
        "badge_zh": badge_zh,
        "summary_zh": summary_zh,
        "session_code": sess,
        "hard_brake": hard_brake,
        "bottom_window_active": bottom_window_active,
        "bottom_premarket_preview": bottom_premarket_preview,
        "vix_spot": round(vix_spot, 2),
        "vix_pct": vix_pct,
        "vix3m_spot": round(vix3m_spot, 2) if vix3m_spot is not None else None,
        "vix_term_ratio": vix_term_ratio,
        "vix_term_10d_peak": vix_term_10d_peak,
        "term_structure_state": term_structure_state,
        "term_structure_zh": term_structure_zh,
        "vix_10d_peak": round(vix_10d_peak, 2),
        "vix_drawdown_from_peak_pct": vix_dd_pct,
        "vxn_spot": round(vxn_spot, 2) if vxn_spot is not None else None,
        "vxn_vix_spread": vxn_vix_spread,
        "tech_deleverage": tech_deleverage,
        "tech_fear_zh": tech_fear_zh,
        "vvix_spot": round(vvix_spot, 2) if vvix_spot is not None else None,
        "available_symbols": available_symbols,
        "as_of": vix_pts[-1][0],
        "updated_at": now_iso,
    }


def get_vix_regime_snapshot(force_refresh: bool = False, session_code: Optional[str] = None) -> Dict[str, Any]:
    """Fetch & compute VIX term-structure regime with 180s TTL caching."""
    context = _series_access_context()
    providers = (_YAHOO_PROVIDER, _CBOE_PROVIDER)
    if not context[_YAHOO_PROVIDER].allowed and not context[_CBOE_PROVIDER].allowed:
        snap = compute_vix_regime_from_series(session_code=session_code)
        snap["cache_hit"] = False
        snap["reason_zh"] = "VIX 期限结构来源未获生产或公共授权，本次不读取上游，也不返回旧缓存。"
        return _attach_authorization(snap, context, providers)

    cache_key = f"vix_regime:{session_code or 'auto'}:{context['signature']}"
    if not force_refresh:
        cached = _cache_get(cache_key)
        if cached is not None:
            cached["cache_hit"] = True
            return cached

    raw = _fetch_series_batch(VIX_SERIES_SYMBOLS, range_str="1mo", timeout=5.0)
    snap = compute_vix_regime_from_series(
        vix_series=raw.get("^VIX"),
        vix3m_series=raw.get("^VIX3M"),
        vxn_series=raw.get("^VXN"),
        vvix_series=raw.get("^VVIX"),
        session_code=session_code,
    )
    snap["cache_hit"] = False
    snap = _attach_authorization(snap, context, providers)
    _cache_set(
        cache_key,
        snap,
        ttl=DEFAULT_CACHE_TTL_SECONDS if snap.get("available") else NEGATIVE_CACHE_TTL_SECONDS,
    )
    return snap


# ---------------------------------------------------------------------------
# 2. Cross-Market Liquidity 3-Factor Stress Monitor
# ---------------------------------------------------------------------------


def compute_cross_market_liquidity_from_series(
    hyg_series: Optional[Sequence[Tuple[str, float]]] = None,
    ief_series: Optional[Sequence[Tuple[str, float]]] = None,
    dxy_series: Optional[Sequence[Tuple[str, float]]] = None,
    usdjpy_series: Optional[Sequence[Tuple[str, float]]] = None,
    *,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute causal cross-market liquidity stress across Credit (HYG/IEF), USD (DXY), and Carry (USD/JPY)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    hyg_pts = _clean_series(hyg_series, as_of_date=as_of_date)
    ief_pts = _clean_series(ief_series, as_of_date=as_of_date)
    dxy_pts = _clean_series(dxy_series, as_of_date=as_of_date)
    jpy_pts = _clean_series(usdjpy_series, as_of_date=as_of_date)

    ratio_pts = _causal_ratio_series(hyg_pts, ief_pts)
    hyg_ief_ratio, hyg_ief_1d, hyg_ief_5d = _spot_1d_5d(ratio_pts, digits=4)
    dxy_spot, dxy_1d, dxy_5d = _spot_1d_5d(dxy_pts, digits=2)
    jpy_spot, jpy_1d, jpy_5d = _spot_1d_5d(jpy_pts, digits=2)

    if hyg_ief_ratio is None and dxy_spot is None and jpy_spot is None:
        return {
            "available": False,
            "degraded": True,
            "stress_level": "degraded",
            "stress_count": 0,
            "stress_flags": [],
            "credit_stress": False,
            "dxy_tightening": False,
            "carry_unwind": False,
            "hyg_ief_ratio": None,
            "hyg_ief_1d_pct": None,
            "hyg_ief_5d_pct": None,
            "dxy_spot": None,
            "dxy_1d_pct": None,
            "dxy_5d_pct": None,
            "usdjpy_spot": None,
            "usdjpy_1d_pct": None,
            "usdjpy_5d_pct": None,
            "badge_zh": "跨市场流动性暂缺",
            "summary_zh": "跨市场流动性外部源暂不可用，已静默降级不阻塞主流程。",
            "updated_at": now_iso,
        }

    credit_stress = bool(hyg_ief_5d is not None and hyg_ief_5d <= -1.0)
    dxy_tightening = bool(dxy_5d is not None and dxy_5d >= 1.2)
    carry_unwind = bool(jpy_5d is not None and jpy_5d <= -1.5)

    stress_flags: List[str] = []
    if credit_stress:
        stress_flags.append("信用利差走阔 (HYG/IEF)")
    if dxy_tightening:
        stress_flags.append("美元急升收紧 (DXY)")
    if carry_unwind:
        stress_flags.append("日元套息逆转 (USD/JPY)")

    count = len(stress_flags)
    if count >= 2:
        stress_level = "danger"
        badge_zh = f"多因子流动性收紧 ({count}/3)"
        summary_zh = f"{' + '.join(stress_flags)} 共振收紧，建议半仓保护并开启人工复核。"
    elif count == 1:
        stress_level = "warn"
        badge_zh = "局部流动性收紧 (1/3)"
        summary_zh = f"监测到「{stress_flags[0]}」，自动交易触发半仓保护（REDUCE_HALF）。"
    else:
        stress_level = "calm"
        badge_zh = "流动性平稳"
        summary_zh = "高收益信用利差、美元指数与日元套息线温和运行，未见跨市场抽血共振。"

    return {
        "available": True,
        "degraded": False,
        "stress_level": stress_level,
        "stress_count": count,
        "stress_flags": stress_flags,
        "credit_stress": credit_stress,
        "dxy_tightening": dxy_tightening,
        "carry_unwind": carry_unwind,
        "hyg_ief_ratio": hyg_ief_ratio,
        "hyg_ief_1d_pct": hyg_ief_1d,
        "hyg_ief_5d_pct": hyg_ief_5d,
        "dxy_spot": dxy_spot,
        "dxy_1d_pct": dxy_1d,
        "dxy_5d_pct": dxy_5d,
        "usdjpy_spot": jpy_spot,
        "usdjpy_1d_pct": jpy_1d,
        "usdjpy_5d_pct": jpy_5d,
        "badge_zh": badge_zh,
        "summary_zh": summary_zh,
        "updated_at": now_iso,
    }


def get_cross_market_liquidity(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch & compute 3-factor cross-market liquidity stress with 180s TTL caching."""
    context = _series_access_context()
    providers = (_YAHOO_PROVIDER,)
    if not context[_YAHOO_PROVIDER].allowed:
        snap = compute_cross_market_liquidity_from_series()
        snap["cache_hit"] = False
        snap["reason_zh"] = "跨市场流动性来源未获生产或公共授权，本次不读取上游，也不返回旧缓存。"
        return _attach_authorization(snap, context, providers)

    cache_key = f"cross_market_liquidity:{context['signature']}"
    if not force_refresh:
        cached = _cache_get(cache_key)
        if cached is not None:
            cached["cache_hit"] = True
            return cached

    raw = _fetch_series_batch(LIQUIDITY_SYMBOLS, range_str="1mo", timeout=5.0)
    snap = compute_cross_market_liquidity_from_series(
        hyg_series=raw.get("HYG"),
        ief_series=raw.get("IEF"),
        dxy_series=raw.get("DX-Y.NYB"),
        usdjpy_series=raw.get("JPY=X"),
    )
    snap["cache_hit"] = False
    snap = _attach_authorization(snap, context, providers)
    _cache_set(
        cache_key,
        snap,
        ttl=DEFAULT_CACHE_TTL_SECONDS if snap.get("available") else NEGATIVE_CACHE_TTL_SECONDS,
    )
    return snap


# ---------------------------------------------------------------------------
# 3. Defensive-Flight Institutional Deleveraging Divergence
# ---------------------------------------------------------------------------


def compute_defensive_flight_from_changes(
    changes: Dict[str, Optional[float]],
    *,
    session_code: str = "REGULAR",
) -> Dict[str, Any]:
    """Evaluate defensive vs offensive divergence (spot in regular hours, futures proxy off-hours)."""
    sess = (session_code or "REGULAR").strip().upper()
    if sess != "REGULAR":
        nq = _safe_float(changes.get("NQ=F"))
        def_vals = [v for s in ("ZB=F", "GC=F") if (v := _safe_float(changes.get(s))) is not None]
        if nq is None or not def_vals:
            return {
                "available": False,
                "is_alert": False,
                "flight_score": None,
                "def_mean_pct": None,
                "off_mean_pct": None,
                "source_mode": "futures_proxy",
                "session_code": sess,
                "summary_zh": "非美股常规盘时段期货代理暂不可用，不以白天现货充数。",
            }
        def_mean = sum(def_vals) / len(def_vals)
        score = round(def_mean - nq, 2)
        is_alert = bool((score >= 2.2 and nq <= 0.0) or (score >= 1.8 and nq <= -1.0))
        return {
            "available": True,
            "is_alert": is_alert,
            "flight_score": score,
            "def_mean_pct": round(def_mean, 2),
            "off_mean_pct": round(nq, 2),
            "source_mode": "futures_proxy",
            "session_code": sess,
            "summary_zh": (
                f"夜盘期货代理（ZB/GC vs NQ）防御超额 {score:+.2f}%，警惕机构去杠杆踩踏。"
                if is_alert
                else f"夜盘期货代理防御因子平稳（{score:+.2f}%）。"
            ),
        }

    def_vals = [v for s in DEFENSIVE_SPOT_BASKET if (v := _safe_float(changes.get(s))) is not None]
    off_vals = [v for s in OFFENSIVE_SPOT_BASKET if (v := _safe_float(changes.get(s))) is not None]
    if not def_vals or not off_vals:
        return {
            "available": False,
            "is_alert": False,
            "flight_score": None,
            "def_mean_pct": None,
            "off_mean_pct": None,
            "source_mode": "spot_basket",
            "session_code": sess,
            "summary_zh": "防御/进攻篮子行情暂缺。",
        }
    def_mean = sum(def_vals) / len(def_vals)
    off_mean = sum(off_vals) / len(off_vals)
    score = round(def_mean - off_mean, 2)
    is_alert = bool((score >= 2.2 and off_mean <= 0.0) or (score >= 1.8 and off_mean <= -1.0))
    return {
        "available": True,
        "is_alert": is_alert,
        "flight_score": score,
        "def_mean_pct": round(def_mean, 2),
        "off_mean_pct": round(off_mean, 2),
        "source_mode": "spot_basket",
        "session_code": sess,
        "summary_zh": (
            f"防御篮子相对科技进攻超额 {score:+.2f}%（进攻均值 {off_mean:+.2f}%），警惕机构资金避险切换。"
            if is_alert
            else f"防御与科技进攻分化温和（{score:+.2f}%）。"
        ),
    }


def _fetch_pct_changes(symbols: Sequence[str], timeout: float = 4.0) -> Dict[str, Optional[float]]:
    if _QUOTE_CHG_FETCHER_OVERRIDE is not None:
        return _QUOTE_CHG_FETCHER_OVERRIDE(symbols)
    raw = _fetch_series_batch(symbols, range_str="5d", timeout=timeout)
    out: Dict[str, Optional[float]] = {}
    for sym in symbols:
        _, _, pct = _spot_prev_and_pct(raw.get(sym) or [])
        out[sym] = pct
    return out


def get_defensive_flight(force_refresh: bool = False, session_code: Optional[str] = None) -> Dict[str, Any]:
    sess = (session_code or _us_market_session_code()).strip().upper()
    context = _series_access_context()
    providers = (_YAHOO_PROVIDER,)
    if not context[_YAHOO_PROVIDER].allowed:
        res = compute_defensive_flight_from_changes({}, session_code=sess)
        res["reason_zh"] = "防御/进攻行情来源未获生产或公共授权，本次不读取上游，也不返回旧缓存。"
        return _attach_authorization(res, context, providers)

    cache_key = f"defensive_flight:{sess}:{context['signature']}"
    if not force_refresh:
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached

    basket = OVERNIGHT_FUTURES_BASKET if sess != "REGULAR" else (DEFENSIVE_SPOT_BASKET + OFFENSIVE_SPOT_BASKET)
    changes = _fetch_pct_changes(basket, timeout=4.0)
    res = compute_defensive_flight_from_changes(changes, session_code=sess)
    res = _attach_authorization(res, context, providers)
    _cache_set(
        cache_key,
        res,
        ttl=DEFAULT_CACHE_TTL_SECONDS if res.get("available") else NEGATIVE_CACHE_TTL_SECONDS,
    )
    return res


# ---------------------------------------------------------------------------
# 4. Single-Stock ATR-Adaptive Crash Halt & 3-Day Anti-Knife Cooldown
# ---------------------------------------------------------------------------


def _compute_atr_pct(bars: Sequence[Dict[str, Any]], period: int = 14) -> float:
    """Compute ATR% over the trailing `period` daily bars (fallback 3.0% if short)."""
    if len(bars) < 3:
        return 3.0
    trs: List[float] = []
    for i in range(1, len(bars)):
        hi = _safe_float(bars[i].get("high"))
        lo = _safe_float(bars[i].get("low"))
        pc = _safe_float(bars[i - 1].get("close"))
        if hi is None or lo is None or pc is None or pc <= 0:
            continue
        tr = max(hi - lo, abs(hi - pc), abs(lo - pc))
        trs.append(tr)
    last_close = _safe_float(bars[-1].get("close"))
    if not trs or last_close is None or last_close <= 0:
        return 3.0
    tail = trs[-period:]
    atr = sum(tail) / len(tail)
    return round(max(0.5, min(20.0, (atr / last_close) * 100.0)), 3)


def evaluate_crash_halt(
    symbol: str,
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    live_price: Optional[float] = None,
    live_change_pct: Optional[float] = None,
    intraday_high: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluate single-stock ATR-adaptive crash halt, intraday guillotine flush, and 3-day cooldown.

    Inverse hedge ETFs (SQQQ, SOXS, VIXY, ...) are explicitly exempted from long crash halts.
    """
    sym = (symbol or "").strip().upper()
    base = {
        "symbol": sym,
        "halt_active": False,
        "cooldown_active": False,
        "guillotine_flush": False,
        "exempt_inverse_etf": False,
        "atr_pct": None,
        "crash_threshold_pct": None,
        "latest_pct_change": None,
        "intraday_flush_pct": None,
        "reason": None,
    }
    if sym in INVERSE_HEDGE_SYMBOLS:
        base["exempt_inverse_etf"] = True
        return base

    clean_bars = [
        b
        for b in (bars or [])
        if _safe_float(b.get("close")) is not None and (_safe_float(b.get("close")) or 0.0) > 0
    ]
    if len(clean_bars) < 2:
        return base

    atr_pct = _compute_atr_pct(clean_bars, period=14)
    crash_thresh = round(-max(3.8, min(5.2, 2.0 * atr_pct)), 2)

    last_bar = clean_bars[-1]
    prev_bar = clean_bars[-2]
    last_close = float(last_bar["close"])
    prev_close = float(prev_bar["close"])
    active_price = _safe_float(live_price) or last_close

    if live_change_pct is not None and _safe_float(live_change_pct) is not None:
        pct_change = round(float(live_change_pct), 2)
    else:
        pct_change = round(((active_price - prev_close) / prev_close) * 100.0, 2) if prev_close > 0 else 0.0

    day_high = _safe_float(intraday_high) or _safe_float(last_bar.get("high")) or active_price
    intraday_flush_pct = round(((active_price - day_high) / day_high) * 100.0, 2) if day_high > 0 else 0.0

    is_base_crash = pct_change <= crash_thresh
    is_guillotine = intraday_flush_pct <= -6.0 and pct_change <= -1.0

    base["atr_pct"] = atr_pct
    base["crash_threshold_pct"] = crash_thresh
    base["latest_pct_change"] = pct_change
    base["intraday_flush_pct"] = intraday_flush_pct
    base["guillotine_flush"] = is_guillotine

    if is_base_crash or is_guillotine:
        base["halt_active"] = True
        if is_guillotine and not is_base_crash:
            base["reason"] = (
                f"{sym} 触发日内冲高跳水「断头铡刀」（自盘中高点回落 {intraday_flush_pct:+.2f}% 且当日 {pct_change:+.2f}%），"
                "硬规则禁止首日左侧接飞刀。"
            )
        else:
            base["reason"] = (
                f"{sym} 触发 ATR 自适应暴跌熔断（涨跌幅 {pct_change:+.2f}% ≤ 阈值 {crash_thresh:.2f}%，"
                f"14D ATR={atr_pct:.2f}%），严禁首日左侧挂单接飞刀。"
            )
        return base

    # 3-day anti-overnight-amnesia cooldown: scan up to 3 prior bars (excluding current latest bar)
    # Find the most recent crash bearish candle inside the previous 3 sessions.
    n = len(clean_bars)
    start_idx = max(1, n - 4)
    end_idx = n - 1  # exclusive of clean_bars[-1]
    recent_crash_idx: Optional[int] = None
    for i in range(end_idx - 1, start_idx - 1, -1):
        c_i = float(clean_bars[i]["close"])
        o_i = _safe_float(clean_bars[i].get("open")) or c_i
        pc_i = float(clean_bars[i - 1]["close"])
        if pc_i <= 0:
            continue
        ret_i = ((c_i - pc_i) / pc_i) * 100.0
        if ret_i <= crash_thresh and c_i < o_i:
            recent_crash_idx = i
            break

    if recent_crash_idx is not None:
        crash_bar = clean_bars[recent_crash_idx]
        crash_open = _safe_float(crash_bar.get("open")) or float(crash_bar["close"])
        crash_close = float(crash_bar["close"])
        body_mid = crash_close + 0.5 * max(0.0, crash_open - crash_close)

        # Unlock only if a subsequent bar printed a bullish candle reclaiming >= 50% of crash body
        recovered = False
        for j in range(recent_crash_idx + 1, n):
            b_j = clean_bars[j]
            c_j = float(b_j["close"])
            o_j = _safe_float(b_j.get("open")) or c_j
            if c_j > o_j and c_j >= body_mid:
                recovered = True
                break
        if not recovered:
            base["cooldown_active"] = True
            base["reason"] = (
                f"{sym} 处于 3 日暴跌防接飞刀冷却期（{crash_bar.get('date', '近期')} 出现大阴线暴跌，"
                f"尚未收复 50% 实体位 {body_mid:.2f}），禁止左侧抄底。"
            )

    return base


# ---------------------------------------------------------------------------
# 5. Deterministic LLM Hard Risk Lock & Post-Generation Safety Net
# ---------------------------------------------------------------------------


def evaluate_llm_risk_lock(
    vix_regime: Optional[Dict[str, Any]] = None,
    crash_halt: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Determine whether code-level hard risk lock is active for AI briefs/commentary."""
    reasons: List[str] = []
    vr = vix_regime if isinstance(vix_regime, dict) else {}
    ch = crash_halt if isinstance(crash_halt, dict) else {}

    if vr.get("hard_brake"):
        ratio = vr.get("vix_term_ratio")
        spot = vr.get("vix_spot")
        if ratio is not None and ratio >= 1.00:
            reasons.append(f"VIX 期限结构倒挂 (VIX/VIX3M={ratio:.2f} ≥ 1.00)")
        elif spot is not None and spot >= 30.0:
            reasons.append(f"VIX 极端恐慌 (VIX={spot:.1f} ≥ 30)")
        else:
            reasons.append("VIX 硬刹车激活")

    if ch.get("halt_active"):
        reasons.append(ch.get("reason") or f"{ch.get('symbol', '')} 触发单标 ATR 暴跌熔断")
    elif ch.get("cooldown_active"):
        reasons.append(ch.get("reason") or f"{ch.get('symbol', '')} 处于 3 日暴跌防接刀冷却期")

    return {
        "active": bool(reasons),
        "reasons": reasons,
        "override_applied": False,
    }


def apply_post_risk_safety_net(
    text: str,
    risk_lock_active: bool,
    reasons: Optional[Sequence[str]] = None,
) -> Tuple[str, bool]:
    """Post-check LLM output text: if risk_lock_active and un-negated aggressive buy words appear, append hard banner."""
    cleaned = str(text or "").strip()
    if not risk_lock_active or not cleaned:
        return cleaned, False
    if RISK_OVERRIDE_BANNER in cleaned:
        return cleaned, False

    triggered = False
    for pat in _AGGRESSIVE_BUY_PATTERNS:
        for m in re.finditer(re.escape(pat), cleaned):
            start = m.start()
            prefix = cleaned[max(0, start - 8) : start]
            if not any(neg in prefix for neg in _NEGATION_PREFIXES):
                triggered = True
                break
        if triggered:
            break

    if not triggered:
        return cleaned, False

    reason_suffix = f"（触发依据：{'；'.join(reasons)}）" if reasons else ""
    return f"{cleaned}\n\n{RISK_OVERRIDE_BANNER}{reason_suffix}", True


# ---------------------------------------------------------------------------
# 6. Unified Market Regime Bundle (for /api/market/regime)
# ---------------------------------------------------------------------------


def get_full_market_regime(force_refresh: bool = False) -> Dict[str, Any]:
    """Aggregate VIX regime, cross-market liquidity, defensive flight, and macro blackout."""
    from services.macro_calendar import get_macro_calendar_snapshot

    with ThreadPoolExecutor(max_workers=4) as pool:
        f_vix = pool.submit(get_vix_regime_snapshot, force_refresh)
        f_liq = pool.submit(get_cross_market_liquidity, force_refresh)
        f_def = pool.submit(get_defensive_flight, force_refresh)
        f_cal = pool.submit(get_macro_calendar_snapshot, force_refresh)

        vix_regime = f_vix.result()
        liquidity = f_liq.result()
        defensive_flight = f_def.result()
        macro_calendar = f_cal.result()

    risk_lock = evaluate_llm_risk_lock(vix_regime=vix_regime)
    return {
        "vix_regime": vix_regime,
        "cross_market_liquidity": liquidity,
        "defensive_flight": defensive_flight,
        "macro_calendar": macro_calendar,
        "risk_lock": risk_lock,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
