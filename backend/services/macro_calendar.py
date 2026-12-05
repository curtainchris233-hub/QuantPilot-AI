"""US Heavyweight Macro Economic Calendar & 15-Minute Anti-Whipsaw Blackout Engine.

Focuses strictly on market-moving Tier-1 US macro releases:
- CPI / Core CPI
- PPI / Core PPI
- PCE / Core PCE
- Non-Farm Payrolls (NFP)
- FOMC Interest Rate Decision / Fed Policy Statement

Policy-gated ForexFactory fetch (strict 3s timeout, 15m authorization-aware TTL cache,
honest unavailable state when authorization, network or rate limits fail).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

from data_gateway.access_policy import SourceAccessDenied
from data_gateway.providers import HTTP_HEADERS
from data_gateway.source_guard import evaluate_provider_access, provider_authorization_summary

logger = logging.getLogger(__name__)

FOREX_FACTORY_WEEK_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
DEFAULT_CACHE_TTL_SECONDS = 900.0  # 15 minutes
DEFAULT_TIMEOUT_SECONDS = 3.0

# Blackout window around release time: [-5 min post-release, +15 min pre-release]
BLACKOUT_PRE_MINUTES = 15.0
BLACKOUT_POST_MINUTES = 5.0
WARNING_PRE_MINUTES = 60.0

_HEAVYWEIGHT_PATTERNS: Tuple[Tuple[str, str, re.Pattern[str]], ...] = (
    ("FOMC", "美联储 FOMC 利率决议", re.compile(r"\b(fomc|federal\s+funds\s+rate|fed\s+interest\s+rate)\b|美联储.*利率决议", re.I)),
    ("CORE_CPI", "美国核心 CPI", re.compile(r"\bcore\s+cpi\b|核心\s*cpi", re.I)),
    ("CPI", "美国 CPI 通胀", re.compile(r"\bcpi\b|消费者物价指数", re.I)),
    ("CORE_PCE", "美国核心 PCE", re.compile(r"\bcore\s+pce\b|核心\s*pce", re.I)),
    ("PCE", "美国 PCE 物价指数", re.compile(r"\bpce\s+price\b|\bpce\b", re.I)),
    ("NFP", "美国非农就业 (NFP)", re.compile(r"\b(non-?farm\s+employment|non-?farm\s+payrolls?|nfp)\b|非农就业", re.I)),
    ("CORE_PPI", "美国核心 PPI", re.compile(r"\bcore\s+ppi\b|核心\s*ppi", re.I)),
    ("PPI", "美国 PPI 生产者物价", re.compile(r"\bppi\b|生产者物价指数", re.I)),
)

_CAL_LOCK = threading.Lock()
_CAL_CACHE: Optional[Tuple[float, float, List[Dict[str, Any]], bool, str]] = None
_CAL_FETCHER_OVERRIDE: Optional[Callable[[], List[Dict[str, Any]]]] = None
NEGATIVE_CAL_TTL_SECONDS = 60.0
_MACRO_PROVIDER = "forexfactory"


def _macro_access_decision():
    return evaluate_provider_access(
        _MACRO_PROVIDER,
        market="MACRO",
        capability_kind="calendar",
    )


def _authorization_unavailable(decision, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    summary = provider_authorization_summary(_MACRO_PROVIDER)
    state = evaluate_macro_blackout([], now_utc=now_utc)
    state.update(
        {
            "available": False,
            "degraded": True,
            "cache_hit": False,
            "source": "unavailable",
            "policy_source_id": summary["policy_source_id"],
            "authorization_status": str(
                decision.data_authorization or summary["authorization_status"]
            ),
            "authorization_label_zh": summary["authorization_label_zh"],
            "authorization_note_zh": summary["authorization_note_zh"],
            "public_display_allowed": False,
            "reason_zh": "宏观日历来源未获授权，本次不读取上游，也不返回旧缓存。",
        }
    )
    return state


def set_macro_calendar_fetcher(fn: Optional[Callable[[], List[Dict[str, Any]]]]) -> None:
    """Test seam: inject deterministic offline raw macro calendar events."""
    global _CAL_FETCHER_OVERRIDE
    _CAL_FETCHER_OVERRIDE = fn


def clear_macro_calendar_cache() -> None:
    global _CAL_CACHE
    with _CAL_LOCK:
        _CAL_CACHE = None


def match_heavyweight_event(title: str) -> Optional[Tuple[str, str]]:
    """Return (event_code, title_zh) if title matches a Tier-1 US macro release, else None."""
    txt = str(title or "").strip()
    if not txt:
        return None
    for code, zh, pat in _HEAVYWEIGHT_PATTERNS:
        if pat.search(txt):
            return code, zh
    return None


def _parse_iso_to_utc(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def parse_forexfactory_events(raw_items: Any) -> List[Dict[str, Any]]:
    """Filter ForexFactory weekly JSON into standardized Tier-1 US macro releases."""
    if not isinstance(raw_items, list):
        return []
    events: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        country = str(item.get("country") or item.get("currency") or "").strip().upper()
        if country not in ("USD", "US", "UNITED STATES"):
            continue
        impact = str(item.get("impact") or "").strip().lower()
        if impact and impact not in ("high", "red", "3", "5"):
            continue
        title = str(item.get("title") or "").strip()
        matched = match_heavyweight_event(title)
        if not matched:
            continue
        dt_utc = _parse_iso_to_utc(item.get("date") or item.get("scheduled_at_utc"))
        if dt_utc is None:
            continue
        code, title_zh = matched
        dedupe_id = f"{code}:{dt_utc.strftime('%Y-%m-%dT%H:%M')}"
        if dedupe_id in seen:
            continue
        seen.add(dedupe_id)
        events.append(
            {
                "id": dedupe_id,
                "event_code": code,
                "title": title,
                "title_zh": title_zh,
                "country": "USD",
                "impact": "HIGH",
                "scheduled_at_utc": dt_utc.isoformat(),
                "forecast": str(item.get("forecast") or "").strip() or None,
                "previous": str(item.get("previous") or "").strip() or None,
                "actual": str(item.get("actual") or "").strip() or None,
                "source": str(item.get("source") or "forexfactory"),
            }
        )
    events.sort(key=lambda x: x["scheduled_at_utc"])
    return events


def _fetch_forexfactory_raw(timeout: float = DEFAULT_TIMEOUT_SECONDS) -> List[Dict[str, Any]]:
    decision = _macro_access_decision()
    if not decision.allowed:
        raise SourceAccessDenied(decision)
    resp = requests.get(FOREX_FACTORY_WEEK_URL, headers=HTTP_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"ForexFactory HTTP {resp.status_code}")
    return parse_forexfactory_events(resp.json())


def evaluate_macro_blackout(
    events: Sequence[Dict[str, Any]],
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate 15-minute anti-whipsaw blackout & 60-minute countdown over standardized events."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    enriched: List[Dict[str, Any]] = []
    blackout_events: List[Dict[str, Any]] = []
    upcoming_events: List[Dict[str, Any]] = []
    next_event: Optional[Dict[str, Any]] = None

    for ev in events:
        dt = _parse_iso_to_utc(ev.get("scheduled_at_utc"))
        if dt is None:
            continue
        mins = round((dt - now).total_seconds() / 60.0, 1)
        in_blackout = (-BLACKOUT_POST_MINUTES) <= mins <= BLACKOUT_PRE_MINUTES
        in_warning = BLACKOUT_PRE_MINUTES < mins <= WARNING_PRE_MINUTES
        row = {
            **ev,
            "minutes_to_release": mins,
            "in_blackout": in_blackout,
            "in_warning": in_warning,
            "released": mins < 0,
        }
        enriched.append(row)
        if in_blackout:
            blackout_events.append(row)
        elif in_warning:
            upcoming_events.append(row)
        if mins >= -BLACKOUT_POST_MINUTES and next_event is None:
            next_event = row

    blackout_active = bool(blackout_events)
    upcoming_warning = bool(upcoming_events) and not blackout_active

    if blackout_active:
        first = blackout_events[0]
        m = first["minutes_to_release"]
        timing = f"距公布 {m:.0f} 分钟" if m >= 0 else f"公布后 {abs(m):.0f} 分钟高波动期"
        banner_zh = f"宏观重磅防插针黑窗：{first['title_zh']}（{timing}），硬规则暂停自动新开仓。"
    elif upcoming_warning:
        first = upcoming_events[0]
        banner_zh = f"重磅数据临近：{first['title_zh']} 将于 {first['minutes_to_release']:.0f} 分钟后公布，注意控制仓位防插针。"
    else:
        banner_zh = ""

    return {
        "blackout_active": blackout_active,
        "upcoming_warning": upcoming_warning,
        "blackout_events": blackout_events,
        "upcoming_events": upcoming_events,
        "next_event": next_event,
        "events": enriched,
        "banner_zh": banner_zh,
        "evaluated_at": now.isoformat(),
    }


def get_macro_calendar_snapshot(
    force_refresh: bool = False,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Fetch weekly Tier-1 US macro calendar with 15m TTL cache and honest degradation."""
    global _CAL_CACHE
    events: List[Dict[str, Any]] = []
    degraded = False
    cache_hit = False
    decision = _macro_access_decision()
    if not decision.allowed:
        return _authorization_unavailable(decision, now_utc=now_utc)
    summary = provider_authorization_summary(_MACRO_PROVIDER)
    authorization_status = str(
        decision.data_authorization or summary["authorization_status"]
    )
    authorization_signature = (
        f"{int(decision.allowed)}:{decision.code}:{authorization_status}"
    )

    if _CAL_FETCHER_OVERRIDE is not None:
        try:
            raw = _CAL_FETCHER_OVERRIDE()
            # Accept either raw ForexFactory items or already-standardized dicts
            if raw and "event_code" in raw[0]:
                events = list(raw)
            else:
                events = parse_forexfactory_events(raw)
        except Exception as exc:
            logger.debug("Injected macro calendar fetcher failed: %s", exc)
            degraded = True
    else:
        now_m = time.monotonic()
        with _CAL_LOCK:
            if (
                not force_refresh
                and _CAL_CACHE is not None
                and _CAL_CACHE[4] == authorization_signature
                and (now_m - _CAL_CACHE[0]) < _CAL_CACHE[1]
            ):
                events = list(_CAL_CACHE[2])
                degraded = bool(_CAL_CACHE[3])
                cache_hit = True
        if not cache_hit:
            try:
                events = _fetch_forexfactory_raw(timeout=DEFAULT_TIMEOUT_SECONDS)
                with _CAL_LOCK:
                    _CAL_CACHE = (
                        time.monotonic(),
                        DEFAULT_CACHE_TTL_SECONDS,
                        list(events),
                        False,
                        authorization_signature,
                    )
            except Exception as exc:
                logger.debug("Macro calendar fetch degraded: %s", exc)
                degraded = True
                with _CAL_LOCK:
                    prev_events = (
                        list(_CAL_CACHE[2])
                        if (
                            _CAL_CACHE is not None
                            and _CAL_CACHE[4] == authorization_signature
                        )
                        else []
                    )
                    events = prev_events
                    _CAL_CACHE = (
                        time.monotonic(),
                        NEGATIVE_CAL_TTL_SECONDS,
                        prev_events,
                        True,
                        authorization_signature,
                    )

    state = evaluate_macro_blackout(events, now_utc=now_utc)
    state["available"] = not degraded
    state["degraded"] = degraded
    state["cache_hit"] = cache_hit
    state["source"] = "forexfactory"
    state["policy_source_id"] = summary["policy_source_id"]
    state["authorization_status"] = authorization_status
    state["authorization_label_zh"] = summary["authorization_label_zh"]
    state["authorization_note_zh"] = summary["authorization_note_zh"]
    state["public_display_allowed"] = False
    return state
