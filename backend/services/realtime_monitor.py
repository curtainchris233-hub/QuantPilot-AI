"""Independent Real-Time Multi-Market Opportunity & Risk Monitor (v4.0 Phase 2).

Runs independently of the daily research report and decoupled from DATA_CACHE_TTL_MINUTES
(default poll interval: 60s via ``worker.py --mode monitor``).

Key guarantees:
- Episode-based signal lifecycle (DETECTED -> CONFIRMED -> NOTIFIED -> ESCALATED / INVALIDATED / EXPIRED):
  identical active events are deduped, while new opportunities, risk escalations, invalidations,
  and same-day re-triggers after recovery are NEVER wrongly suppressed.
- Formal L1/L2 notifications include every required field (symbol, market, direction, trigger time,
  price, strategy, basis, entry range, SL/TP, R:R, risk budget, validity, invalidation condition,
  data source & delay, historical strategy performance, risk note, detail URL).
- STALE / UNAVAILABLE quotes are disclosed honestly and blocked from triggering formal L2 entries.
- Measures confirm->handoff and confirm->sent latency (SLA target <= 60s) and writes heartbeats
  to ``background_job_runs`` with L1 self-alerting on monitor failure.
"""

from __future__ import annotations

import contextvars
import json
import logging
import math
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generator, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import inspect as sa_inspect, text as sa_text

import database
from config import settings
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator
from models.monitor import BackgroundJobRun, NotificationDelivery, SignalEvent
from observability.telemetry import (
    correlation_scope,
    emit_structured_event,
    get_correlation_context,
    metrics_registry,
)
from scoring.fusion import ScoreFusionEngine
from sentinel.notify import (
    dispatch_unified_notification,
    format_signal_event_payload,
    list_notification_deliveries,
    unified_channels_status,
)
from services.market_calendar import (
    BJT,
    MARKET_TZ,
    is_trading_day,
    market_for_symbol_market,
)

logger = logging.getLogger(__name__)

# C03 authoritative signal tier rank: L1 (Critical Risk/Exit) > L2 (Confirmed Review Opportunity) > L3 (Watch)
LEVEL_RANK = {"L3": 1, "L2": 2, "L1": 3}
ACTIVE_STATES = ("DETECTED", "CONFIRMED", "NOTIFIED")
MAX_MONITOR_SYMBOLS = 28
DEFAULT_CRYPTO_MONITOR = ("BTC-USDT", "ETH-USDT", "SOL-USDT")

_durable_monitor_schema_lock = threading.Lock()
_durable_monitor_ready_engine_id: Optional[int] = None
_active_job_run_var: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "qp_active_job_run", default=None
)

_BACKGROUND_JOB_RUN_MIGRATIONS: Dict[str, Tuple[str, str]] = {
    "business_key": ("VARCHAR(128)", "VARCHAR(128)"),
    "stage": ("VARCHAR(32) DEFAULT 'COMPLETED'", "VARCHAR(32) DEFAULT 'COMPLETED'"),
    "input_version": ("VARCHAR(64)", "VARCHAR(64)"),
    "attempts": ("INTEGER DEFAULT 1", "INTEGER DEFAULT 1"),
    "lease_owner": ("VARCHAR(128)", "VARCHAR(128)"),
    "heartbeat_at": ("DATETIME", "TIMESTAMP"),
    "lease_expires_at": ("DATETIME", "TIMESTAMP"),
    "next_run_at": ("DATETIME", "TIMESTAMP"),
    "trace_id": ("VARCHAR(64)", "VARCHAR(64)"),
}


def ensure_durable_job_run_schema(target_engine=None) -> None:
    """Idempotently ensure monitor tables and M4 durable BackgroundJobRun lease/heartbeat columns exist."""
    global _durable_monitor_ready_engine_id
    eng = target_engine or database.engine
    if target_engine is None and _durable_monitor_ready_engine_id == id(eng):
        return
    with _durable_monitor_schema_lock:
        if target_engine is None and _durable_monitor_ready_engine_id == id(eng):
            return
        database.ensure_monitor_tables(eng)
        try:
            insp = sa_inspect(eng)
            if "background_job_runs" in insp.get_table_names():
                present = {c["name"] for c in insp.get_columns("background_job_runs")}
                is_pg = getattr(eng.dialect, "name", "") == "postgresql"
                missing = [
                    (col, ddl_pair[1] if is_pg else ddl_pair[0])
                    for col, ddl_pair in _BACKGROUND_JOB_RUN_MIGRATIONS.items()
                    if col not in present
                ]
                if missing:
                    with eng.begin() as conn:
                        for col, ddl in missing:
                            try:
                                with conn.begin_nested():
                                    conn.execute(sa_text(f"ALTER TABLE background_job_runs ADD COLUMN {col} {ddl}"))
                            except Exception as exc:
                                msg = str(exc).lower()
                                if "duplicate column" not in msg and "already exists" not in msg:
                                    logger.warning("Could not add background_job_runs.%s: %s", col, exc)
        except Exception as exc:
            logger.debug("ensure_durable_job_run_schema inspection skipped: %s", exc)
        if target_engine is None:
            _durable_monitor_ready_engine_id = id(eng)


def ensure_monitor_tables(target_engine=None) -> None:
    """Delegate to durable monitor schema check so all callers get M4 columns automatically."""
    ensure_durable_job_run_schema(target_engine=target_engine)


def SessionLocal():
    """Dynamic proxy to database.SessionLocal() so engine rebinds always take effect."""
    return database.SessionLocal()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_naive(dt: Optional[datetime] = None) -> datetime:
    d = dt or _utc_now()
    if d.tzinfo is not None:
        return d.astimezone(timezone.utc).replace(tzinfo=None)
    return d


