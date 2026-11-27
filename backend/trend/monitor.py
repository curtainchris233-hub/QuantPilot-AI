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
        final_url = raw_url.strip()
        if not final_url.startswith(("http://", "https://")):
            raise ValueError("Webhook URL must start with http:// or https://")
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

    now_iso = datetime.now(timezone.utc).isoformat()
    record = {
        "enabled": enabled,
        "provider": provider,
        "url": final_url,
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
    saved = _load_webhook_row()
    cfg = {**saved, **(override_cfg or {})}
    url = str(cfg.get("url") or saved.get("url") or "").strip()
    provider = str(cfg.get("provider") or "feishu").strip().lower()
    chat_id = str(cfg.get("telegram_chat_id") or "").strip()

    if not url:
        return {"ok": False, "provider": provider, "message": "尚未配置 Webhook URL。"}
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "provider": provider, "message": "Webhook URL 必须以 http:// 或 https:// 开头。"}

    full_text = f"【QuantPilot 趋势异动】{title}\n{summary}"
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
            "event": "quantpilot.trend_delta",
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
    except Exception as exc:  # noqa: BLE001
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


def _classify_delta(prev: Dict[str, Any], curr: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Determine the primary structural change between `prev` and `curr` snapshots."""
    sym = curr["symbol"]
    # 1. Fresh Chanlun Buy/Sell Point appeared
    if curr["latest_signal_key"] and curr["latest_signal_key"] != prev.get("latest_signal_key"):
        sig = curr.get("latest_signal") or {}
        code = sig.get("code") or ""
        is_buy = sig.get("side") == "BUY"
        return {
            "change_type": "NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT",
            "severity": "HIGH",
            "title": f"{sym} 出现日线新{sig.get('name', code)}",
            "summary": sig.get("reason") or f"{sym} 在 {sig.get('label')} 确认 {code} 结构信号，当前判定：{curr['verdict_label']}。",
        }

    # 2. Zhongshu breakout / breakdown
    prev_zs = prev.get("zhongshu_relation")
    curr_zs = curr.get("zhongshu_relation")
    if curr_zs != prev_zs:
        if curr_zs == "ABOVE_ZG":
            return {
                "change_type": "ZHONGSHU_BREAKOUT",
                "severity": "HIGH",
                "title": f"{sym} 向上突破日线中枢上沿 ZG",
                "summary": f"{sym} 收盘 ({curr['last_close']}) 站上日线中枢上沿，由「{prev.get('daily_stage_label', prev_zs)}」转为「{curr['daily_stage_label']}」。",
            }
        if curr_zs == "BELOW_ZD":
            return {
                "change_type": "ZHONGSHU_BREAKDOWN",
                "severity": "HIGH",
                "title": f"{sym} 跌破日线中枢下沿 ZD",
                "summary": f"{sym} 收盘 ({curr['last_close']}) 失守日线中枢下沿，结构转弱为「{curr['daily_stage_label']}」，注意防守。",
            }

    # 3. Multi-timeframe resonance flip
    if curr["verdict"] != prev.get("verdict"):
        sev = "HIGH" if curr["verdict"] in ("STRONG_BULL", "STRONG_BEAR") else "MEDIUM"
        return {
            "change_type": "RESONANCE_FLIP",
            "severity": sev,
            "title": f"{sym} 多周期共振切换 → {curr['verdict_label']}",
            "summary": f"多周期态势由「{prev.get('verdict_label', prev.get('verdict'))}」切换为「{curr['verdict_label']}」（{curr['levels_summary']}）。",
        }

    # 4. Actionable plan shift (e.g. WAIT_PULLBACK -> LONG_SETUP)
    if curr["plan_action"] != prev.get("plan_action"):
        return {
            "change_type": "PLAN_SHIFT",
            "severity": "MEDIUM" if curr["plan_action"] in ("LONG_SETUP", "SHORT_SETUP") else "INFO",
            "title": f"{sym} 交易计划状态更新 → {curr['plan_action_label']}",
            "summary": f"最新应对策略变更为「{curr['plan_action_label']}」。",
        }

    # 5. Live pending Chanlun trigger entered <= 0.5% proximity watch zone
    prev_near_set = set(prev.get("pending_near_keys") or [])
    curr_near_items = curr.get("pending_near") or []
    fresh_near = [
        p
        for p in curr_near_items
        if f"{p['code']}@{round(float(p['trigger_price']), 2)}" not in prev_near_set
    ]
    if fresh_near:
        top_p = min(fresh_near, key=lambda x: abs(float(x.get("abs_distance_pct") or 0.0)))
        trig_px = float(top_p["trigger_price"])
        dist_abs = float(top_p.get("abs_distance_pct") or 0.0)
        stop_ref = float(top_p.get("stop_ref") or 0.0)
        return {
            "change_type": "PENDING_TRIGGER_NEAR",
            "severity": "MEDIUM",
            "title": f"{sym} 临近{top_p['code']}触发价 ({trig_px:.2f})",
            "summary": (
                f"{sym} 现价 ({curr.get('last_close')}) 距 {top_p.get('name', top_p['code'])} 触发位 "
                f"{trig_px:.2f} 仅 {dist_abs:.2f}%，参考止损 {stop_ref:.2f}（{top_p.get('status_label_zh', '临近触发')}）。"
            ),
        }

    return None


def scan_watchlist_trends(
    *,
    trigger_alerts: bool = True,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Scan all personal watchlist symbols, return multi-TF radar, and emit delta-only alerts."""
    ensure_trend_tables()
    wl = get_watchlist()["items"]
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
        except (InvalidSymbolError, Exception) as exc:  # noqa: BLE001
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
                        alert_obj = TrendAlertEvent(
                            symbol=sym,
                            change_type="NEW_BUY_POINT" if is_buy else "NEW_SELL_POINT",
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
                                "title": alert_obj.title,
                                "summary": alert_obj.summary,
                                "new_state_label": alert_obj.new_state_label,
                            }
                        )
                        try:
                            from services.signal_ledger import record_signal_event

                            record_signal_event(
                                dedupe_key=f"trend:{sym}:{alert_obj.change_type}:{fp[:12]}",
                                source="TREND_ALERT",
                                signal_type=alert_obj.change_type,
                                direction="LONG" if is_buy else "BEAR_DEFENSE",
                                symbol=sym,
                                market=snapshot.get("market") or "us_equity",
                                title=alert_obj.title,
                                entry_price=float(snapshot.get("last_close") or 0.0),
                                p_pred=snapshot.get("confidence"),
                                stop_loss_price=snapshot.get("stop_loss") if is_buy else None,
                                target_1_price=snapshot.get("target_1") if is_buy else None,
                            )
                        except Exception:
                            pass
                elif prev_row.fingerprint != fp:
                    try:
                        prev_snap = json.loads(prev_row.state_json or "{}")
                    except json.JSONDecodeError:
                        prev_snap = {}

                    delta = _classify_delta(prev_snap, snapshot)
                    prev_label = prev_snap.get("verdict_label") or prev_row.verdict
                    prev_row.fingerprint = fp
                    prev_row.verdict = snapshot["verdict"]
                    prev_row.daily_stage = snapshot["daily_stage_code"]
                    prev_row.latest_signal_key = sig_key
                    prev_row.zhongshu_relation = snapshot["zhongshu_relation"]
                    prev_row.plan_action = snapshot["plan_action"]
                    prev_row.state_json = json.dumps(snapshot, ensure_ascii=False)

                    if delta is not None:
                        sent_wh = False
                        if webhook_enabled and delta["severity"] in ("HIGH", "MEDIUM"):
                            wh_res = dispatch_webhook_message(
                                title=delta["title"],
                                summary=delta["summary"],
                                symbol=sym,
                                change_type=delta["change_type"],
                            )
                            sent_wh = bool(wh_res.get("ok"))

                        alert_obj = TrendAlertEvent(
                            symbol=sym,
                            change_type=delta["change_type"],
                            severity=delta["severity"],
                            title=delta["title"],
                            summary=delta["summary"],
                            prev_state_label=str(prev_label)[:120],
                            new_state_label=snapshot["verdict_label"][:120],
                            fingerprint=fp,
                            is_read=False,
                            webhook_sent=sent_wh,
                        )
                        db.add(alert_obj)
                        db.flush()
                        new_alerts.append(
                            {
                                "id": alert_obj.id,
                                "symbol": sym,
                                "change_type": alert_obj.change_type,
                                "severity": alert_obj.severity,
                                "title": alert_obj.title,
                                "summary": alert_obj.summary,
                                "new_state_label": alert_obj.new_state_label,
                            }
                        )
                        try:
                            from services.signal_ledger import record_signal_event

                            ct = alert_obj.change_type
                            if ct != "PENDING_TRIGGER_NEAR":
                                is_long_delta = ct in ("NEW_BUY_POINT", "ZHONGSHU_BREAKOUT") or (
                                    ct == "RESONANCE_FLIP" and snapshot.get("stance") == "BULLISH"
                                )
                                record_signal_event(
                                    dedupe_key=f"trend:{sym}:{ct}:{fp[:12]}",
                                    source="TREND_ALERT",
                                    signal_type=ct,
                                    direction="LONG" if is_long_delta else "BEAR_DEFENSE",
                                    symbol=sym,
                                    market=snapshot.get("market") or "us_equity",
                                    title=alert_obj.title,
                                    entry_price=float(snapshot.get("last_close") or 0.0),
                                    p_pred=snapshot.get("confidence"),
                                    stop_loss_price=snapshot.get("stop_loss") if is_long_delta else None,
                                    target_1_price=snapshot.get("target_1") if is_long_delta else None,
                                )
                        except Exception:
                            pass

        db.commit()
        unread_total = db.query(TrendAlertEvent).filter_by(is_read=False).count()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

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
