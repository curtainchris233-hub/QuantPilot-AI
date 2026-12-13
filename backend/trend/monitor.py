"""Delta-Only Watchlist Structural Monitor & Optional Webhook Alert Dispatcher.

Guarantees "新变化才提醒" (Delta-Only Alerting):
- Persists each watched symbol's structural fingerprint in `trend_monitor_states`.
- Repeated scans when K-line structure has NOT changed emit ZERO alerts.
- Emits `TrendAlertEvent` (and optional Webhook push to Feishu / DingTalk /
  Bark / Telegram / Generic JSON) ONLY when a genuine structural transition
  occurs:
  * `NEW_BUY_POINT` (`1B`, `2B`, `3B`)
  * `NEW_SELL_POINT` (`1S`, `2S`, `3S`)
  * `ZHONGSHU_BREAKOUT` (price crosses above `ZG`)
  * `ZHONGSHU_BREAKDOWN` (price falls below `ZD`)
  * `RESONANCE_FLIP` (multi-timeframe verdict flips Bull <-> Bear)
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

import database
from data_gateway.closed_bars import select_closed_bars
from intelligence.workbench_service import get_watchlist
from models.setting import AppSetting
from models.trend import TrendAlertEvent, TrendMonitorState
from research.service import sanitize_llm_error
from trend.chanlun import analyze_chanlun
from trend.planner import classify_timeframe_stage, generate_structural_plan
from trend.service import build_multi_timeframe_resonance
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

logger = logging.getLogger(__name__)

WEBHOOK_SETTING_KEY = "trend_webhook_config"
SUPPORTED_WEBHOOK_PROVIDERS = ("feishu", "dingtalk", "bark", "telegram", "generic_json")
DEFAULT_TREND_STRATEGY_VERSION = "chanlun_v5"

_trend_alert_schema_lock = threading.Lock()
_trend_alert_schema_ready_engine_id: Optional[int] = None


def _ensure_trend_alert_schema(target_engine: Any = None) -> None:
    """Idempotently ensure `trend_monitor_states` & `trend_alert_events` (including `dedupe_key`) exist."""
    global _trend_alert_schema_ready_engine_id
    database.ensure_trend_tables(target_engine)
    eng = target_engine or database.engine
    if target_engine is None and _trend_alert_schema_ready_engine_id == id(eng):
        return
    with _trend_alert_schema_lock:
        if target_engine is None and _trend_alert_schema_ready_engine_id == id(eng):
            return
        try:
            cols = {c["name"] for c in sa_inspect(eng).get_columns("trend_alert_events")}
            if "dedupe_key" not in cols:
                with eng.begin() as conn:
                    conn.execute(sa_text("ALTER TABLE trend_alert_events ADD COLUMN dedupe_key VARCHAR(192)"))
            with eng.begin() as conn:
                conn.execute(
                    sa_text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_trend_alert_events_dedupe_key "
                        "ON trend_alert_events (dedupe_key)"
                    )
                )
        except Exception as exc:
            logger.warning("Trend alert dedupe_key schema migration warning: %s", exc)
        if target_engine is None:
            _trend_alert_schema_ready_engine_id = id(eng)


def _clean_key_part(value: Any, fallback: str = "-") -> str:
    raw = str(value or "").strip()
    if not raw:
        return fallback
    return raw.replace("|", "_").replace(" ", "_")


def build_opportunity_identity(
    *,
    symbol: str,
    strategy_version: str = DEFAULT_TREND_STRATEGY_VERSION,
    direction: str = "LONG",
    timeframe: str = "1d",
    session: str = "US",
    trigger_bar: str = "",
    rule_event_id: str = "",
) -> str:
    """Deterministic identity for a specific triggered opportunity instance (A09)."""
    parts = [
        _clean_key_part(symbol).upper(),
        _clean_key_part(strategy_version, DEFAULT_TREND_STRATEGY_VERSION),
        _clean_key_part(direction, "NEUTRAL").upper(),
        _clean_key_part(timeframe, "1d").lower(),
        _clean_key_part(session, "US").upper(),
        _clean_key_part(trigger_bar, "UNKNOWN_BAR"),
        _clean_key_part(rule_event_id, "EVENT"),
    ]
    joined = "|".join(parts)
    if len(joined) <= 160:
        return joined
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:20]
    return f"{joined[:138]}|{digest}"


def build_alert_dedupe_key(
    *,
    symbol: str,
    strategy_version: str = DEFAULT_TREND_STRATEGY_VERSION,
    direction: str = "LONG",
    timeframe: str = "1d",
    session: str = "US",
    trigger_bar: str = "",
    rule_event_id: str = "",
    event_kind: str = "TRIGGER",
) -> str:
    """Build deterministic <=192-char `dedupe_key` for at-most-once alert emission & webhook dispatch."""
    opp_id = build_opportunity_identity(
        symbol=symbol,
        strategy_version=strategy_version,
        direction=direction,
        timeframe=timeframe,
        session=session,
        trigger_bar=trigger_bar,
        rule_event_id=rule_event_id,
    )
    kind = _clean_key_part(event_kind, "TRIGGER").upper()
    candidate = f"a09|{opp_id}|{kind}"
    if len(candidate) <= 192:
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:24]
    return f"a09|{opp_id[:140]}|{kind[:16]}|{digest}"[:192]


def _scope_key(
    *,
    symbol: str,
    strategy_version: str,
    direction: str,
    timeframe: str,
    session: str,
) -> str:
    return "|".join(
        [
            _clean_key_part(symbol).upper(),
            _clean_key_part(strategy_version, DEFAULT_TREND_STRATEGY_VERSION),
            _clean_key_part(direction, "NEUTRAL").upper(),
            _clean_key_part(timeframe, "1d").lower(),
            _clean_key_part(session, "US").upper(),
        ]
    )


def _bar_key_sort_value(bar_key: Optional[str]) -> str:
    """Normalize ISO date/timestamp strings for chronological comparison."""
    s = str(bar_key or "").strip()
    if not s:
        return ""
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s}T00:00:00Z"
    return s.replace(" ", "T")


def _extract_closed_bar_key(bar: Dict[str, Any]) -> str:
    for key in ("bar_end_utc", "bar_start_utc", "date", "label", "time"):
        val = bar.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _snapshot_is_active_opportunity(snapshot: Dict[str, Any]) -> bool:
    plan_action = str(snapshot.get("plan_action") or "").upper()
    zs_rel = str(snapshot.get("zhongshu_relation") or "").upper()
    sig_key = str(snapshot.get("latest_signal_key") or "").strip()
    if plan_action in ("LONG_SETUP", "SHORT_SETUP"):
        return True
    if zs_rel in ("ABOVE_ZG", "BELOW_ZD"):
        return True
    if sig_key:
        return True
    return False


def _snapshot_direction(snapshot: Dict[str, Any]) -> str:
    stance = str(snapshot.get("stance") or "").upper()
    plan_action = str(snapshot.get("plan_action") or "").upper()
    if plan_action == "SHORT_SETUP" or stance == "BEARISH":
        return "SHORT"
    if plan_action == "LONG_SETUP" or stance == "BULLISH":
        return "LONG"
    return "NEUTRAL"


def mask_webhook_url(raw_url: str | None) -> str:
    """Mask webhook URL path/query tokens so secrets never leak in GET responses (INV-07)."""
    if not raw_url:
        return ""
    u = str(raw_url).strip()
    try:
        parsed = urlparse(u)
        if not parsed.scheme or not parsed.netloc:
            return "***"
        path = parsed.path or ""
        if len(path) <= 10:
            masked_path = "/***"
        else:
            masked_path = f"{path[:8]}***{path[-4:]}"
        return f"{parsed.scheme}://{parsed.netloc}{masked_path}"
    except Exception:
        return "***"


def _load_webhook_row() -> Dict[str, Any]:
    _ensure_trend_alert_schema()
    db = database.SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).first()
        if row and row.value_json:
            parsed = json.loads(row.value_json)
            if isinstance(parsed, dict):
                enc = str(parsed.get("url_encrypted") or "").strip()
                if enc:
                    try:
                        from trading.vault import CredentialVault

                        dec = CredentialVault().decrypt_dict(enc)
                        parsed["url"] = str(dec.get("url") or "").strip()
                    except Exception:
                        parsed["url"] = ""
                return parsed
    except Exception:
        return {}
    finally:
        db.close()
    return {}


def get_webhook_settings_public() -> Dict[str, Any]:
    saved = _load_webhook_row()
    url = str(saved.get("url") or "").strip()
    enabled = bool(saved.get("enabled")) and bool(url)
    provider = str(saved.get("provider") or "feishu").strip().lower()
    return {
        "enabled": enabled,
        "configured": bool(url),
        "provider": provider if provider in SUPPORTED_WEBHOOK_PROVIDERS else "feishu",
        "url_masked": mask_webhook_url(url),
        "telegram_chat_id": str(saved.get("telegram_chat_id") or ""),
        "supported_providers": list(SUPPORTED_WEBHOOK_PROVIDERS),
        "updated_at": saved.get("updated_at"),
    }


def save_webhook_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    from security.url_guard import validate_outbound_url
    from trading.vault import CredentialVault

    _ensure_trend_alert_schema()
    existing = _load_webhook_row()

    provider = str(payload.get("provider") or existing.get("provider") or "feishu").strip().lower()
    if provider not in SUPPORTED_WEBHOOK_PROVIDERS:
        raise ValueError(f"Unsupported webhook provider: {provider!r}")

    clear_url = bool(payload.get("clear_url"))
    raw_url = payload.get("url")
    if clear_url:
        final_url = ""
    elif isinstance(raw_url, str) and raw_url.strip():
        final_url = validate_outbound_url(raw_url.strip(), label="Webhook 推送地址")
    else:
        final_url = str(existing.get("url") or "").strip()

    enabled_in = payload.get("enabled")
    enabled = bool(enabled_in) if enabled_in is not None else bool(existing.get("enabled", True))
    if not final_url:
        enabled = False

    chat_id = (
        str(payload.get("telegram_chat_id")).strip()
        if payload.get("telegram_chat_id") is not None
        else str(existing.get("telegram_chat_id") or "").strip()
    )

    encrypted_url = CredentialVault().encrypt_dict({"url": final_url}) if final_url else ""
    now_iso = datetime.now(timezone.utc).isoformat()
    record = {
        "enabled": enabled,
        "provider": provider,
        "url_encrypted": encrypted_url,
        "telegram_chat_id": chat_id,
        "updated_at": now_iso,
    }

    db = database.SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=WEBHOOK_SETTING_KEY).first()
        serialized = json.dumps(record, ensure_ascii=False)
        if row is None:
            db.add(AppSetting(key=WEBHOOK_SETTING_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return get_webhook_settings_public()


def dispatch_webhook_message(
    *,
    title: str,
    summary: str,
    symbol: str = "TEST",
    change_type: str = "TEST_PING",
    override_cfg: Optional[Dict[str, Any]] = None,
    dedupe_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Send an idempotent notification to Feishu / DingTalk / Bark / Telegram / Generic JSON webhook."""
    from security.url_guard import UnsafeOutboundUrlError, validate_outbound_url

    if dedupe_key:
        _ensure_trend_alert_schema()
        db_chk = database.SessionLocal()
        try:
            existing_sent = (
                db_chk.query(TrendAlertEvent)
                .filter(
                    TrendAlertEvent.dedupe_key == dedupe_key,
                    TrendAlertEvent.webhook_sent.is_(True),
                )
                .first()
            )
            if existing_sent is not None:
                return {
                    "ok": True,
                    "deduped": True,
                    "provider": str((override_cfg or {}).get("provider") or "feishu"),
                    "message": "已幂等跳过重复 Webhook 推送。",
                }
        finally:
            db_chk.close()

    saved = _load_webhook_row()
    cfg = {**saved, **(override_cfg or {})}
    url = str(cfg.get("url") or saved.get("url") or "").strip()
    provider = str(cfg.get("provider") or "feishu").strip().lower()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    if not url:
        return {"ok": False, "provider": provider, "message": "尚未配置 Webhook URL。"}
    try:
        url = validate_outbound_url(url, label="Webhook 推送地址")
    except UnsafeOutboundUrlError as exc:
        return {"ok": False, "provider": provider, "message": str(exc)}

    ct_upper = str(change_type or "").strip().upper()
    if ct_upper == "KILL_SWITCH":
        prefix = "【QuantPilot L1 紧急熔断】"
    elif ct_upper == "PENDING_CONFIRM":
        prefix = "【QuantPilot 待人工确认委托】"
    elif ct_upper.startswith(("PRICE_", "SMA_")):
        prefix = "【QuantPilot 价格/均线提醒】"
    elif ct_upper == "TEST_PING":
        prefix = "【QuantPilot 通知连通性测试】"
    else:
        prefix = "【QuantPilot 缠论结构信号】"

    full_text = title if title.startswith("【") else f"{prefix}{title}"
    full_text = f"{full_text}\n{summary}"
    if provider == "feishu":
        body: Dict[str, Any] = {"msg_type": "text", "content": {"text": full_text}}
    elif provider == "dingtalk":
        body = {"msgtype": "text", "text": {"content": full_text}}
    elif provider == "bark":
        body = {"title": f"QuantPilot · {title}", "body": summary, "group": "QuantPilot"}
    elif provider == "telegram":
        body = {"chat_id": chat_id, "text": full_text}
    else:
        body = {
            "event": f"quantpilot.{ct_upper.lower() or 'trend_delta'}",
            "symbol": symbol,
            "change_type": change_type,
            "title": title,
            "summary": summary,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    try:
        resp = httpx.post(url, json=body, timeout=8.0)
        if 200 <= resp.status_code < 300:
            return {"ok": True, "provider": provider, "message": f"推送成功（{provider} HTTP {resp.status_code}）。"}
        return {
            "ok": False,
            "provider": provider,
            "message": f"Webhook 返回 HTTP {resp.status_code}",
        }
    except Exception as exc:
        safe_err = sanitize_llm_error(f"{type(exc).__name__}", url)
        return {"ok": False, "provider": provider, "message": f"推送失败：{safe_err}"}


def _compute_fingerprint(snapshot: Dict[str, Any]) -> str:
    payload: Dict[str, Any] = {
        "verdict": snapshot["verdict"],
        "daily_stage_code": snapshot["daily_stage_code"],
        "latest_signal_key": snapshot["latest_signal_key"],
        "zhongshu_relation": snapshot["zhongshu_relation"],
        "plan_action": snapshot["plan_action"],
    }
    near_keys = snapshot.get("pending_near_keys")
    if near_keys:
        payload["pending_near_keys"] = sorted(str(k) for k in near_keys)
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def trend_alert_level(change_type: str, severity: str, stance: Optional[str] = None) -> str:
    """Map Chanlun trend delta severity onto the unified L1 / L2 / L3 alert hierarchy."""
    ct = str(change_type or "").upper()
    sev = str(severity or "").upper()
    if ct in ("NEW_SELL_POINT", "ZHONGSHU_BREAKDOWN") or (ct == "RESONANCE_FLIP" and stance == "BEARISH" and sev == "HIGH"):
        return "L1"
    if ct in ("NEW_BUY_POINT", "ZHONGSHU_BREAKOUT") or (ct == "RESONANCE_FLIP" and sev == "HIGH"):
        return "L2"
    if ct == "PENDING_TRIGGER_NEAR" or sev == "MEDIUM":
        return "L3"
    return "L3"


def _classify_deltas(prev: Dict[str, Any], curr: Dict[str, Any]) -> List[Dict[str, str]]:
    """Collect ALL simultaneous structural changes between `prev` and `curr` snapshots."""
    sym = curr["symbol"]
    deltas: List[Dict[str, str]] = []

    # 1. Fresh Chanlun Buy/Sell Point appeared
    if curr["latest_signal_key"] and curr["latest_signal_key"] != prev.get("latest_signal_key"):
        sig = curr.get("latest_signal") or {}
        code = sig.get("code") or ""
        is_buy = sig.get("side") == "BUY"
        deltas.append(
            {
                "change_type": "NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT",
                "severity": "HIGH",
                "level": "L2" if is_buy else "L1",
                "title": f"{sym} 出现日线新{sig.get('name', code)}",
                "summary": sig.get("reason") or f"{sym} 在 {sig.get('label')} 确认 {code} 结构信号，当前判定：{curr['verdict_label']}。",
            }
        )

    # 2. Zhongshu breakout / breakdown
    prev_zs = prev.get("zhongshu_relation")
    curr_zs = curr.get("zhongshu_relation")
    if curr_zs != prev_zs:
        if curr_zs == "ABOVE_ZG":
            deltas.append(
                {
                    "change_type": "ZHONGSHU_BREAKOUT",
                    "severity": "HIGH",
                    "level": "L2",
                    "title": f"{sym} 向上突破日线中枢上沿 ZG",
                    "summary": f"{sym} 收盘 ({curr['last_close']}) 站上日线中枢上沿，由「{prev.get('daily_stage_label', prev_zs)}」转为「{curr['daily_stage_label']}」。",
                }
            )
        elif curr_zs == "BELOW_ZD":
            deltas.append(
                {
                    "change_type": "ZHONGSHU_BREAKDOWN",
                    "severity": "HIGH",
                    "level": "L1",
                    "title": f"{sym} 跌破日线中枢下沿 ZD",
                    "summary": f"{sym} 收盘 ({curr['last_close']}) 失守日线中枢下沿，结构转弱为「{curr['daily_stage_label']}」，注意防守。",
                }
            )

    # 3. Multi-timeframe resonance flip (only when not already covered by a primary signal/Zhongshu event)
    if not deltas and curr["verdict"] != prev.get("verdict"):
        sev = "HIGH" if curr["verdict"] in ("STRONG_BULL", "STRONG_BEAR") else "MEDIUM"
        deltas.append(
            {
                "change_type": "RESONANCE_FLIP",
                "severity": sev,
                "level": trend_alert_level("RESONANCE_FLIP", sev, curr.get("stance")),
                "title": f"{sym} 多周期共振切换 → {curr['verdict_label']}",
                "summary": f"多周期态势由「{prev.get('verdict_label', prev.get('verdict'))}」切换为「{curr['verdict_label']}」（{curr['levels_summary']}）。",
            }
        )

    # 4. Actionable plan shift (only when no higher-order structural delta already explained it)
    if not deltas and curr["plan_action"] != prev.get("plan_action"):
        sev = "MEDIUM" if curr["plan_action"] in ("LONG_SETUP", "SHORT_SETUP") else "INFO"
        deltas.append(
            {
                "change_type": "PLAN_SHIFT",
                "severity": sev,
                "level": "L3",
                "title": f"{sym} 交易计划状态更新 → {curr['plan_action_label']}",
                "summary": f"最新应对策略变更为「{curr['plan_action_label']}」。",
            }
        )

    # 5. Live pending Chanlun trigger entered <= 0.5% proximity watch zone
    prev_near_set = set(prev.get("pending_near_keys") or [])
    curr_near_items = curr.get("pending_near") or []
    fresh_near = [
        p
        for p in curr_near_items
        if f"{p['code']}@{round(float(p['trigger_price']), 2)}" not in prev_near_set
    ]
    if fresh_near and not deltas:
        top_p = min(fresh_near, key=lambda x: abs(float(x.get("abs_distance_pct") or 0.0)))
        trig_px = float(top_p["trigger_price"])
        dist_abs = float(top_p.get("abs_distance_pct") or 0.0)
        stop_ref = float(top_p.get("stop_ref") or 0.0)
        deltas.append(
            {
                "change_type": "PENDING_TRIGGER_NEAR",
                "severity": "MEDIUM",
                "level": "L3",
                "title": f"{sym} 临近{top_p['code']}触发价 ({trig_px:.2f})",
                "summary": (
                    f"{sym} 现价 ({curr.get('last_close')}) 距 {top_p.get('name', top_p['code'])} 触发位 "
                    f"{trig_px:.2f} 仅 {dist_abs:.2f}%，参考止损 {stop_ref:.2f}（{top_p.get('status_label_zh', '临近触发')}）。"
                ),
            }
        )

    return deltas


def _classify_delta(prev: Dict[str, Any], curr: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Determine the primary structural change between `prev` and `curr` snapshots."""
    deltas = _classify_deltas(prev, curr)
    return deltas[0] if deltas else None


MAX_TREND_RADAR_SYMBOLS = 24


def _insert_deduped_alert(
    db: Any,
    *,
    symbol: str,
    change_type: str,
    severity: str,
    title: str,
    summary: str,
    prev_state_label: Optional[str],
    new_state_label: str,
    fingerprint: str,
    dedupe_key: str,
) -> Optional[TrendAlertEvent]:
    """Insert `TrendAlertEvent` strictly at-most-once for `dedupe_key`; return None if duplicate."""
    existing = db.query(TrendAlertEvent).filter(TrendAlertEvent.dedupe_key == dedupe_key).first()
    if existing is not None:
        return None
    alert_obj = TrendAlertEvent(
        symbol=symbol,
        change_type=change_type,
        severity=severity,
        title=title[:256],
        summary=summary,
        prev_state_label=str(prev_state_label)[:128] if prev_state_label is not None else None,
        new_state_label=str(new_state_label)[:128],
        fingerprint=fingerprint[:64],
        dedupe_key=dedupe_key[:192],
        is_read=False,
        webhook_sent=False,
    )
    nested = db.begin_nested()
    try:
        db.add(alert_obj)
        db.flush()
        nested.commit()
        return alert_obj
    except IntegrityError:
        nested.rollback()
        return None


def process_opportunity_alert_event(
    *,
    symbol: str,
    strategy_version: str = DEFAULT_TREND_STRATEGY_VERSION,
    direction: str = "LONG",
    timeframe: str = "1d",
    session: str = "US",
    trigger_bar: str,
    rule_event_id: str,
    active: bool,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    change_type: Optional[str] = None,
    severity: str = "HIGH",
    fingerprint: Optional[str] = None,
    bar_closed: bool = True,
    dispatch_webhook: bool = False,
) -> Dict[str, Any]:
    """Deterministic A09 opportunity alert state machine with strict closed-bar & terminal-state guards.

    Guarantees:
    - Unclosed bars (`bar_closed=False`) emit ZERO alerts and never mutate state.
    - Repeated refreshes, restarts, or duplicate deliveries for the same active opportunity emit at most ONCE.
    - Invalidating/deactivating an active opportunity emits an explicit independent `OPPORTUNITY_INVALIDATED`
      event and transitions that opportunity to a terminal state.
    - Late/stale payloads NEVER revert a terminal state back to active.
    - A genuine second independent trigger after deactivation (new `trigger_bar` / `rule_event_id`) emits a
      fresh alert with a brand-new `dedupe_key`.
    """
    _ensure_trend_alert_schema()
    sym = str(symbol or "").strip().upper()
    dir_norm = str(direction or "LONG").strip().upper()
    tf_norm = str(timeframe or "1d").strip().lower()
    sess_norm = str(session or "US").strip().upper()
    ver_norm = str(strategy_version or DEFAULT_TREND_STRATEGY_VERSION).strip()
    bar_str = str(trigger_bar or "").strip()
    ev_id = str(rule_event_id or "EVENT").strip()

    if not bar_closed:
        return {
            "emitted": False,
            "reason": "UNCLOSED_BAR_IGNORED",
            "state": "IGNORED",
            "dedupe_key": None,
            "alert_id": None,
            "webhook_dispatched": False,
        }

    opp_id = build_opportunity_identity(
        symbol=sym,
        strategy_version=ver_norm,
        direction=dir_norm,
        timeframe=tf_norm,
        session=sess_norm,
        trigger_bar=bar_str,
        rule_event_id=ev_id,
    )
    event_kind = "TRIGGER" if active else "INVALIDATED"
    dedupe_key = build_alert_dedupe_key(
        symbol=sym,
        strategy_version=ver_norm,
        direction=dir_norm,
        timeframe=tf_norm,
        session=sess_norm,
        trigger_bar=bar_str,
        rule_event_id=ev_id,
        event_kind=event_kind,
    )
    scope = _scope_key(
        symbol=sym,
        strategy_version=ver_norm,
        direction=dir_norm,
        timeframe=tf_norm,
        session=sess_norm,
    )
    fp = (
        str(fingerprint)[:64]
        if fingerprint
        else hashlib.sha256(f"{opp_id}:{event_kind}".encode("utf-8")).hexdigest()[:24]
    )

    alert_created: Optional[Dict[str, Any]] = None
    reason = "EMITTED"
    final_state = "ACTIVE" if active else "INVALIDATED"
    webhook_dispatched = False

    db = database.SessionLocal()
    try:
        # 1. Hard DB dedupe check survives restarts even if state rows are reset
        existing_alert = (
            db.query(TrendAlertEvent).filter(TrendAlertEvent.dedupe_key == dedupe_key).first()
        )
        if existing_alert is not None:
            return {
                "emitted": False,
                "reason": "DUPLICATE_DEDUPE_KEY",
                "state": "ACTIVE" if active else "INVALIDATED",
                "dedupe_key": dedupe_key,
                "alert_id": existing_alert.id,
                "webhook_dispatched": False,
            }

        state_row = db.query(TrendMonitorState).filter_by(symbol=sym).first()
        if state_row is not None:
            try:
                state_blob = json.loads(state_row.state_json or "{}")
                if not isinstance(state_blob, dict):
                    state_blob = {}
            except json.JSONDecodeError:
                state_blob = {}
        else:
            state_blob = {}

        lifecycles = state_blob.setdefault("opportunity_lifecycles", {})
        entry_lc = lifecycles.get(scope) if isinstance(lifecycles.get(scope), dict) else {}
        terminal_keys: List[str] = list(entry_lc.get("terminal_keys") or [])
        terminal_set = set(terminal_keys)
        current_status = str(entry_lc.get("status") or "IDLE").upper()
        active_opp_id = str(entry_lc.get("active_opportunity_id") or "")
        last_invalidated_bar = str(entry_lc.get("last_invalidated_bar") or "")
        last_bar_seen = str(entry_lc.get("last_bar_seen") or "")

        incoming_bar_sort = _bar_key_sort_value(bar_str)
        last_inv_sort = _bar_key_sort_value(last_invalidated_bar)
        last_seen_sort = _bar_key_sort_value(last_bar_seen)

        if active:
            # Terminal-state & late/stale payload protection: NEVER revert terminal state to active!
            if opp_id in terminal_set:
                return {
                    "emitted": False,
                    "reason": "TERMINAL_STATE_IMMUTABLE",
                    "state": "INVALIDATED",
                    "dedupe_key": dedupe_key,
                    "alert_id": None,
                    "webhook_dispatched": False,
                }
            if last_inv_sort and incoming_bar_sort and incoming_bar_sort <= last_inv_sort:
                return {
                    "emitted": False,
                    "reason": "STALE_PAYLOAD_REJECTED",
                    "state": current_status if current_status == "INVALIDATED" else "INVALIDATED",
                    "dedupe_key": dedupe_key,
                    "alert_id": None,
                    "webhook_dispatched": False,
                }
            if current_status == "ACTIVE":
                if active_opp_id == opp_id or (
                    last_seen_sort and incoming_bar_sort and incoming_bar_sort <= last_seen_sort
                ):
                    return {
                        "emitted": False,
                        "reason": "ALREADY_ACTIVE",
                        "state": "ACTIVE",
                        "dedupe_key": dedupe_key,
                        "alert_id": None,
                        "webhook_dispatched": False,
                    }

            ct = change_type or ("NEW_BUY_POINT" if dir_norm in ("LONG", "UP") else "NEW_SELL_POINT")
            resolved_title = title or f"{sym} 机会触发（{dir_norm} · {tf_norm}）"
            resolved_summary = summary or f"{sym} 在闭合 K 线 {bar_str} 触发 {ev_id}（{ver_norm}）。"

            inserted = _insert_deduped_alert(
                db,
                symbol=sym,
                change_type=ct,
                severity=severity,
                title=resolved_title,
                summary=resolved_summary,
                prev_state_label=current_status,
                new_state_label="ACTIVE",
                fingerprint=fp,
                dedupe_key=dedupe_key,
            )
            if inserted is None:
                return {
                    "emitted": False,
                    "reason": "DUPLICATE_DEDUPE_KEY",
                    "state": "ACTIVE",
                    "dedupe_key": dedupe_key,
                    "alert_id": None,
                    "webhook_dispatched": False,
                }

            entry_lc["status"] = "ACTIVE"
            entry_lc["active_opportunity_id"] = opp_id
            entry_lc["active_trigger_bar"] = bar_str
            entry_lc["active_rule_event_id"] = ev_id
            entry_lc["last_bar_seen"] = (
                bar_str if (not last_seen_sort or incoming_bar_sort >= last_seen_sort) else last_bar_seen
            )
            entry_lc["terminal_keys"] = terminal_keys[-64:]
            lifecycles[scope] = entry_lc
            final_state = "ACTIVE"
            alert_created = {
                "id": inserted.id,
                "symbol": sym,
                "change_type": inserted.change_type,
                "severity": inserted.severity,
                "title": inserted.title,
                "summary": inserted.summary,
                "dedupe_key": inserted.dedupe_key,
                "state": "ACTIVE",
            }
        else:
            # Invalidation / deactivation -> emit explicit independent invalidation event & mark terminal
            target_opp_id = opp_id
            if opp_id in terminal_set and current_status == "INVALIDATED":
                return {
                    "emitted": False,
                    "reason": "ALREADY_INVALIDATED",
                    "state": "INVALIDATED",
                    "dedupe_key": dedupe_key,
                    "alert_id": None,
                    "webhook_dispatched": False,
                }
            if active_opp_id and active_opp_id not in terminal_set:
                terminal_keys.append(active_opp_id)
                terminal_set.add(active_opp_id)
            if target_opp_id not in terminal_set:
                terminal_keys.append(target_opp_id)
                terminal_set.add(target_opp_id)

            ct = change_type or "OPPORTUNITY_INVALIDATED"
            resolved_title = title or f"{sym} 机会失效退出（{dir_norm} · {tf_norm}）"
            resolved_summary = summary or f"{sym} 原机会在闭合 K 线 {bar_str} 失效退出，转入终态。"

            inserted = _insert_deduped_alert(
                db,
                symbol=sym,
                change_type=ct,
                severity=severity if severity in ("HIGH", "MEDIUM", "INFO") else "MEDIUM",
                title=resolved_title,
                summary=resolved_summary,
                prev_state_label=current_status,
                new_state_label="INVALIDATED",
                fingerprint=fp,
                dedupe_key=dedupe_key,
            )
            if inserted is None:
                return {
                    "emitted": False,
                    "reason": "DUPLICATE_DEDUPE_KEY",
                    "state": "INVALIDATED",
                    "dedupe_key": dedupe_key,
                    "alert_id": None,
                    "webhook_dispatched": False,
                }

            entry_lc["status"] = "INVALIDATED"
            entry_lc["active_opportunity_id"] = ""
            entry_lc["last_invalidated_bar"] = (
                bar_str if (not last_inv_sort or incoming_bar_sort >= last_inv_sort) else last_invalidated_bar
            )
            entry_lc["last_bar_seen"] = (
                bar_str if (not last_seen_sort or incoming_bar_sort >= last_seen_sort) else last_bar_seen
            )
            entry_lc["terminal_keys"] = terminal_keys[-64:]
            lifecycles[scope] = entry_lc
            final_state = "INVALIDATED"
            alert_created = {
                "id": inserted.id,
                "symbol": sym,
                "change_type": inserted.change_type,
                "severity": inserted.severity,
                "title": inserted.title,
                "summary": inserted.summary,
                "dedupe_key": inserted.dedupe_key,
                "state": "INVALIDATED",
            }

        if state_row is None:
            db.add(
                TrendMonitorState(
                    symbol=sym,
                    fingerprint=fp,
                    verdict="ACTIVE" if active else "INVALIDATED",
                    daily_stage=tf_norm,
                    latest_signal_key=ev_id if active else "",
                    zhongshu_relation=None,
                    plan_action=final_state,
                    state_json=json.dumps(state_blob, ensure_ascii=False),
                )
            )
        else:
            state_row.state_json = json.dumps(state_blob, ensure_ascii=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    if dispatch_webhook and alert_created is not None:
        webhook_cfg = _load_webhook_row()
        if bool(webhook_cfg.get("enabled")) and bool(webhook_cfg.get("url")):
            wh_res = dispatch_webhook_message(
                title=alert_created["title"],
                summary=alert_created["summary"],
                symbol=sym,
                change_type=alert_created["change_type"],
                dedupe_key=dedupe_key,
            )
            if wh_res.get("ok") and not wh_res.get("deduped"):
                webhook_dispatched = True
                db_upd = database.SessionLocal()
                try:
                    db_upd.query(TrendAlertEvent).filter_by(id=alert_created["id"]).update(
                        {"webhook_sent": True}, synchronize_session=False
                    )
                    db_upd.commit()
                finally:
                    db_upd.close()

    return {
        "emitted": alert_created is not None,
        "reason": reason,
        "state": final_state,
        "dedupe_key": dedupe_key,
        "alert_id": alert_created["id"] if alert_created else None,
        "alert": alert_created,
        "webhook_dispatched": webhook_dispatched,
    }


def scan_watchlist_trends(
    *,
    trigger_alerts: bool = True,
    force_refresh: bool = False,
    strategy_version: str = DEFAULT_TREND_STRATEGY_VERSION,
) -> Dict[str, Any]:
    """Scan priority personal watchlist symbols (capped at 24 for speed), return multi-TF radar, and emit delta-only alerts.

    - Strictly uses closed bars (`select_closed_bars`) so unclosed intraday ticks never flap fingerprints.
    - When `trigger_alerts=False` (used by read-only `GET /api/trend/watchlist/summary`), performs ZERO
      writes to `TrendMonitorState`, `TrendAlertEvent`, or `signal_ledger` and sends ZERO webhooks.
    - When `trigger_alerts=True`, enforces deterministic `dedupe_key`, terminal invalidation state,
      stale/late bar rejection, and idempotent webhook dispatch (A09).
    """
    _ensure_trend_alert_schema()
    wl = get_watchlist()["items"][:MAX_TREND_RADAR_SYMBOLS]
    webhook_cfg = _load_webhook_row() if trigger_alerts else {}
    webhook_enabled = bool(trigger_alerts and webhook_cfg.get("enabled") and webhook_cfg.get("url"))

    radar_items: List[Dict[str, Any]] = []
    computed_entries: List[Dict[str, Any]] = []
    new_alerts: List[Dict[str, Any]] = []

    # Phase 1: Perform all market data fetches and Chanlun analysis WITHOUT holding a DB transaction open.
    # Holding an outer SessionLocal open while gateway writes quotes/bars/health causes a SQLite self-deadlock.
    for item in wl:
        sym = item["canonical_symbol"]
        market = item["market"]
        ccy = item["currency"]
        try:
            resolve_symbol_identity(sym)
            quote = gateway.get_quote(sym, force_refresh=force_refresh)
            raw_bars_1d, prov_1d = gateway.get_trend_bars(sym, interval="1d", period="1y", force_refresh=force_refresh)
            bars_1d = select_closed_bars(raw_bars_1d, symbol=sym, market=market, interval="1d")
            unclosed_dropped = max(0, len(raw_bars_1d or []) - len(bars_1d))
            if len(bars_1d) < 10:
                radar_items.append(
                    {
                        "symbol": sym,
                        "name": quote.get("name") or sym,
                        "market": market,
                        "currency": ccy,
                        "available": False,
                        "verdict": "UNAVAILABLE",
                        "verdict_label": "样本不足",
                        "stance": "NEUTRAL",
                    }
                )
                continue

            closed_bar_key = _extract_closed_bar_key(bars_1d[-1])
            cl_1d = analyze_chanlun(bars_1d)
            stage_1d = classify_timeframe_stage("1d", cl_1d)
            precomputed_tfs: Dict[str, Dict[str, Any]] = {
                "1d": {"chanlun": cl_1d, "prov": prov_1d},
            }
            for aux_iv in ("1wk", "60m"):
                try:
                    raw_aux, prov_aux = gateway.get_trend_bars(sym, interval=aux_iv, force_refresh=force_refresh)
                    closed_aux = select_closed_bars(raw_aux, symbol=sym, market=market, interval=aux_iv)
                    precomputed_tfs[aux_iv] = {
                        "chanlun": analyze_chanlun(closed_aux),
                        "prov": prov_aux,
                    }
                except Exception:
                    pass
            resonance = build_multi_timeframe_resonance(
                sym,
                market,
                precomputed=precomputed_tfs,
                force_refresh=force_refresh,
            )
            plan = generate_structural_plan(
                symbol=sym,
                currency=ccy,
                primary_interval="1d",
                chanlun_data=cl_1d,
                stage=stage_1d,
                resonance=resonance,
                allow_short=False,
            )

            sigs = cl_1d["signals"]
            last_sig = sigs[-1] if (sigs and cl_1d["bars_count"] - 1 - sigs[-1]["bar_idx"] <= 5) else None
            fresh_2bar = sigs[-1] if (sigs and cl_1d["bars_count"] - 1 - sigs[-1]["bar_idx"] <= 2) else None
            sig_key = f"{last_sig['code']}@{last_sig['label']}" if last_sig else ""
            pending_near = [
                {
                    "code": p["code"],
                    "name": p["name"],
                    "side": p["side"],
                    "trigger_price": p["trigger_price"],
                    "distance_pct": p["distance_pct"],
                    "abs_distance_pct": p["abs_distance_pct"],
                    "stop_ref": p["stop_ref"],
                    "status_label_zh": p["status_label_zh"],
                    "zhongshu_label": p.get("zhongshu_label"),
                }
                for p in (cl_1d.get("pending") or [])
                if p.get("is_near")
            ]
            pending_near_keys = sorted(
                f"{p['code']}@{round(float(p['trigger_price']), 2)}" for p in pending_near
            )

            snapshot = {
                "symbol": sym,
                "name": quote.get("name") or sym,
                "market": market,
                "currency": ccy,
                "available": True,
                "closed_bar_key": closed_bar_key,
                "unclosed_bars_dropped": unclosed_dropped,
                "strategy_version": strategy_version,
                "last_close": stage_1d["last_close"],
                "verdict": resonance["verdict"],
                "verdict_label": resonance["verdict_label"],
                "stance": resonance["stance"],
                "confidence": resonance["confidence"],
                "levels_summary": resonance["summary"],
                "levels": [
                    {
                        "interval": lv["interval"],
                        "interval_label": lv["interval_label"],
                        "stance": lv["stance"],
                        "stage_label": lv["stage_label"],
                    }
                    for lv in resonance["levels"]
                    if lv.get("available")
                ],
                "daily_stage_code": stage_1d["stage_code"],
                "daily_stage_label": stage_1d["stage_label"],
                "zhongshu_relation": stage_1d["zhongshu_relation"],
                "latest_signal": last_sig,
                "latest_signal_key": sig_key,
                "pending_near": pending_near,
                "pending_near_keys": pending_near_keys,
                "plan_action": plan["action"],
                "plan_action_label": plan["action_label"],
                "entry_zone": plan["entry_zone"],
                "stop_loss": plan["stop_loss"],
                "target_1": plan["target_1"],
            }
            fp = _compute_fingerprint(snapshot)
            snapshot["fingerprint"] = fp
            radar_items.append(snapshot)
            computed_entries.append(
                {
                    "symbol": sym,
                    "snapshot": snapshot,
                    "fingerprint": fp,
                    "sig_key": sig_key,
                    "fresh_2bar": fresh_2bar,
                    "closed_bar_key": closed_bar_key,
                }
            )
        except (InvalidSymbolError, Exception) as exc:
            logger.warning("Trend watchlist scan failed for %s: %s", sym, exc)
            radar_items.append(
                {
                    "symbol": sym,
                    "name": sym,
                    "market": market,
                    "currency": ccy,
                    "available": False,
                    "verdict": "UNAVAILABLE",
                    "verdict_label": "暂不可用",
                    "stance": "NEUTRAL",
                }
            )

    # Phase 2: Short, fast DB transaction. Read-only when `trigger_alerts=False`!
    pending_ledger_writes: List[Dict[str, Any]] = []
    pending_dispatches: List[Dict[str, Any]] = []
    db = database.SessionLocal()
    try:
        if not trigger_alerts:
            unread_total = db.query(TrendAlertEvent).filter_by(is_read=False).count()
            return {
                "scanned_at": datetime.now(timezone.utc).isoformat(),
                "count": len(radar_items),
                "new_alerts_count": 0,
                "unread_alerts_count": unread_total,
                "new_alerts": [],
                "items": radar_items,
            }

        existing_states = {
            r.symbol: r for r in db.query(TrendMonitorState).all()
        }

        for entry in computed_entries:
            sym = entry["symbol"]
            snapshot = entry["snapshot"]
            fp = entry["fingerprint"]
            sig_key = entry["sig_key"]
            fresh_2bar = entry["fresh_2bar"]
            closed_bar_key = entry["closed_bar_key"]
            curr_bar_sort = _bar_key_sort_value(closed_bar_key)
            curr_dir = _snapshot_direction(snapshot)
            curr_active = _snapshot_is_active_opportunity(snapshot)
            sess_str = str(snapshot.get("market") or "us_equity").upper()

            prev_row = existing_states.get(sym)
            if prev_row is None:
                state_to_save = dict(snapshot)
                state_to_save["opportunity_state"] = "ACTIVE" if (fresh_2bar or curr_active) else "IDLE"
                if fresh_2bar:
                    is_buy = fresh_2bar["side"] == "BUY"
                    ct = "NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT"
                    ev_dir = "LONG" if is_buy else "SHORT"
                    rule_ev = f"{ct}:{fresh_2bar.get('code') or ''}:{fp[:12]}"
                    opp_id = build_opportunity_identity(
                        symbol=sym,
                        strategy_version=strategy_version,
                        direction=ev_dir,
                        timeframe="1d",
                        session=sess_str,
                        trigger_bar=closed_bar_key,
                        rule_event_id=rule_ev,
                    )
                    state_to_save["active_opportunity"] = {
                        "opportunity_id": opp_id,
                        "direction": ev_dir,
                        "trigger_bar": closed_bar_key,
                        "rule_event_id": rule_ev,
                        "change_type": ct,
                    }
                    state_to_save["terminal_opportunity_keys"] = []
                elif curr_active:
                    rule_ev = f"BASELINE:{snapshot['zhongshu_relation']}:{fp[:12]}"
                    state_to_save["active_opportunity"] = {
                        "opportunity_id": build_opportunity_identity(
                            symbol=sym,
                            strategy_version=strategy_version,
                            direction=curr_dir,
                            timeframe="1d",
                            session=sess_str,
                            trigger_bar=closed_bar_key,
                            rule_event_id=rule_ev,
                        ),
                        "direction": curr_dir,
                        "trigger_bar": closed_bar_key,
                        "rule_event_id": rule_ev,
                        "change_type": snapshot["plan_action"],
                    }
                    state_to_save["terminal_opportunity_keys"] = []
                else:
                    state_to_save["active_opportunity"] = None
                    state_to_save["terminal_opportunity_keys"] = []

                db.add(
                    TrendMonitorState(
                        symbol=sym,
                        fingerprint=fp,
                        verdict=snapshot["verdict"],
                        daily_stage=snapshot["daily_stage_code"],
                        latest_signal_key=sig_key,
                        zhongshu_relation=snapshot["zhongshu_relation"],
                        plan_action=snapshot["plan_action"],
                        state_json=json.dumps(state_to_save, ensure_ascii=False),
                    )
                )
                if fresh_2bar:
                    is_buy = fresh_2bar["side"] == "BUY"
                    ct = "NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT"
                    lvl = "L2" if is_buy else "L1"
                    ev_dir = "LONG" if is_buy else "SHORT"
                    rule_ev = f"{ct}:{fresh_2bar.get('code') or ''}:{fp[:12]}"
                    dkey = build_alert_dedupe_key(
                        symbol=sym,
                        strategy_version=strategy_version,
                        direction=ev_dir,
                        timeframe="1d",
                        session=sess_str,
                        trigger_bar=closed_bar_key,
                        rule_event_id=rule_ev,
                        event_kind="TRIGGER",
                    )
                    alert_obj = _insert_deduped_alert(
                        db,
                        symbol=sym,
                        change_type=ct,
                        severity="HIGH",
                        title=f"{sym} 近端确认{fresh_2bar['name']}",
                        summary=fresh_2bar["reason"],
                        prev_state_label="首次纳入监测",
                        new_state_label=snapshot["daily_stage_label"],
                        fingerprint=fp,
                        dedupe_key=dkey,
                    )
                    if alert_obj is not None:
                        new_alerts.append(
                            {
                                "id": alert_obj.id,
                                "symbol": sym,
                                "change_type": alert_obj.change_type,
                                "severity": alert_obj.severity,
                                "level": lvl,
                                "title": alert_obj.title,
                                "summary": alert_obj.summary,
                                "new_state_label": alert_obj.new_state_label,
                                "dedupe_key": alert_obj.dedupe_key,
                                "snapshot": snapshot,
                            }
                        )
                        pending_ledger_writes.append(
                            {
                                "dedupe_key": dkey,
                                "signal_type": ct,
                                "direction": "LONG" if is_buy else "BEAR_DEFENSE",
                                "symbol": sym,
                                "market": snapshot.get("market") or "us_equity",
                                "title": alert_obj.title,
                                "entry_price": float(snapshot.get("last_close") or 0.0),
                                "p_pred": snapshot.get("confidence"),
                                "stop_loss_price": snapshot.get("stop_loss") if is_buy else None,
                                "target_1_price": snapshot.get("target_1") if is_buy else None,
                            }
                        )
                continue

            try:
                prev_snap = json.loads(prev_row.state_json or "{}")
                if not isinstance(prev_snap, dict):
                    prev_snap = {}
            except json.JSONDecodeError:
                prev_snap = {}

            prev_bar_key = str(prev_snap.get("closed_bar_key") or "")
            prev_bar_sort = _bar_key_sort_value(prev_bar_key)
            prev_opp_state = str(prev_snap.get("opportunity_state") or "IDLE").upper()
            prev_active_opp = (
                prev_snap.get("active_opportunity")
                if isinstance(prev_snap.get("active_opportunity"), dict)
                else None
            )
            terminal_keys: List[str] = list(prev_snap.get("terminal_opportunity_keys") or [])
            terminal_set = set(terminal_keys)
            last_inv_bar = str(prev_snap.get("last_invalidated_bar") or "")
            last_inv_sort = _bar_key_sort_value(last_inv_bar)

            # A09 Late/stale bar guard: NEVER process older closed bars or revert terminal state!
            if prev_bar_sort and curr_bar_sort and curr_bar_sort < prev_bar_sort:
                continue

            if prev_row.fingerprint == fp:
                # Same structural fingerprint -> update closed_bar_key watermark only, emit 0 alerts
                if curr_bar_sort > prev_bar_sort:
                    prev_snap["closed_bar_key"] = closed_bar_key
                    prev_row.state_json = json.dumps(prev_snap, ensure_ascii=False)
                continue

            # If previously terminal (INVALIDATED) and incoming bar is NOT strictly newer than invalidation bar,
            # reject attempts to reopen an active opportunity from stale/same-bar replay!
            if (
                prev_opp_state == "INVALIDATED"
                and curr_active
                and last_inv_sort
                and curr_bar_sort
                and curr_bar_sort <= last_inv_sort
            ):
                continue

            deltas = _classify_deltas(prev_snap, snapshot)
            prev_label = prev_snap.get("verdict_label") or prev_row.verdict

            # Check explicit active opportunity invalidation / deactivation
            emitted_invalidation = False
            next_opp_state = prev_opp_state
            next_active_opp = prev_active_opp
            next_last_inv_bar = last_inv_bar

            if prev_opp_state == "ACTIVE" and prev_active_opp is not None:
                prev_active_dir = str(prev_active_opp.get("direction") or "LONG").upper()
                still_valid_same_dir = curr_active and (curr_dir == prev_active_dir)
                if not still_valid_same_dir:
                    inv_opp_id = str(prev_active_opp.get("opportunity_id") or "")
                    if inv_opp_id and inv_opp_id not in terminal_set:
                        terminal_keys.append(inv_opp_id)
                        terminal_set.add(inv_opp_id)
                    inv_dkey = build_alert_dedupe_key(
                        symbol=sym,
                        strategy_version=strategy_version,
                        direction=prev_active_dir,
                        timeframe="1d",
                        session=sess_str,
                        trigger_bar=str(prev_active_opp.get("trigger_bar") or prev_bar_key),
                        rule_event_id=str(prev_active_opp.get("rule_event_id") or "ACTIVE_OPP"),
                        event_kind="INVALIDATED",
                    )
                    inv_alert = _insert_deduped_alert(
                        db,
                        symbol=sym,
                        change_type="OPPORTUNITY_INVALIDATED",
                        severity="MEDIUM",
                        title=f"{sym} 原机会失效退出 → {snapshot['daily_stage_label']}",
                        summary=(
                            f"{sym} 原 {prev_active_dir} 结构机会在闭合 K 线 {closed_bar_key} 失效"
                            f"（当前状态：{snapshot['verdict_label']} / {snapshot['plan_action_label']}），转入终态。"
                        ),
                        prev_state_label=str(prev_label)[:120],
                        new_state_label="INVALIDATED",
                        fingerprint=fp,
                        dedupe_key=inv_dkey,
                    )
                    emitted_invalidation = True
                    next_opp_state = "INVALIDATED"
                    next_active_opp = None
                    next_last_inv_bar = closed_bar_key
                    if inv_alert is not None:
                        new_alerts.append(
                            {
                                "id": inv_alert.id,
                                "symbol": sym,
                                "change_type": "OPPORTUNITY_INVALIDATED",
                                "severity": inv_alert.severity,
                                "level": "L2",
                                "title": inv_alert.title,
                                "summary": inv_alert.summary,
                                "new_state_label": inv_alert.new_state_label,
                                "dedupe_key": inv_alert.dedupe_key,
                                "snapshot": snapshot,
                            }
                        )
                        pending_dispatches.append(
                            {
                                "alert_id": inv_alert.id,
                                "symbol": sym,
                                "change_type": "OPPORTUNITY_INVALIDATED",
                                "level": "L2",
                                "title": inv_alert.title,
                                "summary": inv_alert.summary,
                                "snapshot": snapshot,
                                "fp": fp,
                                "dedupe_key": inv_dkey,
                            }
                        )

            for delta in deltas:
                ct = delta["change_type"]
                if emitted_invalidation and ct in ("PLAN_SHIFT", "RESONANCE_FLIP") and not curr_active:
                    continue
                lvl = delta.get("level") or trend_alert_level(ct, delta["severity"], snapshot.get("stance"))
                is_long_delta = ct in ("NEW_BUY_POINT", "ZHONGSHU_BREAKOUT") or (
                    ct == "RESONANCE_FLIP" and snapshot.get("stance") == "BULLISH"
                )
                delta_dir = "LONG" if is_long_delta else ("SHORT" if curr_dir == "SHORT" else curr_dir)
                rule_ev = f"{ct}:{sig_key or snapshot['zhongshu_relation']}:{fp[:12]}"
                opp_id = build_opportunity_identity(
                    symbol=sym,
                    strategy_version=strategy_version,
                    direction=delta_dir,
                    timeframe="1d",
                    session=sess_str,
                    trigger_bar=closed_bar_key,
                    rule_event_id=rule_ev,
                )
                if opp_id in terminal_set:
                    continue
                dkey = build_alert_dedupe_key(
                    symbol=sym,
                    strategy_version=strategy_version,
                    direction=delta_dir,
                    timeframe="1d",
                    session=sess_str,
                    trigger_bar=closed_bar_key,
                    rule_event_id=rule_ev,
                    event_kind="TRIGGER",
                )
                alert_obj = _insert_deduped_alert(
                    db,
                    symbol=sym,
                    change_type=ct,
                    severity=delta["severity"],
                    title=delta["title"],
                    summary=delta["summary"],
                    prev_state_label=str(prev_label)[:120],
                    new_state_label=snapshot["verdict_label"][:120],
                    fingerprint=fp,
                    dedupe_key=dkey,
                )
                if alert_obj is None:
                    continue

                if ct in ("NEW_BUY_POINT", "NEW_SELL_POINT", "ZHONGSHU_BREAKOUT", "ZHONGSHU_BREAKDOWN") or curr_active:
                    next_opp_state = "ACTIVE"
                    next_active_opp = {
                        "opportunity_id": opp_id,
                        "direction": delta_dir,
                        "trigger_bar": closed_bar_key,
                        "rule_event_id": rule_ev,
                        "change_type": ct,
                    }

                new_alerts.append(
                    {
                        "id": alert_obj.id,
                        "symbol": sym,
                        "change_type": ct,
                        "severity": delta["severity"],
                        "level": lvl,
                        "title": delta["title"],
                        "summary": delta["summary"],
                        "new_state_label": alert_obj.new_state_label,
                        "dedupe_key": alert_obj.dedupe_key,
                        "snapshot": snapshot,
                    }
                )
                if delta["severity"] in ("HIGH", "MEDIUM"):
                    pending_dispatches.append(
                        {
                            "alert_id": alert_obj.id,
                            "symbol": sym,
                            "change_type": ct,
                            "level": lvl,
                            "title": delta["title"],
                            "summary": delta["summary"],
                            "snapshot": snapshot,
                            "fp": fp,
                            "dedupe_key": dkey,
                        }
                    )
                if ct != "PENDING_TRIGGER_NEAR":
                    pending_ledger_writes.append(
                        {
                            "dedupe_key": dkey,
                            "signal_type": ct,
                            "direction": "LONG" if is_long_delta else "BEAR_DEFENSE",
                            "symbol": sym,
                            "market": snapshot.get("market") or "us_equity",
                            "title": delta["title"],
                            "entry_price": float(snapshot.get("last_close") or 0.0),
                            "p_pred": snapshot.get("confidence"),
                            "stop_loss_price": snapshot.get("stop_loss") if is_long_delta else None,
                            "target_1_price": snapshot.get("target_1") if is_long_delta else None,
                        }
                    )

            state_to_save = dict(snapshot)
            state_to_save["opportunity_state"] = next_opp_state
            state_to_save["active_opportunity"] = next_active_opp
            state_to_save["terminal_opportunity_keys"] = terminal_keys[-64:]
            if next_last_inv_bar:
                state_to_save["last_invalidated_bar"] = next_last_inv_bar
            if isinstance(prev_snap.get("opportunity_lifecycles"), dict):
                state_to_save["opportunity_lifecycles"] = prev_snap["opportunity_lifecycles"]

            prev_row.fingerprint = fp
            prev_row.verdict = snapshot["verdict"]
            prev_row.daily_stage = snapshot["daily_stage_code"]
            prev_row.latest_signal_key = sig_key
            prev_row.zhongshu_relation = snapshot["zhongshu_relation"]
            prev_row.plan_action = snapshot["plan_action"]
            prev_row.state_json = json.dumps(state_to_save, ensure_ascii=False)

        db.commit()
        unread_total = db.query(TrendAlertEvent).filter_by(is_read=False).count()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # Phase 3 (Outbox — strictly AFTER DB commit so zero SQLite lock contention & zero duplicate push on rollback)
    for lw in pending_ledger_writes:
        try:
            from services.signal_ledger import record_signal_event

            record_signal_event(
                dedupe_key=lw["dedupe_key"],
                source="TREND_ALERT",
                signal_type=lw["signal_type"],
                direction=lw["direction"],
                symbol=lw["symbol"],
                market=lw["market"],
                title=lw["title"],
                entry_price=lw["entry_price"],
                p_pred=lw["p_pred"],
                stop_loss_price=lw["stop_loss_price"],
                target_1_price=lw["target_1_price"],
            )
        except Exception as exc:
            logger.debug("Signal ledger write skipped for trend %s: %s", lw["symbol"], exc)

    sent_ids: List[int] = []
    for pd in pending_dispatches:
        snap = pd["snapshot"]
        extra_lines = []
        if snap.get("last_close"):
            extra_lines.append(f"参考价：{snap['last_close']}")
        if snap.get("entry_zone"):
            ez = snap["entry_zone"]
            extra_lines.append(f"参考入场区间：{ez[0]}–{ez[1]}")
        if snap.get("stop_loss"):
            extra_lines.append(f"止损参考：{snap['stop_loss']}")
        if snap.get("target_1"):
            extra_lines.append(f"第一目标：{snap['target_1']}")
        enriched_summary = pd["summary"] + ("\n" + " | ".join(extra_lines) if extra_lines else "")

        if webhook_enabled:
            wh_res = dispatch_webhook_message(
                title=pd["title"],
                summary=enriched_summary,
                symbol=pd["symbol"],
                change_type=pd["change_type"],
                dedupe_key=pd.get("dedupe_key"),
            )
            if wh_res.get("ok") and not wh_res.get("deduped"):
                sent_ids.append(pd["alert_id"])

        try:
            from sentinel.notify import dispatch_unified_notification

            dispatch_unified_notification(
                event_category="TREND_ALERT",
                level=pd["level"],
                symbol=pd["symbol"],
                title=pd["title"],
                text_body=enriched_summary,
                dedupe_base=str(pd.get("dedupe_key") or f"TREND:{pd['symbol']}:{pd['change_type']}:{pd['fp'][:12]}"),
                channels=["email", "pushplus", "telegram", "bark", "discord"],
            )
        except Exception as exc:
            logger.debug("Unified trend notify skipped for %s: %s", pd["symbol"], exc)

    if sent_ids:
        db = database.SessionLocal()
        try:
            db.query(TrendAlertEvent).filter(TrendAlertEvent.id.in_(sent_ids)).update(
                {"webhook_sent": True}, synchronize_session=False
            )
            db.commit()
        finally:
            db.close()

    # Strip internal snapshot from returned new_alerts list to preserve lean API schema
    clean_alerts = [{k: v for k, v in a.items() if k != "snapshot"} for a in new_alerts]
    new_alerts = clean_alerts

    return {
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "count": len(radar_items),
        "new_alerts_count": len(new_alerts),
        "unread_alerts_count": unread_total,
        "new_alerts": new_alerts,
        "items": radar_items,
    }


def list_trend_alerts(unread_only: bool = False, limit: int = 40) -> Dict[str, Any]:
    _ensure_trend_alert_schema()
    clamped = max(1, min(100, int(limit)))
    db = database.SessionLocal()
    try:
        unread_count = db.query(TrendAlertEvent).filter_by(is_read=False).count()
        q = db.query(TrendAlertEvent)
        if unread_only:
            q = q.filter_by(is_read=False)
        rows = q.order_by(TrendAlertEvent.created_at.desc(), TrendAlertEvent.id.desc()).limit(clamped).all()
        items = [
            {
                "id": r.id,
                "symbol": r.symbol,
                "change_type": r.change_type,
                "severity": r.severity,
                "title": r.title,
                "summary": r.summary,
                "prev_state_label": r.prev_state_label,
                "new_state_label": r.new_state_label,
                "dedupe_key": r.dedupe_key,
                "is_read": bool(r.is_read),
                "webhook_sent": bool(r.webhook_sent),
                "created_at": r.created_at.replace(tzinfo=timezone.utc).isoformat()
                if r.created_at
                else datetime.now(timezone.utc).isoformat(),
            }
            for r in rows
        ]
        return {
            "unread_count": unread_count,
            "count": len(items),
            "items": items,
        }
    finally:
        db.close()


def mark_trend_alerts_read(alert_id: Optional[int] = None, mark_all: bool = False) -> Dict[str, Any]:
    _ensure_trend_alert_schema()
    db = database.SessionLocal()
    try:
        if mark_all:
            updated = db.query(TrendAlertEvent).filter_by(is_read=False).update({"is_read": True})
        elif alert_id is not None:
            updated = db.query(TrendAlertEvent).filter_by(id=int(alert_id)).update({"is_read": True})
        else:
            updated = 0
        db.commit()
        unread_count = db.query(TrendAlertEvent).filter_by(is_read=False).count()
        return {"updated": updated, "unread_count": unread_count}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
