"""Same-Slot Relative Volume (`RVOL`), Abnormal Move/Gap Radar & PIT Event Contract (`v4.6.0` · I04, I06).

Implements strict market-microstructure honesty:
1. Same-Slot Intraday `RVOL` (`A57`): When evaluating a partial trading session (e.g., 2 hours
   into the session), compares cumulative volume ONLY against the historical median cumulative
   volume at the SAME intraday time slot — NEVER dividing half-day volume by full-day history!
2. Robust Abnormal Move & Gap Detection (`A58`): Uses median + MAD (resistant to outliers)
   plus ATR-normalized move and overnight gap %, with low-liquidity and split/action flags.
3. Canonical Point-in-Time (`PIT`) Event Contract (`I04`, `A53–A54`): Every intelligence event
   records `event_time_utc`, `published_at_utc`, `ingested_at_utc`, and `available_at_utc`.
   Helper `filter_events_as_of()` guarantees zero lookahead leakage in research/backtests.
4. Observation-Only Isolation (`A59`): Anomaly radar events are strictly `research_state="OBSERVATION"`
   and `is_formal_signal=False` — they NEVER emit executable orders or bypass the 12-stage gate.
"""

from __future__ import annotations

import hashlib
import logging
import math
import statistics
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity

logger = logging.getLogger(__name__)

MAD_TO_SIGMA = 1.4826
DEFAULT_RADAR_UNIVERSE: Tuple[str, ...] = (
    "NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "META", "GOOGL", "AMD", "AVGO", "MU",
    "SMCI", "VRT", "CEG", "ANET", "0700.HK", "9988.HK", "600519.SH", "300308.SZ", "BTC-USDT", "ETH-USDT",
)


def _parse_iso_utc(raw: str) -> datetime:
    dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def make_pit_intelligence_event(
    *,
    symbol: str,
    event_type: str,
    title_zh: str,
    plain_summary_zh: str,
    event_time_utc: str,
    published_at_utc: Optional[str] = None,
    ingested_at_utc: Optional[str] = None,
    available_at_utc: Optional[str] = None,
    source_id: str = "yahoo_finance",
    source_tier: str = "S2",
    research_state: str = "OBSERVATION",
    severity: str = "INFO",
    evidence_items: Optional[List[Dict[str, Any]]] = None,
    technical_metrics: Optional[Dict[str, Any]] = None,
    caveats_zh: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Build a canonical Point-in-Time MarketIntelligenceEvent record (`I04`)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    pub_iso = published_at_utc or event_time_utc
    ing_iso = ingested_at_utc or now_iso
    # Point-in-time availability can NEVER precede event publication
    if available_at_utc:
        avail_dt = max(_parse_iso_utc(available_at_utc), _parse_iso_utc(pub_iso))
        avail_iso = avail_dt.isoformat()
    else:
        avail_iso = max(_parse_iso_utc(pub_iso), _parse_iso_utc(ing_iso)).isoformat()

    raw_key = f"{symbol.upper()}|{event_type}|{event_time_utc}|{source_id}"
    event_id = "mie_" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:14]

    return {
        "event_id": event_id,
        "symbol": symbol.upper(),
        "event_type": event_type,
        "research_state": research_state,
        "is_formal_signal": False,
        "severity": severity,
        "title_zh": title_zh,
        "plain_summary_zh": plain_summary_zh,
        "plain_disclaimer_zh": "这只是行情放量或异动的观察提醒，帮你第一时间留意，不是买入或卖出指令。",
        "event_time_utc": event_time_utc,
        "published_at_utc": pub_iso,
        "ingested_at_utc": ing_iso,
        "available_at_utc": avail_iso,
        "source_id": source_id,
        "source_tier": source_tier,
        "evidence_items": evidence_items or [],
        "technical_metrics": technical_metrics or {},
        "caveats_zh": caveats_zh or [],
    }


def filter_events_as_of(
    events: Sequence[Mapping[str, Any]],
    as_of_utc: str,
) -> List[Dict[str, Any]]:
    """Strictly filter Point-in-Time events where `available_at_utc <= as_of_utc` (`A54`)."""
    from data_gateway.as_of_contract import known_records_as_of

    return known_records_as_of(events, as_of_utc)


