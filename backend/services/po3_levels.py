"""PO3（Power of Three / AMD）结构位检测：自动找支撑位与阻力位。

PO3 的来源与边界（研究后写进代码，避免"看起来像玄学"）：
- 一个交易日可被读成三段：accumulation（开盘附近做区间）、manipulation（向一侧假突破、
  扫掉区间外的止损流动性，即 Judas swing）、distribution（朝真正的流动性目标扩张）。
- 关键位置不是玄学数字，而是"止损与流动性堆在哪里"：区间上下沿、前一日高低、
  等高/等低（equal highs/lows）、已确认的摆动高低点。
- **PO3 是观察透镜，不是每日必然规律**；很多天开盘直接走，没有假突破。日线收盘后
  只能看到结果，无法确认盘中先后顺序。因此本模块只输出结构位与"扫过又收回"的事实，
  不判定"现在是 accumulation 还是 distribution"，也不给买卖建议。

实现约束：
- 只用已收盘日线（调用方先过滤未收盘 bar）；
- 摆动点必须右侧有 k 根确认，未确认的最近几根绝不入选（不重绘、不偷看未来）；
- 所有价位来自真实 K 线，样本不足返回 available=false，不拿常量凑数。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from quant_core.indicators import atr
from scoring.fusion import filter_closed_bars

logger = logging.getLogger(__name__)

PO3_DISCLAIMER_ZH = (
    "PO3（Power of Three / AMD）是一种观察结构的方法，不是每天都会出现的规律；"
    "这些价位来自已收盘 K 线的真实高低点，是参考位与流动性位置，不是预测，也不是买卖建议。"
)
PO3_LENS_ZH = (
    "PO3 把一天读成三段：开盘附近做区间（accumulation）、向一侧假突破扫流动性"
    "（manipulation / Judas swing）、再朝真正的流动性目标扩张（distribution）。"
    "日线只能看到收盘结果，无法确认盘中先后顺序，所以这里只给结构位与'扫过又收回'的事实。"
)

SWING_K = 2
RANGE_LOOKBACK = 20
MIN_BARS = 30
_MAX_LEVELS = 12
_CACHE_TTL_SECONDS = 300.0
_CACHE: Dict[Tuple[str, str, str], Tuple[float, Dict[str, Any]]] = {}
_LOCK = threading.Lock()


def _finite(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _digits_for_price(price: float) -> int:
    if price >= 1000:
        return 2
    if price >= 1:
        return 2
    return 4


def _clean_bars(bars: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for bar in bars or []:
        date = str((bar or {}).get("date") or "")[:10]
        o = _finite(bar.get("open"))
        h = _finite(bar.get("high"))
        l = _finite(bar.get("low"))
        c = _finite(bar.get("close"))
        if not date or date in seen or None in (o, h, l, c):
            continue
        if min(o, h, l, c) <= 0 or h < max(o, c) or l > min(o, c):
            continue
        seen.add(date)
        out.append({"date": date, "open": o, "high": h, "low": l, "close": c, "volume": _finite(bar.get("volume")) or 0.0})
    out.sort(key=lambda item: item["date"])
    return out


def _confirmed_pivots(bars: Sequence[Dict[str, Any]], k: int = SWING_K) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """已确认的摆动高点/低点：左侧 k 根严格更低/更高，右侧 k 根不高于/不低于。

    右侧确认意味着"最近 k 根"不可能成为摆动点——这不是缺陷，而是不重绘的代价。
    """
    highs: List[Dict[str, Any]] = []
    lows: List[Dict[str, Any]] = []
    n = len(bars)
    for i in range(k, n - k):
        window_left = bars[i - k : i]
        window_right = bars[i + 1 : i + k + 1]
        h = bars[i]["high"]
        l = bars[i]["low"]
        if h > max(bar["high"] for bar in window_left) and h >= max(bar["high"] for bar in window_right):
            highs.append({"index": i, "date": bars[i]["date"], "price": h, "confirmed_at": bars[i + k]["date"]})
        if l < min(bar["low"] for bar in window_left) and l <= min(bar["low"] for bar in window_right):
            lows.append({"index": i, "date": bars[i]["date"], "price": l, "confirmed_at": bars[i + k]["date"]})
    return highs, lows


def _group_equal(points: List[Dict[str, Any]], tolerance: float, *, side: str) -> List[Dict[str, Any]]:
    """把相互接近的摆动点合成流动性池（等高/等低）。"""
    groups: List[List[Dict[str, Any]]] = []
    for point in sorted(points, key=lambda item: item["price"]):
        placed = False
        for group in groups:
            reference = group[-1]["price"]
            if abs(point["price"] - reference) <= tolerance:
                group.append(point)
                placed = True
                break
        if not placed:
            groups.append([point])
    pools: List[Dict[str, Any]] = []
    for group in groups:
        representative = (
            max(group, key=lambda item: item["price"])
            if side == "high"
            else min(group, key=lambda item: item["price"])
        )
        pools.append(
            {
                "side": side,
                "price": representative["price"],
                "count": len(group),
                "first_date": group[0]["date"],
                "last_date": group[-1]["date"],
                "formed_index": max(item["index"] for item in group) + SWING_K,
                "points": group,
            }
        )
    return pools


def _touch_stats(
    bars: Sequence[Dict[str, Any]], level: float, tolerance: float, start_index: int
) -> Tuple[int, Optional[str]]:
    touches = 0
    last_touch: Optional[str] = None
    for bar in bars[max(0, start_index) :]:
        if bar["high"] >= level - tolerance and bar["low"] <= level + tolerance:
            touches += 1
            last_touch = bar["date"]
    return touches, last_touch


def _find_sweep(
    bars: Sequence[Dict[str, Any]],
    level: float,
    tolerance: float,
    *,
    side: str,
    start_index: int,
) -> Optional[Dict[str, Any]]:
    """扫过又收回：高点越过阻力后收回其下 / 低点跌破支撑后收回其上。"""
    latest: Optional[Dict[str, Any]] = None
    for bar in bars[max(0, start_index) :]:
        if side == "high":
            if bar["high"] > level + tolerance and bar["close"] < level:
                latest = {
                    "date": bar["date"],
                    "direction": "BEARISH",
                    "label_zh": "上破后收回：买侧流动性被扫",
                    "close": bar["close"],
                }
        else:
            if bar["low"] < level - tolerance and bar["close"] > level:
                latest = {
                    "date": bar["date"],
                    "direction": "BULLISH",
                    "label_zh": "下破后收回：卖侧流动性被扫",
                    "close": bar["close"],
                }
    return latest


def _strength(touches: int, last_touch_index: Optional[int], n: int, pool_count: int, swept: bool) -> int:
    """结构强度（0-100）：触碰次数、新鲜度、等高低重合度；被扫过则扣分。

    这是"这个位置有多少人盯过"的排序，不是胜率、不是概率。
    """
    score = 30
    score += min(30, touches * 6)
    if last_touch_index is not None:
        age = n - 1 - last_touch_index
        score += 20 if age <= 5 else 12 if age <= 20 else 4
    score += min(20, max(0, (pool_count - 1) * 10))
    if swept:
        score -= 15
    return int(max(0, min(100, score)))


def compute_po3_levels(
    symbol: str,
    bars: Sequence[Dict[str, Any]],
    *,
    market: Optional[str] = None,
    currency: Optional[str] = None,
    session: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cleaned = _clean_bars(bars)
    n = len(cleaned)
    if n < MIN_BARS:
        return {
            "symbol": symbol,
            "market": market,
            "currency": currency,
            "available": False,
            "reason": f"已收盘日线不足（{n} 根，至少需要 {MIN_BARS} 根），不生成价位。",
            "levels": [],
            "recent_sweeps": [],
            "disclaimer_zh": PO3_DISCLAIMER_ZH,
        }

    frame = pd.DataFrame(
        {
            "high": [bar["high"] for bar in cleaned],
            "low": [bar["low"] for bar in cleaned],
            "close": [bar["close"] for bar in cleaned],
        }
    )
    atr_series = atr(frame, 14)
    atr_last = _finite(atr_series.iloc[-1]) if len(atr_series) else None
    ref_close = cleaned[-1]["close"]
    digits = _digits_for_price(ref_close)
    tolerance = max((atr_last or 0.0) * 0.15, ref_close * 0.0008)

    swing_highs, swing_lows = _confirmed_pivots(cleaned)
    high_pools = [p for p in _group_equal(swing_highs, tolerance, side="high") if p["count"] >= 2]
    low_pools = [p for p in _group_equal(swing_lows, tolerance, side="low") if p["count"] >= 2]

    last = cleaned[-1]
    index_of_date = {bar["date"]: i for i, bar in enumerate(cleaned)}
    candidates: List[Dict[str, Any]] = []

    def add(
        *,
        kind: str,
        label: str,
        price: float,
        side: str,
        formed_index: int,
        pool_count: int = 1,
    ) -> None:
        touches, last_touch = _touch_stats(cleaned, price, tolerance, formed_index)
        sweep = _find_sweep(cleaned, price, tolerance, side=side, start_index=formed_index + 1) if side in ("high", "low") else None
        last_touch_index = index_of_date.get(last_touch) if last_touch else None
        candidates.append(
            {
                "kind": kind,
                "label_zh": label,
                "price": round(price, digits),
                "liquidity_side": "BUY_SIDE" if side == "high" else "SELL_SIDE" if side == "low" else "NONE",
                "role": "resistance" if price > ref_close else "support" if price < ref_close else "pivot",
                "touches": touches,
                "last_touch": last_touch,
                "formed_at": cleaned[formed_index]["date"] if 0 <= formed_index < n else None,
                "swept_at": (sweep or {}).get("date"),
                "sweep_direction": (sweep or {}).get("direction"),
                "strength": _strength(touches, last_touch_index, n, pool_count, bool(sweep)),
            }
        )

    # 1) 前一交易日高/低：有盘中数据时用真正的"前一时段"，否则退回最近已收盘日线
    prior_high = (session or {}).get("prior_session_high")
    prior_low = (session or {}).get("prior_session_low")
    prior_date = (session or {}).get("prior_session_date")
    if (session or {}).get("available") and prior_high and prior_low:
        prior_index = index_of_date.get(str(prior_date), max(0, n - 2))
        add(
            kind="PREV_DAY_HIGH",
            label="前一交易日高（买侧流动性）",
            price=float(prior_high),
            side="high",
            formed_index=prior_index,
        )
        add(
            kind="PREV_DAY_LOW",
            label="前一交易日低（卖侧流动性）",
            price=float(prior_low),
            side="low",
            formed_index=prior_index,
        )
    else:
        add(kind="PREV_DAY_HIGH", label="最近收盘日高（买侧流动性参考）", price=last["high"], side="high", formed_index=n - 1)
        add(kind="PREV_DAY_LOW", label="最近收盘日低（卖侧流动性参考）", price=last["low"], side="low", formed_index=n - 1)
    add(kind="PREV_DAY_CLOSE", label="最近收盘价", price=last["close"], side="none", formed_index=n - 1)

    # 2) 20 日区间上下沿：PO3 里"区间"的可量化代理
    if n >= RANGE_LOOKBACK:
        window = cleaned[-RANGE_LOOKBACK:]
        add(kind="RANGE_20D_HIGH", label="20日区间上沿", price=max(bar["high"] for bar in window), side="high", formed_index=n - RANGE_LOOKBACK)
        add(kind="RANGE_20D_LOW", label="20日区间下沿", price=min(bar["low"] for bar in window), side="low", formed_index=n - RANGE_LOOKBACK)

    # 3) 已确认摆动点
    for point in swing_highs[-4:]:
        add(kind="SWING_HIGH", label="已确认摆动高点", price=point["price"], side="high", formed_index=point["index"])
    for point in swing_lows[-4:]:
        add(kind="SWING_LOW", label="已确认摆动低点", price=point["price"], side="low", formed_index=point["index"])

    # 4) 等高/等低：止损堆积的流动性池
    for pool in high_pools[-3:]:
        add(
            kind="EQUAL_HIGHS",
            label=f"等高流动性池（{pool['count']} 次触及）",
            price=pool["price"],
            side="high",
            formed_index=pool["formed_index"],
            pool_count=pool["count"],
        )
    for pool in low_pools[-3:]:
        add(
            kind="EQUAL_LOWS",
            label=f"等低流动性池（{pool['count']} 次触及）",
            price=pool["price"],
            side="low",
            formed_index=pool["formed_index"],
            pool_count=pool["count"],
        )

    # 合并同一价格（例如前日高恰好也是摆动高点）：保留先出现的标签，合并触碰与池大小
    merged: Dict[float, Dict[str, Any]] = {}
    for item in candidates:
        key = round(item["price"], digits)
        existing = merged.get(key)
        if existing is None:
            merged[key] = item
            continue
        existing["touches"] = max(existing["touches"], item["touches"])
        if item["label_zh"] not in existing["label_zh"]:
            existing["label_zh"] = f"{existing['label_zh']} / {item['label_zh']}"
        if item.get("swept_at") and not existing.get("swept_at"):
            existing["swept_at"] = item["swept_at"]
            existing["sweep_direction"] = item["sweep_direction"]

    levels = sorted(merged.values(), key=lambda item: abs(item["price"] - ref_close))
    levels = levels[:_MAX_LEVELS]
    recent_sweeps = sorted(
        [level for level in merged.values() if level.get("swept_at")],
        key=lambda item: str(item["swept_at"]),
        reverse=True,
    )[:5]

    range_low = min(bar["low"] for bar in cleaned[-RANGE_LOOKBACK:])
    range_high = max(bar["high"] for bar in cleaned[-RANGE_LOOKBACK:])
    context = (
        f"参考收盘 {ref_close:.{digits}f}；20日区间 {range_low:.{digits}f}–{range_high:.{digits}f}。"
        f"上方买侧流动性参考在最近收盘日高 {last['high']:.{digits}f} 与等高位置，"
        f"下方卖侧流动性参考在最近收盘日低 {last['low']:.{digits}f} 与等低位置。"
        "多头 PO3 需要先向下扫掉卖侧流动性、再收回区间上部；空头相反。"
        "日线只能看到收盘结果，无法确认盘中顺序，因此这里不判定阶段。"
    )

    return {
        "symbol": symbol,
        "market": market,
        "currency": currency,
        "available": True,
        "as_of": last["date"],
        "bars_used": n,
        "reference_close": round(ref_close, digits),
        "atr_14": round(atr_last, digits) if atr_last is not None else None,
        "tolerance": round(tolerance, digits),
        "range_20d": {"low": round(range_low, digits), "high": round(range_high, digits)},
        "levels": levels,
        "recent_sweeps": recent_sweeps,
        "context_zh": context,
        "lens_zh": PO3_LENS_ZH,
        "disclaimer_zh": PO3_DISCLAIMER_ZH,
    }


def clear_po3_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def get_po3_levels(
    symbol: str,
    *,
    period: str = "1y",
    interval: str = "1d",
    force_refresh: bool = False,
) -> Dict[str, Any]:
    if interval not in ("1d", "1wk"):
        raise ValueError("PO3 结构位仅支持日线/周线（interval=1d 或 1wk）。")
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = ident["currency"]
    bars, provenance = gateway.get_bars_with_provenance(canonical, period=period, interval=interval)
    closed, dropped = filter_closed_bars(bars, market)
    last_date = closed[-1]["date"] if closed else "none"
    cache_key = (canonical, interval, last_date)
    now = time.monotonic()
    if not force_refresh:
        with _LOCK:
            cached = _CACHE.get(cache_key)
            if cached and now - cached[0] < _CACHE_TTL_SECONDS:
                return dict(cached[1])
    # 盘中时段结构（前一时段高低、开盘首小时、午夜开盘、亚洲区间）——只在拿得到 1h 数据时给。
    digits = _digits_for_price(closed[-1]["close"]) if closed else 2
    session: Dict[str, Any] = {"available": False, "reason": "未获取到 1 小时 K 线"}
    try:
        hour_bars, _ = gateway.get_bars_with_provenance(canonical, period="1mo", interval="1h")
        session = compute_po3_session(canonical, hour_bars, market=market, digits=digits)
    except Exception as exc:  # 1h 数据不可用不影响日线结构位
        session = {"available": False, "reason": f"1 小时数据不可用：{type(exc).__name__}", "levels": [], "sweeps": []}

    payload = compute_po3_levels(canonical, closed, market=market, currency=currency, session=session)
    payload["session"] = session
    if session.get("available") and session.get("levels"):
        merged = {round(float(level["price"]), digits): level for level in payload.get("levels") or []}
        for level in session["levels"]:
            merged.setdefault(round(float(level["price"]), digits), level)
        ref = float(payload.get("reference_close") or 0.0)
        payload["levels"] = sorted(merged.values(), key=lambda item: abs(float(item["price"]) - ref))[:_MAX_LEVELS]

    payload["provenance"] = {
        "source": (provenance or {}).get("source"),
        "is_stale": (provenance or {}).get("is_stale"),
        "unclosed_bars_dropped": dropped,
        "interval": interval,
    }
    with _LOCK:
        if len(_CACHE) > 128:
            _CACHE.clear()
        _CACHE[cache_key] = (now, dict(payload))
    return payload


# ---------------------------------------------------------------------------
# 盘中时段结构：前一时段高低、开盘首小时、纽约午夜开盘、亚洲区间（PO3 的时段维度）
# ---------------------------------------------------------------------------

from zoneinfo import ZoneInfo as _ZoneInfo

_ET = _ZoneInfo("America/New_York")


def _parse_hour_bars(bars: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for bar in bars or []:
        raw = str((bar or {}).get("date") or "").strip()
        if not raw or " " not in raw:
            continue
        if bar.get("synthetic_close"):
            continue
        try:
            stamp = datetime.strptime(raw[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        o = _finite(bar.get("open")); h = _finite(bar.get("high"))
        l = _finite(bar.get("low")); c = _finite(bar.get("close"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0:
            continue
        out.append({"stamp": stamp, "date": raw[:10], "hour": stamp.hour,
                    "open": o, "high": h, "low": l, "close": c})
    out.sort(key=lambda item: item["stamp"])
    return out


def _level_entry(kind: str, label: str, price: float, ref_close: float, digits: int, *, side: str, date: str) -> Dict[str, Any]:
    return {
        "kind": kind,
        "label_zh": label,
        "price": round(price, digits),
        "liquidity_side": "BUY_SIDE" if side == "high" else "SELL_SIDE" if side == "low" else "NONE",
        "role": "resistance" if price > ref_close else "support" if price < ref_close else "pivot",
        "touches": 0,
        "last_touch": date,
        "formed_at": date,
        "swept_at": None,
        "sweep_direction": None,
        "strength": 55,
        "source": "INTRADAY",
    }


def compute_po3_session(
    symbol: str,
    hour_bars: Sequence[Dict[str, Any]],
    *,
    market: Optional[str] = None,
    digits: int = 2,
) -> Dict[str, Any]:
    """从 1 小时 K 线提取 PO3 的时段结构。

    美股/港股/A 股：按本地交易日分组，取最近两个时段 → 前一时段高低、当段开盘首小时区间；
    加密（24/7）：按纽约时区分组 → 前一日高低、午夜开盘（00:00 ET）、亚洲区间（20:00–24:00 ET）。
    只输出事实与价位，不判定阶段。样本不足返回 available=False。
    """
    bars = _parse_hour_bars(hour_bars)
    if len(bars) < 4:
        return {"available": False, "reason": "1 小时 K 线不足，无法提取时段结构。", "levels": [], "sweeps": []}

    is_crypto = str(market or "").lower() == "crypto"
    sessions: Dict[str, List[Dict[str, Any]]] = {}
    if is_crypto:
        for bar in bars:
            et = bar["stamp"].replace(tzinfo=_ZoneInfo("UTC")).astimezone(_ET)
            bar["et_date"] = et.date().isoformat()
            bar["et_hour"] = et.hour
            sessions.setdefault(bar["et_date"], []).append(bar)
    else:
        for bar in bars:
            sessions.setdefault(bar["date"], []).append(bar)

    dates = sorted(sessions)
    if len(dates) < 2:
        return {"available": False, "reason": "不足两个交易日，无法比较前一时段。", "levels": [], "sweeps": []}

    current_date = dates[-1]
    prior_date = dates[-2]
    current = sessions[current_date]
    prior = sessions[prior_date]
    ref_close = current[-1]["close"]
    prior_high = max(bar["high"] for bar in prior)
    prior_low = min(bar["low"] for bar in prior)
    levels: List[Dict[str, Any]] = []
    sweeps: List[Dict[str, Any]] = []
    extra: Dict[str, Any] = {"session_date": current_date, "prior_session_date": prior_date,
                             "prior_session_high": round(prior_high, digits),
                             "prior_session_low": round(prior_low, digits)}

    if is_crypto:
        midnight = next((bar for bar in current if bar.get("et_hour") == 0), None)
        if midnight is not None:
            extra["midnight_open"] = round(midnight["open"], digits)
            levels.append(_level_entry("SESSION_MIDNIGHT_OPEN", "纽约午夜开盘", midnight["open"], ref_close, digits, side="none", date=current_date))
        asia_prev = [bar for bar in prior if bar.get("et_hour") in (20, 21, 22, 23)]
        if asia_prev:
            asia_high = max(bar["high"] for bar in asia_prev)
            asia_low = min(bar["low"] for bar in asia_prev)
            extra["asia_range"] = {"high": round(asia_high, digits), "low": round(asia_low, digits)}
            levels.append(_level_entry("SESSION_ASIA_HIGH", "亚洲区间高", asia_high, ref_close, digits, side="high", date=prior_date))
            levels.append(_level_entry("SESSION_ASIA_LOW", "亚洲区间低", asia_low, ref_close, digits, side="low", date=prior_date))
        hours_label = "纽约时段"
    else:
        first_hour = current[0]
        levels.append(_level_entry("SESSION_OPEN_HIGH", "开盘首小时高", first_hour["high"], ref_close, digits, side="high", date=current_date))
        levels.append(_level_entry("SESSION_OPEN_LOW", "开盘首小时低", first_hour["low"], ref_close, digits, side="low", date=current_date))
        extra["opening_range"] = {"high": round(first_hour["high"], digits), "low": round(first_hour["low"], digits)}
        hours_label = "本地时段"

    for bar in current:
        if bar["high"] > prior_high and bar["close"] < prior_high:
            sweeps.append({"date": bar["stamp"].isoformat(), "level_kind": "PRIOR_SESSION_HIGH",
                           "price": round(prior_high, digits), "direction": "BEARISH",
                           "close": round(bar["close"], digits)})
        if bar["low"] < prior_low and bar["close"] > prior_low:
            sweeps.append({"date": bar["stamp"].isoformat(), "level_kind": "PRIOR_SESSION_LOW",
                           "price": round(prior_low, digits), "direction": "BULLISH",
                           "close": round(bar["close"], digits)})

    extra["levels"] = levels
    extra["sweeps"] = sweeps[-6:]
    extra["available"] = True
    extra["note_zh"] = (
        f"按{hours_label}分组：前一时段高 {prior_high:.{digits}f} / 低 {prior_low:.{digits}f}；"
        "当前时段是否扫过这两个位置，以收盘是否收回为准。"
    )
    return extra

