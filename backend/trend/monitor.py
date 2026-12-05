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
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from database import SessionLocal, ensure_trend_tables
from intelligence.workbench_service import get_watchlist
from models.setting import AppSetting
from models.trend import TrendAlertEvent, TrendMonitorState
from research.service import sanitize_llm_error
from sentinel.delivery_status import (
    DELIVERED,
    FAILED,
    NOT_CONFIGURED,
    PROVIDER_ACCEPTED,
)
from sentinel.provider_responses import validate_saved_webhook
from trend.chanlun import analyze_chanlun
from trend.planner import classify_timeframe_stage, generate_structural_plan
from trend.service import build_multi_timeframe_resonance
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

logger = logging.getLogger(__name__)

WEBHOOK_SETTING_KEY = "trend_webhook_config"
SUPPORTED_WEBHOOK_PROVIDERS = ("feishu", "dingtalk", "bark", "telegram", "generic_json")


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
    ensure_trend_tables()
    db = SessionLocal()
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

    ensure_trend_tables()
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

    db = SessionLocal()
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
) -> Dict[str, Any]:
    """Send a notification to Feishu / DingTalk / Bark / Telegram / Generic JSON webhook."""
    from security.url_guard import UnsafeOutboundUrlError, validate_outbound_url

    saved = _load_webhook_row()
    cfg = {**saved, **(override_cfg or {})}
    url = str(cfg.get("url") or saved.get("url") or "").strip()
    provider = str(cfg.get("provider") or "feishu").strip().lower()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    if not url:
        message = "尚未配置 Webhook URL。"
        return {
            "ok": False,
            "provider": provider,
            "status": NOT_CONFIGURED,
            "delivery_stage": NOT_CONFIGURED,
            "message_id": None,
            "error": message,
            "message": message,
        }
    try:
        url = validate_outbound_url(url, label="Webhook 推送地址")
    except UnsafeOutboundUrlError as exc:
        message = str(exc)
        return {
            "ok": False,
            "provider": provider,
            "status": FAILED,
            "delivery_stage": FAILED,
            "message_id": None,
            "error": message,
            "message": message,
        }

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
        acceptance = validate_saved_webhook(provider, resp)
        accepted = acceptance.status in (PROVIDER_ACCEPTED, DELIVERED)
        error = None
        if not accepted:
            error = sanitize_llm_error(
                acceptance.error or "供应商响应未确认受理",
                url,
            )
        return {
            "ok": accepted,
            "provider": provider,
            "status": acceptance.status,
            "delivery_stage": acceptance.status,
            "message_id": acceptance.message_id if accepted else None,
            "error": error,
            "message": (
                f"推送成功（{provider} HTTP {resp.status_code}）。"
                if accepted
                else f"Webhook 响应未确认受理（{provider} HTTP {resp.status_code}）：{error}"
            ),
        }
    except Exception as exc:
        safe_err = sanitize_llm_error(f"{type(exc).__name__}", url)
        message = f"推送失败：{safe_err}"
        return {
            "ok": False,
            "provider": provider,
            "status": FAILED,
            "delivery_stage": FAILED,
            "message_id": None,
            "error": message,
            "message": message,
        }


def _webhook_delivery_accepted(result: Dict[str, Any]) -> bool:
    """Only explicit provider acceptance/delivery may mark an alert as webhook-sent."""
    return str(result.get("status") or "").strip().upper() in (
        PROVIDER_ACCEPTED,
        DELIVERED,
    )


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