def compute_same_slot_rvol(
    current_cum_volume: float,
    historical_same_slot_volumes: Sequence[float],
    *,
    is_partial_session: bool = False,
    slot_label_zh: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute exact Same-Slot Relative Volume (`RVOL`) without half-day-vs-full-day distortion (`A57`).

    When `is_partial_session=True`, `historical_same_slot_volumes` MUST be historical cumulative
    volumes up to the exact same elapsed intraday slot (e.g., first 90 minutes).
    """
    valid_hist = [float(v) for v in historical_same_slot_volumes if v is not None and float(v) > 0]
    if len(valid_hist) < 5 or current_cum_volume is None or float(current_cum_volume) < 0:
        return {
            "rvol": None,
            "baseline_median_volume": None,
            "sample_sessions": len(valid_hist),
            "rvol_basis": "INSUFFICIENT_HISTORY",
            "plain_zh": "历史同口径成交量样本不足，暂不计算放量倍数。",
        }

    median_vol = float(statistics.median(valid_hist))
    if median_vol <= 0:
        return {
            "rvol": None,
            "baseline_median_volume": 0.0,
            "sample_sessions": len(valid_hist),
            "rvol_basis": "INSUFFICIENT_HISTORY",
            "plain_zh": "历史成交量中位数为 0，暂不计算放量倍数。",
        }

    rvol = round(float(current_cum_volume) / median_vol, 2)
    basis = "SAME_SLOT_INTRADAY" if is_partial_session else "FULL_SESSION_DAILY"
    slot_txt = slot_label_zh or ("盘中同时段" if is_partial_session else f"近 {len(valid_hist)} 个交易日全天")

    if rvol >= 2.0:
        level_zh = "明显放量"
    elif rvol >= 1.5:
        level_zh = "温和放量"
    elif rvol <= 0.55:
        level_zh = "明显缩量"
    else:
        level_zh = "成交量正常"

    return {
        "rvol": rvol,
        "baseline_median_volume": round(median_vol, 2),
        "sample_sessions": len(valid_hist),
        "rvol_basis": basis,
        "volume_level_zh": level_zh,
        "plain_zh": f"成交量是{slot_txt}平时水平的 {rvol:.2f} 倍（{level_zh}）。",
    }


def analyze_symbol_bars_for_anomaly(
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    *,
    intraday_same_slot_volumes: Optional[Sequence[float]] = None,
    current_intraday_cum_volume: Optional[float] = None,
    slot_label_zh: Optional[str] = None,
    lookback: int = 20,
    source_id: str = "yahoo_finance",
) -> Optional[Dict[str, Any]]:
    """Detect volume surges, robust abnormal moves (MAD z-score & ATR), and overnight gaps (`A57–A59`)."""
    clean: List[Dict[str, Any]] = []
    for b in bars:
        try:
            o = float(b["open"])
            h = float(b["high"])
            l = float(b["low"])
            c = float(b["close"])
            v = float(b.get("volume") or 0.0)
            if c > 0 and o > 0 and h >= l:
                clean.append(
                    {
                        "time": str(b.get("time") or b.get("date") or ""),
                        "open": o,
                        "high": h,
                        "low": l,
                        "close": c,
                        "volume": max(0.0, v),
                    }
                )
        except (TypeError, ValueError, KeyError):
            continue

    if len(clean) < 12:
        return None

    latest = clean[-1]
    prev = clean[-2]
    hist_window = clean[-(lookback + 1) : -1]

    # 1. Returns & robust MAD z-score
    daily_returns: List[float] = []
    for idx in range(1, len(clean) - 1):
        p0 = clean[idx - 1]["close"]
        p1 = clean[idx]["close"]
        if p0 > 0:
            daily_returns.append((p1 / p0 - 1.0) * 100.0)
    hist_rets = daily_returns[-lookback:]

    ret_1d_pct = round(((latest["close"] / prev["close"]) - 1.0) * 100.0, 2)
    gap_pct = round(((latest["open"] / prev["close"]) - 1.0) * 100.0, 2)

    med_ret = float(statistics.median(hist_rets)) if hist_rets else 0.0
    abs_devs = [abs(r - med_ret) for r in hist_rets]
    mad = float(statistics.median(abs_devs)) if abs_devs else 0.0
    robust_sigma = max(MAD_TO_SIGMA * mad, 0.25)
    robust_z = round((ret_1d_pct - med_ret) / robust_sigma, 2)

    # 2. ATR-14 normalized move
    trs: List[float] = []
    for idx in range(max(1, len(clean) - 15), len(clean) - 1):
        cur = clean[idx]
        p_close = clean[idx - 1]["close"]
        tr = max(
            cur["high"] - cur["low"],
            abs(cur["high"] - p_close),
            abs(cur["low"] - p_close),
        )
        trs.append(tr)
    atr14 = float(statistics.mean(trs)) if trs else 0.0
    atr_multiple = round(abs(latest["close"] - prev["close"]) / atr14, 2) if atr14 > 1e-9 else None

    # 3. Same-slot RVOL (intraday if supplied, otherwise daily full-session)
    if intraday_same_slot_volumes is not None and current_intraday_cum_volume is not None:
        rvol_info = compute_same_slot_rvol(
            current_intraday_cum_volume,
            intraday_same_slot_volumes,
            is_partial_session=True,
            slot_label_zh=slot_label_zh,
        )
    else:
        hist_vols = [x["volume"] for x in hist_window if x["volume"] > 0]
        rvol_info = compute_same_slot_rvol(
            latest["volume"],
            hist_vols,
            is_partial_session=False,
        )

    rvol_val = rvol_info.get("rvol")

    # 4. Caveats: low liquidity & potential unadjusted corporate-action jump
    dollar_vol = latest["close"] * latest["volume"]
    caveats: List[str] = []
    low_liquidity = dollar_vol > 0 and dollar_vol < 1_000_000
    if low_liquidity:
        caveats.append("成交额偏小（流动性较薄），容易出现虚高跳动，请谨慎看待。")
    split_like = abs(gap_pct) >= 35.0
    if split_like:
        caveats.append("开盘跳空幅度极大（超过 35%），请先核实是否存在拆股、合股或分红除权。")

    # 5. Classify anomaly tags
    tags: List[str] = []
    if rvol_val is not None and rvol_val >= 1.8:
        tags.append("放量")
    if abs(robust_z) >= 2.2 or (atr_multiple is not None and atr_multiple >= 2.0):
        tags.append("大幅上涨" if ret_1d_pct > 0 else "大幅下跌")
    if abs(gap_pct) >= 2.5:
        tags.append("向上跳空" if gap_pct > 0 else "向下跳空")

    # Compute a transparent activity/attention score (STRICTLY separate from investment value!)
    activity_score = 0.0
    if rvol_val is not None:
        activity_score += min(45.0, max(0.0, (rvol_val - 1.0) * 22.0))
    activity_score += min(35.0, abs(robust_z) * 10.0)
    activity_score += min(20.0, abs(gap_pct) * 3.0)
    activity_score = round(min(100.0, activity_score), 1)

    is_notable = bool(tags) or activity_score >= 35.0
    direction_zh = "上涨" if ret_1d_pct > 0 else "下跌" if ret_1d_pct < 0 else "平盘"

    # Build warm, plain-Chinese explanation
    parts: List[str] = [f"最新{direction_zh} {ret_1d_pct:+.2f}%"]
    if rvol_val is not None:
        parts.append(f"成交量是平时同口径的 {rvol_val:.1f} 倍")
    if abs(gap_pct) >= 2.0:
        parts.append(f"开盘{'高开' if gap_pct > 0 else '低开'} {gap_pct:+.2f}%")
    if atr_multiple is not None and atr_multiple >= 1.8:
        parts.append(f"波动幅度达到近期正常日波动的 {atr_multiple:.1f} 倍")

    plain_summary = "，".join(parts) + "。"
    if not tags:
        title_zh = f"{symbol.upper()} 走势平稳"
    else:
        title_zh = f"{symbol.upper()} 出现{' · '.join(tags)}异动"

    bar_time = latest["time"]
    if len(bar_time) == 10:
        event_time_utc = f"{bar_time}T21:00:00+00:00"
    elif "T" in bar_time:
        event_time_utc = _parse_iso_utc(bar_time).isoformat()
    else:
        event_time_utc = datetime.now(timezone.utc).isoformat()

    severity = "HIGH" if (activity_score >= 65.0 or (rvol_val or 0) >= 2.5 or abs(robust_z) >= 3.0) else ("MEDIUM" if is_notable else "INFO")

    ev = make_pit_intelligence_event(
        symbol=symbol,
        event_type="VOLUME_PRICE_ANOMALY",
        title_zh=title_zh,
        plain_summary_zh=plain_summary,
        event_time_utc=event_time_utc,
        published_at_utc=event_time_utc,
        source_id=source_id,
        source_tier="S2",
        research_state="OBSERVATION",
        severity=severity,
        evidence_items=[
            {"label_zh": "涨跌幅", "value": f"{ret_1d_pct:+.2f}%"},
            {"label_zh": "成交量倍率", "value": f"{rvol_val:.2f} 倍" if rvol_val is not None else "样本不足"},
            {"label_zh": "开盘跳空", "value": f"{gap_pct:+.2f}%"},
        ],
        technical_metrics={
            "close": round(latest["close"], 4),
            "prev_close": round(prev["close"], 4),
            "return_1d_pct": ret_1d_pct,
            "gap_pct": gap_pct,
            "rvol": rvol_val,
            "rvol_basis": rvol_info["rvol_basis"],
            "robust_z": robust_z,
            "atr_multiple": atr_multiple,
            "activity_score": activity_score,
            "low_liquidity": low_liquidity,
            "split_or_action_flag": split_like,
        },
        caveats_zh=caveats,
    )
    ev["tags_zh"] = tags
    ev["is_notable"] = is_notable
    ev["activity_score"] = activity_score
    ev["rvol_info"] = rvol_info
    ev["close"] = round(latest["close"], 4)
    ev["return_1d_pct"] = ret_1d_pct
    ev["gap_pct"] = gap_pct
    return ev


def scan_anomaly_radar(
    symbols: Optional[Sequence[str]] = None,
    *,
    only_notable: bool = False,
    limit: int = 20,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Scan a symbol universe for volume & price anomalies, strictly tagged as OBSERVATION."""
    pool_syms: List[str] = []
    seen = set()
    for raw in (symbols or DEFAULT_RADAR_UNIVERSE):
        try:
            canon = resolve_symbol_identity(str(raw))["canonical"]
        except Exception:
            continue
        if canon not in seen:
            seen.add(canon)
            pool_syms.append(canon)

    target_syms = pool_syms[:30]
    gateway_mocked = "get_historical_bars" in getattr(gateway, "__dict__", {})
    sig = hashlib.sha1(",".join(target_syms).encode("utf-8")).hexdigest()[:12]
    cache_key = f"anomaly_radar:{sig}:{int(only_notable)}:{int(limit)}"
    if not force_refresh and not gateway_mocked:
        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            return cached

    def _scan_one(sym: str) -> Optional[Dict[str, Any]]:
        try:
            bars = gateway.get_historical_bars(sym, period="3mo", interval="1d") or []
            return analyze_symbol_bars_for_anomaly(sym, bars)
        except Exception as exc:
            logger.debug("Anomaly scan failed for %s: %s", sym, type(exc).__name__)
            return None

    events: List[Dict[str, Any]] = []
    pool = ThreadPoolExecutor(max_workers=min(16, max(1, len(target_syms))))
    try:
        futures = {pool.submit(_scan_one, sym): sym for sym in target_syms}
        done, _not_done = futures_wait(futures.keys(), timeout=3.0)
        for fut in done:
            try:
                res = fut.result()
                if res is not None:
                    events.append(res)
            except Exception:
                continue
    finally:
        pool.shutdown(wait=False)

    if only_notable:
        filtered = [e for e in events if e.get("is_notable")]
    else:
        filtered = events

    filtered.sort(key=lambda e: (-float(e.get("activity_score") or 0.0), -abs(float(e.get("return_1d_pct") or 0.0))))
    top_items = filtered[: max(1, min(limit, 50))]
    notable_count = sum(1 for e in events if e.get("is_notable"))

    payload = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "scanned_count": len(target_syms),
        "evaluated_count": len(events),
        "notable_count": notable_count,
        "research_state": "OBSERVATION",
        "is_formal_signal": False,
        "plain_summary_zh": (
            f"本次扫描 {len(events)} 只标的，发现 {notable_count} 只出现明显放量、跳空或大幅波动。"
            if notable_count > 0
            else f"本次扫描 {len(events)} 只标的，整体成交量与波动较平稳，暂未出现极端放量异动。"
        ),
        "honesty_note_zh": (
            "放量与异动只代表“市场突然有很多人在关注或交易”，不代表一定会上涨或适合买入；"
            "此处全部归类为「观察提醒」，与正式量化买卖信号严格隔离。"
        ),
        "items": top_items,
    }
    if not gateway_mocked:
        gateway.cache.set(cache_key, payload, ttl_seconds=120)
    return payload