def _parse_ts(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _safe_float(val: Any) -> Optional[float]:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def is_market_poll_active(market: str, now_utc: Optional[datetime] = None) -> bool:
    """True if the market is in/near its active trading session (Crypto is always active)."""
    mkt = str(market or "US").upper()
    if mkt == "CRYPTO":
        return True
    now = now_utc or _utc_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(MARKET_TZ.get(mkt, "America/New_York"))
    local = now.astimezone(tz)
    ok, _mode = is_trading_day(mkt, local.date())
    if not ok:
        return False
    hm = local.hour * 60 + local.minute
    if mkt == "CN":
        return (9 * 60 + 10) <= hm <= (15 * 60 + 20)
    if mkt == "HK":
        return (9 * 60 + 10) <= hm <= (16 * 60 + 20)
    # US: pre-market + regular + after-hours (08:00 - 17:30 ET)
    return (8 * 60) <= hm <= (17 * 60 + 30)


def _detail_url_for(symbol: str) -> str:
    base = (settings.PUBLIC_BASE_URL or "").strip().rstrip("/")
    if not base:
        return f"/stock/{symbol}"
    return f"{base}/stock/{symbol}"


def _load_historical_stats_cache() -> Dict[str, Any]:
    """Read real signal_ledger 30D/180D performance once per cycle (zero fabrication)."""
    try:
        from services.signal_ledger import get_signal_calibration_report, get_signal_ledger_summary

        s30 = get_signal_ledger_summary(days=30, limit=30) or {}
        cal = get_signal_calibration_report(days=180) or {}
        long_s = s30.get("long_stats") or {}
        def_s = s30.get("defense_stats") or {}
        return {
            "LONG": {
                "win_rate_pct": long_s.get("win_rate_pct"),
                "settled": int(long_s.get("settled") or 0),
                "brier_score": cal.get("brier_score"),
            },
            "EXIT": {
                "win_rate_pct": def_s.get("effectiveness_pct"),
                "settled": int(def_s.get("settled") or 0),
                "brier_score": cal.get("brier_score"),
            },
        }
    except Exception:
        return {"LONG": {}, "EXIT": {}}


#: 持仓保护性止损红线（相对持仓均价）。这是明示的风控政策参数，不是分析结论。
PROTECTIVE_STOP_PCT = 0.05
#: 已获利持仓的保护性移动止损回撤幅度（同样明示的政策参数）。
PROTECTIVE_TRAIL_PCT = 0.05


def _build_monitor_universe(explicit: Optional[Sequence[str]] = None) -> List[str]:
    if explicit:
        out: List[str] = []
        for s in explicit:
            v = str(s or "").strip()
            if v and v not in out:
                out.append(v)
        return out[:MAX_MONITOR_SYMBOLS]

    from runtime_config import get_runtime_config

    cfg = get_runtime_config() or {}
    merged: List[str] = []

    def _add(raw: str) -> None:
        s = str(raw or "").strip()
        if not s:
            return
        try:
            canon = resolve_symbol_identity(s)["canonical"]
        except InvalidSymbolError:
            canon = s.upper()
        if canon not in merged:
            merged.append(canon)

    # Holdings first (highest risk priority!)
    try:
        from intelligence.workbench_service import _load_holding_map, get_watchlist

        for sym in (_load_holding_map() or {}).keys():
            _add(sym)
        for item in (get_watchlist() or {}).get("items") or []:
            _add(item.get("canonical_symbol") or item.get("symbol") or "")
    except Exception:
        pass

    for s in cfg.get("default_universe") or settings.DEFAULT_UNIVERSE:
        _add(s)
    for s in cfg.get("cn_universe") or settings.DEFAULT_CN_UNIVERSE:
        _add(s)
    for s in DEFAULT_CRYPTO_MONITOR:
        _add(s)
    return merged[:MAX_MONITOR_SYMBOLS]


def serialize_signal_event(row: SignalEvent) -> Dict[str, Any]:
    hist = None
    if row.historical_stats_json:
        try:
            hist = json.loads(row.historical_stats_json)
        except Exception:
            hist = None
    payload_meta: Dict[str, Any] = {}
    if row.payload_json:
        try:
            parsed_p = json.loads(row.payload_json)
            if isinstance(parsed_p, dict):
                payload_meta = parsed_p
        except Exception:
            payload_meta = {}
    tier = getattr(row, "signal_tier", None) or "RESEARCH_CANDIDATE"
    market_ts_iso = row.market_event_ts.isoformat() if row.market_event_ts else None
    confirmed_ts_iso = row.confirmed_ts.isoformat() if row.confirmed_ts else None
    handoff_ts_iso = row.handed_to_notifier_ts.isoformat() if row.handed_to_notifier_ts else None
    notified_ts_iso = row.notified_ts.isoformat() if row.notified_ts else None
    return {
        "id": row.id,
        "event_key": row.event_key,
        "series_key": row.series_key,
        "episode_id": row.episode_id,
        "symbol": row.symbol,
        "market": row.market,
        "category": row.category,
        "signal_tier": tier,
        "executable_formal_signal": tier == "FORMAL",
        "strategy_id": getattr(row, "strategy_id", None),
        "strategy_version_tag": getattr(row, "strategy_version_tag", None),
        "strategy_name": row.strategy_name,
        "direction": row.direction,
        "level": row.level,
        "level_rank": LEVEL_RANK.get(row.level, 1),
        "state": row.state,
        "title": row.title,
        "trigger_price": row.trigger_price,
        "currency": row.currency,
        "trigger_basis": row.trigger_basis,
        "entry_low": row.entry_low,
        "entry_high": row.entry_high,
        "stop_loss": row.stop_loss,
        "target_1": row.target_1,
        "target_2": row.target_2,
        "risk_reward_ratio": row.risk_reward_ratio,
        "risk_budget_pct": row.risk_budget_pct,
        "invalidation_condition": row.invalidation_condition,
        "valid_until": row.valid_until,
        "data_source": row.data_source,
        "data_quality": row.data_quality,
        "data_delay_seconds": row.data_delay_seconds,
        "historical_stats": hist,
        "risk_note": row.risk_note,
        "detail_url": row.detail_url,
        "market_event_ts": market_ts_iso,
        "confirmed_ts": confirmed_ts_iso,
        "handed_to_notifier_ts": handoff_ts_iso,
        "notified_ts": notified_ts_iso,
        "confirm_to_handoff_ms": row.confirm_to_handoff_ms,
        "confirm_to_sent_ms": row.confirm_to_sent_ms,
        "event_to_sent_ms": row.event_to_sent_ms,
        "latency_stages": {
            "market_event_ts": market_ts_iso,
            "scan_ts": payload_meta.get("scan_ts") or confirmed_ts_iso,
            "confirmed_ts": confirmed_ts_iso,
            "handed_to_notifier_ts": handoff_ts_iso,
            "provider_accepted_ts": notified_ts_iso,
            "terminal_delivery_verifiable": False,
        },
        "invalidated_at": row.invalidated_at.isoformat() if row.invalidated_at else None,
        "invalidation_reason": row.invalidation_reason,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def upsert_signal_event(
    candidate: Dict[str, Any],
    *,
    dispatch_notifications: bool = True,
    channels: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Apply episode-based signal lifecycle rules and commit BEFORE sending notifications.

    Returns ``{"action": "CREATED"|"ESCALATED"|"RETRIGGERED"|"DEDUPED", "event": ..., "notification": ...}``.
    """
    ensure_monitor_tables()
    sym = str(candidate["symbol"]).strip().upper()
    strategy = str(candidate["strategy_name"]).strip()
    direction = str(candidate["direction"]).strip().upper()
    level = str(candidate["level"]).strip().upper()
    category_u = str(candidate.get("category") or "STRATEGY_SIGNAL").upper()
    raw_tier = str(candidate.get("signal_tier") or "").strip().upper()
    if raw_tier in ("FORMAL", "RESEARCH_CANDIDATE", "PROTECTIVE_RISK"):
        sig_tier = raw_tier
    elif category_u in ("HOLDING_RISK", "RISK_SYSTEM") or direction in ("EXIT", "RISK") and level == "L1":
        sig_tier = "PROTECTIVE_RISK"
    else:
        sig_tier = "RESEARCH_CANDIDATE"

    series_key = f"{sym}:{strategy}:{direction}"
    confirmed_ts = _utc_naive(candidate.get("confirmed_ts"))
    market_ts = _utc_naive(candidate.get("market_event_ts")) if candidate.get("market_event_ts") else None

    db = SessionLocal()
    action = "CREATED"
    ev_row: Optional[SignalEvent] = None
    try:
        latest = (
            db.query(SignalEvent)
            .filter_by(series_key=series_key)
            .order_by(SignalEvent.episode_id.desc(), SignalEvent.id.desc())
            .first()
        )
        if latest is not None and latest.state in ACTIVE_STATES:
            prev_rank = LEVEL_RANK.get(latest.level, 1)
            new_rank = LEVEL_RANK.get(level, 1)
            prev_sub = ""
            if latest.payload_json:
                try:
                    prev_sub = str(json.loads(latest.payload_json).get("sub_type") or "")
                except Exception:
                    prev_sub = ""
            new_sub = str(candidate.get("sub_type") or "")
            escalated_same_l1 = level == "L1" and new_sub == "RISK_EXIT" and prev_sub == "LOGIC_INVALIDATED"

            if new_rank > prev_rank or escalated_same_l1:
                latest.state = "ESCALATED"
                latest.updated_at = confirmed_ts
                next_ep = int(latest.episode_id or 1) + 1
                action = "ESCALATED"
            else:
                # Identical active episode -> dedupe! Refresh metadata without re-notifying.
                latest.trigger_price = candidate.get("trigger_price", latest.trigger_price)
                latest.updated_at = confirmed_ts
                db.commit()
                db.refresh(latest)
                return {
                    "action": "DEDUPED",
                    "event": serialize_signal_event(latest),
                    "notification": None,
                }
        elif latest is not None:
            # Previously INVALIDATED / EXPIRED / RESOLVED -> fresh re-trigger episode (never suppressed!)
            next_ep = int(latest.episode_id or 1) + 1
            action = "RETRIGGERED"
        else:
            next_ep = 1
            action = "CREATED"

        event_key = f"{series_key}:{level}:ep{next_ep}"
        ev_row = SignalEvent(
            event_key=event_key,
            series_key=series_key,
            episode_id=next_ep,
            symbol=sym,
            market=str(candidate.get("market") or "US").upper(),
            category=category_u,
            signal_tier=sig_tier,
            strategy_id=str(candidate["strategy_id"])[:64] if candidate.get("strategy_id") else None,
            strategy_version_tag=str(candidate["strategy_version_tag"])[:128] if candidate.get("strategy_version_tag") else None,
            strategy_name=strategy,
            direction=direction,
            level=level,
            state="CONFIRMED",
            title=str(candidate["title"])[:200],
            trigger_price=_safe_float(candidate.get("trigger_price")),
            currency=str(candidate.get("currency") or "USD").upper(),
            trigger_basis=str(candidate.get("trigger_basis") or ""),
            entry_low=_safe_float(candidate.get("entry_low")),
            entry_high=_safe_float(candidate.get("entry_high")),
            stop_loss=_safe_float(candidate.get("stop_loss")),
            target_1=_safe_float(candidate.get("target_1")),
            target_2=_safe_float(candidate.get("target_2")),
            risk_reward_ratio=_safe_float(candidate.get("risk_reward_ratio")),
            risk_budget_pct=_safe_float(candidate.get("risk_budget_pct")),
            invalidation_condition=candidate.get("invalidation_condition"),
            valid_until=candidate.get("valid_until"),
            data_source=candidate.get("data_source"),
            data_quality=candidate.get("data_quality"),
            data_delay_seconds=_safe_float(candidate.get("data_delay_seconds")),
            historical_stats_json=(
                json.dumps(candidate["historical_stats"], ensure_ascii=False)
                if candidate.get("historical_stats") is not None
                else None
            ),
            risk_note=candidate.get("risk_note"),
            detail_url=candidate.get("detail_url") or _detail_url_for(sym),
            payload_json=json.dumps(
                {"sub_type": candidate.get("sub_type"), "action": action, "signal_tier": sig_tier},
                ensure_ascii=False,
            ),
            market_event_ts=market_ts,
            confirmed_ts=confirmed_ts,
        )
        db.add(ev_row)
        db.commit()
        db.refresh(ev_row)
        ev_dict = serialize_signal_event(ev_row)
        ev_id = ev_row.id
    finally:
        db.close()

    # Dispatch immediately ONLY for formal L1 / L2 signals (L3 enters observation pool & daily report; L3 NEVER pushes urgent exit)
    notif_res = None
    with correlation_scope(event_id=str(ev_id)):
        metrics_registry.increment(
            "opportunity_alerts",
            "opportunity_alerts_total",
            1.0,
            labels={"tier": level, "market": ev_dict.get("market") or "US", "outcome": action.lower()},
        )
        if dispatch_notifications and level in ("L1", "L2"):
            formatted = format_signal_event_payload(
                {**candidate, **ev_dict, "confirmed_ts": confirmed_ts}
            )
            cat_map = {
                "HOLDING_RISK": "HOLDING_RISK",
                "VOLUME_VOLATILITY": "VOLUME_VOLATILITY",
                "NEWS_CATALYST": "NEWS_CATALYST",
                "PRICE_ALERT": "PRICE_ALERT",
                "TREND_STRUCTURE": "TREND_ALERT",
            }
            ev_cat = cat_map.get(ev_dict["category"], "SIGNAL_L1" if level == "L1" else "SIGNAL_L2")
            title_out = ev_dict["title"]
            if action == "ESCALATED":
                title_out = f"[风险升级] {title_out}"
            elif action == "RETRIGGERED":
                title_out = f"[重新触发] {title_out}"

            notif_res = dispatch_unified_notification(
                event_category=ev_cat,
                level=level,
                symbol=sym,
                title=title_out,
                text_body=formatted["text"],
                html_body=formatted["html"],
                event_id=ev_id,
                dedupe_base=event_key,
                channels=channels,
                confirmed_ts=confirmed_ts,
                detail_url=ev_dict.get("detail_url") or "",
            )
            # Re-read updated latency fields
            db = SessionLocal()
            try:
                refreshed = db.query(SignalEvent).filter_by(id=ev_id).first()
                if refreshed is not None:
                    ev_dict = serialize_signal_event(refreshed)
            finally:
                db.close()

            if ev_dict.get("confirm_to_handoff_ms") is not None:
                metrics_registry.observe(
                    "opportunity_alerts",
                    "handoff_latency_ms",
                    float(ev_dict["confirm_to_handoff_ms"]),
                    labels={"tier": level, "market": ev_dict.get("market") or "US"},
                )
            if notif_res and int(notif_res.get("sent_count") or 0) > 0:
                metrics_registry.increment(
                    "opportunity_alerts",
                    "opportunity_alerts_sent_total",
                    float(notif_res["sent_count"]),
                    labels={"tier": level, "market": ev_dict.get("market") or "US"},
                )

    return {"action": action, "event": ev_dict, "notification": notif_res}


def invalidate_active_events(
    *,
    evaluated_symbols: Set[str],
    active_series_this_cycle: Set[str],
    latest_prices: Dict[str, float],
    dispatch_notifications: bool = True,
    channels: Optional[Sequence[str]] = None,
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Invalidate previously active signals whose condition broke or expired, notifying L1/L2."""
    ensure_monitor_tables()
    now_naive = _utc_naive(now_utc)
    now_date = (now_utc or _utc_now()).date().isoformat()
    invalidated: List[Dict[str, Any]] = []
    pending_notifs: List[Dict[str, Any]] = []

    db = SessionLocal()
    try:
        rows = (
            db.query(SignalEvent)
            .filter(SignalEvent.state.in_(ACTIVE_STATES))
            .all()
        )
        for row in rows:
            reason: Optional[str] = None
            new_state = "INVALIDATED"
            px = latest_prices.get(row.symbol)

            if row.valid_until and len(row.valid_until) >= 10 and row.valid_until[:10] < now_date:
                reason = f"已超过信号有效期（{row.valid_until}）"
                new_state = "EXPIRED"
            elif row.level == "L2" and row.direction == "LONG" and row.stop_loss and px is not None and px <= row.stop_loss:
                reason = f"最新价 {px:.2f} 跌破策略止损失效位 {row.stop_loss:.2f}"
            elif row.symbol in evaluated_symbols and row.series_key not in active_series_this_cycle:
                # Only invalidate rule-based series managed by this monitor cycle
                if row.strategy_name in ("ScoreFusion_L1", "ScoreFusion_L2", "Holding_Risk_Guard"):
                    reason = "最新一轮巡检中策略触发条件已不再满足（结构已变化或风险已缓解）"

            if reason:
                was_notified = row.state == "NOTIFIED" or row.level in ("L1", "L2")
                row.state = new_state
                row.invalidated_at = now_naive
                row.invalidation_reason = reason
                row.updated_at = now_naive
                ser = serialize_signal_event(row)
                invalidated.append(ser)
                if dispatch_notifications and was_notified and row.level in ("L1", "L2"):
                    pending_notifs.append(ser)

        db.commit()
    finally:
        db.close()

    # Commit-before-send for invalidation notices
    for ev in pending_notifs:
        dispatch_unified_notification(
            event_category="INVALIDATED",
            level="L1" if ev["level"] == "L1" else "L2",
            symbol=ev["symbol"],
            title=f"{ev['symbol']} {ev['strategy_name']} 信号已失效",
            text_body=(
                f"原信号：{ev['title']}\n"
                f"失效时间：{now_naive.isoformat()} UTC\n"
                f"失效原因：{ev['invalidation_reason']}\n"
                f"详情：{ev.get('detail_url') or ''}"
            ),
            event_id=ev["id"],
            dedupe_base=f"{ev['event_key']}:INVALIDATED",
            channels=channels,
            confirmed_ts=now_naive,
            detail_url=ev.get("detail_url") or "",
        )

    return invalidated


def _job_metric_domain(job_name: str) -> str:
    jn = str(job_name or "").lower()
    if jn in ("daily_report", "weekly_digest"):
        return "daily_report"
    if jn in ("train_ml", "rd_discover"):
        return "research_compute"
    if jn == "market_sync":
        return "data_requests"
    return "background_scan"


def recover_stale_job_runs(
    job_name: Optional[str] = None,
    *,
    now_utc: Optional[datetime] = None,
    stale_fallback_seconds: int = 600,
) -> List[Dict[str, Any]]:
    """Safely mark expired RUNNING BackgroundJobRun rows as FAILED (RECOVERED_STALE)."""
    ensure_durable_job_run_schema()
    now_naive = _utc_naive(now_utc)
    fallback_cutoff = now_naive - timedelta(seconds=max(30, int(stale_fallback_seconds or 600)))
    recovered: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        q = db.query(BackgroundJobRun).filter(BackgroundJobRun.status == "RUNNING")
        if job_name:
            q = q.filter(BackgroundJobRun.job_name == job_name)
        running_rows = q.all()
        for row in running_rows:
            expired = (
                (row.lease_expires_at is not None and row.lease_expires_at <= now_naive)
                or (row.lease_expires_at is None and row.started_at is not None and row.started_at <= fallback_cutoff)
            )
            if not expired:
                continue
            row.status = "FAILED"
            row.stage = "RECOVERED_STALE"
            row.finished_at = now_naive
            if row.started_at is not None:
                row.duration_ms = max(0.0, round((now_naive - row.started_at).total_seconds() * 1000.0, 1))
            row.errors_count = int(row.errors_count or 0) + 1
            row.error_detail = (
                f"STALE_LEASE_RECOVERED: previous worker {row.lease_owner or 'unknown'} "
                "heartbeat expired before completion"
            )[:480]
            recovered.append(
                {
                    "run_id": row.id,
                    "job_name": row.job_name,
                    "business_key": row.business_key,
                    "previous_owner": row.lease_owner,
                    "recovered_at": now_naive.isoformat(),
                }
            )
        if recovered:
            db.commit()
            for rec in recovered:
                metrics_registry.increment(
                    _job_metric_domain(rec["job_name"]),
                    "stale_leases_recovered_total",
                    1.0,
                    labels={"stage": "recovered_stale"},
                )
            emit_structured_event(
                "background_scan",
                "stale_job_runs_recovered",
                level="WARNING",
                fields={"count": len(recovered), "job_name": job_name or "all"},
            )
        return recovered
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def claim_durable_job_run(
    job_name: str,
    *,
    business_key: Optional[str] = None,
    owner_id: Optional[str] = None,
    ttl_seconds: int = 180,
    input_version: Optional[str] = None,
    trace_id: Optional[str] = None,
    force: bool = False,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Atomically claim a durable BackgroundJobRun lease with stale-lease recovery and takeover protection."""
    ensure_durable_job_run_schema()
    from sentinel.lease_lock import acquire_worker_lease, make_worker_owner_id

    now_naive = _utc_naive(now_utc)
    ttl = max(5, int(ttl_seconds or 180))
    exp_naive = now_naive + timedelta(seconds=ttl)
    eff_owner = (owner_id or "").strip() or make_worker_owner_id(f"job:{job_name[:20]}")
    eff_bkey = (business_key or "").strip()[:128] or None
    lease_name = f"job:{eff_bkey[:56]}" if eff_bkey else f"job:{job_name[:56]}"
    eff_trace = (trace_id or get_correlation_context().get("trace_id") or "")[:64] or None

    claim = acquire_worker_lease(
        lease_name=lease_name,
        ttl_seconds=ttl,
        owner_id=eff_owner,
        force=force,
        target_engine=database.engine,
        now_override=now_naive,
    )
    if not claim.get("acquired"):
        metrics_registry.increment(
            _job_metric_domain(job_name),
            "job_lease_contentions_total",
            1.0,
            labels={"outcome": "lease_held"},
        )
        return {
            "acquired": False,
            "reason": "LEASE_HELD",
            "job_name": job_name,
            "business_key": eff_bkey,
            "lease_name": lease_name,
            "lease_owner": eff_owner,
            "holder": claim.get("holder"),
            "run_id": None,
        }

    recovered = recover_stale_job_runs(job_name=job_name, now_utc=now_naive)

    db = SessionLocal()
    try:
        if force:
            # Mark any previously active RUNNING rows for this job/business_key as force-taken-over
            fq = db.query(BackgroundJobRun).filter(
                BackgroundJobRun.job_name == job_name,
                BackgroundJobRun.status == "RUNNING",
            )
            if eff_bkey:
                fq = fq.filter(BackgroundJobRun.business_key == eff_bkey)
            for stale_r in fq.all():
                stale_r.status = "FAILED"
                stale_r.stage = "FORCE_TAKEN_OVER"
                stale_r.finished_at = now_naive
                stale_r.error_detail = f"FORCE_TAKEN_OVER by {eff_owner}"[:480]

        attempts = 1
        if eff_bkey:
            prev_cnt = (
                db.query(BackgroundJobRun)
                .filter(
                    BackgroundJobRun.job_name == job_name,
                    BackgroundJobRun.business_key == eff_bkey,
                )
                .count()
            )
            attempts = prev_cnt + 1

        row = BackgroundJobRun(
            job_name=job_name,
            business_key=eff_bkey,
            status="RUNNING",
            stage="RUNNING",
            input_version=(input_version or "")[:64] or None,
            attempts=attempts,
            lease_owner=eff_owner,
            heartbeat_at=now_naive,
            lease_expires_at=exp_naive,
            trace_id=eff_trace,
            started_at=now_naive,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "acquired": True,
            "run_id": row.id,
            "job_name": job_name,
            "business_key": eff_bkey,
            "lease_name": lease_name,
            "lease_owner": eff_owner,
            "heartbeat_at": now_naive.isoformat(),
            "lease_expires_at": exp_naive.isoformat(),
            "attempts": attempts,
            "recovered_stale_count": len(recovered),
            "trace_id": eff_trace,
        }
    except Exception:
        db.rollback()
        try:
            from sentinel.lease_lock import release_worker_lease

            release_worker_lease(lease_name, eff_owner, target_engine=database.engine)
        except Exception:
            pass
        raise
    finally:
        db.close()


def heartbeat_durable_job_run(
    run_id: int,
    owner_id: str,
    *,
    ttl_seconds: int = 180,
    stage: Optional[str] = None,
    lease_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Atomically extend lease_expires_at & heartbeat_at iff `owner_id` still owns `run_id`."""
    ensure_durable_job_run_schema()
    now_naive = _utc_naive(now_utc)
    ttl = max(5, int(ttl_seconds or 180))
    exp_naive = now_naive + timedelta(seconds=ttl)

    if lease_name:
        from sentinel.lease_lock import renew_worker_lease

        if not renew_worker_lease(
            lease_name,
            owner_id,
            ttl_seconds=ttl,
            target_engine=database.engine,
            now_override=now_naive,
        ):
            return False

    params: Dict[str, Any] = {
        "id": int(run_id),
        "owner": owner_id,
        "now": now_naive,
        "exp": exp_naive,
    }
    set_stage = ""
    if stage:
        set_stage = ", stage = :stage"
        params["stage"] = str(stage)[:32]

    with database.engine.begin() as conn:
        res = conn.execute(
            sa_text(
                f"UPDATE background_job_runs "
                f"SET heartbeat_at = :now, lease_expires_at = :exp{set_stage} "
                "WHERE id = :id AND lease_owner = :owner AND status = 'RUNNING'"
            ),
            params,
        )
        return (res.rowcount or 0) == 1


def complete_durable_job_run(
    run_id: int,
    owner_id: str,
    *,
    status: str,
    stage: Optional[str] = None,
    scanned_count: int = 0,
    events_created: int = 0,
    notifications_sent: int = 0,
    errors_count: int = 0,
    summary: Optional[Dict[str, Any]] = None,
    error_detail: Optional[str] = None,
    next_run_at: Optional[datetime] = None,
    lease_name: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> bool:
    """Atomically finalize a claimed BackgroundJobRun row and release its WorkerLease."""
    ensure_durable_job_run_schema()
    finished = _utc_naive(now_utc)
    eff_stage = (stage or ("COMPLETED" if status == "OK" else status))[:32]
    updated = False
    job_name = "monitor_cycle"
    dur_ms = 0.0

    db = SessionLocal()
    try:
        row = (
            db.query(BackgroundJobRun)
            .filter(
                BackgroundJobRun.id == int(run_id),
                BackgroundJobRun.lease_owner == owner_id,
            )
            .first()
        )
        if row is not None:
            job_name = row.job_name
            start_ref = row.started_at or finished
            dur_ms = max(0.0, round((finished - start_ref).total_seconds() * 1000.0, 1))
            row.status = status
            row.stage = eff_stage
            row.finished_at = finished
            row.heartbeat_at = finished
            row.lease_expires_at = finished
            row.duration_ms = dur_ms
            row.scanned_count = int(scanned_count or 0)
            row.events_created = int(events_created or 0)
            row.notifications_sent = int(notifications_sent or 0)
            row.errors_count = int(errors_count or 0)
            if summary is not None:
                row.summary_json = json.dumps(summary, ensure_ascii=False)
            row.error_detail = (error_detail or "")[:480] or None
            if next_run_at is not None:
                row.next_run_at = _utc_naive(next_run_at)
            db.commit()
            updated = True
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    if lease_name:
        try:
            from sentinel.lease_lock import release_worker_lease

            release_worker_lease(lease_name, owner_id, target_engine=database.engine)
        except Exception:
            pass

    if updated:
        dom = _job_metric_domain(job_name)
        metrics_registry.increment(dom, f"{job_name}_runs_total", 1.0, labels={"status": str(status).lower()})
        metrics_registry.observe(dom, f"{job_name}_duration_ms", dur_ms, labels={"status": str(status).lower()})
    return updated


@contextmanager
def durable_job_run_guard(
    job_name: str,
    *,
    business_key: Optional[str] = None,
    owner_id: Optional[str] = None,
    ttl_seconds: int = 180,
    input_version: Optional[str] = None,
    force: bool = False,
) -> Generator[Dict[str, Any], None, None]:
    """Context manager claiming a durable BackgroundJobRun lease with automatic error finalization."""
    claim = claim_durable_job_run(
        job_name=job_name,
        business_key=business_key,
        owner_id=owner_id,
        ttl_seconds=ttl_seconds,
        input_version=input_version,
        force=force,
    )
    if not claim.get("acquired"):
        yield claim
        return

    ctx_state: Dict[str, Any] = {
        "run_id": claim["run_id"],
        "job_name": job_name,
        "owner_id": claim["lease_owner"],
        "lease_name": claim["lease_name"],
        "completed": False,
    }
    tok = _active_job_run_var.set(ctx_state)
    try:
        with correlation_scope(job_id=f"{job_name}:{claim['run_id']}", trace_id=claim.get("trace_id")):
            yield claim
    except Exception as exc:
        if not ctx_state["completed"]:
            try:
                complete_durable_job_run(
                    claim["run_id"],
                    claim["lease_owner"],
                    status="FAILED",
                    stage="FAILED",
                    errors_count=1,
                    error_detail=f"{type(exc).__name__}: {exc}",
                    lease_name=claim["lease_name"],
                )
                ctx_state["completed"] = True
            except Exception:
                pass
        raise
    finally:
        _active_job_run_var.reset(tok)
        if not ctx_state["completed"]:
            try:
                complete_durable_job_run(
                    claim["run_id"],
                    claim["lease_owner"],
                    status="OK",
                    stage="COMPLETED",
                    lease_name=claim["lease_name"],
                )
            except Exception:
                pass


def record_job_run(
    job_name: str,
    *,
    status: str,
    started_at: datetime,
    scanned_count: int = 0,
    events_created: int = 0,
    notifications_sent: int = 0,
    errors_count: int = 0,
    summary: Optional[Dict[str, Any]] = None,
    error_detail: Optional[str] = None,
    business_key: Optional[str] = None,
    lease_owner: Optional[str] = None,
) -> int:
    ensure_durable_job_run_schema()
    finished = _utc_naive()
    start_naive = _utc_naive(started_at)
    dur = max(0.0, round((finished - start_naive).total_seconds() * 1000.0, 1))

    active_ctx = _active_job_run_var.get()
    if (
        isinstance(active_ctx, dict)
        and not active_ctx.get("completed")
        and active_ctx.get("job_name") == job_name
        and active_ctx.get("run_id") is not None
    ):
        ok = complete_durable_job_run(
            int(active_ctx["run_id"]),
            str(active_ctx["owner_id"]),
            status=status,
            stage="COMPLETED" if status == "OK" else status,
            scanned_count=scanned_count,
            events_created=events_created,
            notifications_sent=notifications_sent,
            errors_count=errors_count,
            summary=summary,
            error_detail=error_detail,
            lease_name=active_ctx.get("lease_name"),
        )
        if ok:
            active_ctx["completed"] = True
            return int(active_ctx["run_id"])

    from sentinel.lease_lock import make_worker_owner_id

    eff_owner = (lease_owner or "").strip() or make_worker_owner_id(f"run:{job_name[:16]}")
    eff_trace = (get_correlation_context().get("trace_id") or "")[:64] or None
    db = SessionLocal()
    try:
        row = BackgroundJobRun(
            job_name=job_name,
            business_key=(business_key or "")[:128] or None,
            status=status,
            stage="COMPLETED" if status == "OK" else status,
            attempts=1,
            lease_owner=eff_owner,
            heartbeat_at=finished,
            lease_expires_at=finished,
            trace_id=eff_trace,
            started_at=start_naive,
            finished_at=finished,
            duration_ms=dur,
            scanned_count=scanned_count,
            events_created=events_created,
            notifications_sent=notifications_sent,
            errors_count=errors_count,
            summary_json=json.dumps(summary, ensure_ascii=False) if summary else None,
            error_detail=(error_detail or "")[:480] or None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        dom = _job_metric_domain(job_name)
        metrics_registry.increment(dom, f"{job_name}_runs_total", 1.0, labels={"status": str(status).lower()})
        metrics_registry.observe(dom, f"{job_name}_duration_ms", dur, labels={"status": str(status).lower()})
        return row.id
    finally:
        db.close()


def run_monitor_cycle(
    *,
    universe: Optional[Sequence[str]] = None,
    force_all_markets: bool = False,
    force_refresh_quotes: bool = True,
    dispatch_notifications: bool = True,
    include_price_alerts: bool = True,
    include_trends: bool = False,
    channels: Optional[Sequence[str]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Execute one independent multi-market monitoring sweep with full latency & reliability audit."""
    ensure_monitor_tables()
    started = now_utc or _utc_now()
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    started = started.astimezone(timezone.utc)

    events_out: List[Dict[str, Any]] = []
    invalidated_out: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    stale_symbols: List[str] = []
    evaluated_symbols: Set[str] = set()
    active_series: Set[str] = set()
    latest_prices: Dict[str, float] = {}
    notifications_sent = 0
    scanned = 0

    try:
        target_universe = _build_monitor_universe(universe)
        hist_cache = _load_historical_stats_cache()

        # Load real holdings & account equity
        holdings: Dict[str, Dict[str, Any]] = {}
        equity: Optional[float] = None
        try:
            from intelligence.workbench_service import _load_holding_map
            from models.trade import SimulatedAccount

            holdings = _load_holding_map() or {}
            db = SessionLocal()
            try:
                acct = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
                if acct is not None:
                    equity = float(acct.cash or 0.0) + sum(
                        float(h["quantity"]) * float(h["avg_cost"]) for h in holdings.values()
                    )
            finally:
                db.close()
        except Exception:
            holdings = {}

        max_stale_s = max(60, int(settings.MONITOR_MAX_STALE_SECONDS or 900))

        for sym in target_universe:
            try:
                ident = resolve_symbol_identity(sym)
                canon = ident["canonical"]
                mkt = market_for_symbol_market(ident["market"])
                ccy = ident["currency"]
            except InvalidSymbolError:
                canon, mkt, ccy = sym.upper(), "US", "USD"

            if not force_all_markets and not is_market_poll_active(mkt, started):
                continue

            scanned += 1
            try:
                q = gateway.get_quote(canon, force_refresh=force_refresh_quotes) or {}
                qual = str(q.get("quality_status") or QualityStatus.UNAVAILABLE)
                price = _safe_float(q.get("price"))
                chg = _safe_float(q.get("change_percent"))
                src = str(q.get("source") or "gateway")
                q_ts = _parse_ts(q.get("updated_at") or q.get("as_of"))
                delay_s = max(0.0, round((started - q_ts).total_seconds(), 1)) if q_ts else None

                if qual == QualityStatus.UNAVAILABLE or price is None or price <= 0:
                    errors.append({"symbol": canon, "error": "QUOTE_UNAVAILABLE"})
                    continue

                is_stale = qual == QualityStatus.STALE or (
                    mkt == "CRYPTO" and delay_s is not None and delay_s > max_stale_s
                )
                if is_stale:
                    stale_symbols.append(canon)

                latest_prices[canon] = price
                evaluated_symbols.add(canon)

                # 1) Verified Strategy Evaluation (ONLY validated StrategyVersions emit FORMAL signals!)
                if not is_stale:
                    try:
                        from backtest.strategies import get_available_strategies
                        from database import ensure_strategy_tables
                        from models.strategy_registry import StrategyVersion
                        from services.signal_ledger import record_signal_event
                        from strategy_lab.indicators import periods_per_year_for
                        from strategy_lab.registry import FORMAL_SIGNAL_STATES, validated_version

                        ensure_strategy_tables()
                        db_sv = SessionLocal()
                        try:
                            verified_vers = (
                                db_sv.query(StrategyVersion)
                                .filter(
                                    StrategyVersion.lifecycle_state.in_(list(FORMAL_SIGNAL_STATES)),
                                    StrategyVersion.target_symbol == canon,
                                    StrategyVersion.timeframe == "1d",
                                )
                                .all()
                            )
                            verified_vers = [v for v in verified_vers if validated_version(v)]
                        finally:
                            db_sv.close()

                        if verified_vers:
                            s_catalog = get_available_strategies()
                            v_bars = gateway.get_historical_bars(canon, period="1y", closed_only=True) or []
                            if len(v_bars) >= 40:
                                import pandas as pd

                                df_v = pd.DataFrame(
                                    [
                                        {
                                            "date": str(b.get("date") or b.get("label") or ""),
                                            "open": float(b.get("open") or b["close"]),
                                            "high": float(b.get("high") or b["close"]),
                                            "low": float(b.get("low") or b["close"]),
                                            "close": float(b["close"]),
                                            "volume": float(b.get("volume") or 0.0),
                                        }
                                        for b in v_bars
                                        if float(b.get("close") or 0.0) > 0
                                    ]
                                )
                                df_v.attrs["market"] = mkt
                                df_v.attrs["interval"] = "1d"
                                df_v.attrs["periods_per_year"] = periods_per_year_for(mkt, "1d")

                                for ver_row in verified_vers:
                                    if ver_row.strategy_id not in s_catalog:
                                        continue
                                    s_meta = s_catalog[ver_row.strategy_id]
                                    v_params = json.loads(ver_row.params_json or "{}")
                                    s_inst = s_meta["class"](**{**(s_meta.get("default_params") or {}), **v_params})
                                    sig_arr = s_inst.generate_signals(df_v)
                                    last_sig = int(sig_arr.iloc[-1]) if len(sig_arr) > 0 else 0
                                    if last_sig == 0:
                                        continue

                                    exp_m = json.loads(ver_row.expected_metrics_json or "{}")
                                    v_dir = "LONG" if last_sig > 0 else "EXIT"
                                    v_lvl = "L2" if last_sig > 0 else "L1"
                                    # Position geometry comes from real volatility through the
                                    # single indicator source. A fixed -6% / +13% / "2.15 R:R"
                                    # pair is a constant pretending to be analysis.
                                    sl_v = None
                                    tp1_v = None
                                    rr_v = None
                                    if last_sig > 0:
                                        from quant_core.indicators import atr as _qp_atr

                                        atr_series = _qp_atr(df_v, 14)
                                        try:
                                            atr_last = float(atr_series.iloc[-1])
                                        except Exception:
                                            atr_last = None
                                        if atr_last is None or not math.isfinite(atr_last) or atr_last <= 0:
                                            logger.info(
                                                "Formal signal skipped for %s: ATR unavailable, refusing constant brackets",
                                                canon,
                                            )
                                            continue
                                        sl_v = round(max(0.01, price - 2.0 * atr_last), 4)
                                        tp1_v = round(price + 3.0 * atr_last, 4)
                                        risk_per_unit = price - sl_v
                                        if risk_per_unit <= 0:
                                            continue
                                        rr_v = round((tp1_v - price) / risk_per_unit, 2)
                                        if rr_v is None or rr_v < 1.5:
                                            continue
                                    series_f = f"{canon}:{ver_row.version_tag}:{v_dir}"
                                    active_series.add(series_f)
                                    f_res = upsert_signal_event(
                                        {
                                            "symbol": canon,
                                            "market": mkt,
                                            "category": "STRATEGY_SIGNAL",
                                            "signal_tier": "FORMAL",
                                            "strategy_id": ver_row.strategy_id,
                                            "strategy_version_tag": ver_row.version_tag,
                                            "strategy_name": ver_row.version_tag,
                                            "direction": v_dir,
                                            "level": v_lvl,
                                            "title": (
                                                f"[正式策略] {canon} 触发 {s_meta['name']} 买入信号"
                                                if last_sig > 0
                                                else f"[正式策略退出] {canon} 触发 {s_meta['name']} 离场信号"
                                            ),
                                            "trigger_price": price,
                                            "currency": ccy,
                                            "trigger_basis": (
                                                f"历史检验通过的策略版本 {ver_row.version_tag}（状态 {ver_row.lifecycle_state}）"
                                                f"在闭合 K 线 {df_v.iloc[-1]['date']} 输出信号 {last_sig:+d}"
                                            ),
                                            "entry_low": round(price * 0.996, 4) if last_sig > 0 else None,
                                            "entry_high": round(price * 1.004, 4) if last_sig > 0 else None,
                                            "stop_loss": sl_v,
                                            "target_1": tp1_v,
                                            "risk_reward_ratio": rr_v,
                                            "risk_budget_pct": float(ver_row.risk_budget_pct or 1.0),
                                            "invalidation_condition": ver_row.invalidation_conditions,
                                            "valid_until": (started.date() + timedelta(days=5)).isoformat(),
                                            "data_source": src,
                                            "data_quality": qual,
                                            "data_delay_seconds": delay_s,
                                            "historical_stats": exp_m,
                                            "risk_note": (
                                                f"历史检验通过（{ver_row.lifecycle_state}），次日开盘或盘口限价执行，严守止损与单笔风险预算。"
                                            ),
                                            "market_event_ts": q_ts,
                                            "confirmed_ts": _utc_now(),
                                        },
                                        dispatch_notifications=dispatch_notifications,
                                        channels=channels,
                                    )
                                    if f_res["action"] != "DEDUPED":
                                        events_out.append(f_res)
                                        if f_res["notification"]:
                                            notifications_sent += f_res["notification"]["sent_count"]
                                        record_signal_event(
                                            dedupe_key=f"FORMAL:{ver_row.version_tag}:{canon}:{df_v.iloc[-1]['date']}:{v_dir}",
                                            source="VERIFIED_STRATEGY",
                                            signal_type="FORMAL_STRATEGY_BUY" if last_sig > 0 else "FORMAL_STRATEGY_EXIT",
                                            direction="LONG" if last_sig > 0 else "BEAR_DEFENSE",
                                            symbol=canon,
                                            market=ident.get("market") or "us_equity",
                                            title=f_res["event"]["title"],
                                            entry_price=price,
                                            stop_loss_price=sl_v,
                                            target_1_price=tp1_v,
                                            signal_tier="FORMAL",
                                            strategy_id=ver_row.strategy_id,
                                            strategy_version_tag=ver_row.version_tag,
                                            expected_return_pct=_safe_float(exp_m.get("oos_return_pct")),
                                        )
                    except Exception as exc_v:
                        logger.debug("Verified strategy scan skipped for %s: %s", canon, exc_v)

                # 1b) Strategy / DecisionMatrix evaluation (L1 risk / L2 research candidate / L3)
                scores = ScoreFusionEngine.evaluate_symbol(canon, save_to_db=False)
                if (scores.get("data_quality") or {}).get("score_status") != "UNAVAILABLE":
                    decision = DecisionMatrixEngine.evaluate(canon, scores)
                    level = decision.get("level") or "L3"
                    sub_type = decision.get("type") or "SIGNAL"

                    if level == "L1":
                        series_s = f"{canon}:ScoreFusion_L1:EXIT"
                        active_series.add(series_s)
                        res = upsert_signal_event(
                            {
                                "symbol": canon,
                                "market": mkt,
                                "category": "STRATEGY_SIGNAL",
                                "signal_tier": "PROTECTIVE_RISK",
                                "strategy_name": "ScoreFusion_L1",
                                "direction": "EXIT",
                                "level": "L1",
                                "sub_type": sub_type,
                                "title": decision.get("title") or f"{canon} 触发 L1 风险退出",
                                "trigger_price": price,
                                "currency": ccy,
                                "trigger_basis": f"{decision.get('rationale')}（风险分 {scores['risk_score']}，价值分 {scores['investment_score']}，时机分 {scores['timing_score']}）",
                                "invalidation_condition": "风险评分回落至 L1 警戒线下方且价格重新站稳短期均线",
                                "valid_until": (started.date() + timedelta(days=3)).isoformat(),
                                "data_source": src,
                                "data_quality": qual,
                                "data_delay_seconds": delay_s,
                                "historical_stats": hist_cache.get("EXIT"),
                                "risk_note": "L1 级高优先级风控信号，请立即检查持仓敞口与止损执行情况。",
                                "market_event_ts": q_ts,
                                "confirmed_ts": _utc_now(),
                            },
                            dispatch_notifications=dispatch_notifications,
                            channels=channels,
                        )
                        if res["action"] != "DEDUPED":
                            events_out.append(res)
                            if res["notification"]:
                                notifications_sent += res["notification"]["sent_count"]

                    elif level == "L2" and not is_stale:
                        plan = TradePlanGenerator.generate_plan(
                            canon,
                            price,
                            scores,
                            portfolio_equity=equity,
                            price_as_of=q.get("updated_at"),
                            price_source=src,
                            price_quality=qual,
                        )
                        rr = _safe_float(plan.get("risk_reward_ratio"))
                        if plan.get("entry_price") and plan.get("stop_loss") and plan.get("target_1") and rr and rr >= 2.0:
                            series_s = f"{canon}:ScoreFusion_L2:LONG"
                            active_series.add(series_s)
                            res = upsert_signal_event(
                                {
                                    "symbol": canon,
                                    "market": mkt,
                                    "category": "STRATEGY_SIGNAL",
                                    "signal_tier": "RESEARCH_CANDIDATE",
                                    "strategy_name": "ScoreFusion_L2",
                                    "direction": "LONG",
                                    "level": "L2",
                                    "sub_type": sub_type,
                                    "title": decision.get("title") or f"{canon} 满足 L2 研究候选条件",
                                    "trigger_price": price,
                                    "currency": ccy,
                                    "trigger_basis": f"{decision.get('rationale')}（价值 {scores['investment_score']} / 时机 {scores['timing_score']} / 风险 {scores['risk_score']}）",
                                    "entry_low": round(price * 0.995, 4),
                                    "entry_high": round(price * 1.005, 4),
                                    "stop_loss": plan["stop_loss"],
                                    "target_1": plan["target_1"],
                                    "target_2": plan.get("target_2"),
                                    "risk_reward_ratio": rr,
                                    "risk_budget_pct": plan.get("risk_budget_pct", 1.5),
                                    "invalidation_condition": plan.get("invalidation_condition"),
                                    "valid_until": plan.get("expiry_date"),
                                    "data_source": src,
                                    "data_quality": qual,
                                    "data_delay_seconds": delay_s,
                                    "historical_stats": {
                                        "tier": "RESEARCH_CANDIDATE",
                                        "note": "多因子综合评分研究候选（未经单一策略 12 阶样本外验真，不混用汇总台账胜率）",
                                    },
                                    "risk_note": (
                                        f"【研究候选·非正式自动执行信号】当前行情质量 {qual}，仅供投研复核，禁止直接自动实盘下单。"
                                    ),
                                    "market_event_ts": q_ts,
                                    "confirmed_ts": _utc_now(),
                                },
                                dispatch_notifications=dispatch_notifications,
                                channels=channels,
                            )
                            if res["action"] != "DEDUPED":
                                events_out.append(res)
                                if res["notification"]:
                                    notifications_sent += res["notification"]["sent_count"]

                # 2) Price / Volatility / Volume Anomaly Detector
                move_thresh = 7.0 if mkt == "CRYPTO" else 5.0
                if chg is not None and abs(chg) >= move_thresh and not is_stale:
                    is_drop = chg < 0
                    is_held = canon in holdings
                    anom_lvl = "L1" if (is_drop and is_held) else ("L2" if is_drop else "L3")
                    anom_dir = "EXIT" if is_drop else "LONG"
                    series_a = f"{canon}:Volume_Volatility_Spike:{anom_dir}"
                    active_series.add(series_a)
                    res = upsert_signal_event(
                        {
                            "symbol": canon,
                            "market": mkt,
                            "category": "VOLUME_VOLATILITY",
                            "signal_tier": "PROTECTIVE_RISK" if (is_drop and is_held) else "RESEARCH_CANDIDATE",
                            "strategy_name": "Volume_Volatility_Spike",
                            "direction": anom_dir,
                            "level": anom_lvl,
                            "title": f"{canon} 价格剧烈波动 ({chg:+.2f}%)",
                            "trigger_price": price,
                            "currency": ccy,
                            "trigger_basis": f"单日/实时涨跌幅 {chg:+.2f}% 超过 {move_thresh:.0f}% 异动阈值",
                            "invalidation_condition": "波动率回落至常态区间且未跌破关键支撑位",
                            "valid_until": (started.date() + timedelta(days=1)).isoformat(),
                            "data_source": src,
                            "data_quality": qual,
                            "data_delay_seconds": delay_s,
                            "historical_stats": {
                                "tier": "RESEARCH_CANDIDATE",
                                "note": "量价波动率异动监控（非独立已验真交易策略）",
                            },
                            "risk_note": "剧烈波动期盘口滑点显著放大，严禁盲目追涨杀跌。",
                            "market_event_ts": q_ts,
                            "confirmed_ts": _utc_now(),
                        },
                        dispatch_notifications=dispatch_notifications,
                        channels=channels,
                    )
                    if res["action"] != "DEDUPED":
                        events_out.append(res)
                        if res["notification"]:
                            notifications_sent += res["notification"]["sent_count"]

                # 3) Holding Stop-Loss / Take-Profit Guard
                if canon in holdings:
                    h = holdings[canon]
                    avg_cost = float(h.get("avg_cost") or 0.0)
                    if avg_cost > 0:
                        pnl_pct = round(((price - avg_cost) / avg_cost) * 100.0, 2)
                        if pnl_pct <= -5.0:
                            series_h = f"{canon}:Holding_Risk_Guard:EXIT"
                            active_series.add(series_h)
                            res = upsert_signal_event(
                                {
                                    "symbol": canon,
                                    "market": mkt,
                                    "category": "HOLDING_RISK",
                                    "signal_tier": "PROTECTIVE_RISK",
                                    "strategy_name": "Holding_Risk_Guard",
                                    "direction": "EXIT",
                                    "level": "L1",
                                    "title": f"持仓止损警戒：{canon} 浮亏 {pnl_pct:+.2f}%",
                                    "trigger_price": price,
                                    "currency": ccy,
                                    "trigger_basis": (
                                        f"持仓均价 {avg_cost:.2f}，现价 {price:.2f}，"
                                        f"浮亏触发 -{PROTECTIVE_STOP_PCT * 100:.0f}% 风控红线"
                                    ),
                                    "stop_loss": round(avg_cost * (1.0 - PROTECTIVE_STOP_PCT), 4),
                                    "invalidation_condition": (
                                        f"执行减仓/止损或浮亏收窄至 -{PROTECTIVE_STOP_PCT * 100:.0f}% 以内"
                                    ),
                                    "valid_until": (started.date() + timedelta(days=3)).isoformat(),
                                    "data_source": src,
                                    "data_quality": qual,
                                    "data_delay_seconds": delay_s,
                                    "risk_note": "已有持仓触及浮亏红线，请立即复核止损纪律。",
                                    "market_event_ts": q_ts,
                                    "confirmed_ts": _utc_now(),
                                },
                                dispatch_notifications=dispatch_notifications,
                                channels=channels,
                            )
                            if res["action"] != "DEDUPED":
                                events_out.append(res)
                                if res["notification"]:
                                    notifications_sent += res["notification"]["sent_count"]
                        elif pnl_pct >= 15.0:
                            series_tp = f"{canon}:Holding_TakeProfit:EXIT"
                            active_series.add(series_tp)
                            res = upsert_signal_event(
                                {
                                    "symbol": canon,
                                    "market": mkt,
                                    "category": "HOLDING_RISK",
                                    "signal_tier": "PROTECTIVE_RISK",
                                    "strategy_name": "Holding_TakeProfit",
                                    "direction": "EXIT",
                                    "level": "L2",
                                    "title": f"持仓止盈复核：{canon} 浮盈 {pnl_pct:+.2f}%",
                                    "trigger_price": price,
                                    "currency": ccy,
                                    "trigger_basis": (
                                        f"持仓均价 {avg_cost:.2f}，现价 {price:.2f}，"
                                        f"达到 +15% 分批止盈/移动止损复核线（保护性止损 = 现价 -{PROTECTIVE_TRAIL_PCT * 100:.0f}%）"
                                    ),
                                    "stop_loss": round(price * (1.0 - PROTECTIVE_TRAIL_PCT), 4),
                                    "invalidation_condition": "已完成分批止盈或上移保护性止损",
                                    "valid_until": (started.date() + timedelta(days=5)).isoformat(),
                                    "data_source": src,
                                    "data_quality": qual,
                                    "data_delay_seconds": delay_s,
                                    "risk_note": "建议评估分批止盈或上移跟踪止损锁定收益。",
                                    "market_event_ts": q_ts,
                                    "confirmed_ts": _utc_now(),
                                },
                                dispatch_notifications=dispatch_notifications,
                                channels=channels,
                            )
                            if res["action"] != "DEDUPED":
                                events_out.append(res)
                                if res["notification"]:
                                    notifications_sent += res["notification"]["sent_count"]

            except Exception as exc:
                errors.append({"symbol": canon, "error": type(exc).__name__})

        # 4) Invalidate any active events whose conditions broke or expired
        invalidated_out = invalidate_active_events(
            evaluated_symbols=evaluated_symbols,
            active_series_this_cycle=active_series,
            latest_prices=latest_prices,
            dispatch_notifications=dispatch_notifications,
            channels=channels,
            now_utc=started,
        )

        # 4b) Strategy Drift & Invalidation Check (auto-pause + immediate L1 alert on drift!)
        try:
            from strategy_lab.registry import evaluate_strategy_drift_and_health

            evaluate_strategy_drift_and_health(dispatch_notifications=dispatch_notifications)
        except Exception as exc:
            logger.debug("Strategy drift sweep skipped: %s", exc)

        # 5) Price/SMA alerts sweep (on already-refreshed quotes)
        price_alert_summary = None
        if include_price_alerts:
            try:
                from services.price_alerts import check_all_price_alerts

                price_alert_summary = check_all_price_alerts(force_refresh=False)
            except Exception as exc:
                errors.append({"symbol": "PRICE_ALERTS", "error": type(exc).__name__})

        # 6) Optional trend structure delta sweep
        trend_summary = None
        if include_trends:
            try:
                from trend.monitor import scan_watchlist_trends

                trend_summary = scan_watchlist_trends(trigger_alerts=True, force_refresh=False)
            except Exception as exc:
                errors.append({"symbol": "TREND_MONITOR", "error": type(exc).__name__})

        total_universe_count = len(target_universe)
        skipped_closed_count = max(0, total_universe_count - scanned)
        data_outage = scanned > 0 and len(evaluated_symbols) == 0
        degraded = scanned > 0 and (len(errors) / max(1, scanned)) >= 0.6
        job_status = "DEGRADED" if degraded else "OK"
        if data_outage:
            coverage_status = "DATA_OUTAGE"
            coverage_summary_zh = f"数据异常：已巡检 {scanned} 只开盘标的但 0 只取得有效行情，暂无法得出无风险或机会结论"
        elif degraded:
            coverage_status = "DEGRADED"
            coverage_summary_zh = f"部分数据降级：已巡检 {scanned} 只开盘标的（有效 {len(evaluated_symbols)} 只，异常 {len(errors)} 只）"
        elif scanned == 0:
            coverage_status = "IDLE_ALL_CLOSED"
            coverage_summary_zh = f"目标市场当前休市：共 {total_universe_count} 只标的已按交易日历跳过"
        else:
            coverage_status = "OK"
            coverage_summary_zh = (
                f"巡检完成：已评估 {len(evaluated_symbols)}/{scanned} 只开盘标的"
                + (f"（跳过休市 {skipped_closed_count} 只）" if skipped_closed_count > 0 else "")
            )
        summary = {
            "total_universe_count": total_universe_count,
            "skipped_closed_count": skipped_closed_count,
            "scanned": scanned,
            "evaluated": len(evaluated_symbols),
            "data_outage": data_outage,
            "coverage_status": coverage_status,
            "coverage_summary_zh": coverage_summary_zh,
            "stale_symbols": stale_symbols,
            "events_count": len(events_out),
            "invalidated_count": len(invalidated_out),
            "notifications_sent": notifications_sent,
            "errors_count": len(errors),
            "price_alerts_triggered": (price_alert_summary or {}).get("triggered_count", 0),
        }
        job_id = record_job_run(
            "monitor_cycle",
            status=job_status,
            started_at=started,
            scanned_count=scanned,
            events_created=len(events_out),
            notifications_sent=notifications_sent,
            errors_count=len(errors),
            summary=summary,
            error_detail=(f"{len(errors)}/{scanned} 标的行情/评估失败" if degraded else None),
        )

        if degraded and dispatch_notifications:
            hour_key = started.strftime("%Y-%m-%d-%H")
            dispatch_unified_notification(
                event_category="SYSTEM_HEALTH",
                level="L1",
                symbol="MONITOR",
                title=f"监控任务数据降级告警（{len(errors)}/{scanned} 失败）",
                text_body=f"独立监控周期检测到 {len(errors)}/{scanned} 只标的数据缺失或异常，请检查行情数据源连通性。",
                dedupe_base=f"SYS_HEALTH:monitor_cycle:{hour_key}",
                channels=channels,
                confirmed_ts=_utc_now(),
            )

        return {
            "job_run_id": job_id,
            "status": job_status,
            "total_universe_count": total_universe_count,
            "skipped_closed_count": skipped_closed_count,
            "scanned_count": scanned,
            "evaluated_count": len(evaluated_symbols),
            "data_outage": data_outage,
            "coverage_status": coverage_status,
            "coverage_summary_zh": coverage_summary_zh,
            "stale_symbols": stale_symbols,
            "events_count": len(events_out),
            "events": events_out,
            "invalidated_count": len(invalidated_out),
            "invalidated": invalidated_out,
            "notifications_sent": notifications_sent,
            "price_alerts": price_alert_summary,
            "trends": trend_summary,
            "errors": errors,
            "ran_at": started.isoformat(),
        }
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}"
        record_job_run(
            "monitor_cycle",
            status="FAILED",
            started_at=started,
            scanned_count=scanned,
            events_created=len(events_out),
            notifications_sent=notifications_sent,
            errors_count=len(errors) + 1,
            error_detail=err_msg,
        )
        if dispatch_notifications:
            hour_key = started.strftime("%Y-%m-%d-%H")
            try:
                dispatch_unified_notification(
                    event_category="SYSTEM_HEALTH",
                    level="L1",
                    symbol="MONITOR",
                    title="独立实时监控任务异常中断",
                    text_body=f"monitor_cycle 执行异常：{type(exc).__name__}，请尽快检查服务端日志。",
                    dedupe_base=f"SYS_HEALTH:monitor_crash:{hour_key}",
                    channels=channels,
                    confirmed_ts=_utc_now(),
                )
            except Exception:
                pass
        raise


def list_signal_events(
    *,
    level: Optional[str] = None,
    state: Optional[str] = None,
    market: Optional[str] = None,
    symbol: Optional[str] = None,
    signal_tier: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    ensure_monitor_tables()
    db = SessionLocal()
    try:
        q = db.query(SignalEvent)
        if level:
            q = q.filter(SignalEvent.level == level.strip().upper())
        if state:
            q = q.filter(SignalEvent.state == state.strip().upper())
        if market:
            q = q.filter(SignalEvent.market == market.strip().upper())
        if symbol:
            q = q.filter(SignalEvent.symbol == symbol.strip().upper())
        if signal_tier:
            q = q.filter(SignalEvent.signal_tier == signal_tier.strip().upper())
        total = q.count()
        rows = q.order_by(SignalEvent.id.desc()).limit(max(1, min(int(limit or 50), 200))).all()
        active_l1 = db.query(SignalEvent).filter(SignalEvent.level == "L1", SignalEvent.state.in_(ACTIVE_STATES)).count()
        active_l2 = db.query(SignalEvent).filter(SignalEvent.level == "L2", SignalEvent.state.in_(ACTIVE_STATES)).count()
        active_l3 = db.query(SignalEvent).filter(SignalEvent.level == "L3", SignalEvent.state.in_(ACTIVE_STATES)).count()
        formal_active = (
            db.query(SignalEvent)
            .filter(SignalEvent.signal_tier == "FORMAL", SignalEvent.state.in_(ACTIVE_STATES))
            .count()
        )
        research_active = (
            db.query(SignalEvent)
            .filter(SignalEvent.signal_tier == "RESEARCH_CANDIDATE", SignalEvent.state.in_(ACTIVE_STATES))
            .count()
        )
        return {
            "total": total,
            "active_counts": {
                "L1": active_l1,
                "L2": active_l2,
                "L3": active_l3,
                "FORMAL": formal_active,
                "RESEARCH_CANDIDATE": research_active,
            },
            "items": [serialize_signal_event(r) for r in rows],
        }
    finally:
        db.close()


def _percentile(values: List[float], pct: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 1)


def get_system_reliability_status() -> Dict[str, Any]:
    """Unified system reliability & monitoring health snapshot for /settings."""
    ensure_monitor_tables()
    now_dt = _utc_now()
    now_naive = _utc_naive(now_dt)
    mon_interval_s = max(15, int(settings.MONITOR_INTERVAL_SECONDS or 60))
    sync_interval_s = max(60, int(settings.DATA_CACHE_TTL_MINUTES or 15) * 60)
    expected_intervals = {
        "monitor_cycle": mon_interval_s,
        "market_sync": sync_interval_s,
        "daily_report": 86_400,
        "weekly_digest": 7 * 86_400,
        "train_ml": 7 * 86_400,
    }
    tracked_jobs = ("monitor_cycle", "daily_report", "market_sync", "weekly_digest", "train_ml")
    db = SessionLocal()
    try:
        jobs_status: List[Dict[str, Any]] = []
        for jn in tracked_jobs:
            latest = (
                db.query(BackgroundJobRun)
                .filter_by(job_name=jn)
                .order_by(BackgroundJobRun.id.desc())
                .first()
            )
            last_ok = (
                db.query(BackgroundJobRun)
                .filter(BackgroundJobRun.job_name == jn, BackgroundJobRun.status == "OK")
                .order_by(BackgroundJobRun.id.desc())
                .first()
            )
            exp_s = expected_intervals.get(jn, 3600)
            age_s: Optional[float] = None
            next_planned_iso: Optional[str] = None
            is_stale = False
            stale_reason_zh: Optional[str] = None
            parsed_summary: Optional[Dict[str, Any]] = None
            if latest and latest.summary_json:
                try:
                    parsed_summary = json.loads(latest.summary_json)
                except Exception:
                    parsed_summary = None
            if latest and latest.finished_at:
                age_s = max(0.0, round((now_naive - latest.finished_at).total_seconds(), 1))
                next_planned_iso = (latest.finished_at + timedelta(seconds=exp_s)).replace(tzinfo=timezone.utc).isoformat()
                stale_limit = max(exp_s * 2.5, 300.0)
                if age_s > stale_limit:
                    is_stale = True
                    stale_reason_zh = f"距离上次执行已超过 {int(age_s // 60)} 分钟（预期周期 {int(exp_s // 60) or 1} 分钟）"
            else:
                is_stale = jn in ("monitor_cycle", "market_sync")
                stale_reason_zh = "尚未产生后台调度记录（可能仅运行 API 进程，未启动独立监控/守护进程）" if is_stale else None
            if jn == "daily_report":
                try:
                    from services.report_delivery import get_report_settings

                    rcfg = get_report_settings()
                    tz = ZoneInfo(rcfg["timezone"])
                    lnow = now_dt.astimezone(tz)
                    hh, mm = [int(x) for x in rcfg["send_time"].split(":")]
                    cand = lnow.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if cand <= lnow:
                        cand = cand + timedelta(days=1)
                    next_planned_iso = cand.astimezone(timezone.utc).isoformat()
                    if not rcfg.get("enabled", True):
                        is_stale = False
                        stale_reason_zh = "定时邮件外发已在设置中关闭（仍可手动站内生成）"
                except Exception:
                    pass
            jobs_status.append(
                {
                    "job_name": jn,
                    "business_key": getattr(latest, "business_key", None) if latest else None,
                    "latest_status": latest.status if latest else "NEVER_RUN",
                    "stage": getattr(latest, "stage", None) if latest else None,
                    "attempts": int(getattr(latest, "attempts", 1) or 1) if latest else 0,
                    "lease_owner": getattr(latest, "lease_owner", None) if latest else None,
                    "heartbeat_at": (
                        latest.heartbeat_at.isoformat()
                        if (latest and getattr(latest, "heartbeat_at", None))
                        else (latest.finished_at.isoformat() if (latest and latest.finished_at) else None)
                    ),
                    "lease_expires_at": (
                        latest.lease_expires_at.isoformat()
                        if (latest and getattr(latest, "lease_expires_at", None))
                        else None
                    ),
                    "trace_id": getattr(latest, "trace_id", None) if latest else None,
                    "latest_run_at": latest.finished_at.isoformat() if (latest and latest.finished_at) else None,
                    "last_success_at": last_ok.finished_at.isoformat() if (last_ok and last_ok.finished_at) else None,
                    "expected_interval_seconds": exp_s,
                    "age_seconds": age_s,
                    "next_planned_run_at": next_planned_iso,
                    "is_stale": is_stale,
                    "stale_reason_zh": stale_reason_zh,
                    "duration_ms": latest.duration_ms if latest else None,
                    "scanned_count": latest.scanned_count if latest else 0,
                    "errors_count": latest.errors_count if latest else 0,
                    "error_detail": latest.error_detail if (latest and latest.status != "OK") else None,
                    "summary": parsed_summary,
                }
            )

        stale_recovered_count = (
            db.query(BackgroundJobRun)
            .filter(BackgroundJobRun.stage == "RECOVERED_STALE")
            .count()
        )

        # Latency SLA stats (last 100 deliveries)
        recent_deliv = (
            db.query(NotificationDelivery)
            .order_by(NotificationDelivery.id.desc())
            .limit(100)
            .all()
        )
        handoff_vals = [float(d.confirm_to_handoff_ms) for d in recent_deliv if d.confirm_to_handoff_ms is not None]
        sent_vals = [float(d.confirm_to_sent_ms) for d in recent_deliv if d.confirm_to_sent_ms is not None]
        sla_ok_cnt = sum(1 for v in handoff_vals if v <= 60_000.0)

        active_l1 = db.query(SignalEvent).filter(SignalEvent.level == "L1", SignalEvent.state.in_(ACTIVE_STATES)).count()
        active_l2 = db.query(SignalEvent).filter(SignalEvent.level == "L2", SignalEvent.state.in_(ACTIVE_STATES)).count()
        active_l3 = db.query(SignalEvent).filter(SignalEvent.level == "L3", SignalEvent.state.in_(ACTIVE_STATES)).count()
    finally:
        db.close()

    active_leases: List[Dict[str, Any]] = []
    try:
        from sentinel.lease_lock import WorkerLease, ensure_worker_lease_table

        ensure_worker_lease_table(database.engine)
        db_l = SessionLocal()
        try:
            for lr in db_l.query(WorkerLease).filter(WorkerLease.expires_at > now_naive).all():
                active_leases.append(
                    {
                        "lease_name": lr.lease_name,
                        "owner_id": lr.owner_id,
                        "heartbeat_at": lr.heartbeat_at.isoformat() if lr.heartbeat_at else None,
                        "expires_at": lr.expires_at.isoformat() if lr.expires_at else None,
                    }
                )
        finally:
            db_l.close()
    except Exception:
        active_leases = []

    latest_hb = None
    for j in jobs_status:
        hb = j.get("heartbeat_at")
        if hb and (latest_hb is None or hb > latest_hb):
            latest_hb = hb

    sched_running = False
    try:
        from data_gateway.scheduler import scheduler

        sched_running = bool(scheduler.running)
    except Exception:
        sched_running = False

    return {
        "monitor_enabled": bool(settings.MONITOR_ENABLED),
        "monitor_interval_seconds": mon_interval_s,
        "data_cache_ttl_minutes": int(settings.DATA_CACHE_TTL_MINUTES or 15),
        "interval_decoupled_from_cache": True,
        "scheduler_running": sched_running,
        "active_leases": active_leases,
        "worker_lease_summary": {
            "active_leases_count": len(active_leases),
            "stale_recovered_count": stale_recovered_count,
            "latest_heartbeat_at": latest_hb,
        },
        "signal_tier_rank_policy": dict(LEVEL_RANK),
        "active_signal_counts": {"L1": active_l1, "L2": active_l2, "L3": active_l3},
        "latency_sla": {
            "target_handoff_ms": 60_000,
            "sample_count": len(handoff_vals),
            "handoff_p50_ms": _percentile(handoff_vals, 50),
            "handoff_p95_ms": _percentile(handoff_vals, 95),
            "sent_p50_ms": _percentile(sent_vals, 50),
            "sent_p95_ms": _percentile(sent_vals, 95),
            "within_60s_pct": round((sla_ok_cnt / len(handoff_vals)) * 100.0, 1) if handoff_vals else None,
        },
        "jobs": jobs_status,
        "channels": unified_channels_status(),
        "recent_deliveries": list_notification_deliveries(limit=20)["items"],
        "as_of": now_dt.isoformat(),
    }