def scan_watchlist_trends(
    *,
    trigger_alerts: bool = True,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Scan priority personal watchlist symbols (capped at 24 for speed), return multi-TF radar, and emit delta-only alerts."""
    ensure_trend_tables()
    wl = get_watchlist()["items"][:MAX_TREND_RADAR_SYMBOLS]
    webhook_cfg = _load_webhook_row()
    webhook_enabled = bool(webhook_cfg.get("enabled")) and bool(webhook_cfg.get("url"))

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
            bars_1d, prov_1d = gateway.get_trend_bars(sym, interval="1d", period="1y", force_refresh=force_refresh)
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

            cl_1d = analyze_chanlun(bars_1d)
            stage_1d = classify_timeframe_stage("1d", cl_1d)
            resonance = build_multi_timeframe_resonance(
                sym,
                market,
                precomputed={"1d": {"chanlun": cl_1d, "prov": prov_1d}},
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

    # Phase 2: Short, fast DB transaction to persist state deltas and alert rows.
    pending_ledger_writes: List[Dict[str, Any]] = []
    pending_dispatches: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        existing_states = {
            r.symbol: r for r in db.query(TrendMonitorState).all()
        }

        if trigger_alerts:
            for entry in computed_entries:
                sym = entry["symbol"]
                snapshot = entry["snapshot"]
                fp = entry["fingerprint"]
                sig_key = entry["sig_key"]
                fresh_2bar = entry["fresh_2bar"]

                prev_row = existing_states.get(sym)
                if prev_row is None:
                    # Baseline registration: persist state; only alert if an actionable fresh signal is on the last 2 bars
                    db.add(
                        TrendMonitorState(
                            symbol=sym,
                            fingerprint=fp,
                            verdict=snapshot["verdict"],
                            daily_stage=snapshot["daily_stage_code"],
                            latest_signal_key=sig_key,
                            zhongshu_relation=snapshot["zhongshu_relation"],
                            plan_action=snapshot["plan_action"],
                            state_json=json.dumps(snapshot, ensure_ascii=False),
                        )
                    )
                    if fresh_2bar:
                        is_buy = fresh_2bar["side"] == "BUY"
                        ct = "NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT"
                        lvl = "L2" if is_buy else "L1"
                        alert_obj = TrendAlertEvent(
                            symbol=sym,
                            change_type=ct,
                            severity="HIGH",
                            title=f"{sym} 近端确认{fresh_2bar['name']}",
                            summary=fresh_2bar["reason"],
                            prev_state_label="首次纳入监测",
                            new_state_label=snapshot["daily_stage_label"],
                            fingerprint=fp,
                            is_read=False,
                            webhook_sent=False,
                        )
                        db.add(alert_obj)
                        db.flush()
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
                                "snapshot": snapshot,
                            }
                        )
                        pending_ledger_writes.append(
                            {
                                "dedupe_key": f"trend:{sym}:{ct}:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}:{fp[:12]}",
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
                elif prev_row.fingerprint != fp:
                    try:
                        prev_snap = json.loads(prev_row.state_json or "{}")
                    except json.JSONDecodeError:
                        prev_snap = {}

                    deltas = _classify_deltas(prev_snap, snapshot)
                    prev_label = prev_snap.get("verdict_label") or prev_row.verdict
                    prev_row.fingerprint = fp
                    prev_row.verdict = snapshot["verdict"]
                    prev_row.daily_stage = snapshot["daily_stage_code"]
                    prev_row.latest_signal_key = sig_key
                    prev_row.zhongshu_relation = snapshot["zhongshu_relation"]
                    prev_row.plan_action = snapshot["plan_action"]
                    prev_row.state_json = json.dumps(snapshot, ensure_ascii=False)

                    for delta in deltas:
                        ct = delta["change_type"]
                        lvl = delta.get("level") or trend_alert_level(ct, delta["severity"], snapshot.get("stance"))
                        alert_obj = TrendAlertEvent(
                            symbol=sym,
                            change_type=ct,
                            severity=delta["severity"],
                            title=delta["title"],
                            summary=delta["summary"],
                            prev_state_label=str(prev_label)[:120],
                            new_state_label=snapshot["verdict_label"][:120],
                            fingerprint=fp,
                            is_read=False,
                            webhook_sent=False,
                        )
                        db.add(alert_obj)
                        db.flush()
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
                                }
                            )
                        if ct != "PENDING_TRIGGER_NEAR":
                            is_long_delta = ct in ("NEW_BUY_POINT", "ZHONGSHU_BREAKOUT") or (
                                ct == "RESONANCE_FLIP" and snapshot.get("stance") == "BULLISH"
                            )
                            pending_ledger_writes.append(
                                {
                                    "dedupe_key": f"trend:{sym}:{ct}:{datetime.now(timezone.utc).strftime('%Y-%m-%d')}:{fp[:12]}",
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
            )
            if _webhook_delivery_accepted(wh_res):
                sent_ids.append(pd["alert_id"])

        try:
            from sentinel.notify import dispatch_unified_notification

            dispatch_unified_notification(
                event_category="TREND_ALERT",
                level=pd["level"],
                symbol=pd["symbol"],
                title=pd["title"],
                text_body=enriched_summary,
                dedupe_base=f"TREND:{pd['symbol']}:{pd['change_type']}:{pd['fp'][:12]}",
                channels=["email", "pushplus", "telegram", "bark", "discord"],
            )
        except Exception as exc:
            logger.debug("Unified trend notify skipped for %s: %s", pd["symbol"], exc)

    if sent_ids:
        db = SessionLocal()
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
    ensure_trend_tables()
    clamped = max(1, min(100, int(limit)))
    db = SessionLocal()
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
    ensure_trend_tables()
    db = SessionLocal()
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
